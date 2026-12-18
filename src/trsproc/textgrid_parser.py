"""Dependency-free parser for Praat TextGrid files.

Replaces the external `praat-textgrids` dependency
following the same principles as [`trsproc.new_parser`][]:
every line is validated as it is read and any inconsistency raises a
[`TextGridParseError`][trsproc.models.textgrid.TextGridParseError]
with the offending line, rather than silently producing a broken object.
"""

import codecs
import re
from collections.abc import Iterator
from pathlib import Path

from trsproc.models.textgrid import (
    IntervalTier,
    PointTier,
    TextGrid,
    TextGridInterval,
    TextGridParseError,
    TextGridPoint,
    TextGridTier,
)

# Every content line of the long format is a `key = value` pair.
# Keys may contain spaces ("File type", "Object class"), hence the lazy match.
# DOTALL lets the value hold the newlines of a multi-line string.
_KEY_RE = re.compile(r"^(?P<key>[^=]+?)\s*=\s*(?P<value>.*)$", re.DOTALL)
# The headers opening a tier (`item [n]:`) and an item of a tier
# (`intervals [n]:` or `points [n]:`); they hold no `key = value` pair.
_ITEM_RE = re.compile(r"^item\s*\[\s*(?P<index>\d+)\s*\]\s*:\s*$")
_INTERVALS_ITEM_RE = re.compile(r"^intervals\s*\[\s*(?P<index>\d+)\s*\]\s*:\s*$")
_POINTS_ITEM_RE = re.compile(r"^points\s*\[\s*(?P<index>\d+)\s*\]\s*:\s*$")
_NUMBER_RE = re.compile(r"^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$")

# Tolerance used when checking that intervals don't overlap each other.
_TIME_TOLERANCE = 1e-9


def _parse_number(source: str, line_number: int, raw: str) -> float:
    text = raw.strip()
    if not _NUMBER_RE.match(text):
        raise TextGridParseError(f"{source}:{line_number}: expected a number, got {text!r}")
    return float(text)


def _parse_integer(source: str, line_number: int, raw: str) -> int:
    number = _parse_number(source, line_number, raw)
    if not number.is_integer():
        raise TextGridParseError(
            f"{source}:{line_number}: expected an integer, got {raw.strip()!r}"
        )
    return int(number)


def _parse_quoted(source: str, line_number: int, raw: str) -> str:
    """Extract the content of a Praat quoted string.

    Praat escapes inner quotes by doubling them. The extraction is greedy down
    to the last quote of the string, so that legacy files holding stray,
    non-doubled quotes (which Praat itself tolerates) can still be read.
    """
    text = raw.strip()
    if len(text) >= 2 and text.startswith('"') and text.endswith('"'):
        return text[1:-1].replace('""', '"')
    if text.startswith('"'):
        raise TextGridParseError(f"{source}:{line_number}: unterminated quoted string")
    raise TextGridParseError(f"{source}:{line_number}: expected a quoted string, got {text!r}")


def _is_open_string(text: str) -> bool:
    """Tell whether a value opening with a quote still waits for its closing quote.

    The text is scanned from the opening quote: a quote that is not doubled
    closes the string, so the text is open only when none is found.
    """
    if not text.startswith('"'):
        return False
    index = 1
    while index < len(text):
        if text[index] != '"':
            index += 1
        elif text[index : index + 2] == '""':
            index += 2
        else:
            return False
    return True


def _logical_lines(lines: list[str], source: str) -> Iterator[tuple[int, str]]:
    """Yield the non-empty lines, with every quoted string on a single line.

    Praat writes strings holding newlines verbatim across several physical lines
    those are merged back into one logical line,
    keeping the line number of the first physical line for error messages.
    """
    line_index = 0
    while line_index < len(lines):
        line_number, logical_line = line_index + 1, lines[line_index].strip()
        line_index += 1
        match = _KEY_RE.match(logical_line)
        if match is not None and _is_open_string(match.group("value").strip()):
            key = match.group("key").strip()
            value = match.group("value").strip()
            while line_index < len(lines) and _is_open_string(value):
                value = f"{value}\n{lines[line_index]}"
                line_index += 1
            if _is_open_string(value):
                raise TextGridParseError(f"{source}:{line_number}: unterminated quoted string")
            logical_line = f"{key} = {value.strip()}"
        if logical_line:
            yield line_number, logical_line


