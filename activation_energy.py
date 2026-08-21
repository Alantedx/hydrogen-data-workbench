"""Activation-energy Excel processing for fitted desorption curves."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import math

from openpyxl import load_workbook


@dataclass
class ActivationSheetResult:
    sheet_name: str
    temperature_c: float
    arrhenius_x: float
    arrhenius_y: float
    slope: float
    intercept: float
    rss: float
    r_squared: float
    fit_points: list[tuple[float, float]] = field(default_factory=list)


@dataclass
class ActivationEnergyResult:
    output_path: Path
    sheet_results: list[ActivationSheetResult]


def process_activation_energy_workbook(
    source_path: str | Path,
    temperatures_c: dict[str, float],
) -> ActivationEnergyResult:
    """Calculate activation-energy helper columns and save a sibling workbook."""
    source_path = Path(source_path)
    output_path = source_path.with_name(f"{source_path.stem}nihe.xlsx")
    wb = load_workbook(str(source_path))
    results: list[ActivationSheetResult] = []

    for ws in wb.worksheets:
        if ws.title not in temperatures_c:
            raise ValueError(f"Missing temperature for sheet: {ws.title}")
        result = _process_sheet(ws, float(temperatures_c[ws.title]))
        results.append(result)

    _write_summary_sheet(wb, results)
    wb.save(str(output_path))
    wb.close()
    return ActivationEnergyResult(output_path=output_path, sheet_results=results)


def _process_sheet(ws, temperature_c: float) -> ActivationSheetResult:
    numeric_rows = _read_two_numeric_columns(ws)
    if not numeric_rows:
        raise ValueError(f"Sheet {ws.title} has no numeric time/capacity rows")

    max_capacity = max(capacity for _row, _time, capacity in numeric_rows)
    if max_capacity <= 0:
        raise ValueError(f"Sheet {ws.title} max capacity must be positive")

    calc_col = ws.max_column + 4
    stats_col = calc_col + 4
    first_data_row = numeric_rows[0][0]
    has_header = first_data_row > 1
    if has_header:
        ws.cell(row=1, column=calc_col, value="ln(t)")
        ws.cell(row=1, column=calc_col + 1, value="α")
        ws.cell(row=1, column=calc_col + 2, value="ln(-ln(1-α))")

    fit_points: list[tuple[float, float]] = []
    for row_idx, time_min, capacity in numeric_rows:
        ln_t = math.log(time_min) if time_min > 0 else None
        alpha = capacity / max_capacity
        transformed = _transformed_alpha(alpha)

        ws.cell(row=row_idx, column=calc_col, value=ln_t)
        ws.cell(row=row_idx, column=calc_col + 1, value=alpha)
        ws.cell(row=row_idx, column=calc_col + 2, value=transformed)

        if ln_t is not None and transformed is not None and 0.2 <= alpha <= 0.8:
            fit_points.append((ln_t, transformed))

    slope, intercept, rss, r_squared = linear_fit(fit_points)
    arrhenius_x = 1000 / (temperature_c + 273.15)
    arrhenius_y = intercept / slope if slope and math.isfinite(slope) else float("nan")
    _write_sheet_fit_results(
        ws,
        stats_col,
        slope=slope,
        intercept=intercept,
        rss=rss,
        r_squared=r_squared,
        arrhenius_x=arrhenius_x,
        arrhenius_y=arrhenius_y,
        temperature_c=temperature_c,
    )

    return ActivationSheetResult(
        sheet_name=ws.title,
        temperature_c=temperature_c,
        arrhenius_x=arrhenius_x,
        arrhenius_y=arrhenius_y,
        slope=slope,
        intercept=intercept,
        rss=rss,
        r_squared=r_squared,
        fit_points=fit_points,
    )


def linear_fit(points: list[tuple[float, float]]) -> tuple[float, float, float, float]:
    """Return slope, intercept, residual sum of squares, and R^2."""
    if len(points) < 2:
        return float("nan"), float("nan"), float("nan"), float("nan")

    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    x_mean = sum(xs) / len(xs)
    y_mean = sum(ys) / len(ys)
    ss_xx = sum((x - x_mean) ** 2 for x in xs)
    if ss_xx == 0:
        return float("nan"), float("nan"), float("nan"), float("nan")

    slope = sum((x - x_mean) * (y - y_mean) for x, y in points) / ss_xx
    intercept = y_mean - slope * x_mean
    residuals = [y - (slope * x + intercept) for x, y in points]
    rss = sum(residual ** 2 for residual in residuals)
    ss_tot = sum((y - y_mean) ** 2 for y in ys)
    r_squared = 1.0 if ss_tot == 0 and rss == 0 else (1 - rss / ss_tot if ss_tot else float("nan"))
    return slope, intercept, rss, r_squared


def _read_two_numeric_columns(ws) -> list[tuple[int, float, float]]:
    rows: list[tuple[int, float, float]] = []
    for row_idx in range(1, ws.max_row + 1):
        time_min = _to_float(ws.cell(row=row_idx, column=1).value)
        capacity = _to_float(ws.cell(row=row_idx, column=2).value)
        if time_min is None or capacity is None:
            continue
        rows.append((row_idx, time_min, capacity))
    return rows


def _transformed_alpha(alpha: float) -> float | None:
    if alpha <= 0 or alpha >= 1:
        return None
    value = -math.log(1 - alpha)
    if value <= 0:
        return None
    return math.log(value)


def _write_sheet_fit_results(
    ws,
    stats_col: int,
    *,
    slope: float,
    intercept: float,
    rss: float,
    r_squared: float,
    arrhenius_x: float,
    arrhenius_y: float,
    temperature_c: float,
) -> None:
    rows = [
        ("线性方程", _format_equation(slope, intercept)),
        ("残差平方和", rss),
        ("R^2", r_squared),
        ("x = 1000/(T+273.15)", arrhenius_x),
        ("y = 截距/斜率", arrhenius_y),
        ("温度(℃)", temperature_c),
    ]
    for row_idx, (name, value) in enumerate(rows, start=1):
        ws.cell(row=row_idx, column=stats_col, value=name)
        ws.cell(row=row_idx, column=stats_col + 1, value=value)


def _write_summary_sheet(wb, results: list[ActivationSheetResult]) -> None:
    title = "活化能汇总"
    if title in wb.sheetnames:
        del wb[title]
    ws = wb.create_sheet(title)
    headers = ["Sheet", "温度(℃)", "x", "y", "斜率", "截距", "残差平方和", "R^2"]
    for col_idx, header in enumerate(headers, start=1):
        ws.cell(row=1, column=col_idx, value=header)
    for row_idx, result in enumerate(results, start=2):
        values = [
            result.sheet_name,
            result.temperature_c,
            result.arrhenius_x,
            result.arrhenius_y,
            result.slope,
            result.intercept,
            result.rss,
            result.r_squared,
        ]
        for col_idx, value in enumerate(values, start=1):
            ws.cell(row=row_idx, column=col_idx, value=value)


def _format_equation(slope: float, intercept: float) -> str:
    if not math.isfinite(slope) or not math.isfinite(intercept):
        return "y = nan*x + nan"
    sign = "+" if intercept >= 0 else "-"
    return f"y = {slope:.8g}x {sign} {abs(intercept):.8g}"


def _to_float(value) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number
