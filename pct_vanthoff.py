"""PCT / Van't Hoff processing for multi-temperature Sieverts data.

The module mirrors the folder conventions documented for the laboratory
workbench: a sample folder whose name contains ``<mass>mg`` holds one
sub-folder per temperature (``280C``, ``300℃``, ...), each containing
``REH`` (absorption) and ``DEH`` (desorption) folders with pressure-step
TXT files.  ``scan_pct_folder`` detects the layout, parses every file,
concatenates steps per temperature/direction and computes cumulative
hydrogen capacity with the same gas-law formulas as the GUI.  Peak
equilibrium pressure (Peq) candidates are extracted from the plateau
regions; the user confirms/adjusts them before ``run_pct_vanthoff`` fits
the Van't Hoff relation ``ln(Peq) = slope*1000/T + intercept``.

Internal column names remain ASCII (``Time_min``, ``Temp_C``, ``LP_bar``,
``HP_bar``, ``Reactor_C``) and Excel display labels are mapped separately.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font

from config import load_device_config
from parser import DataBlock, parse_txt


_MASS_PATTERN = re.compile(r"(\d+(?:\.\d+)?)\s*mg", re.IGNORECASE)
_TEMP_PATTERN = re.compile(r"(\d+(?:\.\d+)?)\s*(?:℃|°C|C)?$", re.IGNORECASE)
_ABSORPTION_NAMES = ("REH", "ABS", "吸氢", "再氢化")
_DESORPTION_NAMES = ("DEH", "FQ", "放氢", "脱氢")
_PLATEAU_MAX_WINDOW_FRACTION = 0.5


class PCTProcessingError(RuntimeError):
    """Raised when PCT data cannot be scanned or processed safely."""


@dataclass
class PCTStepFile:
    """One parsed step file belonging to a temperature/direction group."""

    path: Path
    block: DataBlock


@dataclass
class PCTSource:
    """Concatenated data for one temperature and direction."""

    direction: str  # "REH" (absorption) or "DEH" (desorption)
    temperature_c: float
    files: list[PCTStepFile] = field(default_factory=list)
    df: pd.DataFrame = field(default_factory=pd.DataFrame)

    @property
    def pressure_col(self) -> str:
        return "HP_bar" if self.direction == "REH" else "LP_bar"

    @property
    def reservoir_volume_ml(self) -> float:
        config = load_device_config()
        if self.direction == "REH":
            return float(config["small_reservoir_volume_ml"])
        return float(config["reactor_pipe_volume_ml"])

    @property
    def display_name(self) -> str:
        label = "吸氢" if self.direction == "REH" else "放氢"
        return f"{self.temperature_c:g}℃ {label}"

    def capacity_wt_percent(self, mass_mg: float) -> pd.Series:
        """Cumulative hydrogen capacity (wt%) from pressure changes."""
        pressure = pd.to_numeric(self.df[self.pressure_col], errors="coerce")
        reactor_c = pd.to_numeric(self.df["Reactor_C"], errors="coerce")
        valid = pressure.notna() & reactor_c.notna()
        p = pressure[valid].astype(float).reset_index(drop=True)
        t = reactor_c[valid].astype(float).reset_index(drop=True)
        if p.empty:
            return pd.Series(dtype=float)
        config = load_device_config()
        gas_constant = float(config["gas_constant_j_mol_k"])
        if self.direction == "REH":
            delta = -(p.diff().fillna(0.0))
        else:
            delta = p.diff().fillna(0.0)
        temperature_k = t + 273.15
        factor = (
           20000.0
            * self.reservoir_volume_ml
            / (gas_constant * temperature_k * mass_mg)
        )
        capacity = (delta * factor).clip(lower=0.0).cumsum()
        return capacity

    def suggest_peq(self) -> tuple[float, float]:
        """Return (plateau mean pressure, plateau half-width) from the data."""
        pressure = pd.to_numeric(self.df[self.pressure_col], errors="coerce")
        values = pressure.dropna().astype(float).to_numpy()
        if values.size == 0:
            return float("nan"), float("nan")
        median = float(pd.Series(values).median())
        tolerance = max(1e-9, 0.005 * abs(median))
        max_window = max(1, int(round(values.size * _PLATEAU_MAX_WINDOW_FRACTION)))

        best_start, best_len = 0, 1
        current_start = 0
        for index in range(1, values.size):
            if abs(values[index] - values[index - 1]) > tolerance:
                current_start = index
                continue
            length = index - current_start + 1
            if length > best_len and length <= max_window:
                best_len = length
                best_start = current_start

        window = values[best_start : best_start + best_len]
        mean = float(window.mean())
        half_width = float(window.std(ddof=0)) if window.size > 1 else 0.0
        return mean, half_width


@dataclass
class PCTScanResult:
    """Outcome of scanning a PCT sample folder."""

    sources: list[PCTSource]
    mass_mg: float
    temperatures_c: list[float]
    naming_errors: list[Path] = field(default_factory=list)
    missing_directions: list[str] = field(default_factory=list)
    unavailable: list[str] = field(default_factory=list)

    @property
    def has_blocking_errors(self) -> bool:
        return bool(self.naming_errors)

    def get_source(self, direction: str, temperature_c: float) -> PCTSource | None:
        for source in self.sources:
            if source.direction == direction and math.isclose(
                source.temperature_c, temperature_c, abs_tol=1e-9
            ):
                return source
        return None


@dataclass
class PeqRow:
    """Confirmed equilibrium pressure for one temperature/direction."""

    temperature_c: float
    direction: str
    peq_bar: float
    half_width_bar: float = 0.0

    @property
    def display_name(self) -> str:
        label = "吸氢" if self.direction == "REH" else "放氢"
        return f"{self.temperature_c:g}℃ {label}"


@dataclass
class VanTHoffFit:
    """Van't Hoff fit for one direction."""

    direction: str
    slope: float
    intercept: float
    enthalpy_kj_mol: float
    entropy_j_mol_k: float
    r_squared: float
    points: list[tuple[float, float]] = field(default_factory=list)

    @property
    def valid(self) -> bool:
        return math.isfinite(self.slope) and len(self.points) >= 2


