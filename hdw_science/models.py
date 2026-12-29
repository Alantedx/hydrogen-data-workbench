"""Shared, full precision results independent of Qt, COM and GSAS-II."""
from __future__ import annotations
from dataclasses import dataclass
from typing import TYPE_CHECKING
from pathlib import Path, PureWindowsPath
import re
if TYPE_CHECKING:
    import pandas as pd


def validate_name(name):
    if (not isinstance(name, str) or not name.strip(". ") or len(name) > 110
            or name.endswith((" ", ".")) or PureWindowsPath(name).is_reserved()
            or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)):
        raise ValueError("无效的样品名称，请勿包含路径。")
    return name


@dataclass
class Result:
    mode: str
    folder: Path
    meta: dict
    curves: dict[str, pd.DataFrame]

    @property
    def sample(self):
        return validate_name(self.meta["sample_id"])
