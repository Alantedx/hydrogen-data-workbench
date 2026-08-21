"""Tests for parser.py."""

import tempfile
from pathlib import Path

import pandas as pd
import pytest

from config import DATA_COLUMNS
from parser import DataBlock, parse_txt

# --- Fixtures ---

SAMPLE_FILE = Path(__file__).parent.parent / "活化3-100xq.txt"


def _write_temp_file(content: str, encoding: str = "utf-8") -> Path:
    """Write content to a temp file and return its path."""
    f = tempfile.NamedTemporaryFile(
        mode="w", encoding=encoding, suffix=".txt", delete=False
    )
    f.write(content)
    f.close()
    return Path(f.name)


# --- Encoding tests ---


class TestEncoding:
    def test_gbk_encoding(self):
        """Real sample file is GBK and should parse correctly."""
        if not SAMPLE_FILE.exists():
            pytest.skip("Sample file not found")
        blocks = parse_txt(SAMPLE_FILE, encoding="auto")
        assert len(blocks) >= 1
        # Check columns are ASCII
        for col in DATA_COLUMNS:
            assert col in blocks[0].df.columns

    def test_utf8_encoding(self):
        """UTF-8 encoded file should parse correctly."""
        content = (
            "样品名: TestUTF8\n"
            "实验日期: 2026/1/1\n"
            "****\n"
            "Time  Temp(℃)  LP(bar)  HP(bar)  Reactor(℃)\n"
            "10:00:00  25.0  0.100  50.00  100.0\n"
            "10:00:01  25.1  0.100  50.00  100.1\n"
            "10:00:02  25.2  0.100  50.00  100.2\n"
        )
        path = _write_temp_file(content, encoding="utf-8")
        try:
            blocks = parse_txt(str(path), encoding="auto")
            assert len(blocks) == 1
            assert blocks[0].df["Temp_C"].iloc[0] == pytest.approx(25.0)
        finally:
            path.unlink()

    def test_utf8_sig_encoding(self):
        """UTF-8 with BOM should parse correctly."""
        content = (
            "样品名: TestBOM\n"
            "****\n"
            "Time  Temp  LP  HP  Reactor\n"
            "10:00:00  25.0  0.100  50.00  100.0\n"
            "10:00:01  25.1  0.100  50.00  100.1\n"
        )
        # Write with BOM
        path = Path(tempfile.mktemp(suffix=".txt"))
        path.write_text(content, encoding="utf-8-sig")
        try:
            blocks = parse_txt(str(path), encoding="auto")
            assert len(blocks) == 1
        finally:
            path.unlink()

    def test_auto_detect_chinese_header_only(self):
        """Auto-detect should work with pure Chinese headers (no English 'Time')."""
        content = (
            "样品名: Test\n"
            "****\n"
            "时间  温度(℃)  LP(bar)  HP(bar)  反应器(℃)\n"
            "10:00:00  25.0  0.100  50.00  100.0\n"
            "10:00:01  25.1  0.100  50.00  100.1\n"
        )
        path = _write_temp_file(content, encoding="utf-8")
        try:
            blocks = parse_txt(str(path), encoding="auto")
            assert len(blocks) == 1
            assert len(blocks[0].df) == 2
        finally:
            path.unlink()

    def test_auto_detect_no_header(self):
        """Auto-detect should work with no header at all, only data rows."""
        content = (
            "样品名: Test\n"
            "****\n"
            "10:00:00  25.0  0.100  50.00  100.0\n"
            "10:00:01  25.1  0.100  50.00  100.1\n"
        )
        path = _write_temp_file(content, encoding="utf-8")
        try:
            blocks = parse_txt(str(path), encoding="auto")
            assert len(blocks) == 1
            assert len(blocks[0].df) == 2
        finally:
            path.unlink()


