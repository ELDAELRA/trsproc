"""Conversions between TRS and TextGrid.

The TextGrid layout produced by this module is *lossless*:
every information unit of the in-memory
[`Transcription`][trsproc.models.transcription.Transcription]
has exactly one authoritative place in the TextGrid,
so that ``trs -> TextGrid -> trs`` yields an equivalent model (only the paths may differ).

The layout is made of:
- ``transcription``: one interval per speech turn segment, holding the text together
    with the inline elements
    - (``Who`` / ``Event`` / ``Comment`` / ``Background`` / ``Vocal``) encoded inline;
- ``speaker`` / ``sex`` / ``NE``: derived views, kept for humans and legacy tools;
- ``TRS-section`` / ``TRS-turn``: the TRS ``Section`` and ``Turn`` structure;
- ``TRS-meta``: file level declarations (``Trans`` / ``Episode`` / ``Speaker`` / ``Topic``).

The module first holds the codecs shared by both directions
(the inline encoding of a speech turn's content, and the ``TRS-meta`` encoding),
then the conversion to a TextGrid,
the reading of a lossless TextGrid,
and the reading of a legacy one.

TextGrids without a ``TRS-meta`` tier are read in the legacy layout of the ``tg`` command
(``transcription`` / ``speaker`` / ``sex`` / ``NE``):
the conversion to TRS follows the legacy contract and is lossy,
while only the lossless layout is written.
"""

import math
import re
from pathlib import Path
from typing import Any, get_args
from xml.sax.saxutils import escape as _xml_escape

from lxml import etree
from pydantic import ValidationError

from trsproc.models import (
    Background,
    Comment,
    Event,
    IntervalTier,
    Speaker,
    SpeechTurn,
    SpeechTurnElement,
    TextGrid,
    TextGridError,
    TextGridInterval,
    Topic,
    Transcription,
    TRSEpisode,
    TRSSection,
    TRSTrans,
    TRSTurn,
    Utterance,
    Vocal,
)
from trsproc.models.base import TrsprocModel
from trsproc.new_parser import format_text

INLINE_MODES = ("markers", "xml")
META_FORMAT = "lossless"
META_VERSION = 1

_MARKER_MODELS: dict[str, type[TrsprocModel]] = {
    "Event": Event,
    "Comment": Comment,
    "Background": Background,
    "Vocal": Vocal,
}
# Short markers are only emitted when the element equals these canonical elements.
_SHORT_EVENTS: dict[str, Event] = {
    "pronpi": Event(desc="pi", type="pronounce", extent="instantaneous"),
    "nontrans": Event(desc="nontrans", type="noise", extent="instantaneous"),
}
_SHORT_SPAN_RE = re.compile(r"(-?)(lang|ent)=(.*)")
_MARKER_TOKEN_RE = re.compile(r'[^\s"]+(?:"(?:[^"]|"")*")?')
_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_META_RECORD_RE = re.compile(r"(?P<key>[^\s=\[\]]+) =(?P<value>.*)")
_BARE_VALUE_RE = re.compile(r'[\s"\[\]]')
# Attributes of the Who marker, which only switches the current speaker.
_WHO_FIELDS = {"nb"}
_META_HEADER = "trsproc"


class ConversionError(TextGridError):
    """Raised when a conversion cannot be carried out faithfully."""


class TextGridMetaData(TrsprocModel):
    """File level declarations read from (or written to) the ``TRS-meta`` tier."""

    inline: str
    trans: TRSTrans
    episode: TRSEpisode
    speakers: list[Speaker]
    topics: list[Topic]


def _check_inline(inline: str) -> None:
    if inline not in INLINE_MODES:
        raise ConversionError(f"unknown inline mode {inline!r}, expected one of {INLINE_MODES}")


# ---- inline elements: shared helpers ------------------------------------------


def _single_speaker(turn_speakers: list[Speaker]) -> Speaker | None:
    """Speaker of the text when no Who marker says otherwise."""
    return turn_speakers[0] if len(turn_speakers) == 1 else None


def _parse_field_value(model: type[TrsprocModel], name: str, raw: str) -> Any:
    """Turn a raw string into the value declared by the model field, strictly.

    Unlike the TRS parser, invalid values raise instead of falling back to None:
    TextGrids are hand edited, and errors should be seen.
    """
    annotation = model.model_fields[name].annotation
    if annotation is float:
        try:
            return float(raw)
        except ValueError:
            raise ConversionError(f"invalid number {raw!r} for field {name!r}") from None
    # Optional[Literal[...]] nests the Literal one level deeper than Literal[...].
    args = get_args(annotation)
    if args and get_args(args[0]):
        args = get_args(args[0])
    choices = [arg for arg in args if isinstance(arg, str)]
    if choices and raw not in choices:
        raise ConversionError(f"invalid value {raw!r} for field {name!r}, expected {choices}")
    return raw


def _check_keys(
    model: type[TrsprocModel], values: dict[str, str], keys: dict[str, str], where: str
) -> None:
    """Reject unknown keys and missing required ones.

    `keys` maps the accepted names of the attributes to the fields of the model.
    """
    unknown = sorted(set(values) - set(keys))
    if unknown:
        raise ConversionError(f"unknown attribute(s) {unknown} in {where}")
    missing = sorted(
        accepted
        for accepted, name in keys.items()
        if model.model_fields[name].is_required() and accepted not in values
    )
    if missing:
        raise ConversionError(f"missing attribute(s) {missing} in {where}")


def _build_model(kind: str, values: dict[str, str]) -> SpeechTurnElement:
    """Build an inline element from its raw attribute values."""
    model = _MARKER_MODELS[kind]
    _check_keys(model, values, {name: name for name in model.model_fields}, kind)
    typed = {name: _parse_field_value(model, name, raw) for name, raw in values.items()}
    try:
        return model.model_validate(typed)
    except ValidationError as error:
        raise ConversionError(f"invalid {kind}: {error}") from error


