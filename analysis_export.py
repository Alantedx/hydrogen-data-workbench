"""Qt-independent calculation and Origin adapter, ported from legacy_tk/main.py."""
from __future__ import annotations

from collections.abc import Hashable
from dataclasses import replace
from pathlib import Path
import math
import pandas as pd
from config import PLOT_CATEGORIES, device_formula_params
from data_filter import clip_time_range, clip_heating_value_range
from excel_writer import write_to_excel, append_fit_parameters_to_excel
from formula_engine import FormulaEngine
from parser import DataBlock
from origin_plotter import OriginCurve, OriginPlotter
from zero_math import apply_absorption_zero_point, apply_zero_point
from worker import logger
from export_guard import staged_excel, revision
from shutil import copyfile

_ABSORPTION_CATEGORY = "吸氢"
_DESORPTION_CATEGORY = "放氢"
_TPD_CATEGORY = "TPD"
_TIME_RANGE_CATEGORIES = {_ABSORPTION_CATEGORY, _DESORPTION_CATEGORY}
_DESORPTION_LIKE_CATEGORIES = {_DESORPTION_CATEGORY, _TPD_CATEGORY}
_BOLTZMANN_FIT_CATEGORIES = {_DESORPTION_CATEGORY, _ABSORPTION_CATEGORY, _TPD_CATEGORY}
_TPD_X_AXIS_FROM = 150.0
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


def _fit_result_key(block: DataBlock) -> Hashable:
    return block.metadata.get("_fit_key") or block.block_index


def _source_group_key(block: DataBlock) -> Hashable:
    return (
        block.metadata.get("_source_path")
        or block.metadata.get("_source_stem")
        or block.block_index
    )


def _params_for_block(params: dict | None, block: DataBlock) -> dict:
    block_params = dict(params or {})
    mass_value = block.metadata.get("_export_mass_mg")
    if mass_value not in (None, ""):
        block_params["MASS"] = str(mass_value)
    return block_params



def clip_blocks(blocks, category, limit):
    result = []
    for block in blocks:
        meta = dict(block.metadata)
        if category == "TPD":
            meta["_tpd_peak_source_df"] = block.df
            df = clip_heating_value_range(block.df, limit, "Reactor_C")
        else:
            df = clip_time_range(block.df, limit)
        if df.empty:
            raise ValueError(f"{meta['_sheet_name']} 在选定范围内无数据")
        result.append(replace(block, metadata=meta, df=df))
    return result


class Analysis:
    def __init__(self):
        self.engine = FormulaEngine()

    def export(self, blocks, category, limit, settings, path, expected):
        for block in blocks:
            block.metadata["_export_mass_mg"] = settings[_source_group_key(block)][1]
        blocks = self._prepare_export_blocks(blocks, category, {k:v[0] for k,v in settings.items()})
        params = device_formula_params()
        peak = 0.0
        for block in blocks:
            calc = self.engine.apply(block.df, category, params=_params_for_block(params, block))
            if calc.warnings or "H2_total_wt" not in calc.df:
                raise ValueError("容量计算失败：" + "；".join(calc.warnings))
            values = calc.df["H2_total_wt"]
            if not values.map(math.isfinite).all():
                raise ValueError("容量中有无效值")
            peak = max(peak, float(values.max()))
        with staged_excel(path, expected) as stage:
            write_to_excel(blocks, stage, category=category, formula_engine=self.engine, params=params)
        saved = revision(path)
        try:
            tables, fitted = self._do_origin_plot(blocks, path, category, params, x_axis_to=limit)
            for block in blocks:
                key = _fit_result_key(block)
                if not tables.get(key) or len(fitted.get(key, [])) < len(block.df):
                    raise ValueError(f"{block.metadata['_sheet_name']} 缺少完整拟合数据")
            with staged_excel(path, saved) as stage:
                copyfile(path, stage)
                append_fit_parameters_to_excel(blocks, stage, tables, fitted,
                    fitted_y_header=_fitted_y_header(category), fitted_x_values=self._last_fitted_x_values)
        except Exception as exc:
            raise RuntimeError(f"Excel 已保存到 {path}，Origin 拟合或写回失败：{exc}") from exc
        return self._last_export_png, peak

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
        """Create Origin graphs for each block. Return per-source fit data."""
        logger.info(
            "Origin export started: category=%s blocks=%d excel=%s x_axis_to=%s",
            category,
            len(blocks),
            excel_path,
            x_axis_to,
        )
        owns_plotter = plotter is None
        if plotter is None:
            plotter = OriginPlotter()
        self._last_export_png: Path | None = None
        if not plotter.available:
            logger.warning("Origin not available: %s", plotter.error_msg)
            self._last_fitted_x_values = {}
            if owns_plotter:
                plotter.close()
            raise RuntimeError(plotter.error_msg or "Origin 不可用")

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
                    output_path=excel_path,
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
                if not result or not Path(result.path).is_file():
                    raise RuntimeError("未生成 Origin 项目")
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
                proj_path = excel_path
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
                if not result or not Path(result.path).is_file():
                    raise RuntimeError("未生成 Origin 项目")
                if result and getattr(result, "png_path", None):
                    self._last_export_png = result.png_path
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
