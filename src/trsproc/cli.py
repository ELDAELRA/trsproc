from collections.abc import Sequence
from pathlib import Path
from typing import Annotated

import typer
import typer.rich_utils
from lxml.etree import DocumentInvalid, XMLSyntaxError
from pydantic import ValidationError

from trsproc import named_entities, sampling, utils
from trsproc.conversion import INLINE_MODES, textgrid_to_transcription, transcription_to_textgrid
from trsproc.models import TextGridError
from trsproc.named_entities import (
    NamedEntity,
    clean_ne_from_trs,
    create_trs_from_ne_table,
    extract_nes_from_transcription,
)
from trsproc.new_parser import parse_trs_file
from trsproc.parser import TRSParser
from trsproc.simplify import simplify_transcription
from trsproc.stats import (
    SectionStats,
    TranscriptionStats,
    get_sections_stats,
    get_transcription_stats,
    print_transcription_stats,
)
from trsproc.textgrid_parser import parse_textgrid_file
from trsproc.validation.io import (
    NE_MODE,
    SEGMENT_MODE,
    archive_previous,
    is_validation_complete,
    make_paths,
)
from trsproc.writing import (
    write_nes_to_tsv,
    write_sampled_segments_to_tsv,
    write_stats_to_tsv,
    write_textgrid,
    write_trs,
)

"""
CLI entry point for the trsproc tool.

Provides a Typer-based command-line interface for processing Transcriber TRS files.
Allows users to convert, validate, sample, and annotate TRS files interactively.
"""

app = typer.Typer()
typer.rich_utils.STYLE_HELPTEXT = ""  # type: ignore
crt_app = typer.Typer(help="Apply corrections to .trs files")
app.add_typer(crt_app, name="crt")


def get_files(
    folder: Path | None,
    file: Path | None,
    extension: str | Sequence[str],
) -> list[Path]:
    """Collect files of given extensions from a folder or a single file.

    Args:
        folder: Directory to search for files (defaults to current working
            directory when neither folder nor file is given).
        file: A single file path. If provided, ``folder`` is ignored.
        extension: File extension(s) to match (without the dot), whatever the case.

    Returns:
        A list of matching file paths, sorted by name.

    Raises:
        typer.BadParameter: If the file is not found or the folder is not a directory.
    """
    # TODO : handle cases where user gives both folder and file
    # (without breaking the default folder behaviour)
    if file:
        if not file.exists():
            raise typer.BadParameter(f"File not found : {file}")
        return [file]

    directory = folder if folder else Path.cwd()
    if not directory.is_dir():
        raise typer.BadParameter(f"Not a directory : {directory}")
    extensions = (extension,) if isinstance(extension, str) else extension
    suffixes = {f".{name.lower().lstrip('.')}" for name in extensions}
    return sorted(
        path for path in directory.iterdir() if path.is_file() and path.suffix.lower() in suffixes
    )


@crt_app.command("turn-differences")
def crt_turn_differences(
    folder: Annotated[
        Path | None,
        typer.Argument(help="The folder containing the .trs files", show_default=str(Path.cwd())),
    ] = None,
    file: Annotated[Path | None, typer.Option(help="A single file to process")] = None,
) -> None:
    """Search for differences in segmentation with twin files"""
    if folder is None:
        folder = Path.cwd()
    for filename in get_files(folder, file, "trs"):
        utils.turn_difference_trs(TRSParser(filename))


@crt_app.command("empty-space")
def crt_empty_space(
    folder: Annotated[
        Path | None,
        typer.Argument(help="The folder containing the .trs files", show_default=str(Path.cwd())),
    ] = None,
    file: Annotated[Path | None, typer.Option(help="A single file to process")] = None,
) -> None:
    """Add empty space before each NE annotation"""
    if folder is None:
        folder = Path.cwd()
    for filename in get_files(folder, file, "trs"):
        utils.trs_empty_space_before_ne(TRSParser(filename))


@crt_app.command("la")
def crt_la(
    folder: Annotated[
        Path | None,
        typer.Argument(help="The folder containing the .trs files", show_default=str(Path.cwd())),
    ] = None,
    file: Annotated[Path | None, typer.Option(help="A single file to process")] = None,
) -> None:
    """Correct sentences ending with 'là' to 'la'. Requires prior txt command"""
    if folder is None:
        folder = Path.cwd()
    for filename in get_files(folder, file, "trs"):
        utils.correction_la(TRSParser(filename))


