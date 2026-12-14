import csv
import random
from collections import defaultdict
from pathlib import Path

from pydantic import Field

from trsproc.models import Event, SpeechTurn, Transcription, TrsprocModel, Utterance
from trsproc.named_entities import NamedEntity, extract_nes_from_transcription
from trsproc.parser import praat_snr_for_segment

PAD_MS = 300


class SampledSegment(TrsprocModel):
    file_name: str
    segment_start: float
    segment_content: str = Field(serialization_alias="transcription")
    segment_end: float
    segment_duration: float
    segment_id: int
    nb_tokens: int
    speaker: str
    speaker_sex: str
    snr: float | None = None
    prev_content: str
    next_content: str


def _segment_text(speechturn: SpeechTurn) -> str:
    """Segment text as shown to the validators: the utterances, with the
    [nontrans], [pronpi] and [lang=...] markers the old parser used."""
    parts: list[str] = []
    for element in speechturn.content:
        if isinstance(element, Utterance):
            parts.append(element.text)
        elif isinstance(element, Event):
            if element.desc == "nontrans":
                parts.append("[nontrans]")
            elif element.desc == "pi":
                parts.append("[pronpi]")
            elif element.type == "language" and element.extent == "begin":
                parts.append(f"[lang={element.desc}-]")
            elif element.type == "language" and element.extent == "end":
                parts.append(f"[-lang={element.desc}]")
    return " ".join(parts)


def build_segment_population(transcriptions: list[Transcription]) -> list[SampledSegment]:
    population: list[SampledSegment] = []

    for transcription in transcriptions:
        turns = transcription.turns
        af = transcription.audio_file_path

        for i, speechturn in enumerate(turns):
            if speechturn.trs_section.type == "nontrans" or speechturn.has_overlap:
                continue

            text = _segment_text(speechturn)
            if text == "[nontrans]":
                continue

            speaker = speechturn.speakers[0].name if speechturn.speakers else ""
            speaker_sex = (
                speechturn.speakers[0].type
                if (speechturn.speakers and speechturn.speakers[0].type is not None)
                else "unknown"
            )

            # TODO: replace praat_snr_for_segment with a new SNR function.
            snr = praat_snr_for_segment(str(af), speechturn.start, speechturn.end) if af else None

            population.append(
                SampledSegment(
                    file_name=transcription.trs_file_path.stem,
                    segment_start=speechturn.start,
                    segment_content=text,
                    segment_end=speechturn.end,
                    segment_duration=speechturn.duration,
                    segment_id=i + 1,
                    nb_tokens=len(text.split()),
                    speaker=speaker,
                    speaker_sex=speaker_sex,
                    snr=snr,
                    prev_content=_segment_text(turns[i - 1]) if i > 0 else "",
                    next_content=_segment_text(turns[i + 1]) if i + 1 < len(turns) else "",
                )
            )
    return population


def _compute_minimum_sample(population_size: int) -> int:
    """Compute the minimum sample size for a given population size."""
    return round(
        ((3.84 * (0.5 * (1 - 0.5))) / (0.05 * 0.05))
        / (1 + (3.84 * (0.5 * (1 - 0.5))) / ((0.05 * 0.05) * population_size))
    )


def _ask_sample_size(minimum: int, population_size: int) -> int:
    """Ask the user for the final sample size, re-asking until the input is valid."""
    minimum = min(minimum, population_size)
    while True:
        answer = (
            input(
                f"Population: {population_size}, minimum sample size: {minimum}. "
                "Enter 'y' to accept the minimum, or a sample size: "
            )
            .strip()
            .lower()
        )

        if answer == "y":
            return minimum

        if answer.isdigit() and 1 <= int(answer) <= population_size:
            size = int(answer)
            if size < minimum:
                print(f"Warning: {size} is below the minimum sample size ({minimum}).")
            return size

        print(f"Invalid input. Enter 'y' or a number between 1 and {population_size}.")


def random_sampling(
    transcriptions: list[Transcription], ne: bool = False
) -> list[SampledSegment] | list[NamedEntity]:
    """Randomly sample segments from a list of transcriptions."""
    if ne:
        population = []
        for transcription in transcriptions:
            population.extend(extract_nes_from_transcription(transcription))
    else:
        population = build_segment_population(transcriptions)

    if not population:
        raise ValueError("Population is empty, cannot sample from it.")

    minimum_size = _compute_minimum_sample(len(population))
    final_size = _ask_sample_size(minimum_size, len(population))

    return random.Random(42).sample(population, final_size)


# Workaround. On some Windows setups the validation GUI cuts off the last
# ~100-250 ms of short WAV files (cause unknown), so silence is appended to each
# segment.
def extract_segments(
    tsv_file_path: Path,
    id_column: str = "segment_id",
    out_folder_name: str = "validation",
    pad_ms: int = PAD_MS,
) -> None:
    base_folder = tsv_file_path.parent
    out_folder = base_folder / out_folder_name
    out_folder.mkdir(exist_ok=True)

    segments_by_file = defaultdict(list)

    with open(tsv_file_path, encoding="utf-8") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for row in reader:
            if not row["segment_start"]:  # skip the TOTAL_SUM row of a validated TSV
                continue
            file_name = Path(row["file_name"]).name.removesuffix(".trs")
            segments_by_file[file_name].append(
                {
                    "segment_id": row[id_column],
                    "start": float(row["segment_start"]),
                    "end": float(row["segment_end"]),
                }
            )

    import librosa
    import soundfile as sf

    for file_name, segments in segments_by_file.items():
        audio_path = base_folder / f"{file_name}.wav"

        if not audio_path.exists():
            print(f"\N{WARNING SIGN} Missing audio: {audio_path}")
            continue

        y, sr = librosa.load(audio_path, sr=None, mono=True)
        pad_samples = max(0, round(pad_ms / 1000 * sr))

        for segment in segments:
            segment_id = segment["segment_id"]
            start_sample = max(0, min(round(segment["start"] * sr), len(y)))
            end_sample = max(0, min(round(segment["end"] * sr), len(y)))

            segment_audio = y[start_sample:end_sample]

            if len(segment_audio) == 0:
                print(f"\N{WARNING SIGN} Empty segment (skipped): {file_name} / {segment_id}")
                continue

            segment_audio = librosa.util.fix_length(
                segment_audio, size=len(segment_audio) + pad_samples
            )

            sf.write(out_folder / f"{file_name}_{segment_id}.wav", segment_audio, sr)
