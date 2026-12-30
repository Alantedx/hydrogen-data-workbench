"""Origin COM automation for creating graphs.

Requires: pywin32, Origin 2021+ installed.
Origin must be running for COM to work — this module launches it if needed.
All Origin operations use Execute() with Origin C commands.
"""

from __future__ import annotations

from collections.abc import Hashable
from dataclasses import dataclass, field
import logging
import math
import random
import subprocess
import time
import os
try:
    import winreg
except ImportError:
    winreg = None
from pathlib import Path

import pandas as pd

from config import ORIGIN_MIN_VERSION, PLOT_CATEGORIES

logger = logging.getLogger("hydrogen_exe")

_LAUNCH_WAIT = 15  # seconds to wait for Origin to start
_ORIGIN_PAGE_WORKBOOK = 2
_ORIGIN_PAGE_GRAPH = 3
_ORIGIN_COL_Y = 0
_ORIGIN_COL_X = 3
_ORIGIN_PLOT_LINE_SYMBOL = 202
_ORIGIN_CURVE_LINE_WIDTH = 2
_ORIGIN_CURVE_LINE_WIDTH_SET_VALUE = _ORIGIN_CURVE_LINE_WIDTH * 500
_ORIGIN_SYMBOL_SKIP_POINTS = 10
_ORIGIN_DEFAULT_SYMBOLS = [1, 3, 4, 2]  # square, up triangle, down triangle, circle
_ORIGIN_EXTRA_SYMBOLS = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
_ORIGIN_DEFAULT_COLORS = [2, 7, 4, 3]  # red, yellow, blue, green
_ORIGIN_EXTRA_COLORS = [2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]
_ORIGIN_X_AXIS_FROM = -5
_ORIGIN_Y_AXIS_FROM = -0.5
_ORIGIN_Y_AXIS_PADDING = 0.7
_ORIGIN_SHORT_X_MAJOR_STEP = 10
_ORIGIN_LONG_X_MAJOR_STEP = 20
_ORIGIN_X_MAJOR_STEP_SWITCH = 60
_ORIGIN_Y_MAJOR_STEP = 1
_ORIGIN_AXIS_LINE_WIDTH = 3
_ORIGIN_AXIS_TITLE_FONT = "Times New Roman"
_ORIGIN_AXIS_TITLE_SIZE = 22
_ORIGIN_BOLTZMANN_FIT_TREE = "HYD_BOLTZ"
_ORIGIN_BOLTZMANN_EQUATION = "y = A2 + (A1-A2)/(1 + exp((x-x0)/dx))"


FitParameterTable = list[tuple[str, str]]


@dataclass
class OriginGraphResult:
    path: Path
    png_path: Path | None = None
    fit_parameters: FitParameterTable = field(default_factory=list)
    fitted_x_values: list[float] = field(default_factory=list)
    fitted_y_values: list[float] = field(default_factory=list)
    curve_fit_parameters: dict[Hashable, FitParameterTable] = field(default_factory=dict)
    curve_fitted_x_values: dict[Hashable, list[float]] = field(default_factory=dict)
    curve_fitted_y_values: dict[Hashable, list[float]] = field(default_factory=dict)


@dataclass
class OriginCurve:
    data: pd.DataFrame
    x_col: str
    y_col: str
    label: str
    block_index: int | None = None
    fit_key: Hashable | None = None
    leading_fit_zero_count: int = 0
    leading_fit_source_count: int = 0
    leading_fit_source_offset: int = 0


def _find_origin_exe() -> str | None:
    """Auto-detect Origin installation from registry, then filesystem fallback."""
    if winreg is None:
        return None
    # 1. Try registry
    for subkey in [
        r"SOFTWARE\OriginLab\Origin",
        r"SOFTWARE\WOW6432Node\OriginLab\Origin",
    ]:
        for version in ["2023", "2022", "2021"]:
            try:
                key = winreg.OpenKey(
                    winreg.HKEY_LOCAL_MACHINE,
                    f"{subkey}\\{version}",
                )
                install_path, _ = winreg.QueryValueEx(key, "InstallDir")
                winreg.CloseKey(key)
                exe = Path(install_path) / "Origin64.exe"
                if exe.exists():
                    return str(exe)
            except (FileNotFoundError, OSError):
                continue

    # 2. Filesystem fallback: common install paths
    for key in ("ProgramFiles", "ProgramFiles(x86)"):
        if not os.environ.get(key):
            continue
        prefix = Path(os.environ[key]) / "OriginLab"
        for version in ["2023", "2022", "2021"]:
            exe = prefix / f"Origin{version}" / "Origin64.exe"
            if exe.exists():
                return str(exe)

    # 3. Environment variable
    env_path = os.environ.get("ORIGIN_EXE")
    if env_path and Path(env_path).exists():
        return env_path

    return None