@crt_app.command("maj")
def crt_maj(
    folder: Annotated[
        Path | None,
        typer.Argument(help="The folder containing the .trs files", show_default=str(Path.cwd())),
    ] = None,
    file: Annotated[Path | None, typer.Option(help="A single file to process")] = None,
) -> None:
    """Correct misplaced capital letters."""
    if folder is None:
        folder = Path.cwd()
    for filename in get_files(folder, file, "trs"):
        utils.correction_maj(TRSParser(filename))


@app.command(
    short_help="Extracts the text from .trs files into .txt files",
)
def txt(
    folder: Annotated[
        Path | None,
        typer.Argument(help="The folder containing the .trs files", show_default=str(Path.cwd())),
    ] = None,
    file: Annotated[
        Path | None,
        typer.Option(help="A single file to process instead of a whole folder"),
    ] = None,
) -> None:
    """Extracts the text from .trs files into .txt files, in a txt subfolder

    This is intended to be used for easily modifying the text
    from .trs files (e.g. for fixing typos).
    """
    if folder is None:
        folder = Path.cwd() if file is None else file.parent

    folder = folder.absolute()
    txt_folder = folder / "txt"
    txt_folder.mkdir(exist_ok=True)
    for filename in get_files(folder, file, "trs"):
        trs_parser = parse_trs_file(filename)
        utterances = [utterance.text for utterance in trs_parser.utterances]
        txt_file_path = txt_folder / filename.with_suffix(".txt").name
        with open(txt_file_path, "w") as f:
            f.write("\n".join(utterances))


@app.command(
    short_help="Rewrites trs files in the placeholder .trs files",
)
def trs(
    folder: Annotated[
        Path | None,
        typer.Argument(
            help="The folder containing the .txt files",
            show_default=str(Path.cwd() / "txt"),
        ),
    ] = None,
    # TODO: : add single file arg
):
    """\brewrites a TRS file using the input txt file created with the `txt` command, and the trs file that was used to create it.
    \bThe command NEEDS to be called from a folder that has a txt subfolder (presumably created by a previous `txt` command).

    \bThe rewritten TRS will have the content of the txt and the structure
    of the trs and will be written in the txt folder.
    """  # noqa : E501
    if folder is None:
        folder = Path.cwd()

    txt_folder = folder / "txt"
    if not txt_folder.exists():
        raise ValueError(f"No txt folder found in {folder.absolute()}")

    for file_path in folder.glob("*.trs"):
        parser = parse_trs_file(file_path)
        txt_file = txt_folder / file_path.with_suffix(".txt").name
        if not txt_file.exists():
            continue
        edited_utterances = txt_file.read_text().strip().split("\n")
        if len(edited_utterances) != len(parser.utterances):
            raise ValueError(
                f"txt file {txt_file.absolute()} incompatible with trs file {file_path.absolute()}.\
                Expected to find {len(parser.utterances)} lines, but found {len(edited_utterances)}"
            )
        for new_text, utterance in zip(edited_utterances, parser.utterances, strict=True):
            utterance.text = new_text
        write_trs(parser, txt_file.absolute().with_suffix(".trs"))


@app.command(
    short_help="Produces a tabular file with the structures and contents of the .trs files",
)
def tsv(
    folder: Annotated[
        Path | None,
        typer.Argument(help="The folder containing the .trs files", show_default=str(Path.cwd())),
    ] = None,
    file: Annotated[
        Path | None,
        typer.Option(help="A single file to process instead of a whole folder"),
    ] = None,
):  # TODO : output filename as argument. When launched with --file, the file has no name (.tsv)
    """Produces a tabular file with the structures and contents of the .trs files.
    The resulting .tsv file will be located in [folder]/[folder].tsv"""
    if folder is None:
        folder = Path.cwd()
    for filename in get_files(folder, file, "trs"):
        trs_parser = TRSParser(filename)
        trs_parser.trs_to_tsv()


