"""Tests for the run-batch storage and metadata audit layer."""

from __future__ import annotations

import json

import pytest

import run_storage as rs


def _touch(path, text: str = "data"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_create_run_copies_raw_sources_and_writes_metadata(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    source = tmp_path / "sample.txt"
    _touch(source, "raw content")

    run = rs.create_run(workspace, "TPD", [source], {"mass_mg": 140}, timestamp="20260801-000000")

    assert run.root.name == "20260801-000000"
    assert (run.raw_dir / "sample.txt").read_text(encoding="utf-8") == "raw content"
    assert run.processed_dir.is_dir()
    assert run.preview_dir.is_dir()
    assert run.origin_dir.is_dir()
    metadata = run.metadata()
    assert metadata["status"] == "started"
    assert metadata["workflow"] == "TPD"
    assert metadata["params"] == {"mass_mg": 140}
    assert metadata["sources"][0]["sha256"] == rs._sha256(source)


def test_create_run_rejects_missing_source(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    with pytest.raises(rs.RunStorageError, match="不存在"):
        rs.create_run(workspace, "TPD", [tmp_path / "missing.txt"])


def test_update_status_and_record_output_are_atomic(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    source = tmp_path / "a.txt"
    _touch(source)
    run = rs.create_run(workspace, "PCT", [source], timestamp="20260801-111111")

    rs.update_run_status(run, "completed")
    output = tmp_path / "out.xlsx"
    _touch(output, "xlsx-bytes")
    target = rs.record_output(run, "processed", output)

    assert target == run.processed_dir / "out.xlsx"
    metadata = run.metadata()
    assert metadata["status"] == "completed"
    assert metadata["outputs"]["processed"][0]["name"] == "out.xlsx"


def test_list_runs_newest_first(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    source = tmp_path / "a.txt"
    _touch(source)
    rs.create_run(workspace, "TPD", [source], timestamp="20260801-000000")
    rs.create_run(workspace, "TPD", [source], timestamp="20260801-120000")

    infos = rs.list_runs(workspace)

    assert [info.timestamp for info in infos] == ["20260801-120000", "20260801-000000"]
    assert infos[0].workflow == "TPD"


def test_read_run_roundtrip(tmp_path):
    workspace = tmp_path / "ws"
    workspace.mkdir()
    source = tmp_path / "a.txt"
    _touch(source)
    rs.create_run(workspace, "循环性能", [source], timestamp="20260801-222222")

    run = rs.read_run(workspace, "20260801-222222")

    assert run.workflow == "循环性能"
    assert run.metadata_path.exists()
