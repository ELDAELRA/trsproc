import re
from pathlib import Path

import pytest

from trsproc.conversion import (
    ConversionError,
    decode_content,
    decode_meta,
    encode_content,
    encode_meta,
)
from trsproc.models import (
    Background,
    Comment,
    Event,
    Speaker,
    SpeechTurnElement,
    Topic,
    Transcription,
    TRSEpisode,
    TRSTrans,
    Utterance,
    Vocal,
)

spk1 = Speaker(id="spk1", name="fs1", type="female")
spk2 = Speaker(id="spk2", name="ms1", type="male")
SINGLE, OVERLAP = [spk1], [spk1, spk2]


def u1(text: str) -> Utterance:
    return Utterance(text=text, speaker=spk1)


def u2(text: str) -> Utterance:
    return Utterance(text=text, speaker=spk2)


def unknown(text: str) -> Utterance:
    return Utterance(text=text, speaker=None)


PRONOUNCE = Event(desc="pi", type="pronounce", extent="instantaneous")
NONTRANS = Event(desc="nontrans", type="noise", extent="instantaneous")

# Contents shaped like the ones the TRS parser produces: non-empty normalised texts.
CONTENTS: list[list[SpeechTurnElement]] = [
    [],
    [u1("hello")],
    [u1("a b"), u1("c")],  # adjacent utterances, same speaker
    [u1("x"), u2("y"), u1("z")],
    [unknown("x")],
    [u1("word"), PRONOUNCE, u1("word")],
    [NONTRANS],
    [
        Event(desc="en", type="language", extent="begin"),
        u1("After effecting"),
        Event(desc="en", type="language", extent="end"),
    ],
    [
        Event(desc="loc", type="entities", extent="begin"),
        u1("Lyon"),
        Event(desc="loc", type="entities", extent="end"),
    ],
    [Event(desc="pi", type="pronounce", extent="previous")],  # one field off: no short form
    [Event(desc="pi")],
    [Event(desc="nontrans", type="noise")],
    [Event()],  # every attribute left out
    [Event(type="noise")],
    [Event(desc="New York")],
    [Event(desc='say "hi"')],
    [Event(desc="[x]")],
    [Event(desc="")],
    [Event(desc="en-", type="language", extent="begin")],
    [Event(desc="", type="language", extent="begin")],
    [Comment(desc="laughs"), Vocal(desc="laughs")],
    [Comment(desc=""), Vocal(desc="")],
    [Background(time=1.5, type="noise", level="off")],
    [Background(time=1e-05, type="music")],
    [u1("a [b] c")],
    [u1("[[x]] and a lone ]")],
    [u1('He said "hi"')],
    [u1("l'été café — 日本語")],
    [u1("a < b & c > d")],
    [
        Comment(desc="start"),
        u1("one"),
        PRONOUNCE,
        u1("two"),
        Background(time=2.0, type="music", level="soft"),
    ],
]


def names_second_speaker(content: list[SpeechTurnElement]) -> bool:
    return any(isinstance(e, Utterance) and e.speaker is spk2 for e in content)


# Every content with both speaker sets, except those naming the second speaker.
CASES = [
    (content, speakers)
    for content in CONTENTS
    for speakers in (SINGLE, OVERLAP)
    if speakers is OVERLAP or not names_second_speaker(content)
]


@pytest.mark.parametrize("inline", ["markers", "xml"])
@pytest.mark.parametrize(("content", "turn_speakers"), CASES, ids=range(len(CASES)))
def test_content_round_trip(content, turn_speakers, inline):
    text = encode_content(content, turn_speakers, inline)
    assert decode_content(text, turn_speakers, inline) == content


@pytest.mark.parametrize("inline", ["markers", "xml"])
def test_blank_content(inline):
    assert encode_content([], SINGLE, inline) == ""
    assert decode_content("  \n ", SINGLE, inline) == []


# ---- markers mode ------------------------------------------------------------


