from pathlib import Path

from trsproc.named_entities import extract_nes_from_speechturn, extract_nes_from_transcription
from trsproc.new_parser import parse_trs_file

TRS_TEMPLATE = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE Trans SYSTEM "trans-14.dtd">
<Trans>
  <Speakers>
    <Speaker id="spk1" name="spk1" type="male" />
  </Speakers>
  <Episode>
{episode}
  </Episode>
</Trans>
"""


def _write_trs(tmp_path: Path, name: str, episode: str) -> Path:
    trs_path = tmp_path / name
    trs_path.write_text(TRS_TEMPLATE.format(episode=episode), encoding="utf-8")
    return trs_path


def test_ne_extraction_without_any_turn(tmp_path):
    # An Episode with no Section is valid, but turns[0] used to raise IndexError.
    trs_path = _write_trs(tmp_path, "empty_episode.trs", "")
    assert extract_nes_from_transcription(parse_trs_file(trs_path)) == []


def test_ne_begin_and_end_in_different_speech_turns_is_ignored(tmp_path):
    # start_idx indexes speechturn.content, so a begin left open in one speech turn used to
    # slice the content of the next one with a stale index, yielding an empty entity.
    episode = """    <Section type="report" startTime="0" endTime="2">
      <Turn speaker="spk1" startTime="0" endTime="2">
        <Sync time="0" /> hello <Event desc="pers" type="entities" extent="begin" /> world
        <Sync time="1" /> second segment <Event desc="pers" type="entities" extent="end" /> tail
      </Turn>
    </Section>"""
    trs_path = _write_trs(tmp_path, "split_ne.trs", episode)
    assert extract_nes_from_transcription(parse_trs_file(trs_path)) == []


def test_extract_nes_from_speechturn(tmp_path):
    episode = """    <Section type="report" startTime="0" endTime="3">
      <Turn speaker="spk1" startTime="0" endTime="2">
        <Sync time="0" />
        <Event desc="loc" type="entities" extent="begin" /> New York
        <Event desc="loc" type="entities" extent="end" /> welcomed everyone
      </Turn>
      <Turn speaker="spk1" startTime="2" endTime="3">
        <Sync time="2" />
        <Event desc="pers" type="entities" extent="begin" /> Claude
        <Event desc="pers" type="entities" extent="end" /> wrote this
      </Turn>
    </Section>"""
    trs_path = _write_trs(tmp_path, "speechturn_ne.trs", episode)
    transcription = parse_trs_file(trs_path)

    entities = extract_nes_from_speechturn(
        transcription.turns[0], transcription, segment_rank=3, ne_rank_offset=4
    )

    assert len(entities) == 1
    entity = entities[0]
    assert entity.file_name == "speechturn_ne.trs"
    assert entity.ne_rank == 5
    assert entity.ne_class == "loc"
    assert entity.ne_content == "New York"
    assert entity.segment_rank == 3
    assert entity.segment_content == "New York welcomed everyone"
    assert entity.segment_start == 0
    assert entity.segment_end == 2
    assert entity.segment_duration == 2
    assert entity.speaker == "spk1"
    assert entity.speaker_sex == "male"

    transcription_entities = extract_nes_from_transcription(transcription)
    assert [entity.ne_rank for entity in transcription_entities] == [1, 2]
    assert [entity.segment_rank for entity in transcription_entities] == [1, 2]
