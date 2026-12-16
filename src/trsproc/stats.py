from collections import defaultdict

from trsproc.models import TrsprocModel
from trsproc.models.transcription import Transcription
from trsproc.named_entities import extract_nes_from_speechturn, extract_nes_from_transcription
from trsproc.signal import get_duration, wada_snr


class TranscriptionStats(TrsprocModel):
    file_name: str
    file_path: str
    audio_file_path: str | None
    nb_spk: int
    """number of speakers defined in the file"""
    nb_lang: int
    """number of Event tags with type=language. If none found, defaults to 1"""
    dur_audio: str | None
    """waf file duration in seconds, if any"""
    dur_trs: str
    """Duration according to the trs file (elapsed time - last segment time)"""
    dur_trans: str
    """duration in seconds of turns in 'report' sections"""
    dur_nontrans: str
    """duration in seconds of turns in non-report sections"""
    nb_seg: int
    """number of segments"""
    nb_trans: int
    """number of turns in 'report' sections"""
    nb_nontrans: int
    """number of turns in non-report sections"""
    nb_pronpi: int
    """number of 'pi' events, that is of not understandable speech"""
    nb_tokens: int
    """number of tokens. For latin alphabet, number of space-delimited sequences of characters"""
    nb_ne: int
    """number of named entity annotations."""
    mean_snr: float | None
    """mean signal-to-noise ratio"""


class SectionStats(TrsprocModel):
    file_name: str
    file_path: str
    audio_file_path: str | None
    n_segment: int
    """index of the segment in the whole transcription"""
    duration: str
    """duration of the segment in seconds"""
    nb_tokens: int
    """number of tokens. For latin alphabet, number of space-delimited sequences of characters"""
    nb_pronpi: int
    """number of 'pi' events, that is of not understandable speech"""
    nb_ne: int
    """number of named entity annotations"""
    nb_lang: int
    """number of Event tags with type=language. If none found, defaults to 1"""
    mean_snr: float | None
    """mean signal-to-noise ratio for the segment"""


def get_sections_stats(
    transcription: Transcription,
    report_only: bool = False,
) -> list[SectionStats]:
    stats: list[SectionStats] = []
    tr = transcription.model_copy()
    if report_only:
        tr.turns = [turn for turn in tr.turns if turn.trs_section.type == "report"]
    af = transcription.audio_file_path
    sections = defaultdict(list)
    for turn in tr.turns:
        sections[turn.trs_section].append(turn)
    for i, (section, turns) in enumerate(sections.items(), start=1):
        mean_snr = wada_snr(af, section.start, section.end) if af is not None else None
        stats.append(
            SectionStats(
                file_name=str(tr.trs_file_path.name),
                file_path=str(tr.trs_file_path.absolute()),
                audio_file_path=str(af) if af else None,
                n_segment=i,
                duration=f"{sum(turn.duration for turn in turns):.2f}",
                nb_tokens=sum(turn.nb_tokens for turn in turns),
                nb_pronpi=sum(turn.nb_pronpi for turn in turns),
                nb_ne=sum(
                    len(extract_nes_from_speechturn(turn, transcription, segment_rank=1))
                    for turn in turns
                ),
                nb_lang=len([language for turn in turns for language in turn.languages]) or 1,
                mean_snr=mean_snr,
            )
        )
    return stats


def get_transcription_stats(
    transcription: Transcription,
    report_only: bool = False,
) -> TranscriptionStats:
    tr = transcription.model_copy()
    if report_only:
        tr.turns = [turn for turn in tr.turns if turn.trs_section.type == "report"]
    af = transcription.audio_file_path
    duration = f"{get_duration(af):.2f}" if af is not None else None
    nb_ne = len(extract_nes_from_transcription(tr))
    ### Wada snr on each segment then mean of the list
    mean_snr = transcription.mean_snr if af is not None else None

    return TranscriptionStats(
        file_name=str(tr.trs_file_path.name),
        file_path=str(tr.trs_file_path.absolute()),
        audio_file_path=str(af) if af else None,
        nb_spk=tr.nb_speakers,
        nb_lang=tr.nb_languages,
        dur_audio=duration,
        dur_trs=f"{tr.duration:.2f}",
        dur_trans=f"{tr.duration_transcribed_turns:.2f}",
        dur_nontrans=f"{tr.duration_non_transcribed_turns:.2f}",
        nb_seg=tr.nb_turns,
        nb_trans=tr.nb_transcribed_turns,
        nb_nontrans=tr.nb_non_transcribed_turns,
        nb_pronpi=tr.nb_pronpi,
        nb_tokens=tr.nb_tokens,
        nb_ne=nb_ne,
        mean_snr=mean_snr,
    )


def print_transcription_stats(stats: TranscriptionStats) -> None:
    print(f"File Name: {stats.file_name}")
    print(f"Audio Duration: {stats.dur_audio}")
    print(f"Number of Speakers: {stats.nb_spk}")
    print(f"Transcription Duration: {stats.dur_trans}")
    print(f"Number of Segments: {stats.nb_seg}")
    print(f"Number of Tokens: {stats.nb_tokens}")