@pytest.mark.parametrize(
    ("element", "marker"),
    [
        (PRONOUNCE, "[pronpi]"),
        (NONTRANS, "[nontrans]"),
        (Event(desc="en", type="language", extent="begin"), "[lang=en-]"),
        (Event(desc="en", type="language", extent="end"), "[-lang=en]"),
        (Event(desc="loc", type="entities", extent="begin"), "[ent=loc-]"),
        (Event(desc="loc", type="entities", extent="end"), "[-ent=loc]"),
        (Event(desc="en-", type="language", extent="begin"), "[lang=en--]"),
        (
            Event(desc="pi", type="pronounce", extent="previous"),
            "[Event desc=pi type=pronounce extent=previous]",
        ),
        (Event(desc="pi"), "[Event desc=pi]"),
        (Event(), "[Event]"),
        (Event(type="noise"), "[Event type=noise]"),
        (Event(desc=""), "[Event]"),
        (Event(desc="New York"), '[Event desc="New York"]'),
        (Event(desc='say "hi"'), '[Event desc="say ""hi"""]'),
        (Event(desc="[x]"), '[Event desc="[x]"]'),
        (Event(desc="", type="language", extent="begin"), "[Event type=language extent=begin]"),
        (Comment(desc="laughs"), "[Comment desc=laughs]"),
        (Comment(desc=""), '[Comment desc=""]'),  # desc is required: written even when empty
        (Vocal(desc="laughs"), "[Vocal desc=laughs]"),
        (
            Background(time=1.5, type="noise", level="off"),
            "[Background time=1.5 type=noise level=off]",
        ),
        (Background(time=1e-05, type="music"), "[Background time=1e-05 type=music]"),
    ],
)
def test_marker_forms(element, marker):
    assert encode_content([element], SINGLE) == marker
    assert decode_content(marker, SINGLE) == [element]


def test_literal_brackets_are_doubled():
    assert encode_content([u1("a [b] c")], SINGLE) == "a [[b]] c"
    assert decode_content("a [[b]] c", SINGLE) == [u1("a [b] c")]
    # a lone "]" in literal context is literal (hand typed); "[" must be doubled
    assert decode_content("x ] y", SINGLE) == [u1("x ] y")]


def test_who_markers():
    assert encode_content([u1("x")], SINGLE) == "x"
    assert encode_content([u2("x")], OVERLAP) == "[Who nb=2] x"
    assert encode_content([unknown("x")], SINGLE) == "[Who] x"
    assert encode_content([unknown("x")], OVERLAP) == "x"
    assert encode_content([u1("a"), u1("b")], SINGLE) == "a [Who nb=1] b"
    assert encode_content([u1("a"), u1("b")], OVERLAP) == "[Who nb=1] a [Who nb=1] b"


def test_who_out_of_range_gives_unknown_speaker():
    assert decode_content("[Who nb=9] x", SINGLE) == [unknown("x")]


def test_whitespace_between_markers_is_insignificant():
    assert decode_content("[pronpi]\n\n  hello   world  [-lang=en]", SINGLE) == [
        PRONOUNCE,
        u1("hello world"),
        Event(desc="en", type="language", extent="end"),
    ]


def test_marker_values_may_hold_brackets_and_equals():
    assert decode_content('[Event desc="a ] b" type="noise"]', SINGLE) == [
        Event(desc="a ] b", type="noise")
    ]
    assert decode_content("[Event desc=a=b]", SINGLE) == [Event(desc="a=b")]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("[Event", "unterminated marker"),
        ("[Foo desc=x]", "unknown marker"),
        ("[]", "malformed marker"),
        ("[Event foo=x]", "unknown attribute(s) ['foo'] in Event"),
        ("[Event desc=a desc=b]", "malformed attribute 'desc=b'"),
        ("[Event desc=x desc=y]", "malformed attribute"),
        ("[Event type=loud]", "invalid value 'loud' for field 'type'"),
        ("[Event extent=begin extent=end]", "malformed attribute"),
        ("[Background type=noise]", "missing attribute(s) ['time']"),
        ("[Background time=x type=noise]", "invalid number 'x' for field 'time'"),
        ("[Who nb=x]", "invalid speaker index 'x'"),
        ("[Who foo=1]", "unknown attribute(s) ['foo'] in Who"),
        ('[Event desc="x]', "unterminated marker"),
        ("[lang=en]", "malformed marker"),
        ('[Event desc="a" "b"]', "malformed marker"),
    ],
)
def test_bad_markers(text, message):
    with pytest.raises(ConversionError, match=re.escape(message)):
        decode_content(text, SINGLE)


