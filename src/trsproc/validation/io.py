#!/usr/bin/env python3
"""Validation I/O utilities for the trsproc GUI.

Provides dataclasses and helper functions for loading, manipulating, and
saving validation TSV files used by the :class:`TranscriptionValidatorGUI`.

Two validation modes exist (see :data:`SEGMENT_MODE` and :data:`NE_MODE`).
Everything that differs between them (column names, audio folder, window
title, error counters...) lives in a :class:`ValidationMode`, so the GUI
itself stays generic.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import pandas as pd

COL_FILE = "file_name"
COL_SEG = "segment_id"
COL_TRANS = "transcription"
COL_ERR_SEG = "nb_erreur_seg"
COL_ERR_TRANS = "nb_erreur_trans"
COL_ERR_LABEL = "nb_erreur_label"
COL_ERR_BOUNDARY = "nb_erreur_boundary"
COL_VALIDATED = "validated"  # 0/1 completed marker
SUMMARY_MARKER = "TOTAL_SUM"


@dataclass(frozen=True)
class ErrorCounter:
    """One error counter shown in the GUI and saved in the validated TSV.

    Attributes:
        column: Name of the column the counter is saved in.
        label: Text displayed above the counter (and in the final summary).
        max_value: Highest value the counter accepts (1 makes it a yes/no flag).
    """

    column: str
    label: str
    max_value: int = 100


@dataclass(frozen=True)
class ValidationMode:
    """Everything that differs between the segment and the NE validation.

    Attributes:
        key: Short identifier of the mode (``"segment"`` or ``"ne"``).
        id_col: Column identifying a row inside a file (used in the wav name).
        text_col: Column holding the text shown in the transcript viewer.
        audio_dir_name: Name of the folder containing the extracted wav files.
        sample_prefix: Prefix of the sample TSV names (``{prefix}_{n}.tsv``).
        window_title: Title of the GUI window.
        counters: Error counters, in display order. The first two get the
            keyboard shortcuts (Left/Right and Down/Up).
        show_context: Whether the Before/After context boxes are displayed.
        show_entity: Whether the named entity line is displayed.
    """

    key: str
    id_col: str
    text_col: str
    audio_dir_name: str
    sample_prefix: str
    window_title: str
    counters: tuple[ErrorCounter, ...]
    show_context: bool = True
    show_entity: bool = False


SEGMENT_MODE = ValidationMode(
    key="segment",
    id_col=COL_SEG,
    text_col=COL_TRANS,
    audio_dir_name="validation",
    sample_prefix="sample_segments",
    window_title="Audio Transcription Validation Tool",
    counters=(
        ErrorCounter(COL_ERR_SEG, "Segment Errors"),
        ErrorCounter(COL_ERR_TRANS, "Transcript Errors"),
    ),
    show_context=True,
    show_entity=False,
)

NE_MODE = ValidationMode(
    key="ne",
    id_col="ne_rank",
    text_col="segment_content",
    audio_dir_name="validation_ne",
    sample_prefix="sample_ne",
    window_title="Audio Named Entity Validation Tool",
    counters=(
        # one row = one entity: it is either wrong (1) or not (0)
        ErrorCounter(COL_ERR_LABEL, "Label Errors", max_value=1),
        ErrorCounter(COL_ERR_BOUNDARY, "Boundary Errors", max_value=1),
    ),
    show_context=False,
    show_entity=True,
)


@dataclass(frozen=True)
class ValidationPaths:
    """Structured container for validation file paths.

    Attributes:
        input_path: Path to the input TSV file.
        audio_dir: Directory containing audio segment WAV files.
        output_path: Path where the validated TSV will be saved.
        mode: The validation mode the paths were resolved for.
    """

    input_path: Path
    audio_dir: Path
    output_path: Path
    mode: ValidationMode = SEGMENT_MODE


def make_paths(tsv_path, mode: ValidationMode = SEGMENT_MODE):
    """Resolve the input, audio, and output paths for a validation TSV.

    Args:
        tsv_path: Path to the sample TSV file.
        mode: The validation mode (decides the audio folder name).

    Returns:
        A :class:`ValidationPaths` instance with resolved paths.

    Raises:
        FileNotFoundError: If the TSV file does not exist.
    """
    input_path = Path(tsv_path)
    if not input_path.exists():
        raise FileNotFoundError(f"TSV not found: {input_path}")

    audio_dir = input_path.parent / mode.audio_dir_name

    if input_path.stem.endswith("_validated"):
        output_path = input_path
    else:
        output_path = input_path.with_name(input_path.stem + "_validated" + input_path.suffix)

    return ValidationPaths(
        input_path=input_path,
        audio_dir=audio_dir,
        output_path=output_path,
        mode=mode,
    )


def load_validation_tsv(input_path, mode: ValidationMode = SEGMENT_MODE):
    """Load and normalize a validation TSV file into a DataFrame.

    Adds the missing counter columns and ``validated`` with default values
    and filters out the summary row.

    Args:
        input_path: Path to the validation TSV file.
        mode: The validation mode (decides the required and counter columns).

    Returns:
        A normalized pandas DataFrame with the sampled rows.

    Raises:
        KeyError: If any required column is missing from the TSV.
    """
    df = pd.read_csv(
        input_path,
        sep="\t",
        dtype={COL_FILE: str, mode.id_col: str},
        keep_default_na=False,
    )

    if mode.text_col == COL_TRANS and COL_TRANS not in df.columns and "transcript" in df.columns:
        df = df.rename(columns={"transcript": COL_TRANS})

    for col in (COL_FILE, mode.id_col, mode.text_col):
        if col not in df.columns:
            raise KeyError(f"Missing required column: {col}")

    df = df[df[COL_FILE].astype(str) != SUMMARY_MARKER].copy()
    for counter in mode.counters:
        if counter.column not in df.columns:
            df[counter.column] = 0
        df[counter.column] = (
            pd.to_numeric(df[counter.column], errors="coerce").fillna(0).astype(int)
        )

    if COL_VALIDATED not in df.columns:
        df[COL_VALIDATED] = 0
    df[COL_VALIDATED] = pd.to_numeric(df[COL_VALIDATED], errors="coerce").fillna(0).astype(int)
    df[COL_VALIDATED] = (df[COL_VALIDATED] != 0).astype(int)

    return df.reset_index(drop=True)


def compute_totals(df, mode: ValidationMode = SEGMENT_MODE):
    """Compute the total of each error counter from a validated DataFrame.

    Args:
        df: The validated pandas DataFrame.
        mode: The validation mode (decides the counter columns).

    Returns:
        A tuple with one total per counter of the mode, in the same order.
    """

    return tuple(int(df[counter.column].sum()) for counter in mode.counters)


def build_output_df_with_summary(df, mode: ValidationMode = SEGMENT_MODE):
    """Append a ``TOTAL_SUM`` summary row to the validated DataFrame.

    Args:
        df: The validated pandas DataFrame.
        mode: The validation mode (decides the counter columns).

    Returns:
        A new DataFrame with the summary row appended.
    """
    totals = compute_totals(df, mode)

    out = df.copy()
    summary = dict.fromkeys(out.columns, "")
    summary[COL_FILE] = SUMMARY_MARKER
    summary[mode.id_col] = ""
    for counter, total in zip(mode.counters, totals, strict=True):
        summary[counter.column] = total

    return pd.concat([out, pd.DataFrame([summary])], ignore_index=True)


def save_validated_tsv_atomic(df, output_path, mode: ValidationMode = SEGMENT_MODE):
    """Save the validated DataFrame to a TSV file atomically.

    Writes to a temporary file first, then replaces the original to avoid
    data corruption from partial writes.

    Args:
        df: The validated pandas DataFrame (without the summary row).
        output_path: Path where the validated TSV will be saved.
        mode: The validation mode (decides the counter columns of the summary).
    """
    tmp_path = output_path.with_suffix(output_path.suffix + ".tmp")
    output_df = build_output_df_with_summary(df, mode)
    output_df.to_csv(tmp_path, sep="\t", index=False)
    tmp_path.replace(output_path)

    return


def is_validation_complete(tsv_path):
    """Check whether all segments in the validation TSV have been validated.

    Args:
        tsv_path: Path to the validated TSV file.

    Returns:
        ``True`` if all segments have ``validated == 1``, ``False`` otherwise.
    """
    df = pd.read_csv(tsv_path, sep="\t")
    if COL_VALIDATED not in df.columns:
        return False

    return df[COL_VALIDATED].all()


def archive_previous(save_folder: Path, mode) -> list[Path]:
    """Renames the previous samples (any size) and audio folder with a timestamped .bak suffix."""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    targets = list(save_folder.glob(f"{mode.sample_prefix}_*.tsv"))
    audio_dir = save_folder / mode.audio_dir_name
    if audio_dir.exists():
        targets.append(audio_dir)
    moved = []
    for path in targets:
        bak = path.with_name(f"{path.name}.{stamp}.bak")
        path.rename(bak)
        moved.append(bak)
    return moved
