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
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font
from scipy.signal import savgol_filter

from config import load_device_config

_PLOT_FONTS = [
    "Microsoft YaHei",
    "PingFang SC",
    "Noto Sans CJK SC",
    "SimHei",
    "DejaVu Sans",
]

_BETA_PATTERNS = (
    re.compile(
        r"(?:beta|β)\s*[=_-]?\s*(\d+(?:\.\d+)?)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?<![\d.])(\d+(?:\.\d+)?)\s*(?:°?\s*c|℃|k)\s*(?:/|per|_|-)?\s*min",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?<![\d.])(\d+(?:\.\d+)?)\s*(?:kmin|cmin)",
        re.IGNORECASE,
    ),
)

_PEAK_COL_RE = re.compile(
    r"dsc|heat\s*flow|flow|mw|dtg|rate|deriv|ms\b|ion|signal|电流|热流|速率|导数",
    re.IGNORECASE,
)
_CUMULATIVE_COL_RE = re.compile(
    r"h2|wt|lp|hp|pressure|bar|mass|weight|tg\b|capacity|容量|放氢|吸氢|压力|质量",
    re.IGNORECASE,
)
_TEMP_COL_RE = re.compile(r"temp|reactor|t\s*\(|温度|℃|°c", re.IGNORECASE)
_TIME_COL_RE = re.compile(r"time|时间|min|sec", re.IGNORECASE)


class KissingerError(RuntimeError):
    """Raised when Kissinger input cannot be fitted safely."""


@dataclass
class KissingerCurve:
    """Parsed and processed TPD/DSC heating curve used for peak extraction & plotting."""

    label: str
    temp_c: np.ndarray
    signal: np.ndarray
    rate: np.ndarray  # derivative d(signal)/dT (cumulative) or baseline-corrected peak (DSC/MS)
    signal_kind: str  # "cumulative" | "peak"
    signal_name: str = ""
    detected_beta: float | None = None
    detected_tp_c: float | None = None
    beta_source: str = ""
    note: str = ""


@dataclass
class KissingerScanItem:
    """One scanned source (file or Excel sheet) ready for confirmation in the UI."""

    label: str
    source_path: Path
    beta_c_per_min: float | None = None
    tp_c: float | None = None
    curve: KissingerCurve | None = None
    note: str = ""


@dataclass
class KissingerPoint:
    beta_c_per_min: float
    tp_c: float
    x: float  # 1000 / Tp(K)
    y: float  # ln(beta / Tp_K^2)
    source_name: str = ""


@dataclass
class KissingerFit:
    points: list[KissingerPoint] = field(default_factory=list)
    slope: float = float("nan")
    intercept: float = float("nan")
    slope_se: float = float("nan")
    intercept_se: float = float("nan")
    ea_kj_mol: float = float("nan")
    ea_se_kj_mol: float = float("nan")
    pre_exp_factor: float = float("nan")
    r_squared: float = float("nan")

    @property
    def valid(self) -> bool:
        return len(self.points) >= 3 and math.isfinite(self.slope)


def extract_beta_from_name(name: str) -> float | None:
    """Try extracting heating rate beta (℃/min or K/min) from a filename or sheet title."""
    for pattern in _BETA_PATTERNS:
        match = pattern.search(name)
        if match:
            try:
                value = float(match.group(1))
            except ValueError:
                continue
            if 0.05 <= value <= 500.0:
                return value
    return None


def _estimate_beta_from_ramp(time_min: np.ndarray, temp_c: np.ndarray) -> float | None:
    """Estimate heating rate dT/dt (℃/min) over the linear heating ramp."""
    mask = np.isfinite(time_min) & np.isfinite(temp_c)
    t = time_min[mask]
    T = temp_c[mask]
    if t.size < 6:
        return None
    order = np.argsort(t)
    t, T = t[order], T[order]
    peak_idx = int(np.argmax(T))
    if peak_idx >= 5:
        t, T = t[: peak_idx + 1], T[: peak_idx + 1]
    t_span = float(t[-1] - t[0])
    T_span = float(T[-1] - T[0])
    if t_span <= 0.1 or T_span < 15.0:
        return None
    lo = float(T[0]) + 0.15 * T_span
    hi = float(T[0]) + 0.85 * T_span
    ramp = (T >= lo) & (T <= hi)
    if int(np.sum(ramp)) < 4:
        ramp = np.ones_like(T, dtype=bool)
    tr, Tr = t[ramp], T[ramp]
    dt = tr - float(np.mean(tr))
    ss_xx = float(np.sum(dt * dt))
    if ss_xx <= 1e-12:
        return None
    slope = float(np.sum(dt * (Tr - float(np.mean(Tr)))) / ss_xx)
    if slope <= 0.05 or slope > 500.0:
        return None
    pred = float(np.mean(Tr)) + slope * dt
    ss_res = float(np.sum((Tr - pred) ** 2))
    ss_tot = float(np.sum((Tr - float(np.mean(Tr))) ** 2))
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0
    if r2 < 0.90:
        return None
    return round(slope, 2)


