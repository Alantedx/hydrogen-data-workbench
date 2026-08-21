"""JSON import-profile configuration for instrument TXT formats.

Profiles mirror the laboratory workbench's ``import_profiles`` design: a
JSON file declares the whitespace-delimited column order, header keywords,
units and time format.  The built-in default matches the current
HYDROGEN_EXE positional parser:

    Time, 室温, LP(bar), HP(bar), 反应器温度

Other instruments can add profiles through the GUI ("全局配置 → 新建数据
格式") without touching parser code.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path


DEFAULT_PROFILE_NAME = "默认 Sieverts TXT"


@dataclass
class ImportProfile:
    profile_name: str = DEFAULT_PROFILE_NAME
    file_type: str = "txt"
    delimiter: str = "whitespace"
    header_keywords: list[str] = field(default_factory=lambda: ["Time", "LP", "HP"])
    time_format: str = "hh:mm:ss"
    columns: dict = field(
        default_factory=lambda: {
            "time": 0,
            "room_temp_c": 1,
            "lp_pressure": 2,
            "hp_pressure": 3,
            "reactor_temp_c": 4,
        }
    )
    units: dict = field(default_factory=lambda: {"pressure": "bar", "temperature": "C"})
    min_data_rows: int = 1
    notes: str = "Time、室温、LP、HP、反应器温度"


class ProfileError(RuntimeError):
    """Raised when an import profile is invalid."""


def default_profile() -> ImportProfile:
    return ImportProfile()


def validate_profile(profile: dict) -> None:
    """Validate a parsed profile dict, raising ProfileError on problems."""
    if not isinstance(profile, dict):
        raise ProfileError("配置必须是 JSON 对象")
    columns = profile.get("columns")
    if not isinstance(columns, dict):
        raise ProfileError("缺少 columns 列映射")
    required = {"time", "room_temp_c", "lp_pressure", "hp_pressure", "reactor_temp_c"}
    missing = required - set(columns)
    if missing:
        raise ProfileError(f"列映射缺少字段: {', '.join(sorted(missing))}")
    indices = [columns[key] for key in ("time", "room_temp_c", "lp_pressure", "hp_pressure", "reactor_temp_c")]
    if len(set(indices)) != 5 or not all(isinstance(idx, int) and idx >= 0 for idx in indices):
        raise ProfileError("列映射必须是 5 个互不相同的非负整数下标")
    keywords = profile.get("header_keywords")
    if not isinstance(keywords, list) or not keywords:
        raise ProfileError("header_keywords 必须是非空列表")


def load_profile(path: str | Path) -> dict:
    """Load and validate an import-profile JSON file."""
    profile_path = Path(path)
    try:
        with open(profile_path, encoding="utf-8") as handle:
            profile = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        raise ProfileError(f"无法读取导入配置 {profile_path}: {exc}") from exc
    validate_profile(profile)
    return profile


def save_profile(profile: dict, path: str | Path) -> Path:
    """Validate and save an import-profile JSON file."""
    validate_profile(profile)
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    with open(output, "w", encoding="utf-8") as handle:
        json.dump(profile, handle, ensure_ascii=False, indent=2)
    return output


def list_profiles(folder: str | Path) -> list[Path]:
    """List import-profile JSON files in a folder (sorted by name)."""
    profile_dir = Path(folder)
    if not profile_dir.is_dir():
        return []
    return sorted(
        (path for path in profile_dir.iterdir() if path.is_file() and path.suffix.lower() == ".json"),
        key=lambda path: path.name.casefold(),
    )


def profile_to_column_map(profile: dict) -> dict[str, int]:
    """Map internal DataFrame column names to 1-based line positions.

    Internal names follow the project convention (``Temp_C``, ``LP_bar``,
    ``HP_bar``, ``Reactor_C``); ``Time`` is always column 0 in the source
    data row (time format ``hh:mm:ss``).
    """
    columns = profile["columns"]
    return {
        "Time": columns["time"],
        "Temp_C": columns["room_temp_c"],
        "LP_bar": columns["lp_pressure"],
        "HP_bar": columns["hp_pressure"],
        "Reactor_C": columns["reactor_temp_c"],
    }