def _decode_who(values: dict[str, str], turn_speakers: list[Speaker]) -> Speaker | None:
    """Return the speaker designated by a ``Who`` marker.

    As in the TRS parser, an out of range ``nb`` yields None (unknown speaker).
    """
    if unknown := sorted(set(values) - _WHO_FIELDS):
        raise ConversionError(f"unknown attribute(s) {unknown} in Who")
    if "nb" not in values:
        return None
    if not re.fullmatch(r"-?\d+", values["nb"]):
        raise ConversionError(f"invalid speaker index {values['nb']!r} in Who")
    index = int(values["nb"])
    return turn_speakers[index - 1] if 1 <= index <= len(turn_speakers) else None


# ---- inline elements: markers mode --------------------------------------------


def _marker_value(raw: str) -> str:
    """Read a marker attribute value: bare, or quoted with doubled quotes."""
    if len(raw) >= 2 and raw.startswith('"') and raw.endswith('"'):
        return raw[1:-1].replace('""', '"')
    return raw


def _format_marker_value(value: str) -> str:
    """Write a marker attribute value, quoted when it cannot be bare."""
    if value and not _BARE_VALUE_RE.search(value):
        return value
    return '"' + value.replace('"', '""') + '"'


def _is_bare(value: str) -> bool:
    """Tell whether a marker value can be written without quotes."""
    return bool(value) and not _BARE_VALUE_RE.search(value)


def _short_marker(element: SpeechTurnElement) -> str | None:
    """Return the short marker of an event, if it decodes back to that exact event."""
    if not isinstance(element, Event):
        return None
    for name, short in _SHORT_EVENTS.items():
        if element == short:
            return name
    if (
        element.type in ("language", "entities")
        and element.extent in ("begin", "end")
        and _is_bare(element.desc)
    ):
        prefix, suffix = ("", "-") if element.extent == "begin" else ("-", "")
        kind = "lang" if element.type == "language" else "ent"
        return f"{prefix}{kind}={element.desc}{suffix}"
    return None


def _encode_marker(element: SpeechTurnElement) -> str:
    """Encode an inline element as a marker: the short form when it has one."""
    short = _short_marker(element)
    if short is not None:
        return f"[{short}]"
    kind = type(element).__name__
    attributes = " ".join(
        f"{key}={_format_marker_value(value)}"
        for key, value in _element_attributes(element).items()
    )
    return f"[{kind} {attributes}]" if attributes else f"[{kind}]"


def _element_attributes(element: SpeechTurnElement) -> dict[str, str]:
    """Attributes written for an inline element.

    None is never written (it means "absent in the TRS"),
    nor is an empty string unless the field is required (Comment / Vocal ``desc``).
    """
    attributes = {}
    for name, field in type(element).model_fields.items():
        value = getattr(element, name)
        if value is None or (value == "" and not field.is_required()):
            continue
        attributes[name] = str(value)
    return attributes


def _who_marker(speaker: Speaker | None, turn_speakers: list[Speaker], inline: str) -> str:
    """Encode a speaker switch as the TRS markup (xml) or a marker."""
    if speaker is None:
        return "<Who/>" if inline == "xml" else "[Who]"
    if speaker not in turn_speakers:
        raise ConversionError(f"speaker {speaker.id!r} does not belong to the turn")
    nb = turn_speakers.index(speaker) + 1
    return f'<Who nb="{nb}"/>' if inline == "xml" else f"[Who nb={nb}]"


def _marker_end(text: str, start: int) -> int:
    """Index of the ``]`` closing the marker opened at ``start``, quotes aware."""
    index, in_quotes = start + 1, False
    while index < len(text):
        char = text[index]
        if in_quotes:
            if char == '"':
                if text[index + 1 : index + 2] == '"':
                    index += 2
                    continue
                in_quotes = False
        elif char == '"':
            in_quotes = True
        elif char == "]":
            return index
        index += 1
    raise ConversionError(f"unterminated marker: {text[start:]!r}")


def _marker_tokens(body: str) -> list[str]:
    """Split a marker body into whitespace separated tokens, quotes aware."""
    tokens, end = [], 0
    for match in _MARKER_TOKEN_RE.finditer(body):
        if body[end : match.start()].strip():  # unlexed characters in between
            raise ConversionError(f"malformed marker [{body}]")
        tokens.append(match.group())
        end = match.end()
    if body[end:].strip() or not tokens:
        raise ConversionError(f"malformed marker [{body}]")
    return tokens


def _decode_short_marker(body: str) -> list[SpeechTurnElement] | None:
    """Decode a marker without attributes, i.e. a short form."""
    if body in _SHORT_EVENTS:  # a copy: models are mutable, the table is shared
        return [_SHORT_EVENTS[body].model_copy()]
    span = _SHORT_SPAN_RE.fullmatch(body)
    if span is None:
        return None
    is_closing, kind, desc = span.groups()
    if not is_closing and not desc.endswith("-"):
        raise ConversionError(f"malformed marker [{body}]")
    return [
        Event(
            desc=desc[:-1] if not is_closing else desc,
            type="language" if kind == "lang" else "entities",
            extent="end" if is_closing else "begin",
        )
    ]


def _decode_marker(
    body: str, turn_speakers: list[Speaker], speaker: Speaker | None
) -> tuple[list[SpeechTurnElement], Speaker | None]:
    """Decode one marker into its elements and the current speaker afterwards."""
    elements = _decode_short_marker(body)
    if elements is not None:
        return elements, speaker

    tokens = _marker_tokens(body)
    kind, attributes = tokens[0], tokens[1:]
    values: dict[str, str] = {}
    for token in attributes:
        key, separator, raw = token.partition("=")
        if not separator or not _NAME_RE.fullmatch(key) or key in values:
            raise ConversionError(f"malformed attribute {token!r} in marker [{body}]")
        values[key] = _marker_value(raw)
    if kind == "Who":
        return [], _decode_who(values, turn_speakers)
    if kind not in _MARKER_MODELS:
        raise ConversionError(f"unknown marker [{body}]")
    return [_build_model(kind, values)], speaker


def _encode_utterance(text: str, inline: str) -> str:
    """Encode the text of an utterance, so that it reads back as it is.

    In `markers` mode a bracket is doubled (`[[`, `]]`):
    a lone one would be read as the opening of a marker.
    In `xml` mode the text is escaped as XML.
    """
    if inline == "xml":
        return _xml_escape(text)
    return text.replace("[", "[[").replace("]", "]]")