class TestBlockSplitting:
    def test_two_blocks(self):
        """Sample file should have at least 2 blocks."""
        if not SAMPLE_FILE.exists():
            pytest.skip("Sample file not found")
        blocks = parse_txt(SAMPLE_FILE)
        assert len(blocks) >= 2

    def test_empty_block_skipped(self):
        """Blocks with no data rows should be skipped."""
        content = (
            "样品名: Test\n"
            "****\n"
            "****\n"
            "样品名: Test2\n"
            "****\n"
            "Time  Temp  LP  HP  Reactor\n"
            "10:00:00  25.0  0.100  50.00  100.0\n"
        )
        path = _write_temp_file(content)
        try:
            blocks = parse_txt(str(path))
            # Only 1 block (the one with data)
            assert len(blocks) == 1
        finally:
            path.unlink()

    def test_separator_only_lines(self):
        """Multiple consecutive separators should not create empty blocks."""
        content = (
            "****\n****\n****\n"
            "样品名: Test\n"
            "****\n"
            "Time  Temp  LP  HP  Reactor\n"
            "10:00:00  25.0  0.100  50.00  100.0\n"
        )
        path = _write_temp_file(content)
        try:
            blocks = parse_txt(str(path))
            assert len(blocks) == 1
        finally:
            path.unlink()


# --- Data row parsing tests ---


class TestDataRowParsing:
    def test_column_names_are_ascii(self):
        """DataFrame columns should use ASCII names."""
        if not SAMPLE_FILE.exists():
            pytest.skip("Sample file not found")
        blocks = parse_txt(SAMPLE_FILE)
        expected = set(DATA_COLUMNS)
        assert set(blocks[0].df.columns) == expected

    def test_five_columns(self):
        """Each data row should produce 5 data columns + Time_min."""
        content = (
            "****\n"
            "Time  Temp  LP  HP  Reactor\n"
            "10:00:00  25.0  0.100  50.00  100.0\n"
            "10:00:01  25.1  0.101  50.01  100.1\n"
        )
        path = _write_temp_file(content)
        try:
            blocks = parse_txt(str(path))
            assert len(blocks[0].df.columns) == 6  # Time + Time_min + 4 data
        finally:
            path.unlink()

    def test_wrong_column_count_warning(self):
        """Rows with != 5 columns should generate warning and be skipped."""
        content = (
            "样品名: Test\n"
            "****\n"
            "Time  Temp  LP  HP\n"
            "10:00:00  25.0  0.100\n"  # only 3 values
            "10:00:01  25.1  0.101  50.01  100.1\n"
        )
        path = _write_temp_file(content)
        try:
            blocks = parse_txt(str(path))
            # First row skipped (3 cols), second row kept
            assert len(blocks[0].df) == 1
            assert len(blocks[0].warnings) == 1
            assert "got 3" in blocks[0].warnings[0]
        finally:
            path.unlink()

    def test_non_numeric_value_warning(self):
        """Non-numeric values should be set to NaN with warning."""
        content = (
            "****\n"
            "Time  Temp  LP  HP  Reactor\n"
            "10:00:00  abc  0.100  50.00  100.0\n"
            "10:00:01  25.1  0.101  50.01  100.1\n"
        )
        path = _write_temp_file(content)
        try:
            blocks = parse_txt(str(path))
            assert pd.isna(blocks[0].df["Temp_C"].iloc[0])
            assert len(blocks[0].warnings) == 1
            assert "not a number" in blocks[0].warnings[0]
        finally:
            path.unlink()

    def test_chinese_header_skipped(self):
        """Chinese column header line should not be parsed as data."""
        content = (
            "样品名: Test\n"
            "****\n"
            "Time  温度(℃)  LP(bar)  HP(bar)  反应器(℃)\n"
            "10:00:00  25.0  0.100  50.00  100.0\n"
        )
        path = _write_temp_file(content)
        try:
            blocks = parse_txt(str(path))
            assert len(blocks) == 1
            assert len(blocks[0].df) == 1  # only data row, not header
        finally:
            path.unlink()


# --- Time parsing tests ---


