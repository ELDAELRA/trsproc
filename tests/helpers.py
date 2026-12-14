from typer.testing import CliRunner

from trsproc.cli import app


def invoke(*args, input: str | None = None):
    """Small helper to reduce boilerplate (path objects need to be converted to strings).
    `input` is sent to stdin, for the commands that prompt the user."""
    runner = CliRunner()
    return runner.invoke(app, [str(arg) for arg in args], input=input)