def _decode_markers(text: str, turn_speakers: list[Speaker]) -> list[SpeechTurnElement]:
    """Decode the text of an interval written in `markers` mode.

    The text is scanned for the opening bracket of a marker;
    `[[` and `]]` are the escaped brackets of the transcription,
    and a lone `]` is a literal one.
    `speaker` holds the speaker of the text being collected:
    a Who marker changes it,
    and the utterances collected afterwards get that speaker.
    """
    elements: list[SpeechTurnElement] = []
    literal: list[str] = []
    speaker = _single_speaker(turn_speakers)

    def flush() -> None:
        chunk = format_text("".join(literal))
        if chunk:
            elements.append(Utterance(text=chunk, speaker=speaker))
        literal.clear()

    index = 0
    while index < len(text):
        pair = text[index : index + 2]
        if pair == "[[":  # escaped literal bracket
            literal.append("[")
            index += 2
        elif pair == "]]":
            literal.append("]")
            index += 2
        elif text[index] == "[":
            end = _marker_end(text, index)
            flush()
            decoded, speaker = _decode_marker(text[index + 1 : end], turn_speakers, speaker)
            elements.extend(decoded)
            index = end + 1
        else:  # a lone "]" in literal context is a literal bracket too
            literal.append(text[index])
            index += 1
    flush()
    return elements


# ---- inline elements: xml mode ------------------------------------------------


def _element_xml(element: SpeechTurnElement) -> str:
    """Encode an inline element as its TRS markup, such as `<Event ... />`."""
    node = etree.Element(type(element).__name__, _element_attributes(element))
    return etree.tostring(node, encoding="unicode")


def _decode_xml(text: str, turn_speakers: list[Speaker]) -> list[SpeechTurnElement]:
    # Entities and DTDs are not loaded: TextGrids may come from anywhere.
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    try:
        root = etree.fromstring(f"<Turn>{text}</Turn>", parser)
    except etree.XMLSyntaxError as error:
        raise ConversionError(f"invalid XML fragment {text!r}: {error}") from error

    elements: list[SpeechTurnElement] = []
    speaker = _single_speaker(turn_speakers)
    if root.text and root.text.strip():
        elements.append(Utterance(text=format_text(root.text), speaker=speaker))
    for child in root:
        values = dict(child.attrib)
        if child.tag == "Who":
            speaker = _decode_who(values, turn_speakers)
        elif child.tag in _MARKER_MODELS:
            elements.append(_build_model(child.tag, values))
        else:
            raise ConversionError(f"unexpected element <{child.tag}> in a speech turn")
        if child.tail and child.tail.strip():
            elements.append(Utterance(text=format_text(child.tail), speaker=speaker))
    return elements


# ---- inline elements: public API ----------------------------------------------


def encode_content(
    content: list[SpeechTurnElement],
    turn_speakers: list[Speaker],
    inline: str = "markers",
) -> str:
    """Encode the content of one speech turn as the text of a ``transcription`` interval.

    Args:
        content: Elements of the speech turn, in order.
        turn_speakers: Speakers of the enclosing TRS turn, in declaration order.
        inline: ``markers`` for human readable bracket markers, ``xml`` for the
            TRS markup written verbatim.

    Returns:
        The interval text, empty for an empty content.

    Raises:
        ConversionError: If the inline mode is unknown, or an utterance speaker
            does not belong to the turn.
    """
    _check_inline(inline)
    pieces = []
    current = _single_speaker(turn_speakers)
    previous_is_utterance = False
    for element in content:
        if isinstance(element, Utterance):
            # Adjacent utterances need a separator, otherwise they would merge.
            if previous_is_utterance or element.speaker != current:
                pieces.append(_who_marker(element.speaker, turn_speakers, inline))
            pieces.append(_encode_utterance(element.text, inline))
            current = element.speaker
            previous_is_utterance = True
        else:
            pieces.append(_encode_marker(element) if inline == "markers" else _element_xml(element))
            previous_is_utterance = False
    return " ".join(pieces)


def decode_content(
    text: str,
    turn_speakers: list[Speaker],
    inline: str = "markers",
) -> list[SpeechTurnElement]:
    """Decode the text of a ``transcription`` interval into speech turn elements.

    Whitespace between the elements is normalised, as the TRS parser does.

    Args:
        text: Interval text.
        turn_speakers: Speakers of the enclosing TRS turn, in declaration order.
        inline: ``markers`` or ``xml``, as declared in ``TRS-meta``.

    Returns:
        The elements, empty for a blank text.

    Raises:
        ConversionError: If the text does not follow the grammar of the mode.
    """
    _check_inline(inline)
    if not text.strip():
        return []
    if inline == "xml":
        return _decode_xml(text, turn_speakers)
    return _decode_markers(text, turn_speakers)


# ---- TRS-meta ------------------------------------------------------------------


def _escape_meta_value(value: str) -> str:
    """Escape a value for a TRS-meta record, so that it stays on one line.

    A newline is written `\\n` and a backslash `\\\\`.
    """
    return value.replace("\\", "\\\\").replace("\n", "\\n")


def _unescape_meta_value(value: str, line_number: int) -> str:
    """Undo what `_escape_meta_value` did; any other escape sequence is an error."""
    unescaped, index = [], 0
    while index < len(value):
        char = value[index]
        if char == "\\":
            following = value[index + 1 : index + 2]
            if following == "n":
                unescaped.append("\n")
                index += 2
                continue
            if following == "\\":
                unescaped.append("\\")
                index += 2
                continue
            raise ConversionError(
                f"TRS-meta line {line_number}: unknown escape sequence {value[index : index + 2]!r}"
            )
        unescaped.append(char)
        index += 1
    return "".join(unescaped)


def _meta_records(model: TrsprocModel) -> list[str]:
    """Return the `key = value` records of one section of the TRS-meta text.

    None is never written, nor is an empty string unless the field is required.
    """
    records = []
    for name, field in type(model).model_fields.items():
        value = getattr(model, name)
        if value is None or (value == "" and not field.is_required()):
            continue
        records.append(f"{field.alias or name} = {_escape_meta_value(str(value))}")
    return records