@app.command(
    short_help="Deletes Named Entity from .trs files",
)
def cne(
    folder: Annotated[
        Path | None,
        typer.Argument(help="The folder containing the .trs files", show_default=str(Path.cwd())),
    ] = None,
    file: Annotated[
        Path | None,
        typer.Option(help="A single file to process instead of a whole folder"),
    ] = None,
):
    """Deletes the Named Entity annotations if any are present in the input TRS.
    Writes the resulting .trs files in [folder]/clean with the same filename."""
    if folder is None:
        folder = Path.cwd() if file is None else file.parent
    folder = folder.absolute()
    folder_out = folder / "clean"
    folder_out.mkdir(parents=True, exist_ok=True)
    for filename in get_files(folder, file, "trs"):
        trs_parser = parse_trs_file(filename)
        clean_transcriptions = clean_ne_from_trs(trs_parser)
        write_trs(clean_transcriptions, folder_out / filename.name)


@app.command(
    short_help="Extracts named entities from .trs files",
)
def ne(
    folder: Annotated[
        Path | None,
        typer.Argument(help="The folder containing the .trs files", show_default=str(Path.cwd())),
    ] = None,
    file: Annotated[
        Path | None,
        typer.Option(help="A single file to process instead of a whole folder"),
    ] = None,
):  # TODO : output filename as argument. When launched with --file, the file has no name (.tsv)
    """Extracts the Named Entity annotations if any are present in the input TRS.
    Saves them in a tabular file located in [folder]/folder_NE_extraction.tsv"""
    ents: list[NamedEntity] = []
    if folder is None:
        folder = Path.cwd() if file is None else file.parent
    folder = folder.absolute()
    for filename in get_files(folder, file, "trs"):
        trs_parser = parse_trs_file(filename)
        ents.extend(extract_nes_from_transcription(trs_parser))
    out_name = folder / f"{folder.name}_NE_extraction.tsv"
    write_nes_to_tsv(ents, out_name)


@app.command(
    short_help="Adds language tags to transcriptions",
)
def lang(
    language: Annotated[
        str | None,
        typer.Option(help="The language to use for the tags."),
    ] = None,
    folder: Annotated[
        Path | None,
        typer.Argument(help="The folder containing the .trs files", show_default=str(Path.cwd())),
    ] = None,
    file: Annotated[
        Path | None,
        typer.Option(help="A single file to process instead of a whole folder"),
    ] = None,
    json_dict: Annotated[
        Path | None,
        typer.Option(
            help="The json file containing the language tags to add.",
            show_default=str(Path.cwd() / "lang-tag.json"),
        ),  # TODO: describe the expected format
    ] = None,
):  # TODO: describe the expected format
    """Adds a language tag to each transcription segment not having one in the input TRS files.

    The language can either be specified with the `--language` option,
    or within a JSON file, which can be specified with the --json-dict
    option (which defaults to [folder]/lang-tag.json).

    The resulting .trs files will be written in [folder]/lang
    """
    if folder is None:
        folder = Path.cwd()
    if json_dict is None:
        json_dict = Path.cwd() / "lang-tag.json"

    if not json_dict.exists() and language is None:
        raise typer.BadParameter(
            f"Can't find {json_dict}. Consider setting --language or --json-dict",
        )

    for filename in get_files(folder, file, "trs"):
        trs_parser = TRSParser(filename)
        utils.add_lang_tag(trs_parser, json_dict, language)


@app.command()
def prt(
    folder: Annotated[
        Path | None,
        typer.Argument(help="The folder containing the .trs files", show_default=str(Path.cwd())),
    ] = None,
    file: Annotated[
        Path | None,
        typer.Option(help="A single file to process instead of a whole folder"),
    ] = None,
    verbose: Annotated[
        bool,
        typer.Option("--verbose", "-v", help="Print the parsed transcription"),
    ] = False,
) -> None:
    """
    Prints a short description of the TRS file. If verbose, prints the parsed transcription too.
    """
    if folder is None:
        folder = Path.cwd()
    for filename in get_files(folder, file, "trs"):
        print(f"Processing file: {filename}")
        transcription = parse_trs_file(filename)
        stats = get_transcription_stats(transcription)
        print_transcription_stats(stats)

    if verbose:
        simplified_transcription = simplify_transcription(transcription)
        print(simplified_transcription)


