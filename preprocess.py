"""Data preprocessing dialogs and zero-point transforms."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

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


class ZeroPointDialog(tk.Toplevel):
    """Dialog to show pressure data and ask the user for a zero point."""

    def __init__(
        self,
        parent: tk.Tk,
        pressure_data: pd.Series,
        axis_data: pd.Series,
        *,
        category_label: str = "放氢",
        pressure_label: str = "LP(bar)",
        axis_label: str = "时间(min)",
        mass_value: str = "140",
        initial_zero_text: str | None = None,
        initial_mass_text: str | None = None,
        allow_back: bool = False,
        temp_data: pd.Series | None = None,
        reactor_data: pd.Series | None = None,
        capacity_mode: str | None = None,
        capacity_label: str | None = None,
        capacity_pressure_data: pd.Series | None = None,
        capacity_temp_data: pd.Series | None = None,
        capacity_reactor_data: pd.Series | None = None,
        capacity_axis_data: pd.Series | None = None,
        capacity_axis_limit: float | None = None,
        capacity_axis_mode: str = "absolute",
    ):
        super().__init__(parent)
        self.title(f"{category_label}零点选择")
        self.geometry(ZERO_POINT_DIALOG_GEOMETRY)
        self.resizable(True, True)
        self.transient(parent)
        self.grab_set()

        self.zero_point: float | None = None
        displayed_mass = str(mass_value) if initial_mass_text is None else initial_mass_text
        self.mass_value: str = displayed_mass
        self.confirmed: bool = False
        self.result_action: str = "skip"
        self.draft_zero_text: str = "" if initial_zero_text is None else initial_zero_text
        self.draft_mass_text: str = displayed_mass
        self._pressure_data = pressure_data
        self._temp_data = temp_data
        self._reactor_data = reactor_data
        self._capacity_mode = capacity_mode
        self._capacity_pressure_data = capacity_pressure_data if capacity_pressure_data is not None else pressure_data
        self._capacity_temp_data = capacity_temp_data if capacity_temp_data is not None else temp_data
        self._capacity_reactor_data = capacity_reactor_data if capacity_reactor_data is not None else reactor_data
        self._capacity_axis_data = capacity_axis_data
        self._capacity_axis_limit = capacity_axis_limit
        self._capacity_axis_mode = capacity_axis_mode
        self._capacity_label = capacity_label or "当前最大容量"

        plateau_end, display_data, display_axis = _build_zero_point_preview(pressure_data, axis_data)

        ttk.Label(
            self,
            text=f"以下是 {pressure_label} 数据的初始段。请查看数据后输入{category_label}零点值。",
            wraplength=500,
        ).pack(padx=10, pady=(10, 5))

        frame = ttk.Frame(self)
        frame.pack(fill="both", expand=True, padx=10, pady=5)

        text = tk.Text(frame, wrap="none", font=("Consolas", 10), height=ZERO_POINT_PREVIEW_VISIBLE_ROWS)
        text.pack(fill="both", expand=True, side="left")

        scrollbar_y = ttk.Scrollbar(frame, orient="vertical", command=text.yview)
        scrollbar_y.pack(side="right", fill="y")
        text.configure(yscrollcommand=scrollbar_y.set)

        text.insert("end", f"{'序号':>6}  {axis_label:>10}  {pressure_label:>10}\n")
        text.insert("end", "-" * 35 + "\n")
        for idx, (axis_value, pressure_value) in enumerate(zip(display_axis, display_data)):
            text.insert("end", f"{idx:>6}  {axis_value:>10.3f}  {pressure_value:>10.4f}\n")
        text.configure(state="disabled")

        if plateau_end < len(pressure_data):
            suggested = pressure_data.iloc[plateau_end - 1] if plateau_end > 0 else pressure_data.iloc[0]
        else:
            suggested = pressure_data.iloc[0]

        input_frame = ttk.Frame(self)
        input_frame.pack(fill="x", padx=10, pady=10)

        ttk.Label(input_frame, text=f"{category_label}零点 (建议值 {suggested:.4f}):").pack(side="left")
        zero_text = f"{suggested:.4f}" if initial_zero_text is None else initial_zero_text
        self.var_zero = tk.StringVar(value=zero_text)
        entry = ttk.Entry(input_frame, textvariable=self.var_zero, width=15)
        entry.pack(side="left", padx=5)
        entry.select_range(0, "end")
        entry.focus_set()

        ttk.Label(input_frame, text="质量(mg):").pack(side="left", padx=(12, 2))
        self.var_mass = tk.StringVar(value=displayed_mass)
        ttk.Entry(input_frame, textvariable=self.var_mass, width=10).pack(side="left")

        self.var_capacity_preview = tk.StringVar(value="")
        if self._capacity_mode and self._capacity_temp_data is not None and self._capacity_reactor_data is not None:
            ttk.Label(
                self,
                textvariable=self.var_capacity_preview,
                anchor="w",
            ).pack(fill="x", padx=10, pady=(0, 8))
            self.var_zero.trace_add("write", lambda *_args: self._update_capacity_preview())
            self.var_mass.trace_add("write", lambda *_args: self._update_capacity_preview())
            self._update_capacity_preview()

        btn_frame = ttk.Frame(self)
        btn_frame.pack(fill="x", padx=10, pady=(5, 15))

        btn_ok = ttk.Button(btn_frame, text="确定", command=self._on_ok, width=10)
        btn_ok.pack(side="right", padx=(5, 10))
        btn_skip = ttk.Button(btn_frame, text="跳过", command=self._on_skip, width=10)
        btn_skip.pack(side="right", padx=5)
        self.btn_back = ttk.Button(
            btn_frame,
            text="返回上一数据",
            command=self._on_back,
            state="normal" if allow_back else "disabled",
            width=14,
        )
        self.btn_back.pack(side="left", padx=(10, 5))

        self.bind("<Return>", lambda _event: self._on_ok())
        self.bind("<Escape>", lambda _event: self._on_skip())
        self.protocol("WM_DELETE_WINDOW", self._on_skip)

    def _update_capacity_preview(self) -> None:
        if not self._capacity_mode or self._capacity_temp_data is None or self._capacity_reactor_data is None:
            return
        try:
            capacity = calculate_zero_point_capacity_preview(
                self._capacity_pressure_data,
                zero_point=float(self.var_zero.get()),
                mass_mg=self.var_mass.get().strip(),
                temp_data=self._capacity_temp_data,
                reactor_data=self._capacity_reactor_data,
                mode=self._capacity_mode,
                axis_data=self._capacity_axis_data,
                axis_limit=self._capacity_axis_limit,
                axis_mode=self._capacity_axis_mode,
            )
            if capacity.empty or capacity.dropna().empty:
                raise ValueError
            self.var_capacity_preview.set(
                f"{self._capacity_label}: {float(capacity.max()):.4f} wt%"
            )
        except Exception:
            self.var_capacity_preview.set(f"{self._capacity_label}: -- wt%")

    def _on_ok(self) -> None:
        try:
            self.zero_point = float(self.var_zero.get())
            mass_text = self.var_mass.get().strip()
            mass_number = float(mass_text)
            if mass_number <= 0:
                raise ValueError
            self.mass_value = mass_text
            self.confirmed = True
            self.result_action = "confirm"
        except ValueError:
            from tkinter import messagebox

            messagebox.showerror("错误", "请输入有效的零点和质量", parent=self)
            return
        self.destroy()

    def _on_skip(self) -> None:
        self.zero_point = None
        self.confirmed = False
        self.result_action = "skip"
        self.destroy()

    def _on_back(self) -> None:
        self.draft_zero_text = self.var_zero.get()
        self.draft_mass_text = self.var_mass.get()
        self.zero_point = None
        self.confirmed = False
        self.result_action = "back"
        self.destroy()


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