class TestTimeParsing:
    def test_time_min_first_row_is_zero(self):
        """Time_min for the first data row should be 0."""
        content = (
            "样品名: Test\n"
            "****\n"
            "Time  Temp  LP  HP  Reactor\n"
            "10:00:00  25.0  0.100  50.00  100.0\n"
            "10:00:10  25.1  0.101  50.01  100.1\n"
        )
        path = _write_temp_file(content)
        try:
            blocks = parse_txt(str(path))
            assert blocks[0].df["Time_min"].iloc[0] == pytest.approx(0.0)
        finally:
            path.unlink()

    def test_time_min_computed_correctly(self):
        """Time_min should be (current - first) in minutes."""
        content = (
            "样品名: Test\n"
            "****\n"
            "Time  Temp  LP  HP  Reactor\n"
            "10:00:00  25.0  0.100  50.00  100.0\n"
            "10:01:00  25.1  0.101  50.01  100.1\n"
            "10:02:30  25.2  0.102  50.02  100.2\n"
        )
        path = _write_temp_file(content)
        try:
            blocks = parse_txt(str(path))
            df = blocks[0].df
            assert df["Time_min"].iloc[0] == pytest.approx(0.0)
            assert df["Time_min"].iloc[1] == pytest.approx(1.0)
            assert df["Time_min"].iloc[2] == pytest.approx(2.5)
        finally:
            path.unlink()

    def test_time_min_handles_midnight_rollover(self):
        """Time_min should keep increasing when data crosses midnight."""
        content = (
            "鏍峰搧鍚? Test\n"
            "****\n"
            "Time  Temp  LP  HP  Reactor\n"
            "23:59:50  25.0  0.100  50.00  100.0\n"
            "23:59:59  25.1  0.101  50.01  100.1\n"
            "0:00:10  25.2  0.102  50.02  100.2\n"
            "0:01:20  25.3  0.103  50.03  100.3\n"
        )
        path = _write_temp_file(content)
        try:
            blocks = parse_txt(str(path))
            df = blocks[0].df
            assert df["Time_min"].tolist() == pytest.approx([
                0.0,
                9 / 60,
                20 / 60,
                90 / 60,
            ])
        finally:
            path.unlink()


# --- Metadata tests ---


class TestMetadata:
    def test_metadata_parsed(self):
        """Metadata fields should be extracted from header."""
        content = (
            "样品名: 活化3-100xq\n"
            "质量(mg): 150\n"
            "实验日期: 2026/4/25\n"
            "****\n"
            "Time  Temp  LP  HP  Reactor\n"
            "10:00:00  25.0  0.100  50.00  100.0\n"
        )
        path = _write_temp_file(content)
        try:
            blocks = parse_txt(str(path))
            meta = blocks[0].metadata
            assert meta["sample_name"] == "活化3-100xq"
            assert meta["mass_mg"] == "150"
            assert meta["experiment_date"] == "2026/4/25"
        finally:
            path.unlink()

    def test_metadata_missing_fields(self):
        """Missing metadata fields should be None."""
        content = (
            "****\n"
            "Time  Temp  LP  HP  Reactor\n"
            "10:00:00  25.0  0.100  50.00  100.0\n"
        )
        path = _write_temp_file(content)
        try:
            blocks = parse_txt(str(path))
            meta = blocks[0].metadata
            assert meta["sample_name"] is None
            assert meta["mass_mg"] is None
        finally:
            path.unlink()

    def test_long_sample_name(self):
        """Long sample names should parse correctly (truncation is Excel's job)."""
        long_name = "A" * 50
        content = (
            f"样品名: {long_name}\n"
            "****\n"
            "Time  Temp  LP  HP  Reactor\n"
            "10:00:00  25.0  0.100  50.00  100.0\n"
        )
        path = _write_temp_file(content)
        try:
            blocks = parse_txt(str(path))
            assert blocks[0].metadata["sample_name"] == long_name
        finally:
            path.unlink()


# --- Sample file integration test ---


class TestSampleFile:
    def test_parse_sample_file(self):
        """Full integration test with the real sample file."""
        if not SAMPLE_FILE.exists():
            pytest.skip("Sample file not found")
        blocks = parse_txt(SAMPLE_FILE)
        # Should have 2 blocks (first is test with 1 row, second is real with ~438)
        assert len(blocks) == 2
        assert len(blocks[0].df) == 1
        assert len(blocks[1].df) > 400
        # Time_min first row is 0
        assert blocks[0].df["Time_min"].iloc[0] == pytest.approx(0.0)
        assert blocks[1].df["Time_min"].iloc[0] == pytest.approx(0.0)
