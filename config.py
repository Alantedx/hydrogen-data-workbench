"""HYDROGEN_EXE configuration."""

import json
import os
from pathlib import Path

# --- Internal DataFrame column names (ASCII) ---
DATA_COLUMNS = ["Time", "Time_min", "Temp_C", "LP_bar", "HP_bar", "Reactor_C"]

# ASCII -> Chinese display mapping (for Excel headers)
DISPLAY_COLUMNS = {
    "Time": "时间",
    "Time_min": "时间(min)",
    "Temp_C": "温度(℃)",
    "LP_bar": "LP(bar)",
    "HP_bar": "HP(bar)",
    "Reactor_C": "反应器(℃)",
    "H2_LP_wt": "H2_LP(wt%)",
    "H2_HP_wt": "H2_HP(wt%)",
    "H2_total_wt": "H2_total(wt%)",
}

# --- Data filtering ---
MIN_ROWS_THRESHOLD = 10
TIME_RANGE_OPTIONS = [15, 30, 45, 60, 120, None]  # None = full range
TPD_TEMPERATURE_OPTIONS = [400, 450, 500]

# --- Excel ---
MAX_SHEET_NAME_LEN = 31
INVALID_SHEET_CHARS = r'[\\/?*\[\]:]'

# --- Metadata fields (parsed from header block) ---
METADATA_FIELDS = {
    "sample_name": ["样品", "名称"],
    "mass_mg": ["质量", "mg"],
    "grinding": ["研磨"],
    "reaction_level": ["反应级数"],
    "valve_status": ["阀门", "状态"],
    "experiment_date": ["日期", "实验时间", "实验日期"],
}

# --- Sample / device parameters ---
# Runtime-editable device configuration. The GUI writes %APPDATA%/HYDROGEN_EXE/
# device_config.json; every capacity calculation reads the latest values, so
# changes take effect immediately without restarting.
DEAD_VOLUME_ML = 13.1      # mL (dead volume / LP volume) - default
SMALL_RESERVOIR_ML = 75.1  # mL (small high-pressure reservoir) - default
LARGE_RESERVOIR_ML = 872.7 # mL (large high-pressure reservoir) - default
GAS_CONSTANT_J_MOL_K = 8.314

DEVICE_CONFIG_FILENAME = "device_config.json"
_DEFAULT_DEVICE_CONFIG = {
    "device_name": "默认 Sieverts 设备",
    "reactor_pipe_volume_ml": DEAD_VOLUME_ML,
    "small_reservoir_volume_ml": SMALL_RESERVOIR_ML,
    "large_reservoir_volume_ml": LARGE_RESERVOIR_ML,
    "gas_constant_j_mol_k": GAS_CONSTANT_J_MOL_K,
}


def device_config_path() -> Path:
    """Return the per-user device configuration file path."""
    base = Path(os.environ.get("APPDATA", Path.home())) / "HYDROGEN_EXE"
    return base / DEVICE_CONFIG_FILENAME


def load_device_config() -> dict:
    """Load the current device configuration (falls back to defaults)."""
    path = device_config_path()
    config = dict(_DEFAULT_DEVICE_CONFIG)
    if path.exists():
        try:
            with open(path, encoding="utf-8") as handle:
                stored = json.load(handle)
            if isinstance(stored, dict):
                config.update(stored)
        except (OSError, json.JSONDecodeError):
            pass
    return config


def save_device_config(config: dict) -> dict:
    """Validate and save a device configuration; returns the saved config."""
    merged = dict(_DEFAULT_DEVICE_CONFIG)
    merged.update(config)
    for key in (
        "reactor_pipe_volume_ml",
        "small_reservoir_volume_ml",
        "large_reservoir_volume_ml",
        "gas_constant_j_mol_k",
    ):
        try:
            value = float(merged.get(key, 0))
        except (TypeError, ValueError):
            raise ValueError(f"设备参数 {key} 必须是数字") from None
        if value <= 0:
            raise ValueError(f"设备参数 {key} 必须大于 0")
        merged[key] = value
    path = device_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(merged, handle, ensure_ascii=False, indent=2)
    return merged


def device_formula_params(mass: str | float | None = None) -> dict[str, str]:
    """Formula placeholders for the current device volumes, e.g. {"LP_VOL_ML": "13.1"}."""
    config = load_device_config()
    params = {
        "R_GAS": str(config["gas_constant_j_mol_k"]),
        "LP_VOL_ML": str(config["reactor_pipe_volume_ml"]),
        "SMALL_VOL_ML": str(config["small_reservoir_volume_ml"]),
        "LARGE_VOL_ML": str(config["large_reservoir_volume_ml"]),
    }
    if mass is not None:
        params["MASS"] = str(mass)
    return params

