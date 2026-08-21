"""Tests for preprocessing helpers."""

import pandas as pd
import pytest
from types import SimpleNamespace
from unittest.mock import MagicMock

from preprocess import (
    ZERO_POINT_PREVIEW_MIN_ROWS,
    ZeroPointDialog,
    _build_zero_point_preview,
    apply_absorption_zero_point,
    apply_zero_point,
    calculate_zero_point_capacity_preview,
)


def test_zero_point_dialog_back_preserves_raw_draft_without_validation():
    dialog = object.__new__(ZeroPointDialog)
    dialog.var_zero = SimpleNamespace(get=lambda: "not-a-number ")
    dialog.var_mass = SimpleNamespace(get=lambda: " ")
    dialog.confirmed = True
    dialog.zero_point = 1.23
    dialog.destroy = MagicMock()

    dialog._on_back()

    assert dialog.result_action == "back"
    assert dialog.confirmed is False
    assert dialog.zero_point is None
    assert dialog.draft_zero_text == "not-a-number "
    assert dialog.draft_mass_text == " "
    dialog.destroy.assert_called_once()


def test_zero_point_dialog_confirm_sets_explicit_action():
    dialog = object.__new__(ZeroPointDialog)
    dialog.var_zero = SimpleNamespace(get=lambda: "0")
    dialog.var_mass = SimpleNamespace(get=lambda: "157")
    dialog.destroy = MagicMock()

    dialog._on_ok()

    assert dialog.result_action == "confirm"
    assert dialog.confirmed is True
    assert dialog.zero_point == 0.0
    assert dialog.mass_value == "157"


def test_zero_point_preview_shows_more_initial_rows_when_available():
    pressure = pd.Series([50.0, 49.7] + [49.6] * 78)
    time = pd.Series([float(i) for i in range(len(pressure))])

    _plateau_end, display_data, display_time = _build_zero_point_preview(pressure, time)

    assert ZERO_POINT_PREVIEW_MIN_ROWS >= 60
    assert len(display_data) == ZERO_POINT_PREVIEW_MIN_ROWS
    assert len(display_time) == ZERO_POINT_PREVIEW_MIN_ROWS


def test_apply_absorption_zero_point_subtracts_inverts_and_clips_hp():
    """Absorption HP data should become max((HP - zero) * -1, 0)."""
    df = pd.DataFrame(
        {
            "Time": ["10:00:00", "10:01:00", "10:02:00", "10:03:00"],
            "Time_min": [0.0, 1.0, 2.0, 3.0],
            "HP_bar": [50.0, 49.5, 50.2, 48.0],
            "LP_bar": [0.1, 0.1, 0.1, 0.1],
        }
    )

    result = apply_absorption_zero_point(df, zero_point=50.0)

    assert result["HP_bar"].tolist() == pytest.approx([0.0, 0.5, 0.0, 2.0])
    assert result["Time_min"].tolist() == [0.0, 1.0, 2.0, 3.0]
    assert df["HP_bar"].tolist() == [50.0, 49.5, 50.2, 48.0]


def test_apply_zero_point_recomputes_time_min_across_midnight():
    """Desorption zero-point trimming should not create negative time after midnight."""
    df = pd.DataFrame(
        {
            "Time": ["23:59:50", "23:59:59", "0:00:10", "0:01:20"],
            "Time_min": [0.0, 9 / 60, 20 / 60, 90 / 60],
            "Temp_C": [25.0, 25.0, 25.0, 25.0],
            "Reactor_C": [100.0, 100.0, 100.0, 100.0],
            "LP_bar": [0.10, 0.10, 0.20, 0.30],
            "HP_bar": [50.0, 50.0, 50.0, 50.0],
        }
    )

    result = apply_zero_point(df, zero_point=0.10, col="LP_bar")

    assert result["Time"].tolist() == ["23:59:59", "0:00:10", "0:01:20"]
    assert result["Time_min"].tolist() == pytest.approx([0.0, 11 / 60, 81 / 60])
    assert result["Time_min"].min() >= 0


def test_capacity_preview_desorption_uses_zero_point_and_mass():
    pressure = pd.Series([0.20])
    temp = pd.Series([25.0])
    reactor = pd.Series([100.0])

    result = calculate_zero_point_capacity_preview(
        pressure,
        zero_point=0.10,
        mass_mg="100",
        temp_data=temp,
        reactor_data=reactor,
        mode="desorption",
    )

    effective_pressure = 0.10
    expected = (
        20000 * effective_pressure * 13.1 / (8.314 * (273.15 + 100.0) * 100)
        + 20000 * effective_pressure * (75.1 + 872.7) / (8.314 * (273.15 + 25.0) * 100)
    )
    assert result.iloc[0] == pytest.approx(expected)


def test_capacity_preview_absorption_inverts_remaining_hp_pressure():
    pressure = pd.Series([49.0])
    temp = pd.Series([25.0])
    reactor = pd.Series([100.0])

    result = calculate_zero_point_capacity_preview(
        pressure,
        zero_point=50.0,
        mass_mg="100",
        temp_data=temp,
        reactor_data=reactor,
        mode="absorption",
    )

    effective_pressure = 1.0
    expected = (
        20000 * effective_pressure * 13.1 / (8.314 * (273.15 + 100.0) * 100)
        + 20000 * effective_pressure * 75.1 / (8.314 * (273.15 + 25.0) * 100)
    )
    assert result.iloc[0] == pytest.approx(expected)


def test_capacity_preview_tpd_uses_desorption_formula():
    pressure = pd.Series([0.20])
    temp = pd.Series([25.0])
    reactor = pd.Series([180.0])

    tpd = calculate_zero_point_capacity_preview(
        pressure,
        zero_point=0.10,
        mass_mg="100",
        temp_data=temp,
        reactor_data=reactor,
        mode="tpd",
    )
    desorption = calculate_zero_point_capacity_preview(
        pressure,
        zero_point=0.10,
        mass_mg="100",
        temp_data=temp,
        reactor_data=reactor,
        mode="desorption",
    )

    assert tpd.iloc[0] == pytest.approx(desorption.iloc[0])


def test_capacity_preview_desorption_filters_by_zero_relative_time_limit():
    """Desorption preview max should use the selected time window after the zero point."""
    pressure = pd.Series([0.10, 0.10, 0.20, 5.00])
    time_min = pd.Series([0.0, 10.0, 70.0, 80.0])
    temp = pd.Series([25.0, 25.0, 25.0, 25.0])
    reactor = pd.Series([100.0, 100.0, 100.0, 100.0])

    result = calculate_zero_point_capacity_preview(
        pressure,
        zero_point=0.10,
        mass_mg="100",
        temp_data=temp,
        reactor_data=reactor,
        mode="desorption",
        axis_data=time_min,
        axis_limit=60,
        axis_mode="relative_zero",
    )

    full = calculate_zero_point_capacity_preview(
        pressure,
        zero_point=0.10,
        mass_mg="100",
        temp_data=temp,
        reactor_data=reactor,
        mode="desorption",
    )

    assert result.max() < full.max()
    assert result.index.tolist() == [1, 2]
