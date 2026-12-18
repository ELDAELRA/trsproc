"""Tests of the TextGrid reader.

Most tests build a minimal valid TextGrid with `grid`, `interval_tier` and `point_tier`,
then change one thing in it: the error expected is the one that this single change
triggers. `test_fixture_file_is_parsed` reads a real file.
`test_fixture_file_is_parsed` reads a real file.
"""

import codecs
import re
from pathlib import Path

import pytest

from trsproc.models import IntervalTier, MissingTierError, PointTier, TextGrid, TextGridParseError
from trsproc.textgrid_parser import parse_textgrid, parse_textgrid_file

fixture_file = Path(__file__).parent / "data" / "tgrs" / "input" / "en_test.TextGrid"

HEADER = 'File type = "ooTextFile"\nObject class = "TextGrid"\n'
# Line layout of `grid(interval_tier())`:
#   1 File type   2 Object class   3 xmin   4 xmax   5 tiers?   6 size   7 item []:
#   8 item [1]:   9 class   10 name   11 xmin   12 xmax   13 intervals: size
#   14 intervals [1]:   15 xmin   16 xmax   17 text
SIZE_LINE, TIER_LINE, CLASS_LINE, ITEM_LINE, TEXT_LINE = 6, 8, 9, 14, 17


def interval_tier(index=1, name="transcription", intervals=(("0", "1", "text"),), **overrides):
    """Build a minimal long format interval tier block."""
    fields = {"xmin": "0", "xmax": "1", "intervals: size": str(len(intervals)), **overrides}
    lines = [f"item [{index}]:", 'class = "IntervalTier"', f'name = "{name}"']
    lines += [f"{key} = {value}" for key, value in fields.items()]
    for number, (xmin, xmax, text) in enumerate(intervals, start=1):
        lines += [f"intervals [{number}]:", f"xmin = {xmin}", f"xmax = {xmax}", f'text = "{text}"']
    return "\n".join(lines) + "\n"


def point_tier(
    index=1, name="notes", points=(("0.5", "mark"),), tier_class="TextTier", **overrides
):
    """Build a minimal long format point tier block."""
    fields = {"xmin": "0", "xmax": "1", "points: size": str(len(points)), **overrides}
    lines = [f"item [{index}]:", f'class = "{tier_class}"', f'name = "{name}"']
    lines += [f"{key} = {value}" for key, value in fields.items()]
    for number, (time, mark) in enumerate(points, start=1):
        lines += [f"points [{number}]:", f"number = {time}", f'mark = "{mark}"']
    return "\n".join(lines) + "\n"


def grid(*tiers, xmin="0", xmax="1", size=None):
    """Build a minimal long format TextGrid out of tier blocks."""
    size = len(tiers) if size is None else size
    return (
        f"{HEADER}xmin = {xmin}\nxmax = {xmax}\ntiers? <exists>\nsize = {size}\nitem []:\n"
        + "".join(tiers)
    )


def assert_parse_error(content, message, line_number=None):
    """Check the error raised for `content`, and where the parser reports it.

    The message of the error must hold `message`, and the error must start with
    `<test>:<line_number>:` (with `<test>:` alone when no line number is given).
    """
    with pytest.raises(TextGridParseError) as info:
        parse_textgrid(content, source="<test>")
    error = str(info.value)
    assert message in error
    assert error.startswith(f"<test>:{line_number}:" if line_number is not None else "<test>:")


# ---- happy path ---------------------------------------------------------------


def test_fixture_file_is_parsed():
    """A real file, written by the former `tg` command (four tiers), is read."""
    textgrid = parse_textgrid_file(fixture_file)
    assert isinstance(textgrid, TextGrid)
    assert (textgrid.xmin, textgrid.xmax) == (0, 120.491)
    assert [tier.name for tier in textgrid.tiers] == ["transcription", "speaker", "sex", "NE"]
    assert all(isinstance(tier, IntervalTier) for tier in textgrid.tiers)
    assert [tier.size for tier in textgrid.tiers] == [22, 22, 22, 22]
    assert all((tier.xmin, tier.xmax) == (0, 120.491) for tier in textgrid.tiers)
    first = textgrid.tiers[0].intervals[0]
    assert (first.xmin, first.xmax) == (0.0, 4.789)
    assert first.text == "The town of Lyon is served by the Coahoma County School District."