def encode_meta(transcription: Transcription, inline: str = "markers") -> str:
    """Encode the file level declarations of a transcription as ``TRS-meta`` text.

    Fields set to None are not written; everything else is, in a fixed order.

    Args:
        transcription: The transcription whose declarations are encoded.
        inline: Inline mode the TextGrid is written with, recorded in the header.

    Returns:
        The multi-line text of the ``TRS-meta`` interval.

    Raises:
        ConversionError: If the inline mode is unknown.
    """
    _check_inline(inline)
    lines = [
        f"[{_META_HEADER}]",
        f"format = {META_FORMAT}",
        f"version = {META_VERSION}",
        f"inline = {inline}",
        "",
        "[Trans]",
        *_meta_records(transcription.trs_trans),
        "",
        "[Episode]",
        *_meta_records(transcription.trs_episode),
    ]
    for title, models in (("Speaker", transcription.speakers), ("Topic", transcription.topics)):
        for model in models:
            lines += ["", f"[{title}]", *_meta_records(model)]
    return "\n".join(lines)


# section title: (model, field of TextGridMetaData, single occurrence)
_META_SECTIONS: dict[str, tuple[type[TrsprocModel], str, bool]] = {
    "Trans": (TRSTrans, "trans", True),
    "Episode": (TRSEpisode, "episode", True),
    "Speaker": (Speaker, "speakers", False),
    "Topic": (Topic, "topics", False),
}


def _model_from_records(
    model: type[TrsprocModel], records: dict[str, str], where: str
) -> TrsprocModel:
    """Build a model from ``key = value`` records, strictly."""
    keys = {field.alias or name: name for name, field in model.model_fields.items()}
    _check_keys(model, records, keys, where)
    # Models take their aliases (e.g. "xml:lang"), populate_by_name is off.
    typed = {
        accepted: _parse_field_value(model, name, records[accepted])
        for accepted, name in keys.items()
        if accepted in records
    }
    try:
        return model.model_validate(typed)
    except ValidationError as error:
        raise ConversionError(f"{where}: {error}") from error


def decode_meta(text: str) -> TextGridMetaData:
    """Decode the text of a ``TRS-meta`` interval.

    Absent ``Trans`` / ``Episode`` sections are equivalent to empty ones and
    yield default models.

    Args:
        text: The interval text.

    Returns:
        The declarations, together with the declared inline mode.

    Raises:
        ConversionError: If the text does not follow the ``TRS-meta`` grammar.
    """
    # (section title, line number, records), in order of appearance
    sections: list[tuple[str, int, dict[str, str]]] = []
    for line_number, raw_line in enumerate(text.split("\n"), start=1):
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            sections.append((line[1:-1], line_number, {}))
            continue
        record = _META_RECORD_RE.fullmatch(line)
        if record is None or not sections:
            raise ConversionError(f"TRS-meta line {line_number}: malformed record {line!r}")
        key = record.group("key")
        value = record.group("value")
        value = value[1:] if value.startswith(" ") else value  # drop the one separator space
        records = sections[-1][2]
        if key in records:
            raise ConversionError(f"TRS-meta line {line_number}: duplicate key {key!r}")
        records[key] = _unescape_meta_value(value, line_number)

    if not sections or sections[0][0] != _META_HEADER:
        raise ConversionError(f"TRS-meta must start with the [{_META_HEADER}] section")
    header, header_line = sections[0][2], sections[0][1]
    for key, expected in (("format", META_FORMAT), ("version", META_VERSION)):
        if header.get(key) != str(expected):
            raise ConversionError(
                f"TRS-meta line {header_line}: unsupported {key} {header.get(key)!r}, "
                f"expected {expected!r}"
            )
    if unknown := sorted(set(header) - {"format", "version", "inline"}):
        raise ConversionError(f"TRS-meta line {header_line}: unknown key(s) {unknown}")
    inline = header.get("inline")
    if inline is None:
        raise ConversionError(f"TRS-meta line {header_line}: missing inline mode")
    _check_inline(inline)

    result: dict[str, Any] = {
        "inline": inline,
        "trans": TRSTrans(),
        "episode": TRSEpisode(),
        "speakers": [],
        "topics": [],
    }
    seen: set[str] = set()
    declared: dict[str, int] = {}  # id of each speaker and topic, with its line
    for title, line_number, records in sections[1:]:
        if title not in _META_SECTIONS:
            raise ConversionError(f"TRS-meta line {line_number}: unknown section [{title}]")
        model, field, single = _META_SECTIONS[title]
        if single and title in seen:
            raise ConversionError(f"TRS-meta line {line_number}: duplicate section [{title}]")
        seen.add(title)
        built = _model_from_records(model, records, f"TRS-meta line {line_number} [{title}]")
        if single:
            result[field] = built
            continue
        # The ids are keys for the turns and sections: a second one would
        # silently replace the first, and the TRS file would not be valid.
        if built.id in declared:
            raise ConversionError(
                f"TRS-meta line {line_number}: duplicate {title.lower()} id {built.id!r}, "
                f"first declared at line {declared[built.id]}"
            )
        declared[built.id] = line_number
        result[field].append(built)
    return TextGridMetaData(**result)


# ---- lossless layout ----------------------------------------------------------

TRANSCRIPTION_TIER = "transcription"
SPEAKER_TIER = "speaker"
SEX_TIER = "sex"
NE_TIER = "NE"
SECTION_TIER = "TRS-section"
TURN_TIER = "TRS-turn"
META_TIER = "TRS-meta"
# The authoritative tiers are what is read back. The derived tiers are views
# written for humans and legacy tools:
# when a TextGrid holds one, it is checked against what the authoritative tiers imply.
DERIVED_TIERS = (SPEAKER_TIER, SEX_TIER, NE_TIER)
AUTHORITATIVE_TIERS = (TRANSCRIPTION_TIER, TURN_TIER, SECTION_TIER)
_TOLERANCE = 1e-9  # same as textgrid_parser, for interval containment
_TURN_ATTRIBUTES = ("mode", "fidelity", "channel")


def _distinct(objects: list[Any]) -> list[Any]:
    """Objects in order of first appearance, told apart by identity."""
    seen, result = set(), []
    for obj in objects:
        if id(obj) not in seen:
            seen.add(id(obj))
            result.append(obj)
    return result