@dataclass
class PCTResult:
    """Combined PCT scan, confirmed Peq rows and Van't Hoff fits."""

    output_path: Path
    sources: list[PCTSource]
    peq_rows: list[PeqRow]
    fits: list[VanTHoffFit]
    warnings: list[str] = field(default_factory=list)


def _detect_direction(folder_name: str) -> str | None:
    lowered = folder_name.casefold()
    for name in _ABSORPTION_NAMES:
        if name.casefold() in lowered:
            return "REH"
    for name in _DESORPTION_NAMES:
        if name.casefold() in lowered:
            return "DEH"
    return None


def _extract_mass(folder_name: str) -> float | None:
    matches = _MASS_PATTERN.findall(folder_name)
    if len(matches) != 1:
        return None
    try:
        value = float(matches[0])
    except ValueError:
        return None
    if not math.isfinite(value) or value <= 0:
        return None
    return value


def _extract_temperature(folder_name: str) -> float | None:
    match = _TEMP_PATTERN.search(folder_name.strip())
    if match is None:
        return None
    try:
        value = float(match.group(1))
    except ValueError:
        return None
    if not math.isfinite(value):
        return None
    return value


def _list_txt_files(folder: Path) -> list[Path]:
    return sorted(
        (path for path in folder.iterdir() if path.is_file() and path.suffix.lower() == ".txt"),
        key=lambda path: path.name.casefold(),
    )


def _parse_step_files(paths: list[Path], encoding: str, min_rows: int) -> list[PCTStepFile]:
    step_files: list[PCTStepFile] = []
    for path in paths:
        blocks = parse_txt(path, encoding=encoding)
        eligible = [block for block in blocks if len(block.df) >= min_rows]
        if not eligible:
            raise PCTProcessingError(f"{path.name} 没有达到 min_rows={min_rows} 的数据块")
        step_files.append(PCTStepFile(path=path, block=max(eligible, key=lambda b: len(b.df))))
    return step_files


def _concat_blocks(step_files: list[PCTStepFile]) -> pd.DataFrame:
    frames = [file.block.df.copy() for file in step_files]
    if not frames:
        return pd.DataFrame()
    combined = pd.concat(frames, ignore_index=True)
    if "Time_min" in combined.columns:
        combined = combined.sort_values("Time_min", kind="stable").reset_index(drop=True)
    return combined


