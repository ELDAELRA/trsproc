from trsproc.validation.io import NE_MODE, SEGMENT_MODE, is_validation_complete, make_paths


def test_make_paths_adds_validated_suffix(tmp_path):
    tsv = tmp_path / "sample_ne_5.tsv"
    tsv.touch()
    paths = make_paths(tsv, NE_MODE)
    assert paths.output_path.name == "sample_ne_5_validated.tsv"
    assert paths.audio_dir == tmp_path / NE_MODE.audio_dir_name


def test_make_paths_keeps_validated_tsv(tmp_path):
    tsv = tmp_path / "sample_segments_5_validated.tsv"
    tsv.touch()
    assert make_paths(tsv, SEGMENT_MODE).output_path == tsv


HEADER = "file_name\tsegment_id\ttranscription\tvalidated\n"


def test_is_validation_complete(tmp_path):
    tsv = tmp_path / "sample.tsv"
    tsv.write_text(HEADER + "f\t0\ttext\t1\nf\t1\ttext\t1\n", encoding="utf-8")
    assert is_validation_complete(tsv)
    tsv.write_text(HEADER + "f\t0\ttext\t1\nf\t1\ttext\t0\n", encoding="utf-8")
    assert not is_validation_complete(tsv)


def test_is_validation_complete_without_column(tmp_path):
    tsv = tmp_path / "sample.tsv"
    tsv.write_text("file_name\tsegment_id\nf\t1\n", encoding="utf-8")
    assert not is_validation_complete(tsv)
