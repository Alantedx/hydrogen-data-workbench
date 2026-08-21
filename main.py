"""HYDROGEN_EXE — Main GUI application."""

from __future__ import annotations

from collections.abc import Callable, Hashable
import math
import os
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, simpledialog as tkinter_simpledialog, ttk
from pathlib import Path
import threading

import pandas as pd
from openpyxl import load_workbook

from activation_energy import ActivationEnergyResult, process_activation_energy_workbook
from cycle_performance import (
    CycleFolderScan,
    CycleProcessedData,
    CycleSource,
    process_cycle_sources,
    scan_cycle_folder,
    write_cycle_performance_excel,
)
from config import (
    ENCODING_CANDIDATES,
    MIN_ROWS_THRESHOLD,
    PLOT_CATEGORIES,
    TIME_RANGE_OPTIONS,
    TPD_TEMPERATURE_OPTIONS,
    device_formula_params,
    load_device_config,
    save_device_config,
)
from origin_plotter import OriginCurve, OriginPlotter
from preprocess import ZeroPointDialog, apply_absorption_zero_point, apply_zero_point
from data_filter import clip_heating_value_range, clip_time_range, mark_auto_filter
from excel_writer import append_fit_parameters_to_excel, write_to_excel
from formula_engine import FormulaEngine
from import_profiles import default_profile, list_profiles, load_profile, save_profile
from isothermal_kinetics import (
    fit_arrhenius,
    fit_jmak,
    judge_sharp_jones_batch,
    write_kinetics_excel,
)
from kissinger import fit_kissinger, write_kissinger_excel
from parser import DataBlock, parse_txt
from pct_vanthoff import (
    PCTScanResult,
    PeqRow,
    run_pct_vanthoff,
    scan_pct_folder,
)
from run_storage import (
    create_run,
    list_runs,
    record_output,
    update_run_status,
)
from worker import Worker, logger
from workspace import (
    Workspace,
    create_workspace,
    export_workspace_archive,
    import_workspace_archive,
    inspect_archive,
    open_workspace,
)

# Origin availability (lazy-checked)
_ORIGIN_AVAILABLE: bool | None = None
_ORIGIN_ERROR: str = ""
_ORIGIN_PLOTTING_IMPLEMENTED = True
_ABSORPTION_CATEGORY = "吸氢"
_DESORPTION_CATEGORY = "放氢"
_TPD_CATEGORY = "TPD"
_ACTIVATION_ENERGY_CATEGORY = "放氢活化能"
_CYCLE_PERFORMANCE_CATEGORY = "循环性能"
_PCT_CATEGORY = "PCT/Van't Hoff"
_KISSINGER_CATEGORY = "Kissinger活化能"
_ISOTHERMAL_KINETICS_CATEGORY = "等温动力学"
_TIME_RANGE_CATEGORIES = {_ABSORPTION_CATEGORY, _DESORPTION_CATEGORY}
_DESORPTION_LIKE_CATEGORIES = {_DESORPTION_CATEGORY, _TPD_CATEGORY}
_BOLTZMANN_FIT_CATEGORIES = {_DESORPTION_CATEGORY, _ABSORPTION_CATEGORY, _TPD_CATEGORY}
_TPD_X_AXIS_FROM = 150.0
_THEME_LIGHT = "light"
_THEME_DARK = "dark"

_THEME_COLORS = {
    _THEME_LIGHT: {
        "bg": "#F5F5F7",
        "panel": "#FBFBFD",
        "inset": "#FFFFFF",
        "fg": "#1D1D1F",
        "muted": "#6E6E73",
        "accent": "#0A84FF",
        "accent_fg": "#ffffff",
        "border": "#D1D5DB",
        "selected": "#E5F0FF",
        "hover": "#EDF3FA",
        "pressed": "#DCEBFA",
        "status_ok": "#1E7A34",
        "status_warn": "#9A6A00",
        "status_bad": "#C40015",
        "title_bg": "#FBFBFD",
        "title_fg": "#1D1D1F",
        "top_border": "#E2E4E8",
    },
    _THEME_DARK: {
        "bg": "#1C1D20",
        "panel": "#242529",
        "inset": "#2A2B30",
        "fg": "#E6E8EB",
        "muted": "#9EA4AD",
        "accent": "#0A84FF",
        "accent_fg": "#FFFFFF",
        "border": "#3B3D44",
        "selected": "#3A4A5E",
        "hover": "#32343A",
        "pressed": "#3B3D44",
        "status_ok": "#32D74B",
        "status_warn": "#FFD60A",
        "status_bad": "#FF453A",
        "title_bg": "#1C1D20",
        "title_fg": "#F5F5F7",
        "top_border": "#3B3D44",
    },
}
_TPD_X_AXIS_TITLE = "Temperature (℃)"
_TPD_X_MAJOR_STEP = 50
_ORIGIN_Y_AXIS_TITLES = {
    _DESORPTION_CATEGORY: "Dehydrogenation (wt%)",
    _ABSORPTION_CATEGORY: "Hydrogenaton (wt%)",
    _TPD_CATEGORY: "Dehydrogenation (wt%)",
}
_FITTED_Y_HEADERS = {
    _DESORPTION_CATEGORY: "拟合后放氢量",
    _ABSORPTION_CATEGORY: "拟合后吸氢量",
    _TPD_CATEGORY: "拟合后放氢量",
}


def _origin_y_axis_title(category: str | None) -> str:
    return _ORIGIN_Y_AXIS_TITLES.get(category or "", "Dehydrogenation (wt%)")


def _fitted_y_header(category: str | None) -> str:
    return _FITTED_Y_HEADERS.get(category or "", "拟合后放氢量")


def _pad_tpd_origin_data(
    df: pd.DataFrame,
    x_col: str,
    y_cols: list[str],
    x_axis_from: float = _TPD_X_AXIS_FROM,
) -> pd.DataFrame:
    """Prepend zero-capacity TPD points from 150 C to the first source temperature."""
    if df.empty or x_col not in df.columns:
        return df

    x_values = pd.to_numeric(df[x_col], errors="coerce").dropna()
    if x_values.empty:
        return df

    first_x = float(x_values.iloc[0])
    if first_x <= x_axis_from:
        return df

    pad_end = int(first_x // 1)
    pad_x_values = [float(value) for value in range(int(x_axis_from), pad_end + 1)]
    if not pad_x_values:
        return df

    pad_rows = pd.DataFrame({col: [0.0] * len(pad_x_values) for col in df.columns})
    pad_rows[x_col] = pad_x_values
    for y_col in y_cols:
        if y_col in pad_rows.columns:
            pad_rows[y_col] = 0.0
    return pd.concat([pad_rows, df], ignore_index=True)


def _tpd_zero_pad_count(
    df: pd.DataFrame,
    x_col: str,
    x_axis_from: float = _TPD_X_AXIS_FROM,
) -> int:
    """Return how many synthetic 0-capacity rows TPD padding will prepend."""
    if df.empty or x_col not in df.columns:
        return 0

    x_values = pd.to_numeric(df[x_col], errors="coerce").dropna()
    if x_values.empty:
        return 0

    first_x = float(x_values.iloc[0])
    if first_x <= x_axis_from:
        return 0

    pad_end = int(first_x // 1)
    return max(0, pad_end - int(x_axis_from) + 1)


def _trim_fitted_y_for_excel(
    values: list[float],
    leading_pad_count: int,
    source_row_count: int,
) -> list[float]:
    """Remove TPD-only synthetic plot rows before appending fitted Y to Excel."""
    if source_row_count <= 0:
        return []
    start = max(0, int(leading_pad_count))
    if start >= len(values):
        return []
    return list(values)[start : start + source_row_count]


def _tpd_leading_source_count(
    df: pd.DataFrame,
    x_col: str,
    y_col: str,
    x_axis_from: float = _TPD_X_AXIS_FROM,
    baseline_fraction: float = 0.02,
) -> int:
    """Return leading TPD rows whose original low-capacity values should survive fitting."""
    if df.empty or x_col not in df.columns or y_col not in df.columns:
        return 0

    x_values = pd.to_numeric(df[x_col], errors="coerce")
    y_values = pd.to_numeric(df[y_col], errors="coerce")
    valid_y = y_values.dropna()
    if valid_y.empty:
        return 0

    max_y = float(valid_y.max())
    if max_y <= 0:
        return 0

    threshold = max(max_y * baseline_fraction, 1e-9)
    count = 0
    for x_value, y_value in zip(x_values, y_values):
        if pd.isna(x_value) or pd.isna(y_value):
            break
        if float(x_value) <= x_axis_from or float(y_value) <= threshold:
            count += 1
            continue
        break
    return count


def _flatten_tpd_capacity_after_peak(
    df: pd.DataFrame,
    *,
    x_col: str,
    y_col: str,
    x_axis_to: float | None,
    reference_df: pd.DataFrame | None = None,
    x_axis_from: float = _TPD_X_AXIS_FROM,
) -> pd.DataFrame:
    """Keep TPD capacity flat after the true maximum when the peak is visible."""
    if df.empty or x_col not in df.columns or y_col not in df.columns:
        return df

    reference = reference_df if reference_df is not None else df
    if reference.empty or x_col not in reference.columns or y_col not in reference.columns:
        return df

    ref_y = pd.to_numeric(reference[y_col], errors="coerce")
    ref_x = pd.to_numeric(reference[x_col], errors="coerce")
    valid = ref_y.notna() & ref_x.notna()
    if not valid.any():
        return df

    first_max_temp_label = ref_x[valid].idxmax()
    first_max_temp_pos = list(reference.index).index(first_max_temp_label)
    heating_index = reference.index[: first_max_temp_pos + 1]
    heating_valid = valid.loc[heating_index]
    if not heating_valid.any():
        return df

    peak_label = ref_y.loc[heating_index][heating_valid].idxmax()
    peak_y = float(ref_y.loc[peak_label])
    peak_x = float(ref_x.loc[peak_label])
    if peak_x < x_axis_from:
        return df
    if x_axis_to is not None and peak_x > float(x_axis_to):
        return df

    result = df.copy()
    positions = list(result.index)
    if peak_label in result.index:
        start_pos = positions.index(peak_label)
    else:
        plot_y = pd.to_numeric(result[y_col], errors="coerce")
        tolerance = max(abs(peak_y) * 1e-9, 1e-9)
        matches = (plot_y - peak_y).abs() <= tolerance
        if not matches.any():
            return result
        start_pos = list(matches).index(True)

    y_col_idx = result.columns.get_loc(y_col)
    result.iloc[start_pos:, y_col_idx] = peak_y
    return result


def _annotate_source_blocks(blocks: list[DataBlock], file_path: str | Path) -> list[DataBlock]:
    path = Path(file_path)
    visible_blocks = len(blocks)
    for block in blocks:
        block.metadata["_source_path"] = str(path)
        block.metadata["_source_stem"] = path.stem
        block.metadata["_source_block_index"] = block.block_index
        block.metadata["_fit_key"] = f"{path}::{block.block_index}"
        block.metadata["_sheet_name"] = (
            path.stem if visible_blocks == 1 else f"{path.stem}_B{block.block_index}"
        )
    return blocks


def _default_output_stem(file_paths: list[str]) -> str:
    if not file_paths:
        return "hydrogen_export"
    if len(file_paths) == 1:
        return Path(file_paths[0]).stem
    return f"{Path(file_paths[0]).stem}_multi"


def _fit_result_key(block: DataBlock) -> Hashable:
    return block.metadata.get("_fit_key") or block.block_index


def _source_group_key(block: DataBlock) -> Hashable:
    return (
        block.metadata.get("_source_path")
        or block.metadata.get("_source_stem")
        or block.block_index
    )


def _source_group_label(block: DataBlock) -> str:
    source_path = block.metadata.get("_source_path")
    if source_path:
        return Path(str(source_path)).stem
    source_stem = block.metadata.get("_source_stem")
    if source_stem:
        return str(source_stem)
    return str(block.metadata.get("sample_name") or f"块{block.block_index}")


def _params_for_block(params: dict | None, block: DataBlock) -> dict:
    block_params = dict(params or {})
    mass_value = block.metadata.get("_export_mass_mg")
    if mass_value not in (None, ""):
        block_params["MASS"] = str(mass_value)
    return block_params


def _run_zero_point_sequence(
    root,
    items: list,
    key_for: Callable[[object], Hashable],
    dialog_factory: Callable[[object, str | None, str | None, bool], object],
    *,
    cancel_on_skip: bool,
    default_mass: str,
) -> tuple[dict[Hashable, float], dict[Hashable, str]] | None:
    """Run a reversible sequence of zero-point dialogs on the Tk main thread."""
    zero_points: dict[Hashable, float] = {}
    masses: dict[Hashable, str] = {}
    drafts: dict[Hashable, tuple[str, str]] = {}
    index = 0

    while index < len(items):
        item = items[index]
        key = key_for(item)
        if key in drafts:
            initial_zero_text, initial_mass_text = drafts[key]
        elif key in zero_points:
            initial_zero_text = str(zero_points[key])
            initial_mass_text = masses[key]
        else:
            initial_zero_text = None
            initial_mass_text = None

        dialog = dialog_factory(
            item,
            initial_zero_text,
            initial_mass_text,
            index > 0,
        )
        root.wait_window(dialog)

        action = getattr(dialog, "result_action", None)
        if action is None:
            action = "confirm" if getattr(dialog, "confirmed", False) else "skip"

        if action == "confirm":
            if not getattr(dialog, "confirmed", False):
                raise RuntimeError("Zero-point dialog returned confirm without valid values")
            zero_points[key] = float(dialog.zero_point)
            masses[key] = str(getattr(dialog, "mass_value", default_mass))
            drafts.pop(key, None)
            index += 1
        elif action == "back":
            drafts[key] = (
                str(getattr(dialog, "draft_zero_text", "")),
                str(getattr(dialog, "draft_mass_text", "")),
            )
            index = max(0, index - 1)
        elif action == "skip":
            zero_points.pop(key, None)
            masses.pop(key, None)
            drafts.pop(key, None)
            if cancel_on_skip:
                return None
            index += 1
        else:
            raise RuntimeError(f"Unknown zero-point dialog action: {action}")

    return zero_points, masses


def _check_origin() -> tuple[bool, str]:
    """Check if Origin is available (without launching it)."""
    global _ORIGIN_AVAILABLE, _ORIGIN_ERROR
    if _ORIGIN_AVAILABLE is not None:
        return _ORIGIN_AVAILABLE, _ORIGIN_ERROR

    plotter = OriginPlotter(check_only=True)
    try:
        _ORIGIN_AVAILABLE = plotter.available
        _ORIGIN_ERROR = plotter.error_msg
    finally:
        plotter.close()
    return _ORIGIN_AVAILABLE, _ORIGIN_ERROR


def _read_excel_sheet_names(path: str | Path) -> list[str]:
    """Return worksheet names of an Excel workbook."""
    workbook = load_workbook(path, read_only=True)
    try:
        return list(workbook.sheetnames)
    finally:
        workbook.close()


def _open_in_explorer(path: str | Path) -> None:
    """Open a folder in Windows Explorer."""
    target = Path(path)
    target.mkdir(parents=True, exist_ok=True)
    try:
        os.startfile(str(target))  # type: ignore[attr-defined]
    except OSError:
        pass


def _node_at(conditions: dict, kind_name: str, indices: list[int]) -> dict | None:
    """Locate a node dict in the conditions tree by kind + indices."""
    if kind_name == "sys":
        systems = conditions.get("systems", [])
        return systems[indices[0]] if 0 <= indices[0] < len(systems) else None
    parent = _node_at(conditions, _parent_kind(kind_name), indices[:-1])
    if parent is None:
        return None
    child_key = _child_key(kind_name)
    children = parent.get(child_key, [])
    index = indices[-1]
    return children[index] if 0 <= index < len(children) else None


def _parent_kind(kind_name: str) -> str:
    return {
        "sample": "sys",
        "project": "sample",
        "condition": "project",
    }[kind_name]


def _child_key(kind_name: str) -> str:
    return {
        "sys": "systems",
        "sample": "samples",
        "project": "projects",
        "condition": "conditions",
    }[kind_name]


def _parent_of_node(kind_name: str, indices: list[int]) -> tuple[str, list[int], str, int]:
    """Return (parent kind, parent indices, child key, child index)."""
    if kind_name == "sys":
        return "sys", [], "systems", indices[0]
    parent_kind = _parent_kind(kind_name)
    return parent_kind, indices[:-1], _child_key(kind_name), indices[-1]


class ActivationTemperatureDialog(tk.Toplevel):
    """Collect one temperature value for every activation-energy workbook sheet."""

    def __init__(
        self,
        parent: tk.Misc,
        sheet_names: list[str],
        initial_temperatures: dict[str, float] | None = None,
    ) -> None:
        super().__init__(parent)
        self.title("填写放氢活化能温度")
        self.resizable(False, False)
        self.confirmed = False
        self.temperatures: dict[str, float] = {}
        self._vars: dict[str, tk.StringVar] = {}

        frm = ttk.Frame(self, padding=12)
        frm.pack(fill="both", expand=True)

        ttk.Label(frm, text="工作表").grid(row=0, column=0, sticky="w", padx=(0, 12), pady=(0, 6))
        ttk.Label(frm, text="温度(℃)").grid(row=0, column=1, sticky="w", pady=(0, 6))

        initial_temperatures = initial_temperatures or {}
        first_entry = None
        for row_idx, sheet_name in enumerate(sheet_names, start=1):
            ttk.Label(frm, text=sheet_name, width=32).grid(row=row_idx, column=0, sticky="w", padx=(0, 12), pady=3)
            initial = initial_temperatures.get(sheet_name, "")
            value = "" if initial == "" else str(initial)
            var = tk.StringVar(value=value)
            entry = ttk.Entry(frm, textvariable=var, width=12)
            entry.grid(row=row_idx, column=1, sticky="w", pady=3)
            self._vars[sheet_name] = var
            if first_entry is None:
                first_entry = entry

        btn_row = len(sheet_names) + 1
        btns = ttk.Frame(frm)
        btns.grid(row=btn_row, column=0, columnspan=2, sticky="e", pady=(12, 0))
        ttk.Button(btns, text="取消", command=self._on_cancel).pack(side="right", padx=(6, 0))
        ttk.Button(btns, text="确定", command=self._on_ok).pack(side="right")

        self.protocol("WM_DELETE_WINDOW", self._on_cancel)
        self.bind("<Return>", lambda _event: self._on_ok())
        self.bind("<Escape>", lambda _event: self._on_cancel())
        self.transient(parent)
        self.grab_set()
        if first_entry is not None:
            first_entry.focus_set()

    def _on_ok(self) -> None:
        temperatures: dict[str, float] = {}
        for sheet_name, var in self._vars.items():
            raw = var.get().strip()
            if not raw:
                messagebox.showerror("提示", f"请填写 {sheet_name} 的温度。", parent=self)
                return
            try:
                temperatures[sheet_name] = float(raw)
            except ValueError:
                messagebox.showerror("提示", f"{sheet_name} 的温度不是有效数字。", parent=self)
                return
        self.temperatures = temperatures
        self.confirmed = True
        self.destroy()

    def _on_cancel(self) -> None:
        self.confirmed = False
        self.destroy()


class KissingerInputDialog(tk.Toplevel):
    """Collect heating rate beta and peak temperature Tp per TPD/DSC file."""

    def __init__(
        self,
        parent: tk.Misc,
        file_paths: list[str],
        initial_points: list[tuple[float, float]] | None = None,
    ) -> None:
        super().__init__(parent)
        self.title("Kissinger：填写升温速率与峰温")
        self.resizable(False, False)
        self.confirmed = False
        self.points: list[tuple[float, float]] = []
        self._beta_vars: list[tk.StringVar] = []
        self._tp_vars: list[tk.StringVar] = []

        frm = ttk.Frame(self, padding=12)
        frm.pack(fill="both", expand=True)
        ttk.Label(
            frm,
            text="至少 3 组数据；β 不能重复。Tp 应来自可比较的同类峰。",
            style="Muted.TLabel",
        ).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 8))

        ttk.Label(frm, text="文件").grid(row=1, column=0, sticky="w", padx=(0, 10))
        ttk.Label(frm, text="β(℃/min)").grid(row=1, column=1, sticky="w", padx=(0, 10))
        ttk.Label(frm, text="Tp(℃)").grid(row=1, column=2, sticky="w")

        initial_points = initial_points or []
        defaults = [(5.0, 350.0), (10.0, 370.0), (20.0, 390.0)]
        for row_idx, path in enumerate(file_paths, start=2):
            name = Path(path).name
            beta, tp = defaults[row_idx - 2] if row_idx - 2 < len(defaults) else (10.0, 350.0)
            if row_idx - 2 < len(initial_points):
                beta, tp = initial_points[row_idx - 2]
            beta_var = tk.StringVar(value=f"{beta:g}")
            tp_var = tk.StringVar(value=f"{tp:g}")
            self._beta_vars.append(beta_var)
            self._tp_vars.append(tp_var)
            ttk.Label(frm, text=name, width=34).grid(
                row=row_idx, column=0, sticky="w", padx=(0, 10), pady=3
            )
            ttk.Entry(frm, textvariable=beta_var, width=10).grid(
                row=row_idx, column=1, sticky="w", padx=(0, 10), pady=3
            )
            ttk.Entry(frm, textvariable=tp_var, width=10).grid(
                row=row_idx, column=2, sticky="w", pady=3
            )

        btn_row = len(file_paths) + 2
        btns = ttk.Frame(frm)
        btns.grid(row=btn_row, column=0, columnspan=3, sticky="e", pady=(12, 0))
        ttk.Button(btns, text="取消", command=self._on_cancel).pack(side="right", padx=(6, 0))
        ttk.Button(btns, text="确定", command=self._on_ok).pack(side="right")

        self.protocol("WM_DELETE_WINDOW", self._on_cancel)
        self.bind("<Return>", lambda _event: self._on_ok())
        self.bind("<Escape>", lambda _event: self._on_cancel())
        self.transient(parent)
        self.grab_set()

    def _on_ok(self) -> None:
        points: list[tuple[float, float]] = []
        for index, (beta_var, tp_var) in enumerate(zip(self._beta_vars, self._tp_vars), start=1):
            try:
                beta = float(beta_var.get().strip())
                tp = float(tp_var.get().strip())
            except ValueError:
                messagebox.showerror("提示", f"第 {index} 组的 β 或 Tp 不是有效数字。", parent=self)
                return
            if beta <= 0:
                messagebox.showerror("提示", f"第 {index} 组的 β 必须大于 0。", parent=self)
                return
            points.append((beta, tp))
        betas = [point[0] for point in points]
        if len(set(betas)) != len(betas):
            messagebox.showerror("提示", "升温速率 β 不能重复。", parent=self)
            return
        if len(points) < 3:
            messagebox.showerror("提示", "至少需要 3 组数据。", parent=self)
            return
        self.points = points
        self.confirmed = True
        self.destroy()

    def _on_cancel(self) -> None:
        self.confirmed = False
        self.destroy()


class HydrogenApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("HYDROGEN_EXE - 储氢实验数据处理")
        self.root.geometry("980x640")
        self.root.minsize(860, 560)

        self.blocks: list[DataBlock] = []
        self.file_path: str = ""
        self.file_paths: list[str] = []
        self.activation_excel_path: str = ""
        self.activation_sheet_names: list[str] = []
        self.activation_temperatures: dict[str, float] = {}
        self.cycle_folder_path: str = ""
        self.cycle_scan: CycleFolderScan | None = None
        self.cycle_state: str = "IDLE"
        self.cycle_scan_token: int = 0
        self.engine = FormulaEngine()
        self._block_vars: list[tk.BooleanVar] = []

        self._build_ui()
        # Origin detection in background thread to avoid GUI freeze
        Worker(
            self.root,
            task_func=_check_origin,
            callback=self._on_origin_checked,
            error_callback=lambda _: None,
        ).start()

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        """Build the three-pane workbench shell (top bar / data tree / workflow /
        results panel) while preserving every widget attribute used by the
        existing workflow logic."""
        pad = dict(padx=6, pady=3)
        self.var_theme = tk.StringVar(value=_THEME_LIGHT)
        self._apply_theme(_THEME_LIGHT)

        self.root.title("HYDROGEN_EXE · 储氢数据工作台")
        self.root.geometry("1280x780")
        self.root.minsize(1000, 640)

        self.main_container = ttk.Frame(self.root)
        self.main_container.pack(fill="both", expand=True)

        # --- Top bar ---
        top = ttk.Frame(self.main_container, style="Top.TFrame", padding=(12, 7))
        top.pack(fill="x")
        ttk.Label(top, text="储氢数据工作台", style="Title.TLabel").pack(side="left")
        ttk.Button(top, text="工作区", style="Ghost.TButton", command=self._open_workspace_menu).pack(side="left", padx=(18, 0))
        ttk.Button(top, text="全局配置", style="Ghost.TButton", command=self._global_config_dialog).pack(side="left", padx=(6, 0))
        ttk.Button(top, text="环境检测", style="Ghost.TButton", command=self._environment_check_dialog).pack(side="left", padx=(6, 0))
        ttk.Button(top, text="浅色/深色", style="Ghost.TButton", command=self._toggle_theme).pack(side="left", padx=(6, 0))
        self.var_workspace_name = tk.StringVar(value="工作区: 未打开")
        ttk.Label(top, textvariable=self.var_workspace_name, style="TopMuted.TLabel").pack(side="right")
        ttk.Separator(self.main_container, orient="horizontal").pack(fill="x")

        # --- Body paned window ---
        self.body_paned = ttk.Panedwindow(self.main_container, orient="horizontal")
        self.body_paned.pack(fill="both", expand=True, padx=6, pady=4)
        self._build_left_panel(self.body_paned)
        self._build_center_panel(self.body_paned)
        self._build_right_panel(self.body_paned)
        # Sash proportions captured from the user's hand-tuned layout
        # (window 1280: left 289px, right 311px). The layout watchdog keeps
        # these proportions on window resize and adopts new proportions
        # whenever the user drags a sash.
        self._sash_ratios = [289.0 / 1280.0, 311.0 / 1280.0]
        self._sash_initialized = False
        self._last_watch_width = 0
        self.root.after(200, self._layout_watchdog)

        # --- Status bar ---
        self.var_status = tk.StringVar(value="就绪")
        frm_status = ttk.Frame(self.main_container, padding=4)
        frm_status.pack(fill="x", side="bottom")
        ttk.Label(frm_status, textvariable=self.var_status, style="Status.TLabel").pack(side="left")

    def _apply_sash_positions(self, width: int) -> None:
        try:
            if width > 700:
                right_width = max(280, int(width * self._sash_ratios[1]))
                left_width = max(150, int(width * self._sash_ratios[0]))
                self.body_paned.sashpos(0, left_width)
                self.body_paned.sashpos(1, max(left_width + 560, width - right_width))
        except tk.TclError:
            return

    def _layout_watchdog(self, attempts: int = 0) -> None:
        """Keep the pane layout proportional.

        - On window resize the sashes follow the stored ratios (buttons stay
          fixed, panels scale proportionally).
        - When the user drags a sash, the actual positions differ from the
          expected ones, so the ratios are re-anchored to the user's layout.
        - During initial layout, the baseline is applied repeatedly (with
          read-back verification) until it actually sticks, so transient
          layout resets are never mistaken for a user drag.
        """
        try:
            width = self.root.winfo_width()
            viewable = self.root.winfo_viewable()
            if viewable and width > 700:
                actual0 = self.body_paned.sashpos(0)
                actual1 = self.body_paned.sashpos(1)
                expected0 = int(width * self._sash_ratios[0])
                expected1 = width - max(280, int(width * self._sash_ratios[1]))
                differs = abs(actual0 - expected0) > 12 or abs(actual1 - expected1) > 12
                resized = width != self._last_watch_width

                if not self._sash_initialized:
                    # Apply the baseline until it verifiably sticks.
                    self._apply_sash_positions(width)
                    actual0 = self.body_paned.sashpos(0)
                    actual1 = self.body_paned.sashpos(1)
                    self._sash_initialized = (
                        abs(actual0 - expected0) <= 12
                        and abs(actual1 - expected1) <= 12
                    )
                elif differs:
                    if resized:
                        # Window resized: scale the panes back to the baseline.
                        self._apply_sash_positions(width)
                    else:
                        # Layout was stable and the user dragged a sash:
                        # adopt the current split as the new baseline.
                        self._sash_ratios = [
                            actual0 / width,
                            (width - actual1) / width,
                        ]
                self._last_watch_width = width
        except tk.TclError:
            return
        if attempts < 1200:  # ~8 minutes of 400ms ticks, then stop quietly
            self.root.after(400, lambda: self._layout_watchdog(attempts + 1))

    # ------------------------------------------------------------ UI helpers
    def _theme_color(self, key: str) -> str:
        return _THEME_COLORS[self.var_theme.get()][key]

    def _toggle_theme(self) -> None:
        new_theme = _THEME_DARK if self.var_theme.get() == _THEME_LIGHT else _THEME_LIGHT
        self.var_theme.set(new_theme)
        self._apply_theme(new_theme)

    def _apply_theme(self, theme_name: str) -> None:
        """Apply a full light/dark theme to the whole app (no extra deps).

        Follows the laboratory workbench's visual language: layered neutral
        backgrounds, an accent-colored primary action, muted secondary
        labels, and explicit colors for every widget state so both themes
        stay readable.
        """
        colors = _THEME_COLORS[theme_name]
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        font_family = "Microsoft YaHei UI"

        # --- Base ---
        style.configure(
            ".",
            background=colors["bg"],
            foreground=colors["fg"],
            font=(font_family, 10),
        )
        style.configure("TFrame", background=colors["bg"])
        style.configure("Panel.TFrame", background=colors["panel"])
        style.configure("Inset.TFrame", background=colors["inset"])

        # --- Top bar (neutral, bottom border like the workbench) ---
        style.configure("Top.TFrame", background=colors["title_bg"])
        style.configure(
            "Title.TLabel",
            background=colors["title_bg"],
            foreground=colors["title_fg"],
            font=(font_family, 12, "bold"),
        )
        style.configure(
            "TopMuted.TLabel",
            background=colors["title_bg"],
            foreground=colors["muted"],
        )

        # --- Labels ---
        style.configure(
            "Section.TLabel",
            background=colors["panel"],
            foreground=colors["fg"],
            font=(font_family, 10, "bold"),
        )
        style.configure(
            "PanelTitle.TLabel",
            background=colors["panel"],
            foreground=colors["fg"],
            font=(font_family, 11, "bold"),
        )
        style.configure(
            "Muted.TLabel",
            background=colors["panel"],
            foreground=colors["muted"],
        )
        style.configure("TLabel", background=colors["panel"], foreground=colors["fg"])
        style.configure(
            "Status.TLabel",
            background=colors["bg"],
            foreground=colors["status_ok"],
            font=(font_family, 9),
        )

        # --- Cards (Labelframe) ---
        style.configure(
            "TLabelframe",
            background=colors["panel"],
            bordercolor=colors["border"],
            relief="solid",
            borderwidth=1,
        )
        style.configure(
            "TLabelframe.Label",
            background=colors["panel"],
            foreground=colors["fg"],
            font=(font_family, 9, "bold"),
        )

        # --- Buttons ---
        style.configure(
            "TButton",
            background=colors["panel"],
            foreground=colors["fg"],
            bordercolor=colors["border"],
            lightcolor=colors["panel"],
            darkcolor=colors["border"],
            padding=(10, 5),
            borderwidth=1,
            focuscolor=colors["accent"],
        )
        style.map(
            "TButton",
            background=[
                ("pressed", colors["pressed"]),
                ("active", colors["hover"]),
                ("disabled", colors["bg"]),
            ],
            foreground=[("disabled", colors["muted"])],
        )
        style.configure(
            "Primary.TButton",
            background=colors["accent"],
            foreground=colors["accent_fg"],
            bordercolor=colors["accent"],
            lightcolor=colors["accent"],
            darkcolor=colors["accent"],
            font=(font_family, 10, "bold"),
        )
        style.map(
            "Primary.TButton",
            background=[("pressed", colors["pressed"]), ("disabled", colors["bg"])],
            foreground=[("disabled", colors["muted"])],
        )
        style.configure(
            "Ghost.TButton",
            background=colors["panel"],
            foreground=colors["fg"],
            bordercolor=colors["border"],
        )
        style.map(
            "Ghost.TButton",
            background=[
                ("pressed", colors["pressed"]),
                ("active", colors["hover"]),
                ("disabled", colors["bg"]),
            ],
            foreground=[("disabled", colors["muted"])],
        )
        style.configure(
            "Danger.TButton",
            background=colors["status_bad"],
            foreground="#FFFFFF",
            bordercolor=colors["status_bad"],
            font=(font_family, 10, "bold"),
        )

        # --- Inputs ---
        style.configure(
            "TEntry",
            fieldbackground=colors["inset"],
            foreground=colors["fg"],
            bordercolor=colors["border"],
            lightcolor=colors["inset"],
            darkcolor=colors["border"],
            padding=(6, 3),
            insertcolor=colors["fg"],
        )
        style.map(
            "TEntry",
            bordercolor=[("focus", colors["accent"])],
        )
        style.configure(
            "TSpinbox",
            fieldbackground=colors["inset"],
            foreground=colors["fg"],
            bordercolor=colors["border"],
            arrowcolor=colors["fg"],
            buttoncolor=colors["panel"],
            padding=(6, 3),
        )
        style.map(
            "TSpinbox",
            bordercolor=[("focus", colors["accent"])],
        )
        style.configure(
            "TCombobox",
            fieldbackground=colors["inset"],
            background=colors["panel"],
            foreground=colors["fg"],
            bordercolor=colors["border"],
            arrowcolor=colors["fg"],
            padding=(6, 3),
        )
        style.map(
            "TCombobox",
            bordercolor=[("focus", colors["accent"])],
            fieldbackground=[("readonly", colors["inset"])],
            foreground=[("disabled", colors["muted"])],
        )

        # --- Selection controls ---
        style.configure(
            "TCheckbutton",
            background=colors["panel"],
            foreground=colors["fg"],
            padding=(4, 3),
        )
        style.map("TCheckbutton", foreground=[("disabled", colors["muted"])])
        style.configure(
            "TRadiobutton",
            background=colors["panel"],
            foreground=colors["fg"],
            padding=(4, 3),
        )
        style.map("TRadiobutton", foreground=[("disabled", colors["muted"])])

        # --- Treeview ---
        style.configure(
            "Treeview",
            background=colors["panel"],
            fieldbackground=colors["panel"],
            foreground=colors["fg"],
            bordercolor=colors["border"],
            rowheight=24,
        )
        style.map(
            "Treeview",
            background=[("selected", colors["selected"])],
            foreground=[("selected", colors["fg"])],
        )
        style.configure(
            "Treeview.Heading",
            background=colors["panel"],
            foreground=colors["fg"],
            relief="flat",
            font=(font_family, 9, "bold"),
            padding=(6, 5),
        )
        style.map("Treeview.Heading", background=[("active", colors["hover"])])

        # --- Notebook ---
        style.configure(
            "TNotebook",
            background=colors["panel"],
            bordercolor=colors["border"],
        )
        style.configure(
            "TNotebook.Tab",
            background=colors["bg"],
            foreground=colors["muted"],
            padding=(12, 6),
            borderwidth=0,
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", colors["panel"])],
            foreground=[("selected", colors["fg"])],
        )

        # --- Paned / Separator / Scrollbar ---
        style.configure("TPanedwindow", background=colors["bg"])
        style.configure("TSeparator", background=colors["top_border"])
        style.configure(
            "Vertical.TScrollbar",
            background=colors["border"],
            troughcolor=colors["bg"],
            bordercolor=colors["bg"],
            arrowcolor=colors["fg"],
        )
        style.configure(
            "Horizontal.TScrollbar",
            background=colors["border"],
            troughcolor=colors["bg"],
            bordercolor=colors["bg"],
            arrowcolor=colors["fg"],
        )

        self.root.configure(background=colors["bg"])

    def _build_left_panel(self, paned: ttk.Panedwindow) -> None:
        left = ttk.Frame(paned, style="Panel.TFrame", padding=6)
        paned.add(left, weight=1)
        ttk.Label(left, text="实验数据树", style="Section.TLabel").pack(anchor="w")
        self.var_tree_search = tk.StringVar()
        search = ttk.Entry(left, textvariable=self.var_tree_search)
        search.pack(fill="x", pady=(2, 4))
        search.bind("<KeyRelease>", lambda _event: self._refresh_conditions_tree())

        self.tree_conditions = ttk.Treeview(left, show="tree", height=22)
        self.tree_conditions.pack(fill="both", expand=True)
        self.tree_conditions.column("#0", width=150, anchor="w")

        btn_row = ttk.Frame(left)
        btn_row.pack(fill="x", pady=(4, 0))
        add_items = (
            ("+体系", "system"),
            ("+样品", "sample"),
            ("+项目", "project"),
            ("+条件", "condition"),
        )
        for index, (text, kind) in enumerate(add_items):
            row = index // 2
            column = index % 2
            ttk.Button(
                btn_row,
                text=text,
                padding=(4, 3),
                command=lambda node_kind=kind: self._add_tree_node(node_kind),
            ).grid(row=row, column=column, sticky="ew", padx=(0, 4), pady=(0, 4))
            btn_row.columnconfigure(column, weight=1)
        btn_row2 = ttk.Frame(left)
        btn_row2.pack(fill="x", pady=(4, 0))
        ttk.Button(btn_row2, text="重命名", padding=(4, 3), command=self._rename_tree_node).pack(
            side="left", fill="x", expand=True, padx=(0, 4)
        )
        ttk.Button(btn_row2, text="删除", padding=(4, 3), command=self._delete_tree_node).pack(
            side="left", fill="x", expand=True
        )
        self._refresh_conditions_tree()

    def _build_center_panel(self, paned: ttk.Panedwindow) -> None:
        center = ttk.Frame(paned, style="Panel.TFrame", padding=6)
        paned.add(center, weight=4)

        # --- Row 0: file selection ---
        frm_file = ttk.LabelFrame(center, text="输入文件", padding=4)
        frm_file.pack(fill="x", **dict(padx=2, pady=2))
        frm_file.columnconfigure(0, weight=1)

        self.var_file = tk.StringVar()
        buttons_row = ttk.Frame(frm_file)
        buttons_row.grid(row=0, column=0, columnspan=5, sticky="ew")
        # Five equal-weight columns: buttons keep their natural size and the
        # gaps between them grow/shrink with the pane width.
        for column_index in range(5):
            buttons_row.columnconfigure(column_index, weight=1)
        self.btn_select_file = ttk.Button(buttons_row, text="选择TXT", command=self._on_select_file)
        self.btn_select_file.grid(row=0, column=0, sticky="")
        self.btn_select_files = ttk.Button(buttons_row, text="多TXT", command=self._on_select_files)
        self.btn_select_files.grid(row=0, column=1, sticky="")
        self.btn_select_folder = ttk.Button(
            buttons_row,
            text="循环文件夹",
            command=self._on_select_cycle_folder,
            state="disabled",
        )
        self.btn_select_folder.grid(row=0, column=2, sticky="")
        self.btn_select_pct = ttk.Button(
            buttons_row,
            text="PCT文件夹",
            command=self._on_select_pct_folder,
            state="disabled",
        )
        self.btn_select_pct.grid(row=0, column=3, sticky="")
        self.btn_select_excel = ttk.Button(buttons_row, text="Excel表格", command=self._on_select_activation_excel)
        self.btn_select_excel.grid(row=0, column=4, sticky="")

        settings_row = ttk.Frame(frm_file)
        settings_row.grid(row=1, column=0, columnspan=5, sticky="ew", pady=(4, 0))
        settings_row.columnconfigure(0, weight=1)
        ttk.Label(settings_row, textvariable=self.var_file, style="Muted.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, 12)
        )
        ttk.Label(settings_row, text="样品质量(mg):").grid(row=0, column=1, sticky="e", padx=(12, 2))
        self.var_mass = tk.StringVar(value="140")
        ttk.Entry(settings_row, textvariable=self.var_mass, width=8).grid(row=0, column=2, sticky="w")
        ttk.Label(settings_row, text="编码:").grid(row=0, column=3, sticky="e", padx=(12, 2))
        self.var_encoding = tk.StringVar(value="auto")
        enc_combo = ttk.Combobox(
            settings_row, textvariable=self.var_encoding,
            values=["auto", "gbk", "utf-8", "utf-8-sig"], width=9, state="readonly",
        )
        enc_combo.grid(row=0, column=4, sticky="w")
        ttk.Label(settings_row, text="格式:").grid(row=0, column=5, sticky="e", padx=(12, 2))
        self.var_profile = tk.StringVar(value="默认")
        self.combo_profile = ttk.Combobox(
            settings_row,
            textvariable=self.var_profile,
            values=["默认"] + [path.stem for path in self._profile_paths()],
            width=14,
            state="readonly",
        )
        self.combo_profile.grid(row=0, column=6, sticky="w")

        # --- Row 1: category + ranges ---
        frm_params = ttk.LabelFrame(center, text="参数", padding=4)
        frm_params.pack(fill="x", **dict(padx=2, pady=2))

        ttk.Label(frm_params, text="工作流:").grid(row=0, column=0, sticky="w")
        self.var_category = tk.StringVar()
        self.combo_category = ttk.Combobox(
            frm_params, textvariable=self.var_category,
            values=list(PLOT_CATEGORIES.keys()), state="readonly", width=18,
        )
        self.combo_category.grid(row=0, column=1, sticky="w", padx=4)
        if PLOT_CATEGORIES:
            self.combo_category.current(0)

        self.lbl_range = ttk.Label(frm_params, text="时间范围:")
        self.lbl_range.grid(row=0, column=2, sticky="w", padx=(16, 0))
        self.var_time = tk.StringVar(value="全部")
        time_frame = ttk.Frame(frm_params)
        time_frame.grid(row=0, column=3, sticky="w", padx=4)
        time_values = [
            (f"{val}min" if val else "全部")
            for val in TIME_RANGE_OPTIONS
        ]
        self.combo_time = ttk.Combobox(
            time_frame,
            textvariable=self.var_time,
            values=time_values,
            width=9,
            state="readonly",
        )
        self.combo_time.pack(side="left")
        self.time_frame = time_frame

        self.var_temperature_cutoff = tk.StringVar(value=f"{TPD_TEMPERATURE_OPTIONS[0]}℃")
        temp_frame = ttk.Frame(frm_params)
        temp_frame.grid(row=0, column=3, sticky="w", padx=4)
        temp_values = [f"{val}℃" for val in TPD_TEMPERATURE_OPTIONS]
        self.combo_temp_cutoff = ttk.Combobox(
            temp_frame,
            textvariable=self.var_temperature_cutoff,
            values=temp_values,
            width=9,
            state="readonly",
        )
        self.combo_temp_cutoff.pack(side="left")
        self.temperature_frame = temp_frame
        self.temperature_frame.grid_remove()

        self.combo_category.bind("<<ComboboxSelected>>", self._on_category_changed)

        ttk.Label(frm_params, text="阈值:").grid(row=1, column=0, sticky="w", padx=(0, 4))
        self.var_threshold = tk.IntVar(value=MIN_ROWS_THRESHOLD)
        ttk.Spinbox(frm_params, from_=1, to=999, textvariable=self.var_threshold, width=5).grid(
            row=1, column=1, sticky="w"
        )
        ttk.Label(
            frm_params,
            text="数据行数低于阈值的块自动标记为测试块。",
            style="Muted.TLabel",
        ).grid(row=1, column=2, columnspan=3, sticky="w", padx=(8, 0))

        # --- Row 2: block preview ---
        frm_preview = ttk.LabelFrame(center, text="数据块预览", padding=4)
        frm_preview.pack(fill="both", expand=True, **dict(padx=2, pady=2))

        cols = ("rows", "time_range", "status")
        self.tree = ttk.Treeview(frm_preview, columns=cols, show="headings", height=10, selectmode="none")
        self.tree.heading("rows", text="行数")
        self.tree.heading("time_range", text="时间范围")
        self.tree.heading("status", text="状态")
        self.tree.column("rows", width=60, anchor="center")
        self.tree.column("time_range", width=150, anchor="center")
        self.tree.column("status", width=110, anchor="center")
        scrollbar = ttk.Scrollbar(frm_preview, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        # Checkbox frame below tree
        frm_checks = ttk.Frame(center)
        frm_checks.pack(fill="x", padx=2)
        self.chk_frame = frm_checks

        # --- Row 3: output ---
        frm_out = ttk.LabelFrame(center, text="输出", padding=4)
        frm_out.pack(fill="x", **dict(padx=2, pady=2))

        self.var_outdir = tk.StringVar()
        ttk.Button(frm_out, text="输出目录", command=self._on_select_outdir).pack(side="left")
        ttk.Label(frm_out, textvariable=self.var_outdir, width=20).pack(side="left", padx=4)
        self.var_output_name = tk.StringVar()
        ttk.Entry(frm_out, textvariable=self.var_output_name, width=21).pack(side="right")
        ttk.Label(frm_out, text="文件名:").pack(side="right", padx=(0, 4))

        # --- Row 4: action buttons ---
        frm_actions = ttk.Frame(center, padding=4)
        frm_actions.pack(fill="x", **dict(padx=2, pady=2))

        self.btn_excel = ttk.Button(frm_actions, text="导出 Excel", style="Primary.TButton", command=self._on_export_excel, state="disabled")
        self.btn_excel.pack(side="left", padx=4)

        self.btn_origin = ttk.Button(frm_actions, text="导出 Excel+Origin", style="Ghost.TButton", command=self._on_export_origin, state="disabled")
        self.btn_origin.pack(side="left", padx=4)

        self.var_origin_status = tk.StringVar(value="Origin: 检测中...")
        ttk.Label(frm_actions, textvariable=self.var_origin_status, style="Muted.TLabel").pack(side="left", padx=12)

        ttk.Button(frm_actions, text="查看日志", command=self._on_show_log).pack(side="right", padx=4)

    def _build_right_panel(self, paned: ttk.Panedwindow) -> None:
        right = ttk.Frame(paned, style="Panel.TFrame", padding=6)
        paned.add(right, weight=2)
        ttk.Label(right, text="结果区", style="Section.TLabel").pack(anchor="w", pady=(0, 4))

        # Tab buttons stretch with the panel width (unlike a Notebook, whose
        # fixed-width tabs do not follow the content area).
        tab_bar = ttk.Frame(right)
        tab_bar.pack(fill="x", pady=(0, 6))
        self.var_result_tab = tk.StringVar(value="summary")
        self.result_tab_buttons: dict[str, ttk.Button] = {}
        for index, (key, label) in enumerate(
            (
                ("summary", "结果摘要"),
                ("runs", "运行记录"),
                ("output", "输出位置"),
            )
        ):
            button = ttk.Button(
                tab_bar,
                text=label,
                style="Ghost.TButton",
                command=lambda tab_key=key: self._show_result_tab(tab_key),
            )
            button.grid(row=0, column=index, sticky="ew", padx=(0, 4) if index < 2 else 0)
            tab_bar.columnconfigure(index, weight=1)
            self.result_tab_buttons[key] = button

        self.result_panel = ttk.Frame(right, style="Inset.TFrame", padding=8)
        self.result_panel.pack(fill="both", expand=True)

        self.tab_summary = ttk.Frame(self.result_panel, style="Inset.TFrame")
        self.var_result_summary = tk.StringVar(
            value="尚无运行记录。\n\n完成一次计算后，结果摘要、运行文件与输出位置会显示在这里。"
        )
        self.summary_text = tk.Text(
            self.tab_summary,
            wrap="word",
            relief="flat",
            background=self._theme_color("inset"),
            foreground=self._theme_color("fg"),
            font=("Microsoft YaHei UI", 10),
            width=34,
            height=14,
            padx=8,
            pady=8,
        )
        self.summary_text.pack(fill="both", expand=True)
        self.summary_text.insert("1.0", self.var_result_summary.get())
        self.summary_text.configure(state="disabled")

        self.tab_runs = ttk.Frame(self.result_panel, style="Inset.TFrame")
        self.tree_runs = ttk.Treeview(
            self.tab_runs,
            columns=("time", "workflow", "status"),
            show="headings",
            height=16,
        )
        self.tree_runs.heading("time", text="批次")
        self.tree_runs.heading("workflow", text="流程")
        self.tree_runs.heading("status", text="状态")
        self.tree_runs.column("time", width=105, anchor="w")
        self.tree_runs.column("workflow", width=70, anchor="center")
        self.tree_runs.column("status", width=60, anchor="center")
        self.tree_runs.pack(fill="both", expand=True)
        self._refresh_runs_tree()

        self.tab_output = ttk.Frame(self.result_panel, style="Inset.TFrame")
        ttk.Label(self.tab_output, text="当前输出目录:", style="Section.TLabel").pack(
            padx=8, pady=(10, 2), anchor="w"
        )
        ttk.Label(self.tab_output, textvariable=self.var_outdir, style="Muted.TLabel").pack(
            padx=8, pady=2, anchor="w"
        )
        ttk.Button(self.tab_output, text="选择输出目录", command=self._on_select_outdir).pack(
            padx=8, pady=4, anchor="w"
        )
        ttk.Button(self.tab_output, text="打开结果文件夹", command=self._open_output_folder).pack(
            padx=8, pady=2, anchor="w"
        )
        self._show_result_tab("summary")

    def _show_result_tab(self, key: str) -> None:
        """Switch the results panel tab; tab buttons stretch with the panel."""
        self.var_result_tab.set(key)
        for tab_key, frame in (
            ("summary", self.tab_summary),
            ("runs", self.tab_runs),
            ("output", self.tab_output),
        ):
            if tab_key == key:
                frame.pack(fill="both", expand=True)
                self.result_tab_buttons[tab_key].configure(style="Primary.TButton")
            else:
                frame.pack_forget()
                self.result_tab_buttons[tab_key].configure(style="Ghost.TButton")

    # ------------------------------------------- Workspace & global settings
    @staticmethod
    def _app_data_dir() -> Path:
        import os as _os

        base = Path(_os.environ.get("APPDATA", Path.home())) / "HYDROGEN_EXE"
        base.mkdir(parents=True, exist_ok=True)
        return base

    def _profiles_dir(self) -> Path:
        folder = self._app_data_dir() / "profiles"
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def _profile_paths(self) -> list[Path]:
        return list_profiles(self._profiles_dir())

    def _current_profile(self) -> dict | None:
        name = getattr(self, "var_profile", None)
        if name is None:
            return None
        selected = name.get()
        if selected == "默认":
            return None
        for path in self._profile_paths():
            if path.stem == selected:
                try:
                    return load_profile(path)
                except Exception:
                    return None
        return None

    def _set_workspace(self, workspace: Workspace | None) -> None:
        self.workspace = workspace
        if workspace is None:
            self.var_workspace_name.set("工作区: 未打开")
        else:
            self.var_workspace_name.set(f"工作区: {workspace.name}")
        self._refresh_conditions_tree()
        self._refresh_runs_tree()

    def _open_workspace_menu(self) -> None:
        dialog = tk.Toplevel(self.root)
        dialog.title("工作区")
        dialog.transient(self.root)
        dialog.grab_set()
        frm = ttk.Frame(dialog, padding=12)
        frm.pack(fill="both", expand=True)
        ttk.Label(frm, text="工作区管理", style="Section.TLabel").pack(anchor="w", pady=(0, 8))

        def close() -> None:
            dialog.destroy()

        def new_workspace() -> None:
            close()
            self._workspace_new_dialog()

        def open_workspace_dialog() -> None:
            close()
            self._workspace_open_dialog()

        def export_archive() -> None:
            close()
            self._workspace_export_dialog()

        def import_archive() -> None:
            close()
            self._workspace_import_dialog()

        def archive_info() -> None:
            close()
            self._workspace_info_dialog()

        def open_location() -> None:
            close()
            self._workspace_open_location()

        actions = (
            ("新建工作区", "在空文件夹中建立新的实验数据工作区", new_workspace),
            ("打开工作区", "选择已有工作区文件夹继续工作", open_workspace_dialog),
            ("导出工作区归档包", "把当前工作区打包为单个 .hdw 快照", export_archive),
            ("导入工作区归档包", "在本机接管、接续或恢复 .hdw", import_archive),
            ("查看归档包信息", "导入前查看来源、版本、文件数与校验状态", archive_info),
            ("打开当前工作区位置", "在资源管理器中查看工作区实际文件", open_location),
        )
        for index, (text, desc, command) in enumerate(actions):
            row = ttk.Frame(frm)
            row.pack(fill="x", pady=3)
            ttk.Button(row, text=text, width=20, command=command).pack(side="left")
            ttk.Label(row, text=desc, style="Muted.TLabel").pack(side="left", padx=8)
        ttk.Button(frm, text="关闭", command=close).pack(anchor="e", pady=(10, 0))
        dialog.bind("<Escape>", lambda _event: close())

    def _workspace_new_dialog(self) -> None:
        folder = filedialog.askdirectory(title="选择工作区文件夹（必须为空）")
        if not folder:
            return
        name = tkinter_simpledialog.askstring("新建工作区", "工作区名称：", parent=self.root)
        if name is None:
            return
        try:
            workspace = create_workspace(folder, name)
        except Exception as exc:
            messagebox.showerror("错误", f"新建工作区失败:\n{exc}")
            return
        self._set_workspace(workspace)
        self.var_status.set(f"已新建工作区: {workspace.name}")

    def _workspace_open_dialog(self) -> None:
        folder = filedialog.askdirectory(title="选择工作区文件夹")
        if not folder:
            return
        try:
            workspace = open_workspace(folder)
        except Exception as exc:
            messagebox.showerror("错误", f"打开工作区失败:\n{exc}")
            return
        self._set_workspace(workspace)
        self.var_status.set(f"已打开工作区: {workspace.name}")

    def _workspace_export_dialog(self) -> None:
        workspace = getattr(self, "workspace", None)
        if workspace is None:
            messagebox.showwarning("提示", "请先新建或打开工作区。")
            return
        default_name = f"{workspace.name}.hdw"
        output = filedialog.asksaveasfilename(
            title="导出工作区归档包",
            defaultextension=".hdw",
            initialfile=default_name,
            filetypes=[("Hydrogen Data Workspace", "*.hdw")],
        )
        if not output:
            return
        try:
            path = export_workspace_archive(workspace, output)
            info = inspect_archive(path)
        except Exception as exc:
            messagebox.showerror("错误", f"导出归档包失败:\n{exc}")
            return
        messagebox.showinfo(
            "导出完成",
            f"归档包: {path}\n文件数: {info.file_count}\nSHA-256: {info.sha256[:16]}…",
        )

    def _workspace_import_dialog(self) -> None:
        archive = filedialog.askopenfilename(
            title="选择 .hdw 归档包",
            filetypes=[("Hydrogen Data Workspace", "*.hdw"), ("All files", "*.*")],
        )
        if not archive:
            return
        try:
            info = inspect_archive(archive)
        except Exception as exc:
            messagebox.showerror("错误", f"归档包校验失败:\n{exc}")
            return
        target = filedialog.askdirectory(title="选择导入目标文件夹")
        if not target:
            return

        mode_dialog = tk.Toplevel(self.root)
        mode_dialog.title("选择导入模式")
        mode_dialog.transient(self.root)
        mode_dialog.grab_set()
        mode_var = tk.StringVar(value="takeover")
        frm = ttk.Frame(mode_dialog, padding=12)
        frm.pack(fill="both", expand=True)
        ttk.Label(
            frm,
            text=f"{info.name or archive}\n来源工作区: {info.workspace_id[:8]}…  "
            f"文件数: {info.file_count}",
            style="Muted.TLabel",
        ).pack(anchor="w", pady=(0, 8))
        modes = (
            ("takeover", "在新位置接管同一工作区", "保留同一工作区身份，在新文件夹继续"),
            ("continue", "安全接续当前工作区", "校验通过后替换为新快照，并保留旧目录备份"),
            ("independent", "恢复为独立副本", "生成新的工作区身份，不再当作原工作区的直接后继"),
        )
        for value, label, desc in modes:
            row = ttk.Frame(frm)
            row.pack(fill="x", pady=3)
            ttk.Radiobutton(row, text=label, variable=mode_var, value=value).pack(side="left")
            ttk.Label(row, text=desc, style="Muted.TLabel").pack(side="left", padx=8)

        result = {"mode": None}

        def confirm() -> None:
            result["mode"] = mode_var.get()
            mode_dialog.destroy()

        ttk.Button(frm, text="导入", command=confirm).pack(side="right", pady=(10, 0))
        ttk.Button(frm, text="取消", command=mode_dialog.destroy).pack(side="right", padx=6, pady=(10, 0))
        self.root.wait_window(mode_dialog)
        if result["mode"] is None:
            return
        try:
            workspace = import_workspace_archive(archive, target, mode=result["mode"])
        except Exception as exc:
            messagebox.showerror("错误", f"导入失败:\n{exc}")
            return
        self._set_workspace(workspace)
        self.var_status.set(f"已导入工作区: {workspace.name}")

    def _workspace_info_dialog(self) -> None:
        archive = filedialog.askopenfilename(
            title="查看归档包信息",
            filetypes=[("Hydrogen Data Workspace", "*.hdw"), ("All files", "*.*")],
        )
        if not archive:
            return
        try:
            info = inspect_archive(archive)
        except Exception as exc:
            messagebox.showerror("错误", f"校验失败:\n{exc}")
            return
        messagebox.showinfo(
            "归档包信息",
            f"名称: {info.name or '-'}\n"
            f"工作区ID: {info.workspace_id}\n"
            f"版本: {info.schema_version}\n"
            f"文件数: {info.file_count}\n"
            f"总大小: {info.total_bytes / 1024:.1f} KB\n"
            f"创建时间: {info.created_at or '-'}\n"
            f"SHA-256: {info.sha256}",
        )

    def _workspace_open_location(self) -> None:
        workspace = getattr(self, "workspace", None)
        if workspace is None:
            messagebox.showwarning("提示", "请先新建或打开工作区。")
            return
        _open_in_explorer(workspace.root)

    def _global_config_dialog(self) -> None:
        dialog = tk.Toplevel(self.root)
        dialog.title("全局配置")
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.geometry("560x460")
        notebook = ttk.Notebook(dialog)
        notebook.pack(fill="both", expand=True, padx=8, pady=8)

        tab_device = ttk.Frame(notebook)
        notebook.add(tab_device, text="设备参数")
        device_config = load_device_config()
        device_rows = (
            ("reactor_pipe_volume_ml", "反应器/管路体积 (mL)"),
            ("small_reservoir_volume_ml", "小储罐体积 (mL)"),
            ("large_reservoir_volume_ml", "大储罐体积 (mL)"),
            ("gas_constant_j_mol_k", "气体常数 R (J/mol/K)"),
        )
        device_vars: dict[str, tk.StringVar] = {}
        for row_index, (key, label) in enumerate(device_rows, start=1):
            ttk.Label(tab_device, text=label).grid(
                row=row_index, column=0, sticky="w", padx=12, pady=6
            )
            var = tk.StringVar(value=f"{device_config[key]:g}")
            device_vars[key] = var
            ttk.Entry(tab_device, textvariable=var, width=14).grid(
                row=row_index, column=1, sticky="w", padx=12, pady=6
            )

        def save_device() -> None:
            try:
                values = {key: float(var.get().strip()) for key, var in device_vars.items()}
                save_device_config(values)
            except ValueError as exc:
                messagebox.showerror("错误", f"保存设备参数失败:\n{exc}", parent=dialog)
                return
            messagebox.showinfo(
                "已保存",
                "设备参数已保存并立即生效（容量计算、零点预览、PCT/等温动力学均使用新值）。",
                parent=dialog,
            )

        ttk.Button(tab_device, text="保存设备参数", command=save_device).grid(
            row=len(device_rows) + 1, column=0, sticky="w", padx=12, pady=8
        )
        ttk.Label(
            tab_device,
            text="保存到 %APPDATA%\\HYDROGEN_EXE\\device_config.json，修改后立即生效，无需重启。",
            style="Muted.TLabel",
        ).grid(row=len(device_rows) + 2, column=0, columnspan=2, sticky="w", padx=12, pady=(0, 8))

        tab_profiles = ttk.Frame(notebook)
        notebook.add(tab_profiles, text="TXT 格式")
        self.profile_list = ttk.Treeview(
            tab_profiles,
            columns=("columns",),
            show="tree",
            height=12,
        )
        self.profile_list.pack(fill="both", expand=True, padx=8, pady=6)
        self.profile_list.column("#0", width=200, anchor="w")
        self.profile_list.heading("#0", text="导入格式")
        self.profile_list.column("columns", width=220, anchor="w")
        self.profile_list.heading("columns", text="列映射")

        def refresh_profile_list() -> None:
            self.profile_list.delete(*self.profile_list.get_children())
            for path in self._profile_paths():
                try:
                    profile = load_profile(path)
                    columns = profile["columns"]
                    mapping = f"时间:{columns['time']} 室温:{columns['room_temp_c']} LP:{columns['lp_pressure']} HP:{columns['hp_pressure']} 反应器:{columns['reactor_temp_c']}"
                except Exception:
                    mapping = "解析失败"
                self.profile_list.insert("", "end", iid=str(path), text=path.stem, values=(mapping,))

        refresh_profile_list()

        def new_profile() -> None:
            name = tkinter_simpledialog.askstring(
                "新建数据格式",
                "格式名称（将保存为 <名称>.json）：",
                parent=dialog,
            )
            if not name:
                return
            profile = default_profile().__dict__
            profile["profile_name"] = name
            save_profile(profile, self._profiles_dir() / f"{name}.json")
            refresh_profile_list()
            self._refresh_profile_combo()

        def edit_profile() -> None:
            selected = self.profile_list.selection()
            if not selected:
                messagebox.showwarning("提示", "请先选择一个格式。", parent=dialog)
                return
            path = Path(selected[0])
            editor = tk.Toplevel(dialog)
            editor.title(f"编辑 {path.name}")
            editor.transient(dialog)
            text = scrolledtext.ScrolledText(editor, width=64, height=22, wrap="none")
            text.pack(fill="both", expand=True)
            try:
                text.insert("1.0", path.read_text(encoding="utf-8"))
            except OSError:
                text.insert("1.0", "读取失败")

            def save() -> None:
                content = text.get("1.0", "end")
                try:
                    import json as _json

                    profile = _json.loads(content)
                    save_profile(profile, path)
                except Exception as exc:
                    messagebox.showerror("错误", f"保存失败:\n{exc}", parent=editor)
                    return
                refresh_profile_list()
                self._refresh_profile_combo()
                editor.destroy()

            ttk.Button(editor, text="保存", command=save).pack(anchor="e", padx=8, pady=6)
            editor.bind("<Control-s>", lambda _event: save())

        def delete_profile() -> None:
            selected = self.profile_list.selection()
            if not selected:
                messagebox.showwarning("提示", "请先选择一个格式。", parent=dialog)
                return
            path = Path(selected[0])
            if not messagebox.askyesno("确认", f"删除格式 {path.stem}？", parent=dialog):
                return
            try:
                path.unlink()
            except OSError as exc:
                messagebox.showerror("错误", f"删除失败:\n{exc}", parent=dialog)
                return
            refresh_profile_list()
            self._refresh_profile_combo()

        buttons = ttk.Frame(tab_profiles)
        buttons.pack(fill="x", padx=8, pady=(0, 8))
        ttk.Button(buttons, text="新建格式", command=new_profile).pack(side="left", padx=(0, 4))
        ttk.Button(buttons, text="编辑", command=edit_profile).pack(side="left", padx=(0, 4))
        ttk.Button(buttons, text="删除", command=delete_profile).pack(side="left")

        ttk.Button(dialog, text="关闭", command=dialog.destroy).pack(anchor="e", padx=10, pady=6)
        dialog.bind("<Escape>", lambda _event: dialog.destroy())

    def _refresh_profile_combo(self) -> None:
        combo = getattr(self, "combo_profile", None)
        if combo is not None:
            values = ["默认"] + [path.stem for path in self._profile_paths()]
            combo.configure(values=values)

    def _environment_check_dialog(self) -> None:
        dialog = tk.Toplevel(self.root)
        dialog.title("环境检测")
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.geometry("520x360")
        text = scrolledtext.ScrolledText(dialog, wrap="word", font=("Consolas", 10))
        text.pack(fill="both", expand=True, padx=8, pady=8)

        def run_checks() -> None:
            text.delete("1.0", "end")
            lines: list[str] = []
            lines.append(f"Python: {sys.version.split()[0]}")
            try:
                ok, error = _check_origin()
                lines.append(f"Origin: {'可用' if ok else f'不可用 ({error})'}")
            except Exception as exc:
                lines.append(f"Origin: 检测异常 ({exc})")
            lines.append(f"配置文件目录: {self._app_data_dir()}")
            lines.append(f"导入格式: {len(self._profile_paths())} 个")
            lines.append(f"工作区: {'已打开' if getattr(self, 'workspace', None) else '未打开'}")
            workspace = getattr(self, "workspace", None)
            if workspace is not None:
                runs = list_runs(workspace.root)
                lines.append(f"运行批次: {len(runs)} 个")
            text.insert("1.0", "\n".join(lines))

        ttk.Button(dialog, text="重新检测", command=run_checks).pack(anchor="e", padx=8, pady=(0, 8))
        run_checks()
        dialog.bind("<Escape>", lambda _event: dialog.destroy())

    # ------------------------------------------------------- Conditions tree
    def _refresh_conditions_tree(self) -> None:
        tree = getattr(self, "tree_conditions", None)
        if tree is None:
            return
        tree.delete(*tree.get_children())
        workspace = getattr(self, "workspace", None)
        if workspace is None:
            tree.insert("", "end", iid="hint", text="未打开工作区", open=True)
            return
        conditions = workspace.conditions()
        systems = conditions.get("systems", [])
        search = getattr(self, "var_tree_search", None)
        needle = search.get().strip().casefold() if search is not None else ""

        for sys_index, system in enumerate(systems):
            sys_iid = f"sys_{sys_index}"
            sys_name = system.get("name", f"体系{sys_index + 1}")
            sys_match = needle in sys_name.casefold()
            tree.insert("", "end", iid=sys_iid, text=sys_name, open=True)
            for smp_index, sample in enumerate(system.get("samples", [])):
                smp_iid = f"smp_{sys_index}_{smp_index}"
                smp_name = sample.get("name", f"样品{smp_index + 1}")
                smp_match = needle in smp_name.casefold()
                tree.insert(sys_iid, "end", iid=smp_iid, text=smp_name, open=True)
                for prj_index, project in enumerate(sample.get("projects", [])):
                    prj_iid = f"prj_{sys_index}_{smp_index}_{prj_index}"
                    prj_name = project.get("name", f"项目{prj_index + 1}")
                    prj_match = needle in prj_name.casefold()
                    tree.insert(smp_iid, "end", iid=prj_iid, text=prj_name, open=True)
                    for cond_index, condition in enumerate(project.get("conditions", [])):
                        cond_iid = f"cond_{sys_index}_{smp_index}_{prj_index}_{cond_index}"
                        cond_name = condition.get("name", f"条件{cond_index + 1}")
                        cond_match = needle in cond_name.casefold()
                        if sys_match or smp_match or prj_match or cond_match:
                            tree.insert(prj_iid, "end", iid=cond_iid, text=cond_name)

    def _add_tree_node(self, kind: str) -> None:
        workspace = getattr(self, "workspace", None)
        if workspace is None:
            messagebox.showwarning("提示", "请先新建或打开工作区。")
            return
        name = tkinter_simpledialog.askstring("新增节点", "名称：", parent=self.root)
        if not name:
            return
        conditions = workspace.conditions()
        systems = conditions.setdefault("systems", [])
        selection = self.tree_conditions.selection()
        if kind == "system":
            systems.append({"name": name, "samples": []})
        else:
            path = self._selected_tree_path(selection)
            if path is None:
                messagebox.showwarning("提示", f"请先选择对应的上级节点（{kind}）。")
                return
            kind_name, indices = path
            parent = _node_at(conditions, kind_name, indices)
            if parent is None:
                messagebox.showwarning("提示", "上级节点不存在。")
                return
            if kind == "sample":
                parent.setdefault("samples", []).append({"name": name, "projects": []})
            elif kind == "project":
                parent.setdefault("projects", []).append({"name": name, "conditions": []})
            elif kind == "condition":
                parent.setdefault("conditions", []).append({"name": name})
        workspace.save_conditions(conditions)
        self._refresh_conditions_tree()

    def _rename_tree_node(self) -> None:
        workspace = getattr(self, "workspace", None)
        if workspace is None:
            return
        selection = self.tree_conditions.selection()
        path = self._selected_tree_path(selection)
        if path is None:
            messagebox.showwarning("提示", "请先选择一个节点。")
            return
        kind_name, indices = path
        conditions = workspace.conditions()
        node = _node_at(conditions, kind_name, indices)
        if node is None:
            return
        name = tkinter_simpledialog.askstring(
            "重命名",
            "新名称：",
            initialvalue=node.get("name", ""),
            parent=self.root,
        )
        if not name:
            return
        node["name"] = name
        workspace.save_conditions(conditions)
        self._refresh_conditions_tree()

    def _delete_tree_node(self) -> None:
        workspace = getattr(self, "workspace", None)
        if workspace is None:
            return
        selection = self.tree_conditions.selection()
        path = self._selected_tree_path(selection)
        if path is None:
            messagebox.showwarning("提示", "请先选择一个节点。")
            return
        kind_name, indices = path
        if not messagebox.askyesno("确认", "删除后不可恢复（进入回收站前请确认）。确定删除？"):
            return
        conditions = workspace.conditions()
        parent_kind, parent_indices, child_key, child_index = _parent_of_node(kind_name, indices)
        parent = _node_at(conditions, parent_kind, parent_indices)
        if parent is None:
            return
        children = parent.get(child_key, [])
        if 0 <= child_index < len(children):
            del children[child_index]
        workspace.save_conditions(conditions)
        self._refresh_conditions_tree()

    @staticmethod
    def _selected_tree_path(selection) -> tuple[str, list[int]] | None:
        if not selection:
            return None
        parts = selection[0].split("_")
        if parts[0] not in ("sys", "smp", "prj", "cond"):
            return None
        try:
            indices = [int(part) for part in parts[1:]]
        except ValueError:
            return None
        return parts[0], indices

    # ---------------------------------------------------- Results & run logs
    def _open_output_folder(self) -> None:
        workspace = getattr(self, "workspace", None)
        if self.var_outdir.get():
            _open_in_explorer(Path(self.var_outdir.get()))
        elif workspace is not None:
            _open_in_explorer(workspace.root)
        else:
            messagebox.showwarning("提示", "请先选择输出目录或打开工作区。")

    def _record_run(
        self,
        workflow: str,
        source_paths: list[str],
        params: dict,
        outputs: dict[str, list[str]],
    ) -> None:
        workspace = getattr(self, "workspace", None)
        if workspace is None:
            return
        try:
            run = create_run(workspace.root, workflow, source_paths, params)
            update_run_status(run, "completed")
            for subdir, paths in outputs.items():
                for path in paths:
                    record_output(run, subdir, path)
        except Exception as exc:
            logger.warning("run storage failed: %s", exc)
            return
        self._refresh_runs_tree()
        self._show_run_summary(run)

    def _refresh_runs_tree(self) -> None:
        tree = getattr(self, "tree_runs", None)
        if tree is None:
            return
        tree.delete(*tree.get_children())
        workspace = getattr(self, "workspace", None)
        if workspace is None:
            return
        for info in list_runs(workspace.root):
            tree.insert(
                "",
                "end",
                values=(info.timestamp, info.workflow or "-", info.status or "-"),
            )

    def _show_run_summary(self, run) -> None:
        try:
            metadata = run.metadata()
        except Exception:
            metadata = {}
        outputs = metadata.get("outputs", {})
        lines = [
            f"流程: {metadata.get('workflow', '')}",
            f"批次: {metadata.get('timestamp', '')}",
            f"状态: {metadata.get('status', '')}",
            "",
            "源文件:",
        ]
        for source in metadata.get("sources", []):
            lines.append(f"  - {source.get('name', '')}")
        lines.append("")
        lines.append("输出:")
        for subdir, entries in outputs.items():
            for entry in entries:
                lines.append(f"  [{subdir}] {entry.get('name', '')}")
        text = "\n".join(lines)
        self.var_result_summary.set(text)
        summary_text = getattr(self, "summary_text", None)
        if summary_text is not None:
            summary_text.configure(state="normal")
            summary_text.delete("1.0", "end")
            summary_text.insert("1.0", text)
            summary_text.configure(state="disabled")

    # --------------------------------------------------- Kissinger workflow
    def _on_select_kissinger_files(self) -> None:
        paths = filedialog.askopenfilenames(
            title="选择至少 3 组 TPD/DSC TXT",
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")],
        )
        if not paths:
            return
        self._start_kissinger_files(list(paths))

    def _start_kissinger_files(self, paths: list[str]) -> None:
        dialog = KissingerInputDialog(
            self.root,
            paths,
            initial_points=getattr(self, "kissinger_points", None),
        )
        self.root.wait_window(dialog)
        if not dialog.confirmed:
            self.var_status.set("已取消 Kissinger 输入")
            return
        self.kissinger_points = dialog.points
        self.kissinger_files = paths
        self.file_paths = paths
        self.var_file.set(f"{len(paths)} 组 TPD/DSC")
        self._refresh_kissinger_preview()
        self.btn_excel.configure(state="normal")
        self.btn_origin.configure(state="disabled")
        self.var_status.set(f"已录入 {len(paths)} 组 Kissinger 数据")

    def _refresh_kissinger_preview(self) -> None:
        self._set_preview_mode(kissinger=True)
        for item in self.tree.get_children():
            self.tree.delete(item)
        for widget in self.chk_frame.winfo_children():
            widget.destroy()
        self._block_vars.clear()
        points = getattr(self, "kissinger_points", []) or []
        files = getattr(self, "kissinger_files", []) or []
        for index, path in enumerate(files):
            beta, tp = points[index] if index < len(points) else (float("nan"), float("nan"))
            self.tree.insert(
                "",
                "end",
                values=(Path(path).name, f"β={beta:g}", f"Tp={tp:g} ℃"),
            )

    def _do_kissinger_export_request(self, include_origin: bool) -> None:
        del include_origin
        points = getattr(self, "kissinger_points", None)
        if not points or len(points) < 3:
            messagebox.showwarning("提示", "请先选择至少 3 组 TPD/DSC 并填写 β、Tp。")
            return
        if not self.var_outdir.get():
            messagebox.showwarning("提示", "请选择输出目录。")
            return
        output_stem = self.var_output_name.get().strip() or "Kissinger活化能"
        output_name = output_stem if output_stem.lower().endswith(".xlsx") else f"{output_stem}.xlsx"
        output_path = Path(self.var_outdir.get()) / output_name
        self.btn_excel.configure(state="disabled")
        self.btn_origin.configure(state="disabled")
        self.var_status.set("Kissinger 拟合中...")
        Worker(
            self.root,
            task_func=self._do_kissinger_export,
            args=(list(points), output_path),
            callback=lambda path: self._on_kissinger_export_done(path, points),
            error_callback=self._on_kissinger_export_error,
        ).start()

    @staticmethod
    def _do_kissinger_export(points: list[tuple[float, float]], output_path: Path) -> Path:
        fit = fit_kissinger(points)
        return write_kissinger_excel(fit, output_path)

    def _on_kissinger_export_done(self, output_path: Path, points: list[tuple[float, float]]) -> None:
        self.btn_excel.configure(state="normal")
        self.btn_origin.configure(state="disabled")
        self.var_status.set(f"导出完成: {output_path}")
        self._record_run(
            _KISSINGER_CATEGORY,
            list(getattr(self, "kissinger_files", []) or []),
            {"points": [[beta, tp] for beta, tp in points]},
            {"processed": [str(output_path)]},
        )
        messagebox.showinfo("完成", f"Kissinger 活化能导出完成:\n{output_path}")

    def _on_kissinger_export_error(self, tb: str) -> None:
        self.btn_excel.configure(state="normal")
        self.var_status.set("Kissinger 导出失败")
        messagebox.showerror("错误", f"Kissinger 导出失败:\n\n{tb[-500:]}")

    # --------------------------------------------- Isothermal kinetics flow
    def _on_select_isothermal_excel(self) -> None:
        path = filedialog.askopenfilename(
            title="选择等温动力学 Excel（每个工作表一个温度，两列: 时间/容量）",
            filetypes=[("Excel files", "*.xlsx *.xlsm"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            sheet_names = _read_excel_sheet_names(path)
        except Exception as exc:
            messagebox.showerror("错误", f"读取 Excel 失败:\n{exc}")
            return
        dialog = ActivationTemperatureDialog(
            self.root,
            sheet_names,
            initial_temperatures=getattr(self, "isothermal_temperatures", None),
        )
        self.root.wait_window(dialog)
        if not dialog.confirmed:
            self.var_status.set("已取消温度填写")
            return
        self.isothermal_path = path
        self.isothermal_sheet_names = sheet_names
        self.isothermal_temperatures = dialog.temperatures
        self.var_file.set(Path(path).name)
        self._refresh_isothermal_preview()
        self.btn_excel.configure(state="normal")
        self.btn_origin.configure(state="disabled")

    def _refresh_isothermal_preview(self) -> None:
        self._set_preview_mode(activation=True)
        for item in self.tree.get_children():
            self.tree.delete(item)
        for widget in self.chk_frame.winfo_children():
            widget.destroy()
        self._block_vars.clear()
        for idx, sheet_name in enumerate(getattr(self, "isothermal_sheet_names", []) or []):
            temp = (getattr(self, "isothermal_temperatures", {}) or {}).get(sheet_name)
            temp_label = "-" if temp is None else f"{temp:g} ℃"
            self.tree.insert("", "end", values=(sheet_name, temp_label, "待计算"))

    def _do_isothermal_export_request(self, include_origin: bool) -> None:
        del include_origin
        if not getattr(self, "isothermal_path", ""):
            messagebox.showwarning("提示", "请先选择等温动力学 Excel 并填写温度。")
            return
        if not self.var_outdir.get():
            messagebox.showwarning("提示", "请选择输出目录。")
            return
        output_stem = self.var_output_name.get().strip() or "等温动力学"
        output_name = output_stem if output_stem.lower().endswith(".xlsx") else f"{output_stem}.xlsx"
        output_path = Path(self.var_outdir.get()) / output_name
        self.btn_excel.configure(state="disabled")
        self.btn_origin.configure(state="disabled")
        self.var_status.set("JMAK/Arrhenius/Sharp-Jones 计算中...")
        Worker(
            self.root,
            task_func=self._do_isothermal_export,
            args=(self.isothermal_path, dict(self.isothermal_temperatures), output_path),
            callback=self._on_isothermal_export_done,
            error_callback=self._on_isothermal_export_error,
        ).start()

    @staticmethod
    def _do_isothermal_export(
        source_path: str,
        temperatures: dict[str, float],
        output_path: Path,
    ) -> Path:
        from openpyxl import load_workbook

        workbook = load_workbook(source_path)
        results = []
        batches = []
        try:
            for ws in workbook.worksheets:
                if ws.title not in temperatures:
                    raise ValueError(f"缺少温度: {ws.title}")
                times: list[float] = []
                capacities: list[float] = []
                for row in ws.iter_rows(min_row=1, max_col=2, values_only=True):
                    time_value, capacity = row
                    if isinstance(time_value, (int, float)) and isinstance(capacity, (int, float)):
                        times.append(float(time_value))
                        capacities.append(float(capacity))
                if not capacities:
                    raise ValueError(f"工作表 {ws.title} 没有数值数据")
                max_capacity = max(capacities)
                if max_capacity <= 0:
                    raise ValueError(f"工作表 {ws.title} 最大容量必须为正")
                alphas = [capacity / max_capacity for capacity in capacities]
                temperature_c = temperatures[ws.title]
                results.append(
                    fit_jmak(times, alphas, temperature_c=temperature_c)
                )
                batches.append((temperature_c, times, alphas))
        finally:
            workbook.close()
        arrhenius = fit_arrhenius(results)
        sharp_jones = judge_sharp_jones_batch(batches)
        write_kinetics_excel(results, arrhenius, sharp_jones, output_path)
        return output_path

    def _on_isothermal_export_done(self, output_path: Path) -> None:
        self.btn_excel.configure(state="normal")
        self.btn_origin.configure(state="disabled")
        self.var_status.set(f"导出完成: {output_path}")
        self._record_run(
            _ISOTHERMAL_KINETICS_CATEGORY,
            [getattr(self, "isothermal_path", "")],
            {"temperatures": dict(getattr(self, "isothermal_temperatures", {}) or {})},
            {"processed": [str(output_path)]},
        )
        messagebox.showinfo("完成", f"等温动力学导出完成:\n{output_path}")

    def _on_isothermal_export_error(self, tb: str) -> None:
        self.btn_excel.configure(state="normal")
        self.var_status.set("等温动力学导出失败")
        messagebox.showerror("错误", f"等温动力学导出失败:\n\n{tb[-500:]}")

    # ------------------------------------------------------------------ Actions
    def _on_select_file(self) -> None:
        path = filedialog.askopenfilename(
            title="选择 TXT 文件",
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")],
        )
        if not path:
            return
        self._start_parse_files([path])

    def _on_select_files(self) -> None:
        if self.var_category.get() == _KISSINGER_CATEGORY:
            self._on_select_kissinger_files()
            return
        paths = filedialog.askopenfilenames(
            title="选择多个 TXT 文件",
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")],
        )
        if not paths:
            return
        self._start_parse_files(list(paths))

    def _on_select_cycle_folder(self) -> None:
        path = filedialog.askdirectory(title="选择循环性能数据文件夹")
        if not path:
            return
        self._start_cycle_folder_scan(path)

    def _start_cycle_folder_scan(self, path: str) -> None:
        self.cycle_folder_path = path
        self.cycle_scan = None
        self.cycle_state = "SCANNING"
        self.cycle_scan_token = getattr(self, "cycle_scan_token", 0) + 1
        token = self.cycle_scan_token
        self.var_file.set(Path(path).name)
        self.var_status.set("扫描循环数据中...")
        self.btn_excel.configure(state="disabled")
        self.btn_origin.configure(state="disabled")
        self._set_cycle_busy(True)

        encoding = self.var_encoding.get()
        threshold = self.var_threshold.get()
        Worker(
            self.root,
            task_func=scan_cycle_folder,
            args=(path,),
            kwargs={"encoding": encoding, "min_rows": threshold},
            callback=lambda scan: self._on_cycle_scan_done_if_current(scan, token),
            error_callback=lambda tb: self._on_cycle_scan_error_if_current(tb, token),
        ).start()

    def _on_cycle_scan_done_if_current(self, scan: CycleFolderScan, token: int) -> None:
        if token != getattr(self, "cycle_scan_token", 0):
            return
        self._on_cycle_scan_done(scan)

    def _on_cycle_scan_error_if_current(self, tb: str, token: int) -> None:
        if token != getattr(self, "cycle_scan_token", 0):
            return
        self._on_cycle_scan_error(tb)

    def _on_cycle_scan_done(self, scan: CycleFolderScan) -> None:
        self._set_cycle_busy(False)
        self.cycle_scan = scan
        self._refresh_cycle_preview()
        self.btn_origin.configure(state="disabled")

        if scan.naming_errors or scan.conflicts:
            self.cycle_state = "IDLE"
            self.btn_excel.configure(state="disabled")
            problems = [path.name for path in scan.naming_errors]
            for paths in scan.conflicts.values():
                problems.extend(path.name for path in paths)
            details = "、".join(problems)
            self.var_status.set("循环文件命名存在错误")
            messagebox.showerror("错误", f"循环文件命名错误或编号冲突:\n{details}")
            return

        if not scan.sources:
            self.cycle_state = "IDLE"
            self.btn_excel.configure(state="disabled")
            self.var_status.set("没有可用的循环数据")
            messagebox.showwarning("提示", "文件夹中没有可处理的循环数据。")
            return

        self.cycle_state = "READY"
        folder_name = Path(self.cycle_folder_path).name
        self.var_file.set(
            f"{folder_name}: 可用 {len(scan.sources)}，缺失 {len(scan.missing_names)}"
        )
        if hasattr(self, "var_output_name"):
            self.var_output_name.set(f"{folder_name}_循环性能")
        self.var_status.set(
            f"循环数据扫描完成: 可用 {len(scan.sources)}，缺失 {len(scan.missing_names)}"
        )
        self.btn_excel.configure(state="normal")

    def _on_cycle_scan_error(self, tb: str) -> None:
        self._set_cycle_busy(False)
        self.cycle_scan = None
        self.cycle_state = "IDLE"
        self.btn_excel.configure(state="disabled")
        self.btn_origin.configure(state="disabled")
        self.var_status.set("循环数据扫描失败")
        messagebox.showerror("错误", f"循环数据扫描失败:\n\n{tb[-500:]}")

    def _on_select_activation_excel(self) -> None:
        if self.var_category.get() == _ISOTHERMAL_KINETICS_CATEGORY:
            self._on_select_isothermal_excel()
            return
        if self.var_category.get() != _ACTIVATION_ENERGY_CATEGORY:
            self.var_category.set(_ACTIVATION_ENERGY_CATEGORY)
            self._on_category_changed()
        path = filedialog.askopenfilename(
            title="选择放氢活化能 Excel 文件",
            filetypes=[("Excel files", "*.xlsx *.xlsm"), ("All files", "*.*")],
        )
        if not path:
            return
        self._start_activation_workbook(path)

    def _start_activation_workbook(self, path: str) -> None:
        try:
            sheet_names = _read_excel_sheet_names(path)
        except Exception as exc:
            messagebox.showerror("错误", f"读取 Excel 工作表失败:\n\n{exc}")
            return

        dialog = ActivationTemperatureDialog(
            self.root,
            sheet_names,
            initial_temperatures=self.activation_temperatures,
        )
        self.root.wait_window(dialog)
        if not dialog.confirmed:
            self.var_status.set("已取消温度填写")
            return

        self.activation_excel_path = path
        self.activation_sheet_names = sheet_names
        self.activation_temperatures = dialog.temperatures
        self.blocks = []
        self.file_path = path
        self.file_paths = [path]
        self.var_file.set(Path(path).name)
        if hasattr(self, "var_output_name"):
            self.var_output_name.set(f"{Path(path).stem}nihe")
        self._refresh_activation_preview()
        self.var_status.set(f"已读取 Excel: {len(sheet_names)} 个工作表")
        self.btn_excel.configure(state="normal")
        ok, _ = _check_origin()
        if ok:
            self.btn_origin.configure(state="normal")

    def _start_parse_files(self, paths: list[str]) -> None:
        self.activation_excel_path = ""
        self.activation_sheet_names = []
        self.activation_temperatures = {}
        self.file_paths = list(paths)
        self.file_path = paths[0] if paths else ""
        if len(paths) == 1:
            self.var_file.set(Path(paths[0]).name)
        else:
            self.var_file.set(f"已选择 {len(paths)} 个TXT文件")
        if hasattr(self, "var_output_name"):
            self.var_output_name.set(_default_output_stem(self.file_paths))
        self.var_status.set("解析中...")
        self.btn_excel.configure(state="disabled")
        self.btn_origin.configure(state="disabled")

        # Read all Tkinter vars in the main thread before spawning worker
        encoding = self.var_encoding.get()
        threshold = self.var_threshold.get()
        profile = self._current_profile()

        Worker(
            self.root,
            task_func=self._do_parse_many,
            args=(self.file_paths, encoding, threshold, profile),
            callback=self._on_parse_done,
            error_callback=self._on_error,
        ).start()

    def _do_parse(
        self,
        path: str,
        encoding: str,
        threshold: int,
        profile: dict | None = None,
    ) -> list[DataBlock]:
        blocks = parse_txt(path, encoding=encoding, profile=profile)
        blocks = mark_auto_filter(blocks, min_rows=threshold)
        return _annotate_source_blocks(blocks, path)

    def _do_parse_many(
        self,
        paths: list[str],
        encoding: str,
        threshold: int,
        profile: dict | None = None,
    ) -> list[DataBlock]:
        all_blocks: list[DataBlock] = []
        for path in paths:
            blocks = self._do_parse(path, encoding, threshold, profile)
            all_blocks.extend(blocks)
        for index, block in enumerate(all_blocks):
            block.block_index = index
        return all_blocks

    def _on_origin_checked(self, result: tuple[bool, str]) -> None:
        """Callback after background Origin detection completes."""
        ok, err = result
        if ok:
            self.var_origin_status.set("Origin: ✓ 已安装")
            if self.blocks and self.var_category.get() != _CYCLE_PERFORMANCE_CATEGORY:
                self.btn_origin.configure(state="normal")
        elif err:
            self.var_origin_status.set(f"Origin: ✗ {err}")
        else:
            self.var_origin_status.set("Origin: ✗ 未找到")

    def _on_parse_done(self, blocks: list[DataBlock]) -> None:
        self.blocks = blocks
        self._refresh_preview()
        n_total = len(blocks)
        n_auto = sum(1 for b in blocks if b.is_auto_filtered)
        self.var_status.set(f"解析完成: {n_total} 个数据块 (自动标记 {n_auto} 个测试块)")
        self.btn_excel.configure(state="normal")
        # Enable Origin button if Origin is available
        ok, _ = _check_origin()
        if ok:
            self.btn_origin.configure(state="normal")

    def _on_select_outdir(self) -> None:
        path = filedialog.askdirectory(title="选择输出目录")
        if path:
            self.var_outdir.set(path)

    def _on_export_excel(self) -> None:
        self._do_export(include_origin=False)

    def _on_export_origin(self) -> None:
        self._do_export(include_origin=True)

    def _configure_input_buttons(
        self,
        *,
        single_txt: str,
        multiple_txt: str,
        excel: str,
        folder: str,
        pct: str = "disabled",
    ) -> None:
        states = {
            "btn_select_file": single_txt,
            "btn_select_files": multiple_txt,
            "btn_select_excel": excel,
            "btn_select_folder": folder,
            "btn_select_pct": pct,
        }
        for attr_name, state in states.items():
            widget = getattr(self, attr_name, None)
            if widget is not None:
                widget.configure(state=state)

    def _clear_cycle_state(self) -> None:
        self.cycle_scan_token = getattr(self, "cycle_scan_token", 0) + 1
        self.cycle_folder_path = ""
        self.cycle_scan = None
        self.cycle_state = "IDLE"
        activation_path = getattr(self, "activation_excel_path", "")
        file_paths = list(getattr(self, "file_paths", []) or [])
        if hasattr(self, "var_file"):
            if activation_path:
                self.var_file.set(Path(activation_path).name)
            elif len(file_paths) == 1:
                self.var_file.set(Path(file_paths[0]).name)
            elif file_paths:
                self.var_file.set(f"已选择 {len(file_paths)} 个TXT文件")
            else:
                self.var_file.set("")
        if hasattr(self, "var_output_name"):
            self.var_output_name.set(_default_output_stem(file_paths) if file_paths else "")

    def _set_cycle_busy(self, busy: bool) -> None:
        combo = getattr(self, "combo_category", None)
        if combo is not None:
            combo.configure(state="disabled" if busy else "readonly")
        folder_button = getattr(self, "btn_select_folder", None)
        if folder_button is not None:
            folder_button.configure(state="disabled" if busy else "normal")

    def _on_category_changed(self, _event=None) -> None:
        """Switch the range selector between time and TPD temperature cutoff."""
        category = self.var_category.get()
        if category == _ACTIVATION_ENERGY_CATEGORY:
            if getattr(self, "cycle_scan", None) is not None:
                self._clear_cycle_state()
            self.lbl_range.grid_remove()
            self.time_frame.grid_remove()
            self.temperature_frame.grid_remove()
            self._configure_input_buttons(
                single_txt="disabled",
                multiple_txt="disabled",
                excel="normal",
                folder="disabled",
            )
            self._set_preview_mode(activation=True)
            if self.activation_excel_path:
                self._refresh_activation_preview()
                self.btn_excel.configure(state="normal")
                ok, _ = _check_origin()
                self.btn_origin.configure(state="normal" if ok else "disabled")
            else:
                self.btn_excel.configure(state="disabled")
                self.btn_origin.configure(state="disabled")
        elif category == _CYCLE_PERFORMANCE_CATEGORY:
            self.lbl_range.grid_remove()
            self.time_frame.grid_remove()
            self.temperature_frame.grid_remove()
            self._configure_input_buttons(
                single_txt="disabled",
                multiple_txt="disabled",
                excel="disabled",
                folder="normal",
                pct="disabled",
            )
            self._set_preview_mode(cycle=True)
            cycle_scan = getattr(self, "cycle_scan", None)
            self.btn_excel.configure(
                state="normal" if cycle_scan is not None and cycle_scan.sources else "disabled"
            )
            self.btn_origin.configure(state="disabled")
        elif category == _PCT_CATEGORY:
            if getattr(self, "cycle_scan", None) is not None:
                self._clear_cycle_state()
            self.lbl_range.grid_remove()
            self.time_frame.grid_remove()
            self.temperature_frame.grid_remove()
            self._configure_input_buttons(
                single_txt="disabled",
                multiple_txt="disabled",
                excel="disabled",
                folder="disabled",
                pct="normal",
            )
            self._set_preview_mode(pct=True)
            pct_scan = getattr(self, "pct_scan", None)
            self.btn_excel.configure(
                state="normal" if pct_scan is not None and pct_scan.sources else "disabled"
            )
            self.btn_origin.configure(state="disabled")
        elif category == _KISSINGER_CATEGORY:
            if getattr(self, "cycle_scan", None) is not None:
                self._clear_cycle_state()
            self.lbl_range.grid_remove()
            self.time_frame.grid_remove()
            self.temperature_frame.grid_remove()
            self._configure_input_buttons(
                single_txt="disabled",
                multiple_txt="normal",
                excel="disabled",
                folder="disabled",
                pct="disabled",
            )
            self._set_preview_mode(kissinger=True)
            self.btn_origin.configure(state="disabled")
            if getattr(self, "kissinger_points", None):
                self._refresh_kissinger_preview()
                self.btn_excel.configure(state="normal")
            else:
                self.btn_excel.configure(state="disabled")
        elif category == _ISOTHERMAL_KINETICS_CATEGORY:
            if getattr(self, "cycle_scan", None) is not None:
                self._clear_cycle_state()
            self.lbl_range.grid_remove()
            self.time_frame.grid_remove()
            self.temperature_frame.grid_remove()
            self._configure_input_buttons(
                single_txt="disabled",
                multiple_txt="disabled",
                excel="normal",
                folder="disabled",
                pct="disabled",
            )
            self._set_preview_mode(activation=True)
            self.btn_origin.configure(state="disabled")
            if getattr(self, "isothermal_path", ""):
                self._refresh_isothermal_preview()
                self.btn_excel.configure(state="normal")
            else:
                self.btn_excel.configure(state="disabled")
        elif category == _TPD_CATEGORY:
            if getattr(self, "cycle_scan", None) is not None:
                self._clear_cycle_state()
            self.lbl_range.configure(text="截止温度:")
            self.lbl_range.grid()
            self.time_frame.grid_remove()
            self.temperature_frame.grid()
            self._configure_input_buttons(
                single_txt="normal",
                multiple_txt="normal",
                excel="normal",
                folder="disabled",
                pct="disabled",
            )
            self._set_preview_mode(activation=False)
        else:
            if getattr(self, "cycle_scan", None) is not None:
                self._clear_cycle_state()
            self.lbl_range.configure(text="时间范围:")
            self.lbl_range.grid()
            self.temperature_frame.grid_remove()
            self.time_frame.grid()
            self._configure_input_buttons(
                single_txt="normal",
                multiple_txt="normal",
                excel="normal",
                folder="disabled",
                pct="disabled",
            )
            self._set_preview_mode(activation=False)

    def _do_export(self, include_origin: bool) -> None:
        category = self.var_category.get() or None
        if category == _ACTIVATION_ENERGY_CATEGORY:
            self._do_activation_energy_export_request(include_origin)
            return
        if category == _CYCLE_PERFORMANCE_CATEGORY:
            self._do_cycle_export_request(include_origin)
            return
        if category == _PCT_CATEGORY:
            self._do_pct_export_request(include_origin)
            return
        if category == _KISSINGER_CATEGORY:
            self._do_kissinger_export_request(include_origin)
            return
        if category == _ISOTHERMAL_KINETICS_CATEGORY:
            self._do_isothermal_export_request(include_origin)
            return

        if not self.blocks:
            messagebox.showwarning("提示", "没有数据，请先选择文件。")
            return
        if not self.var_outdir.get():
            messagebox.showwarning("提示", "请选择输出目录。")
            return

        # Gather selected blocks
        selected = [
            block for block, var in zip(self.blocks, self._block_vars) if var.get()
        ]
        if not selected:
            messagebox.showwarning("提示", "请至少勾选一个数据块。")
            return

        # Apply time range for absorption/desorption, temperature cutoff for TPD
        minutes = None
        x_axis_to = None
        if category == _TPD_CATEGORY:
            cutoff_label = self.var_temperature_cutoff.get()
            x_axis_to = int(cutoff_label.replace("℃", ""))
        else:
            time_label = self.var_time.get()
            minutes = None if time_label == "全部" else int(time_label.replace("min", ""))
            x_axis_to = minutes

        clipped_blocks = []
        for block in selected:
            metadata = dict(block.metadata)
            if category == _TPD_CATEGORY:
                metadata["_tpd_peak_source_df"] = block.df.copy()
                df = clip_heating_value_range(block.df, x_axis_to, "Reactor_C")
            else:
                if category in _TIME_RANGE_CATEGORIES:
                    metadata["_capacity_preview_source_df"] = block.df.copy()
                    metadata["_capacity_preview_axis_limit"] = x_axis_to
                df = clip_time_range(block.df, minutes)
            clipped = DataBlock(
                metadata=metadata,
                df=df,
                block_index=block.block_index,
                raw_header=block.raw_header,
                warnings=list(block.warnings),
                is_auto_filtered=block.is_auto_filtered,
            )
            clipped_blocks.append(clipped)

        # Output path
        output_stem = ""
        if hasattr(self, "var_output_name"):
            output_stem = self.var_output_name.get().strip()
        if not output_stem:
            output_stem = _default_output_stem(getattr(self, "file_paths", []) or [self.file_path])
        out_name = output_stem if output_stem.lower().endswith(".xlsx") else f"{output_stem}.xlsx"
        out_path = Path(self.var_outdir.get()) / out_name

        mass = self.var_mass.get()
        zero_points = self._collect_zero_points(clipped_blocks, category, mass)
        effective_include_origin = include_origin or category in _BOLTZMANN_FIT_CATEGORIES

        self.var_status.set("写入 Excel...")
        self.btn_excel.configure(state="disabled")
        self.btn_origin.configure(state="disabled")

        Worker(
            self.root,
            task_func=self._do_write_excel,
            args=(clipped_blocks, out_path, category, effective_include_origin, zero_points, mass, x_axis_to),
            callback=lambda _: self._on_export_done(out_path, effective_include_origin),
            error_callback=self._on_error,
        ).start()

    def _collect_cycle_zero_points(
        self,
        sources: list[CycleSource],
        mass: str,
    ) -> tuple[dict[tuple[str, int], float], dict[tuple[str, int], str]] | None:
        def create_dialog(
            source: CycleSource,
            initial_zero_text: str | None,
            initial_mass_text: str | None,
            allow_back: bool,
        ):
            df = source.block.df
            if source.kind == "f":
                return ZeroPointDialog(
                    self.root,
                    df["LP_bar"],
                    df["Time_min"],
                    category_label=f"放氢 - {source.path.name}",
                    pressure_label="LP(bar)",
                    axis_label="时间(min)",
                    mass_value=mass,
                    initial_zero_text=initial_zero_text,
                    initial_mass_text=initial_mass_text,
                    allow_back=allow_back,
                    temp_data=df.get("Temp_C"),
                    reactor_data=df.get("Reactor_C"),
                    capacity_mode="desorption",
                    capacity_label="当前最大放氢量",
                )
            return ZeroPointDialog(
                self.root,
                df["HP_bar"],
                df["Time_min"],
                category_label=f"吸氢 - {source.path.name}",
                pressure_label="HP(bar)",
                axis_label="时间(min)",
                mass_value=mass,
                initial_zero_text=initial_zero_text,
                initial_mass_text=initial_mass_text,
                allow_back=allow_back,
                temp_data=df.get("Temp_C"),
                reactor_data=df.get("Reactor_C"),
                capacity_mode="absorption",
                capacity_label="当前最大吸氢量",
            )

        result = _run_zero_point_sequence(
            self.root,
            list(sources),
            key_for=lambda source: source.key,
            dialog_factory=create_dialog,
            cancel_on_skip=True,
            default_mass=mass,
        )
        if result is None:
            return None
        zero_points, masses = result
        return (
            {key: value for key, value in zero_points.items()},
            {key: value for key, value in masses.items()},
        )

    def _do_cycle_export_request(self, include_origin: bool) -> None:
        del include_origin  # Cycle performance never creates or controls Origin.
        scan = getattr(self, "cycle_scan", None)
        if scan is None or self.cycle_state != "READY" or not scan.sources:
            messagebox.showwarning("提示", "请先选择并扫描循环性能文件夹。")
            return
        if not self.var_outdir.get():
            messagebox.showwarning("提示", "请选择输出目录。")
            return

        self.cycle_state = "ZERO_DIALOGS"
        self._set_cycle_busy(True)
        collected = self._collect_cycle_zero_points(scan.sources, self.var_mass.get())
        if collected is None:
            self.cycle_state = "READY"
            self._set_cycle_busy(False)
            self.var_status.set("已取消循环性能导出")
            self.btn_excel.configure(state="normal")
            self.btn_origin.configure(state="disabled")
            return
        zero_points, masses = collected

        output_stem = self.var_output_name.get().strip()
        if not output_stem:
            output_stem = f"{Path(self.cycle_folder_path).name}_循环性能"
        output_name = output_stem if output_stem.lower().endswith(".xlsx") else f"{output_stem}.xlsx"
        output_path = Path(self.var_outdir.get()) / output_name

        self.cycle_state = "EXPORTING"
        self.var_status.set("计算并写入循环性能 Excel...")
        self.btn_excel.configure(state="disabled")
        self.btn_origin.configure(state="disabled")
        Worker(
            self.root,
            task_func=self._do_cycle_export,
            args=(scan, zero_points, masses, output_path),
            callback=self._on_cycle_export_done,
            error_callback=self._on_cycle_export_error,
        ).start()

    def _do_cycle_export(
        self,
        scan: CycleFolderScan,
        zero_points: dict[tuple[str, int], float],
        masses: dict[tuple[str, int], str],
        output_path: Path,
    ) -> Path:
        processed: list[CycleProcessedData] = process_cycle_sources(
            scan.sources,
            zero_points,
            masses,
        )
        return write_cycle_performance_excel(processed, scan, output_path)

    def _on_cycle_export_done(self, output_path: Path) -> None:
        self.cycle_state = "READY"
        self._set_cycle_busy(False)
        self.btn_excel.configure(state="normal")
        self.btn_origin.configure(state="disabled")
        missing = self.cycle_scan.missing_names if self.cycle_scan else []
        suffix = "" if not missing else f"\n缺失数据: {'、'.join(missing)}"
        message = f"导出完成: {output_path}{suffix}"
        self.var_status.set(f"导出完成: {output_path}")
        self._record_run(
            _CYCLE_PERFORMANCE_CATEGORY,
            [getattr(self, "cycle_folder_path", "")] if getattr(self, "cycle_folder_path", "") else [],
            {"mass_mg": self.var_mass.get()},
            {"processed": [str(output_path)]},
        )
        messagebox.showinfo("完成", message)

    def _on_cycle_export_error(self, tb: str) -> None:
        self.cycle_state = "READY" if self.cycle_scan and self.cycle_scan.sources else "IDLE"
        self._set_cycle_busy(False)
        self.btn_excel.configure(state="normal" if self.cycle_state == "READY" else "disabled")
        self.btn_origin.configure(state="disabled")
        self.var_status.set("循环性能导出失败")
        messagebox.showerror("错误", f"循环性能导出失败:\n\n{tb[-500:]}")

    # ------------------------------------------------------- PCT / Van't Hoff
    def _on_select_pct_folder(self) -> None:
        path = filedialog.askdirectory(title="选择 PCT 数据文件夹")
        if not path:
            return
        self._start_pct_scan(path)

    def _start_pct_scan(self, path: str) -> None:
        self.pct_folder_path = path
        self.pct_scan = None
        self.pct_scan_token = getattr(self, "pct_scan_token", 0) + 1
        token = self.pct_scan_token
        self.var_file.set(Path(path).name)
        self.var_status.set("扫描 PCT 数据中...")
        self.btn_excel.configure(state="disabled")
        self.btn_origin.configure(state="disabled")
        self._set_pct_busy(True)

        encoding = self.var_encoding.get()
        threshold = self.var_threshold.get()
        Worker(
            self.root,
            task_func=scan_pct_folder,
            args=(path,),
            kwargs={"encoding": encoding, "min_rows": threshold},
            callback=lambda scan: self._on_pct_scan_done_if_current(scan, token),
            error_callback=lambda tb: self._on_pct_scan_error_if_current(tb, token),
        ).start()

    def _on_pct_scan_done_if_current(self, scan: PCTScanResult, token: int) -> None:
        if token != getattr(self, "pct_scan_token", 0):
            return
        self._on_pct_scan_done(scan)

    def _on_pct_scan_error_if_current(self, tb: str, token: int) -> None:
        if token != getattr(self, "pct_scan_token", 0):
            return
        self._on_pct_scan_error(tb)

    def _on_pct_scan_done(self, scan: PCTScanResult) -> None:
        self._set_pct_busy(False)
        self.pct_scan = scan
        self._refresh_pct_preview()
        self.btn_origin.configure(state="disabled")

        if scan.naming_errors:
            self.pct_state = "IDLE"
            self.btn_excel.configure(state="disabled")
            details = "、".join(path.name for path in scan.naming_errors)
            self.var_status.set("PCT 文件夹命名存在错误")
            messagebox.showerror("错误", f"PCT 温度子文件夹命名错误:\n{details}")
            return

        if not scan.sources:
            self.pct_state = "IDLE"
            self.btn_excel.configure(state="disabled")
            self.var_status.set("没有可用的 PCT 数据")
            messagebox.showwarning("提示", "文件夹中没有可处理的 PCT 数据。")
            return

        self.pct_state = "READY"
        mass_label = "-" if scan.mass_mg is None else f"{scan.mass_mg:g} mg"
        self.var_file.set(
            f"{Path(self.pct_folder_path).name}: {len(scan.sources)} 组, 质量 {mass_label}"
        )
        self.btn_excel.configure(state="normal")

    def _on_pct_scan_error(self, tb: str) -> None:
        self._set_pct_busy(False)
        self.pct_scan = None
        self.pct_state = "IDLE"
        self.btn_excel.configure(state="disabled")
        self.btn_origin.configure(state="disabled")
        self.var_status.set("PCT 数据扫描失败")
        messagebox.showerror("错误", f"PCT 数据扫描失败:\n\n{tb[-500:]}")

    def _set_pct_busy(self, busy: bool) -> None:
        combo = getattr(self, "combo_category", None)
        if combo is not None:
            combo.configure(state="disabled" if busy else "readonly")
        pct_button = getattr(self, "btn_select_pct", None)
        if pct_button is not None:
            pct_button.configure(state="disabled" if busy else "normal")

    def _clear_pct_state(self) -> None:
        self.pct_scan_token = getattr(self, "pct_scan_token", 0) + 1
        self.pct_folder_path = ""
        self.pct_scan = None
        self.pct_state = "IDLE"

    def _refresh_pct_preview(self) -> None:
        self._set_preview_mode(pct=True)
        for item in self.tree.get_children():
            self.tree.delete(item)
        for widget in self.chk_frame.winfo_children():
            widget.destroy()
        self._block_vars.clear()

        scan = getattr(self, "pct_scan", None)
        if scan is None:
            return
        for source in sorted(scan.sources, key=lambda item: (item.temperature_c, item.direction)):
            mean, half_width = source.suggest_peq()
            peq_text = "-" if not math.isfinite(mean) else f"{mean:.4g} bar"
            values = (
                f"{source.temperature_c:g}℃ {'吸氢' if source.direction == 'REH' else '放氢'}",
                f"{len(source.files)} 个文件",
                f"建议 Peq: {peq_text}",
            )
            self.tree.insert("", "end", values=values)

    def _collect_pct_peq(
        self,
        scan: PCTScanResult,
    ) -> list[PeqRow] | None:
        """Ask the user to confirm/adjust Peq for every temperature/direction."""
        dialog = tk.Toplevel(self.root)
        dialog.title("确认 Peq")
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.geometry("520x400")

        header = ttk.Frame(dialog)
        header.pack(fill="x", padx=8, pady=6)
        mass_text = "-" if scan.mass_mg is None else f"{scan.mass_mg:g} mg"
        ttk.Label(header, text=f"样品质量: {mass_text}（可在导出前修改主界面质量框）").pack(anchor="w")
        ttk.Label(
            header,
            text="请对照 PCT 平台逐项核对平衡压力（软件给出的只是建议）。",
            foreground="gray",
        ).pack(anchor="w")

        body = ttk.Frame(dialog)
        body.pack(fill="both", expand=True, padx=8)
        table = ttk.Treeview(body, columns=("temp", "direction", "peq"), show="headings", height=10)
        table.heading("temp", text="温度(℃)")
        table.heading("direction", text="方向")
        table.heading("peq", text="Peq(bar) 建议值")
        table.column("temp", width=90, anchor="center")
        table.column("direction", width=80, anchor="center")
        table.column("peq", width=160, anchor="center")
        table.pack(side="left", fill="both", expand=True)
        scrollbar = ttk.Scrollbar(body, orient="vertical", command=table.yview)
        table.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")

        suggestions: dict[tuple[str, float], tuple[float, float]] = {}
        for source in sorted(scan.sources, key=lambda item: (item.temperature_c, item.direction)):
            mean, half_width = source.suggest_peq()
            suggestions[(source.direction, source.temperature_c)] = (mean, half_width)
            peq_text = "-" if not math.isfinite(mean) else f"{mean:.6g}"
            label = "吸氢" if source.direction == "REH" else "放氢"
            table.insert(
                "",
                "end",
                values=(f"{source.temperature_c:g}", label, peq_text),
            )

        result: dict[str, float] = {}

        def on_confirm() -> None:
            rows: list[PeqRow] = []
            for item_id in table.get_children():
                values = table.item(item_id, "values")
                temp = float(values[0])
                label = values[1]
                direction = "REH" if label == "吸氢" else "DEH"
                raw = values[2].strip()
                try:
                    peq = float(raw)
                except ValueError:
                    messagebox.showerror("错误", f"Peq 必须是数字: {values[2]}")
                    return
                if not math.isfinite(peq) or peq <= 0:
                    messagebox.showerror("错误", f"Peq 必须大于 0: {values[2]}")
                    return
                mean, half_width = suggestions.get((direction, temp), (float("nan"), 0.0))
                rows.append(
                    PeqRow(
                        temperature_c=temp,
                        direction=direction,
                        peq_bar=peq,
                        half_width_bar=half_width if math.isfinite(half_width) else 0.0,
                    )
                )
            result["rows"] = rows
            dialog.destroy()

        def on_cancel() -> None:
            dialog.destroy()

        buttons = ttk.Frame(dialog)
        buttons.pack(fill="x", padx=8, pady=8)
        ttk.Button(buttons, text="确认 Peq", command=on_confirm).pack(side="left")
        ttk.Button(buttons, text="取消", command=on_cancel).pack(side="left", padx=4)
        dialog.bind("<Return>", lambda _event: on_confirm())
        dialog.bind("<Escape>", lambda _event: on_cancel())

        self.root.wait_window(dialog)
        rows = result.get("rows")
        return rows if rows else None

    def _do_pct_export_request(self, include_origin: bool) -> None:
        del include_origin  # PCT workflow only writes Excel; no Origin subprocess.
        scan = getattr(self, "pct_scan", None)
        if scan is None or self.pct_state != "READY" or not scan.sources:
            messagebox.showwarning("提示", "请先选择并扫描 PCT 数据文件夹。")
            return
        if not self.var_outdir.get():
            messagebox.showwarning("提示", "请选择输出目录。")
            return

        self.pct_state = "PEQ_DIALOGS"
        self._set_pct_busy(True)
        peq_rows = self._collect_pct_peq(scan)
        if peq_rows is None:
            self.pct_state = "READY"
            self._set_pct_busy(False)
            self.btn_excel.configure(state="normal")
            self.btn_origin.configure(state="disabled")
            self.var_status.set("已取消 PCT 导出")
            return

        output_stem = self.var_output_name.get().strip()
        if not output_stem:
            output_stem = f"{Path(self.pct_folder_path).name}_PCT"
        output_name = output_stem if output_stem.lower().endswith(".xlsx") else f"{output_stem}.xlsx"
        output_path = Path(self.var_outdir.get()) / output_name
        try:
            mass = float(self.var_mass.get())
        except ValueError:
            mass = scan.mass_mg if scan.mass_mg is not None else 0.0

        self.pct_state = "EXPORTING"
        self.var_status.set("计算并写入 PCT / Van't Hoff Excel...")
        self.btn_excel.configure(state="disabled")
        self.btn_origin.configure(state="disabled")
        Worker(
            self.root,
            task_func=self._do_pct_export,
            args=(scan, peq_rows, output_path, mass),
            callback=self._on_pct_export_done,
            error_callback=self._on_pct_export_error,
        ).start()

    def _do_pct_export(
        self,
        scan: PCTScanResult,
        peq_rows: list[PeqRow],
        output_path: Path,
        mass: float,
    ) -> Path:
        result = run_pct_vanthoff(scan, peq_rows, output_path, mass_mg=mass)
        return result.output_path

    def _on_pct_export_done(self, output_path: Path) -> None:
        self.pct_state = "READY"
        self._set_pct_busy(False)
        self.btn_excel.configure(state="normal")
        self.btn_origin.configure(state="disabled")
        message = f"导出完成: {output_path}"
        self.var_status.set(message)
        self._record_run(
            _PCT_CATEGORY,
            [getattr(self, "pct_folder_path", "")] if getattr(self, "pct_folder_path", "") else [],
            {"mass_mg": self.var_mass.get()},
            {"processed": [str(output_path)]},
        )
        messagebox.showinfo("完成", message)

    def _on_pct_export_error(self, tb: str) -> None:
        self.pct_state = "READY" if self.pct_scan and self.pct_scan.sources else "IDLE"
        self._set_pct_busy(False)
        self.btn_excel.configure(state="normal" if self.pct_state == "READY" else "disabled")
        self.btn_origin.configure(state="disabled")
        self.var_status.set("PCT 导出失败")
        messagebox.showerror("错误", f"PCT 导出失败:\n\n{tb[-500:]}")

    def _do_activation_energy_export_request(self, include_origin: bool) -> None:
        if not self.activation_excel_path:
            messagebox.showwarning("提示", "请先选择放氢活化能 Excel 文件。")
            return

        try:
            sheet_names = _read_excel_sheet_names(self.activation_excel_path)
        except Exception as exc:
            messagebox.showerror("错误", f"读取 Excel 工作表失败:\n\n{exc}")
            return

        if (
            not self.activation_temperatures
            or set(self.activation_temperatures) != set(sheet_names)
        ):
            dialog = ActivationTemperatureDialog(
                self.root,
                sheet_names,
                initial_temperatures=self.activation_temperatures,
            )
            self.root.wait_window(dialog)
            if not dialog.confirmed:
                self.var_status.set("已取消温度填写")
                return
            self.activation_sheet_names = sheet_names
            self.activation_temperatures = dialog.temperatures
            self._refresh_activation_preview()

        temperatures = dict(self.activation_temperatures)
        source_path = self.activation_excel_path
        self.var_status.set("计算放氢活化能...")
        self.btn_excel.configure(state="disabled")
        self.btn_origin.configure(state="disabled")

        Worker(
            self.root,
            task_func=self._do_activation_energy_export,
            args=(source_path, temperatures, include_origin),
            callback=lambda result: self._on_export_done(result.output_path, include_origin),
            error_callback=self._on_error,
        ).start()

    def _do_activation_energy_export(
        self,
        source_path: str,
        temperatures: dict[str, float],
        include_origin: bool,
    ) -> ActivationEnergyResult:
        result = process_activation_energy_workbook(source_path, temperatures)
        if include_origin:
            plotter = OriginPlotter()
            try:
                if plotter.available:
                    plotter.create_activation_energy_graph(
                        result.sheet_results,
                        title=f"{Path(source_path).stem} - 放氢活化能",
                        output_path=result.output_path.with_suffix(""),
                    )
                else:
                    logger.warning("Origin not available for activation-energy export: %s", plotter.error_msg)
            finally:
                plotter.close()
        return result

    def _collect_zero_points(
        self,
        blocks: list[DataBlock],
        category: str | None,
        mass: str,
    ) -> dict[Hashable, float] | None:
        if category not in {_ABSORPTION_CATEGORY, *_DESORPTION_LIKE_CATEGORIES}:
            return None

        representatives: list[DataBlock] = []
        seen: set[Hashable] = set()
        for block in blocks:
            key = _source_group_key(block)
            if key in seen:
                continue
            seen.add(key)
            representatives.append(block)

        def create_dialog(
            block: DataBlock,
            initial_zero_text: str | None,
            initial_mass_text: str | None,
            allow_back: bool,
        ):
            label = _source_group_label(block)
            preview_df = block.metadata.get("_capacity_preview_source_df")
            if not isinstance(preview_df, pd.DataFrame):
                preview_df = block.df
            preview_axis_limit = block.metadata.get("_capacity_preview_axis_limit")
            if category == _ABSORPTION_CATEGORY:
                return ZeroPointDialog(
                    self.root,
                    block.df["HP_bar"],
                    block.df["Time_min"],
                    category_label=f"吸氢 - {label}",
                    pressure_label="HP(bar)",
                    axis_label="时间(min)",
                    mass_value=mass,
                    initial_zero_text=initial_zero_text,
                    initial_mass_text=initial_mass_text,
                    allow_back=allow_back,
                    temp_data=block.df.get("Temp_C"),
                    reactor_data=block.df.get("Reactor_C"),
                    capacity_mode="absorption",
                    capacity_pressure_data=preview_df.get("HP_bar"),
                    capacity_temp_data=preview_df.get("Temp_C"),
                    capacity_reactor_data=preview_df.get("Reactor_C"),
                    capacity_axis_data=preview_df.get("Time_min"),
                    capacity_axis_limit=preview_axis_limit,
                    capacity_axis_mode="relative_first",
                    capacity_label="当前最大吸氢量",
                )
            if category == _TPD_CATEGORY:
                return ZeroPointDialog(
                    self.root,
                    block.df["LP_bar"],
                    block.df["Reactor_C"],
                    category_label=f"TPD - {label}",
                    pressure_label="LP(bar)",
                    axis_label="反应器温度(℃)",
                    mass_value=mass,
                    initial_zero_text=initial_zero_text,
                    initial_mass_text=initial_mass_text,
                    allow_back=allow_back,
                    temp_data=block.df.get("Temp_C"),
                    reactor_data=block.df.get("Reactor_C"),
                    capacity_mode="tpd",
                    capacity_label="当前最大放氢量",
                )
            return ZeroPointDialog(
                self.root,
                block.df["LP_bar"],
                block.df["Time_min"],
                category_label=f"放氢 - {label}",
                pressure_label="LP(bar)",
                axis_label="时间(min)",
                mass_value=mass,
                initial_zero_text=initial_zero_text,
                initial_mass_text=initial_mass_text,
                allow_back=allow_back,
                temp_data=block.df.get("Temp_C"),
                reactor_data=block.df.get("Reactor_C"),
                capacity_mode="desorption",
                capacity_pressure_data=preview_df.get("LP_bar"),
                capacity_temp_data=preview_df.get("Temp_C"),
                capacity_reactor_data=preview_df.get("Reactor_C"),
                capacity_axis_data=preview_df.get("Time_min"),
                capacity_axis_limit=preview_axis_limit,
                capacity_axis_mode="relative_zero",
                capacity_label="当前最大放氢量",
            )

        result = _run_zero_point_sequence(
            self.root,
            representatives,
            key_for=_source_group_key,
            dialog_factory=create_dialog,
            cancel_on_skip=False,
            default_mass=mass,
        )
        if result is None:
            return {}
        zero_points, source_masses = result

        for block in blocks:
            key = _source_group_key(block)
            block.metadata.pop("_export_mass_mg", None)
            if key in source_masses:
                block.metadata["_export_mass_mg"] = source_masses[key]
        return zero_points

    def _do_write_excel(
        self, blocks: list[DataBlock], out_path: Path, category: str | None,
        include_origin: bool, zero_point: float | dict[Hashable, float] | None = None, mass: str = "140",
        graph_x_axis_to: float | None = None,
    ) -> None:
        blocks = self._prepare_export_blocks(blocks, category, zero_point)
        params = device_formula_params(mass)
        write_to_excel(blocks, out_path, category=category, formula_engine=self.engine, params=params)
        should_create_origin = include_origin or category in _BOLTZMANN_FIT_CATEGORIES
        if should_create_origin:
            self._last_fitted_x_values = {}
            fit_tables, fitted_y_values = self._do_origin_plot(
                blocks,
                out_path,
                category,
                params=params,
                x_axis_to=graph_x_axis_to,
            )
            if fit_tables or fitted_y_values:
                append_kwargs = {"fitted_y_header": _fitted_y_header(category)}
                fitted_x_values = getattr(self, "_last_fitted_x_values", {}) or {}
                if fitted_x_values:
                    append_kwargs["fitted_x_values"] = fitted_x_values
                append_fit_parameters_to_excel(
                    blocks,
                    out_path,
                    fit_tables,
                    fitted_y_values,
                    **append_kwargs,
                )

    def _prepare_export_blocks(
        self,
        blocks: list[DataBlock],
        category: str | None,
        zero_point: float | dict[Hashable, float] | None = None,
    ) -> list[DataBlock]:
        """Apply preprocessing shared by Excel and Origin export."""
        if zero_point is None or (isinstance(zero_point, dict) and not zero_point):
            return blocks

        def point_for(block: DataBlock) -> float | None:
            if isinstance(zero_point, dict):
                return zero_point.get(_source_group_key(block))
            return zero_point

        if category == _ABSORPTION_CATEGORY:
            return [
                DataBlock(
                    metadata=dict(b.metadata),
                    df=(
                        apply_absorption_zero_point(b.df, zp, "HP_bar")
                        if (zp := point_for(b)) is not None
                        else b.df
                    ),
                    block_index=b.block_index,
                    raw_header=b.raw_header,
                    warnings=list(b.warnings),
                    is_auto_filtered=b.is_auto_filtered,
                )
                for b in blocks
            ]
        if category not in _DESORPTION_LIKE_CATEGORIES:
            return blocks

        prepared_blocks: list[DataBlock] = []
        for block in blocks:
            zero_value = point_for(block)
            metadata = dict(block.metadata)
            if zero_value is None:
                df = block.df
            else:
                df = apply_zero_point(block.df, zero_value, "LP_bar")
                if category == _TPD_CATEGORY and isinstance(metadata.get("_tpd_peak_source_df"), pd.DataFrame):
                    metadata["_tpd_peak_source_df"] = apply_zero_point(
                        metadata["_tpd_peak_source_df"],
                        zero_value,
                        "LP_bar",
                    )

            prepared_blocks.append(
                DataBlock(
                    metadata=metadata,
                    df=df,
                    block_index=block.block_index,
                    raw_header=block.raw_header,
                    warnings=list(block.warnings),
                    is_auto_filtered=block.is_auto_filtered,
                )
            )
        return prepared_blocks

    def _do_origin_plot(
        self,
        blocks: list[DataBlock],
        excel_path: Path,
        category: str | None,
        params: dict | None = None,
        plotter: OriginPlotter | None = None,
        x_axis_to: float | None = None,
    ) -> tuple[dict[Hashable, list[tuple[str, str]]], dict[Hashable, list[float]]]:
        """Create Origin graphs for each block. Logs errors but does not raise."""
        owns_plotter = plotter is None
        if plotter is None:
            plotter = OriginPlotter()
        if not plotter.available:
            logger.warning("Origin not available: %s", plotter.error_msg)
            self._last_fitted_x_values = {}
            return {}, {}

        fit_tables: dict[Hashable, list[tuple[str, str]]] = {}
        fitted_y_values: dict[Hashable, list[float]] = {}
        fitted_x_values: dict[Hashable, list[float]] = {}
        try:
            cat_def = PLOT_CATEGORIES.get(category or "", {})
            x_col = cat_def.get("x", "Time_min")
            y_cols = cat_def.get("y", ["LP_bar", "HP_bar"])

            out_dir = excel_path.parent
            curves: list[OriginCurve] = []
            curve_blocks: list[DataBlock] = []
            single_curve_payloads = []
            fit_value_shapes: dict[Hashable, tuple[int, int]] = {}
            for block in blocks:
                # Apply formulas to get calculated columns
                df = block.df
                reference_df = None
                if category and self.engine:
                    result = self.engine.apply(df, category, params=_params_for_block(params, block))
                    df = result.df
                    peak_source_df = block.metadata.get("_tpd_peak_source_df")
                    if category == _TPD_CATEGORY and isinstance(peak_source_df, pd.DataFrame):
                        reference_result = self.engine.apply(
                            peak_source_df,
                            category,
                            params=_params_for_block(params, block),
                        )
                        reference_df = reference_result.df
                if category == _TPD_CATEGORY and y_cols:
                    df = _flatten_tpd_capacity_after_peak(
                        df,
                        x_col=x_col,
                        y_col=y_cols[0],
                        x_axis_to=x_axis_to,
                        reference_df=reference_df,
                    )
                # Filter to only x + y columns and rename for Origin display
                plot_cols = [x_col] + [c for c in y_cols if c in df.columns]
                df_plot = df[plot_cols].copy()
                # Rename columns for Origin display
                origin_names = {
                    "Time_min": "Time (min)",
                    "Reactor_C": "反应器温度 (℃)",
                    "H2_total_wt": _origin_y_axis_title(category),
                }
                if category == _TPD_CATEGORY:
                    origin_names["Reactor_C"] = _TPD_X_AXIS_TITLE
                df_plot.rename(columns=origin_names, inplace=True)
                x_display = origin_names.get(x_col, x_col)
                y_display = [origin_names.get(c, c) for c in y_cols if c in df.columns]
                if not y_display:
                    continue
                source_row_count = len(df_plot)
                if category == _TPD_CATEGORY:
                    leading_fit_zero_count = _tpd_zero_pad_count(df_plot, x_display)
                    leading_fit_source_count = _tpd_leading_source_count(df_plot, x_display, y_display[0])
                    leading_fit_source_offset = leading_fit_zero_count
                    df_plot = _pad_tpd_origin_data(df_plot, x_display, y_display)
                else:
                    leading_fit_zero_count = 0
                    leading_fit_source_count = 0
                    leading_fit_source_offset = 0

                sample = block.metadata.get("sample_name") or f"block{block.block_index}"
                label = block.metadata.get("_source_stem") or sample
                result_key = _fit_result_key(block)
                fit_value_shapes[result_key] = (leading_fit_zero_count, source_row_count)
                curves.append(
                    OriginCurve(
                        data=df_plot,
                        x_col=x_display,
                        y_col=y_display[0],
                        label=str(label),
                        block_index=block.block_index,
                        fit_key=result_key,
                        leading_fit_zero_count=leading_fit_zero_count,
                        leading_fit_source_count=leading_fit_source_count,
                        leading_fit_source_offset=leading_fit_source_offset,
                    )
                )
                curve_blocks.append(block)
                single_curve_payloads.append(
                    (
                        block,
                        df_plot,
                        x_display,
                        y_display,
                        sample,
                        str(label),
                        leading_fit_zero_count,
                        leading_fit_source_count,
                        leading_fit_source_offset,
                        source_row_count,
                    )
                )

            if len(curves) > 1:
                result = plotter.create_multi_curve_graph(
                    curves=curves,
                    title=f"{Path(excel_path).stem} - {category or 'raw'}",
                    output_path=out_dir / Path(excel_path).stem,
                    x_axis_title=curves[0].x_col,
                    y_axis_title=curves[0].y_col,
                    x_axis_to=x_axis_to,
                    x_axis_from=_TPD_X_AXIS_FROM if category == _TPD_CATEGORY else None,
                    x_axis_major_step=_TPD_X_MAJOR_STEP if category == _TPD_CATEGORY else None,
                    apply_boltzmann_fit=category in _BOLTZMANN_FIT_CATEGORIES,
                    reverse_y_axis=category in _DESORPTION_LIKE_CATEGORIES,
                    show_legend=category in _BOLTZMANN_FIT_CATEGORIES,
                    extend_fit_to_x_axis=category in _TIME_RANGE_CATEGORIES,
                )
                if result:
                    fit_tables.update(getattr(result, "curve_fit_parameters", {}) or {})
                    fitted_x_values.update(getattr(result, "curve_fitted_x_values", {}) or {})
                    curve_values = getattr(result, "curve_fitted_y_values", {}) or {}
                    for result_key, values in curve_values.items():
                        if category == _TPD_CATEGORY:
                            pad_count, row_count = fit_value_shapes.get(result_key, (0, len(values)))
                            fitted_y_values[result_key] = _trim_fitted_y_for_excel(
                                values,
                                pad_count,
                                row_count,
                            )
                        else:
                            fitted_y_values[result_key] = values
                self._last_fitted_x_values = fitted_x_values
                return fit_tables, fitted_y_values

            for (
                block,
                df_plot,
                x_display,
                y_display,
                sample,
                label,
                leading_fit_zero_count,
                leading_fit_source_count,
                leading_fit_source_offset,
                source_row_count,
            ) in single_curve_payloads:
                proj_name = f"{sample}_B{block.block_index}"
                proj_path = out_dir / proj_name
                result = plotter.create_graph(
                    data=df_plot,
                    x_col=x_display,
                    y_cols=y_display,
                    title=f"{sample} - {category or 'raw'}",
                    output_path=proj_path,
                    fmt="png",
                    x_axis_title=x_display,
                    y_axis_title=y_display[0] if y_display else "",
                    x_axis_to=x_axis_to,
                    x_axis_from=_TPD_X_AXIS_FROM if category == _TPD_CATEGORY else None,
                    x_axis_major_step=_TPD_X_MAJOR_STEP if category == _TPD_CATEGORY else None,
                    apply_boltzmann_fit=category in _BOLTZMANN_FIT_CATEGORIES,
                    reverse_y_axis=category in _DESORPTION_LIKE_CATEGORIES,
                    leading_fit_zero_count=leading_fit_zero_count,
                    leading_fit_source_count=leading_fit_source_count,
                    leading_fit_source_offset=leading_fit_source_offset,
                    show_legend=category in _BOLTZMANN_FIT_CATEGORIES,
                    legend_labels=[label],
                    extend_fit_to_x_axis=category in _TIME_RANGE_CATEGORIES,
                )
                if result and getattr(result, "fit_parameters", None):
                    fit_tables[_fit_result_key(block)] = result.fit_parameters
                if result and getattr(result, "fitted_y_values", None):
                    result_key = _fit_result_key(block)
                    result_x_values = getattr(result, "fitted_x_values", None)
                    if result_x_values:
                        fitted_x_values[result_key] = result_x_values
                    if category == _TPD_CATEGORY:
                        fitted_y_values[result_key] = _trim_fitted_y_for_excel(
                            result.fitted_y_values,
                            leading_fit_zero_count,
                            source_row_count,
                        )
                    else:
                        fitted_y_values[result_key] = result.fitted_y_values
            self._last_fitted_x_values = fitted_x_values
            return fit_tables, fitted_y_values
        finally:
            if owns_plotter:
                plotter.close()

    def _on_export_done(self, out_path: Path, included_origin: bool) -> None:
        self.btn_excel.configure(state="normal")
        if self.var_category.get() == _CYCLE_PERFORMANCE_CATEGORY:
            self.btn_origin.configure(state="disabled")
        else:
            ok, _ = _check_origin()
            if ok:
                self.btn_origin.configure(state="normal")
        msg = f"导出完成: {out_path}"
        self.var_status.set(msg)
        category = self.var_category.get()
        self._record_run(
            category or "数据处理",
            list(getattr(self, "file_paths", []) or []),
            {"mass_mg": self.var_mass.get(), "time_range": self.var_time.get()},
            {"processed": [str(out_path)]},
        )
        messagebox.showinfo("完成", msg)

    def _on_error(self, tb: str) -> None:
        self.btn_excel.configure(state="normal")
        if self.var_category.get() == _CYCLE_PERFORMANCE_CATEGORY:
            self.btn_origin.configure(state="disabled")
        else:
            ok, _ = _check_origin()
            if ok:
                self.btn_origin.configure(state="normal")
        self.var_status.set("出错，请查看日志")
        messagebox.showerror("错误", f"操作失败:\n\n{tb[-500:]}")

    def _on_show_log(self) -> None:
        from worker import _LOG_FILE
        if not _LOG_FILE.exists():
            messagebox.showinfo("日志", "日志文件尚不存在。")
            return
        win = tk.Toplevel(self.root)
        win.title("日志")
        win.geometry("700x400")
        txt = scrolledtext.ScrolledText(win, wrap="word", font=("Consolas", 9))
        txt.pack(fill="both", expand=True)
        content = _LOG_FILE.read_text(encoding="utf-8", errors="replace")
        txt.insert("1.0", content)
        txt.see("end")

    # ------------------------------------------------------------------ Preview
    def _set_preview_mode(
        self,
        activation: bool = False,
        cycle: bool = False,
        pct: bool = False,
        kissinger: bool = False,
    ) -> None:
        if activation:
            self.tree.heading("rows", text="工作表")
            self.tree.heading("time_range", text="温度")
            self.tree.heading("status", text="状态")
            self.tree.column("rows", width=220, anchor="w")
            self.tree.column("time_range", width=100, anchor="center")
            self.tree.column("status", width=120, anchor="center")
        elif cycle:
            self.tree.heading("rows", text="文件")
            self.tree.heading("time_range", text="循环")
            self.tree.heading("status", text="状态")
            self.tree.column("rows", width=260, anchor="w")
            self.tree.column("time_range", width=100, anchor="center")
            self.tree.column("status", width=220, anchor="w")
        elif pct:
            self.tree.heading("rows", text="温度/方向")
            self.tree.heading("time_range", text="文件")
            self.tree.heading("status", text="状态")
            self.tree.column("rows", width=160, anchor="w")
            self.tree.column("time_range", width=90, anchor="center")
            self.tree.column("status", width=220, anchor="w")
        elif kissinger:
            self.tree.heading("rows", text="文件")
            self.tree.heading("time_range", text="β")
            self.tree.heading("status", text="Tp")
            self.tree.column("rows", width=220, anchor="w")
            self.tree.column("time_range", width=90, anchor="center")
            self.tree.column("status", width=110, anchor="center")
        else:
            self.tree.heading("rows", text="行数")
            self.tree.heading("time_range", text="时间范围")
            self.tree.heading("status", text="状态")
            self.tree.column("rows", width=60, anchor="center")
            self.tree.column("time_range", width=160, anchor="center")
            self.tree.column("status", width=100, anchor="center")

    def _refresh_activation_preview(self) -> None:
        self._set_preview_mode(activation=True)
        for item in self.tree.get_children():
            self.tree.delete(item)
        for w in self.chk_frame.winfo_children():
            w.destroy()
        self._block_vars.clear()

        for idx, sheet_name in enumerate(self.activation_sheet_names):
            temp = self.activation_temperatures.get(sheet_name)
            temp_label = "-" if temp is None else f"{temp:g} ℃"
            self.tree.insert("", "end", iid=f"activation-{idx}", values=(sheet_name, temp_label, "待导出"))

    def _refresh_cycle_preview(self) -> None:
        self._set_preview_mode(cycle=True)
        for item in self.tree.get_children():
            self.tree.delete(item)
        for widget in self.chk_frame.winfo_children():
            widget.destroy()
        self._block_vars.clear()

        scan = self.cycle_scan
        if scan is None:
            return
        row_index = 0
        for source in scan.sources:
            kind_label = "放氢" if source.kind == "f" else "吸氢"
            values = (
                source.path.name,
                f"第{source.cycle_number}次 {kind_label}",
                f"可用，{len(source.block.df)} 行",
            )
            self.tree.insert("", "end", iid=f"cycle-{row_index}", values=values)
            row_index += 1
        for key in sorted(scan.unavailable_reasons, key=lambda item: (item[1], item[0])):
            kind, cycle_number = key
            values = (
                f"{kind}{cycle_number}.txt",
                f"第{cycle_number}次 {'放氢' if kind == 'f' else '吸氢'}",
                f"缺失: {scan.unavailable_reasons[key]}",
            )
            self.tree.insert("", "end", iid=f"cycle-{row_index}", values=values)
            row_index += 1

    def _refresh_preview(self) -> None:
        self._set_preview_mode(activation=False)
        # Clear tree
        for item in self.tree.get_children():
            self.tree.delete(item)
        # Clear checkboxes
        for w in self.chk_frame.winfo_children():
            w.destroy()
        self._block_vars.clear()

        for i, block in enumerate(self.blocks):
            n_rows = len(block.df)
            if n_rows > 0:
                t_min = block.df["Time_min"].min()
                t_max = block.df["Time_min"].max()
                time_str = f"{t_min:.1f} ~ {t_max:.1f} min"
            else:
                time_str = "-"
            status = "⚠ 测试块" if block.is_auto_filtered else "✓"
            sample = block.metadata.get("sample_name") or "?"
            self.tree.insert("", "end", iid=str(i), values=(f"{sample} ({n_rows}行)", time_str, status))

            # Checkbox
            var = tk.BooleanVar(value=not block.is_auto_filtered)
            self._block_vars.append(var)
            cb = ttk.Checkbutton(
                self.chk_frame,
                text=f"块{i}: {sample} ({n_rows}行) {'⚠测试块' if block.is_auto_filtered else ''}",
                variable=var,
            )
            cb.pack(anchor="w")

    def _update_origin_status(self) -> None:
        """Update Origin status label (called from background thread callback)."""
        pass  # Now handled by _on_origin_checked


def main() -> None:
    root = tk.Tk()
    HydrogenApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
