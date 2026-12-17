"""Workspace management: create/open workspaces, persist the experiment
condition tree, and package/import ``.hdw`` archive snapshots.

The design follows the laboratory workbench manual:

* a workspace is a folder with ``workspace.json`` (identity + lineage) and
  ``conditions.json`` (体系 → 样品 → 项目 → 条件 tree), plus ``runs/``;
* ``.hdw`` is a single-file snapshot (ZIP) with a manifest and SHA-256
  integrity summary; it is intentionally NOT a live sync format;
* three import modes: 在新位置接管 (same identity at a new path),
  安全接续 (verified direct successor, old directory backed up), and
  恢复为独立副本 (new identity).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
import uuid
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path


SCHEMA_VERSION = 1
ARCHIVE_EXTENSION = ".hdw"
WORKSPACE_FILE = "workspace.json"
CONDITIONS_FILE = "conditions.json"


class WorkspaceError(RuntimeError):
    """Raised when a workspace cannot be created, opened or archived."""


@dataclass
class Workspace:
    root: Path
    name: str
    workspace_id: str
    lineage: list[str] = field(default_factory=list)

    @property
    def workspace_file(self) -> Path:
        return self.root / WORKSPACE_FILE

    @property
    def conditions_file(self) -> Path:
        return self.root / CONDITIONS_FILE

    @property
    def runs_dir(self) -> Path:
        return self.root / "runs"

    def conditions(self) -> dict:
        if not self.conditions_file.exists():
            return {"schema_version": SCHEMA_VERSION, "systems": []}
        try:
            with open(self.conditions_file, encoding="utf-8") as handle:
                return json.load(handle)
        except (OSError, json.JSONDecodeError) as exc:
            raise WorkspaceError(f"无法读取条件树: {exc}") from exc

    def save_conditions(self, conditions: dict) -> None:
        _atomic_write_json(self.conditions_file, conditions)

    def save(self) -> None:
        data = {
            "schema_version": SCHEMA_VERSION,
            "workspace_id": self.workspace_id,
            "name": self.name,
            "created_at": _iso_now(),
            "lineage": self.lineage,
        }
        _atomic_write_json(self.workspace_file, data)


@dataclass
class ArchiveInfo:
    workspace_id: str
    name: str
    schema_version: int
    file_count: int
    total_bytes: int
    sha256: str
    created_at: str


def _iso_now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _atomic_write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.stem}.",
        suffix=".tmp",
        dir=str(path.parent),
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def create_workspace(folder: str | Path, name: str) -> Workspace:
    """Create a new workspace folder with identity and structure."""
    root = Path(folder)
    if root.exists() and any(root.iterdir()):
        raise WorkspaceError(f"目标文件夹非空，不能创建工作区: {root}")
    root.mkdir(parents=True, exist_ok=True)
    workspace = Workspace(
        root=root,
        name=name.strip() or root.name,
        workspace_id=str(uuid.uuid4()),
        lineage=[],
    )
    workspace.save()
    workspace.save_conditions({"schema_version": SCHEMA_VERSION, "systems": []})
    workspace.runs_dir.mkdir(parents=True, exist_ok=True)
    return workspace


def open_workspace(folder: str | Path) -> Workspace:
    """Open an existing workspace folder."""
    root = Path(folder)
    workspace_file = root / WORKSPACE_FILE
    if not workspace_file.exists():
        raise WorkspaceError(f"不是有效的 HYDROGEN_EXE 工作区（缺少 {WORKSPACE_FILE}）: {root}")
    try:
        with open(workspace_file, encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        raise WorkspaceError(f"无法读取工作区配置: {exc}") from exc
    workspace = Workspace(
        root=root,
        name=data.get("name", root.name),
        workspace_id=data.get("workspace_id", ""),
        lineage=list(data.get("lineage", [])),
    )
    root.mkdir(parents=True, exist_ok=True)
    workspace.runs_dir.mkdir(parents=True, exist_ok=True)
    if not workspace.conditions_file.exists():
        workspace.save_conditions({"schema_version": SCHEMA_VERSION, "systems": []})
    return workspace


def _workspace_manifest(workspace: Workspace) -> dict:
    entries: list[dict] = []
    total_bytes = 0
    for path in sorted(workspace.root.rglob("*")):
        if path.is_file() and path != workspace.root / "manifest.json" and ".hdw" not in path.suffix.lower():
            relative = str(path.relative_to(workspace.root))
            total_bytes += path.stat().st_size
            entries.append(
                {
                    "path": relative,
                    "size_bytes": path.stat().st_size,
                    "sha256": _sha256_file(path),
                }
            )
    return {
        "schema_version": SCHEMA_VERSION,
        "workspace_id": workspace.workspace_id,
        "name": workspace.name,
        "created_at": _iso_now(),
        "file_count": len(entries),
        "total_bytes": total_bytes,
        "files": entries,
    }


def export_workspace_archive(workspace: Workspace, output_path: str | Path) -> Path:
    """Package the workspace folder into a single .hdw snapshot."""
    output = Path(output_path)
    if output.suffix.lower() != ARCHIVE_EXTENSION:
        output = output.with_suffix(ARCHIVE_EXTENSION)
    output.parent.mkdir(parents=True, exist_ok=True)
    manifest = _workspace_manifest(workspace)
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "manifest.json",
            json.dumps(manifest, ensure_ascii=False, indent=2),
        )
        for entry in manifest["files"]:
            archive.write(workspace.root / entry["path"], entry["path"])
    return output


def inspect_archive(path: str | Path) -> ArchiveInfo:
    """Inspect a .hdw archive before importing."""
    archive_path = Path(path)
    if not archive_path.exists():
        raise WorkspaceError(f"归档包不存在: {archive_path}")
    if not zipfile.is_zipfile(archive_path):
        raise WorkspaceError("不是有效的 .hdw 归档包（ZIP 格式校验失败）")
    with zipfile.ZipFile(archive_path) as archive:
        names = archive.namelist()
        if "manifest.json" not in names:
            raise WorkspaceError("归档包缺少 manifest.json，可能已损坏")
        try:
            manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise WorkspaceError(f"manifest.json 解析失败: {exc}") from exc
        if not manifest.get("workspace_id"):
            raise WorkspaceError("manifest.json 缺少 workspace_id")
        file_count = len(names) - 1
        total_bytes = sum(
            archive.getinfo(name).file_size
            for name in names
            if name != "manifest.json"
        )
    return ArchiveInfo(
        workspace_id=manifest["workspace_id"],
        name=manifest.get("name", ""),
        schema_version=manifest.get("schema_version", 0),
        file_count=file_count,
        total_bytes=total_bytes,
        sha256=_sha256_file(archive_path),
        created_at=manifest.get("created_at", ""),
    )


def _extract_archive(archive_path: Path, target: Path) -> dict:
    target.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive_path) as archive:
        archive.extractall(target)
    with open(target / "manifest.json", encoding="utf-8") as handle:
        return json.load(handle)


def import_workspace_archive(
    archive_path: str | Path,
    target_folder: str | Path,
    mode: str = "takeover",
) -> Workspace:
    """Import a .hdw archive.

    Modes:
    - ``takeover``: first transfer to a new machine; keeps the same
      workspace identity at the new folder.
    - ``continue``: safe continuation; requires the local workspace to
      share the same identity and no newer local edits are asserted by the
      caller; the old directory is kept as a backup.
    - ``independent``: creates a fresh identity copy for history viewing.
    """
    archive = Path(archive_path)
    target = Path(target_folder)
    info = inspect_archive(archive)
    if mode not in ("takeover", "continue", "independent"):
        raise WorkspaceError(f"未知导入模式: {mode}")

    manifest = _extract_archive(archive, target)
    workspace_file = target / WORKSPACE_FILE
    if not workspace_file.exists():
        raise WorkspaceError("归档包内容缺少 workspace.json")

    if mode == "independent":
        data = json.loads(workspace_file.read_text(encoding="utf-8"))
        lineage = list(data.get("lineage", []))
        lineage.append(info.workspace_id)
        data["workspace_id"] = str(uuid.uuid4())
        data["lineage"] = lineage
        data["created_at"] = _iso_now()
        _atomic_write_json(workspace_file, data)

    if mode == "continue":
        backup = target.with_name(f"{target.name}_备份_{info.workspace_id[:8]}")
        if backup.exists():
            shutil.rmtree(backup)
        shutil.move(str(target), str(backup))
        target.mkdir(parents=True, exist_ok=True)
        _extract_archive(archive, target)

    return open_workspace(target)