def scan_pct_folder(
    folder: str | Path,
    *,
    encoding: str = "auto",
    min_rows: int = 10,
) -> PCTScanResult:
    """Scan a PCT sample folder and return per-temperature/direction sources.

    Both layouts are supported:
    - ``sample/300℃/REH/01_step.txt`` (temperature-first), and
    - ``sample/REH/300℃/01_step.txt`` (direction-first).
    """
    folder_path = Path(folder)
    if not folder_path.is_dir():
        raise FileNotFoundError(f"PCT 文件夹不存在: {folder_path}")
    if min_rows < 1:
        raise ValueError("min_rows must be at least 1")

    mass_mg = _extract_mass(folder_path.name)
    naming_errors: list[Path] = []

    def temperature_of(path: Path) -> float | None:
        temp = _extract_temperature(path.name)
        if temp is None:
            naming_errors.append(path)
        return temp

    groups: dict[tuple[str, float], list[Path]] = {}
    missing_directions: list[str] = []
    for child in sorted(
        (path for path in folder_path.iterdir() if path.is_dir()),
        key=lambda path: path.name.casefold(),
    ):
        direction = _detect_direction(child.name)
        if direction is not None:
            # direction-first layout: REH/<temp> folders
            for temp_folder in sorted(
                (path for path in child.iterdir() if path.is_dir()),
                key=lambda path: path.name.casefold(),
            ):
                temp = temperature_of(temp_folder)
                if temp is None:
                    continue
                files = _list_txt_files(temp_folder)
                if files:
                    groups.setdefault((direction, temp), []).extend(files)
                else:
                    missing_directions.append(f"{temp:g}℃ {child.name} 无 TXT")
        else:
            # temperature-first layout: <temp>/REH + <temp>/DEH
            temp = temperature_of(child)
            if temp is None:
                continue
            for direction_folder in sorted(
                (path for path in child.iterdir() if path.is_dir()),
                key=lambda path: path.name.casefold(),
            ):
                direction = _detect_direction(direction_folder.name)
                if direction is None:
                    continue
                files = _list_txt_files(direction_folder)
                if files:
                    groups.setdefault((direction, temp), []).extend(files)
                else:
                    missing_directions.append(f"{temp:g}℃ {direction_folder.name} 无 TXT")

    sources: list[PCTSource] = []
    unavailable: list[str] = []
    for (direction, temperature_c), paths in sorted(groups.items()):
        try:
            step_files = _parse_step_files(paths, encoding=encoding, min_rows=min_rows)
        except Exception as exc:
            unavailable.append(f"{temperature_c:g}℃ {direction}: {exc}")
            continue
        df = _concat_blocks(step_files)
        if df.empty:
            unavailable.append(f"{temperature_c:g}℃ {direction}: 无有效数据")
            continue
        sources.append(
            PCTSource(
                direction=direction,
                temperature_c=temperature_c,
                files=step_files,
                df=df,
            )
        )

    temperatures_c = sorted({source.temperature_c for source in sources})
    return PCTScanResult(
        sources=sources,
        mass_mg=mass_mg,
        temperatures_c=temperatures_c,
        naming_errors=naming_errors,
        missing_directions=missing_directions,
        unavailable=unavailable,
    )


def linear_fit(points: list[tuple[float, float]]) -> tuple[float, float, float]:
    """Return slope, intercept, R^2 for the given points (nan if invalid)."""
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


def _vanthoff_points(
    peq_rows: list[PeqRow],
    direction: str,
) -> list[tuple[float, float]]:
    points: list[tuple[float, float]] = []
    for row in sorted(
        (row for row in peq_rows if row.direction == direction),
        key=lambda row: row.temperature_c,
    ):
        if not math.isfinite(row.peq_bar) or row.peq_bar <= 0:
            continue
        points.append((1000.0 / (row.temperature_c + 273.15), math.log(row.peq_bar)))
    return points


def fit_vanthoff(peq_rows: list[PeqRow], direction: str) -> VanTHoffFit:
    """Fit ln(Peq) = slope * 1000/T + intercept for one direction."""
    points = _vanthoff_points(peq_rows, direction)
    slope, intercept, r_squared = linear_fit(points)
    valid = len(points) >= 2 and math.isfinite(slope)
    gas_constant = float(load_device_config()["gas_constant_j_mol_k"])
    # x = 1000/T, so the slope already contains the J-to-kJ conversion.
    # Keep the existing dehydrogenation-equivalent sign convention for both branches.
    enthalpy = -slope * gas_constant if valid else float("nan")
    entropy = intercept * gas_constant if valid else float("nan")
    return VanTHoffFit(
        direction=direction,
        slope=slope,
        intercept=intercept,
        enthalpy_kj_mol=enthalpy,
        entropy_j_mol_k=entropy,
        r_squared=r_squared,
        points=points,
    )


def _sheet_name_for(temperature_c: float, direction: str) -> str:
    label = "REH" if direction == "REH" else "DEH"
    return f"{temperature_c:g}C_{label}"


