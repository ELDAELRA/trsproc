"""Tests of the writers: `write_textgrid` (the long TextGrid format) and `write_trs`."""

import codecs
from pathlib import Path

import pytest

from trsproc.models import (
    IntervalTier,
    PointTier,
    TextGrid,
    TextGridInterval,
    TextGridPoint,
    TextGridTier,
)
from trsproc.new_parser import parse_trs_file
from trsproc.textgrid_parser import parse_textgrid_file
from trsproc.writing import write_textgrid, write_trs


def sample_textgrid() -> TextGrid:
    """A TextGrid holding every case the writer has to handle.

    Doubled quotes, an empty text, a non-ASCII character and a time written
    with an exponent (`1e-05`), in an interval tier and in a point tier.
    """
    return TextGrid(
        xmin=0.0,
        xmax=120.491,
        tiers=[
            IntervalTier(
                name="transcription",
                xmin=0.0,
                xmax=120.491,
                intervals=[
                    TextGridInterval(xmin=0.0, xmax=4.789, text='He said ""hi""'),
                    TextGridInterval(xmin=4.789, xmax=9.563, text=""),
                    TextGridInterval(xmin=9.563, xmax=120.491, text="[lang=en-] café [-lang=en]"),
                ],
            ),
            PointTier(
                name="notes",
                xmin=0.0,
                xmax=120.491,
                points=[TextGridPoint(number=1.5, mark="a"), TextGridPoint(number=1e-05, mark="")],
            ),
        ],
    )


def test_write_textgrid_layout(tmp_path):
    path = tmp_path / "grid.TextGrid"
    write_textgrid(sample_textgrid(), path)
    content = path.read_text(encoding="utf-8")
    assert content.startswith(
        'File type = "ooTextFile"\n'
        'Object class = "TextGrid"\n'
        "\n"
        "xmin = 0.0\n"
        "xmax = 120.491\n"
        "tiers? <exists>\n"
        "size = 2\n"
        "item []:\n"
        "\titem [1]:\n"
        '\t\tclass = "IntervalTier"\n'
        '\t\tname = "transcription"\n'
        "\t\txmin = 0.0\n"
        "\t\txmax = 120.491\n"
        "\t\tintervals: size = 3\n"
        "\t\t\tintervals [1]:\n"
        "\t\t\t\txmin = 0.0\n"
        "\t\t\t\txmax = 4.789\n"
        # every inner quote is doubled
        '\t\t\t\ttext = "He said """"hi"""""\n'
    )
    assert (
        '\t\t\tintervals [2]:\n\t\t\t\txmin = 4.789\n\t\t\t\txmax = 9.563\n\t\t\t\ttext = ""\n'
    ) in content
    assert (
        "\titem [2]:\n"
        '\t\tclass = "TextTier"\n'
        '\t\tname = "notes"\n'
        "\t\txmin = 0.0\n"
        "\t\txmax = 120.491\n"
        "\t\tpoints: size = 2\n"
        "\t\t\tpoints [1]:\n"
        "\t\t\t\tnumber = 1.5\n"
        '\t\t\t\tmark = "a"\n'
        "\t\t\tpoints [2]:\n"
        "\t\t\t\tnumber = 1e-05\n"
        '\t\t\t\tmark = ""\n'
    ) in content
    assert content.endswith('mark = ""\n')
    # Spelled out in the docstring of `write_textgrid`:
    # UTF-8 without BOM, and the same line endings on every platform.
    raw = path.read_bytes()
    assert not raw.startswith(codecs.BOM_UTF8)
    assert b"\r" not in raw
    # A non-ASCII character is written as it is.
    assert 'text = "[lang=en-] café [-lang=en]"' in content


def test_write_textgrid_round_trip(tmp_path):
    path = tmp_path / "grid.TextGrid"
    textgrid = sample_textgrid()
    write_textgrid(textgrid, path)
    assert parse_textgrid_file(path) == textgrid


def test_write_textgrid_keeps_multi_line_text(tmp_path):
    path = tmp_path / "grid.TextGrid"
    textgrid = TextGrid(
        tiers=[
            IntervalTier(
                name="TRS-meta",
                intervals=[
                    TextGridInterval(xmin=0.0, xmax=0.0, text="[trsproc]\nformat = lossless")
                ],
            )
        ]
    )
    write_textgrid(textgrid, path)
    assert 'text = "[trsproc]\nformat = lossless"\n' in path.read_text(encoding="utf-8")
    assert parse_textgrid_file(path) == textgrid


