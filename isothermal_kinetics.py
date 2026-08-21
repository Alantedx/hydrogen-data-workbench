"""Isothermal hydrogen kinetics: JMAK-Arrhenius fitting and Sharp-Jones
model judgment.

The module implements the laboratory-workbench workflows:

* JMAK: ``alpha = 1 - exp(-(k*t)^n)`` fitted in linear form
  ``ln(-ln(1-alpha)) = n*ln(t) + n*ln(k)`` over a user-checked
  conversion window (default 0.1-0.9);
* Arrhenius: ``ln(k) = ln(A) - Ea/(R*T)`` across temperatures;
* Sharp-Jones: candidate solid-state models ``g(alpha) = k*t`` are
  compared by linearity; Ea is only reported when the same model wins at
  every temperature (or the user forces a common model).

All functions are pure and pandas-free (lists / numpy arrays are enough),
so they stay testable and package-safe.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font

from config import load_device_config


DEFAULT_ALPHA_RANGE = (0.1, 0.9)


class KineticsError(RuntimeError):
    """Raised when kinetic input cannot be processed safely."""


@dataclass
class JMAKResult:
    temperature_c: float
    n: float = float("nan")
    ln_k: float = float("nan")
    k: float = float("nan")
    r_squared: float = float("nan")
    alpha_min: float = DEFAULT_ALPHA_RANGE[0]
    alpha_max: float = DEFAULT_ALPHA_RANGE[1]
    fit_points: list[tuple[float, float]] = field(default_factory=list)

    @property
    def valid(self) -> bool:
        return math.isfinite(self.n) and len(self.fit_points) >= 2


@dataclass
class ArrheniusResult:
    ea_kj_mol: float = float("nan")
    ln_pre_exp: float = float("nan")
    r_squared: float = float("nan")
    points: list[tuple[float, float]] = field(default_factory=list)

    @property
    def valid(self) -> bool:
        return len(self.points) >= 2 and math.isfinite(self.ea_kj_mol)


@dataclass
class ModelScore:
    model: str
    r_squared: float
    slope: float
    intercept: float


@dataclass
class SharpJonesJudgment:
    temperature_c: float
    best_model: str
    best_r_squared: float
    scores: list[ModelScore] = field(default_factory=list)


@dataclass
class SharpJonesResult:
    judgments: list[SharpJonesJudgment] = field(default_factory=list)
    common_model: str | None = None
    consistent: bool = False
    ea_kj_mol: float = float("nan")
    r_squared: float = float("nan")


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


def _window(
    times: list[float],
    alphas: list[float],
    alpha_range: tuple[float, float],
) -> list[tuple[float, float]]:
    if len(times) != len(alphas):
        raise KineticsError("时间与转化率序列长度不一致")
    alpha_min, alpha_max = alpha_range
    if not (0.0 <= alpha_min < alpha_max <= 1.0):
        raise KineticsError(f"无效转化率窗口: {alpha_range}")
    points: list[tuple[float, float]] = []
    for time_value, alpha in zip(times, alphas):
        if not math.isfinite(time_value) or time_value <= 0:
            continue
        if not math.isfinite(alpha) or alpha <= 0 or alpha >= 1:
            continue
        if alpha_min <= alpha <= alpha_max:
            points.append((math.log(time_value), math.log(-math.log(1.0 - alpha))))
    return points


def fit_jmak(
    times: list[float],
    alphas: list[float],
    *,
    temperature_c: float = float("nan"),
    alpha_range: tuple[float, float] = DEFAULT_ALPHA_RANGE,
) -> JMAKResult:
    """Fit the JMAK equation for one isothermal batch."""
    points = _window(times, alphas, alpha_range)
    slope, intercept, r_squared = linear_fit(points)
    n = slope
    ln_k = intercept / slope if math.isfinite(slope) and slope != 0 else float("nan")
    k = math.exp(ln_k) if math.isfinite(ln_k) else float("nan")
    return JMAKResult(
        temperature_c=temperature_c,
        n=n,
        ln_k=ln_k,
        k=k,
        r_squared=r_squared,
        alpha_min=alpha_range[0],
        alpha_max=alpha_range[1],
        fit_points=points,
    )


def fit_arrhenius(results: list[JMAKResult]) -> ArrheniusResult:
    """Fit ln(k) = ln(A) - Ea/(R*T) from per-temperature JMAK results."""
    points: list[tuple[float, float]] = []
    for result in results:
        if not result.valid or not math.isfinite(result.temperature_c):
            continue
        temperature_k = result.temperature_c + 273.15
        if temperature_k <= 0:
            continue
        points.append((1000.0 / temperature_k, result.ln_k))
    slope, intercept, r_squared = linear_fit(points)
    ea_kj_mol = float("nan")
    ln_pre_exp = float("nan")
    if len(points) >= 2 and math.isfinite(slope):
        # x = 1000/T, so slope = -Ea/(R*1000); Ea (kJ/mol) = -slope*R.
        gas_constant = float(load_device_config()["gas_constant_j_mol_k"])
        ea_kj_mol = -slope * gas_constant
        ln_pre_exp = intercept
    return ArrheniusResult(
        ea_kj_mol=ea_kj_mol,
        ln_pre_exp=ln_pre_exp,
        r_squared=r_squared,
        points=points,
    )


def _safe_log1p_neg(alpha: float) -> float:
    value = 1.0 - alpha
    if value <= 0:
        raise ValueError("alpha must be < 1")
    return -math.log(value)


# g(alpha) functions used by Sharp-Jones linearity judgment.
SHARP_JONES_MODELS: dict[str, callable] = {
    "A2": lambda a: (-math.log(1.0 - a)) ** 0.5,
    "A3": lambda a: (-math.log(1.0 - a)) ** (1.0 / 3.0),
    "A4": lambda a: (-math.log(1.0 - a)) ** 0.25,
    "R2": lambda a: 1.0 - (1.0 - a) ** 0.5,
    "R3": lambda a: 1.0 - (1.0 - a) ** (1.0 / 3.0),
    "D1": lambda a: a * a,
    "D2": lambda a: (1.0 - a) * math.log(1.0 - a) + a,
    "D3": lambda a: (1.0 - (1.0 - a) ** (1.0 / 3.0)) ** 2,
    "D4": lambda a: 1.0 - (2.0 * a) / 3.0 - (1.0 - a) ** (2.0 / 3.0),
    "F1": lambda a: -math.log(1.0 - a),
    "F2": lambda a: 1.0 / (1.0 - a) - 1.0,
    "F3": lambda a: 0.5 * ((1.0 - a) ** -2 - 1.0),
    "P2": lambda a: a ** 0.5,
    "P3": lambda a: a ** (1.0 / 3.0),
    "P4": lambda a: a ** 0.25,
}


def judge_sharp_jones(
    times: list[float],
    alphas: list[float],
    *,
    temperature_c: float = float("nan"),
    alpha_range: tuple[float, float] = DEFAULT_ALPHA_RANGE,
) -> SharpJonesJudgment:
    """Score every g(alpha) model by linearity of g(alpha) vs t."""
    alpha_min, alpha_max = alpha_range
    if not (0.0 <= alpha_min < alpha_max <= 1.0):
        raise KineticsError(f"无效转化率窗口: {alpha_range}")
    window: list[tuple[float, float]] = []
    for time_value, alpha in zip(times, alphas):
        if (
            math.isfinite(time_value)
            and math.isfinite(alpha)
            and 0.0 < alpha < 1.0
            and alpha_min <= alpha <= alpha_max
        ):
            window.append((time_value, alpha))
    if len(window) < 3:
        raise KineticsError("转化率窗口内有效点数不足（至少 3 点）")

    scores: list[ModelScore] = []
    for model, gfunc in SHARP_JONES_MODELS.items():
        points = [(time_value, gfunc(alpha)) for time_value, alpha in window]
        slope, intercept, r_squared = linear_fit(points)
        if not math.isfinite(r_squared):
            continue
        scores.append(ModelScore(model, r_squared, slope, intercept))
    if not scores:
        raise KineticsError("所有模型拟合失败")
    best = max(scores, key=lambda score: score.r_squared)
    return SharpJonesJudgment(
        temperature_c=temperature_c,
        best_model=best.model,
        best_r_squared=best.r_squared,
        scores=scores,
    )


def judge_sharp_jones_batch(
    batches: list[tuple[float, list[float], list[float]]],
    *,
    alpha_range: tuple[float, float] = DEFAULT_ALPHA_RANGE,
    forced_model: str | None = None,
) -> SharpJonesResult:
    """Judge models across temperatures; compute Ea only when consistent."""
    judgments = [
        judge_sharp_jones(
            times,
            alphas,
            temperature_c=temperature_c,
            alpha_range=alpha_range,
        )
        for temperature_c, times, alphas in batches
    ]
    if not judgments:
        raise KineticsError("没有可判定的等温批次")
    if forced_model is not None and forced_model not in SHARP_JONES_MODELS:
        raise KineticsError(f"未知模型: {forced_model}")

    models = {judgment.best_model for judgment in judgments}
    common_model = None
    consistent = False
    if forced_model is not None:
        common_model = forced_model
        consistent = True
    elif len(models) == 1:
        common_model = next(iter(models))
        consistent = True

    ea_kj_mol = float("nan")
    r_squared = float("nan")
    if consistent:
        gfunc = SHARP_JONES_MODELS[common_model]
        rate_points: list[tuple[float, float]] = []
        for temperature_c, times, alphas in batches:
            window = [
                (time_value, alpha)
                for time_value, alpha in zip(times, alphas)
                if (
                    math.isfinite(time_value)
                    and math.isfinite(alpha)
                    and 0.0 < alpha < 1.0
                    and alpha_range[0] <= alpha <= alpha_range[1]
                )
            ]
            if len(window) < 2:
                continue
            slope, _intercept, _r2 = linear_fit(
                [(time_value, gfunc(alpha)) for time_value, alpha in window]
            )
            if not math.isfinite(slope) or slope <= 0:
                continue
            temperature_k = temperature_c + 273.15
            if temperature_k <= 0:
                continue
            rate_points.append((1000.0 / temperature_k, math.log(slope)))
        if len(rate_points) >= 2:
            slope, intercept, r_squared = linear_fit(rate_points)
            gas_constant = float(load_device_config()["gas_constant_j_mol_k"])
            ea_kj_mol = -slope * gas_constant

    return SharpJonesResult(
        judgments=judgments,
        common_model=common_model,
        consistent=consistent,
        ea_kj_mol=ea_kj_mol,
        r_squared=r_squared,
    )


def write_kinetics_excel(
    jmak_results: list[JMAKResult],
    arrhenius: ArrheniusResult,
    sharp_jones: SharpJonesResult,
    output_path: str | Path,
) -> Path:
    """Write JMAK, Arrhenius and Sharp-Jones summary sheets to Excel."""
    output = Path(output_path)
    wb = Workbook()
    wb.remove(wb.active)
    bold_font = Font(bold=True)
    centered = Alignment(horizontal="center")

    jmak_ws = wb.create_sheet("JMAK拟合")
    headers = ("温度(℃)", "n", "ln(k)", "k(1/min)", "R²", "α窗口")
    for column, header in enumerate(headers, start=1):
        cell = jmak_ws.cell(row=1, column=column, value=header)
        cell.font = bold_font
        cell.alignment = centered
    for row_index, result in enumerate(jmak_results, start=2):
        values = (
            result.temperature_c,
            result.n,
            result.ln_k,
            result.k,
            result.r_squared,
            f"{result.alpha_min:g}-{result.alpha_max:g}",
        )
        for column, value in enumerate(values, start=1):
            jmak_ws.cell(row=row_index, column=column, value=value)

    arr_ws = wb.create_sheet("Arrhenius")
    arr_headers = ("温度(℃)", "1000/T", "ln(k)")
    for column, header in enumerate(arr_headers, start=1):
        cell = arr_ws.cell(row=1, column=column, value=header)
        cell.font = bold_font
        cell.alignment = centered
    for row_index, point in enumerate(arrhenius.points, start=2):
        arr_ws.cell(row=row_index, column=1, value=1000.0 / point[0] - 273.15)
        arr_ws.cell(row=row_index, column=2, value=point[0])
        arr_ws.cell(row=row_index, column=3, value=point[1])
    summary_start = len(arrhenius.points) + 3
    arr_ws.cell(row=summary_start, column=1, value="表观活化能 Ea (kJ/mol)").font = bold_font
    arr_ws.cell(row=summary_start, column=2, value=arrhenius.ea_kj_mol)
    arr_ws.cell(row=summary_start + 1, column=1, value="ln(A)").font = bold_font
    arr_ws.cell(row=summary_start + 1, column=2, value=arrhenius.ln_pre_exp)
    arr_ws.cell(row=summary_start + 2, column=1, value="R²").font = bold_font
    arr_ws.cell(row=summary_start + 2, column=2, value=arrhenius.r_squared)

    sj_ws = wb.create_sheet("Sharp-Jones判定")
    sj_headers = ("温度(℃)", "最优模型", "R²", "共同模型", "一致性", "Ea(kJ/mol)", "Ea-R²")
    for column, header in enumerate(sj_headers, start=1):
        cell = sj_ws.cell(row=1, column=column, value=header)
        cell.font = bold_font
        cell.alignment = centered
    for row_index, judgment in enumerate(sharp_jones.judgments, start=2):
        values = (
            judgment.temperature_c,
            judgment.best_model,
            judgment.best_r_squared,
            sharp_jones.common_model or "-",
            "是" if sharp_jones.consistent else "否",
            sharp_jones.ea_kj_mol if row_index == 2 else None,
            sharp_jones.r_squared if row_index == 2 else None,
        )
        for column, value in enumerate(values, start=1):
            sj_ws.cell(row=row_index, column=column, value=value)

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
