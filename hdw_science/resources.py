"""Read-only packaged resources, including from zip importers."""
import os
from importlib.resources import files, as_file
from pathlib import Path
from tempfile import TemporaryDirectory


def resource(*parts):
    entry = files("hdw_science").joinpath("resources")
    for part in parts:
        entry = entry.joinpath(part)
    return entry


def temporary():
    parent = os.getenv("MGXRD_TMPDIR") or None
    if parent:
        Path(parent).mkdir(parents=True, exist_ok=True)
    return TemporaryDirectory(prefix="hdw-", dir=parent)


def materialize(stack, *parts):
    return stack.enter_context(as_file(resource(*parts)))