def test_interval_tier_values():
    content = grid(interval_tier(intervals=(("0", "1.5", "hello"), ("1.5", "2", ""))))
    tier = parse_textgrid(content, source="<test>").tiers[0]
    assert [(i.xmin, i.xmax, i.text) for i in tier.intervals] == [
        (0.0, 1.5, "hello"),
        (1.5, 2.0, ""),
    ]


def test_intervals_may_have_gaps_and_zero_length():
    # Only overlaps are rejected, Praat files edited by hand may hold gaps.
    content = grid(
        interval_tier(intervals=(("0", "1", "a"), ("1", "1", ""), ("2", "3", "b"))), xmax="3"
    )
    assert [i.duration for i in parse_textgrid(content, source="<test>").tiers[0].intervals] == [
        1.0,
        0.0,
        1.0,
    ]


@pytest.mark.parametrize("tier_class", ["TextTier", "PointTier"])
def test_point_tier(tier_class):
    content = grid(point_tier(points=(("0.25", "a"), ("0.5", "")), tier_class=tier_class))
    tier = parse_textgrid(content, source="<test>").tiers[0]
    assert isinstance(tier, PointTier)
    assert [(p.number, p.mark) for p in tier.points] == [(0.25, "a"), (0.5, "")]


def test_tabs_and_crlf_line_endings():
    # Praat indents the long format with tabs
    content = grid(interval_tier()).replace("\n", "\r\n").replace("item [1]:", "\titem [1]:")
    textgrid = parse_textgrid(content, source="<test>")
    assert textgrid.tiers[0].intervals[0].text == "text"


def test_quotes_are_unescaped():
    content = grid(interval_tier(intervals=(("0", "1", 'say ""hello""'),)))
    assert parse_textgrid(content, source="<test>").tiers[0].intervals[0].text == 'say "hello"'


def test_legacy_stray_quotes_are_tolerated():
    # Legacy files written by trsproc hold non-doubled quotes, which Praat tolerates too
    content = grid(interval_tier(intervals=(("0", "1", 'He said "hi"'),)))
    assert parse_textgrid(content, source="<test>").tiers[0].intervals[0].text == 'He said "hi"'


@pytest.mark.parametrize(
    ("encoding", "bom"),
    [
        ("utf-8", b""),  # without BOM (Byte Order Mark)
        ("utf-8-sig", b""),  # the codec writes the BOM itself
        ("utf-16", b""),  # little endian with BOM (Byte Order Mark)
        ("utf-16-be", codecs.BOM_UTF16_BE),  # big endian: the BOM is added by hand
    ],
)
def test_file_encodings(tmp_path, encoding, bom):
    path = tmp_path / "grid.TextGrid"
    content = grid(interval_tier(intervals=(("0", "1", "café"),)))
    path.write_bytes(bom + content.encode(encoding))
    assert parse_textgrid_file(path).tiers[0].intervals[0].text == "café"


def test_file_errors_are_reported_with_the_path(tmp_path):
    path = tmp_path / "broken.TextGrid"
    path.write_bytes(b"\xe9" + grid(interval_tier()).encode("utf-8"))
    with pytest.raises(TextGridParseError, match=re.escape(f"{path}: cannot decode the file")):
        parse_textgrid_file(path)
    content = grid(interval_tier()).replace("xmin = 0", "xmin = x")
    with pytest.raises(TextGridParseError, match=re.escape(f"{path}:3: expected a number")):
        parse_textgrid(content, source=path)


def test_missing_file_raises_oserror(tmp_path):
    with pytest.raises(FileNotFoundError):
        parse_textgrid_file(tmp_path / "absent.TextGrid")


# ---- models -------------------------------------------------------------------


def test_get_tier_helpers():
    textgrid = parse_textgrid(grid(interval_tier(), point_tier(index=2)), source="<test>")
    assert textgrid.get_interval_tier("transcription") is textgrid.tiers[0]
    assert textgrid.get_tier("notes") is textgrid.tiers[1]
    assert textgrid.get_tier("absent") is None
    with pytest.raises(MissingTierError, match="Missing tier 'absent'"):
        textgrid.get_interval_tier("absent")
    with pytest.raises(MissingTierError, match="'notes' is a point tier"):
        textgrid.get_interval_tier("notes")