def _fill_gaps(
    spans: list[tuple[float, float, list[str]]],
    xmin: float,
    xmax: float,
    tier_name: str,
    width: int = 1,
) -> list[tuple[float, float, list[str]]]:
    """Lay spans end to end between xmin and xmax, filling holes with empty texts.

    Each span carries the texts of the `width` tiers that share its boundaries.
    """
    filled, cursor = [], xmin
    for start, end, texts in spans:
        if end < start:
            raise ConversionError(
                f"{tier_name} tier: interval [{start}, {end}] ends before it starts"
            )
        if start < cursor - _TOLERANCE:
            raise ConversionError(
                f"{tier_name} tier: interval starting at {start} overlaps the previous one "
                f"ending at {cursor}"
            )
        if start > cursor + _TOLERANCE:
            filled.append((cursor, start, [""] * width))
        filled.append((start, end, texts))
        cursor = end
    if xmax > cursor + _TOLERANCE or not filled:
        filled.append((cursor, xmax, [""] * width))
    return filled


def _entity_texts(content: list[SpeechTurnElement]) -> list[str]:
    """``class:content`` strings for the paired entity markers of one segment."""
    entities, opened, texts = [], None, []
    for element in content:
        if not isinstance(element, Event) or element.type != "entities":
            if isinstance(element, Utterance) and opened is not None:
                texts.append(element.text)
            continue
        if element.extent == "begin" and opened is None:
            opened, texts = element.desc, []
        elif element.extent == "end" and opened is not None:
            entities.append(f"{opened}:{'_'.join(texts)}_")
            opened = None
    return entities


def _turn_text(turn: TRSTurn) -> str:
    """Text of a `TRS-turn` interval: the speaker ids, then `key=value` for each set attribute."""
    tokens = [speaker.id for speaker in turn.speakers]
    tokens += [f"{key}={getattr(turn, key)}" for key in _TURN_ATTRIBUTES if getattr(turn, key)]
    return " ".join(tokens)


def _section_text(section: TRSSection) -> str:
    """Text of a `TRS-section` interval: the section type, then the topic ids."""
    return " ".join([section.type, *(topic.id for topic in section.topics)])


def transcription_to_textgrid(transcription: Transcription, inline: str = "markers") -> TextGrid:
    """Convert a transcription into a lossless TextGrid.

    Speech turns with an empty content (the TextGrid cannot express) are left out.
    Every tier spans ``[xmin, xmax]``,
    computed from the section, turn and segment boundaries (never from an audio file).

    Args:
        transcription: The transcription to convert.
        inline: Inline mode of the ``transcription`` tier, recorded in ``TRS-meta``.

    Returns:
        The TextGrid, with the seven tiers of the lossless layout.

    Raises:
        ConversionError: If turns or sections overlap in time, or if a segment
            does not lie inside its turn.
    """
    _check_inline(inline)
    turns = [turn for turn in transcription.turns if turn.content]
    sections = _distinct([turn.trs_section for turn in turns])
    trs_turns = _distinct([turn.trs_turn for turn in turns])
    boundaries = [
        value for obj in (*sections, *trs_turns, *turns) for value in (obj.start, obj.end)
    ]
    if non_finite := [value for value in boundaries if not math.isfinite(value)]:
        raise ConversionError(f"non finite time {non_finite[0]!r} in the transcription")
    xmin, xmax = min(boundaries, default=0.0), max(boundaries, default=0.0)

    for turn in turns:
        if (
            turn.start < turn.trs_turn.start - _TOLERANCE
            or turn.end > turn.trs_turn.end + _TOLERANCE
        ):
            raise ConversionError(
                f"speech turn [{turn.start}, {turn.end}] lies outside its TRS turn "
                f"[{turn.trs_turn.start}, {turn.trs_turn.end}]"
            )
    section_of_turn = {id(turn.trs_turn): turn.trs_section for turn in turns}
    for trs_turn in trs_turns:
        section = section_of_turn[id(trs_turn)]
        if trs_turn.start < section.start - _TOLERANCE or trs_turn.end > section.end + _TOLERANCE:
            raise ConversionError(
                f"TRS turn [{trs_turn.start}, {trs_turn.end}] lies outside its section "
                f"[{section.start}, {section.end}]"
            )

    segment_spans = []
    for turn in turns:
        speakers = turn.trs_turn.speakers
        segment_spans.append(
            (
                turn.start,
                turn.end,
                # The texts of the four tiers sharing these boundaries,
                # in the order of the `tier()` calls below:
                # transcription, speaker names, speaker types, entities.
                [
                    encode_content(turn.content, speakers, inline),
                    " ".join(speaker.name for speaker in speakers),
                    " ".join(str(speaker.type) for speaker in speakers if speaker.type),
                    "_".join(_entity_texts(turn.content)),
                ],
            )
        )
    segments = _fill_gaps(segment_spans, xmin, xmax, TRANSCRIPTION_TIER, width=4)

    def tier(name: str, column: int) -> IntervalTier:
        return IntervalTier(
            name=name,
            xmin=xmin,
            xmax=xmax,
            intervals=[
                TextGridInterval(xmin=start, xmax=end, text=texts[column])
                for start, end, texts in segments
            ],
        )

    turn_spans = [(turn.start, turn.end, [_turn_text(turn)]) for turn in trs_turns]
    section_spans = [(section.start, section.end, [_section_text(section)]) for section in sections]
    return TextGrid(
        xmin=xmin,
        xmax=xmax,
        tiers=[
            tier(TRANSCRIPTION_TIER, 0),
            tier(SPEAKER_TIER, 1),
            tier(SEX_TIER, 2),
            tier(NE_TIER, 3),
            _interval_tier(SECTION_TIER, section_spans, xmin, xmax),
            _interval_tier(TURN_TIER, turn_spans, xmin, xmax),
            IntervalTier(
                name=META_TIER,
                xmin=xmin,
                xmax=xmax,
                intervals=[
                    TextGridInterval(xmin=xmin, xmax=xmax, text=encode_meta(transcription, inline))
                ],
            ),
        ],
    )


