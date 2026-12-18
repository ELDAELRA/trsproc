import os
import re
import shutil
from pathlib import Path

from pytest import fixture

from tests.helpers import WITHOUT_PATHS, content, invoke
from trsproc.conversion import textgrid_to_transcription
from trsproc.new_parser import parse_trs_file
from trsproc.textgrid_parser import parse_textgrid_file

DATA_DIRECTORY = Path(__file__).parent.parent / "data"
# The same transcript as tg/input/en_test.trs, with valid speaker ids: the tg one
# declares spk1 twice on purpose, and the DTD rejects it.
INPUT_TRS = DATA_DIRECTORY / "prt" / "input" / "en_test.trs"
EXPECTED_TEXTGRID = DATA_DIRECTORY / "tg" / "output" / "en_test.TextGrid"
LEGACY_TEXTGRID = DATA_DIRECTORY / "tgrs" / "input" / "en_test.TextGrid"
LEGACY_TRS = DATA_DIRECTORY / "tgrs" / "output" / "en_test.trs"  # the same, converted


@fixture
def workdir(tmp_path, monkeypatch) -> Path:
    """An isolated folder holding the fixtures, and the current directory."""
    shutil.copy(INPUT_TRS, tmp_path)
    monkeypatch.chdir(tmp_path)
    return tmp_path


@fixture
def legacy_directory(tmp_path, monkeypatch) -> Path:
    """An isolated folder holding the legacy TextGrid, and the current directory."""
    shutil.copytree(LEGACY_TEXTGRID.parent, tmp_path, dirs_exist_ok=True)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_tg_command_with_cwd(workdir):
    result = invoke("tg")
    assert result.exit_code == 0, result.output
    assert (workdir / "en_test.TextGrid").read_bytes() == EXPECTED_TEXTGRID.read_bytes()


def test_tg_command_with_folder_arg(workdir):
    result = invoke("tg", workdir)
    assert result.exit_code == 0, result.output
    assert (workdir / "en_test.TextGrid").read_bytes() == EXPECTED_TEXTGRID.read_bytes()


def test_tg_command_with_file_arg(workdir):
    result = invoke("tg", "--file", workdir / "en_test.trs")
    assert result.exit_code == 0, result.output
    assert (workdir / "en_test.TextGrid").read_bytes() == EXPECTED_TEXTGRID.read_bytes()


def test_tg_command_uppercase_extension(workdir):
    (workdir / "en_test.trs").rename(workdir / "EN.TRS")
    result = invoke("tg")
    assert result.exit_code == 0, result.output
    assert (workdir / "EN.TextGrid").read_bytes() == EXPECTED_TEXTGRID.read_bytes()


def test_tg_command_lowercase_textgrid_extension(workdir):
    shutil.copy(LEGACY_TEXTGRID, workdir / "legacy.textgrid")
    result = invoke("tg")
    assert result.exit_code == 0, result.output
    assert len(parse_trs_file(workdir / "legacy.trs").turns) == 22


def test_tg_command_textgrid_to_trs(tmp_path, monkeypatch):
    """A lossless TextGrid is read back into an equivalent TRS file."""
    shutil.copy(EXPECTED_TEXTGRID, tmp_path)
    monkeypatch.chdir(tmp_path)
    result = invoke("tg")
    assert result.exit_code == 0, result.output
    assert content(tmp_path / "en_test.trs") == content(INPUT_TRS)


def test_tg_command_mixed_directory(workdir):
    """Both directions run over the same folder, each file following its extension."""
    shutil.copy(LEGACY_TEXTGRID, workdir / "legacy.TextGrid")
    result = invoke("tg")
    assert result.exit_code == 0, result.output
    assert (workdir / "en_test.TextGrid").read_bytes() == EXPECTED_TEXTGRID.read_bytes()
    back = parse_trs_file(workdir / "legacy.trs")
    assert len(back.turns) == 22
    assert back.turns[1].content[0].desc == "pi"  # the [pronpi] marker became an event


def test_tg_command_reads_the_legacy_layout(legacy_directory):
    """The hand written four tier TextGrid: each interval becomes a turn."""
    result = invoke("tg")
    assert result.exit_code == 0, result.output
    back = parse_trs_file(legacy_directory / "en_test.trs")
    assert len(back.turns) == 22
    assert [speaker.name for speaker in back.speakers] == ["fs1"]
    assert back.turns[1].content[0].model_dump() == {
        "desc": "pi",
        "type": "pronounce",
        "extent": "instantaneous",
    }
    assert back.turns[20].start == 103.658


def test_tg_command_writes_the_expected_trs(legacy_directory):
    """The written file is the expected one, up to the scribe (the folder name)."""
    result = invoke("tg")
    assert result.exit_code == 0, result.output
    written = (legacy_directory / "en_test.trs").read_text(encoding="utf-8")
    expected = LEGACY_TRS.read_text(encoding="utf-8")
    scribe = f'scribe="{legacy_directory.name}"'
    assert scribe in written  # the replacement below does replace something
    assert written.replace(scribe, 'scribe="anyone"') == expected.replace(
        'scribe="input"', 'scribe="anyone"'
    )