def test_speaker_outside_the_turn():
    with pytest.raises(ConversionError, match="does not belong to the turn"):
        encode_content([u2("x")], SINGLE)


# ---- xml mode ----------------------------------------------------------------


def test_xml_forms():
    content = [
        Event(desc="loc", type="entities", extent="begin"),
        u1("Lyon < &"),
        Event(desc="loc", type="entities", extent="end"),
    ]
    assert (
        encode_content(content, SINGLE, "xml")
        == '<Event desc="loc" type="entities" extent="begin"/> Lyon &lt; &amp; '
        '<Event desc="loc" type="entities" extent="end"/>'
    )
    assert encode_content([Event()], SINGLE, "xml") == "<Event/>"
    assert encode_content([Comment(desc="")], SINGLE, "xml") == '<Comment desc=""/>'
    assert encode_content([u1("a [b] c")], SINGLE, "xml") == "a [b] c"


def test_xml_who_and_adjacent_utterances():
    assert encode_content([u1("x")], SINGLE, "xml") == "x"
    assert encode_content([u2("x")], OVERLAP, "xml") == '<Who nb="2"/> x'
    assert encode_content([unknown("x")], SINGLE, "xml") == "<Who/> x"
    assert encode_content([unknown("x")], OVERLAP, "xml") == "x"
    assert encode_content([u1("a"), u1("b")], SINGLE, "xml") == 'a <Who nb="1"/> b'


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ('<Sync time="1"/>', "unexpected element <Sync>"),
        ("<Foo/>", "unexpected element <Foo>"),
        ("<b>x</b>", "unexpected element <b>"),
        ("<Event type=loud/>", "invalid XML fragment"),
        ("<Event", "invalid XML fragment"),
        ('<Event foo="x"/>', "unknown attribute(s) ['foo'] in Event"),
        ('<Event type="loud"/>', "invalid value 'loud' for field 'type'"),
        ('<Who nb="x"/>', "invalid speaker index 'x'"),
    ],
)
def test_bad_xml(text, message):
    with pytest.raises(ConversionError, match=re.escape(message)):
        decode_content(text, SINGLE, "xml")


def test_xml_mode_keeps_xml_looking_text():
    content = [u1("<not a tag> & ok")]
    assert decode_content(encode_content(content, SINGLE, "xml"), SINGLE, "xml") == content


def test_unknown_inline_mode():
    with pytest.raises(ConversionError, match="unknown inline mode"):
        encode_content([], SINGLE, "html")
    with pytest.raises(ConversionError, match="unknown inline mode"):
        decode_content("", SINGLE, "html")


# ---- TRS-meta ----------------------------------------------------------------

HEADER = "[trsproc]\nformat = lossless\nversion = 1\ninline = markers"


def sample_transcription() -> Transcription:
    return Transcription(
        trs_file_path=Path("en_test.trs"),
        speakers=[
            Speaker(
                id="spk1",
                name="fs1",
                type="female",
                dialect="native",
                check="no",
                scope="local",
            ),
            spk2,
            Speaker(id="spk3", name="a = b"),
        ],
        topics=[Topic(id="t1", desc="topic = one"), Topic(id="t2")],
        turns=[],
        trs_episode=TRSEpisode(program="News", air_date="231218"),
        trs_trans=TRSTrans.model_validate(
            {"audio_filename": "en_test", "scribe": "line1\nline2 \\ end", "xml:lang": "en"}
        ),
    )