def _interval_tier(
    name: str, rows: list[tuple[float, float, list[str]]], xmin: float, xmax: float
) -> IntervalTier:
    """Build an interval tier from spans, the holes between them left empty."""
    return IntervalTier(
        name=name,
        xmin=xmin,
        xmax=xmax,
        intervals=[
            TextGridInterval(xmin=start, xmax=end, text=texts[0])
            for start, end, texts in _fill_gaps(rows, xmin, xmax, name)
        ],
    )


def _containing(intervals: list[TextGridInterval], time: float, cursor: int = 0) -> int | None:
    """Index of the interval holding ``time`` (half-open, tolerance at the start).

    ``cursor`` is the index to start from.
    The intervals are sorted and the lookups follow the file order,
    so that the cursor turns a whole tier into one linear scan instead of one scan per lookup.
    """
    for index in range(cursor, len(intervals)):
        interval = intervals[index]
        if interval.xmin - _TOLERANCE > time:
            return None  # the intervals are sorted: nothing further can hold it
        if interval.xmax > interval.xmin and interval.xmin - _TOLERANCE <= time < interval.xmax:
            return index
    return None


def _decode_turn(interval: TextGridInterval, speakers: dict[str, Speaker]) -> TRSTurn:
    """Read a `TRS-turn` interval; `_turn_text` says how it is written.

    A speaker id declared in no Speaker of the TRS-meta tier is an error.
    """
    ids, attributes = [], {}
    for token in interval.text.split():
        key, separator, value = token.partition("=")
        if not separator:
            ids.append(token)
        elif key in _TURN_ATTRIBUTES and key not in attributes:
            attributes[key] = _parse_field_value(TRSTurn, key, value)
        else:
            raise ConversionError(
                f"{TURN_TIER} interval [{interval.xmin}, {interval.xmax}]: unexpected {token!r}"
            )
    unknown_ids = [speaker_id for speaker_id in ids if speaker_id not in speakers]
    if unknown_ids:
        raise ConversionError(
            f"{TURN_TIER} interval [{interval.xmin}, {interval.xmax}]: "
            f"undefined speaker id(s) {unknown_ids}"
        )
    try:
        return TRSTurn.model_validate(
            {
                "speaker": " ".join(ids),
                "startTime": interval.xmin,
                "endTime": interval.xmax,
                **attributes,
            },
            context={"speakers_dict": speakers},
        )
    except ValidationError as error:
        raise ConversionError(
            f"{TURN_TIER} interval [{interval.xmin}, {interval.xmax}]: {error}"
        ) from error


def _decode_section(interval: TextGridInterval, topics: dict[str, Topic]) -> TRSSection:
    """Read a `TRS-section` interval; `_section_text` says how it is written.

    A topic id declared in no Topic of the TRS-meta tier is an error.
    """
    section_type, *topic_ids = interval.text.split()
    unknown_ids = [topic_id for topic_id in topic_ids if topic_id not in topics]
    if unknown_ids:
        raise ConversionError(
            f"{SECTION_TIER} interval [{interval.xmin}, {interval.xmax}]: "
            f"undefined topic id(s) {unknown_ids}"
        )
    try:
        return TRSSection.model_validate(
            {
                "type": section_type,
                "topic": " ".join(topic_ids),
                "startTime": interval.xmin,
                "endTime": interval.xmax,
            },
            context={"topics_dict": topics},
        )
    except ValidationError as error:
        raise ConversionError(
            f"{SECTION_TIER} interval [{interval.xmin}, {interval.xmax}]: {error}"
        ) from error


# ---- legacy layout --------------------------------------------------------------


_LEGACY_TIERS = (TRANSCRIPTION_TIER, SPEAKER_TIER, SEX_TIER, NE_TIER)
_LEGACY_MARKER_RE = re.compile(r"\[([^\[\]]+)\]")


def _decode_legacy_content(text: str, turn_speakers: list[Speaker]) -> list[SpeechTurnElement]:
    """Decode the text of a legacy ``transcription`` interval.

    The markers follow the grammar of the ``markers`` inline mode,
    but nothing is escaped:
    a bracketed text that the grammar does not recognise is kept verbatim,
    so that brackets of the transcription survive.
    """
    elements: list[SpeechTurnElement] = []
    literal: list[str] = []
    speaker = _single_speaker(turn_speakers)

    def flush() -> None:
        chunk = format_text("".join(literal))
        if chunk:
            elements.append(Utterance(text=chunk, speaker=speaker))
        literal.clear()

    index = 0
    for match in _LEGACY_MARKER_RE.finditer(text):
        literal.append(text[index : match.start()])
        index = match.end()
        try:
            decoded, current = _decode_marker(match.group(1), turn_speakers, speaker)
        except ConversionError:  # not a marker: transcription text
            literal.append(match.group())
            continue
        flush()
        elements.extend(decoded)
        speaker = current
    literal.append(text[index:])
    flush()
    return elements


def _wrap_entity(
    content: list[SpeechTurnElement],
    entity_class: str,
    text: str,
    turn_speakers: list[Speaker],
    interval: TextGridInterval,
    inserted: int,
) -> tuple[list[SpeechTurnElement], bool]:
    """Wrap the first occurrence of ``text`` of the content with entity markers.

    Returns the new content and whether the text was found;
    when it was not, the entity is inserted at the beginning of the turn,
    after the ``inserted`` entities already placed there.
    """
    markers = [
        Event(desc=entity_class, type="entities", extent="begin"),
        Event(desc=entity_class, type="entities", extent="end"),
    ]
    for index, element in enumerate(content):
        if isinstance(element, Utterance) and text in element.text:
            before, _, after = element.text.partition(text)
            wrapped = []
            if before.strip():
                wrapped.append(Utterance(text=before.strip(), speaker=element.speaker))
            wrapped += [markers[0], element.model_copy(update={"text": text}), markers[1]]
            if after.strip():
                wrapped.append(Utterance(text=after.strip(), speaker=element.speaker))
            return [*content[:index], *wrapped, *content[index + 1 :]], True
    _warn(
        f"{NE_TIER} tier interval [{interval.xmin}, {interval.xmax}]: {text!r} is not in the "
        "transcription, the entity is inserted at the beginning of the turn"
    )
    middle = Utterance(text=text, speaker=_single_speaker(turn_speakers))
    # Every entity inserted at the beginning of the turn takes three elements:
    # its begin marker, its text and its end marker.
    return [
        *content[: 3 * inserted],
        markers[0],
        middle,
        markers[1],
        *content[3 * inserted :],
    ], False


