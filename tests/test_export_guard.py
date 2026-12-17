import pytest
from export_guard import target_path, revision, staged_excel


def test_protect_source_and_hardlink(tmp_path):
    source = tmp_path / "sample.xlsx"
    source.write_bytes(b"original")
    alias = tmp_path / "alias.xlsx"
    alias.hardlink_to(source)
    for name in ("sample", "alias.xlsx", "../escape", r"..\escape", "C:escape", "NUL"):
        with pytest.raises(ValueError):
            target_path(tmp_path, name, [str(source)])
    assert target_path(tmp_path, "report", [str(source)]) == tmp_path / "report.xlsx"


def test_failed_or_concurrent_write_preserves_previous_file(tmp_path):
    target = tmp_path / "result.xlsx"
    target.write_bytes(b"original")
    with pytest.raises(RuntimeError):
        with staged_excel(target, revision(target)) as stage:
            stage.write_bytes(b"partial")
            raise RuntimeError()
    assert target.read_bytes() == b"original"
    with pytest.raises(FileExistsError):
        with staged_excel(target, revision(target)) as stage:
            stage.write_bytes(b"complete")
            target.write_bytes(b"new user data")
    assert target.read_bytes() == b"new user data"
