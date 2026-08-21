"""Kissinger activation-energy fitting for TPD/DSC peak temperatures.

For each run the user supplies the heating rate ``beta`` (°C/min) and the
peak temperature ``Tp`` (°C).  The Kissinger relation is

    ln(beta / Tp_K^2) = -Ea / (R * Tp_K) + ln(A * R / Ea)

so the activation energy follows from the slope of ``ln(beta/Tp^2)``
against ``1000/Tp``.  At least three runs with distinct heating rates are
required; the fit mirrors the guardrail in the laboratory workbench manual
(“β 不能重复”, “至少 3 个有效点”).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font

from config import load_device_config


class KissingerError(RuntimeError):
    """Raised when Kissinger input cannot be fitted safely."""


@dataclass
class KissingerPoint:
    beta_c_per_min: float
    tp_c: float
    x: float  # 1000 / Tp(K)
    y: float  # ln(beta / Tp_K^2)


@dataclass
class KissingerFit:
    points: list[KissingerPoint] = field(default_factory=list)
    slope: float = float("nan")
    intercept: float = float("nan")
    ea_kj_mol: float = float("nan")
    pre_exp_factor: float = float("nan")
    r_squared: float = float("nan")

    @property
    def valid(self) -> bool:
        return len(self.points) >= 3 and math.isfinite(self.slope)


def _validate_points(points: list[tuple[float, float]]) -> None:
    if len(points) < 3:
        raise KissingerError("至少需要 3 组不同升温速率的 TPD/DSC 数据")
    betas = [beta for beta, _tp in points]
    if len(set(betas)) != len(betas):
        raise KissingerError("升温速率 β 不能重复")
    for beta, tp_c in points:
        if not math.isfinite(beta) or beta <= 0:
            raise KissingerError(f"升温速率必须为正数: {beta}")
        if not math.isfinite(tp_c) or tp_c <= -273.15:
            raise KissingerError(f"峰温无效: {tp_c}")


def linear_fit(points: list[tuple[float, float]]) -> tuple[float, float, float]:
    """Return slope, intercept, R^2 (nan when not enough data)."""
    if len(points) < 2:
        return float("nan"), float("nan"), float("nan")
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    x_mean = sum(xs) / len(xs)
    y_mean = sum(ys) / len(ys)
    ss_xx = sum((x - x_mean) ** 2 for x in xs)
    if ss_xx == 0:
        return float("nan"), float("nan"), float("nan")
    slope = sum((x - x_mean) * (y - y_mean) for x, y in points) / ss_xx
    intercept = y_mean - slope * x_mean
    residuals = [y - (slope * x + intercept) for x, y in points]
    rss = sum(residual**2 for residual in residuals)
    ss_tot = sum((y - y_mean) ** 2 for y in ys)
    r_squared = 1.0 if ss_tot == 0 and rss == 0 else (1 - rss / ss_tot if ss_tot else float("nan"))
    return slope, intercept, r_squared


def fit_kissinger(points: list[tuple[float, float]]) -> KissingerFit:
    """Fit the Kissinger relation from (beta, Tp) pairs."""
    _validate_points(points)
    fit_points: list[KissingerPoint] = []
    for beta, tp_c in points:
        tp_k = tp_c + 273.15
        fit_points.append(
            KissingerPoint(
                beta_c_per_min=beta,
                tp_c=tp_c,
                x=1000.0 / tp_k,
                y=math.log(beta / (tp_k * tp_k)),
            )
        )
    slope, intercept, r_squared = linear_fit(
        [(point.x, point.y) for point in fit_points]
    )
    ea_kj_mol = float("nan")
    pre_exp_factor = float("nan")
    if math.isfinite(slope):
        gas_constant = float(load_device_config()["gas_constant_j_mol_k"])
        # x = 1000/Tp, so slope = -Ea/(R*1000); Ea (J/mol) = -slope*R*1000.
        ea_j_mol = -slope * gas_constant * 1000.0
        ea_kj_mol = ea_j_mol / 1000.0
        if math.isfinite(intercept):
            # ln(beta/Tp^2) = intercept + slope*1000/Tp
            # intercept = ln(A*R/Ea)  ->  A = exp(intercept) * Ea / R
            pre_exp_factor = math.exp(intercept) * ea_j_mol / gas_constant
    return KissingerFit(
        points=fit_points,
        slope=slope,
        intercept=intercept,
        ea_kj_mol=ea_kj_mol,
        pre_exp_factor=pre_exp_factor,
        r_squared=r_squared,
    )


def write_kissinger_excel(fit: KissingerFit, output_path: str | Path) -> Path:
    """Write the Kissinger fit sheet and a summary sheet to Excel."""
    output = Path(output_path)
    wb = Workbook()
    wb.remove(wb.active)

    bold_font = Font(bold=True)
    centered = Alignment(horizontal="center")

    data_ws = wb.create_sheet("Kissinger拟合数据")
    headers = ("升温速率β(℃/min)", "峰温Tp(℃)", "1000/Tp", "ln(β/Tp²)")
    for column, header in enumerate(headers, start=1):
        cell = data_ws.cell(row=1, column=column, value=header)
        cell.font = bold_font
        cell.alignment = centered
    for row_index, point in enumerate(fit.points, start=2):
        values = (
            point.beta_c_per_min,
            point.tp_c,
            point.x,
            point.y,
        )
        for column, value in enumerate(values, start=1):
            data_ws.cell(row=row_index, column=column, value=value)

    summary = wb.create_sheet("Kissinger汇总")
    rows = (
        ("有效点数", len(fit.points)),
        ("斜率", fit.slope),
        ("截距", fit.intercept),
        ("表观活化能 Ea (kJ/mol)", fit.ea_kj_mol),
        ("指前因子 A (1/min)", fit.pre_exp_factor),
        ("R²", fit.r_squared),
    )
    for row_index, (name, value) in enumerate(rows, start=1):
        cell = summary.cell(row=row_index, column=1, value=name)
        cell.font = bold_font
        summary.cell(row=row_index, column=2, value=value)

    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        wb.save(output)
    except PermissionError as exc:
        raise PermissionError(
            f"无法保存 {output}，请关闭正在占用该文件的 Excel/WPS"
        ) from exc
    finally:
        wb.close()
    return output