# ---- header -------------------------------------------------------------------


def test_empty_file():
    assert_parse_error("", "the file is empty")
    assert_parse_error("\n\n  \n", "the file is empty")


def test_not_a_textgrid():
    assert_parse_error("hello\n", "not a Praat TextGrid file", line_number=1)


@pytest.mark.parametrize(
    "content",
    ['File type\nObject class = "TextGrid"\n', "File type\n"],
    ids=["without_equals", "without_value"],
)
def test_file_type_line_without_a_value(content):
    """The first line must be a complete `File type = "..."` declaration."""
    assert_parse_error(content, "not a Praat TextGrid file", line_number=1)


def test_short_format_is_rejected_with_a_hint():
    content = 'File type = "ooTextFile short"\nObject class = "TextGrid"\n0\n1\n'
    assert_parse_error(content, "short TextGrid format is not supported", line_number=1)


def test_unsupported_file_type():
    assert_parse_error(
        HEADER.replace("ooTextFile", "ooBinaryFile"), "unsupported Praat file type", 1
    )


def test_wrong_object_class():
    assert_parse_error(
        HEADER.replace('TextGrid"', 'Pitch"'), 'expected Object class "TextGrid"', line_number=2
    )


def test_missing_object_class():
    assert_parse_error('File type = "ooTextFile"\nxmin = 0\nxmax = 1\n', "missing Object class")


# ---- structural errors --------------------------------------------------------


def test_line_without_equals_is_rejected():
    content = grid(interval_tier()).replace('text = "text"', 'text "text"')
    assert_parse_error(content, "unexpected line 'text \"text\"'", line_number=TEXT_LINE)


@pytest.mark.parametrize(
    "content",
    [
        grid(interval_tier()).replace("item []:\n", "item []:\nunknown = 1\n"),
        grid(interval_tier()).replace('text = "text"\n', 'text = "text"\nunknown = "x"\n'),
    ],
    ids=["outside_of_the_tiers", "inside_an_item"],
)
def test_unknown_keys_are_ignored(content):
    # Praat may declare new keys in a later version: they are skipped wherever they stand.
    assert parse_textgrid(content, source="<test>").tiers[0].intervals[0].text == "text"


def test_grid_xmax_lower_than_xmin():
    assert_parse_error(grid(interval_tier(), xmin="5", xmax="1"), "TextGrid has xmin 5.0")


def test_tier_xmax_lower_than_xmin():
    content = grid(interval_tier(xmin="1", xmax="0"), xmax="1")
    assert_parse_error(content, "tier 'transcription' has xmin 1.0", line_number=TIER_LINE)


def test_tier_count_mismatch():
    assert_parse_error(grid(interval_tier(), size=2), "declares 2 tiers but holds 1")


def test_item_count_mismatch():
    content = grid(interval_tier(**{"intervals: size": 2}))
    assert_parse_error(content, "declares 2 items but holds 1", line_number=TIER_LINE)


@pytest.mark.parametrize("size", ["2.5", "two"])
def test_bad_size(size):
    assert_parse_error(grid(interval_tier(), size=size), "expected", line_number=SIZE_LINE)


def test_tier_class_declared_inside_a_tier():
    content = grid(interval_tier()) + 'class = "IntervalTier"\n'
    assert_parse_error(content, "tier class declared inside a tier", line_number=TEXT_LINE + 1)


def test_unsupported_tier_class():
    content = grid(interval_tier().replace('"IntervalTier"', '"PitchTier"'))
    assert_parse_error(content, "unsupported tier class 'PitchTier'", line_number=CLASS_LINE)


def test_tier_name_outside_of_a_tier():
    assert_parse_error(
        HEADER + 'name = "lonely"\nxmin = 0\nxmax = 1\n', "tier name declared", line_number=3
    )


def test_points_in_interval_tier():
    content = grid(interval_tier().replace("intervals [1]:", "points [1]:"))
    assert_parse_error(content, "points declared in interval tier", line_number=ITEM_LINE)


