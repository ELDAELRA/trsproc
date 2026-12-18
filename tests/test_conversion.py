import codecs
import re
from pathlib import Path

import pytest
from lxml.etree import DocumentInvalid

from trsproc.conversion import (
    ConversionError,
    decode_content,
    textgrid_to_transcription,
    transcription_to_textgrid,
)
from trsproc.models import (
    Background,
    Comment,
    Event,
    IntervalTier,
    MissingTierError,
    PointTier,
    Speaker,
    TextGrid,
    TextGridInterval,
    TRSSection,
    TRSTrans,
    Utterance,
    Vocal,
)
from trsproc.new_parser import parse_trs_file
from trsproc.textgrid_parser import parse_textgrid_file
from trsproc.writing import write_textgrid, write_trs

DATA = Path(__file__).parent / "data"
MODES = ("markers", "xml")


def fixtures() -> list:
    """Every TRS fixture: each one must be readable by the parser.

    A few inputs (lang, tg, tsv) declare the same speaker id twice on purpose.
    The DTD rejects them, so there is nothing to convert: they are kept as skipped.
    """
    readable, rejected = [], []
    for path in sorted(DATA.rglob("*.trs")):
        try:
            parse_trs_file(path)
        except DocumentInvalid:
            rejected.append(path)
        else:
            readable.append(path)
    assert readable
    return readable + [
        pytest.param(
            path,
            id=str(path.relative_to(DATA)),
            marks=pytest.mark.skip(reason="rejected by the DTD (duplicate speaker id)"),
        )
        for path in rejected
    ]


FIXTURES = fixtures()


# Fields left out when two models are compared.
# They depend on the location of the TRS file, not on its content:
# `trs_file_path` is where the file was read from
# `audio_file_path` is the audio file looked up next to it (also on every turn).
WITHOUT_PATHS = {
    "trs_file_path": True,
    "audio_file_path": True,
    "turns": {"__all__": {"audio_file_path"}},
}


def dump(transcription) -> dict:
    return transcription.model_dump(exclude=WITHOUT_PATHS)


def load(trs: str, tmp_path: Path, name: str = "sample.trs"):
    path = tmp_path / name
    path.write_text(trs, encoding="utf-8")
    return parse_trs_file(path)


def intervals(textgrid: TextGrid, tier: str) -> list[tuple[float, float, str]]:
    return [(i.xmin, i.xmax, i.text) for i in textgrid.get_tier(tier).intervals]


# ---- R1: model equivalence over every fixture --------------------------------


@pytest.mark.parametrize("inline", MODES)
@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: str(p.relative_to(DATA)))
def test_r1_fixtures_round_trip(path, inline):
    transcription = parse_trs_file(path)
    back = textgrid_to_transcription(transcription_to_textgrid(transcription, inline), path)
    assert dump(back) == dump(transcription)


@pytest.mark.parametrize("inline", MODES)
def test_r1_through_files(tmp_path, inline):
    source = DATA / "misc" / "transcriber_test.trs"
    transcription = parse_trs_file(source)
    textgrid = transcription_to_textgrid(transcription, inline)
    write_textgrid(textgrid, tmp_path / "sample.TextGrid")
    back = textgrid_to_transcription(parse_textgrid_file(tmp_path / "sample.TextGrid"), source)
    assert dump(back) == dump(transcription)


@pytest.mark.parametrize("path", FIXTURES, ids=lambda p: str(p.relative_to(DATA)))
def test_r1_written_back_to_a_trs_file(path, tmp_path):
    """The model is not the end of the road: the TRS file written from it reads
    back the same, directly and after a pass through a TextGrid."""
    transcription = parse_trs_file(path)
    through = textgrid_to_transcription(transcription_to_textgrid(transcription), path)
    for written in (transcription, through):
        output = tmp_path / "sample.trs"
        write_trs(written, output)
        assert dump(parse_trs_file(output)) == dump(transcription)


# ---- TextGrids saved by Praat ------------------------------------------------


def test_textgrid_saved_by_praat(tmp_path):
    """Praat rewrites the file its own way (space indents, trailing spaces, `0`
    for `0.0`) and keeps the multi-line TRS-meta: the model is still the same."""
    saved = DATA / "misc" / "vsi_test_praat.TextGrid"
    raw = saved.read_text(encoding="utf-8")
    assert raw.splitlines()[3] == "xmin = 0 "  # not what trsproc writes
    back = textgrid_to_transcription(parse_textgrid_file(saved), tmp_path / "vsi_test.trs")
    source = parse_trs_file(DATA / "vsi" / "input" / "vsi_test.trs")
    assert dump(back) == dump(source)


def test_textgrid_edited_in_praat(tmp_path):
    """A text typed at the end of an interval in Praat comes back as typed.

    The sample was saved from the `markers` inline mode, the other one from `xml`:
    a file saved by Praat is read in both modes.
    """
    edited = DATA / "misc" / "vsi_test_praat_edited.TextGrid"
    back = textgrid_to_transcription(parse_textgrid_file(edited), tmp_path / "vsi_test.trs")
    source = parse_trs_file(DATA / "vsi" / "input" / "vsi_test.trs")

    def texts(transcription) -> list[str]:
        return [
            u.text for turn in transcription.turns for u in turn.content if isinstance(u, Utterance)
        ]

    assert [text for text in texts(back) if text not in texts(source)] == ["test"]
    assert [text for text in texts(source) if text not in texts(back)] == []


