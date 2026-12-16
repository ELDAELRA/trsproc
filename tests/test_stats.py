from pathlib import Path

from trsproc.new_parser import parse_trs_file
from trsproc.stats import (
    SectionStats,
    TranscriptionStats,
    get_sections_stats,
    get_transcription_stats,
)

test_file = Path(__file__).parent / "data" / "vsi" / "input" / "vsi_test.trs"


def _expected_segment_stats(
    n_segment: int,
    duration: str,
    nb_tokens: int,
    nb_pronpi: int,
    nb_ne: int,
    mean_snr: float,
) -> SectionStats:
    return SectionStats(
        file_name=test_file.name,
        file_path=str(test_file.absolute()),
        audio_file_path=str(test_file.with_suffix(".wav").absolute()),
        n_segment=n_segment,
        duration=duration,
        nb_tokens=nb_tokens,
        nb_pronpi=nb_pronpi,
        nb_ne=nb_ne,
        nb_lang=1,
        mean_snr=mean_snr,
    )


def test_stats():
    # Paths are removed because pytest generates a unique name for each test folder
    expected_stats = TranscriptionStats(
        file_name="vsi_test.trs",
        file_path="",
        audio_file_path="",
        nb_spk=3,
        nb_lang=2,
        dur_audio="120.49",
        dur_trs="120.49",
        dur_trans="103.14",
        dur_nontrans="17.35",
        nb_seg=22,
        nb_trans=17,
        nb_nontrans=5,
        nb_pronpi=3,
        nb_tokens=236,
        nb_ne=1,
        mean_snr=79.992,
    )
    transcription = parse_trs_file(test_file)
    stats = get_transcription_stats(transcription, False)
    stats.file_path = ""
    stats.audio_file_path = ""
    assert stats == expected_stats


def test_stats_report_only():
    expected_stats = TranscriptionStats(
        file_name="vsi_test.trs",
        file_path="",
        audio_file_path="",
        nb_spk=3,
        nb_lang=2,
        dur_audio="120.49",
        dur_trs="120.49",
        dur_trans="103.14",
        dur_nontrans="0.00",
        nb_seg=17,
        nb_trans=17,
        nb_nontrans=0,
        nb_pronpi=3,
        nb_tokens=196,
        nb_ne=1,
        mean_snr=13.17,
    )
    transcription = parse_trs_file(test_file)
    stats = get_transcription_stats(transcription, report_only=True)
    stats.file_path = ""
    stats.audio_file_path = ""
    assert stats == expected_stats


def test_segment_stats_report_only():
    transcription = parse_trs_file(test_file)
    stats = get_sections_stats(transcription, report_only=True)

    assert stats == [
        _expected_segment_stats(1, "16.03", 25, 1, 1, 13.17),
        _expected_segment_stats(2, "72.77", 142, 2, 0, 14.81),
        _expected_segment_stats(3, "14.34", 29, 0, 0, 9.82),
    ]


def test_segment_stats_all_sections():
    transcription = parse_trs_file(test_file)
    stats = get_sections_stats(transcription, report_only=False)

    assert stats == [
        _expected_segment_stats(1, "16.03", 25, 1, 1, 13.17),
        _expected_segment_stats(2, "72.77", 142, 2, 0, 14.81),
        _expected_segment_stats(3, "17.35", 40, 0, 0, 9.38),
        _expected_segment_stats(4, "14.34", 29, 0, 0, 9.82),
    ]