def _non_empty_lines(lines: list[str]) -> list[tuple[int, str]]:
    return [
        (line_number, line.strip())
        for line_number, line in enumerate(lines, start=1)
        if line.strip()
    ]


def _header_string(source: str, line_number: int, line: str, expected_key: str) -> str | None:
    """Return the quoted value of a header line, or None if it is another key."""
    match = _KEY_RE.match(line)
    if match is None or match.group("key").strip() != expected_key:
        return None
    return _parse_quoted(source, line_number, match.group("value"))


def _check_header(lines: list[str], source: str) -> None:
    """Check the two declarations that open every long format TextGrid file.

    The first non-empty line must declare `File type = "ooTextFile"`: the short
    format is refused with a hint, as it holds no keys to read.
    `Object class = "TextGrid"` must then appear among the next few non-empty lines,
    before the `xmin` and `xmax` of the TextGrid.
    """
    non_empty_lines = _non_empty_lines(lines)
    if not non_empty_lines:
        raise TextGridParseError(f"{source}: the file is empty")

    line_number, first_line = non_empty_lines[0]
    file_type = _header_string(source, line_number, first_line, "File type")
    if file_type is None:
        raise TextGridParseError(
            f"{source}:{line_number}: not a Praat TextGrid file, "
            f"expected a 'File type' declaration, got {first_line!r}"
        )
    if "short" in file_type.lower():
        raise TextGridParseError(
            f"{source}:{line_number}: the short TextGrid format is not supported, "
            "please save the file again from Praat with 'Save as text file...'"
        )
    if "ooTextFile" not in file_type:
        raise TextGridParseError(
            f"{source}:{line_number}: unsupported Praat file type {file_type!r}, "
            "expected 'ooTextFile'"
        )

    for line_number, line in non_empty_lines[1:5]:
        object_class = _header_string(source, line_number, line, "Object class")
        if object_class is None:
            continue
        if object_class.lower() != "textgrid":
            raise TextGridParseError(
                f'{source}:{line_number}: expected Object class "TextGrid", got {object_class!r}'
            )
        return

    raise TextGridParseError(f"{source}: missing Object class declaration")


