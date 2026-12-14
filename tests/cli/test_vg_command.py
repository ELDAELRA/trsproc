from pathlib import Path

import pytest
from pytest import fixture

from tests.helpers import invoke
from trsproc.validation.io import NE_MODE, SEGMENT_MODE

# The GUI itself is not tested: only the paths where vg exits before opening it.


@fixture(autouse=True)
def test_directory(tmp_path, monkeypatch) -> Path:
    monkeypatch.chdir(tmp_path)
    return tmp_path


# A completed validation + "n" makes vg exit before opening the GUI.
def _write_completed_validation(path: Path) -> None:
    path.write_text(
        "file_name\tid\ttext\tvalidated\nf\t1\ta\t1\nf\t2\tb\t1\n",
        encoding="utf-8",
    )


def test_vg_command_with_cwd(test_directory):
    _write_completed_validation(test_directory / "sample_segments_2_validated.tsv")
    result = invoke("vg", input="n\n")
    assert result.exit_code == 0, result.stderr


def test_vg_command_with_folder_arg(test_directory):
    _write_completed_validation(test_directory / "sample_segments_2_validated.tsv")
    result = invoke("vg", test_directory, input="n\n")
    assert result.exit_code == 0, result.stderr


def test_vg_command_without_sample():
    result = invoke("vg")
    assert result.exit_code != 0
    assert "Run `rs` first" in result.output


def test_vg_command_ne_without_sample():
    result = invoke("vg", "--ne")
    assert result.exit_code != 0
    assert "Run `rs --ne` first" in result.output


@pytest.mark.parametrize(
    ("args", "tsv_name", "mode"),
    [
        ([], "sample_segments_2_validated.tsv", SEGMENT_MODE),
        (["--ne"], "sample_ne_2_validated.tsv", NE_MODE),
    ],
)
def test_vg_command_completed_validation_not_reopened(test_directory, args, tsv_name, mode):
    _write_completed_validation(test_directory / tsv_name)

    result = invoke("vg", *args, input="n\n")

    assert result.exit_code == 0, result.stderr
    assert "Validation already completed" in result.output
    assert not (test_directory / mode.audio_dir_name).exists()