# ---- synthetic samples -------------------------------------------------------

SYNTHETIC = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE Trans SYSTEM "trans-14.dtd">
<Trans scribe="trsproc_test" audio_filename="en_test" version="4" version_date="231218">
  <Speakers>
    <Speaker id="spk1" name="fs one" check="no" type="female" dialect="native" scope="local"/>
    <Speaker id="spk2" name="fs one" type="male"/>
    <Speaker id="spk3" name="fs  three" accent="x"/>
  </Speakers>
  <Topics>
    <Topic id="to1" desc="topic = one"/>
    <Topic id="to2" desc=""/>
  </Topics>
  <Episode program="News" air_date="231218">
    <Section type="report" topic="to1" startTime="0" endTime="24">
      <Turn speaker="spk1 spk1" mode="spontaneous" fidelity="high" channel="studio"
            startTime="0" endTime="20">
        <Sync time="1"/> hello <Event desc="pi" type="pronounce" extent="instantaneous"/>
        <Sync time="4.789"/>
        <Event desc="en" type="language" extent="begin"/> After
        <Event desc="en" type="language" extent="end"/>
        <Background time="5" type="music" level="off"/> <Comment desc="laughs"/>
        <Vocal desc="sigh"/>
        <Event desc="rire" type="noise" extent="previous"/> <Sync time="9.563"/>
        <Who nb="7"/> unknown <Who nb="3"/> three
      </Turn>
      <Turn startTime="20" endTime="24">
        <Sync time="20"/> <Event desc="loc" type="entities" extent="begin"/> Lyon
        <Event desc="loc" type="entities" extent="end"/>
      </Turn>
    </Section>
    <Section type="nontrans" startTime="26" endTime="30">
      <Turn speaker="spk2" startTime="26" endTime="30"><Sync time="27"/> [nontrans] a [b]</Turn>
    </Section>
  </Episode>