class _GridBuilder:
    """Builds a [`TextGrid`][trsproc.models.textgrid.TextGrid] line by line.

    A long format TextGrid nests three levels:
    the TextGrid, its tiers, and the items of a tier (intervals or points).
    The same key can appear at each level with a different meaning
    (`xmin`, `xmax`, `size`),
    so every method decides from the state what the line read belongs to:
    a tier being open, an item being open.
    `parse_textgrid` hands the lines over in file order.

    Items are collected as raw fields first and turned into models only once complete,
    so that no half-initialised model ever exists.
    """

    def __init__(self, source: str) -> None:
        self.source = source
        # Bounds of the whole TextGrid, as opposed to the bounds of a tier or of an interval.
        self.grid_xmin: float = 0.0
        self.grid_xmax: float | None = None
        self.declared_tier_count: int | None = None
        self.tiers: list[TextGridTier] = []
        self.current_tier: IntervalTier | PointTier | None = None
        self.tier_line_number = 0  # line of the `item [n]:` header, used in tier errors
        self.declared_item_count: int | None = None
        self.current_item_kind: str | None = None  # "intervals" or "points"
        self.item_line_number = 0  # line of the `intervals [n]:` / `points [n]:` header
        self.current_item_fields: dict[str, float | str] = {}

    def error(self, line_number: int, message: str) -> TextGridParseError:
        return TextGridParseError(f"{self.source}:{line_number}: {message}")

    # ---- tier level ------------------------------------------------------

    def start_tier(self, line_number: int) -> None:
        self.finish_tier()
        self.tier_line_number = line_number

    def set_tier_class(self, tier_class: str, line_number: int) -> None:
        if self.current_tier is not None:
            raise self.error(line_number, "tier class declared inside a tier")
        if tier_class == "IntervalTier":
            self.current_tier = IntervalTier()
        elif tier_class in ("TextTier", "PointTier"):
            self.current_tier = PointTier()
        else:
            raise self.error(line_number, f"unsupported tier class {tier_class!r}")
        self.declared_item_count = None
        self.current_item_kind = None
        self.current_item_fields = {}

    def set_tier_name(self, name: str, line_number: int) -> None:
        if self.current_tier is None:
            raise self.error(line_number, "tier name declared outside of a tier")
        self.current_tier.name = name

    def set_declared_count(self, count: int, line_number: int) -> None:
        """Record a `size` declaration: the number of tiers, or of items of the tier.

        `size` is declared at both levels
        (`size`, `intervals: size`, `points: size`);
        a tier being open tells which one is meant.
        """
        if self.current_tier is not None:
            self.declared_item_count = count
        else:
            self.declared_tier_count = count

    def finish_tier(self) -> None:
        if self.current_tier is None:
            return
        self.finish_item()
        tier = self.current_tier
        line_number = self.tier_line_number
        if tier.xmax < tier.xmin:
            raise self.error(
                line_number,
                f"tier {tier.name!r} has xmin {tier.xmin} greater than xmax {tier.xmax}",
            )
        count = tier.size
        if self.declared_item_count is not None and self.declared_item_count != count:
            raise self.error(
                line_number,
                f"tier {tier.name!r} declares {self.declared_item_count} items but holds {count}",
            )
        self.tiers.append(tier)
        self.current_tier = None
        self.declared_item_count = None
        self.current_item_kind = None
        self.current_item_fields = {}

    # ---- item level ------------------------------------------------------

    def start_item(self, item_kind: str, line_number: int) -> None:
        if self.current_tier is None:
            raise self.error(line_number, f"{item_kind} declared outside of a tier")
        self.finish_item()
        if isinstance(self.current_tier, IntervalTier):
            if item_kind != "intervals":
                raise self.error(
                    line_number, f"points declared in interval tier {self.current_tier.name!r}"
                )
        elif item_kind != "points":
            raise self.error(
                line_number, f"intervals declared in point tier {self.current_tier.name!r}"
            )
        self.current_item_kind = item_kind
        self.item_line_number = line_number
        self.current_item_fields = {}

    def finish_item(self) -> None:
        if self.current_item_kind is None:
            return
        fields = self.current_item_fields
        line_number = self.item_line_number
        # `start_item` guarantees that the tier type matches the item kind.
        if isinstance(self.current_tier, IntervalTier):
            missing = sorted({"xmin", "xmax"} - fields.keys())
            if missing:
                raise self.error(line_number, f"interval misses {', '.join(missing)}")
            # xmin/xmax only ever receive parsed numbers and text/mark quoted strings.
            interval = TextGridInterval(**fields)
            if interval.xmin > interval.xmax:
                raise self.error(
                    line_number,
                    f"interval has xmin {interval.xmin} greater than xmax {interval.xmax}",
                )
            intervals = self.current_tier.intervals
            if intervals and interval.xmin < intervals[-1].xmax - _TIME_TOLERANCE:
                raise self.error(
                    line_number,
                    f"interval starting at {interval.xmin} overlaps the previous one "
                    f"ending at {intervals[-1].xmax}",
                )
            intervals.append(interval)
        elif isinstance(self.current_tier, PointTier):
            if "number" not in fields:
                raise self.error(line_number, "point misses its number")
            self.current_tier.points.append(TextGridPoint(**fields))
        self.current_item_kind = None
        self.current_item_fields = {}

    # ---- values ----------------------------------------------------------

    def _set_item_field(self, key: str, value: float | str, line_number: int) -> None:
        if key in self.current_item_fields:
            raise self.error(line_number, f"duplicate {key} declaration")
        self.current_item_fields[key] = value

    def set_number(self, key: str, raw: str, line_number: int) -> None:
        """Record a numeric declaration, at the level the parser has reached.

        Inside an item, `xmin` and `xmax` are the bounds of an interval and
        `number` the time of a point.
        Inside a tier, `xmin` and `xmax` are the bounds of the tier.
        Outside any tier, they are the bounds of the TextGrid itself.
        """
        value = _parse_number(self.source, line_number, raw)
        if self.current_item_kind is not None:
            allowed = ("xmin", "xmax") if self.current_item_kind == "intervals" else ("number",)
            if key not in allowed:
                raise self.error(line_number, f"unexpected {key} declaration inside an item")
            self._set_item_field(key, value, line_number)
            return

        if self.current_tier is not None and key in ("xmin", "xmax"):
            setattr(self.current_tier, key, value)
        elif key == "xmin":
            self.grid_xmin = value
        elif key == "xmax":
            self.grid_xmax = value
        else:
            raise self.error(line_number, f"unexpected {key} declaration")

    def set_string(self, key: str, raw: str, line_number: int) -> None:
        value = _parse_quoted(self.source, line_number, raw)
        match key:
            case "class":
                self.set_tier_class(value, line_number)
            case "name":
                self.set_tier_name(value, line_number)
            case "text":
                if self.current_item_kind != "intervals":
                    raise self.error(line_number, "text declaration outside of an interval")
                self._set_item_field("text", value, line_number)
            case "mark":
                if self.current_item_kind != "points":
                    raise self.error(line_number, "mark declaration outside of a point")
                self._set_item_field("mark", value, line_number)
            case _:
                raise self.error(line_number, f"unexpected {key} declaration")

    def build(self, line_number: int) -> TextGrid:
        self.finish_tier()
        if self.grid_xmax is None:
            raise self.error(line_number, "missing TextGrid xmax")
        if self.grid_xmax < self.grid_xmin:
            raise self.error(
                line_number,
                f"TextGrid has xmin {self.grid_xmin} greater than xmax {self.grid_xmax}",
            )
        if self.declared_tier_count is not None and self.declared_tier_count != len(self.tiers):
            raise self.error(
                line_number,
                f"the file declares {self.declared_tier_count} tiers but holds {len(self.tiers)}",
            )
        return TextGrid(xmin=self.grid_xmin, xmax=self.grid_xmax, tiers=self.tiers)


