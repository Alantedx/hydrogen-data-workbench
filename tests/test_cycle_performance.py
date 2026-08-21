"""Tests for the cycle-performance folder workflow."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest
from openpyxl import load_workbook

import cycle_performance as cp
from config import PLOT_CATEGORIES
from formula_engine import FormulaEngine
from parser import DataBlock


def test_cycle_performance_module_exists():
    assert importlib.util.find_spec("cycle_performance") is not None


def test_cycle_performance_category_is_registered():
    assert PLOT_CATEGORIES["循环性能"]["source"] == "folder"


def _make_df(rows: int, *, lp_start: float = 0.1, hp_start: float = 50.0) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "Time": [f"10:00:{i:02d}" for i in range(rows)],
            "Time_min": [i / 60 for i in range(rows)],
            "Temp_C": [25.0] * rows,
            "LP_bar": [lp_start + 0.1 * i for i in range(rows)],
            "HP_bar": [hp_start - 0.5 * i for i in range(rows)],
            "Reactor_C": [100.0] * rows,
        }
    )


def _make_block(rows: int, block_index: int) -> DataBlock:
    return DataBlock(
        metadata={"sample_name": f"block-{block_index}"},
        df=_make_df(rows),
        block_index=block_index,
        raw_header="",
    )


def _write_txt(path: Path, rows: int = 3) -> None:
    lines = ["样品: test", "Time Temp LP HP Reactor"]
    for i in range(rows):
        lines.append(f"10:00:{i:02d} 25 {0.1 + i * 0.1} {50 - i * 0.5} 100")
    path.write_text("\n".join(lines), encoding="utf-8")


def test_scan_sorts_sources_and_records_missing_pairs(tmp_path):
    _write_txt(tmp_path / "f2.txt")
    _write_txt(tmp_path / "X1.TXT")
    _write_txt(tmp_path / "f1.txt")
    _write_txt(tmp_path / "notes.txt")

    scan = cp.scan_cycle_folder(tmp_path, encoding="auto", min_rows=2)

    assert [(item.kind, item.cycle_number) for item in scan.sources] == [
        ("f", 1),
        ("x", 1),
        ("f", 2),
    ]
    assert scan.max_cycle == 2
    assert scan.missing_names == ["x2.txt"]
    assert [path.name for path in scan.ignored_files] == ["notes.txt"]


def test_scan_rejects_leading_zero_and_out_of_range_numbers(tmp_path):
    _write_txt(tmp_path / "f01.txt")
    _write_txt(tmp_path / "x10001.txt")

    scan = cp.scan_cycle_folder(tmp_path, encoding="auto", min_rows=2)

    assert scan.sources == []
    assert [path.name for path in scan.naming_errors] == ["f01.txt", "x10001.txt"]


def test_scan_accepts_optional_hyphen_and_uses_canonical_missing_names(tmp_path):
    _write_txt(tmp_path / "f-1.txt")
    _write_txt(tmp_path / "x-1.txt")
    _write_txt(tmp_path / "x-2.txt")

    scan = cp.scan_cycle_folder(tmp_path, encoding="auto", min_rows=2)

    assert [(item.kind, item.cycle_number, item.path.name) for item in scan.sources] == [
        ("f", 1, "f-1.txt"),
        ("x", 1, "x-1.txt"),
        ("x", 2, "x-2.txt"),
    ]
    assert scan.missing_names == ["f2.txt"]


def test_scan_treats_hyphenated_and_plain_names_as_same_key_conflict(tmp_path):
    _write_txt(tmp_path / "f1.txt")
    _write_txt(tmp_path / "f-1.txt")

    scan = cp.scan_cycle_folder(tmp_path, encoding="auto", min_rows=2)

    assert list(scan.conflicts) == [("f", 1)]
    assert sorted(path.name for path in scan.conflicts[("f", 1)]) == ["f-1.txt", "f1.txt"]
    assert scan.sources == []


def test_scan_rejects_hyphenated_zero_and_leading_zero_numbers(tmp_path):
    _write_txt(tmp_path / "f-01.txt")
    _write_txt(tmp_path / "x-0.txt")

    scan = cp.scan_cycle_folder(tmp_path, encoding="auto", min_rows=2)

    assert [path.name for path in scan.naming_errors] == ["f-01.txt", "x-0.txt"]


def test_scan_uses_longest_block_and_later_block_on_tie(tmp_path):
    path = tmp_path / "f1.txt"
    path.write_text("placeholder", encoding="utf-8")
    blocks = [_make_block(5, 0), _make_block(8, 1), _make_block(8, 2)]

    with patch("cycle_performance.parse_txt", return_value=blocks):
        scan = cp.scan_cycle_folder(tmp_path, encoding="auto", min_rows=5)

    assert len(scan.sources) == 1
    assert scan.sources[0].block.block_index == 2


def test_scan_marks_parse_failure_and_short_file_as_unavailable(tmp_path):
    _write_txt(tmp_path / "f1.txt")
    _write_txt(tmp_path / "x1.txt")

    def parse(path, encoding):
        if Path(path).name == "f1.txt":
            raise ValueError("bad encoding")
        return [_make_block(2, 0)]

    with patch("cycle_performance.parse_txt", side_effect=parse):
        scan = cp.scan_cycle_folder(tmp_path, encoding="auto", min_rows=3)

    assert scan.sources == []
    assert scan.missing_names == ["f1.txt", "x1.txt"]
    assert "bad encoding" in scan.unavailable_reasons[("f", 1)]
    assert "min_rows" in scan.unavailable_reasons[("x", 1)]


def test_process_desorption_reuses_zero_point_and_formula():
    block = DataBlock({}, _make_df(3), 0, "")
    source = cp.CycleSource(Path("f1.txt"), "f", 1, block)

    result = cp.process_cycle_source(source, zero_point=0.1, mass="100")

    transformed = block.df.copy()
    transformed["LP_bar"] = (transformed["LP_bar"] - 0.1).clip(lower=0)
    expected = FormulaEngine().apply(transformed, "放氢", params={"MASS": "100"}).df
    assert result.capacity.tolist() == pytest.approx(expected["H2_total_wt"].tolist())
    assert result.maximum == pytest.approx(expected["H2_total_wt"].max())
    assert result.time_min.tolist() == pytest.approx([0.0, 1 / 60, 2 / 60])


def test_process_absorption_reuses_zero_point_and_formula():
    block = DataBlock({}, _make_df(3), 0, "")
    source = cp.CycleSource(Path("x1.txt"), "x", 1, block)

    result = cp.process_cycle_source(source, zero_point=50.0, mass="100")

    transformed = block.df.copy()
    transformed["HP_bar"] = ((transformed["HP_bar"] - 50.0) * -1).clip(lower=0)
    expected = FormulaEngine().apply(transformed, "吸氢", params={"MASS": "100"}).df
    assert result.capacity.tolist() == pytest.approx(expected["H2_total_wt"].tolist())
    assert result.maximum == pytest.approx(expected["H2_total_wt"].max())


def test_write_cycle_workbook_has_exact_three_sheet_layout(tmp_path):
    processed = [
        cp.CycleProcessedData(1, "f", Path("f1.txt"), pd.Series([0.0, 1.0]), pd.Series([0.0, 1.2]), 1.2),
        cp.CycleProcessedData(1, "x", Path("x1.txt"), pd.Series([0.0, 1.0]), pd.Series([0.0, 0.8]), 0.8),
        cp.CycleProcessedData(3, "f", Path("f3.txt"), pd.Series([0.0]), pd.Series([1.5]), 1.5),
    ]
    scan = cp.CycleFolderScan(
        sources=[],
        max_cycle=3,
        missing_names=["f2.txt", "x2.txt", "x3.txt"],
    )
    output = tmp_path / "cycle.xlsx"

    cp.write_cycle_performance_excel(processed, scan, output)

    wb = load_workbook(output, data_only=True)
    assert wb.sheetnames == ["放氢", "吸氢", "循环汇总"]
    desorption = wb["放氢"]
    assert [desorption.cell(1, col).value for col in range(1, 8)] == [
        "第1次", "时间(min)", "放氢量(wt%)", None,
        "第3次", "时间(min)", "放氢量(wt%)",
    ]
    assert desorption["A2"].value is None
    assert desorption["B3"].value == pytest.approx(1.0)
    assert desorption["C3"].value == pytest.approx(1.2)
    absorption = wb["吸氢"]
    assert [absorption.cell(1, col).value for col in range(1, 4)] == [
        "第1次", "时间(min)", "吸氢量(wt%)",
    ]
    summary = wb["循环汇总"]
    assert [summary.cell(1, col).value for col in range(1, 5)] == [
        "循环次数", "放氢量(wt%)", "吸氢量(wt%)", "缺失数据",
    ]
    assert [summary.cell(row, 1).value for row in range(2, 5)] == [1, 2, 3]
    assert summary["B2"].value == pytest.approx(1.2)
    assert summary["C2"].value == pytest.approx(0.8)
    assert summary["B3"].value is None
    assert summary["C4"].value is None
    assert [summary.cell(row, 4).value for row in range(2, 5)] == [
        "f2.txt", "x2.txt", "x3.txt",
    ]
    wb.close()


def test_write_cycle_workbook_writes_none_when_nothing_is_missing(tmp_path):
    scan = cp.CycleFolderScan(sources=[], max_cycle=1, missing_names=[])
    output = tmp_path / "complete.xlsx"

    cp.write_cycle_performance_excel([], scan, output)

    wb = load_workbook(output, data_only=True)
    assert wb["放氢"].max_row == 1
    assert wb["放氢"]["A1"].value is None
    assert wb["吸氢"]["A1"].value is None
    assert wb["循环汇总"]["D2"].value == "无"
    assert wb["循环汇总"]["D3"].value is None
    wb.close()