def test_intervals_in_point_tier():
    content = grid(point_tier().replace("points [1]:", "intervals [1]:"))
    assert_parse_error(content, "intervals declared in point tier", line_number=ITEM_LINE)


def test_items_outside_of_a_tier():
    assert_parse_error(
        HEADER + "xmin = 0\nxmax = 1\nintervals [1]:\n", "declared outside", line_number=5
    )


# ---- item errors --------------------------------------------------------------


def test_interval_xmin_greater_than_xmax():
    content = grid(interval_tier(intervals=(("2", "1", "a"),)))
    assert_parse_error(content, "interval has xmin 2.0", line_number=ITEM_LINE)


def test_overlapping_intervals():
    content = grid(interval_tier(intervals=(("0", "2", "a"), ("1", "3", "b"))), xmax="3")
    assert_parse_error(
        content,
        "interval starting at 1.0 overlaps the previous one ending at 2.0",
        line_number=ITEM_LINE + 4,  # the header of the second interval
    )


def test_adjacent_intervals_with_rounding_noise_are_accepted():
    content = grid(interval_tier(intervals=(("0", "1.0000000001", "a"), ("1", "2", "b"))), xmax="2")
    assert parse_textgrid(content, source="<test>").tiers[0].size == 2


@pytest.mark.parametrize(
    ("missing", "line"), [("xmin", "xmin = 0.25\n"), ("xmax", "xmax = 0.75\n")]
)
def test_interval_missing_bound(missing, line):
    content = grid(interval_tier(intervals=(("0.25", "0.75", "a"),))).replace(line, "")
    assert_parse_error(content, f"interval misses {missing}", line_number=ITEM_LINE)


def test_point_missing_number():
    assert_parse_error(
        grid(point_tier()).replace("number = 0.5\n", ""),
        "point misses its number",
        line_number=ITEM_LINE,
    )


@pytest.mark.parametrize(
    ("line", "line_number"),
    [("xmin = 0.5", TEXT_LINE), ("xmax = 0.5", TEXT_LINE), ('text = "again"', TEXT_LINE + 1)],
    ids=["xmin", "xmax", "text"],
)
def test_duplicate_item_key(line, line_number):
    key = line.split(" =")[0]
    # The inserted line is the duplicate,
    # except for `text` where the original line following it is the one reported.
    content = grid(interval_tier()).replace('text = "text"', f'{line}\ntext = "text"')
    assert_parse_error(content, f"duplicate {key} declaration", line_number=line_number)


def test_number_in_interval_item_is_rejected():
    content = grid(interval_tier()).replace('text = "text"', 'number = 1\ntext = "text"')
    assert_parse_error(
        content, "unexpected number declaration inside an item", line_number=TEXT_LINE
    )


def test_text_outside_of_an_interval():
    content = grid(point_tier()).replace('mark = "mark"', 'text = "text"')
    assert_parse_error(
        content, "text declaration outside of an interval", line_number=ITEM_LINE + 2
    )


@pytest.mark.parametrize("raw", ["abc", "", "1,5", "1 2"])
def test_bad_number(raw):
    assert_parse_error(
        grid(interval_tier(), xmax=raw), f"expected a number, got '{raw}'", line_number=4
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("line1\nline2", "line1\nline2"),
        ('say ""hi""\nthere', 'say "hi"\nthere'),
        ("item [9]:\nxmin = 5", "item [9]:\nxmin = 5"),  # structure-looking content
    ],
)
def test_multi_line_text(text, expected):
    # Praat writes strings holding newlines verbatim across several lines
    content = grid(interval_tier(intervals=(("0", "1", text),)))
    textgrid = parse_textgrid(content, source="<test>")
    assert textgrid.tiers[0].intervals[0].text == expected


def test_unterminated_string():
    content = grid(interval_tier()).replace('text = "text"', 'text = "never closed')
    assert_parse_error(content, "unterminated quoted string", line_number=TEXT_LINE)


def test_unterminated_string_in_header():
    assert_parse_error('File type = "ooTextFile\n', "unterminated quoted string", line_number=1)


def test_unquoted_text():
    content = grid(interval_tier()).replace('text = "text"', "text = text")
    assert_parse_error(content, "expected a quoted string, got 'text'", line_number=TEXT_LINE)
