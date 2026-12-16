import shutil
from pathlib import Path

import pytest

from tests.helpers import invoke

DATA_DIRECTORY = Path(__file__).parent.parent / "data" / "rs"


@pytest.fixture(autouse=True)
def test_directory(tmp_path, monkeypatch) -> Path:
    """copies the fixtures into an isolated temporary folder.
    monkeypatch *temporarily* changes the cwd to this folder
    """
    shutil.copytree(DATA_DIRECTORY / "input", tmp_path, dirs_exist_ok=True)
    # Skip the SNR computation: slow, and not what these tests check
    monkeypatch.setattr(
        "trsproc.models.transcription.wada_snr", lambda *args, **kwargs: None
    )

    monkeypatch.chdir(tmp_path)
    return tmp_path


@pytest.mark.parametrize("args", [[], ["--ne"]])
def test_rs_command_with_cwd(args):
    result = invoke("rs", *args, input="y\n")
    assert result.exit_code == 0, result.stderr


@pytest.mark.parametrize("args", [[], ["--ne"]])
def test_rs_command_with_folder_arg(test_directory, args):
    result = invoke("rs", test_directory, *args, input="y\n")
    assert result.exit_code == 0, result.stderr


@pytest.mark.parametrize(
    ("args", "tsv_name", "audio_dir_name"),
    [
        ([], "sample_segments_1.tsv", "validation"),
        (["--ne"], "sample_ne_1.tsv", "validation_ne"),
    ],
)
def test_rs_command_output(test_directory, args, tsv_name, audio_dir_name):
    result = invoke("rs", *args, input="1\n")
    assert result.exit_code == 0, result.stderr
    lines = (test_directory / tsv_name).read_text(encoding="utf-8").strip().split("\n")
    assert len(lines) == 2  # header + 1 row
    assert len(list((test_directory / audio_dir_name).glob("*.wav"))) == 1


def test_rs_command_with_explicit_size():
    result = invoke("rs", input="3\n")
    assert result.exit_code == 0, result.stderr
    assert "below the minimum sample size" in result.output


def test_rs_command_asks_again_on_invalid_size():
    result = invoke("rs", input="abc\ny\n")
    assert result.exit_code == 0, result.stderr
    assert "Invalid input" in result.output


def test_rs_command_asks_again_on_too_large_size():
    result = invoke("rs", input="999999\ny\n")
    assert result.exit_code == 0, result.stderr
    assert "Invalid input" in result.output


def test_rs_command_does_not_resample_existing_sample(test_directory):
    existing = test_directory / "sample_segments_3.tsv"
    existing.write_text("file_name\tsegment_id\n", encoding="utf-8")

    result = invoke("rs")

    assert result.exit_code == 0, result.output
    assert "Sample already exists" in result.output
    assert list(test_directory.glob("sample_segments_*.tsv")) == [existing]


def test_rs_command_points_to_vg_when_validation_incomplete(test_directory):
    (test_directory / "sample_ne_2_validated.tsv").write_text(
        "file_name\tne_rank\tvalidated\nf\t1\t1\nf\t2\t0\n", encoding="utf-8"
    )

    result = invoke("rs", "--ne")

    assert result.exit_code == 0, result.output
    assert "Validation in progress" in result.output
    assert "vg --ne" in result.output