@app.command(
    short_help="Pre-annotates named entities in .trs files",
)
def pne(
    folder: Annotated[
        Path | None,
        typer.Argument(help="The folder containing the .trs files", show_default=str(Path.cwd())),
    ] = None,
    file: Annotated[
        Path | None,
        typer.Option(help="A single file to process instead of a whole folder"),
    ] = None,
) -> None:  # TODO: Get a pre-annotation json file to understand and test
    # the utils.pre_annotate function, and add the required tsv and JSON
    # files as arguments.
    """Pre-annotates the input TRS using the table created with the
    `ne` command as a custom annotation dictionary."""
    if folder is None:
        folder = Path.cwd()
    tsv_files: list[Path] = get_files(folder, file, "tsv")
    if not tsv_files:
        print("\N{WARNING SIGN} File not found. Run `ne` command to create the table.")
        return
    named_entities_tables = [
        table
        for tsv_file in tsv_files
        if (table := named_entities.read_tsv_ne_and_check_format(tsv_file))
    ]
    folder_out = folder / "pne"
    folder_out.mkdir(parents=True, exist_ok=True)
    for filename in get_files(folder, file, "trs"):
        trs_parser = parse_trs_file(filename)
        for named_entities_table in named_entities_tables:
            trs_built_from_table = create_trs_from_ne_table(
                filename.name, trs_parser, named_entities_table
            )
            write_trs(trs_built_from_table, folder_out / filename.name)


@app.command(
    short_help="Extracts report sections from .trs files",
)
def tmp(
    folder: Annotated[
        Path | None,
        typer.Argument(help="The folder containing the .trs files", show_default=str(Path.cwd())),
    ] = None,
    file: Annotated[
        Path | None,
        typer.Option(help="A single file to process instead of a whole folder"),
    ] = None,
) -> None:  # FIXME: The tmp command was broken in commit
    # 30c7b1f777280dd461bd25ce0d67e5bd41830c91, which changed the
    # retrieve_contents method. This method will have to be carefully
    # refactored, too.
    """Extracts report sections from .trs files.
    Saves the extractions in a folder [folder]/tmp"""
    if folder is None:
        folder = Path.cwd()
    for filename in get_files(folder, file, "trs"):
        trs_parser = TRSParser(filename)
        trs_parser.trs_tmp()


@app.command(
    short_help="Extracts random segments or named entities from .trs files",
)
def rs(
    folder: Annotated[
        Path | None,
        typer.Argument(help="The folder containing the .trs files", show_default=str(Path.cwd())),
    ] = None,
    file: Annotated[
        Path | None,
        typer.Option(help="A single file to process instead of a whole folder"),
    ] = None,
    ne: Annotated[
        bool,
        typer.Option("--ne", help="Sample named entities instead of segments"),
    ] = False,
) -> None:
    """Calculates the minimum sample needed for the validation of the
    input TRS transcription and extracts random segments according to a
    given quantity.

    Saves them in [folder]/sample_segments_[n].tsv, with the audio segments
    in [folder]/validation/. Use `vg` to launch the validation GUI afterwards.

    With --ne, samples named entities instead and saves them in
    [folder]/sample_ne_[n].tsv, with the audio segments in
    [folder]/validation_ne/. Use `vg --ne` to launch the validation GUI.

    If a sample already exists, does not sample again:

    - not validated yet: use `vg` (`vg --ne`)
    - validation incomplete: use `vg` (`vg --ne`) to resume it
    - validation complete: asks whether to re-run the sampling. If so, the
      previous TSV files and audio folder are kept with a timestamped
      .bak suffix (rename them back to restore)
    """
    if folder is None:
        folder = Path.cwd()
    save_folder = file.parent.absolute() if file else folder.absolute()
    mode = NE_MODE if ne else SEGMENT_MODE
    vg_cmd = "vg --ne" if ne else "vg"

    sample_tsv = next(save_folder.glob(f"{mode.sample_prefix}_*.tsv"), None)
    validated_tsv = next(save_folder.glob(f"{mode.sample_prefix}_*_validated.tsv"), None)

    rerun = False
    if validated_tsv:
        if not is_validation_complete(validated_tsv):
            typer.echo(f"Validation in progress: {validated_tsv}. Use `{vg_cmd}` to resume it")
            return
        typer.echo(f"Validation already completed: {validated_tsv}")
        if not typer.confirm("Re-run sampling?"):
            return
        rerun = True
    elif sample_tsv:
        typer.echo(f"Sample already exists: {sample_tsv}. Use `{vg_cmd}` to launch the validation")
        return

    files: list[Path] = get_files(folder, file, "trs")
    transcriptions = [parse_trs_file(f) for f in files]
    try:
        sample = sampling.random_sampling(transcriptions, ne=ne)
    except ValueError as e:
        typer.echo(str(e), err=True)
        raise typer.Exit(code=1) from None

    # Only after the sample size was entered, so that an abort keeps the old results.
    if rerun:
        for backup in archive_previous(save_folder, mode):
            typer.echo(f"Previous result kept as {backup.name}")

    sample_tsv = save_folder / f"{mode.sample_prefix}_{len(sample)}.tsv"
    if ne:
        write_nes_to_tsv(sample, sample_tsv)
    else:
        write_sampled_segments_to_tsv(sample, sample_tsv)
    sampling.extract_segments(
        sample_tsv, id_column=mode.id_col, out_folder_name=mode.audio_dir_name
    )
    typer.echo(
        f"Saved {len(sample)} samples to {sample_tsv}. Use `{vg_cmd}` to launch the validation"
    )


