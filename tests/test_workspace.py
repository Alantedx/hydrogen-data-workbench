"""Tests for workspace creation, .hdw archive export/import and lineage."""

from __future__ import annotations

import json

import pytest

import workspace as ws


def test_create_workspace_builds_structure(tmp_path):
    folder = tmp_path / "ws1"

    workspace = ws.create_workspace(folder, "MgH2 项目")

    assert workspace.workspace_id
    assert workspace.name == "MgH2 项目"
    assert (folder / ws.WORKSPACE_FILE).exists()
    assert (folder / ws.CONDITIONS_FILE).exists()
    assert workspace.runs_dir.is_dir()
    assert workspace.conditions()["systems"] == []


def test_create_workspace_rejects_nonempty_folder(tmp_path):
    folder = tmp_path / "ws1"
    folder.mkdir()
    (folder / "keep.txt").write_text("x", encoding="utf-8")

    with pytest.raises(ws.WorkspaceError, match="非空"):
        ws.create_workspace(folder, "x")


def test_conditions_tree_persists(tmp_path):
    workspace = ws.create_workspace(tmp_path / "ws2", "项目")
    conditions = {
        "systems": [
            {
                "name": "MgH2-Ni 系列",
                "samples": [
                    {
                        "name": "MgH2-5Ni-B01",
                        "projects": [
                            {
                                "name": "TPD",
                                "conditions": [{"name": "450℃-批次1"}],
                            }
                        ],
                    }
                ],
            }
        ]
    }
    workspace.save_conditions(conditions)

    reopened = ws.open_workspace(tmp_path / "ws2")
    assert reopened.conditions()["systems"][0]["name"] == "MgH2-Ni 系列"


def test_open_workspace_rejects_invalid_folder(tmp_path):
    folder = tmp_path / "not_ws"
    folder.mkdir()
    with pytest.raises(ws.WorkspaceError, match="不是有效的"):
        ws.open_workspace(folder)


def test_export_and_inspect_archive(tmp_path):
    workspace = ws.create_workspace(tmp_path / "ws3", "样品A")
    (workspace.root / "notes.txt").write_text("hello", encoding="utf-8")
    archive = tmp_path / "sampleA.hdw"

    exported = ws.export_workspace_archive(workspace, archive)
    info = ws.inspect_archive(exported)

    assert exported.suffix == ".hdw"
    assert info.workspace_id == workspace.workspace_id
    assert info.file_count >= 2  # workspace.json + conditions.json + notes.txt
    assert info.sha256


def test_import_takeover_keeps_identity(tmp_path):
    workspace = ws.create_workspace(tmp_path / "wsA", "A")
    archive = ws.export_workspace_archive(workspace, tmp_path / "a.hdw")
    target = tmp_path / "wsB"

    imported = ws.import_workspace_archive(archive, target, mode="takeover")

    assert imported.workspace_id == workspace.workspace_id
    assert (target / ws.WORKSPACE_FILE).exists()


def test_import_independent_generates_new_identity(tmp_path):
    workspace = ws.create_workspace(tmp_path / "wsA", "A")
    archive = ws.export_workspace_archive(workspace, tmp_path / "a.hdw")
    target = tmp_path / "wsB"

    imported = ws.import_workspace_archive(archive, target, mode="independent")

    assert imported.workspace_id != workspace.workspace_id
    assert workspace.workspace_id in imported.lineage


def test_import_continue_backs_up_old_directory(tmp_path):
    workspace = ws.create_workspace(tmp_path / "wsA", "A")
    archive = ws.export_workspace_archive(workspace, tmp_path / "a.hdw")
    target = tmp_path / "wsB"
    target.mkdir()
    (target / "local.txt").write_text("local", encoding="utf-8")

    imported = ws.import_workspace_archive(archive, target, mode="continue")

    assert imported.workspace_id == workspace.workspace_id
    backups = [p for p in tmp_path.iterdir() if p.name.startswith("wsB_备份_")]
    assert len(backups) == 1
    assert (backups[0] / "local.txt").exists()


def test_inspect_archive_rejects_non_zip(tmp_path):
    bad = tmp_path / "bad.hdw"
    bad.write_bytes(b"not a zip")
    with pytest.raises(ws.WorkspaceError, match="ZIP"):
        ws.inspect_archive(bad)