def write_pct_vanthoff_excel(
    sources: list[PCTSource],
    peq_rows: list[PeqRow],
    fits: list[VanTHoffFit],
    output_path: str | Path,
    mass_mg: float,
) -> Path:
    """Write per-temperature capacity sheets and a Peq / Van't Hoff summary."""
    output = Path(output_path)
    wb = Workbook()
    wb.remove(wb.active)

    bold_font = Font(bold=True)
    centered = Alignment(horizontal="center")

    for source in sorted(sources, key=lambda item: (item.temperature_c, item.direction)):
        sheet_name = _sheet_name_for(source.temperature_c, source.direction)
        if sheet_name in wb.sheetnames:
            sheet_name = f"{sheet_name}_2"
        ws = wb.create_sheet(sheet_name)
        capacity = source.capacity_wt_percent(mass_mg)
        time_values = pd.to_numeric(source.df["Time_min"], errors="coerce")
        pressure_values = pd.to_numeric(source.df[source.pressure_col], errors="coerce")
        headers = ("时间(min)", f"{source.display_name}容量(wt%)", f"{source.pressure_col}(bar)")
        for column, header in enumerate(headers, start=1):
            cell = ws.cell(row=1, column=column, value=header)
            cell.font = bold_font
            cell.alignment = centered
        for row_index in range(len(source.df)):
            time_value = time_values.iloc[row_index]
            cap_value = capacity.iloc[row_index] if row_index < len(capacity) else float("nan")
            pressure_value = pressure_values.iloc[row_index]
            if pd.notna(time_value):
                ws.cell(row=row_index + 2, column=1, value=float(time_value))
            if pd.notna(cap_value):
                ws.cell(row=row_index + 2, column=2, value=float(cap_value))
            if pd.notna(pressure_value):
                ws.cell(row=row_index + 2, column=3, value=float(pressure_value))

    summary = wb.create_sheet("Peq与Van't Hoff")
    headers = ("温度(℃)", "方向", "Peq(bar)", "平台半宽(bar)")
    for column, header in enumerate(headers, start=1):
        cell = summary.cell(row=1, column=column, value=header)
        cell.font = bold_font
        cell.alignment = centered
    for row_index, row in enumerate(peq_rows, start=2):
        label = "吸氢" if row.direction == "REH" else "放氢"
        summary.cell(row=row_index, column=1, value=row.temperature_c)
        summary.cell(row=row_index, column=2, value=label)
        summary.cell(row=row_index, column=3, value=row.peq_bar)
        summary.cell(row=row_index, column=4, value=row.half_width_bar)

    fit_start = len(peq_rows) + 3
    summary.cell(row=fit_start, column=1, value="Van't Hoff 拟合").font = bold_font
    fit_headers = ("方向", "斜率", "截距", "ΔH(kJ/mol)", "ΔS(J/mol/K)", "R²", "点数")
    for column, header in enumerate(fit_headers, start=1):
        cell = summary.cell(row=fit_start + 1, column=column, value=header)
        cell.font = bold_font
    for fit_index, fit in enumerate(fits, start=2):
        label = "吸氢" if fit.direction == "REH" else "放氢"
        values = (
            label,
            fit.slope,
            fit.intercept,
            fit.enthalpy_kj_mol,
            fit.entropy_j_mol_k,
            fit.r_squared,
            len(fit.points),
        )
        for column, value in enumerate(values, start=1):
            summary.cell(row=fit_start + fit_index, column=column, value=value)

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


def run_pct_vanthoff(
    scan: PCTScanResult,
    peq_rows: list[PeqRow],
    output_path: str | Path,
    *,
    mass_mg: float | None = None,
) -> PCTResult:
    """Run the PCT + Van't Hoff workflow with user-confirmed Peq values."""
    effective_mass = scan.mass_mg if mass_mg is None else mass_mg
    if effective_mass is None or not math.isfinite(effective_mass) or effective_mass <= 0:
        raise PCTProcessingError("样品质量必须是正数（可从文件夹名自动识别或手动填写）")

    confirmed = {(row.direction, row.temperature_c) for row in peq_rows}
    warnings: list[str] = []
    for source in scan.sources:
        if (source.direction, source.temperature_c) not in confirmed:
            warnings.append(f"{source.display_name} 缺少已确认的 Peq")

    fits = [fit_vanthoff(peq_rows, "REH"), fit_vanthoff(peq_rows, "DEH")]
    for fit in fits:
        if not fit.valid:
            warnings.append(f"{fit.direction} 方向有效 Peq 点数不足，未计算 Van't Hoff 拟合")

    output = write_pct_vanthoff_excel(
        scan.sources,
        peq_rows,
        fits,
        output_path,
        effective_mass,
    )
    return PCTResult(
        output_path=output,
        sources=scan.sources,
        peq_rows=peq_rows,
        fits=fits,
        warnings=warnings,
    )
