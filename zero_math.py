"""Zero-point transforms shared by desktop frontends."""

from __future__ import annotations



import pandas as pd

from config import load_device_config


ZERO_POINT_PREVIEW_MIN_ROWS = 60
ZERO_POINT_PREVIEW_EXTRA_ROWS = 12
ZERO_POINT_PREVIEW_VISIBLE_ROWS = 42
ZERO_POINT_DIALOG_GEOMETRY = "620x860"


def _device_volumes() -> tuple[float, float, float, float]:
    """Return (lp_volume, small_volume, large_volume, gas_constant) from the
    runtime device configuration so edits take effect immediately."""
    config = load_device_config()
    return (
        float(config["reactor_pipe_volume_ml"]),
        float(config["small_reservoir_volume_ml"]),
        float(config["large_reservoir_volume_ml"]),
        float(config["gas_constant_j_mol_k"]),
    )


def _find_plateau_end(series: pd.Series, threshold: float = 0.01) -> int:
    """Find where a series stops being flat.

    Scans from the start and returns the last flat index before a visible
    pressure change. The heuristic is used only to suggest a zero point.
    """
    if len(series) < 3:
        return len(series)

    diff = series.diff().abs()
    rolling = diff.rolling(window=3, min_periods=1).mean()

    for i in range(1, len(rolling)):
        if rolling.iloc[i] > threshold:
            return i

    return len(series)


def _build_zero_point_preview(
    pressure_data: pd.Series,
    time_data: pd.Series,
) -> tuple[int, pd.Series, pd.Series]:
    plateau_end = _find_plateau_end(pressure_data)
    row_count = max(plateau_end + ZERO_POINT_PREVIEW_EXTRA_ROWS, ZERO_POINT_PREVIEW_MIN_ROWS)
    display_data = pressure_data.iloc[:row_count]
    display_time = time_data.iloc[:len(display_data)]
    return plateau_end, display_data, display_time


def calculate_zero_point_capacity_preview(
    pressure_data: pd.Series,
    *,
    zero_point: float,
    mass_mg: str | float,
    temp_data: pd.Series,
    reactor_data: pd.Series,
    mode: str,
    axis_data: pd.Series | None = None,
    axis_limit: float | None = None,
    axis_mode: str = "absolute",
) -> pd.Series:
    """Calculate live absorption/desorption amount preview for zero-point selection."""
    mass = float(mass_mg)
    if mass <= 0:
        raise ValueError("mass must be positive")

    pressure = pd.to_numeric(pd.Series(pressure_data), errors="coerce").reset_index(drop=True)
    temp = pd.to_numeric(pd.Series(temp_data), errors="coerce").reset_index(drop=True)
    reactor = pd.to_numeric(pd.Series(reactor_data), errors="coerce").reset_index(drop=True)
    if axis_data is not None:
        axis = pd.to_numeric(pd.Series(axis_data), errors="coerce").reset_index(drop=True)
        row_count = min(len(pressure), len(temp), len(reactor), len(axis))
        axis = axis.iloc[:row_count]
    else:
        axis = None
        row_count = min(len(pressure), len(temp), len(reactor))
    pressure = pressure.iloc[:row_count]
    temp = temp.iloc[:row_count]
    reactor = reactor.iloc[:row_count]

    mode_key = str(mode).lower()
    lp_volume, small_volume, large_volume, gas_constant = _device_volumes()
    if mode_key == "absorption":
        effective_pressure = ((pressure - float(zero_point)) * -1).clip(lower=0)
        high_volume = small_volume
    elif mode_key in {"desorption", "tpd"}:
        effective_pressure = (pressure - float(zero_point)).clip(lower=0)
        high_volume = small_volume + large_volume
    else:
        raise ValueError(f"unknown capacity preview mode: {mode}")

    h2_low = (
        20000
        * effective_pressure
        * lp_volume
        / (gas_constant * (273.15 + reactor) * mass)
    )
    h2_high = (
        20000
        * effective_pressure
        * high_volume
        / (gas_constant * (273.15 + temp) * mass)
    )
    capacity = (h2_low + h2_high).clip(lower=0)
    if axis is None or axis_limit is None:
        return capacity

    limit = float(axis_limit)
    valid_axis = axis.notna()
    axis_mode_key = str(axis_mode).lower()
    if axis_mode_key == "relative_zero":
        positive_positions = [
            idx
            for idx, value in enumerate(effective_pressure)
            if not pd.isna(value) and float(value) > 0
        ]
        start_pos = max(positive_positions[0] - 1, 0) if positive_positions else 0
        origin = axis.iloc[start_pos]
        if pd.isna(origin):
            return capacity[valid_axis & (axis <= limit)]
        row_positions = pd.Series(range(len(axis)))
        mask = valid_axis & (row_positions >= start_pos) & ((axis - float(origin)) <= limit)
        return capacity[mask]

    if axis_mode_key == "relative_first":
        valid_values = axis[valid_axis]
        if valid_values.empty:
            return capacity.iloc[:0]
        origin = float(valid_values.iloc[0])
        return capacity[valid_axis & ((axis - origin) <= limit)]

    return capacity[valid_axis & (axis <= limit)]


def apply_zero_point(df: pd.DataFrame, zero_point: float, col: str = "LP_bar") -> pd.DataFrame:
    """Apply desorption zero point, clip negatives, and trim the flat start."""
    df = df.copy()
    df[col] = df[col] - zero_point
    df[col] = df[col].clip(lower=0)

    positive_mask = df[col] > 0
    if positive_mask.any():
        first_pos_idx = positive_mask.idxmax()
        loc = df.index.get_loc(first_pos_idx)
        start = max(loc - 1, 0)
        df = df.iloc[start:].copy()

    if "Time" in df.columns and not df.empty:
        from parser import _parse_time, elapsed_minutes_from_time_strings

        if _parse_time(df["Time"].iloc[0]) is not None:
            df["Time_min"] = elapsed_minutes_from_time_strings(df["Time"])

    return df


def apply_absorption_zero_point(
    df: pd.DataFrame,
    zero_point: float,
    col: str = "HP_bar",
) -> pd.DataFrame:
    """Apply absorption zero point to remaining reactor pressure.

    Absorption HP data is remaining hydrogen pressure. Convert the full column
    to positive absorbed pressure with: max((HP - zero_point) * -1, 0).
    """
    df = df.copy()
    df[col] = (df[col] - zero_point) * -1
    df[col] = df[col].clip(lower=0)
    return df