@app.command(
    short_help="Launches the validation GUI on the sampled segments (or named entities)",
)
def vg(
    folder: Annotated[
        Path | None,
        typer.Argument(
            help="The folder containing the sample TSV created with the `rs` command",
            show_default=str(Path.cwd()),
        ),
    ] = None,
    ne: Annotated[
        bool,
        typer.Option("--ne", help="Validate the named entity sample (sample_ne_*.tsv)"),
    ] = False,
) -> None:
    """Launches the validation GUI on the most recent sample_segments_*.tsv
    (sample_ne_*.tsv with --ne) of the folder (a validated TSV is resumed).
    Extracts the audio segments first if they are missing. If the validation
    is already completed, asks whether to reopen it."""
    if folder is None:
        folder = Path.cwd()
    folder = folder.absolute()
    mode = NE_MODE if ne else SEGMENT_MODE
    rs_cmd = "rs --ne" if ne else "rs"
    pattern = f"{mode.sample_prefix}_*.tsv"
    tsv_file = max(
        folder.glob(pattern),
        key=lambda path: path.stat().st_mtime,
        default=None,
    )
    if tsv_file is None:
        typer.echo(f"No {pattern} found in {folder}. Run `{rs_cmd}` first", err=True)
        raise typer.Exit(code=1)
    if tsv_file.stem.endswith("_validated") and is_validation_complete(tsv_file):
        typer.echo(f"Validation already completed: {tsv_file}")
        if not typer.confirm("Reopen it?"):
            typer.echo(f"Run `{rs_cmd}` to sample again")
            return
    if not any((folder / mode.audio_dir_name).glob("*.wav")):
        typer.echo("Extracting audio segments...")
        sampling.extract_segments(
            tsv_file, id_column=mode.id_col, out_folder_name=mode.audio_dir_name
        )

    from PyQt6.QtWidgets import QApplication

    from trsproc.validation.gui import TranscriptionValidatorGUI

    qt_app = QApplication([])
    window = TranscriptionValidatorGUI(paths=make_paths(str(tsv_file), mode))
    window.show()
    qt_app.exec()


TRS_SUFFIX = ".trs"
TEXTGRID_SUFFIX = ".TextGrid"
# What a damaged file raises:
# the errors of the TextGrid tools and of lxml (an unreadable encoding comes as an OSError),
# the values the TRS parser rejects,
# and anything the DTD does not catch (pydantic then does, or float() does).
CONVERSION_ERRORS = (
    TextGridError,
    XMLSyntaxError,
    DocumentInvalid,
    ValidationError,
    ValueError,
    OSError,
)


def _reason(error: Exception) -> str:
    """One-line description of a conversion error."""
    # pydantic lists every rejected value: keep the place and the reason of each one.
    if isinstance(error, ValidationError):
        return "; ".join(
            f"{'.'.join(str(part) for part in item['loc'])}: {item['msg']}"
            for item in error.errors()
        )
    return str(error).replace("\n", " ")