class OriginPlotter:
    """Manage Origin connection and create graphs via COM Execute()."""

    available: bool = False
    error_msg: str = ""
    _app = None
    _process = None
    _pythoncom = None

    def __init__(self, check_only: bool = False) -> None:
        """Connect to running Origin (and optionally launch it).

        Args:
            check_only: If True, only try connecting to running Origin and
                check exe existence — do NOT launch Origin.
        """
        try:
            import pythoncom
            import win32com.client
            self._pythoncom = pythoncom
            pythoncom.CoInitialize()
        except ImportError as e:
            self.error_msg = f"pywin32 未安装: {e}"
            logger.warning("pywin32 not available: %s", e)
            return

        origin_exe = _find_origin_exe()
        if check_only:
            if origin_exe is None:
                self.error_msg = "未找到 Origin 2021-2023 安装路径"
            else:
                self.available = True
                self.error_msg = ""
                logger.info("Origin installed at %s", origin_exe)
            return

        if origin_exe is None:
            self.error_msg = "未找到 Origin 2021-2023 安装路径"
            logger.warning("Origin not found")
            return

        # Step 1: Prefer COM Dispatch. On this Origin 2021 setup,
        # GetObject("Origin.ApplicationSI") raises an invalid-syntax COM error,
        # which caused the app to launch an extra blank Origin window.
        try:
            self._app = win32com.client.Dispatch("Origin.ApplicationSI")
            logger.info("Connected to Origin via COM Dispatch")
        except Exception as dispatch_error:
            logger.info("COM Dispatch failed, launching Origin from %s: %s", origin_exe, dispatch_error)
            try:
                self._process = subprocess.Popen(
                    [origin_exe],
                    cwd=str(Path(origin_exe).parent),
                )
                time.sleep(_LAUNCH_WAIT)

                for attempt in range(3):
                    try:
                        self._app = win32com.client.Dispatch("Origin.ApplicationSI")
                        break
                    except Exception:
                        time.sleep(3)
                else:
                    raise RuntimeError("COM Dispatch failed after 3 retries")

                logger.info("Origin launched and connected")
            except Exception as e:
                self.error_msg = f"无法启动 Origin: {e}"
                logger.warning("Origin launch failed: %s", e)
                return

        # Make visible
        try:
            self._app.Visible = True
        except Exception:
            pass

        # Version check
        try:
            ver_str = str(self._app.AppVersion)
            ver_year = int("".join(c for c in ver_str if c.isdigit())[:4])
            if ver_year < ORIGIN_MIN_VERSION:
                self.error_msg = f"Origin 版本 {ver_year} < {ORIGIN_MIN_VERSION}"
                logger.warning("Origin version too old: %s", ver_str)
                self.close()
                return
            logger.info("Origin version: %s", ver_str)
        except Exception:
            logger.info("Origin version check skipped (AppVersion not accessible)")

        self.available = True

    def create_graph(
        self,
        data: pd.DataFrame,
        x_col: str,
        y_cols: list[str],
        title: str = "",
        output_path: str | Path | None = None,
        fmt: str = "png",
        x_axis_title: str | None = None,
        y_axis_title: str | None = None,
        x_axis_to: float | None = None,
        x_axis_from: float | None = None,
        x_axis_major_step: float | None = None,
        apply_boltzmann_fit: bool = False,
        reverse_y_axis: bool = False,
        leading_fit_zero_count: int = 0,
        leading_fit_source_count: int = 0,
        leading_fit_source_offset: int = 0,
        show_legend: bool = False,
        legend_labels: list[str] | None = None,
        extend_fit_to_x_axis: bool = False,
    ) -> OriginGraphResult | None:
        """Create a line+scatter graph and save as .opju project.

        Returns:
            OriginGraphResult with saved .opju path and optional fit table.
        """
        if not self.available:
            logger.warning("Origin not available, skipping: %s", title)
            return None

        try:
            self._start_fresh_origin_project()
            return self._do_create_graph(
                data,
                x_col,
                y_cols,
                title,
                output_path,
                fmt,
                x_axis_title,
                y_axis_title,
                x_axis_to,
                x_axis_from,
                x_axis_major_step,
                apply_boltzmann_fit,
                reverse_y_axis,
                leading_fit_zero_count,
                leading_fit_source_count,
                leading_fit_source_offset,
                show_legend,
                legend_labels,
                extend_fit_to_x_axis,
            )
        except Exception as e:
            logger.error("Origin graph failed: %s", e)
            return None

    def create_multi_curve_graph(
        self,
        curves: list[OriginCurve],
        title: str = "",
        output_path: str | Path | None = None,
        x_axis_title: str | None = None,
        y_axis_title: str | None = None,
        x_axis_to: float | None = None,
        x_axis_from: float | None = None,
        x_axis_major_step: float | None = None,
        apply_boltzmann_fit: bool = False,
        reverse_y_axis: bool = False,
        show_legend: bool = False,
        extend_fit_to_x_axis: bool = False,
    ) -> OriginGraphResult | None:
        """Create one Origin graph containing multiple independent X/Y curves."""
        if not self.available:
            logger.warning("Origin not available, skipping: %s", title)
            return None
        if not curves:
            logger.warning("No curves provided for Origin graph: %s", title)
            return None

        try:
            self._start_fresh_origin_project()
            return self._do_create_multi_curve_graph(
                curves,
                title,
                output_path,
                x_axis_title,
                y_axis_title,
                x_axis_to,
                x_axis_from,
                x_axis_major_step,
                apply_boltzmann_fit,
                reverse_y_axis,
                show_legend,
                extend_fit_to_x_axis,
            )
        except Exception as e:
            logger.error("Origin multi-curve graph failed: %s", e)
            return None

    def create_activation_energy_graph(
        self,
        sheet_results,
        title: str = "放氢活化能",
        output_path: str | Path | None = None,
    ) -> OriginGraphResult | None:
        """Create an Origin graph for activation-energy transformed sheet fits."""
        if not self.available:
            logger.warning("Origin not available, skipping: %s", title)
            return None
        try:
            self._start_fresh_origin_project()
            return self._do_create_activation_energy_graph(sheet_results, title, output_path)
        except Exception as e:
            logger.error("Origin activation-energy graph failed: %s", e)
            return None

    def create_kissinger_graph(
        self,
        fit,
        curves=None,
        title: str = "Kissinger 活化能",
        output_path: str | Path | None = None,
    ) -> OriginGraphResult | None:
        """Create an Origin project with Kissinger linear fit and optional TPD/DSC peak curves."""
        if not self.available:
            logger.warning("Origin not available, skipping: %s", title)
            return None
        try:
            self._start_fresh_origin_project()
            return self._do_create_kissinger_graph(fit, curves, title, output_path)
        except Exception as e:
            logger.error("Origin Kissinger graph failed: %s", e)
            return None

    def _do_create_graph(
        self,
        data: pd.DataFrame,
        x_col: str,
        y_cols: list[str],
        title: str,
        output_path: str | Path | None,
        fmt: str,
        x_axis_title: str | None,
        y_axis_title: str | None,
        x_axis_to: float | None,
        x_axis_from: float | None,
        x_axis_major_step: float | None,
        apply_boltzmann_fit: bool,
        reverse_y_axis: bool,
        leading_fit_zero_count: int,
        leading_fit_source_count: int,
        leading_fit_source_offset: int,
        show_legend: bool,
        legend_labels: list[str] | None,
        extend_fit_to_x_axis: bool,
    ) -> OriginGraphResult:
        app = self._app
        all_cols = [x_col] + y_cols
        n_rows = len(data)
        x_axis_title = x_axis_title or x_col
        y_axis_title = y_axis_title or (y_cols[0] if y_cols else "")
        fit_parameters: FitParameterTable = []
        fitted_x_values: list[float] = []
        fitted_y_values: list[float] = []

        missing_cols = [col for col in all_cols if col not in data.columns]
        if missing_cols:
            raise ValueError(f"Origin 数据缺少列: {', '.join(missing_cols)}")

        # Create workbook and import the selected X/Y columns using Origin COM.
        # This follows Origin's automation sample and avoids fragile cell-by-cell
        # LabTalk assignment.
        book_name = app.CreatePage(_ORIGIN_PAGE_WORKBOOK, "HYDROGEN_WKS")
        worksheet = app.FindWorksheet(book_name)
        worksheet.Cols = len(all_cols)

        matrix = [
            [
                None if pd.isna(value) else float(value)
                for value in row
            ]
            for row in data[all_cols].itertuples(index=False, name=None)
        ]
        if not worksheet.SetData(matrix, 0, 0):
            raise RuntimeError("Origin worksheet SetData failed")

        columns = worksheet.Columns
        for zero_idx, col_name in enumerate(all_cols):
            col = columns.Item(zero_idx)
            col.Type = _ORIGIN_COL_X if zero_idx == 0 else _ORIGIN_COL_Y
            app.Execute(f'wks.col({zero_idx + 1}).setLongName("{col_name}");')

        app.Execute(f"wks.nrows = {n_rows};")
        time.sleep(0.5)

        if apply_boltzmann_fit:
            if len(y_cols) == 1:
                fit_result = self._apply_boltzmann_fit(
                    app,
                    y_col_long_name=all_cols[1],
                    x_values=data[x_col],
                    y_values=data[all_cols[1]],
                )
                fit_parameters, fitted_y_values, fit_values = self._unpack_fit_result(fit_result)
                target_x_values = self._extend_x_values_to_axis(data[x_col], x_axis_to) if extend_fit_to_x_axis else []
                if fit_values and len(target_x_values) > n_rows:
                    fitted_x_values = target_x_values
                    fitted_y_values = self._calculate_boltzmann_y(
                        fitted_x_values,
                        fit_values,
                        y_values=data[all_cols[1]],
                    )
                    n_rows = len(fitted_x_values)
                fitted_y_values = self._match_row_count(fitted_y_values, n_rows)
                fitted_y_values = self._preserve_leading_fit_source_values(
                    fitted_y_values,
                    data[all_cols[1]],
                    leading_fit_source_count,
                    leading_fit_source_offset,
                )
                fitted_y_values = self._force_leading_fit_zeros(
                    fitted_y_values,
                    leading_fit_zero_count,
                )
                if fitted_x_values:
                    self._overwrite_worksheet_xy_columns(worksheet, 0, 1, fitted_x_values, fitted_y_values)
                    app.Execute(f"wks.nrows = {len(fitted_y_values)};")
                else:
                    self._overwrite_worksheet_column(worksheet, 1, fitted_y_values)
            else:
                logger.warning("Boltzmann fit skipped: expected one Y column, got %d", len(y_cols))

        # Create graph and explicitly bind worksheet columns to X/Y data ranges.
        graph_name = app.CreatePage(_ORIGIN_PAGE_GRAPH, "", "Origin")
        graph_layer = app.FindGraphLayer(graph_name)

        for y_idx in range(1, len(all_cols)):
            data_range = app.NewDataRange()
            data_range.Add("X", worksheet, 0, 0, -1, 0)
            data_range.Add("Y", worksheet, 0, y_idx, -1, y_idx)
            graph_layer.DataPlots.Add(data_range, _ORIGIN_PLOT_LINE_SYMBOL)
            self._apply_curve_style(graph_layer, y_idx - 1)

        graph_layer.Execute("rescale;")

        if apply_boltzmann_fit and fitted_y_values:
            y_axis_max = self._axis_max(pd.Series(fitted_y_values)) + _ORIGIN_Y_AXIS_PADDING
        else:
            y_axis_max = self._axis_max(data[y_cols[0]]) + _ORIGIN_Y_AXIS_PADDING if y_cols else 0
        y_axis_from = y_axis_max if reverse_y_axis else _ORIGIN_Y_AXIS_FROM
        y_axis_to = _ORIGIN_Y_AXIS_FROM if reverse_y_axis else y_axis_max
        if x_axis_to is None:
            x_axis_to = self._axis_max(data[x_col])

        self._apply_graph_format(
            graph_layer,
            x_axis_title=x_axis_title,
            y_axis_title=y_axis_title,
            x_axis_to=x_axis_to,
            x_axis_from=x_axis_from,
            x_axis_major_step=x_axis_major_step,
            y_axis_to=y_axis_to,
            y_axis_from=y_axis_from,
            show_legend=show_legend,
        )
        if show_legend:
            self._apply_legend_labels(graph_layer, legend_labels or [title or y_axis_title])

        time.sleep(1)

        # Determine output path
        if output_path is None:
            output_path = Path.home() / "hydrogen_graph"
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        # Save .opju project. Avoid % in filenames because Origin interprets
        # sequences such as %N when opening projects.
        opju_path = self._origin_project_path(output_path)
        app.Save(str(opju_path))
        self._activate_origin_page(graph_name)
        time.sleep(3)

        # 可选导出 1600px 宽 PNG（供工作台内嵌预览；失败不影响 opju 主产物）
        png_path: Path | None = None
        if str(fmt).lower() == "png":
            try:
                png_path = self._export_png(
                    graph_name, opju_path.with_suffix(".png")
                )
            except RuntimeError as exc:
                logger.warning("Origin PNG export failed (预览图不可用): %s", exc)

        if opju_path.exists():
            logger.info("Origin project saved: %s (%d bytes)", opju_path, opju_path.stat().st_size)
        else:
            logger.warning("Origin project save failed: %s", opju_path)

        return OriginGraphResult(
            path=opju_path,
            png_path=png_path,
            fit_parameters=fit_parameters,
            fitted_x_values=fitted_x_values,
            fitted_y_values=fitted_y_values,
        )

    def _do_create_multi_curve_graph(
        self,
        curves: list[OriginCurve],
        title: str,
        output_path: str | Path | None,
        x_axis_title: str | None,
        y_axis_title: str | None,
        x_axis_to: float | None,
        x_axis_from: float | None,
        x_axis_major_step: float | None,
        apply_boltzmann_fit: bool,
        reverse_y_axis: bool,
        show_legend: bool,
        extend_fit_to_x_axis: bool,
    ) -> OriginGraphResult:
        app = self._app
        x_axis_title = x_axis_title or curves[0].x_col
        y_axis_title = y_axis_title or curves[0].y_col
        curve_fit_parameters: dict[Hashable, FitParameterTable] = {}
        curve_fitted_x_values: dict[Hashable, list[float]] = {}
        curve_fitted_y_values: dict[Hashable, list[float]] = {}
        fitted_x_by_curve_index: dict[int, list[float]] = {}
        fitted_y_by_curve_index: dict[int, list[float]] = {}

        all_cols: list[tuple[OriginCurve, str, str]] = []
        long_names: list[str] = []
        for curve in curves:
            for col_name in (curve.x_col, curve.y_col):
                if col_name not in curve.data.columns:
                    raise ValueError(f"Origin 数据缺少列: {col_name}")
            safe_label = self._safe_origin_text(curve.label)
            all_cols.append((curve, curve.x_col, f"{safe_label} {curve.x_col}"))
            all_cols.append((curve, curve.y_col, f"{safe_label} {curve.y_col}"))
            long_names.extend([f"{safe_label} {curve.x_col}", f"{safe_label} {curve.y_col}"])

        max_rows = max(len(curve.data) for curve in curves)

        book_name = app.CreatePage(_ORIGIN_PAGE_WORKBOOK, "HYDROGEN_WKS")
        worksheet = app.FindWorksheet(book_name)

        if apply_boltzmann_fit:
            for curve_idx, curve in enumerate(curves):
                self._load_two_column_fit_input(app, worksheet, curve)
                fit_result = self._apply_boltzmann_fit(
                    app,
                    y_col_long_name=f"{self._safe_origin_text(curve.label)} {curve.y_col}",
                    x_values=curve.data[curve.x_col],
                    y_values=curve.data[curve.y_col],
                    x_col_index=1,
                    y_col_index=2,
                    fit_col_index=3,
                )
                fit_parameters, fitted_y, fit_values = self._unpack_fit_result(fit_result)
                target_x_values = (
                    self._extend_x_values_to_axis(curve.data[curve.x_col], x_axis_to)
                    if extend_fit_to_x_axis
                    else []
                )
                if fit_values and len(target_x_values) > len(curve.data):
                    fitted_x_by_curve_index[curve_idx] = target_x_values
                    fitted_y = self._calculate_boltzmann_y(
                        target_x_values,
                        fit_values,
                        y_values=curve.data[curve.y_col],
                    )
                    target_row_count = len(target_x_values)
                else:
                    target_row_count = len(curve.data)
                fitted_y = self._match_row_count(fitted_y, target_row_count)
                fitted_y = self._preserve_leading_fit_source_values(
                    fitted_y,
                    curve.data[curve.y_col],
                    curve.leading_fit_source_count,
                    curve.leading_fit_source_offset,
                )
                fitted_y = self._force_leading_fit_zeros(
                    fitted_y,
                    curve.leading_fit_zero_count,
                )
                fitted_y_by_curve_index[curve_idx] = fitted_y
                result_key = curve.fit_key if curve.fit_key is not None else curve.block_index
                if result_key is not None:
                    curve_fit_parameters[result_key] = fit_parameters
                    if curve_idx in fitted_x_by_curve_index:
                        curve_fitted_x_values[result_key] = fitted_x_by_curve_index[curve_idx]
                    curve_fitted_y_values[result_key] = fitted_y

        matrix: list[list[float | None]] = []
        max_rows = max(
            len(fitted_x_by_curve_index.get(curve_idx, curve.data))
            for curve_idx, curve in enumerate(curves)
        )
        for row_idx in range(max_rows):
            row: list[float | None] = []
            for curve_idx, curve in enumerate(curves):
                x_values = fitted_x_by_curve_index.get(curve_idx)
                source_len = len(x_values) if x_values is not None else len(curve.data)
                if row_idx >= source_len:
                    row.extend([None, None])
                    continue

                x_value = x_values[row_idx] if x_values is not None else curve.data[curve.x_col].iloc[row_idx]
                y_values = fitted_y_by_curve_index.get(curve_idx)
                if y_values is None:
                    y_value = curve.data[curve.y_col].iloc[row_idx]
                else:
                    y_value = y_values[row_idx] if row_idx < len(y_values) else None
                row.append(None if pd.isna(x_value) else float(x_value))
                row.append(None if pd.isna(y_value) else float(y_value))
            matrix.append(row)

        worksheet.Cols = len(all_cols)
        if hasattr(worksheet, "ClearData"):
            worksheet.ClearData()
        if not worksheet.SetData(matrix, 0, 0):
            raise RuntimeError("Origin worksheet SetData failed")

        columns = worksheet.Columns
        for zero_idx, (_curve, _source_col, long_name) in enumerate(all_cols):
            col = columns.Item(zero_idx)
            col.Type = _ORIGIN_COL_X if zero_idx % 2 == 0 else _ORIGIN_COL_Y
            app.Execute(f'wks.col({zero_idx + 1}).setLongName("{long_name}");')

        app.Execute(f"wks.nrows = {max_rows};")
        time.sleep(0.5)

        graph_name = app.CreatePage(_ORIGIN_PAGE_GRAPH, "", "Origin")
        graph_layer = app.FindGraphLayer(graph_name)

        for curve_idx, _curve in enumerate(curves):
            x_zero_idx = curve_idx * 2
            y_zero_idx = x_zero_idx + 1
            data_range = app.NewDataRange()
            data_range.Add("X", worksheet, 0, x_zero_idx, -1, x_zero_idx)
            data_range.Add("Y", worksheet, 0, y_zero_idx, -1, y_zero_idx)
            graph_layer.DataPlots.Add(data_range, _ORIGIN_PLOT_LINE_SYMBOL)
            self._apply_curve_style(graph_layer, curve_idx)

        graph_layer.Execute("rescale;")

        if curve_fitted_y_values:
            y_axis_max = max(
                self._axis_max(pd.Series(values))
                for values in curve_fitted_y_values.values()
            ) + _ORIGIN_Y_AXIS_PADDING
        else:
            y_axis_max = max(self._axis_max(curve.data[curve.y_col]) for curve in curves) + _ORIGIN_Y_AXIS_PADDING
        y_axis_from = y_axis_max if reverse_y_axis else _ORIGIN_Y_AXIS_FROM
        y_axis_to = _ORIGIN_Y_AXIS_FROM if reverse_y_axis else y_axis_max
        if x_axis_to is None:
            x_axis_to = max(self._axis_max(curve.data[curve.x_col]) for curve in curves)

        self._apply_graph_format(
            graph_layer,
            x_axis_title=x_axis_title,
            y_axis_title=y_axis_title,
            x_axis_to=x_axis_to,
            x_axis_from=x_axis_from,
            x_axis_major_step=x_axis_major_step,
            y_axis_to=y_axis_to,
            y_axis_from=y_axis_from,
            show_legend=show_legend,
        )
        if show_legend:
            self._apply_legend_labels(graph_layer, [curve.label for curve in curves])

        time.sleep(1)

        if output_path is None:
            output_path = Path.home() / "hydrogen_graph"
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        opju_path = self._origin_project_path(output_path)
        app.Save(str(opju_path))
        self._activate_origin_page(graph_name)
        time.sleep(3)

        if opju_path.exists():
            logger.info("Origin project saved: %s (%d bytes)", opju_path, opju_path.stat().st_size)
        else:
            logger.warning("Origin project save failed: %s", opju_path)

        return OriginGraphResult(
            path=opju_path,
            curve_fit_parameters=curve_fit_parameters,
            curve_fitted_x_values=curve_fitted_x_values,
            curve_fitted_y_values=curve_fitted_y_values,
        )

    def _do_create_activation_energy_graph(
        self,
        sheet_results,
        title: str,
        output_path: str | Path | None,
    ) -> OriginGraphResult:
        app = self._app
        usable_results = [result for result in sheet_results if getattr(result, "fit_points", None)]
        if not usable_results:
            raise ValueError("No activation-energy fit points to plot")

        all_cols: list[str] = []
        max_rows = 0
        for result in usable_results:
            safe_label = self._safe_origin_text(getattr(result, "sheet_name", "sheet"))
            all_cols.extend([
                f"{safe_label} ln(t)",
                f"{safe_label} ln(-ln(1-alpha))",
                f"{safe_label} fit x",
                f"{safe_label} fit y",
            ])
            max_rows = max(max_rows, len(result.fit_points), 2)

        matrix: list[list[float | None]] = []
        for row_idx in range(max_rows):
            row: list[float | None] = []
            for result in usable_results:
                points = list(result.fit_points)
                if row_idx < len(points):
                    row.extend([float(points[row_idx][0]), float(points[row_idx][1])])
                else:
                    row.extend([None, None])

                if row_idx < 2 and points:
                    x_values = [point[0] for point in points]
                    x_value = min(x_values) if row_idx == 0 else max(x_values)
                    y_value = float(result.slope) * x_value + float(result.intercept)
                    row.extend([float(x_value), float(y_value)])
                else:
                    row.extend([None, None])
            matrix.append(row)

        book_name = app.CreatePage(_ORIGIN_PAGE_WORKBOOK, "ACTIVATION_WKS")
        worksheet = app.FindWorksheet(book_name)
        worksheet.Cols = len(all_cols)
        if hasattr(worksheet, "ClearData"):
            worksheet.ClearData()
        if not worksheet.SetData(matrix, 0, 0):
            raise RuntimeError("Origin worksheet SetData failed")

        columns = worksheet.Columns
        for zero_idx, col_name in enumerate(all_cols):
            col = columns.Item(zero_idx)
            col.Type = _ORIGIN_COL_X if zero_idx % 2 == 0 else _ORIGIN_COL_Y
            app.Execute(f'wks.col({zero_idx + 1}).setLongName("{col_name}");')
        app.Execute(f"wks.nrows = {max_rows};")
        time.sleep(0.5)

        graph_name = app.CreatePage(_ORIGIN_PAGE_GRAPH, "", "Origin")
        graph_layer = app.FindGraphLayer(graph_name)
        plot_index = 0
        for result_idx, _result in enumerate(usable_results):
            base_col = result_idx * 4

            point_range = app.NewDataRange()
            point_range.Add("X", worksheet, 0, base_col, -1, base_col)
            point_range.Add("Y", worksheet, 0, base_col + 1, -1, base_col + 1)
            graph_layer.DataPlots.Add(point_range, _ORIGIN_PLOT_LINE_SYMBOL)
            self._apply_activation_point_style(graph_layer, plot_index, result_idx)
            plot_index += 1

            fit_range = app.NewDataRange()
            fit_range.Add("X", worksheet, 0, base_col + 2, -1, base_col + 2)
            fit_range.Add("Y", worksheet, 0, base_col + 3, -1, base_col + 3)
            graph_layer.DataPlots.Add(fit_range, _ORIGIN_PLOT_LINE_SYMBOL)
            self._apply_activation_fit_style(graph_layer, plot_index, result_idx)
            plot_index += 1

        self._apply_activation_energy_graph_format(graph_layer)
        graph_layer.Execute("legend.show = 1;")
        self._apply_legend_labels(
            graph_layer,
            [
                label
                for result in usable_results
                for label in (f"{result.sheet_name} points", f"{result.sheet_name} fit")
            ],
        )

        if output_path is None:
            output_path = Path.home() / "activation_energy"
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        opju_path = self._origin_project_path(output_path)
        app.Save(str(opju_path))
        self._activate_origin_page(graph_name)
        time.sleep(3)

        return OriginGraphResult(path=opju_path)

    def _do_create_kissinger_graph(
        self,
        fit,
        curves,
        title: str,
        output_path: str | Path | None,
    ) -> OriginGraphResult:
        app = self._app
        points = list(getattr(fit, "points", []) or [])
        if len(points) < 3 or not getattr(fit, "valid", False):
            raise ValueError("No valid Kissinger fit points to plot")

        xs = [float(p.x) for p in points]
        ys = [float(p.y) for p in points]
        x_lo, x_hi = min(xs), max(xs)
        fit_xy = [
            (x_lo, float(fit.slope) * x_lo + float(fit.intercept)),
            (x_hi, float(fit.slope) * x_hi + float(fit.intercept)),
        ]

        cols = ["1000/Tp (K^-1)", "ln(beta/Tp^2)", "Fit 1000/Tp", "Fit ln(beta/Tp^2)"]
        matrix: list[list[float | None]] = []
        for idx in range(len(points)):
            fx, fy = fit_xy[idx] if idx < 2 else (None, None)
            matrix.append([xs[idx], ys[idx], fx, fy])

        book_name = app.CreatePage(_ORIGIN_PAGE_WORKBOOK, "KISSINGER_WKS")
        worksheet = app.FindWorksheet(book_name)
        worksheet.Cols = len(cols)
        if hasattr(worksheet, "ClearData"):
            worksheet.ClearData()
        if not worksheet.SetData(matrix, 0, 0):
            raise RuntimeError("Origin Kissinger SetData failed")

        columns = worksheet.Columns
        for zero_idx, col_name in enumerate(cols):
            col = columns.Item(zero_idx)
            col.Type = _ORIGIN_COL_X if zero_idx % 2 == 0 else _ORIGIN_COL_Y
            app.Execute(f'wks.col({zero_idx + 1}).setLongName("{col_name}");')
        app.Execute(f"wks.nrows = {len(matrix)};")

        graph_name = app.CreatePage(_ORIGIN_PAGE_GRAPH, "", "Origin")
        graph_layer = app.FindGraphLayer(graph_name)

        point_range = app.NewDataRange()
        point_range.Add("X", worksheet, 0, 0, -1, 0)
        point_range.Add("Y", worksheet, 0, 1, -1, 1)
        graph_layer.DataPlots.Add(point_range, _ORIGIN_PLOT_LINE_SYMBOL)
        self._apply_activation_point_style(graph_layer, 0, 0)

        fit_range = app.NewDataRange()
        fit_range.Add("X", worksheet, 0, 2, -1, 2)
        fit_range.Add("Y", worksheet, 0, 3, -1, 3)
        graph_layer.DataPlots.Add(fit_range, _ORIGIN_PLOT_LINE_SYMBOL)
        self._apply_activation_fit_style(graph_layer, 1, 1)

        graph_layer.Execute("rescale;")
        graph_layer.Execute('label -xb "1000 / Tp (K^-1)";')
        graph_layer.Execute('label -yl "ln(beta / Tp^2)";')
        graph_layer.Execute("legend.show = 1;")
        ea_se = getattr(fit, "ea_se_kj_mol", float("nan"))
        ea_label = (
            f"Fit (Ea={fit.ea_kj_mol:.2f}+/-{ea_se:.2f} kJ/mol, R2={fit.r_squared:.4f})"
            if math.isfinite(ea_se)
            else f"Fit (Ea={fit.ea_kj_mol:.2f} kJ/mol, R2={fit.r_squared:.4f})"
        )
        self._apply_legend_labels(graph_layer, ["Experimental", ea_label])

        indexed_curves = [
            (idx, c) for idx, c in enumerate(curves or [])
            if c is not None and len(getattr(c, "temp_c", [])) > 1
        ]
        if indexed_curves:
            max_rows = max(len(c.temp_c) for _, c in indexed_curves)
            c_cols: list[str] = []
            for plot_i, (_idx, curve) in enumerate(indexed_curves):
                lbl = self._safe_origin_text(curve.label or f"Run{plot_i + 1}")
                c_cols.extend([f"{lbl} Temp (C)", f"{lbl} Rate/Peak"])
            c_matrix: list[list[float | None]] = []
            for r in range(max_rows):
                row: list[float | None] = []
                for _idx, curve in indexed_curves:
                    if r < len(curve.temp_c):
                        row.extend([float(curve.temp_c[r]), float(curve.rate[r])])
                    else:
                        row.extend([None, None])
                c_matrix.append(row)
            cbook = app.CreatePage(_ORIGIN_PAGE_WORKBOOK, "KISSINGER_TPD")
            cws = app.FindWorksheet(cbook)
            cws.Cols = len(c_cols)
            if hasattr(cws, "ClearData"):
                cws.ClearData()
            if cws.SetData(c_matrix, 0, 0):
                for z_idx, cname in enumerate(c_cols):
                    cws.Columns.Item(z_idx).Type = _ORIGIN_COL_X if z_idx % 2 == 0 else _ORIGIN_COL_Y
                    app.Execute(f'wks.col({z_idx + 1}).setLongName("{cname}");')
                cgraph = app.CreatePage(_ORIGIN_PAGE_GRAPH, "", "Origin")
                clayer = app.FindGraphLayer(cgraph)
                c_legend: list[str] = []
                for plot_i, (idx, curve) in enumerate(indexed_curves):
                    dr = app.NewDataRange()
                    dr.Add("X", cws, 0, plot_i * 2, -1, plot_i * 2)
                    dr.Add("Y", cws, 0, plot_i * 2 + 1, -1, plot_i * 2 + 1)
                    clayer.DataPlots.Add(dr, _ORIGIN_PLOT_LINE_SYMBOL)
                    self._apply_activation_fit_style(clayer, plot_i, plot_i)
                    pt = points[idx] if idx < len(points) else None
                    c_legend.append(f"{pt.beta_c_per_min:g} C/min (Tp={pt.tp_c:.1f} C)" if pt else curve.label)
                clayer.Execute("rescale;")
                clayer.Execute('label -xb "Temperature (C)";')
                clayer.Execute('label -yl "Rate / Peak Signal";')
                clayer.Execute("legend.show = 1;")
                self._apply_legend_labels(clayer, c_legend)

        if output_path is None:
            output_path = Path.home() / "kissinger"
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        opju_path = self._origin_project_path(output_path)
        app.Save(str(opju_path))
        self._activate_origin_page(graph_name)
        return OriginGraphResult(path=opju_path)

    def _load_two_column_fit_input(self, app, worksheet, curve: OriginCurve) -> None:
        """Load one curve as a clean X/Y worksheet for Origin NLFit."""
        matrix = [
            [
                None if pd.isna(x_value) else float(x_value),
                None if pd.isna(y_value) else float(y_value),
            ]
            for x_value, y_value in curve.data[[curve.x_col, curve.y_col]].itertuples(index=False, name=None)
        ]
        worksheet.Cols = 2
        if hasattr(worksheet, "ClearData"):
            worksheet.ClearData()
        if not worksheet.SetData(matrix, 0, 0):
            raise RuntimeError("Origin worksheet SetData failed while preparing fit input")
        columns = worksheet.Columns
        columns.Item(0).Type = _ORIGIN_COL_X
        columns.Item(1).Type = _ORIGIN_COL_Y
        try:
            worksheet.Activate()
        except Exception:
            pass
        app.Execute(f"wks.nrows = {len(matrix)};")
        time.sleep(0.2)

    @staticmethod
    def _match_row_count(values: list[float], row_count: int) -> list[float]:
        """Pad or trim fitted values so they line up with their source curve."""
        if len(values) == row_count:
            return values
        if len(values) > row_count:
            return values[:row_count]
        return values + [float("nan")] * (row_count - len(values))

    @staticmethod
    def _force_leading_fit_zeros(values: list[float], count: int) -> list[float]:
        """Keep synthetic leading TPD zero rows from being raised by fitting."""
        if count <= 0:
            return values
        adjusted = list(values)
        for idx in range(min(count, len(adjusted))):
            adjusted[idx] = 0.0
        return adjusted

    @staticmethod
    def _preserve_leading_fit_source_values(
        values: list[float],
        source_values,
        count: int,
        offset: int = 0,
    ) -> list[float]:
        """Keep TPD baseline rows from being lifted by an unstable Boltzmann fit."""
        if count <= 0:
            return values
        adjusted = list(values)
        source = pd.to_numeric(pd.Series(source_values), errors="coerce")
        start = max(0, int(offset))
        stop = min(start + count, len(adjusted), len(source))
        for idx in range(start, stop):
            if not pd.isna(source.iloc[idx]):
                adjusted[idx] = float(source.iloc[idx])
        return adjusted

    @staticmethod
    def _extend_x_values_to_axis(x_values, x_axis_to: float | None) -> list[float]:
        """Extend numeric X values to the selected axis end using source interval."""
        if x_axis_to is None:
            return []
        series = pd.to_numeric(pd.Series(x_values), errors="coerce")
        if series.isna().any() or len(series) < 2:
            return []

        values = [float(value) for value in series]
        axis_to = float(x_axis_to)
        last_value = values[-1]
        if last_value >= axis_to or math.isclose(last_value, axis_to, rel_tol=0.0, abs_tol=1e-9):
            return []

        diffs = [
            float(diff)
            for diff in series.diff().dropna()
            if not pd.isna(diff) and float(diff) > 1e-9
        ]
        if not diffs:
            return []

        step = float(pd.Series(diffs).median())
        if step <= 0 or pd.isna(step):
            return []

        extended = list(values)
        next_value = last_value + step
        while next_value < axis_to and not math.isclose(next_value, axis_to, rel_tol=0.0, abs_tol=1e-9):
            extended.append(round(float(next_value), 10))
            next_value += step
        if not math.isclose(extended[-1], axis_to, rel_tol=0.0, abs_tol=1e-9):
            extended.append(axis_to)
        return extended

    @staticmethod
    def _axis_max(series: pd.Series) -> float:
        values = pd.to_numeric(series, errors="coerce").dropna()
        if values.empty:
            return 0.0
        return float(values.max())

    def _apply_boltzmann_fit(
        self,
        app,
        y_col_long_name: str,
        x_values,
        y_values=None,
        x_col_index: int = 1,
        y_col_index: int = 2,
        fit_col_index: int = 3,
    ) -> tuple[FitParameterTable, list[float], dict[str, float]]:
        """Fit worksheet col(2) with Origin's Boltzmann function and replace it."""
        safe_y_name = str(y_col_long_name).replace('"', "'").replace("\r", " ").replace("\n", " ")
        commands = [
            f"nlbegin iy:=({x_col_index},{y_col_index}) func:=Boltzmann nltree:={_ORIGIN_BOLTZMANN_FIT_TREE};",
            "nlfn Boltzmann 1;",
            "nlfit;",
        ]
        try:
            for command in commands:
                app.Execute(command)
            fit_values = self._collect_boltzmann_fit_values(app)
            return (
                self._format_boltzmann_fit_parameters(fit_values),
                self._calculate_boltzmann_y(x_values, fit_values, y_values=y_values),
                fit_values,
            )
        finally:
            app.Execute("nlend 1;")

    @staticmethod
    def _unpack_fit_result(fit_result) -> tuple[FitParameterTable, list[float], dict[str, float] | None]:
        """Accept old two-item fit mocks and the current structured fit result."""
        if len(fit_result) >= 3:
            return fit_result[0], fit_result[1], fit_result[2]
        return fit_result[0], fit_result[1], None

    @staticmethod
    def _overwrite_worksheet_column(worksheet, zero_col_index: int, values: list[float]) -> None:
        matrix = [
            [None if pd.isna(value) else float(value)]
            for value in values
        ]
        if not worksheet.SetData(matrix, 0, zero_col_index):
            raise RuntimeError("Origin worksheet SetData failed while writing fitted Y")

    @staticmethod
    def _overwrite_worksheet_xy_columns(
        worksheet,
        zero_x_col_index: int,
        zero_y_col_index: int,
        x_values: list[float],
        y_values: list[float],
    ) -> None:
        matrix = [
            [
                None if pd.isna(x_value) else float(x_value),
                None if pd.isna(y_value) else float(y_value),
            ]
            for x_value, y_value in zip(x_values, y_values, strict=False)
        ]
        if not worksheet.SetData(matrix, 0, zero_x_col_index):
            raise RuntimeError("Origin worksheet SetData failed while writing fitted X/Y")

    def _collect_boltzmann_fit_values(self, app) -> dict[str, float]:
        tree = _ORIGIN_BOLTZMANN_FIT_TREE
        names = [
            "A1",
            "e_A1",
            "A2",
            "e_A2",
            "x0",
            "e_x0",
            "dx",
            "e_dx",
            "chisqr",
            "cod",
            "adjr",
        ]
        return {name: float(self._get_lt_var(app, f"{tree}.{name}")) for name in names}

    def _format_boltzmann_fit_parameters(self, values: dict[str, float]) -> FitParameterTable:
        rows: FitParameterTable = [
            ("模型", "Boltzmann"),
            ("方程", _ORIGIN_BOLTZMANN_EQUATION),
            ("绘图", "B"),
        ]
        for name in ["A1", "A2", "x0", "dx"]:
            value = values[name]
            error = values[f"e_{name}"]
            rows.append((name, f"{self._format_fit_number(value)} ± {self._format_fit_number(error)}"))
        rows.extend(
            [
                ("Reduced Chi-Sqr", self._format_fit_number(values["chisqr"])),
                ("R平方(COD)", self._format_fit_number(values["cod"])),
                ("调整后R平方", self._format_fit_number(values["adjr"])),
            ]
        )
        return rows

    @staticmethod
    def _calculate_boltzmann_y(x_values, values: dict[str, float], y_values=None) -> list[float]:
        oriented_values = dict(values)
        if y_values is not None:
            original = pd.to_numeric(pd.Series(y_values), errors="coerce").dropna()
            if len(original) >= 2:
                candidate = OriginPlotter._calculate_boltzmann_y_raw(x_values, oriented_values)
                fitted = pd.Series(candidate).dropna()
                if len(fitted) >= 2:
                    source_delta = float(original.iloc[-1] - original.iloc[0])
                    fitted_delta = float(fitted.iloc[-1] - fitted.iloc[0])
                    if source_delta and fitted_delta and source_delta * fitted_delta < 0:
                        oriented_values["dx"] = -float(oriented_values["dx"])
        fitted = OriginPlotter._calculate_boltzmann_y_raw(x_values, oriented_values)
        if fitted:
            fitted[0] = 0.0
        return fitted

    @staticmethod
    def _calculate_boltzmann_y_raw(x_values, values: dict[str, float]) -> list[float]:
        a1 = values["A1"]
        a2 = values["A2"]
        x0 = values["x0"]
        dx = values["dx"]
        fitted: list[float] = []
        for x in pd.to_numeric(pd.Series(x_values), errors="coerce"):
            if pd.isna(x) or dx == 0:
                fitted.append(float("nan"))
                continue
            try:
                fitted.append(a2 + (a1 - a2) / (1 + math.exp((float(x) - x0) / dx)))
            except OverflowError:
                fitted.append(a2)
        return fitted

    @staticmethod
    def _safe_origin_text(text: str) -> str:
        return str(text).replace('"', "'").replace("\r", " ").replace("\n", " ").replace(";", " ")

    @staticmethod
    def _origin_project_path(output_path: Path) -> Path:
        opju_path = Path(output_path).with_suffix(".opju")
        if "%" in opju_path.name:
            opju_path = opju_path.with_name(opju_path.name.replace("%", "pct"))
        return opju_path.resolve()

    def _export_png(self, page_name: str, png_path: str | Path) -> Path:
        """Export the active graph page to a 1600px-wide PNG.

        对齐原版工作台（AppData 安装版）的 PNG 预览实现：Origin 出图后用
        ``expGraph`` 导出 1600px 宽 PNG，并强校验文件真的落地，失败抛中文
        ``RuntimeError``。生成的 PNG 供工作台内嵌预览（等比缩放显示）。
        """
        if self._app is None:
            raise RuntimeError("Origin COM app is not connected")
        png = Path(png_path).resolve()
        png.parent.mkdir(parents=True, exist_ok=True)
        self._activate_origin_page(page_name)
        command = (
            f'expGraph type:=png path:="{self._safe_origin_text(str(png))}" '
            "width:=1600;"
        )
        logger.info("Exporting Origin PNG: %s", command)
        self._app.Execute(command)
        time.sleep(2)
        if not png.is_file():
            raise RuntimeError(f"Origin 未生成正式 PNG：{png}")
        logger.info(
            "Origin PNG exported: %s (%d bytes)", png, png.stat().st_size
        )
        return png

    def _start_fresh_origin_project(self) -> None:
        """Start a clean Origin project so saved .opju files contain only this export."""
        if self._app is None:
            raise RuntimeError("Origin COM app is not connected")
        try:
            self._app.NewProject()
            logger.info("Started a fresh Origin project for export")
        except Exception as exc:
            raise RuntimeError(f"无法新建空白 Origin 项目: {exc}") from exc

    def _activate_origin_page(self, page_name: str) -> None:
        """Make the saved graph page visible/active for manual inspection."""
        if self._app is None or not page_name:
            return
        try:
            self._app.Visible = True
        except Exception:
            pass
        try:
            self._app.Execute(f"win -a {self._safe_origin_text(page_name)};")
            self._app.Execute("win -r;")
        except Exception as exc:
            logger.debug("Could not activate Origin page %s: %s", page_name, exc)

    @staticmethod
    def _symbol_for_curve(index: int) -> int:
        if index < len(_ORIGIN_DEFAULT_SYMBOLS):
            return _ORIGIN_DEFAULT_SYMBOLS[index]
        return random.choice(_ORIGIN_EXTRA_SYMBOLS)

    @staticmethod
    def _color_for_curve(index: int) -> int:
        if index < len(_ORIGIN_DEFAULT_COLORS):
            return _ORIGIN_DEFAULT_COLORS[index]
        return random.choice(_ORIGIN_EXTRA_COLORS)

    def _apply_curve_style(self, graph_layer, curve_index: int) -> None:
        color = self._color_for_curve(curve_index)
        graph_layer.Execute(f"layer.plot = {curve_index + 1};")
        graph_layer.Execute(f"set %C -skip {_ORIGIN_SYMBOL_SKIP_POINTS};")
        graph_layer.Execute(f"set %C -w {_ORIGIN_CURVE_LINE_WIDTH_SET_VALUE};")
        graph_layer.Execute(f"set %C -k {self._symbol_for_curve(curve_index)};")
        graph_layer.Execute(f"set %C -cl {color};")
        graph_layer.Execute(f"set %C -c {color};")
        graph_layer.Execute(f"set %C -cse {color};")
        graph_layer.Execute(f"set %C -csf {color};")

    def _apply_activation_point_style(self, graph_layer, plot_index: int, sheet_index: int) -> None:
        color = self._color_for_curve(sheet_index)
        graph_layer.Execute(f"layer.plot = {plot_index + 1};")
        graph_layer.Execute("set %C -w 0;")
        graph_layer.Execute(f"set %C -k {self._symbol_for_curve(sheet_index)};")
        graph_layer.Execute(f"set %C -cl {color};")
        graph_layer.Execute(f"set %C -c {color};")
        graph_layer.Execute(f"set %C -cse {color};")
        graph_layer.Execute(f"set %C -csf {color};")

    def _apply_activation_fit_style(self, graph_layer, plot_index: int, sheet_index: int) -> None:
        color = self._color_for_curve(sheet_index)
        graph_layer.Execute(f"layer.plot = {plot_index + 1};")
        graph_layer.Execute(f"set %C -w {_ORIGIN_CURVE_LINE_WIDTH_SET_VALUE};")
        graph_layer.Execute("set %C -z 0;")
        graph_layer.Execute(f"set %C -c {color};")

    def _apply_legend_labels(self, graph_layer, labels: list[str]) -> None:
        entries = []
        for idx, label in enumerate(labels, start=1):
            safe_label = self._safe_origin_text(label)
            entries.append(rf"\l({idx}) {safe_label}")
        if entries:
            legend_text = r"\n".join(entries)
            graph_layer.Execute(f'legend.text$="{legend_text}";')

    @staticmethod
    def _get_lt_var(app, name: str):
        for method_name in ("GetLTVar", "LTVar"):
            getter = getattr(app, method_name, None)
            if getter is None:
                continue
            try:
                return getter(name)
            except TypeError:
                continue
        raise AttributeError("Origin COM object does not expose GetLTVar/LTVar")

    @staticmethod
    def _format_fit_number(value) -> str:
        try:
            return f"{float(value):.6g}"
        except (TypeError, ValueError):
            return str(value)

    @staticmethod
    def _x_major_step(x_axis_to: float) -> int:
        return (
            _ORIGIN_SHORT_X_MAJOR_STEP
            if x_axis_to <= _ORIGIN_X_MAJOR_STEP_SWITCH
            else _ORIGIN_LONG_X_MAJOR_STEP
        )

    @staticmethod
    def _axis_title_markup(title: str) -> str:
        """Return Origin rich-text markup that reliably applies font + bold."""
        safe_title = str(title).replace("\r", " ").replace("\n", " ").replace(";", " ")
        return rf"\f:{_ORIGIN_AXIS_TITLE_FONT}(\b({safe_title}))"

    def _apply_graph_format(
        self,
        graph_layer,
        x_axis_title: str,
        y_axis_title: str,
        x_axis_to: float,
        y_axis_to: float,
        y_axis_from: float = _ORIGIN_Y_AXIS_FROM,
        x_axis_from: float | None = None,
        x_axis_major_step: float | None = None,
        show_legend: bool = False,
    ) -> None:
        """Apply the dehydrogenation plot style used by the GUI export."""
        if x_axis_from is None:
            x_axis_from = _ORIGIN_X_AXIS_FROM
        x_major_step = x_axis_major_step if x_axis_major_step is not None else self._x_major_step(x_axis_to)
        x_axis_label = self._axis_title_markup(x_axis_title)
        y_axis_label = self._axis_title_markup(y_axis_title)
        commands = [
            "rescale;",
            f"layer.x.from = {x_axis_from};",
            f"layer.x.to = {x_axis_to};",
            f"layer.y.from = {y_axis_from};",
            f"layer.y.to = {y_axis_to};",
            f"layer.x.inc = {x_major_step};",
            f"layer.y.inc = {_ORIGIN_Y_MAJOR_STEP};",
            "layer.x.showAxes = 3;",
            "layer.y.showAxes = 3;",
            f"layer.x.thickness = {_ORIGIN_AXIS_LINE_WIDTH};",
            f"layer.x2.thickness = {_ORIGIN_AXIS_LINE_WIDTH};",
            f"layer.y.thickness = {_ORIGIN_AXIS_LINE_WIDTH};",
            f"layer.y2.thickness = {_ORIGIN_AXIS_LINE_WIDTH};",
            "layer.x.ticks = 5;",
            "layer.y.ticks = 5;",
            "layer.x2.ticks = 0;",
            "layer.y2.ticks = 0;",
            "label -r title;",
            f"label -xb {x_axis_label};",
            f"label -yl {y_axis_label};",
            "xb.show = 1;",
            "yl.show = 1;",
            f"xb.fsize = {_ORIGIN_AXIS_TITLE_SIZE};",
            f"yl.fsize = {_ORIGIN_AXIS_TITLE_SIZE};",
            "win -r;",
        ]
        if show_legend:
            commands.insert(26, "legend.show = 1;")
        else:
            commands.insert(26, "label -r legend;")
            commands.insert(26, "legend.show = 0;")
        for command in commands:
            graph_layer.Execute(command)

    def _apply_activation_energy_graph_format(self, graph_layer) -> None:
        """Apply axis frame and tick style for activation-energy fit graphs."""
        x_axis_label = self._axis_title_markup("lnt")
        y_axis_label = self._axis_title_markup("ln(-ln(1-α))")
        commands = [
            "rescale;",
            "layer.x.showAxes = 3;",
            "layer.y.showAxes = 3;",
            f"layer.x.thickness = {_ORIGIN_AXIS_LINE_WIDTH};",
            f"layer.x2.thickness = {_ORIGIN_AXIS_LINE_WIDTH};",
            f"layer.y.thickness = {_ORIGIN_AXIS_LINE_WIDTH};",
            f"layer.y2.thickness = {_ORIGIN_AXIS_LINE_WIDTH};",
            "layer.x.ticks = 5;",
            "layer.y.ticks = 5;",
            "layer.x2.ticks = 0;",
            "layer.y2.ticks = 0;",
            "label -r title;",
            f"label -xb {x_axis_label};",
            f"label -yl {y_axis_label};",
            "xb.show = 1;",
            "yl.show = 1;",
            "win -r;",
        ]
        for command in commands:
            graph_layer.Execute(command)

    def close(self) -> None:
        """Release COM control without closing Origin.

        The GUI intentionally leaves Origin open after export so the user can
        inspect or close it manually. This method only drops COM references and
        uninitializes COM in the worker thread.
        """
        if self._app is not None:
            self._app = None
            self._process = None
            self.available = False

        if self._pythoncom is not None:
            try:
                self._pythoncom.CoUninitialize()
            except Exception:
                pass
            self._pythoncom = None