def _restore_entities(
    content: list[SpeechTurnElement],
    ne_text: str,
    turn_speakers: list[Speaker],
    interval: TextGridInterval,
) -> list[SpeechTurnElement]:
    """Wrap the entities listed in the ``NE`` tier into the content of a segment."""
    inserted = 0
    for fragment in (part.strip() for part in ne_text.split("_")):
        if not fragment:
            continue
        entity_class, separator, text = fragment.partition(":")
        if not separator or not text:
            _warn(
                f"{NE_TIER} tier interval [{interval.xmin}, {interval.xmax}]: "
                f"{fragment!r} is not a 'class:content' entity and is skipped"
            )
            continue
        content, found = _wrap_entity(
            content, entity_class, text, turn_speakers, interval, inserted
        )
        inserted += not found
    return content


def _legacy_tier(textgrid: TextGrid, name: str) -> IntervalTier | None:
    """Optional tier of the legacy layout: a missing or point tier is left out."""
    tier = textgrid.get_tier(name)
    if tier is None:
        return None
    if not isinstance(tier, IntervalTier):
        _warn(f"{name} tier is a point tier and is ignored")
        return None
    return tier


def _aligned(intervals: list[TextGridInterval], starts: list[float], tier: str) -> list[str]:
    """Texts of the ``tier`` intervals holding each start time, in one linear scan.

    Alignment follows time, not the index: the tiers need not share boundaries.
    """
    texts, index = [], 0
    for start in starts:
        while index < len(intervals) and start >= intervals[index].xmax - _TOLERANCE:
            index += 1
        if index == len(intervals) or start < intervals[index].xmin - _TOLERANCE:
            raise ConversionError(
                f"{TRANSCRIPTION_TIER} interval starting at {start} lies outside every "
                f"{tier} tier interval"
            )
        texts.append(intervals[index].text)
    return texts


def _legacy_to_transcription(textgrid: TextGrid, file_path: Path) -> Transcription:
    """Convert a TextGrid written in the legacy layout into a transcription.

    The legacy layout is lossy, and reading it synthesises what it cannot hold:

    - every ``transcription`` interval becomes one TRS turn of its own;
      the turns share a single ``report`` section spanning the whole grid;
    - the markers of the ``markers`` inline mode are restored as elements,
      the short forms of the legacy table
      (``[pronpi]``, ``[nontrans]``, ``[lang=xx-]`` / ``[-lang=xx]``) as well as the full ones;
      any other bracketed text is kept as transcription;
    - ``speaker`` names are joined by spaces for overlapping turns,
      and read back as one speaker with that name;
    - the ``NE`` tier strings are wrapped back around their text,
      or inserted at the beginning of the turn when the text is not found.

    Topics, turn attributes and the file declarations are lost;
    defaults are synthesised instead.
    """
    file_path = Path(file_path)
    transcription_tier = textgrid.get_interval_tier(TRANSCRIPTION_TIER)
    optional_tiers = {name: _legacy_tier(textgrid, name) for name in _LEGACY_TIERS[1:]}
    ignored = [
        name
        for name in (*AUTHORITATIVE_TIERS[1:], META_TIER)
        if textgrid.get_tier(name) is not None
    ]
    if ignored:
        _warn(f"no {META_TIER} tier: read with the legacy layout, {ignored} tiers are ignored")

    segments = transcription_tier.intervals
    starts = [interval.xmin for interval in segments]
    tier_texts = {
        name: _aligned(tier.intervals, starts, name) if tier else [""] * len(segments)
        for name, tier in optional_tiers.items()
    }
    speaker_texts = zip(tier_texts[SPEAKER_TIER], tier_texts[SEX_TIER], strict=True)
    speakers: dict[tuple[str, str], Speaker] = {}
    for name, sex in speaker_texts:
        if name and (name, sex) not in speakers:
            speakers[(name, sex)] = Speaker(
                id=f"spk{len(speakers) + 1}", name=name, type=sex or None
            )
    speakers_by_id = {speaker.id: speaker for speaker in speakers.values()}

    section = TRSSection.model_validate(
        {"type": "report", "startTime": 0, "endTime": textgrid.xmax}, context={"topics_dict": {}}
    )
    turns = []
    for index, interval in enumerate(segments):
        name, sex = tier_texts[SPEAKER_TIER][index], tier_texts[SEX_TIER][index]
        turn_speakers = [speakers[(name, sex)]] if name else []
        ne_text = tier_texts[NE_TIER][index]
        if interval.text.strip():
            content = _decode_legacy_content(interval.text, turn_speakers)
            content = _restore_entities(content, ne_text, turn_speakers, interval)
        else:
            content = [Event(desc="nontrans", type="noise", extent="instantaneous")]
        trs_turn = TRSTurn.model_validate(
            {
                "speaker": " ".join(speaker.id for speaker in turn_speakers),
                "startTime": interval.xmin,
                "endTime": interval.xmax,
            },
            context={"speakers_dict": speakers_by_id},
        )
        turns.append(
            SpeechTurn(
                start=interval.xmin,
                end=interval.xmax,
                speakers=turn_speakers,
                content=content,
                trs_turn=trs_turn,
                trs_section=section,
            )
        )
    return Transcription(
        trs_file_path=file_path.with_suffix(".trs"),
        speakers=list(speakers.values()),
        topics=[],
        turns=turns,
        trs_episode=TRSEpisode(),
        trs_trans=TRSTrans(
            scribe=file_path.parent.name or None, audio_filename=file_path.stem, version="4"
        ),
    )


def _warn(message: str) -> None:
    """Print a warning, the way the command line reports one: a warning sign, then the message."""
    print(f"\u26a0 {message}")


