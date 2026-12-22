import csv
from pathlib import Path

from lxml import etree

from trsproc.dtd import XML_LANG_ATTRIB, _load_dtd
from trsproc.models import (
    IntervalTier,
    PointTier,
    TextGrid,
    TextGridTier,
    Transcription,
    TrsprocModel,
    Utterance,
)
from trsproc.named_entities import NamedEntity
from trsproc.sampling import SampledSegment
from trsproc.stats import TranscriptionStats


def to_xml_attribs(model: TrsprocModel, exclude: set[str] | None = None) -> dict[str, str]:
    """Helper function to convert supported types to str for xml serialization"""
    dump = model.model_dump(exclude_none=True, exclude=exclude, by_alias=True)
    attribs = {}
    for key, value in dump.items():
        attrib_key = XML_LANG_ATTRIB if key == "xml:lang" else key
        if isinstance(value, float):
            attribs[attrib_key] = str(value)
        elif isinstance(value, str):
            attribs[attrib_key] = value
        else:
            raise TypeError(f"Unknow type for xml attribute : {key} : {type(value)} : {dump}")
    return attribs


def write_trs(transcription: Transcription, file_name: str | Path) -> None:
    dtd = _load_dtd()
    root = etree.Element("Trans", to_xml_attribs(transcription.trs_trans))
    if transcription.speakers:
        speakers_elem = etree.SubElement(root, "Speakers")
        for speaker in transcription.speakers:
            etree.SubElement(speakers_elem, "Speaker", to_xml_attribs(speaker))
    if transcription.topics:
        topics_elem = etree.SubElement(root, "Topics")
        for topic in transcription.topics:
            etree.SubElement(topics_elem, "Topic", to_xml_attribs(topic))

    episode_elem = etree.SubElement(root, "Episode", to_xml_attribs(transcription.trs_episode))

    if not transcription.turns:
        dtd.assertValid(root)
        xml = etree.tostring(
            root,
            pretty_print=True,
            xml_declaration=True,
            encoding="utf-8",
            doctype='<!DOCTYPE Trans SYSTEM "trans-14.dtd">',
        )
        with open(file_name, "wb") as out_stream:
            out_stream.write(xml)
        return

    rolling_trs_section = transcription.turns[0].trs_section
    rolling_trs_turn = transcription.turns[0].trs_turn
    section_elem = None
    turn_elem = None
    for speech_turn in transcription.turns:
        if section_elem is None or speech_turn.trs_section is not rolling_trs_section:
            rolling_trs_section = speech_turn.trs_section
            section_attribs = to_xml_attribs(rolling_trs_section, exclude={"topics"})
            if rolling_trs_section.topics:
                section_attribs["topic"] = " ".join(
                    topic.id for topic in rolling_trs_section.topics
                )
            section_elem = etree.SubElement(episode_elem, "Section", section_attribs)
        if turn_elem is None or speech_turn.trs_turn is not rolling_trs_turn:
            rolling_trs_turn = speech_turn.trs_turn
            turn_attribs = to_xml_attribs(rolling_trs_turn, exclude={"speakers"})
            if rolling_trs_turn.speakers:
                turn_attribs["speaker"] = " ".join(
                    speaker.id for speaker in rolling_trs_turn.speakers
                )
            turn_elem = etree.SubElement(section_elem, "Turn", turn_attribs)
            # Speaker of the text written so far in this TRS turn. Without a Who marker,
            # the text of a turn is the first speaker's when there is only one,
            # and of an unknown speaker otherwise (as in the parser).
            current_speaker = (
                rolling_trs_turn.speakers[0] if len(rolling_trs_turn.speakers) == 1 else None
            )

        last_tag = etree.SubElement(turn_elem, "Sync", time=str(speech_turn.start))
        previous_is_utterance = False
        for tag in speech_turn.content:
            if isinstance(tag, Utterance):
                # Each utterance needs a tag of its own to hold its text:
                # the text goes into the tail of the last tag,
                # and two utterances in a row would otherwise overwrite each other.
                # A Who marker marks the speaker changes;
                # the DTD makes nb mandatory, so an unknown speaker is written as nb="0",
                # which no turn can hold (as in the parser, speakers are numbered from 1).
                if previous_is_utterance or tag.speaker is not current_speaker:
                    known = [speaker is tag.speaker for speaker in rolling_trs_turn.speakers]
                    nb = str(known.index(True) + 1) if True in known else "0"
                    last_tag = etree.SubElement(turn_elem, "Who", nb=nb)
                current_speaker = tag.speaker
                previous_is_utterance = True
                last_tag.tail = tag.text
            else:
                last_tag = etree.SubElement(turn_elem, tag.__class__.__name__, to_xml_attribs(tag))
                previous_is_utterance = False

    dtd.assertValid(root)
    xml = etree.tostring(
        root,
        pretty_print=True,
        xml_declaration=True,
        encoding="utf-8",
        doctype='<!DOCTYPE Trans SYSTEM "trans-14.dtd">',
    )
    with open(file_name, "wb") as out_stream:
        out_stream.write(xml)


