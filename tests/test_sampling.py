import pytest

from trsproc import sampling
from trsproc.new_parser import parse_trs_file

# _ask_sample_size is tested through the rs command (tests/cli/test_rs_command.py),
# since it reads the answer with input().


def test_random_sampling_empty_population_raises():
    with pytest.raises(ValueError):
        sampling.random_sampling([])


def test_build_segment_population_filters_nontrans(tmp_path):
    trs_path = tmp_path / "population.trs"
    trs_path.write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE Trans SYSTEM "trans-14.dtd">
<Trans>
  <Speakers>
    <Speaker id="spk1" name="spk1" type="male" />
  </Speakers>
  <Episode>
    <Section type="nontrans" startTime="0" endTime="1">
      <Turn speaker="spk1" startTime="0" endTime="1">
        <Sync time="0" />
      </Turn>
    </Section>
    <Section type="report" startTime="1" endTime="4">
      <Turn speaker="spk1" startTime="1" endTime="4">
        <Sync time="1" /> hello world
        <Sync time="2" /> second segment
        <Sync time="3" /> <Event desc="nontrans" type="noise" extent="instantaneous" />
      </Turn>
    </Section>
  </Episode>
</Trans>
""",
        encoding="utf-8",
    )

    population = sampling.build_segment_population([parse_trs_file(trs_path)])

    assert [s.segment_content for s in population] == ["hello world", "second segment"]
    first, second = population
    assert first.prev_content == ""
    assert first.next_content == "second segment"
    assert second.next_content == "[nontrans]"
