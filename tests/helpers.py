from pathlib import Path

from typer.testing import CliRunner

from trsproc.cli import app
from trsproc.new_parser import parse_trs_file


def invoke(*args, input: str | None = None):
    """Small helper to reduce boilerplate (path objects need to be converted to strings).
    `input` is sent to stdin, for the commands that prompt the user."""
    runner = CliRunner()
    return runner.invoke(app, [str(arg) for arg in args], input=input)


# Fields left out when two models are compared.
# They depend on the location of the TRS file, not on its content:
# `trs_file_path` is where the file was read from
# `audio_file_path` is the audio file looked up next to it (also on every turn).
WITHOUT_PATHS = {
    "trs_file_path": True,
    "audio_file_path": True,
    "turns": {"__all__": {"audio_file_path"}},
}


def content(trs: Path) -> dict:
    """Model of a TRS file, up to its path and the scribe (the folder name)."""
    model = parse_trs_file(trs).model_dump(exclude=WITHOUT_PATHS)
    model["trs_trans"]["scribe"] = "anyone"
    return model
