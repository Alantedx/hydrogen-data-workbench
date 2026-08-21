"""Tests for excel_writer.py."""

import tempfile
from pathlib import Path

import pandas as pd
import pytest
from openpyxl import load_workbook

from config import DATA_COLUMNS, DISPLAY_COLUMNS
from excel_writer import (
    _make_unique_names,
    _sanitize_sheet_name,
    append_fit_parameters_to_excel,
    write_to_excel,
)
from formula_engine import FormulaEngine, FormulaRule
from parser import DataBlock


def _make_block(
    sample_name: str = "test",
    num_rows: int = 5,
    block_index: int = 0,
) -> DataBlock:
    """Create a synthetic DataBlock."""
    rows = []
    for i in range(num_rows):
        rows.append(
            {
                "Time": f"10:{i // 60:02d}:{i % 60:02d}",
                "Time_min": float(i),
                "Temp_C": 25.0 + i * 0.1,
                "LP_bar": 0.100 + i * 0.001,
                "HP_bar": 50.0 - i * 0.1,
                "Reactor_C": 100.0 + i * 0.1,
            }
        )
    df = pd.DataFrame(rows)
    return DataBlock(
        metadata={
            "sample_name": sample_name,
            "mass_mg": "150",
            "grinding": None,
            "reaction_level": "1",
            "valve_status": "20MPa",
            "experiment_date": "2026/4/25",
        },
        df=df,
        block_index=block_index,
        raw_header="Time  Temp  LP  HP  Reactor",
        warnings=[],
    )


# --- sanitize tests ---


class TestSanitizeSheetName:
    def test_remove_illegal_chars(self):
        assert _sanitize_sheet_name(r'test\file?') == "testfile"

    def test_remove_colon_star(self):
        assert _sanitize_sheet_name("A:B*C") == "ABC"

    def test_truncate_to_31(self):
        long_name = "A" * 50
        result = _sanitize_sheet_name(long_name)
        assert len(result) <= 31

    def test_empty_becomes_sheet(self):
        assert _sanitize_sheet_name("***???///") == "Sheet"


class TestMakeUniqueNames:
    def test_no_duplicates(self):
        assert _make_unique_names(["A", "B", "C"]) == ["A", "B", "C"]

    def test_duplicates_get_suffix(self):
        result = _make_unique_names(["A", "A", "A"])
        assert result == ["A", "A_2", "A_3"]

    def test_mixed(self):
        result = _make_unique_names(["A", "B", "A", "B"])
        assert result == ["A", "B", "A_2", "B_2"]

    def test_long_duplicates_all_within_limit(self):
        """Long duplicate names with suffix should all be <= 31 chars."""
        long_name = "A" * 50
        result = _make_unique_names([long_name, long_name, long_name])
        assert len(result) == 3
        for name in result:
            assert len(name) <= 31
        # All names must be unique
        assert len(set(result)) == 3


# --- write_to_excel tests ---