def _inline_mode(value: str) -> str:
    """Reject an inline mode the conversion does not know."""
    if value not in INLINE_MODES:
        raise typer.BadParameter(f"must be one of {', '.join(INLINE_MODES)}")
    return value


Inline = Annotated[
    str,
    typer.Option(
        callback=_inline_mode,
        help=(
            "How the inline elements are written in the TextGrids: `markers` for short "
            "bracket markers, `xml` for the TRS markup. Only the .trs to .TextGrid "
            "direction is affected."
        ),
        show_default=True,
    ),
]


def _newest_first(filenames: list[Path]) -> list[Path]:
    """Sort the files by name, the most recently modified first within a name.

    Both ``x.trs`` and ``x.TextGrid`` may be converted in one run,
    each one overwriting the other:
    the file modified last is converted first, so that its content is the one kept.

    Two TextGrids whose names differ only by case are still written to the same ``.trs`` file:
    the oldest one is then the one kept.
    """
    return sorted(filenames, key=lambda path: (path.with_suffix(""), -path.stat().st_mtime_ns))


def _convert(filename: Path, inline: str) -> None:
    """Convert one file to the other format, following its extension."""
    suffix = filename.suffix.lower()
    if suffix == TRS_SUFFIX:
        textgrid = transcription_to_textgrid(parse_trs_file(filename), inline)
        write_textgrid(textgrid, filename.with_suffix(TEXTGRID_SUFFIX))
    elif suffix == TEXTGRID_SUFFIX.lower():
        write_trs(
            textgrid_to_transcription(parse_textgrid_file(filename), filename),
            filename.with_suffix(TRS_SUFFIX),
        )
    else:
        raise typer.BadParameter(
            f"Unsupported file extension for {filename}: expected {TRS_SUFFIX} or .TextGrid"
        )


def _run_tg(folder: Path | None, file: Path | None, inline: str) -> None:
    """Convert every file of the folder, reporting the ones that fail."""
    failed = False
    for filename in _newest_first(get_files(folder, file, (TRS_SUFFIX, TEXTGRID_SUFFIX))):
        try:
            _convert(filename, inline)
        except CONVERSION_ERRORS as error:
            print(f"\N{WARNING SIGN} {filename}: {_reason(error)}")
            failed = True
    if failed:
        raise typer.Exit(code=1)


@app.command()
def tg(
    folder: Annotated[
        Path | None,
        typer.Argument(
            help="The folder containing the .trs and .TextGrid files",
            show_default=str(Path.cwd()),
        ),
    ] = None,
    file: Annotated[
        Path | None,
        typer.Option(help="A single file to process instead of a whole folder"),
    ] = None,
    inline: Inline = "markers",
) -> None:
    """Converts .trs files to .TextGrid files and .TextGrid files back to .trs files.

    The TextGrids are written in the lossless layout: every piece of information
    in the TRS file has one place in the TextGrid,
    so that converting back gives an equivalent file.
    TextGrids without a `TRS-meta` tier (the layout of the former `tg` command) are read too,
    but that layout cannot hold everything.

    When a folder holds both `x.trs` and `x.TextGrid`, each one is converted over the other,
    the file modified last first: its content is the one kept.

    A file that cannot be converted is reported and skipped;
    the exit code is then non-zero.
    """
    _run_tg(folder, file, inline)


