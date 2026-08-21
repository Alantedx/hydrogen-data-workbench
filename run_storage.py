"""Run-batch storage with per-run audit metadata.

Every successful calculation is stored under ``runs/<timestamp>/`` with the
canonical layout used by the laboratory workbench:

    runs/<timestamp>/
        raw/        original source-file copies (never overwritten)
        processed/  Excel / fit results
        preview/    Python PNG/PDF quick-check images
        origin/     Origin .opju projects and final PNGs
        metadata.json   program-written source/params/status snapshot

The metadata file is written atomically (temp file + replace) so a crash
cannot leave a half-written audit record.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path


SCHEMA_VERSION = 1
RUNS_DIR_NAME = "runs"
SUBDIRS = ("raw", "processed", "preview", "origin")


class RunStorageError(RuntimeError):
    """Raised when a run batch cannot be created or read."""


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


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


@dataclass
class RunDir:
    root: Path
    timestamp: str
    workflow: str

    @property
    def raw_dir(self) -> Path:
        return self.root / "raw"

    @property
    def processed_dir(self) -> Path:
        return self.root / "processed"

    @property
    def preview_dir(self) -> Path:
        return self.root / "preview"

    @property
    def origin_dir(self) -> Path:
        return self.root / "origin"

    @property
    def metadata_path(self) -> Path:
        return self.root / "metadata.json"

    def metadata(self) -> dict:
        if not self.metadata_path.exists():
            raise RunStorageError(f"运行批次缺少 metadata.json: {self.root}")
        with open(self.metadata_path, encoding="utf-8") as handle:
            return json.load(handle)


@dataclass
class RunInfo:
    timestamp: str
    workflow: str
    status: str
    root: Path
    metadata: dict = field(default_factory=dict)


def _timestamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def create_run(
    workspace_root: str | Path,
    workflow: str,
    source_paths: list[str | Path],
    params: dict | None = None,
    *,
    timestamp: str | None = None,
) -> RunDir:
    """Create a timestamped run batch under the workspace runs directory."""
    workspace = Path(workspace_root)
    runs_dir = workspace / RUNS_DIR_NAME
    stamp = timestamp or _timestamp()
    root = runs_dir / stamp
    if root.exists():
        raise RunStorageError(f"运行批次已存在: {root}")
    for subdir in SUBDIRS:
        (root / subdir).mkdir(parents=True, exist_ok=True)

    sources = []
    for source_path in source_paths:
        source = Path(source_path)
        if not source.exists():
            raise RunStorageError(f"源文件不存在: {source}")
        target = root / "raw" / source.name
        shutil.copy2(source, target)
        sources.append(
            {
                "name": source.name,
                "size_bytes": source.stat().st_size,
                "sha256": _sha256(source),
            }
        )

    metadata = {
        "schema_version": SCHEMA_VERSION,
        "timestamp": stamp,
        "workflow": workflow,
        "status": "started",
        "sources": sources,
        "params": params or {},
        "outputs": {},
    }
    _atomic_write_json(root / "metadata.json", metadata)
    return RunDir(root=root, timestamp=stamp, workflow=workflow)


def update_run_status(run: RunDir, status: str) -> None:
    """Atomically update the status field of a run's metadata."""
    data = run.metadata()
    data["status"] = status
    _atomic_write_json(run.metadata_path, data)


def record_output(run: RunDir, subdir: str, path: str | Path) -> Path:
    """Copy an output file into the run batch and record it in metadata."""
    if subdir not in SUBDIRS:
        raise RunStorageError(f"未知输出子目录: {subdir}")
    source = Path(path)
    if not source.exists():
        raise RunStorageError(f"输出文件不存在: {source}")
    target_dir = run.root / subdir
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / source.name
    shutil.copy2(source, target)
    data = run.metadata()
    outputs = dict(data.get("outputs", {}))
    outputs.setdefault(subdir, [])
    entries = [entry for entry in outputs[subdir] if entry["name"] != source.name]
    entries.append(
        {
            "name": source.name,
            "size_bytes": target.stat().st_size,
            "sha256": _sha256(target),
        }
    )
    outputs[subdir] = entries
    data["outputs"] = outputs
    _atomic_write_json(run.metadata_path, data)
    return target


def list_runs(workspace_root: str | Path) -> list[RunInfo]:
    """List run batches newest-first, reading their metadata when present."""
    runs_dir = Path(workspace_root) / RUNS_DIR_NAME
    if not runs_dir.is_dir():
        return []
    infos: list[RunInfo] = []
    for root in sorted(runs_dir.iterdir(), reverse=True):
        if not root.is_dir():
            continue
        metadata_path = root / "metadata.json"
        metadata = {}
        if metadata_path.exists():
            try:
                with open(metadata_path, encoding="utf-8") as handle:
                    metadata = json.load(handle)
            except (json.JSONDecodeError, OSError):
                metadata = {}
        infos.append(
            RunInfo(
                timestamp=metadata.get("timestamp", root.name),
                workflow=metadata.get("workflow", ""),
                status=metadata.get("status", ""),
                root=root,
                metadata=metadata,
            )
        )
    return infos


def read_run(workspace_root: str | Path, timestamp: str) -> RunDir:
    """Open an existing run batch by timestamp."""
    root = Path(workspace_root) / RUNS_DIR_NAME / timestamp
    if not root.is_dir():
        raise RunStorageError(f"运行批次不存在: {root}")
    metadata_path = root / "metadata.json"
    workflow = ""
    if metadata_path.exists():
        try:
            with open(metadata_path, encoding="utf-8") as handle:
                workflow = json.load(handle).get("workflow", "")
        except (json.JSONDecodeError, OSError):
            workflow = ""
    return RunDir(root=root, timestamp=timestamp, workflow=workflow)