def test_meta_text_form():
    meta = encode_meta(sample_transcription(), "xml")
    assert meta == "\n".join(
        [
            "[trsproc]",
            "format = lossless",
            "version = 1",
            "inline = xml",
            "",
            "[Trans]",
            "audio_filename = en_test",
            "scribe = line1\\nline2 \\\\ end",
            "xml:lang = en",
            "",
            "[Episode]",
            "program = News",
            "air_date = 231218",
            "",
            "[Speaker]",
            "id = spk1",
            "name = fs1",
            "type = female",
            "dialect = native",
            "check = no",
            "scope = local",
            "",
            "[Speaker]",
            "id = spk2",
            "name = ms1",
            "type = male",
            "",
            "[Speaker]",
            "id = spk3",
            "name = a = b",
            "",
            "[Topic]",
            "id = t1",
            "desc = topic = one",
            "",
            "[Topic]",
            "id = t2",
        ]
    )


@pytest.mark.parametrize("inline", ["markers", "xml"])
def test_meta_round_trip(inline):
    transcription = sample_transcription()
    meta = decode_meta(encode_meta(transcription, inline))
    assert meta.inline == inline
    assert meta.trans == transcription.trs_trans
    assert meta.episode == transcription.trs_episode
    assert meta.speakers == transcription.speakers
    assert meta.topics == transcription.topics


def test_meta_minimal_round_trip():
    text = encode_meta(
        Transcription(
            trs_file_path=Path("x.trs"),
            speakers=[],
            topics=[],
            turns=[],
            trs_episode=TRSEpisode(),
            trs_trans=TRSTrans(),
        )
    )
    assert text == f"{HEADER}\n\n[Trans]\n\n[Episode]"
    assert decode_meta(text) == decode_meta(HEADER)


@pytest.mark.parametrize("field", ["type", "dialect", "check", "scope"])
def test_meta_rejects_invalid_enums(field):
    text = f"{HEADER}\n\n[Speaker]\nid = s\nname = n\n{field} = bogus"
    message = f"invalid value 'bogus' for field '{field}'"
    with pytest.raises(ConversionError, match=re.escape(message)):
        decode_meta(text)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("", "must start with the [trsproc] section"),
        ("[Trans]\naudio_filename = x", "must start with the [trsproc] section"),
        ("[trsproc]\nformat = other\nversion = 1\ninline = markers", "unsupported format 'other'"),
        ("[trsproc]\nformat = lossless\nversion = 2\ninline = markers", "unsupported version '2'"),
        ("[trsproc]\nformat = lossless\nversion = 1", "missing inline mode"),
        ("[trsproc]\nformat = lossless\nversion = 1\ninline = html", "unknown inline mode 'html'"),
        (f"{HEADER}\nfoo = 1", "unknown key(s) ['foo']"),
        (f"{HEADER}\n\n[Lang]", "unknown section [Lang]"),
        ("format = lossless\nversion = 1\ninline = markers", "malformed record"),
        (f"{HEADER}\n\n[Trans]\na = 1", "unknown attribute(s) ['a']"),
        (f"{HEADER}\n\n[Trans]\nversion = 1\nversion = 2", "duplicate key 'version'"),
        (f"{HEADER}\n\n[Trans]\n\n[Trans]", "duplicate section [Trans]"),
        (f"{HEADER}\n\n[Speaker]\nid = s", "missing attribute(s) ['name']"),
        (f"{HEADER}\n\n[Trans]\nscribe = a\\tb", "unknown escape sequence"),
    ],
)
def test_bad_meta(text, message):
    with pytest.raises(ConversionError, match=re.escape(message)):
        decode_meta(text)


def test_meta_errors_carry_the_line_number():
    message = "TRS-meta line 6: unknown section [Lang]"
    with pytest.raises(ConversionError, match=re.escape(message)):
        decode_meta(f"{HEADER}\n\n[Lang]\n")