def textgrid_to_transcription(textgrid: TextGrid, file_path: str | Path) -> Transcription:
    """Convert a TextGrid into a transcription.

    Two layouts are read.
    With a ``TRS-meta`` tier,
    the TextGrid is in the lossless layout described in the module docstring:
    only the authoritative tiers are read,
    and the derived ones are checked against them when present.
    Without it, the TextGrid is in the legacy layout
    (``transcription`` plus the optional ``speaker`` / ``sex`` / ``NE`` tiers), which is lossy;
    see [`_legacy_to_transcription`][trsproc.conversion._legacy_to_transcription].

    Args:
        textgrid: The TextGrid, in either layout.
        file_path: Path of the TextGrid, used to name the transcription.

    Returns:
        The transcription, its file path set to the ``.trs`` counterpart of
        ``file_path``.

    Raises:
        ConversionError: If the layout is incomplete or inconsistent.
        MissingTierError: If a legacy TextGrid has no ``transcription`` interval tier.
    """
    meta_tier = textgrid.get_tier(META_TIER)
    if meta_tier is None:
        return _legacy_to_transcription(textgrid, Path(file_path))
    if not isinstance(meta_tier, IntervalTier) or len(meta_tier.intervals) != 1:
        raise ConversionError(f"{META_TIER} tier must hold exactly one interval")
    meta = decode_meta(meta_tier.intervals[0].text)
    speakers = {speaker.id: speaker for speaker in meta.speakers}
    topics = {topic.id: topic for topic in meta.topics}

    authoritative_tiers = {}
    for name in AUTHORITATIVE_TIERS:
        tier = textgrid.get_tier(name)
        if not isinstance(tier, IntervalTier):
            raise ConversionError(f"missing {name} tier: the lossless layout is incomplete")
        authoritative_tiers[name] = tier
    transcription_tier, turn_tier, section_tier = (
        authoritative_tiers[name] for name in AUTHORITATIVE_TIERS
    )

    # decoded TRS turns and sections, keyed by the index of their interval
    trs_turns: dict[int, TRSTurn] = {}
    sections: dict[int, TRSSection] = {}
    section_of_turn: dict[int, int] = {}
    turns: list[SpeechTurn] = []
    # Both tiers and the lookups follow the file order: the searches never go back.
    turn_cursor = section_cursor = 0
    for interval in transcription_tier.intervals:
        if not interval.text.strip():
            continue
        turn_index = _containing(turn_tier.intervals, interval.xmin, turn_cursor)
        if turn_index is None:
            raise ConversionError(
                f"{TRANSCRIPTION_TIER} interval [{interval.xmin}, {interval.xmax}] "
                f"does not belong to any {TURN_TIER} interval"
            )
        turn_cursor = turn_index
        if turn_index not in trs_turns:
            turn_interval = turn_tier.intervals[turn_index]
            section_index = _containing(section_tier.intervals, turn_interval.xmin, section_cursor)
            if section_index is None or not section_tier.intervals[section_index].text.strip():
                raise ConversionError(
                    f"{TURN_TIER} interval [{turn_interval.xmin}, {turn_interval.xmax}] "
                    f"does not belong to any {SECTION_TIER} interval"
                )
            section_cursor = section_index
            if section_index not in sections:
                sections[section_index] = _decode_section(
                    section_tier.intervals[section_index], topics
                )
            section_of_turn[turn_index] = section_index
            trs_turns[turn_index] = _decode_turn(turn_interval, speakers)
        trs_turn = trs_turns[turn_index]
        turns.append(
            SpeechTurn(
                start=interval.xmin,
                end=trs_turn.end,
                speakers=trs_turn.speakers,
                content=decode_content(interval.text, trs_turn.speakers, meta.inline),
                trs_turn=trs_turn,
                trs_section=sections[section_of_turn[turn_index]],
            )
        )
    # The end of a segment is the start of the next one inside the same turn
    # (intervals of a tier are ordered and overlap free, the parser checks it).
    for previous, following in zip(turns, turns[1:], strict=False):
        if previous.trs_turn is following.trs_turn:
            previous.end = following.start

    # Turns and sections without any text cannot be represented
    for index, interval in enumerate(turn_tier.intervals):
        if interval.text.strip() and index not in section_of_turn:
            _warn(
                f"{TURN_TIER} interval [{interval.xmin}, {interval.xmax}] "
                "holds no text and is dropped"
            )
    used_sections = set(section_of_turn.values())
    for index, interval in enumerate(section_tier.intervals):
        if interval.text.strip() and index not in used_sections:
            _warn(
                f"{SECTION_TIER} interval [{interval.xmin}, {interval.xmax}] "
                "holds no turn and is dropped"
            )

    transcription = Transcription(
        trs_file_path=Path(file_path).with_suffix(".trs"),
        speakers=meta.speakers,
        topics=meta.topics,
        turns=turns,
        trs_episode=meta.episode,
        trs_trans=meta.trans,
    )
    _check_derived_tiers(textgrid, transcription_to_textgrid(transcription, meta.inline))
    for tier in textgrid.tiers:
        if tier.name not in (*AUTHORITATIVE_TIERS, *DERIVED_TIERS, META_TIER):
            _warn(f"tier {tier.name!r} is not part of the layout and is ignored")
    return transcription


def _check_derived_tiers(textgrid: TextGrid, expected: TextGrid) -> None:
    """Check the derived tiers of a TextGrid against what the authoritative tiers imply."""
    expected_tiers = {tier.name: tier for tier in expected.tiers}
    for name in DERIVED_TIERS:
        tier = textgrid.get_tier(name)
        if tier is None:
            continue
        if not isinstance(tier, IntervalTier):
            raise ConversionError(f"{name} tier must be an interval tier")
        if not any(interval.text for interval in tier.intervals):
            continue  # a cleared tier: the user opted out of this view
        wanted = expected_tiers[name]
        if [(i.xmin, i.xmax) for i in tier.intervals] != [
            (i.xmin, i.xmax) for i in wanted.intervals
        ]:
            raise ConversionError(
                f"{name} tier does not follow the layout of the {TRANSCRIPTION_TIER} tier; "
                "edit the authoritative tiers, or clear or delete this tier"
            )
        for interval, wanted_interval in zip(tier.intervals, wanted.intervals, strict=False):
            if interval.text != wanted_interval.text:
                raise ConversionError(
                    f"{name} tier interval [{interval.xmin}, {interval.xmax}] "
                    f"holds {interval.text!r} "
                    f"but the authoritative tiers imply {wanted_interval.text!r}; "
                    "edit the authoritative tiers, or clear or delete this tier"
                )
