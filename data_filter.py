"""Data filtering and time range clipping."""

from __future__ import annotations

from parser import DataBlock

import pandas as pd


def mark_auto_filter(
    blocks: list[DataBlock], min_rows: int = 10
) -> list[DataBlock]:
    """Mark blocks with fewer rows than threshold as auto-filtered.

    Does NOT delete blocks. Only sets is_auto_filtered flag.
    User can still manually select them in the GUI.
    """
    for block in blocks:
        block.is_auto_filtered = len(block.df) < min_rows
    return blocks


def clip_time_range(
    df: pd.DataFrame, minutes: int | None, time_col: str = "Time_min"
) -> pd.DataFrame:
    """Clip DataFrame to specified time range.

    Args:
        df: Input DataFrame with Time_min column.
        minutes: Max minutes to keep. None = keep all.
        time_col: Column name for time (default: Time_min).

    Returns:
        New DataFrame with rows where time_col <= minutes.
        Returns copy, does not modify original.
    """
    if minutes is None:
        return df.copy()

    if time_col not in df.columns:
        raise ValueError(f"Column '{time_col}' not found in DataFrame.")

    return df[df[time_col] <= minutes].copy()


def clip_max_value(
    df: pd.DataFrame, max_value: float | int | None, value_col: str
) -> pd.DataFrame:
    """Clip DataFrame to rows where value_col is below a selected limit."""
    if max_value is None:
        return df.copy()

    if value_col not in df.columns:
        raise ValueError(f"Column '{value_col}' not found in DataFrame.")

    values = pd.to_numeric(df[value_col], errors="coerce")
    return df[values <= float(max_value)].copy()


def clip_heating_value_range(
    df: pd.DataFrame, max_value: float | int | None, value_col: str
) -> pd.DataFrame:
    """Clip TPD data to the first heating segment and selected temperature limit.

    TPD source files can continue logging while the reactor cools down. Those
    cooling rows may have low temperatures but high released capacity, so a
    simple ``value_col <= max_value`` filter can accidentally fold late plateau
    data back onto the low-temperature part of the curve.
    """
    if max_value is None:
        return df.copy()

    if value_col not in df.columns:
        raise ValueError(f"Column '{value_col}' not found in DataFrame.")

    values = pd.to_numeric(df[value_col], errors="coerce")
    valid = values.notna()
    if not valid.any():
        return df.iloc[0:0].copy()

    first_max_label = values[valid].idxmax()
    first_max_pos = list(df.index).index(first_max_label)
    heating_segment = df.iloc[: first_max_pos + 1]
    heating_values = pd.to_numeric(heating_segment[value_col], errors="coerce")
    return heating_segment[heating_values <= float(max_value)].copy()
