"""Tests for the runtime-editable device configuration."""

from __future__ import annotations

import os

import pandas as pd
import pytest

import config
import pct_vanthoff as pct
from formula_engine import FormulaEngine
from parser import DataBlock


@pytest.fixture
def tmp_appdata(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    return tmp_path


def test_device_config_roundtrip(tmp_appdata):
    saved = config.save_device_config(
        {
            "reactor_pipe_volume_ml": 20.0,
            "small_reservoir_volume_ml": 90.0,
            "large_reservoir_volume_ml": 900.0,
        }
    )
    loaded = config.load_device_config()

    assert loaded["reactor_pipe_volume_ml"] == 20.0
    assert loaded["small_reservoir_volume_ml"] == 90.0
    assert loaded["large_reservoir_volume_ml"] == 900.0
    assert saved["gas_constant_j_mol_k"] == 8.314


def test_device_config_defaults(tmp_appdata):
    loaded = config.load_device_config()
    assert loaded["reactor_pipe_volume_ml"] == config.DEAD_VOLUME_ML
    assert loaded["small_reservoir_volume_ml"] == config.SMALL_RESERVOIR_ML
    assert loaded["large_reservoir_volume_ml"] == config.LARGE_RESERVOIR_ML


def test_save_device_config_rejects_non_positive(tmp_appdata):
    with pytest.raises(ValueError, match="必须大于 0"):
        config.save_device_config({"reactor_pipe_volume_ml": 0})


def test_device_formula_params_uses_saved_volumes(tmp_appdata):
    config.save_device_config({"small_reservoir_volume_ml": 100.0})
    params = config.device_formula_params("140")

    assert params["SMALL_VOL_ML"] == "100.0"
    assert params["LP_VOL_ML"] == "13.1"
    assert params["MASS"] == "140"


def _make_block() -> DataBlock:
    df = pd.DataFrame(
        {
            "Time": ["10:00:00", "10:00:01"],
            "Time_min": [0.0, 1.0],
            "Temp_C": [25.0, 25.0],
            "LP_bar": [1.0, 2.0],
            "HP_bar": [50.0, 49.0],
            "Reactor_C": [300.0, 300.0],
        }
    )
    return DataBlock(metadata={}, df=df, block_index=0, raw_header="")


def test_formula_engine_uses_runtime_volumes(tmp_appdata):
    engine = FormulaEngine()
    block = _make_block()

    config.save_device_config({"reactor_pipe_volume_ml": 13.1})
    default_result = engine.apply(block.df, "放氢", params={"MASS": "140"})
    default_lp = default_result.df["H2_LP_wt"].iloc[1]

    config.save_device_config({"reactor_pipe_volume_ml": 26.2})
    doubled_result = engine.apply(block.df, "放氢", params={"MASS": "140"})
    doubled_lp = doubled_result.df["H2_LP_wt"].iloc[1]

    assert doubled_lp == pytest.approx(2 * default_lp)


def test_pct_capacity_uses_runtime_volumes(tmp_appdata, tmp_path):
    root = tmp_path / "PCT示例样品-150mg"
    folder = root / "300℃" / "REH"
    folder.mkdir(parents=True)
    (folder / "01.txt").write_text(
        "Time Temp LP HP Reactor\n"
        "00:00:00 25.0 0.1 50.0 300.0\n"
        "00:00:10 25.0 0.1 49.0 300.0\n",
        encoding="utf-8",
    )
    scan = pct.scan_pct_folder(root, encoding="auto", min_rows=1)
    source = scan.get_source("REH", 300.0)

    config.save_device_config({"small_reservoir_volume_ml": 75.1})
    default_capacity = source.capacity_wt_percent(150.0).iloc[-1]

    config.save_device_config({"small_reservoir_volume_ml": 150.2})
    doubled_capacity = source.capacity_wt_percent(150.0).iloc[-1]

    assert doubled_capacity == pytest.approx(2 * default_capacity)