def _savgol_smooth(values: np.ndarray) -> np.ndarray:
    n = values.size
    if n < 5:
        return values.copy()
    win = max(5, min(31, int(round(n * 0.09))))
    if win % 2 == 0:
        win += 1
    if win > n:
        win = n if n % 2 == 1 else n - 1
    if win < 5:
        return values.copy()
    poly = 3 if win >= 7 else 2
    return savgol_filter(values, window_length=win, polyorder=poly)


def _parabolic_peak_x(xs: np.ndarray, ys: np.ndarray, idx: int) -> float:
    """Sub-grid parabolic refinement of peak position around index idx."""
    if idx <= 0 or idx >= xs.size - 1:
        return float(xs[idx])
    y0, y1, y2 = float(ys[idx - 1]), float(ys[idx]), float(ys[idx + 1])
    denom = y0 - 2.0 * y1 + y2
    if abs(denom) <= 1e-12:
        return float(xs[idx])
    delta = 0.5 * (y0 - y2) / denom
    if abs(delta) > 1.0:
        return float(xs[idx])
    step = float(xs[idx + 1] - xs[idx]) if delta >= 0 else float(xs[idx] - xs[idx - 1])
    return float(xs[idx]) + delta * step


def analyze_curve(
    temp_c: np.ndarray | list[float],
    signal: np.ndarray | list[float],
    *,
    time_min: np.ndarray | list[float] | None = None,
    label: str = "",
    signal_name: str = "",
    signal_kind: str = "auto",
) -> KissingerCurve | None:
    """Smooth a TPD/DSC curve, estimate heating rate beta, and locate peak temperature Tp."""
    T_raw = np.asarray(temp_c, dtype=float)
    y_raw = np.asarray(signal, dtype=float)
    t_raw = None if time_min is None else np.asarray(time_min, dtype=float)

    mask = np.isfinite(T_raw) & np.isfinite(y_raw)
    if t_raw is not None and t_raw.shape == T_raw.shape:
        mask &= np.isfinite(t_raw)
    T = T_raw[mask]
    y = y_raw[mask]
    t = t_raw[mask] if (t_raw is not None and t_raw.shape == T_raw.shape) else None

    if T.size < 7:
        return None

    beta_est = _estimate_beta_from_ramp(t, T) if t is not None else None
    beta_src = "升温曲线" if beta_est is not None else ""
    if beta_est is None and label:
        beta_est = extract_beta_from_name(label)
        if beta_est is not None:
            beta_src = "文件名"

    # Keep heating segment up to maximum temperature to exclude cooling tail.
    if t is not None:
        order_t = np.argsort(t)
        T_seq, y_seq = T[order_t], y[order_t]
    else:
        T_seq, y_seq = T, y
    max_t_idx = int(np.argmax(T_seq))
    if max_t_idx >= 6:
        T_seq, y_seq = T_seq[: max_t_idx + 1], y_seq[: max_t_idx + 1]

    T_min, T_max = float(np.min(T_seq)), float(np.max(T_seq))
    if T_max - T_min < 10.0 or float(np.ptp(y_seq)) <= 1e-12:
        return None

    # Sort by temperature and average duplicate temperatures, then resample uniformly.
    order_T = np.argsort(T_seq)
    T_sorted, y_sorted = T_seq[order_T], y_seq[order_T]
    T_uniq, inv = np.unique(T_sorted, return_inverse=True)
    if T_uniq.size < 7:
        return None
    y_uniq = np.bincount(inv, weights=y_sorted) / np.bincount(inv)

    n_grid = min(max(int(T_uniq.size), 120), 600)
    T_grid = np.linspace(float(T_uniq[0]), float(T_uniq[-1]), n_grid)
    y_grid = np.interp(T_grid, T_uniq, y_uniq)
    y_smooth = _savgol_smooth(y_grid)

    kind = signal_kind
    if kind == "auto":
        if signal_name and _PEAK_COL_RE.search(signal_name):
            kind = "peak"
        elif signal_name and _CUMULATIVE_COL_RE.search(signal_name):
            kind = "cumulative"
        else:
            pad = max(3, n_grid // 20)
            y_start = float(np.median(y_smooth[:pad]))
            y_end = float(np.median(y_smooth[-pad:]))
            span = max(float(np.ptp(y_smooth)), 1e-12)
            # Cumulative TPD/TGA curves exhibit a net step change from start to end;
            # DSC/MS/DTG curves return close to baseline on both ends.
            kind = "cumulative" if abs(y_end - y_start) >= 0.35 * span else "peak"

    # Trim extreme 3% boundary edges to avoid Savitzky-Golay end artifacts.
    margin = max(2, int(n_grid * 0.03))
    if kind == "cumulative":
        rate_raw = np.gradient(y_smooth, T_grid)
        rate_smooth = _savgol_smooth(rate_raw)
        inner = rate_smooth[margin:-margin]
        # Orient derivative positively along dominant step direction (desorption rise or TGA mass loss).
        if abs(float(np.min(inner))) > abs(float(np.max(inner))):
            rate_plot = -rate_smooth
        else:
            rate_plot = rate_smooth
        peak_idx = margin + int(np.argmax(rate_plot[margin:-margin]))
        tp_c = round(_parabolic_peak_x(T_grid, rate_plot, peak_idx), 2)
        note = f"TPD 微分峰温 ({signal_name or '累积曲线'})"
    else:
        pad = max(3, n_grid // 20)
        y_lo = float(np.median(y_smooth[:pad]))
        y_hi = float(np.median(y_smooth[-pad:]))
        baseline = np.linspace(y_lo, y_hi, n_grid)
        net = y_smooth - baseline
        inner = net[margin:-margin]
        # Flip downward endothermic DSC peaks upward for consistent peak display.
        if abs(float(np.min(inner))) > abs(float(np.max(inner))):
            rate_plot = -net
        else:
            rate_plot = net
        peak_idx = margin + int(np.argmax(rate_plot[margin:-margin]))
        tp_c = round(_parabolic_peak_x(T_grid, rate_plot, peak_idx), 2)
        note = f"DSC/速率直接峰温 ({signal_name or '峰形曲线'})"

    return KissingerCurve(
        label=label,
        temp_c=T_grid,
        signal=y_smooth,
        rate=rate_plot,
        signal_kind=kind,
        signal_name=signal_name,
        detected_beta=beta_est,
        detected_tp_c=tp_c,
        beta_source=beta_src,
        note=note,
    )


def _scan_delimited_curve(path: Path) -> KissingerCurve | None:
    """Fallback parser for 2/3-column CSV/TXT/XY TPD or DSC curves."""
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    headers: list[str] = []
    rows: list[list[float]] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p for p in re.split(r"[,\t; ]+", line) if p]
        if len(parts) < 2:
            continue
        try:
            nums = [float(p) for p in parts]
        except ValueError:
            if not rows:
                headers = parts
            continue
        if rows and len(nums) != len(rows[0]):
            continue
        rows.append(nums)
    if len(rows) < 7:
        return None
    arr = np.asarray(rows, dtype=float)
    n_cols = arr.shape[1]

    time_idx = temp_idx = sig_idx = None
    if headers and len(headers) >= n_cols:
        for idx, h in enumerate(headers[:n_cols]):
            if time_idx is None and _TIME_COL_RE.search(h):
                time_idx = idx
            elif temp_idx is None and _TEMP_COL_RE.search(h):
                temp_idx = idx
            elif sig_idx is None and (_PEAK_COL_RE.search(h) or _CUMULATIVE_COL_RE.search(h)):
                sig_idx = idx

    if temp_idx is None:
        if n_cols >= 3 and time_idx == 0:
            temp_idx = 1
        elif n_cols >= 3 and time_idx is None:
            # Assume (Time, Temp, Signal) when 3+ columns start near 0 and increase.
            temp_idx = 1
            time_idx = 0
        else:
            temp_idx = 0
    if sig_idx is None:
        candidates = [i for i in range(n_cols) if i not in (time_idx, temp_idx)]
        if not candidates:
            return None
        sig_idx = candidates[-1]

    sig_name = headers[sig_idx] if (headers and sig_idx < len(headers)) else ""
    return analyze_curve(
        arr[:, temp_idx],
        arr[:, sig_idx],
        time_min=arr[:, time_idx] if time_idx is not None else None,
        label=path.stem,
        signal_name=sig_name,
    )


def _scan_single_file(path: Path, encoding: str = "auto", min_rows: int = 10) -> KissingerScanItem:
    """Parse one TPD/DSC TXT or CSV file and extract suggested (beta, Tp) + curve."""
    from data_filter import mark_auto_filter
    from parser import parse_txt

    curve: KissingerCurve | None = None
    if path.suffix.lower() == ".txt":
        try:
            blocks = parse_txt(path, encoding=encoding)
        except Exception:
            blocks = []
        if blocks:
            mark_auto_filter(blocks, min_rows=min_rows)
            valid = [b for b in blocks if not b.is_auto_filtered] or blocks
            block = max(valid, key=lambda b: len(b.df))
            df = block.df
            temp_col = "Reactor_C" if "Reactor_C" in df.columns else ("Temp_C" if "Temp_C" in df.columns else None)
            sig_col = next(
                (c for c in ("H2_total_wt", "H2_LP_wt", "LP_bar", "HP_bar") if c in df.columns),
                None,
            )
            if temp_col and sig_col:
                t_vals = df["Time_min"].to_numpy(dtype=float) if "Time_min" in df.columns else None
                curve = analyze_curve(
                    df[temp_col].to_numpy(dtype=float),
                    df[sig_col].to_numpy(dtype=float),
                    time_min=t_vals,
                    label=path.stem,
                    signal_name=sig_col,
                    signal_kind="cumulative",
                )

    if curve is None:
        curve = _scan_delimited_curve(path)

    beta = curve.detected_beta if curve is not None else extract_beta_from_name(path.name)
    tp_c = curve.detected_tp_c if curve is not None else None
    note = curve.note if curve is not None else "未自动识别曲线，请手动填写 β 与 Tp"
    return KissingerScanItem(
        label=path.name,
        source_path=path,
        beta_c_per_min=beta,
        tp_c=tp_c,
        curve=curve,
        note=note,
    )


def _scan_excel_workbook(path: Path) -> list[KissingerScanItem]:
    """Parse a multi-sheet Excel workbook where each sheet is one heating-rate TPD/DSC run."""
    wb = load_workbook(path, read_only=True, data_only=True)
    items: list[KissingerScanItem] = []
    try:
        for ws in wb.worksheets:
            headers: list[str] = []
            rows: list[list[float]] = []
            for row in ws.iter_rows(min_row=1, max_col=6, values_only=True):
                nums = []
                text_cells = []
                for cell in row:
                    if cell is None or isinstance(cell, bool):
                        continue
                    try:
                        v = float(cell)
                        if math.isfinite(v):
                            nums.append(v)
                    except (TypeError, ValueError):
                        text_cells.append(str(cell).strip())
                if len(nums) >= 2 and not text_cells:
                    if not rows or len(nums) == len(rows[0]):
                        rows.append(nums)
                elif not rows and text_cells:
                    headers = text_cells
            curve = None
            if len(rows) >= 7:
                arr = np.asarray(rows, dtype=float)
                n_cols = arr.shape[1]
                time_idx = temp_idx = sig_idx = None
                if headers and len(headers) >= n_cols:
                    for idx, h in enumerate(headers[:n_cols]):
                        if time_idx is None and _TIME_COL_RE.search(h):
                            time_idx = idx
                        elif temp_idx is None and _TEMP_COL_RE.search(h):
                            temp_idx = idx
                        elif sig_idx is None and (_PEAK_COL_RE.search(h) or _CUMULATIVE_COL_RE.search(h)):
                            sig_idx = idx
                if temp_idx is None:
                    if n_cols >= 3:
                        time_idx, temp_idx = 0, 1
                    else:
                        temp_idx = 0
                if sig_idx is None:
                    cands = [i for i in range(n_cols) if i not in (time_idx, temp_idx)]
                    sig_idx = cands[-1] if cands else 1
                sig_name = headers[sig_idx] if (headers and sig_idx < len(headers)) else ""
                curve = analyze_curve(
                    arr[:, temp_idx],
                    arr[:, sig_idx],
                    time_min=arr[:, time_idx] if time_idx is not None else None,
                    label=ws.title,
                    signal_name=sig_name,
                )
            beta = curve.detected_beta if curve is not None else extract_beta_from_name(ws.title)
            tp_c = curve.detected_tp_c if curve is not None else None
            items.append(
                KissingerScanItem(
                    label=ws.title,
                    source_path=path,
                    beta_c_per_min=beta,
                    tp_c=tp_c,
                    curve=curve,
                    note=curve.note if curve is not None else "未自动识别曲线，请手动填写 β 与 Tp",
                )
            )
    finally:
        wb.close()
    if len(items) < 3:
        raise KissingerError("Excel 工作簿至少需要 3 个不同升温速率的工作表")
    return items


def scan_kissinger_sources(
    paths: list[str | Path],
    *,
    encoding: str = "auto",
    min_rows: int = 10,
) -> list[KissingerScanItem]:
    """Scan either one multi-sheet Excel workbook or >=3 TPD/DSC TXT/CSV files."""
    path_objs = [Path(p) for p in paths]
    if len(path_objs) == 1 and path_objs[0].suffix.lower() in (".xlsx", ".xlsm"):
        return _scan_excel_workbook(path_objs[0])
    if len(path_objs) < 3:
        raise KissingerError("至少选择三个升温速率不同的文件（或一个含 ≥3 个工作表的 Excel）")
    return [_scan_single_file(p, encoding=encoding, min_rows=min_rows) for p in path_objs]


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


def fit_kissinger(
    points: list[tuple[float, float]],
    *,
    source_names: list[str] | None = None,
) -> KissingerFit:
    """Fit the Kissinger relation from (beta, Tp) pairs, including standard error on Ea."""
    _validate_points(points)
    fit_points: list[KissingerPoint] = []
    for idx, (beta, tp_c) in enumerate(points):
        tp_k = tp_c + 273.15
        fit_points.append(
            KissingerPoint(
                beta_c_per_min=beta,
                tp_c=tp_c,
                x=1000.0 / tp_k,
                y=math.log(beta / (tp_k * tp_k)),
                source_name=source_names[idx] if (source_names and idx < len(source_names)) else "",
            )
        )
    xy = [(point.x, point.y) for point in fit_points]
    slope, intercept, r_squared = linear_fit(xy)
    slope_se = float("nan")
    intercept_se = float("nan")
    ea_kj_mol = float("nan")
    ea_se_kj_mol = float("nan")
    pre_exp_factor = float("nan")
    if math.isfinite(slope):
        gas_constant = float(load_device_config()["gas_constant_j_mol_k"])
        # x = 1000/Tp, so slope = -Ea/(R*1000); Ea (J/mol) = -slope*R*1000.
        ea_j_mol = -slope * gas_constant * 1000.0
        ea_kj_mol = ea_j_mol / 1000.0
        n = len(xy)
        if n > 2:
            xs = [p[0] for p in xy]
            x_mean = sum(xs) / n
            ss_xx = sum((x - x_mean) ** 2 for x in xs)
            rss = sum((y - (slope * x + intercept)) ** 2 for x, y in xy)
            if ss_xx > 0:
                s2 = max(rss, 0.0) / (n - 2)
                slope_se = math.sqrt(s2 / ss_xx)
                intercept_se = math.sqrt(s2 * (1.0 / n + (x_mean * x_mean) / ss_xx))
                ea_se_kj_mol = slope_se * gas_constant
        if math.isfinite(intercept):
            # ln(beta/Tp^2) = intercept + slope*1000/Tp
            # intercept = ln(A*R/Ea)  ->  A = exp(intercept) * Ea / R
            pre_exp_factor = math.exp(intercept) * ea_j_mol / gas_constant
    return KissingerFit(
        points=fit_points,
        slope=slope,
        intercept=intercept,
        slope_se=slope_se,
        intercept_se=intercept_se,
        ea_kj_mol=ea_kj_mol,
        ea_se_kj_mol=ea_se_kj_mol,
        pre_exp_factor=pre_exp_factor,
        r_squared=r_squared,
    )


def plot_kissinger(
    fit: KissingerFit,
    output_png: str | Path,
    *,
    curves: list[KissingerCurve] | None = None,
    title: str = "Kissinger 活化能拟合",
) -> Path:
    """Render a publication-style Kissinger figure (peak extraction + linear fit) without pyplot."""
    from matplotlib import rc_context
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    if not fit.valid:
        raise KissingerError("Kissinger 拟合结果无效，无法绘图")

    out = Path(output_png)
    out.parent.mkdir(parents=True, exist_ok=True)
    indexed_curves = [
        (idx, c) for idx, c in enumerate(curves or [])
        if c is not None and c.temp_c.size > 1
    ]

    with rc_context({"font.sans-serif": _PLOT_FONTS, "axes.unicode_minus": False}):
        if indexed_curves:
            fig = Figure(figsize=(10.4, 4.4), dpi=200, layout="constrained")
            ax_peak, ax_fit = fig.subplots(1, 2)
            palette = ["#0F62FE", "#DA1E28", "#198038", "#8A3FFC", "#D97706", "#007D79"]
            for plot_i, (idx, curve) in enumerate(indexed_curves):
                color = palette[plot_i % len(palette)]
                pt = fit.points[idx] if idx < len(fit.points) else None
                tp_mark = pt.tp_c if pt is not None else curve.detected_tp_c
                beta_lbl = f"{pt.beta_c_per_min:g} ℃/min" if pt is not None else curve.label
                peak_max = float(np.max(np.abs(curve.rate))) or 1.0
                norm_rate = curve.rate / peak_max
                ax_peak.plot(curve.temp_c, norm_rate, color=color, lw=1.6, label=beta_lbl)
                if tp_mark is not None:
                    ax_peak.axvline(tp_mark, color=color, ls="--", lw=1.0, alpha=0.75)
                    ax_peak.annotate(
                        f"{tp_mark:.1f}℃",
                        xy=(tp_mark, 1.02),
                        xycoords=("data", "axes fraction"),
                        ha="center",
                        va="bottom",
                        fontsize=7.5,
                        color=color,
                    )
            ax_peak.set_xlabel("Temperature (℃)")
            ax_peak.set_ylabel("Normalized Rate / Peak Signal")
            ax_peak.set_title("TPD / DSC 峰温提取")
            ax_peak.set_ylim(-0.08, 1.15)
            ax_peak.grid(alpha=0.25, ls=":")
            ax_peak.legend(fontsize=8, frameon=False)
        else:
            fig = Figure(figsize=(6.2, 4.5), dpi=200, layout="constrained")
            ax_fit = fig.subplots()

        xs = np.asarray([p.x for p in fit.points], dtype=float)
        ys = np.asarray([p.y for p in fit.points], dtype=float)
        order = np.argsort(xs)
        xs_s, ys_s = xs[order], ys[order]
        ax_fit.plot(xs_s, ys_s, "o", ms=6.5, mfc="#FFFFFF", mec="#0F62FE", mew=1.8, label="Experimental")
        x_line = np.linspace(float(xs_s[0]), float(xs_s[-1]), 100)
        y_line = fit.slope * x_line + fit.intercept
        ax_fit.plot(x_line, y_line, "-", color="#DA1E28", lw=1.8, label="Kissinger Fit")

        for pt in fit.points:
            ax_fit.annotate(
                f"{pt.beta_c_per_min:g}",
                xy=(pt.x, pt.y),
                xytext=(5, 5),
                textcoords="offset points",
                fontsize=8,
                color="#334155",
            )

        ea_txt = (
            f"Ea = {fit.ea_kj_mol:.2f} ± {fit.ea_se_kj_mol:.2f} kJ/mol"
            if math.isfinite(fit.ea_se_kj_mol)
            else f"Ea = {fit.ea_kj_mol:.2f} kJ/mol"
        )
        sign = "+" if fit.intercept >= 0 else "-"
        box_text = (
            f"{ea_txt}\n"
            f"R² = {fit.r_squared:.5f}\n"
            f"y = {fit.slope:.4f}x {sign} {abs(fit.intercept):.4f}"
        )
        ax_fit.text(
            0.04,
            0.06,
            box_text,
            transform=ax_fit.transAxes,
            fontsize=8.5,
            va="bottom",
            ha="left",
            bbox={"boxstyle": "round,pad=0.4", "facecolor": "#F8FAFC", "edgecolor": "#CBD5E1", "alpha": 0.92},
        )
        ax_fit.set_xlabel(r"$1000 / T_p\ (\mathrm{K}^{-1})$")
        ax_fit.set_ylabel(r"$\ln(\beta / T_p^2)$")
        ax_fit.set_title(title)
        ax_fit.grid(alpha=0.25, ls=":")
        ax_fit.legend(fontsize=8.5, frameon=False, loc="upper right")

        FigureCanvasAgg(fig).print_png(str(out))
    return out


def write_kissinger_excel(
    fit: KissingerFit,
    output_path: str | Path,
    *,
    curves: list[KissingerCurve] | None = None,
) -> Path:
    """Write the Kissinger fit sheet, summary sheet, and optional extracted peak curves to Excel."""
    output = Path(output_path)
    wb = Workbook()
    wb.remove(wb.active)

    bold_font = Font(bold=True)
    centered = Alignment(horizontal="center")

    data_ws = wb.create_sheet("Kissinger拟合数据")
    headers = ("升温速率β(℃/min)", "峰温Tp(℃)", "1000/Tp", "ln(β/Tp²)", "拟合值ln(β/Tp²)", "数据源")
    for column, header in enumerate(headers, start=1):
        cell = data_ws.cell(row=1, column=column, value=header)
        cell.font = bold_font
        cell.alignment = centered
    for row_index, point in enumerate(fit.points, start=2):
        y_fit = fit.slope * point.x + fit.intercept if math.isfinite(fit.slope) else None
        values = (
            point.beta_c_per_min,
            point.tp_c,
            point.x,
            point.y,
            y_fit,
            point.source_name,
        )
        for column, value in enumerate(values, start=1):
            data_ws.cell(row=row_index, column=column, value=value)

    summary = wb.create_sheet("Kissinger汇总")
    sign = "+" if fit.intercept >= 0 else "-"
    eq = f"y = {fit.slope:.6f}x {sign} {abs(fit.intercept):.6f}" if math.isfinite(fit.slope) else ""
    rows = (
        ("有效点数", len(fit.points)),
        ("斜率", fit.slope),
        ("截距", fit.intercept),
        ("表观活化能 Ea (kJ/mol)", fit.ea_kj_mol),
        ("指前因子 A (1/min)", fit.pre_exp_factor),
        ("R²", fit.r_squared),
        ("活化能标准误 ±σ_Ea (kJ/mol)", fit.ea_se_kj_mol if math.isfinite(fit.ea_se_kj_mol) else None),
        ("斜率标准误", fit.slope_se if math.isfinite(fit.slope_se) else None),
        ("拟合方程", eq),
    )
    for row_index, (name, value) in enumerate(rows, start=1):
        cell = summary.cell(row=row_index, column=1, value=name)
        cell.font = bold_font
        summary.cell(row=row_index, column=2, value=value)

    usable_curves = [c for c in (curves or []) if c is not None and c.temp_c.size > 0]
    if usable_curves:
        cws = wb.create_sheet("峰温提取曲线")
        col_cursor = 1
        for curve in usable_curves:
            lbl = curve.label or "Curve"
            sub_headers = (f"{lbl}_Temp(℃)", f"{lbl}_Signal", f"{lbl}_RateOrPeak")
            for offset, h in enumerate(sub_headers):
                cell = cws.cell(row=1, column=col_cursor + offset, value=h)
                cell.font = bold_font
                cell.alignment = centered
            for r_idx in range(curve.temp_c.size):
                cws.cell(row=r_idx + 2, column=col_cursor, value=float(curve.temp_c[r_idx]))
                cws.cell(row=r_idx + 2, column=col_cursor + 1, value=float(curve.signal[r_idx]))
                cws.cell(row=r_idx + 2, column=col_cursor + 2, value=float(curve.rate[r_idx]))
            col_cursor += 3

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
