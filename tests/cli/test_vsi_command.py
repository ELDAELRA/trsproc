import csv
import shutil
from pathlib import Path

from pytest import fixture

from tests.helpers import invoke

DATA_DIRECTORY = Path(__file__).parent.parent / "data" / "vsi"


@fixture(autouse=True)
def test_directory(tmp_path, monkeypatch) -> Path:
    """copies the fixtures into an isolated temporary folder.
    monkeypatch *temporarily* changes the cwd to this folder
    """
    shutil.copytree(DATA_DIRECTORY / "input", tmp_path, dirs_exist_ok=True)

    monkeypatch.chdir(tmp_path)
    return tmp_path


@fixture
def vsi_command_output_file(test_directory) -> Path:
    return test_directory / "summary_validation-vsi.tsv"


def test_vsi_command_with_cwd():
    result = invoke("vsi")
    assert result.exit_code == 0, result.stderr


def test_vsi_command_with_folder_arg(test_directory):
    result = invoke("vsi", test_directory)
    assert result.exit_code == 0, result.stderr


def test_vsi_command_output(vsi_command_output_file, test_directory):
    result = invoke("vsi")
    assert result.exit_code == 0, result.stderr
    assert vsi_command_output_file.exists()

    with vsi_command_output_file.open(encoding="utf-8", newline="") as output_file:
        rows = list(csv.reader(output_file, delimiter="\t"))
    assert rows == [
        [
            "file_name",
            "file_path",
            "audio_file_path",
            "nb_spk",
            "nb_lang",
            "dur_audio",
            "dur_trs",
            "dur_trans",
            "dur_nontrans",
            "nb_seg",
            "nb_trans",
            "nb_nontrans",
            "nb_pronpi",
            "nb_tokens",
            "nb_ne",
            "mean_snr",
        ],
        [
            "vsi_test.trs",
            str((test_directory / "vsi_test.trs").absolute()),
            str((test_directory / "vsi_test.wav").absolute()),
            "3",
            "2",
            "120.49",
            "120.49",
            "103.14",
            "17.35",
            "22",
            "17",
            "5",
            "3",
            "236",
            "1",
            "79.992",
        ],
    ]


def test_vsi_command_verbose_output(vsi_command_output_file):
    result = invoke("vsi", "--verbose")
    assert result.exit_code == 0, result.stderr

    rows = [
        line.split("\t")
        for line in vsi_command_output_file.read_text(encoding="utf-8").splitlines()
    ]
    assert rows[0] == [
        "file_name",
        "file_path",
        "audio_file_path",
        "n_segment",
        "duration",
        "nb_tokens",
        "nb_pronpi",
        "nb_ne",
        "nb_lang",
        "mean_snr",
    ]
    assert len(rows[1:]) == 4
    assert [row[3] for row in rows[1:]] == ["1", "2", "3", "4"]