def test_tg_command_same_stem_keeps_the_file_modified_last(workdir):
    """Each file is converted over the other: the one modified last is the source."""
    original = b"The town of Lyon is served by the Coahoma County School District."
    (workdir / "en_test.TextGrid").write_bytes(
        EXPECTED_TEXTGRID.read_bytes().replace(original, b"edited in Praat")
    )
    older, newer = 1_000_000_000, 2_000_000_000
    os.utime(workdir / "en_test.trs", (older, older))
    os.utime(workdir / "en_test.TextGrid", (newer, newer))

    result = invoke("tg")
    assert result.exit_code == 0, result.output
    back = parse_trs_file(workdir / "en_test.trs")
    assert back.turns[0].text == "edited in Praat"  # the TextGrid was converted first

    # the other way round: the TRS file is the one modified last
    shutil.copy(INPUT_TRS, workdir / "en_test.trs")
    os.utime(workdir / "en_test.trs", (newer, newer))
    os.utime(workdir / "en_test.TextGrid", (older, older))
    result = invoke("tg")
    assert result.exit_code == 0, result.output
    assert (workdir / "en_test.TextGrid").read_bytes() == EXPECTED_TEXTGRID.read_bytes()


def test_tg_command_bad_files_are_skipped(tmp_path, monkeypatch):
    shutil.copy(INPUT_TRS, tmp_path)
    (tmp_path / "broken.trs").write_text("<Trans>", encoding="utf-8")  # lxml
    (tmp_path / "broken.TextGrid").write_text('name = "something else"', encoding="utf-8")
    # a value the DTD does not check: pydantic rejects it
    (tmp_path / "wrong_time.trs").write_bytes(
        b'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE Trans SYSTEM "trans-14.dtd">\n'
        b'<Trans scribe="t" audio_filename="x" version="4"><Speakers><Speaker id="spk1" '
        b'name="a"/></Speakers><Episode><Section type="report" startTime="0" endTime="5">\n'
        b'<Turn speaker="spk1" startTime="abc" endTime="5"><Sync time="1"/>hi</Turn>\n'
        b"</Section></Episode></Trans>\n"
    )
    # declared UTF-8, written in Latin-1: lxml raises an OSError
    (tmp_path / "wrong_encoding.trs").write_bytes(
        (
            '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE Trans SYSTEM "trans-14.dtd">\n'
            '<Trans scribe="t" audio_filename="x" version="4"><Episode><Section type="report" '
            'startTime="0" endTime="5"><Turn startTime="0" endTime="5"><Sync time="1"/>caf\xe9'
            "</Turn></Section></Episode></Trans>\n"
        ).encode("latin-1")
    )
    monkeypatch.chdir(tmp_path)
    result = invoke("tg")
    assert result.exit_code == 1
    for name in ("broken.trs", "broken.TextGrid", "wrong_time.trs", "wrong_encoding.trs"):
        assert re.search(rf"\N{{WARNING SIGN}} .*{name}: .+", result.output), name
    assert "startTime: Input should be a valid number" in result.output
    assert (tmp_path / "broken.TextGrid").read_text() == 'name = "something else"'
    assert (tmp_path / "en_test.TextGrid").read_bytes() == EXPECTED_TEXTGRID.read_bytes()


def test_tg_command_file_with_other_extension(workdir):
    (workdir / "notes.txt").write_text("x", encoding="utf-8")
    result = invoke("tg", "--file", workdir / "notes.txt")
    assert result.exit_code == 2
    assert "Unsupported file extension" in result.output


def test_tg_command_bad_inline_mode(workdir):
    result = invoke("tg", "--inline", "html")
    assert result.exit_code == 2
    assert "must be one of markers, xml" in result.output


def test_tg_command_inline_xml(tmp_path, monkeypatch):
    """The `xml` mode writes the TRS markup, and reads it back as is."""
    source = DATA_DIRECTORY / "vsi" / "input" / "vsi_test.trs"  # holds real events
    shutil.copy(source, tmp_path)
    monkeypatch.chdir(tmp_path)
    result = invoke("tg", "--inline", "xml")
    assert result.exit_code == 0, result.output
    textgrid = parse_textgrid_file(tmp_path / "vsi_test.TextGrid")
    assert "inline = xml" in textgrid.get_tier("TRS-meta").intervals[0].text
    texts = [interval.text for interval in textgrid.get_tier("transcription").intervals]
    assert any("<Event" in text for text in texts)
    back = textgrid_to_transcription(textgrid, tmp_path / "vsi_test.trs")
    assert back.model_dump(exclude=WITHOUT_PATHS) == (
        parse_trs_file(source).model_dump(exclude=WITHOUT_PATHS)
    )