def test_write_textgrid_is_deterministic(tmp_path):
    textgrid = sample_textgrid()
    write_textgrid(textgrid, tmp_path / "a.TextGrid")
    write_textgrid(textgrid, tmp_path / "b.TextGrid")
    assert (tmp_path / "a.TextGrid").read_bytes() == (tmp_path / "b.TextGrid").read_bytes()


def test_write_textgrid_accepts_str_path(tmp_path):
    write_textgrid(sample_textgrid(), tmp_path / "a.TextGrid")
    write_textgrid(sample_textgrid(), str(tmp_path / "b.TextGrid"))
    assert (tmp_path / "a.TextGrid").read_bytes() == (tmp_path / "b.TextGrid").read_bytes()


def test_write_textgrid_rejects_unknown_tier_type(tmp_path):
    with pytest.raises(TypeError, match="Unsupported tier type: TextGridTier"):
        write_textgrid(TextGrid(tiers=[TextGridTier(name="odd")]), tmp_path / "x.TextGrid")


def test_fixture_round_trips(tmp_path):
    source = Path(__file__).parent / "data" / "tgrs" / "input" / "en_test.TextGrid"
    textgrid = parse_textgrid_file(source)
    write_textgrid(textgrid, tmp_path / "out.TextGrid")
    assert parse_textgrid_file(tmp_path / "out.TextGrid") == textgrid


# ---- write_trs: Who markers ---------------------------------------------------


# Two turns with a `Who` whose `nb` is out of range: an unknown speaker follows it.
TRS = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE Trans SYSTEM "trans-14.dtd">
<Trans scribe="trsproc_test" audio_filename="en_test" version="4" version_date="231218">
  <Speakers>
    <Speaker id="spk1" name="fs one" check="no" type="female" dialect="native" scope="local"/>
    <Speaker id="spk2" name="fs one" type="male"/>
  </Speakers>
  <Episode program="News">
    <Section type="report" startTime="0" endTime="24">
      <Turn speaker="spk1 spk1" startTime="0" endTime="20">
        <Sync time="1"/> hello
        <Who nb="7"/> unknown <Who nb="3"/> three
      </Turn>
    </Section>
    <Section type="nontrans" startTime="26" endTime="30">
      <Turn speaker="spk2" startTime="26" endTime="30"><Sync time="27"/> [nontrans] a [b]</Turn>
    </Section>
  </Episode>
</Trans>
"""

# Fields left out when two models are compared.
# They depend on the location of the TRS file, not on its content:
# `trs_file_path` is where the file was read from
# `audio_file_path` is the audio file looked up next to it (also on every turn).
WITHOUT_PATHS = {
    "trs_file_path": True,
    "audio_file_path": True,
    "turns": {"__all__": {"audio_file_path"}},
}


def load(trs: str, tmp_path: Path):
    path = tmp_path / "sample.trs"
    path.write_text(trs, encoding="utf-8")
    return parse_trs_file(path)


def dump(transcription) -> dict:
    return transcription.model_dump(exclude=WITHOUT_PATHS)


def test_who_markers_follow_the_speaker_changes(tmp_path):
    """Every utterance keeps its text, and its speaker, in the written file.

    The first turn lists spk1 twice: nb 3 and 7 are out of range there,
    so the unknown speaker is written as nb="0",
    and two utterances in a row get a Who marker each so that no text overwrites the other.
    """
    trs = TRS.replace(
        '<Who nb="7"/> unknown <Who nb="3"/> three',
        '<Who nb="7"/> unknown <Who nb="7"/> more <Who nb="3"/> three',
    )
    transcription = load(trs, tmp_path)
    output = tmp_path / "out.trs"
    write_trs(transcription, output)
    written = output.read_text(encoding="utf-8")
    assert 'unknown<Who nb="0"/>more<Who nb="0"/>three' in written
    assert dump(parse_trs_file(output)) == dump(transcription)


def test_who_marker_in_a_single_speaker_turn(tmp_path):
    """An unknown speaker needs a Who marker too: the text before it used to be lost."""
    trs = TRS.replace(
        '<Sync time="27"/> [nontrans] a [b]',
        '<Sync time="27"/> mine <Who nb="9"/> theirs [nontrans] a [b]',
    )
    transcription = load(trs, tmp_path)
    first_two = transcription.turns[-1].content[:2]
    assert [(u.text, u.speaker.id if u.speaker else None) for u in first_two] == [
        ("mine", "spk2"),
        ("theirs [nontrans] a [b]", None),
    ]
    output = tmp_path / "out.trs"
    write_trs(transcription, output)
    written = output.read_text(encoding="utf-8")
    assert '<Sync time="27.0"/>mine<Who nb="0"/>theirs' in written
    assert dump(parse_trs_file(output)) == dump(transcription)