# --- Plot categories ---
# {MASS} is replaced at runtime by the GUI sample mass input field.
PLOT_CATEGORIES = {
    "吸氢": {
        "x": "Time_min",
        "y": ["H2_total_wt"],
        "formulas": [
            {
                "target_col": "H2_LP_wt",
                "expression": "20000 * HP_bar * {LP_VOL_ML} / ({R_GAS} * (273.15 + Reactor_C) * {MASS})",
                "description": "低压侧 H2 含量 (wt%)",
            },
            {
                "target_col": "H2_HP_wt",
                "expression": "20000 * HP_bar * {SMALL_VOL_ML} / ({R_GAS} * (273.15 + Temp_C) * {MASS})",
                "description": "高压侧 H2 含量 (wt%)",
            },
            {
                "target_col": "H2_total_wt",
                "expression": "H2_LP_wt + H2_HP_wt",
                "description": "总 H2 含量 (wt%)",
            },
        ],
        "columns": ["Time_min", "Temp_C", "HP_bar", "Reactor_C", "H2_LP_wt", "H2_HP_wt", "H2_total_wt"],
    },
    "放氢": {
        "x": "Time_min",
        "y": ["H2_total_wt"],
        "formulas": [
            {
                "target_col": "H2_LP_wt",
                "expression": "20000 * LP_bar * {LP_VOL_ML} / ({R_GAS} * (273.15 + Reactor_C) * {MASS})",
                "description": "低压侧 H2 含量 (wt%)",
            },
            {
                "target_col": "H2_HP_wt",
                "expression": "20000 * LP_bar * ({SMALL_VOL_ML} + {LARGE_VOL_ML}) / ({R_GAS} * (273.15 + Temp_C) * {MASS})",
                "description": "高压侧 H2 含量 (wt%)",
            },
            {
                "target_col": "H2_total_wt",
                "expression": "H2_LP_wt + H2_HP_wt",
                "description": "总 H2 含量 (wt%)",
            },
        ],
        "columns": ["Time_min", "Temp_C", "LP_bar", "Reactor_C", "H2_LP_wt", "H2_HP_wt", "H2_total_wt"],
    },
    "TPD": {
        "x": "Reactor_C",
        "y": ["H2_total_wt"],
        "formulas": [
            {
                "target_col": "H2_LP_wt",
                "expression": "20000 * LP_bar * {LP_VOL_ML} / ({R_GAS} * (273.15 + Reactor_C) * {MASS})",
                "description": "低压侧 H2 含量 (wt%)",
            },
            {
                "target_col": "H2_HP_wt",
                "expression": "20000 * LP_bar * ({SMALL_VOL_ML} + {LARGE_VOL_ML}) / ({R_GAS} * (273.15 + Temp_C) * {MASS})",
                "description": "高压侧 H2 含量 (wt%)",
            },
            {
                "target_col": "H2_total_wt",
                "expression": "H2_LP_wt + H2_HP_wt",
                "description": "总 H2 含量 (wt%)",
            },
        ],
        "columns": ["Time_min", "Temp_C", "LP_bar", "Reactor_C", "H2_LP_wt", "H2_HP_wt", "H2_total_wt"],
    },
    "放氢活化能": {
        "source": "excel",
        "description": "Excel fitted desorption activation-energy workflow",
    },
    "循环性能": {
        "source": "folder",
        "description": "Folder-based absorption/desorption cycle summary workflow",
    },
    "PCT/Van't Hoff": {
        "source": "folder",
        "description": "Multi-temperature PCT isotherms with Peq and Van't Hoff fit",
    },
    "Kissinger活化能": {
        "source": "txt",
        "description": "Activation energy from TPD/DSC peak temperatures at multiple heating rates",
    },
    "等温动力学": {
        "source": "excel",
        "description": "Isothermal JMAK-Arrhenius kinetics and Sharp-Jones model judgment",
    },
}

# --- Origin ---
ORIGIN_MIN_VERSION = 2021

# --- Encoding detection ---
ENCODING_CANDIDATES = ["utf-8-sig", "utf-8", "gbk"]

# --- Data row regex: lines starting with HH:MM:SS ---
import re
DATA_ROW_PATTERN = re.compile(r"^\s*\d{1,2}:\d{2}:\d{2}\s+", re.MULTILINE)

# --- Separator line regex ---
SEPARATOR_PATTERN = re.compile(r"^\*{10,}$")