</Trans>
"""


@pytest.mark.parametrize("inline", MODES)
def test_r1_synthetic(tmp_path, inline):
    transcription = load(SYNTHETIC, tmp_path)
    assert len(transcription.turns) == 5
    back = textgrid_to_transcription(
        transcription_to_textgrid(transcription, inline), tmp_path / "x.TextGrid"
    )
    assert dump(back) == dump(transcription)


def test_layout_shape(tmp_path):
    transcription = load(SYNTHETIC, tmp_path)
    textgrid = transcription_to_textgrid(transcription)
    assert [tier.name for tier in textgrid.tiers] == [
        "transcription",
        "speaker",
        "sex",
        "NE",
        "TRS-section",
        "TRS-turn",
        "TRS-meta",
    ]
    assert (textgrid.xmin, textgrid.xmax) == (0.0, 30.0)
    assert all((tier.xmin, tier.xmax) == (0.0, 30.0) for tier in textgrid.tiers)
    assert intervals(textgrid, "transcription") == [
        (0.0, 1.0, ""),  # the first Sync is later than the turn start
        (1.0, 4.789, "hello [pronpi]"),
        (
            4.789,
            9.563,
            "[lang=en-] After [-lang=en] [Background time=5.0 type=music level=off] "
            "[Comment desc=laughs] [Vocal desc=sigh] [Event desc=rire type=noise extent=previous]",
        ),
        (9.563, 20.0, "unknown [Who] three"),  # both speakers are out of range
        (20.0, 24.0, "[ent=loc-] Lyon [-ent=loc]"),
        (24.0, 27.0, ""),  # gap between the turns, up to the first Sync of the next one
        (27.0, 30.0, "[[nontrans]] a [[b]]"),
    ]
    assert intervals(textgrid, "TRS-turn") == [
        (
            0.0,
            20.0,
            "spk1 spk1 mode=spontaneous fidelity=high channel=studio",
        ),  # the repeated speaker id is kept, in order
        (20.0, 24.0, ""),  # a turn without speaker attribute
        (24.0, 26.0, ""),
        (26.0, 30.0, "spk2"),
    ]
    assert intervals(textgrid, "TRS-section") == [
        (0.0, 24.0, "report to1"),
        (24.0, 26.0, ""),
        (26.0, 30.0, "nontrans"),
    ]
    assert [text for _, _, text in intervals(textgrid, "speaker")] == [
        "",
        "fs one fs one",
        "fs one fs one",
        "fs one fs one",
        "",
        "",
        "fs one",
    ]
    assert [text for _, _, text in intervals(textgrid, "sex")] == [
        "",
        "female female",
        "female female",
        "female female",
        "",
        "",
        "male",
    ]
    assert [text for _, _, text in intervals(textgrid, "NE")] == [
        "",
        "",
        "",
        "",
        "loc:Lyon_",
        "",
        "",
    ]
    meta = textgrid.get_tier("TRS-meta").intervals[0].text
    assert meta.startswith(
        "[trsproc]\nformat = lossless\nversion = 1\ninline = markers\n\n[Trans]\n"
    )
    assert "name = fs one" in meta and "name = fs  three" in meta  # names are no keys
    assert "desc = topic = one" in meta


EMPTY = SYNTHETIC.split("<Episode")[0] + '<Episode program="News"/></Trans>\n'


def test_empty_transcription(tmp_path):
    """No section at all: every tier holds one empty interval, the metadata stays."""
    transcription = load(EMPTY, tmp_path)
    textgrid = transcription_to_textgrid(transcription)
    assert (textgrid.xmin, textgrid.xmax) == (0.0, 0.0)
    assert all(
        len(tier.intervals) == 1 and tier.intervals[0].text == "" for tier in textgrid.tiers[:6]
    )
    back = textgrid_to_transcription(textgrid, tmp_path / "x.TextGrid")
    assert back.turns == []
    assert dump(back) == dump(transcription)


# ---- R2 fixpoint and R3 byte stability ---------------------------------------


@pytest.mark.parametrize("inline", MODES)
def test_r2_fixpoint(tmp_path, inline):
    transcription = load(SYNTHETIC, tmp_path)
    textgrid = transcription_to_textgrid(transcription, inline)
    back = textgrid_to_transcription(textgrid, tmp_path / "x.TextGrid")
    again = textgrid_to_transcription(
        transcription_to_textgrid(back, inline), tmp_path / "x.TextGrid"
    )
    assert dump(again) == dump(back)


@pytest.mark.parametrize("inline", MODES)
def test_r3_deterministic(tmp_path, inline):
    transcription = load(SYNTHETIC, tmp_path)
    first, second = (
        transcription_to_textgrid(transcription, inline),
        transcription_to_textgrid(transcription, inline),
    )
    assert first == second
    write_textgrid(first, tmp_path / "a.TextGrid")
    write_textgrid(second, tmp_path / "b.TextGrid")
    assert (tmp_path / "a.TextGrid").read_bytes() == (tmp_path / "b.TextGrid").read_bytes()


@pytest.mark.parametrize("inline", MODES)
def test_r1_write_back_trs(tmp_path, inline):
    """The TextGrid must not add any loss to the (older) TRS writer."""
    transcription = load(SYNTHETIC, tmp_path)
    back = textgrid_to_transcription(
        transcription_to_textgrid(transcription, inline), tmp_path / "x"
    )
    write_trs(back, tmp_path / "back.trs")
    write_trs(transcription, tmp_path / "direct.trs")
    assert dump(parse_trs_file(tmp_path / "back.trs")) == dump(
        parse_trs_file(tmp_path / "direct.trs")
    )
    # a file the TRS writer itself round trips keeps full equality through the TextGrid
    source = DATA / "misc" / "transcriber_test.trs"
    original = parse_trs_file(source)
    back = textgrid_to_transcription(transcription_to_textgrid(original, inline), source)
    write_trs(back, tmp_path / "transcriber.trs")
    assert dump(parse_trs_file(tmp_path / "transcriber.trs")) == dump(original)


def test_read_back_with_bom(tmp_path):
    """A BOM (byte order mark) is no part of the content: it is accepted."""
    transcription = load(SYNTHETIC, tmp_path)
    textgrid = transcription_to_textgrid(transcription)
    path = tmp_path / "bom.TextGrid"
    write_textgrid(textgrid, path)
    path.write_bytes(codecs.BOM_UTF8 + path.read_bytes())
    back = textgrid_to_transcription(parse_textgrid_file(path), path)
    assert dump(back) == dump(transcription)


# ---- write side errors -------------------------------------------------------


def test_overlapping_turns_are_rejected(tmp_path):
    """Overlapping turns cannot be told apart once written to a single tier."""
    transcription = load(SYNTHETIC, tmp_path)
    turn = next(t.trs_turn for t in transcription.turns if t.trs_turn.start == 20.0)
    turn.start = 10.0
    with pytest.raises(
        ConversionError, match=re.escape("TRS-turn tier: interval starting at 10.0 overlaps")
    ):
        transcription_to_textgrid(transcription)


def test_segment_outside_its_turn_is_rejected(tmp_path):
    transcription = load(SYNTHETIC, tmp_path)
    transcription.turns[1].end = 30.0
    with pytest.raises(ConversionError, match="lies outside its TRS turn"):
        transcription_to_textgrid(transcription)


def test_turn_outside_its_section_is_rejected(tmp_path):
    transcription = load(SYNTHETIC, tmp_path)
    next(t.trs_turn for t in transcription.turns if t.trs_turn.start == 26.0).end = 40.0
    with pytest.raises(ConversionError, match="lies outside its section"):
        transcription_to_textgrid(transcription)


def test_empty_speech_turns_are_left_out(tmp_path):
    transcription = load(SYNTHETIC, tmp_path)
    kept = dump(transcription)
    transcription.turns.append(transcription.turns[0].model_copy(update={"content": []}))
    textgrid = transcription_to_textgrid(transcription)
    assert len(textgrid.get_tier("transcription").intervals) == 7
    back = textgrid_to_transcription(textgrid, tmp_path / "x.TextGrid")
    assert dump(back) == kept  # the normalised form


# ---- read side errors --------------------------------------------------------


def textgrid_of(trs: str, tmp_path: Path, inline: str = "markers") -> TextGrid:
    return transcription_to_textgrid(load(trs, tmp_path), inline)


def test_meta_tier_holds_one_interval(tmp_path):
    textgrid = textgrid_of(SYNTHETIC, tmp_path)
    meta = textgrid.get_tier("TRS-meta")
    meta.intervals.append(meta.intervals[0].model_copy())
    with pytest.raises(ConversionError, match="exactly one interval"):
        textgrid_to_transcription(textgrid, tmp_path / "x.TextGrid")


@pytest.mark.parametrize("missing", ["transcription", "TRS-turn", "TRS-section"])
def test_incomplete_layout(tmp_path, missing):
    """A lossless TextGrid missing one of its tiers is an error, not a legacy layout."""
    textgrid = textgrid_of(SYNTHETIC, tmp_path)
    textgrid.tiers = [tier for tier in textgrid.tiers if tier.name != missing]
    with pytest.raises(ConversionError, match=f"missing {missing} tier"):
        textgrid_to_transcription(textgrid, tmp_path / "x.TextGrid")


def test_bad_meta_version(tmp_path):
    textgrid = textgrid_of(SYNTHETIC, tmp_path)
    meta = textgrid.get_tier("TRS-meta")
    meta.intervals[0].text = meta.intervals[0].text.replace("version = 1", "version = 9")
    with pytest.raises(ConversionError, match="unsupported version '9'"):
        textgrid_to_transcription(textgrid, tmp_path / "x.TextGrid")


@pytest.mark.parametrize(
    ("renamed", "message"),
    [
        ("id = spk2", "duplicate speaker id 'spk1', first declared at line"),
        ("id = to2", "duplicate topic id 'to1', first declared at line"),
    ],
)
def test_duplicate_ids_in_meta(tmp_path, renamed, message):
    """A second speaker or topic with the same id would silently replace the first."""
    textgrid = textgrid_of(SYNTHETIC, tmp_path)
    meta = textgrid.get_tier("TRS-meta")
    first_id = "spk1" if "spk" in renamed else "to1"
    meta.intervals[0].text = meta.intervals[0].text.replace(renamed, f"id = {first_id}")
    with pytest.raises(ConversionError, match=re.escape(message)):
        textgrid_to_transcription(textgrid, tmp_path / "x.TextGrid")


def test_zero_length_turn_cannot_hold_text(tmp_path):
    """A zero-length turn interval holds no time: no segment can belong to it."""
    textgrid = textgrid_of(SYNTHETIC, tmp_path)
    turn_tier = textgrid.get_tier("TRS-turn")
    turn_tier.intervals[3].xmax = 26.0  # the interval [26, 30] shrinks to nothing
    with pytest.raises(ConversionError, match="does not belong to any TRS-turn interval"):
        textgrid_to_transcription(textgrid, tmp_path / "x.TextGrid")


def test_turn_outside_any_section(tmp_path):
    textgrid = textgrid_of(SYNTHETIC, tmp_path)
    section_tier = textgrid.get_tier("TRS-section")
    section_tier.intervals[2].text = ""
    with pytest.raises(
        ConversionError, match=re.escape("TRS-turn interval [26.0, 30.0] does not belong")
    ):
        textgrid_to_transcription(textgrid, tmp_path / "x.TextGrid")


def test_undefined_speaker_id(tmp_path):
    textgrid = textgrid_of(SYNTHETIC, tmp_path)
    textgrid.get_tier("TRS-turn").intervals[3].text = "spk9"
    with pytest.raises(ConversionError, match=re.escape("undefined speaker id(s) ['spk9']")):
        textgrid_to_transcription(textgrid, tmp_path / "x.TextGrid")


def test_undefined_topic_id(tmp_path):
    textgrid = textgrid_of(SYNTHETIC, tmp_path)
    textgrid.get_tier("TRS-section").intervals[0].text = "report to9"
    with pytest.raises(ConversionError, match=re.escape("undefined topic id(s) ['to9']")):
        textgrid_to_transcription(textgrid, tmp_path / "x.TextGrid")


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("spk1 volume=3", "unexpected 'volume=3'"),
        ("spk1 mode=shout", "invalid value 'shout' for field 'mode'"),
        ("spk1 mode=spontaneous mode=planned", "unexpected 'mode=planned'"),
    ],
)
def test_bad_turn_text(tmp_path, text, message):
    textgrid = textgrid_of(SYNTHETIC, tmp_path)
    textgrid.get_tier("TRS-turn").intervals[3].text = text
    with pytest.raises(ConversionError, match=re.escape(message)):
        textgrid_to_transcription(textgrid, tmp_path / "x.TextGrid")


def test_bad_section_type(tmp_path):
    textgrid = textgrid_of(SYNTHETIC, tmp_path)
    textgrid.get_tier("TRS-section").intervals[2].text = "weather"
    with pytest.raises(ConversionError, match="TRS-section interval"):
        textgrid_to_transcription(textgrid, tmp_path / "x.TextGrid")


def test_bad_inline_marker(tmp_path):
    textgrid = textgrid_of(SYNTHETIC, tmp_path)
    textgrid.get_tier("transcription").intervals[1].text = "hello [Event"
    with pytest.raises(ConversionError, match="unterminated marker"):
        textgrid_to_transcription(textgrid, tmp_path / "x.TextGrid")


@pytest.mark.parametrize("inline", MODES)
def test_derived_tier_mismatch(tmp_path, inline):
    """A derived tier that is present is checked against the authoritative tiers."""
    textgrid = textgrid_of(SYNTHETIC, tmp_path, inline)
    textgrid.get_tier("speaker").intervals[3].text = "someone else"
    with pytest.raises(ConversionError, match="speaker tier interval .* holds 'someone else'"):
        textgrid_to_transcription(textgrid, tmp_path / "x.TextGrid")
    textgrid = textgrid_of(SYNTHETIC, tmp_path, inline)
    textgrid.get_tier("NE").intervals[4].text = "loc:Paris_"
    with pytest.raises(
        ConversionError, match=re.escape("NE tier interval [20.0, 24.0] holds 'loc:Paris_'")
    ):
        textgrid_to_transcription(textgrid, tmp_path / "x.TextGrid")


def test_derived_tier_with_wrong_boundaries(tmp_path):
    textgrid = textgrid_of(SYNTHETIC, tmp_path)
    sex = textgrid.get_tier("sex")
    sex.intervals = sex.intervals[:-1]
    with pytest.raises(ConversionError, match="sex tier does not follow the layout"):
        textgrid_to_transcription(textgrid, tmp_path / "x.TextGrid")


@pytest.mark.parametrize("name", ["speaker", "sex", "NE"])
def test_derived_tiers_are_optional(tmp_path, name):
    textgrid = textgrid_of(SYNTHETIC, tmp_path)
    textgrid.tiers = [tier for tier in textgrid.tiers if tier.name != name]
    back = textgrid_to_transcription(textgrid, tmp_path / "x.TextGrid")
    assert dump(back) == dump(load(SYNTHETIC, tmp_path))


def test_cleared_derived_tier_is_accepted(tmp_path):
    """Emptying or deleting a derived tier is the documented way to opt out."""
    textgrid = textgrid_of(SYNTHETIC, tmp_path)
    for interval in textgrid.get_tier("NE").intervals:
        interval.text = ""
    back = textgrid_to_transcription(textgrid, tmp_path / "x.TextGrid")
    assert dump(back) == dump(load(SYNTHETIC, tmp_path))


def test_turn_without_text_is_dropped_with_a_warning(tmp_path, capsys):
    """A turn whose text was deleted in Praat cannot be represented: it is dropped."""
    textgrid = textgrid_of(SYNTHETIC, tmp_path)
    for interval in textgrid.get_tier("transcription").intervals:
        if interval.xmin == 27.0:
            interval.text = ""
    textgrid.tiers = [tier for tier in textgrid.tiers if tier.name not in ("speaker", "sex", "NE")]
    back = textgrid_to_transcription(textgrid, tmp_path / "x.TextGrid")
    assert "TRS-turn interval [26.0, 30.0] holds no text and is dropped" in capsys.readouterr().out
    assert len(back.turns) == 4


def test_section_without_turn_is_dropped_with_a_warning(tmp_path, capsys):
    textgrid = textgrid_of(SYNTHETIC, tmp_path)
    # a section declared over the gap, where no turn starts
    textgrid.get_tier("TRS-section").intervals[1].text = "filler"
    back = textgrid_to_transcription(textgrid, tmp_path / "x.TextGrid")
    assert (
        "TRS-section interval [24.0, 26.0] holds no turn and is dropped" in capsys.readouterr().out
    )
    assert dump(back) == dump(load(SYNTHETIC, tmp_path))


def test_non_finite_time_is_rejected(tmp_path):
    """A NaN would be written as `nan`, which no TextGrid reader accepts."""
    trs = SYNTHETIC.replace('<Sync time="9.563"/>', '<Sync time="nan"/>')
    with pytest.raises(ConversionError, match="non finite time"):
        transcription_to_textgrid(load(trs, tmp_path))


def test_short_events_are_not_shared(tmp_path):
    """Decoded events are mutable: each one must be its own object."""
    first = decode_content("a [pronpi] [nontrans]", [Speaker(id="spk1", name="a")])
    second = decode_content("a [pronpi] [nontrans]", [Speaker(id="spk1", name="a")])
    first[2].desc = "changed"
    assert second[2].desc == "nontrans"
    assert decode_content("[pronpi]", [])[0] is not decode_content("[pronpi]", [])[0]


def test_extra_tier_is_ignored_with_a_warning(tmp_path, capsys):
    """A tier that is not part of the layout is left alone and not read."""
    textgrid = textgrid_of(SYNTHETIC, tmp_path)
    textgrid.tiers.append(IntervalTier(name="my notes", intervals=[]))
    back = textgrid_to_transcription(textgrid, tmp_path / "x.TextGrid")
    assert dump(back) == dump(load(SYNTHETIC, tmp_path))
    assert "tier 'my notes' is not part of the layout and is ignored" in capsys.readouterr().out


# ---- legacy layout: reading only ---------------------------------------------

NONTRANS = Event(desc="nontrans", type="noise", extent="instantaneous")
PRONPI = Event(desc="pi", type="pronounce", extent="instantaneous")


def legacy(
    rows: list[tuple[float, float, str]],
    speakers: list[str] | None = None,
    sexes: list[str] | None = None,
    nes: list[str] | None = None,
    tiers: list | None = None,
) -> TextGrid:
    """Legacy TextGrid whose four tiers share the boundaries of the ``rows``.

    A tier list left out, or shorter than the rows, is padded with empty texts;
    ``tiers`` replaces them all.
    """
    if tiers is None:
        tiers = []
        for name, texts in (("speaker", speakers), ("sex", sexes), ("NE", nes)):
            tiers.append(
                IntervalTier(
                    name=name,
                    xmax=rows[-1][1],
                    intervals=[
                        TextGridInterval(xmin=start, xmax=end, text=text)
                        for (start, end, _), text in zip(
                            rows, (texts or []) + [""] * len(rows), strict=False
                        )
                    ],
                )
            )
    return TextGrid(
        xmax=rows[-1][1],
        tiers=[
            IntervalTier(
                name="transcription",
                xmax=rows[-1][1],
                intervals=[
                    TextGridInterval(xmin=start, xmax=end, text=text) for start, end, text in rows
                ],
            ),
            *tiers,
        ],
    )


ROWS = [(0.0, 5.0, "hello [pronpi]"), (5.0, 10.0, ""), (10.0, 20.0, "bye")]
PATH = Path("tgrs") / "sample.TextGrid"


def test_legacy_fixture():
    source = DATA / "tgrs" / "input" / "en_test.TextGrid"
    textgrid = parse_textgrid_file(source)
    back = textgrid_to_transcription(textgrid, source)
    fs1 = Speaker(id="spk1", name="fs1", type="female")
    assert back.speakers == [fs1]
    assert back.trs_trans == TRSTrans(scribe="input", audio_filename="en_test", version="4")
    assert back.trs_file_path == source.with_suffix(".trs")
    assert len(back.turns) == 22
    assert back.turns[0].content == [
        Utterance(text=textgrid.tiers[0].intervals[0].text, speaker=fs1)
    ]
    assert back.turns[1].content == [PRONPI]  # markers become events again
    assert back.turns[4].content == [NONTRANS]  # ... even with a speaker
    assert back.turns[4].speakers == [fs1]
    assert back.turns[10].content[-1] == NONTRANS
    # one shared report section over the whole grid, one TRS turn per interval
    sections = {id(turn.trs_section) for turn in back.turns}
    assert len(sections) == 1
    assert back.turns[0].trs_section == TRSSection(type="report", startTime=0, endTime=120.491)
    for turn, interval in zip(back.turns, textgrid.tiers[0].intervals, strict=True):
        assert (turn.trs_turn.start, turn.trs_turn.end) == (interval.xmin, interval.xmax)


def test_legacy_result_is_a_valid_transcription(tmp_path):
    """The synthesised structure survives a write and a parse of the TRS file."""
    source = DATA / "tgrs" / "input" / "en_test.TextGrid"
    back = textgrid_to_transcription(parse_textgrid_file(source), source)
    write_trs(back, tmp_path / "sample.trs")
    again = parse_trs_file(tmp_path / "sample.trs")
    assert again.model_dump(exclude=WITHOUT_PATHS) == dump(back)


def test_legacy_turn_structure():
    back = textgrid_to_transcription(legacy(ROWS, ["ann", "", "bob"], ["female", "", "male"]), PATH)
    assert [speaker.id for speaker in back.speakers] == ["spk1", "spk2"]
    assert back.turns[1].content == [NONTRANS]  # an empty interval
    assert back.turns[1].speakers == []
    assert back.turns[1].trs_turn.speakers == []
    assert [(turn.start, turn.end) for turn in back.turns] == [
        (0.0, 5.0),
        (5.0, 10.0),
        (10.0, 20.0),
    ]
    assert all(turn.trs_section is back.turns[0].trs_section for turn in back.turns)


def test_legacy_speakers_are_numbered_by_first_appearance():
    names = ["bob", "ann", "bob", "ann"]  # the legacy writer numbered them all spk1
    sexes = ["male", "female", "male", "female"]
    rows = [(float(2 * i), float(2 * i + 2), "x") for i in range(4)]
    back = textgrid_to_transcription(legacy(rows, names, sexes), PATH)
    assert [(s.id, s.name, s.type) for s in back.speakers] == [
        ("spk1", "bob", "male"),
        ("spk2", "ann", "female"),
    ]
    assert [turn.speakers[0].id for turn in back.turns] == ["spk1", "spk2", "spk1", "spk2"]
    assert [turn.trs_turn.speakers[0].id for turn in back.turns] == ["spk1", "spk2", "spk1", "spk2"]


def test_legacy_same_name_different_sex_are_two_speakers():
    rows = [(0.0, 1.0, "x"), (1.0, 2.0, "y")]
    back = textgrid_to_transcription(legacy(rows, ["kim", "kim"], ["female", "male"]), PATH)
    assert [(s.id, s.type) for s in back.speakers] == [("spk1", "female"), ("spk2", "male")]


def test_legacy_overlapping_speakers_become_one_speaker():  # known loss of the contract
    rows = [(0.0, 1.0, "x")]
    back = textgrid_to_transcription(legacy(rows, ["ann bob"], ["female male"]), PATH)
    assert back.speakers == [Speaker(id="spk1", name="ann bob", type=None)]
    assert back.turns[0].content == [Utterance(text="x", speaker=back.speakers[0])]


@pytest.mark.parametrize("name", ["speaker", "sex", "NE"])
def test_legacy_optional_tiers(name):
    rows = [(0.0, 1.0, "hello"), (1.0, 2.0, "")]
    complete = legacy(rows, ["ann"], ["female"], ["loc:hello_"])
    without = TextGrid(xmax=2.0, tiers=[t for t in complete.tiers if t.name != name])
    back = textgrid_to_transcription(without, PATH)
    if name == "speaker":
        assert back.speakers == [] and back.turns[0].speakers == []
    elif name == "sex":
        assert back.speakers == [Speaker(id="spk1", name="ann", type=None)]
    else:
        assert back.speakers == [Speaker(id="spk1", name="ann", type="female")]
    who = None if name == "speaker" else back.speakers[0]
    if name == "NE":  # the entity is not restored
        assert back.turns[0].content == [Utterance(text="hello", speaker=who)]
    else:
        assert back.turns[0].content == [
            Event(desc="loc", type="entities", extent="begin"),
            Utterance(text="hello", speaker=who),
            Event(desc="loc", type="entities", extent="end"),
        ]
    # an empty interval is a turn without speaker whatever the tiers hold
    assert back.turns[1].content == [NONTRANS] and back.turns[1].speakers == []


def test_legacy_point_tier_is_left_out_with_a_warning(capsys):
    rows = [(0.0, 1.0, "hello")]
    complete = legacy(rows, ["ann"], ["female"])
    complete.tiers[1] = PointTier(name="speaker", xmax=1.0, points=[])
    back = textgrid_to_transcription(complete, PATH)
    assert back.speakers == []
    assert "speaker tier is a point tier and is ignored" in capsys.readouterr().out


def test_legacy_transcription_tier_is_required():
    rows = [(0.0, 1.0, "hello")]
    without = legacy(rows)
    without.tiers = without.tiers[1:]
    with pytest.raises(MissingTierError, match="Missing tier 'transcription'"):
        textgrid_to_transcription(without, PATH)
    point = legacy(rows)
    point.tiers[0] = PointTier(name="transcription", xmax=1.0, points=[])
    with pytest.raises(MissingTierError, match="is a point tier"):
        textgrid_to_transcription(point, PATH)


def test_legacy_alignment_follows_time_not_index():
    rows = [(0.0, 5.0, "a"), (5.0, 10.0, "b"), (10.0, 12.0, "c")]
    speaker = IntervalTier(
        name="speaker",
        xmax=12.0,
        intervals=[
            TextGridInterval(xmin=0.0, xmax=10.0, text="ann"),
            TextGridInterval(xmin=10.0, xmax=12.0, text="bob"),
        ],
    )
    sex = IntervalTier(
        name="sex",
        xmax=12.0,
        intervals=[TextGridInterval(xmin=0.0, xmax=12.0, text="female")],
    )
    back = textgrid_to_transcription(legacy(rows, tiers=[speaker, sex]), PATH)
    assert [turn.speakers[0].name for turn in back.turns] == ["ann", "ann", "bob"]
    assert [(s.name, s.type) for s in back.speakers] == [("ann", "female"), ("bob", "female")]


def test_legacy_start_outside_a_tier_is_an_error():
    rows = [(0.0, 5.0, "a"), (5.0, 10.0, "b")]
    speaker = IntervalTier(
        name="speaker",
        xmax=10.0,
        intervals=[TextGridInterval(xmin=0.0, xmax=4.0, text="ann")],
    )
    with pytest.raises(
        ConversionError, match=re.escape("interval starting at 5.0 lies outside every speaker tier")
    ):
        textgrid_to_transcription(legacy(rows, tiers=[speaker]), PATH)


def test_legacy_markers_of_the_table():
    rows = [
        (0.0, 5.0, "[lang=en-] hello [-lang=en] bonjour [nontrans]"),
        (5.0, 8.0, "[pronpi] alone [pronpi]"),
    ]
    back = textgrid_to_transcription(legacy(rows, ["ann", "ann"], ["female", "female"]), PATH)
    speaker = back.speakers[0]
    assert back.turns[0].content == [
        Event(desc="en", type="language", extent="begin"),
        Utterance(text="hello", speaker=speaker),
        Event(desc="en", type="language", extent="end"),
        Utterance(text="bonjour", speaker=speaker),
        NONTRANS,
    ]
    assert back.turns[1].content == [PRONPI, Utterance(text="alone", speaker=speaker), PRONPI]


@pytest.mark.parametrize(
    "text",
    [
        "a [unknown] b",  # not a marker of the grammar
        "[Event volume=3]",  # an unknown attribute
        "[lang=en] hello",  # malformed opening marker
        "[[escaped]]",  # no escaping in the legacy layout
        "a [ b ] c",  # not a marker either
    ],
)
def test_legacy_brackets_outside_the_grammar_stay_text(text):
    rows = [(0.0, 5.0, text)]
    back = textgrid_to_transcription(legacy(rows, ["ann"], ["female"]), PATH)
    assert [
        element.text for element in back.turns[0].content if isinstance(element, Utterance)
    ] == [" ".join(text.split())]


def test_legacy_full_markers_are_decoded_too():
    """A legacy TextGrid may hold any marker of the ``markers`` inline mode."""
    rows = [
        (
            0.0,
            5.0,
            "[lang=en-] hello [-lang=en] [ent=loc-] Lyon [-ent=loc] [Event desc=rire "
            "type=noise extent=previous] [Comment desc=laughs] [Background time=5.0 "
            "type=music level=off] [Vocal desc=sigh] [Who nb=2] oui",
        )
    ]
    back = textgrid_to_transcription(legacy(rows, ["ann bob"], ["female male"]), PATH)
    # overlapping speakers are read as one speaker: the text belongs to it,
    # and nb=2 is out of range, hence an unknown speaker afterwards
    known, unknown = back.speakers[0], None
    assert back.turns[0].content == [
        Event(desc="en", type="language", extent="begin"),
        Utterance(text="hello", speaker=known),
        Event(desc="en", type="language", extent="end"),
        Event(desc="loc", type="entities", extent="begin"),
        Utterance(text="Lyon", speaker=known),
        Event(desc="loc", type="entities", extent="end"),
        Event(desc="rire", type="noise", extent="previous"),
        Comment(desc="laughs"),
        Background(time=5.0, type="music", level="off"),
        Vocal(desc="sigh"),
        Utterance(text="oui", speaker=unknown),
    ]


def test_legacy_who_marker_switches_speaker():
    rows = [(0.0, 5.0, "hello [Who] there")]
    back = textgrid_to_transcription(legacy(rows, ["ann"], ["female"]), PATH)
    assert back.turns[0].content == [
        Utterance(text="hello", speaker=back.speakers[0]),
        Utterance(text="there", speaker=None),
    ]


def test_legacy_speaker_of_a_turn_without_speaker():
    rows = [(0.0, 5.0, "hello [pronpi]")]
    back = textgrid_to_transcription(legacy(rows), PATH)
    assert back.turns[0].content == [Utterance(text="hello", speaker=None), PRONPI]


def test_legacy_entities():
    rows = [(0.0, 5.0, "I saw Lyon and then Paris, really")]
    back = textgrid_to_transcription(
        legacy(rows, ["ann"], ["female"], ["loc:Lyon_org:Paris,_"]), PATH
    )
    speaker = back.speakers[0]
    assert back.turns[0].content == [
        Utterance(text="I saw", speaker=speaker),
        Event(desc="loc", type="entities", extent="begin"),
        Utterance(text="Lyon", speaker=speaker),
        Event(desc="loc", type="entities", extent="end"),
        Utterance(text="and then", speaker=speaker),
        Event(desc="org", type="entities", extent="begin"),
        Utterance(text="Paris,", speaker=speaker),
        Event(desc="org", type="entities", extent="end"),
        Utterance(text="really", speaker=speaker),
    ]


def test_legacy_entity_with_a_colon_in_its_text():
    rows = [(0.0, 5.0, "at 12:30 sharp")]
    back = textgrid_to_transcription(legacy(rows, ["ann"], ["female"], ["time:12:30_"]), PATH)
    assert [e.text for e in back.turns[0].content if isinstance(e, Utterance)] == [
        "at",
        "12:30",
        "sharp",
    ]
    assert back.turns[0].content[1].desc == "time"


def test_legacy_entity_text_not_found_is_inserted_with_a_warning(capsys):
    rows = [(0.0, 5.0, "hello")]
    back = textgrid_to_transcription(legacy(rows, ["ann"], ["female"], ["loc:Paris_"]), PATH)
    assert "'Paris' is not in the transcription, the entity is inserted" in capsys.readouterr().out
    assert back.turns[0].content == [
        Event(desc="loc", type="entities", extent="begin"),
        Utterance(text="Paris", speaker=back.speakers[0]),
        Event(desc="loc", type="entities", extent="end"),
        Utterance(text="hello", speaker=back.speakers[0]),
    ]


@pytest.mark.parametrize(
    ("ne_text", "texts"),
    [
        ("Paris", ["hello"]),
        ("loc:", ["hello"]),
        ("loc:Paris_noclass_loc:Rome_", ["Paris", "Rome", "hello"]),  # restored in order
    ],
)
def test_legacy_entity_without_class_or_text_is_skipped_with_a_warning(capsys, ne_text, texts):
    rows = [(0.0, 5.0, "hello")]
    back = textgrid_to_transcription(legacy(rows, ["ann"], ["female"], [ne_text]), PATH)
    assert "is not a 'class:content' entity and is skipped" in capsys.readouterr().out
    utterances = [e.text for e in back.turns[0].content if isinstance(e, Utterance)]
    assert utterances == texts


def test_legacy_authoritative_tiers_without_meta_are_ignored_with_a_warning(capsys):
    """A lossless TextGrid whose TRS-meta tier was deleted falls back to legacy."""
    rows = [(0.0, 5.0, "hello")]
    textgrid = legacy(rows, ["ann"], ["female"])
    textgrid.tiers.append(IntervalTier(name="TRS-turn", xmax=5.0, intervals=[]))
    back = textgrid_to_transcription(textgrid, PATH)
    assert "read with the legacy layout, ['TRS-turn'] tiers are ignored" in capsys.readouterr().out
    assert len(back.turns) == 1 and back.turns[0].text == "hello"


def test_legacy_names_come_from_the_textgrid_path():
    rows = [(0.0, 1.0, "hello")]
    back = textgrid_to_transcription(legacy(rows), Path("somewhere") / "a.b.TextGrid")
    assert back.trs_trans.audio_filename == "a.b"  # only the last suffix is dropped
    assert back.trs_trans.scribe == "somewhere"
    assert back.trs_file_path == Path("somewhere") / "a.b.trs"


def test_legacy_scribe_without_a_folder(tmp_path):
    """A file given by its name alone has no folder to be named after."""
    rows = [(0.0, 1.0, "hello")]
    back = textgrid_to_transcription(legacy(rows), Path("sample.TextGrid"))
    assert back.trs_trans.scribe is None
    write_trs(back, tmp_path / "sample.trs")
    assert "scribe" not in (tmp_path / "sample.trs").read_text(encoding="utf-8")