# ---- TextGrid (Praat) ----------------------------------------------------------
# Writing of Praat TextGrid files, in the long text format.
# The functions above write TRS files, the ones below tabular files.
# TextGrids are read by `trsproc.textgrid_parser`.


def _quote(text: str) -> str:
    """Escape a string the Praat way: inner quotes are doubled.

    Newlines are kept as they are, so a string holding one is written over
    several lines, as Praat writes it.
    """
    return text.replace('"', '""')


def _tier_lines(tier_number: int, tier: TextGridTier) -> list[str]:
    """Return the lines of one tier in the long format, under `item [n]:`.

    A point tier is declared as "TextTier", the name Praat writes;
    the reader accepts "PointTier" as well.
    A time is written by `f"{time}"`,
    which gives the shortest text that reads back as the very same float (`0.5`, `1e-05`).
    """
    # One more tab per nesting level: the tier header, its fields, the item
    # headers, the fields of an item.
    lines = [
        f"\titem [{tier_number}]:",
        f'\t\tclass = "{"IntervalTier" if isinstance(tier, IntervalTier) else "TextTier"}"',
        f'\t\tname = "{_quote(tier.name)}"',
        f"\t\txmin = {tier.xmin}",
        f"\t\txmax = {tier.xmax}",
    ]
    if isinstance(tier, IntervalTier):
        lines.append(f"\t\tintervals: size = {tier.size}")
        for interval_number, interval in enumerate(tier.intervals, start=1):
            lines += [
                f"\t\t\tintervals [{interval_number}]:",
                f"\t\t\t\txmin = {interval.xmin}",
                f"\t\t\t\txmax = {interval.xmax}",
                f'\t\t\t\ttext = "{_quote(interval.text)}"',
            ]
    elif isinstance(tier, PointTier):
        lines.append(f"\t\tpoints: size = {tier.size}")
        for point_number, point in enumerate(tier.points, start=1):
            lines += [
                f"\t\t\tpoints [{point_number}]:",
                f"\t\t\t\tnumber = {point.number}",
                f'\t\t\t\tmark = "{_quote(point.mark)}"',
            ]
    else:
        raise TypeError(f"Unsupported tier type: {type(tier).__name__}")
    return lines


def write_textgrid(textgrid: TextGrid, file_path: str | Path) -> None:
    """Write a TextGrid to disk in the Praat long (fully keyed) text format.

    The output is deterministic: tiers, items and fields are always written in
    the same order, and times use the shortest representation that reads back
    as the very same float. Strings holding newlines are written verbatim
    across several lines, as Praat does.
    The line endings are `\n` on every platform.

    Args:
        textgrid: The TextGrid to write.
        file_path: Destination path, encoded as UTF-8 without BOM (Byte order mark).

    Raises:
        TypeError: If a tier is neither an interval nor a point tier.
    """
    # The header every long format TextGrid starts with.
    # `tiers? <exists>` and `item []:` are fixed markers of the format,
    # not key = value pairs.
    lines = [
        'File type = "ooTextFile"',
        'Object class = "TextGrid"',
        "",
        f"xmin = {textgrid.xmin}",
        f"xmax = {textgrid.xmax}",
        "tiers? <exists>",
        f"size = {textgrid.size}",
        "item []:",
    ]
    for tier_number, tier in enumerate(textgrid.tiers, start=1):
        lines += _tier_lines(tier_number, tier)
    # `newline` keeps the line endings from following the platform:
    # the file is the same on Windows, where text mode would otherwise write "\r\n".
    Path(file_path).write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def write_nes_to_tsv(entities: list[NamedEntity], file_path: Path) -> None:
    with open(file_path, "w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, delimiter="\t")
        if entities:
            writer.writerow(entities[0].model_dump().keys())
            for i, ent in enumerate(entities):
                ent.ne_rank = i + 1
                writer.writerow(ent.model_dump().values())


def write_sampled_segments_to_tsv(segments: list[SampledSegment], file_path: Path) -> None:
    """Write sampled segments to a TSV file for validation."""
    with open(file_path, "w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, delimiter="\t")
        if segments:
            writer.writerow(segments[0].model_dump(by_alias=True).keys())
            for seg in segments:
                writer.writerow(seg.model_dump(by_alias=True).values())


def write_stats_to_tsv(stats: list[TranscriptionStats], file_path: Path, delimiter: str) -> None:
    with open(file_path, "w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, delimiter=delimiter)
        if stats:
            writer.writerow(stats[0].model_dump().keys())
            for stat in stats:
                writer.writerow(stat.model_dump().values())