@app.command(
    short_help="Extracts statistics from .trs files",
)
def vsi(
    folder: Annotated[
        Path | None,
        typer.Argument(help="The folder containing the .trs files", show_default=str(Path.cwd())),
    ] = None,
    file: Annotated[
        Path | None,
        typer.Option(help="A single file to process instead of a whole folder"),
    ] = None,
    report_only: Annotated[
        bool,
        typer.Option(
            "--report-only",
            "-r",
            help=(
                "Only consider 'report' sections (drop 'nontrans' and 'filler' sections from stats)"
            ),
        ),
    ] = False,
    verbose: Annotated[
        bool,
        typer.Option(
            "--verbose", "-v", help="Output one row per segment instead of per transcription"
        ),
    ] = False,
    delimiter: Annotated[
        str,
        typer.Option("-d", help="The delimiter to use in the columnar file", show_default="tab"),
    ] = "\t",
) -> None:
    """Produces a columnar file containing basic lexical information and
    statistics concerning the input TRS. By default, the output contains one row per
    transcription. With --verbose, it contains one row per segment instead.

    The default header row contains the following :

    \b
    - file_name: str
    - file_path: str
    - audio_file_path: str | None
    - nb_spk: int
      number of speakers defined in the file
    - nb_lang: int
      number of Event tags with type=language. If none found, defaults to 1
    - dur_audio: str | None
      waf file duration in seconds, if any
    - dur_trs: str
      duration according to the trs file (elapsed time - last segment time)
    - dur_trans: str
      duration in seconds of turns in 'report' sections
    - dur_nontrans: str
      duration in seconds of turns in non-report sections
    - nb_seg: int
      number of segments
    - nb_trans: int
      number of turns in 'report' sections
    - nb_nontrans: int
      number of turns in non-report sections
    - nb_pronpi: int
      number of 'pi' events, that is of not understandable speech
    - nb_tokens: int
      number of tokens. For latin alphabet, number of space-delimited sequences of characters
    - nb_ne: int
      number of named entity annotations.
    - mean_snr: float | None
      mean signal-to-noise ratio

    With --verbose, the header row contains the following segment-level values :

    \b
    - file_name: str
    - file_path: str
    - audio_file_path: str | None
    - n_segment: int
    - index of the segment in the whole transcription
    - duration: str
      duration of the segment in seconds
    - nb_tokens: int
      number of tokens in the segment
    - nb_pronpi: int
      number of 'pi' events, that is of not understandable speech
    - nb_ne: int
      number of named entity annotations
    - nb_lang: int
      number of language tags in the segment. If none found, defaults to 1
    - mean_snr: float | None
      mean signal-to-noise ratio for the segment
    """
    if folder is None:
        folder = Path.cwd()
    stats: list[TranscriptionStats | SectionStats] = []
    for filename in get_files(folder, file, "trs"):
        transcription = parse_trs_file(filename)
        if verbose:
            stats.extend(get_sections_stats(transcription, report_only))
        else:
            stats.append(get_transcription_stats(transcription, report_only))
    extension = "tsv" if delimiter == "\t" else "csv"
    file_path = folder / f"summary_validation-vsi.{extension}"
    write_stats_to_tsv(stats, file_path, delimiter)


@app.command(
    short_help="Extracts language information from .trs files",
)
def vsi_lang(
    folder: Annotated[
        Path | None,
        typer.Argument(help="The folder containing the .trs files", show_default=str(Path.cwd())),
    ] = None,
    file: Annotated[
        Path | None,
        typer.Option(help="A single file to process instead of a whole folder"),
    ] = None,
) -> None:
    # FIXME: command seems to be broken, don't know since when
    """Produces a tabular file containing basic information about the
    language tags present in the input TRS."""
    if folder is None:
        folder = Path.cwd()
    for filename in get_files(folder, file, "trs"):
        trs_parser = TRSParser(filename)
        trs_parser.summary_lang_trs()


@app.command(
    short_help="Extracts validation information from .trs files in a temporary folder",
)
def rpt(
    folder: Annotated[
        Path | None,
        typer.Argument(help="The folder containing the .trs files", show_default=str(Path.cwd())),
    ] = None,
    file: Annotated[
        Path | None,
        typer.Option(help="A single file to process instead of a whole folder"),
    ] = None,
) -> None:
    """Produces a tabular file containing validation information about
    segments and pauses in the report sections of the input TRS."""
    if folder is None:
        folder = Path.cwd()
    for filename in get_files(folder, file, "trs"):
        trs_parser = TRSParser(filename)
        utils.tmp_report(trs_parser)


@app.command(
    short_help="Computes SNR of the .trs file",
)
def snr(
    folder: Annotated[
        Path | None,
        typer.Argument(help="The folder containing the .trs files", show_default=str(Path.cwd())),
    ] = None,
    file: Annotated[
        Path | None,
        typer.Option(help="A single file to process instead of a whole folder"),
    ] = None,
) -> None:
    """Computes and prints the Signal-to-Noise ratio of the input .trs file or files
    if multiple files are present in the input folder"""
    if folder is None:
        folder = Path.cwd()
    for filename in get_files(folder, file, "trs"):
        transcription = parse_trs_file(filename)
        print(transcription.mean_snr, transcription.audio_file_path)