class TestWriteToExcel:
    def test_sheet_count(self):
        """Number of sheets should match number of blocks."""
        blocks = [_make_block("A", 5, 0), _make_block("B", 10, 1)]
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
            path = Path(f.name)
        try:
            write_to_excel(blocks, path)
            wb = load_workbook(path)
            assert len(wb.sheetnames) == 2
            wb.close()
        finally:
            path.unlink()

    def test_append_fit_parameters_uses_custom_fitted_y_header(self):
        """Fitted y column header should be configurable for absorption exports."""
        blocks = [_make_block("sample", 3, 0)]
        fitted_y_values = {0: [0.0, 0.25, 0.8]}
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
            path = Path(f.name)
        try:
            write_to_excel(blocks, path)
            wb = load_workbook(path)
            ws = wb.active
            old_max_col = ws.max_column
            wb.close()

            append_fit_parameters_to_excel(
                blocks,
                path,
                fit_tables={},
                fitted_y_values=fitted_y_values,
                fitted_y_header="拟合后吸氢量",
            )

            wb = load_workbook(path)
            ws = wb.active
            assert ws.cell(row=1, column=old_max_col + 1).value == "拟合后吸氢量"
            assert ws.cell(row=4, column=old_max_col + 1).value == pytest.approx(0.8)
            wb.close()
        finally:
            path.unlink()

    def test_append_fit_parameters_writes_fitted_time_when_provided(self):
        """Extended fitted curves should write their fitted time beside fitted y."""
        blocks = [_make_block("sample", 3, 0)]
        fitted_x_values = {0: [0.0, 1.0, 2.0, 3.0]}
        fitted_y_values = {0: [0.0, 0.25, 0.8, 1.1]}
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
            path = Path(f.name)
        try:
            write_to_excel(blocks, path)
            wb = load_workbook(path)
            ws = wb.active
            old_max_col = ws.max_column
            wb.close()

            append_fit_parameters_to_excel(
                blocks,
                path,
                fit_tables={},
                fitted_y_values=fitted_y_values,
                fitted_x_values=fitted_x_values,
                fitted_y_header="fitted y",
            )

            wb = load_workbook(path)
            ws = wb.active
            assert ws.cell(row=1, column=old_max_col + 1).value == "\u62df\u5408\u65f6\u95f4(min)"
            assert ws.cell(row=1, column=old_max_col + 2).value == "fitted y"
            assert ws.cell(row=5, column=old_max_col + 1).value == pytest.approx(3.0)
            assert ws.cell(row=5, column=old_max_col + 2).value == pytest.approx(1.1)
            wb.close()
        finally:
            path.unlink()

    def test_sheet_name_format(self):
        """Sheet name should be sample_name_Bindex format."""
        blocks = [_make_block("活化3-100xq", 5, 0)]
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
            path = Path(f.name)
        try:
            write_to_excel(blocks, path)
            wb = load_workbook(path)
            assert "活化3-100xq_B0" in wb.sheetnames
            wb.close()
        finally:
            path.unlink()

    def test_sheet_name_can_use_source_txt_stem(self):
        """Multi-file export should be able to name sheets by TXT filename."""
        blocks = [_make_block("sample-a", 5, 0), _make_block("sample-b", 5, 1)]
        blocks[0].metadata["_sheet_name"] = "A-file"
        blocks[1].metadata["_sheet_name"] = "B-file"
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
            path = Path(f.name)
        try:
            write_to_excel(blocks, path)
            wb = load_workbook(path)
            assert wb.sheetnames == ["A-file", "B-file"]
            wb.close()
        finally:
            path.unlink()

    def test_append_fit_results_uses_source_specific_key_when_block_indices_repeat(self):
        """Multi-file fit results should not collide when TXT block indices repeat."""
        blocks = [_make_block("sample-a", 3, 1), _make_block("sample-b", 3, 1)]
        blocks[0].metadata["_sheet_name"] = "A-file"
        blocks[0].metadata["_fit_key"] = "A-file::1"
        blocks[1].metadata["_sheet_name"] = "B-file"
        blocks[1].metadata["_fit_key"] = "B-file::1"
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
            path = Path(f.name)
        try:
            write_to_excel(blocks, path)
            append_fit_parameters_to_excel(
                blocks,
                path,
                fit_tables={
                    "A-file::1": [("A1", "first")],
                    "B-file::1": [("A1", "second")],
                },
                fitted_y_values={
                    "A-file::1": [0.0, 0.1, 0.2],
                    "B-file::1": [0.0, 1.1, 1.2],
                },
            )

            wb = load_workbook(path)
            ws_a = wb["A-file"]
            ws_b = wb["B-file"]
            assert ws_a.cell(row=2, column=ws_a.max_column - 2).value == "A1"
            assert ws_a.cell(row=2, column=ws_a.max_column - 1).value == "first"
            assert ws_a.cell(row=4, column=ws_a.max_column).value == pytest.approx(0.2)
            assert ws_b.cell(row=2, column=ws_b.max_column - 2).value == "A1"
            assert ws_b.cell(row=2, column=ws_b.max_column - 1).value == "second"
            assert ws_b.cell(row=4, column=ws_b.max_column).value == pytest.approx(1.2)
            wb.close()
        finally:
            path.unlink()

    def test_sheet_name_no_illegal_chars(self):
        blocks = [_make_block(r'test\file?', 5, 0)]
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
            path = Path(f.name)
        try:
            write_to_excel(blocks, path)
            wb = load_workbook(path)
            name = wb.sheetnames[0]
            for ch in r'\/?*:[]':
                assert ch not in name
            wb.close()
        finally:
            path.unlink()

    def test_sheet_name_length(self):
        blocks = [_make_block("A" * 50, 5, 0)]
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
            path = Path(f.name)
        try:
            write_to_excel(blocks, path)
            wb = load_workbook(path)
            assert len(wb.sheetnames[0]) <= 31
            wb.close()
        finally:
            path.unlink()

    def test_duplicate_sheet_names(self):
        blocks = [_make_block("test", 5, 0), _make_block("test", 5, 1)]
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
            path = Path(f.name)
        try:
            write_to_excel(blocks, path)
            wb = load_workbook(path)
            assert len(wb.sheetnames) == 2
            assert wb.sheetnames[0] != wb.sheetnames[1]
            wb.close()
        finally:
            path.unlink()

    def test_data_row_count(self):
        """Sheet should have correct number of data rows."""
        blocks = [_make_block("test", 42, 0)]
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
            path = Path(f.name)
        try:
            write_to_excel(blocks, path)
            wb = load_workbook(path)
            ws = wb.active
            # Header row 1, data rows 2+
            data_rows = ws.max_row - 1
            assert data_rows == 42
            wb.close()
        finally:
            path.unlink()

    def test_no_metadata_rows(self):
        """Should not have metadata rows — header starts at row 1."""
        blocks = [_make_block("test", 5, 0)]
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
            path = Path(f.name)
        try:
            write_to_excel(blocks, path)
            wb = load_workbook(path)
            ws = wb.active
            # Row 1 should be column header, not metadata
            assert ws.cell(row=1, column=1).value == "时间"
            # Total rows = 1 header + 5 data = 6
            assert ws.max_row == 6
            wb.close()
        finally:
            path.unlink()

    def test_chinese_headers(self):
        """Row 9 should have Chinese column headers."""
        blocks = [_make_block("test", 5, 0)]
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
            path = Path(f.name)
        try:
            write_to_excel(blocks, path)
            wb = load_workbook(path)
            ws = wb.active
            headers = [ws.cell(row=1, column=c).value for c in range(1, 7)]
            # Should have Chinese display names
            assert "时间(min)" in headers
            assert "温度(℃)" in headers
            assert "HP(bar)" in headers
            wb.close()
        finally:
            path.unlink()

    def test_with_formula_engine(self):
        """Category + formula engine should add computed columns."""
        blocks = [_make_block("test", 5, 0)]
        engine = FormulaEngine()
        engine.register("test_calc", [FormulaRule("diff", "HP_bar - LP_bar")])
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
            path = Path(f.name)
        try:
            write_to_excel(blocks, path, category="test_calc", formula_engine=engine)
            wb = load_workbook(path)
            ws = wb.active
            # Header row 9 should have the new column
            headers = [ws.cell(row=1, column=c).value for c in range(1, ws.max_column + 1)]
            assert "diff" in headers
            wb.close()
        finally:
            path.unlink()

    def test_formula_engine_uses_block_specific_mass_override(self):
        """Each sheet should calculate formulas with its own TXT-specific mass."""
        blocks = [_make_block("A", 2, 0), _make_block("B", 2, 1)]
        blocks[0].metadata["_export_mass_mg"] = "100"
        blocks[1].metadata["_export_mass_mg"] = "200"
        engine = FormulaEngine()
        engine.register("mass_calc", [FormulaRule("mass_norm", "HP_bar / {MASS}")])
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
            path = Path(f.name)
        try:
            write_to_excel(
                blocks,
                path,
                category="mass_calc",
                formula_engine=engine,
                params={"MASS": "50"},
            )
            wb = load_workbook(path)
            ws_a = wb[wb.sheetnames[0]]
            ws_b = wb[wb.sheetnames[1]]
            assert ws_a.cell(row=2, column=ws_a.max_column).value == pytest.approx(0.5)
            assert ws_b.cell(row=2, column=ws_b.max_column).value == pytest.approx(0.25)
            wb.close()
        finally:
            path.unlink()

    def test_append_fit_parameters_adds_two_columns(self):
        """Fit parameter tables should be appended as two new columns."""
        blocks = [_make_block("sample", 5, 0)]
        fit_tables = {
            0: [
                ("模型", "Boltzmann"),
                ("方程", "y = A2 + (A1-A2)/(1 + exp((x-x0)/dx))"),
                ("A1", "-1.7787 ± 0.04439"),
                ("R平方(COD)", "0.99921"),
            ]
        }
        fitted_y_values = {0: [0.0967338, 1.40256, 2.37284, 2.83499, 3.02091]}
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
            path = Path(f.name)
        try:
            write_to_excel(blocks, path)
            wb = load_workbook(path)
            ws = wb.active
            old_max_col = ws.max_column
            wb.close()

            append_fit_parameters_to_excel(blocks, path, fit_tables, fitted_y_values)

            wb = load_workbook(path)
            ws = wb.active
            assert ws.cell(row=1, column=old_max_col + 1).value == "拟合参数"
            assert ws.cell(row=1, column=old_max_col + 2).value == "拟合结果"
            assert ws.cell(row=1, column=old_max_col + 3).value == "拟合后放氢量"
            assert ws.cell(row=2, column=old_max_col + 1).value == "模型"
            assert ws.cell(row=2, column=old_max_col + 2).value == "Boltzmann"
            assert ws.cell(row=4, column=old_max_col + 1).value == "A1"
            assert ws.cell(row=4, column=old_max_col + 2).value == "-1.7787 ± 0.04439"
            assert ws.cell(row=5, column=old_max_col + 1).value == "R平方(COD)"
            assert ws.cell(row=2, column=old_max_col + 3).value == pytest.approx(0.0967338)
            assert ws.cell(row=6, column=old_max_col + 3).value == pytest.approx(3.02091)
            wb.close()
        finally:
            path.unlink()
