"""Cycle-performance folder scanning, processing, and Excel export."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font

from formula_engine import FormulaEngine
from parser import DataBlock, parse_txt
from preprocess import apply_absorption_zero_point, apply_zero_point
from config import device_formula_params


_CYCLE_FILE_PATTERN = re.compile(r"^([fx])-?(\d+)\.txt$", re.IGNORECASE)
_MAX_CYCLE_NUMBER = 10_000
_COMMON_REQUIRED_COLUMNS = {"Time_min", "Temp_C", "Reactor_C"}


class CyclePerformanceError(RuntimeError):
    """Raised when a recognized cycle data source cannot be processed safely."""


@dataclass
class CycleSource:
    path: Path
    kind: str
    cycle_number: int
    block: DataBlock

    @property
    def key(self) -> tuple[str, int]:
        return self.kind, self.cycle_number

    @property
    def canonical_name(self) -> str:
        return f"{self.kind}{self.cycle_number}.txt"


@dataclass
class CycleProcessedData:
    cycle_number: int
    kind: str
    source_path: Path
    time_min: pd.Series
    capacity: pd.Series
    maximum: float


@dataclass
class CycleFolderScan:
    sources: list[CycleSource]
    max_cycle: int = 0
    missing_names: list[str] = field(default_factory=list)
    ignored_files: list[Path] = field(default_factory=list)
    naming_errors: list[Path] = field(default_factory=list)
    conflicts: dict[tuple[str, int], list[Path]] = field(default_factory=dict)
    unavailable_reasons: dict[tuple[str, int], str] = field(default_factory=dict)

    @property
    def has_blocking_errors(self) -> bool:
        return bool(self.naming_errors or self.conflicts)


def _cycle_sort_key(key: tuple[str, int]) -> tuple[int, int]:
    kind, cycle_number = key
    return cycle_number, 0 if kind == "f" else 1


def _required_columns(kind: str) -> set[str]:
    pressure_col = "LP_bar" if kind == "f" else "HP_bar"
    return _COMMON_REQUIRED_COLUMNS | {pressure_col}


def scan_cycle_folder(
    folder: str | Path,
    *,
    encoding: str = "auto",
    min_rows: int = 10,
) -> CycleFolderScan:
    """Scan one folder level and select the longest valid block per cycle file."""
    folder_path = Path(folder)
    if not folder_path.is_dir():
        raise FileNotFoundError(f"循环性能文件夹不存在: {folder_path}")
    if min_rows < 1:
        raise ValueError("min_rows must be at least 1")

    ignored_files: list[Path] = []
    naming_errors: list[Path] = []
    candidates: dict[tuple[str, int], list[Path]] = {}

    files = sorted(
        (path for path in folder_path.iterdir() if path.is_file()),
        key=lambda path: path.name.casefold(),
    )
    for path in files:
        if path.suffix.lower() != ".txt":
            continue
        match = _CYCLE_FILE_PATTERN.fullmatch(path.name)
        if match is None:
            ignored_files.append(path)
            continue

        kind = match.group(1).lower()
        digits = match.group(2)
        cycle_number = int(digits)
        if digits.startswith("0") or not 1 <= cycle_number <= _MAX_CYCLE_NUMBER:
            naming_errors.append(path)
            continue
        candidates.setdefault((kind, cycle_number), []).append(path)

    conflicts = {
        key: paths
        for key, paths in candidates.items()
        if len(paths) > 1
    }

    sources: list[CycleSource] = []
    unavailable_reasons: dict[tuple[str, int], str] = {}
    for key in sorted(candidates, key=_cycle_sort_key):
        paths = candidates[key]
        if len(paths) != 1:
            continue
        path = paths[0]
        try:
            blocks = parse_txt(path, encoding=encoding)
        except Exception as exc:
            unavailable_reasons[key] = f"解析失败: {exc}"
            continue

        eligible = [block for block in blocks if len(block.df) >= min_rows]
        if not eligible:
            unavailable_reasons[key] = f"没有数据行数达到 min_rows={min_rows} 的数据块"
            continue

        selected = max(eligible, key=lambda block: (len(block.df), block.block_index))
        sources.append(
            CycleSource(
                path=path,
                kind=key[0],
                cycle_number=key[1],
                block=selected,
            )
        )

    canonical_keys = [key for key in candidates if key not in conflicts]
    max_cycle = max((cycle for _kind, cycle in canonical_keys), default=0)
    available_keys = {source.key for source in sources}
    missing_names = [
        f"{kind}{cycle_number}.txt"
        for cycle_number in range(1, max_cycle + 1)
        for kind in ("f", "x")
        if (kind, cycle_number) not in available_keys
    ]

    return CycleFolderScan(
        sources=sorted(sources, key=lambda source: _cycle_sort_key(source.key)),
        max_cycle=max_cycle,
        missing_names=missing_names,
        ignored_files=ignored_files,
        naming_errors=naming_errors,
        conflicts=conflicts,
        unavailable_reasons=unavailable_reasons,
    )


def process_cycle_source(
    source: CycleSource,
    *,
    zero_point: float,
    mass: str | float,
) -> CycleProcessedData:
    """Apply category-specific zeroing and capacity formulas to one cycle file."""
    kind = source.kind.lower()
    if kind not in {"f", "x"}:
        raise CyclePerformanceError(f"不支持的循环数据类型: {source.kind}")

    missing_columns = _required_columns(kind) - set(source.block.df.columns)
    if missing_columns:
        names = ", ".join(sorted(missing_columns))
        raise CyclePerformanceError(f"{source.path.name} 缺少必需列: {names}")

    try:
        mass_value = float(mass)
    except (TypeError, ValueError) as exc:
        raise CyclePerformanceError(f"{source.path.name} 的质量无效: {mass}") from exc
    if not math.isfinite(mass_value) or mass_value <= 0:
        raise CyclePerformanceError(f"{source.path.name} 的质量必须大于 0")

    if kind == "f":
        transformed = apply_zero_point(source.block.df, float(zero_point), col="LP_bar")
        category = "放氢"
    else:
        transformed = apply_absorption_zero_point(
            source.block.df,
            float(zero_point),
            col="HP_bar",
        )
        category = "吸氢"

    formula_result = FormulaEngine().apply(
        transformed,
        category,
        params=device_formula_params(mass_value),
    )
    if formula_result.warnings or "H2_total_wt" not in formula_result.df.columns:
        details = "; ".join(formula_result.warnings) or "未生成 H2_total_wt"
        raise CyclePerformanceError(f"{source.path.name} 容量计算失败: {details}")

    time_values = pd.to_numeric(formula_result.df["Time_min"], errors="coerce")
    capacity_values = pd.to_numeric(formula_result.df["H2_total_wt"], errors="coerce")
    valid_mask = time_values.map(math.isfinite) & capacity_values.map(math.isfinite)
    time_values = time_values[valid_mask].reset_index(drop=True).astype(float)
    capacity_values = capacity_values[valid_mask].reset_index(drop=True).astype(float)
    if time_values.empty:
        raise CyclePerformanceError(f"{source.path.name} 零点处理后没有有效数据")

    return CycleProcessedData(
        cycle_number=source.cycle_number,
        kind=kind,
        source_path=source.path,
        time_min=time_values,
        capacity=capacity_values,
        maximum=float(capacity_values.max()),
    )


def process_cycle_sources(
    sources: list[CycleSource],
    zero_points: dict[tuple[str, int], float],
    masses: dict[tuple[str, int], str | float],
) -> list[CycleProcessedData]:
    """Process a frozen cycle scan using per-file zero points and masses."""
    processed: list[CycleProcessedData] = []
    for source in sources:
        if source.key not in zero_points or source.key not in masses:
            raise CyclePerformanceError(f"{source.canonical_name} 缺少零点或质量")
        processed.append(
            process_cycle_source(
                source,
                zero_point=zero_points[source.key],
                mass=masses[source.key],
            )
        )
    return processed


def _write_detail_sheet(ws, items: list[CycleProcessedData], capacity_header: str) -> None:
    bold_font = Font(bold=True)
    centered = Alignment(horizontal="center")
    for group_index, item in enumerate(sorted(items, key=lambda value: value.cycle_number)):
        start_col = 1 + group_index * 4
        headers = (f"第{item.cycle_number}次", "时间(min)", capacity_header)
        for offset, header in enumerate(headers):
            cell = ws.cell(row=1, column=start_col + offset, value=header)
            cell.font = bold_font
            cell.alignment = centered

        for row_index, (time_value, capacity_value) in enumerate(
            zip(item.time_min, item.capacity),
            start=2,
        ):
            ws.cell(row=row_index, column=start_col + 1, value=float(time_value))
            ws.cell(row=row_index, column=start_col + 2, value=float(capacity_value))


def write_cycle_performance_excel(
    processed: list[CycleProcessedData],
    scan: CycleFolderScan,
    output_path: str | Path,
) -> Path:
    """Write desorption, absorption, and cycle summary sheets."""
    output = Path(output_path)
    wb = Workbook()
    desorption_ws = wb.active
    desorption_ws.title = "放氢"
    absorption_ws = wb.create_sheet("吸氢")
    summary_ws = wb.create_sheet("循环汇总")

    desorption_items = [item for item in processed if item.kind == "f"]
    absorption_items = [item for item in processed if item.kind == "x"]
    _write_detail_sheet(desorption_ws, desorption_items, "放氢量(wt%)")
    _write_detail_sheet(absorption_ws, absorption_items, "吸氢量(wt%)")

    summary_headers = ("循环次数", "放氢量(wt%)", "吸氢量(wt%)", "缺失数据")
    bold_font = Font(bold=True)
    centered = Alignment(horizontal="center")
    for column, header in enumerate(summary_headers, start=1):
        cell = summary_ws.cell(row=1, column=column, value=header)
        cell.font = bold_font
        cell.alignment = centered

    maxima = {(item.kind, item.cycle_number): item.maximum for item in processed}
    for cycle_number in range(1, scan.max_cycle + 1):
        row = cycle_number + 1
        summary_ws.cell(row=row, column=1, value=cycle_number)
        desorption_max = maxima.get(("f", cycle_number))
        absorption_max = maxima.get(("x", cycle_number))
        if desorption_max is not None:
            summary_ws.cell(row=row, column=2, value=float(desorption_max))
        if absorption_max is not None:
            summary_ws.cell(row=row, column=3, value=float(absorption_max))

    missing_names = scan.missing_names or ["无"]
    for row, name in enumerate(missing_names, start=2):
        summary_ws.cell(row=row, column=4, value=name)

    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        wb.save(output)
    except PermissionError as exc:
        raise PermissionError(f"无法保存 {output}，请关闭正在占用该文件的 Excel/WPS") from exc
    finally:
        wb.close()
    return output
