from pathlib import Path

from pydantic import SerializeAsAny

from trsproc.models.base import TrsprocModel
from trsproc.models.transcription import (
    Event,
    Speaker,
    SpeechTurn,
    SpeechTurnElement,
    Transcription,
    Utterance,
)
from trsproc.models.trs import Topic, TRSEpisode, TRSSection, TRSTrans, TRSTurn


class SimplifiedSpeaker(TrsprocModel):
    id: str


class SimplifiedUtterance(SpeechTurnElement):
    text: str
    speaker: SimplifiedSpeaker | None = None


class SimplifiedSpeechTurn(TrsprocModel):
    start: float
    end: float
    speakers: list[Speaker]
    content: SerializeAsAny[list[SpeechTurnElement]]
    trs_turn: TRSTurn
    trs_section: TRSSection

    @property
    def text(self) -> str:
        return " ".join(
            utterance.text
            for utterance in self.content
            if isinstance(utterance, SimplifiedUtterance)
        )

    @property
    def duration(self) -> float:
        return self.end - self.start

    @property
    def has_overlap(self) -> bool:
        return len(self.speakers) > 1

    def get_speaker_idx(self, id: str) -> str:
        """Helper method to get the index of a speaker with a given id.
        Used to write .trs for turns with overlap (Who tag)"""
        for i, speaker in enumerate(self.speakers):
            if speaker.id == id:
                return str(i + 1)

        raise ValueError(f"Unknown speaker ID {id}, can't determine who is speaking in the overlap")


class SimplifiedTranscription(TrsprocModel):
    trs_file_path: Path
    speakers: list[Speaker]
    topics: list[Topic]
    turns: list[SimplifiedSpeechTurn]
    trs_episode: TRSEpisode
    trs_trans: TRSTrans

    @property
    def audio_file_path(self) -> Path | None:
        """Returns the audio file path as defined in the trs file, as an absolute path.
        If that path doesn't exist, tries to guess the audio path based on the trs path.
        If none exist, returns None
        """
        candidates = (
            self.trs_trans.audio_filename,
            self.trs_file_path,
        )
        for candidate in candidates:
            if candidate and (path := Path(candidate).with_suffix(".wav")).exists():
                return path.absolute()
        return None

    @property
    def text(self) -> str:
        return " ".join([turn.text for turn in self.turns])

    @property
    def nb_tokens(self) -> int:
        # TODO : adapt for jkz alphabets, where a token is a character rather than a word
        return len(self.text.split())

    @property
    def utterances(self) -> list[SimplifiedUtterance]:
        return [
            utterance
            for turn in self.turns
            for utterance in turn.content
            if isinstance(utterance, SimplifiedUtterance)
        ]

    @property
    def nb_turns(self) -> int:
        return len(self.turns)

    @property
    def nb_speakers(self) -> int:
        return len(self.speakers)

    @property
    def languages(self) -> set[str]:
        return {
            event.desc
            for turn in self.turns
            for event in turn.content
            if isinstance(event, Event)
            if event.type == "language" and event.extent != "end"
        }

    @property
    def nb_languages(self) -> int:
        if not self.languages:
            return 1
        return len(self.languages)

    @property
    def duration_transcribed_turns(self) -> float:
        return sum(turn.duration for turn in self.turns if turn.text)

    @property
    def nb_transcribed_turns(self) -> int:
        return len([turn for turn in self.turns if turn.text])

    @property
    def duration_non_transcribed_turns(self) -> float:
        return sum(turn.duration for turn in self.turns if not turn.text)

    @property
    def nb_non_transcribed_turns(self) -> int:
        return len([turn for turn in self.turns if not turn.text])

    @property
    def nb_pronpi(self) -> int:
        return len(
            [
                event
                for turn in self.turns
                for event in turn.content
                if isinstance(event, Event)
                and (
                    event.desc == "pi"
                    or (event.type == "pronounce" and event.extent == "instantaneous")
                )
            ]
        )

    @property
    def duration(self) -> float:
        """Duration according to the trs file (elapsed time - last segment time)"""
        try:
            elapsed_time = float(self.trs_trans.elapsed_time)  # type: ignore
        except (ValueError, TypeError):
            elapsed_time = 0.0
        end = self.turns[-1].end if self.turns else 0.0
        return end - elapsed_time


def simplify_speaker(original_speaker: Speaker | None) -> SimplifiedSpeaker | None:
    if original_speaker is None:
        return None

    return SimplifiedSpeaker(id=original_speaker.id)


def simplify_utterance(original_utterance: Utterance) -> SimplifiedUtterance:
    simplified_speaker = simplify_speaker(original_utterance.speaker)

    return SimplifiedUtterance(text=original_utterance.text, speaker=simplified_speaker)


def simplify_speech_turn(turn: SpeechTurn) -> SimplifiedSpeechTurn:
    simplified_content = []

    for element in turn.content:
        if isinstance(element, Utterance):
            simplified_content.append(simplify_utterance(element))
        else:
            simplified_content.append(element)

    return SimplifiedSpeechTurn(
        start=turn.start,
        end=turn.end,
        speakers=turn.speakers,
        content=simplified_content,
        trs_turn=turn.trs_turn,
        trs_section=turn.trs_section,
    )


def simplify_transcription(transcription: Transcription) -> SimplifiedTranscription:
    simplified_turns = [simplify_speech_turn(turn) for turn in transcription.turns]

    return SimplifiedTranscription(
        trs_file_path=transcription.trs_file_path,
        speakers=transcription.speakers,
        topics=transcription.topics,
        turns=simplified_turns,
        trs_episode=transcription.trs_episode,
        trs_trans=transcription.trs_trans,
    )


def print_transcription_stats(stats):
    print(f"File Name: {stats.file_name}")
    print(f"Audio Duration: {stats.dur_audio}")
    print(f"Number of Speakers: {stats.nb_spk}")
    print(f"Transcription Duration: {stats.dur_trans}")
    print(f"Number of Segments: {stats.nb_seg}")
    print(f"Number of Tokens: {stats.nb_tokens}")