def parse_textgrid(content: str, source: str | Path = "<string>") -> TextGrid:
    """Parse the content of a Praat TextGrid file.

    Args:
        content: Text content of a TextGrid file, in the long (keyed) format.
        source: Origin of the content, only used in error messages.

    Returns:
        The parsed [`TextGrid`][trsproc.models.textgrid.TextGrid].

    Raises:
        TextGridParseError: If the content is not a valid long format TextGrid.
    """
    source = str(source)
    lines = content.splitlines()
    _check_header(lines, source)

    builder = _GridBuilder(source)
    for line_number, logical_line in _logical_lines(lines, source):
        if logical_line in ("item []:", "tiers? <exists>"):
            continue
        if _ITEM_RE.match(logical_line):
            builder.start_tier(line_number)
            continue
        if _INTERVALS_ITEM_RE.match(logical_line):
            builder.start_item("intervals", line_number)
            continue
        if _POINTS_ITEM_RE.match(logical_line):
            builder.start_item("points", line_number)
            continue

        match = _KEY_RE.match(logical_line)
        if match is None:
            raise TextGridParseError(f"{source}:{line_number}: unexpected line {logical_line!r}")
        key, raw_value = match.group("key").strip(), match.group("value")

        if key == "size" or key.endswith(": size"):
            builder.set_declared_count(_parse_integer(source, line_number, raw_value), line_number)
        elif key in ("xmin", "xmax", "number"):
            builder.set_number(key, raw_value, line_number)
        elif key in ("class", "name", "text", "mark"):
            builder.set_string(key, raw_value, line_number)
        elif key in ("File type", "Object class"):
            continue  # already validated by _check_header
        # Any other key is ignored, to stay permissive with Praat variants.

    return builder.build(len(lines))


def parse_textgrid_file(file_path: str | Path) -> TextGrid:
    """Read and parse a TextGrid file from disk.

    Args:
        file_path: Path to the TextGrid file.
            UTF-8 and UTF-16 (with BOM (Byte Order Mark)) files are supported.

    Returns:
        The parsed [`TextGrid`][trsproc.models.textgrid.TextGrid].

    Raises:
        TextGridParseError: If the file cannot be decoded, or is not a valid long format TextGrid.
        OSError: If the file cannot be read.
    """
    path = Path(file_path)
    return parse_textgrid(_read_text(path), source=path)


def _read_text(path: Path) -> str:
    """Return the text of a file, decoding it the way Praat wrote it.

    The file is read as UTF-8 by default, whether or not it starts with a BOM.
    UTF-16 is recognised only through its BOM, as nothing else tells the two byte orders apart.
    """
    data = path.read_bytes()
    encoding = "utf-8"
    for bom, bom_encoding in (
        (codecs.BOM_UTF8, "utf-8-sig"),
        (codecs.BOM_UTF16_LE, "utf-16"),
        (codecs.BOM_UTF16_BE, "utf-16"),
    ):
        if data.startswith(bom):
            encoding = bom_encoding
            break
    try:
        return data.decode(encoding)
    except UnicodeDecodeError as exc:
        raise TextGridParseError(
            f"{path}: cannot decode the file as UTF-8 or UTF-16 with BOM ({exc})"
        ) from exc
