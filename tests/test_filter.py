"""Tests for data_filter.py."""

import tempfile
from pathlib import Path

import pandas as pd
import pytest

from data_filter import clip_heating_value_range, clip_time_range, mark_auto_filter
from parser import DataBlock, parse_txt

SAMPLE_FILE = Path(__file__).parent.parent / "活化3-100xq.txt"


def _make_block(num_rows: int, time_start_min: float = 0.0) -> DataBlock:
    """Create a synthetic DataBlock with given number of rows."""
    rows = []
    for i in range(num_rows):
        t_min = time_start_min + i * 0.5  # 30-second intervals
        rows.append(
            {
                "Time": f"10:{i // 60:02d}:{i % 60:02d}",
                "Time_min": t_min,
                "Temp_C": 25.0 + i * 0.1,
                "LP_bar": 0.100,
                "HP_bar": 50.0,
                "Reactor_C": 100.0 + i * 0.1,
            }
        )
    df = pd.DataFrame(rows)
    return DataBlock(
        metadata={"sample_name": "test"},
        df=df,
        block_index=0,
        raw_header="Time  Temp  LP  HP  Reactor",
        warnings=[],
    )


# --- mark_auto_filter tests ---


class TestMarkAutoFilter:
    def test_short_block_filtered(self):
        """Block with fewer rows than threshold should be marked."""
        block = _make_block(5)
        result = mark_auto_filter([block], min_rows=10)
        assert result[0].is_auto_filtered is True

    def test_long_block_not_filtered(self):
        """Block with enough rows should not be marked."""
        block = _make_block(50)
        result = mark_auto_filter([block], min_rows=10)
        assert result[0].is_auto_filtered is False

    def test_exact_threshold_not_filtered(self):
        """Block with exactly threshold rows should NOT be filtered (< not <=)."""
        block = _make_block(10)
        result = mark_auto_filter([block], min_rows=10)
        assert result[0].is_auto_filtered is False

    def test_custom_threshold(self):
        """Threshold should be configurable."""
        block = _make_block(3)
        result = mark_auto_filter([block], min_rows=3)
        assert result[0].is_auto_filtered is False

    def test_blocks_not_deleted(self):
        """Filtered blocks should still be in the list."""
        blocks = [_make_block(2), _make_block(100)]
        result = mark_auto_filter(blocks, min_rows=10)
        assert len(result) == 2
        assert result[0].is_auto_filtered is True
        assert result[1].is_auto_filtered is False


# --- clip_time_range tests ---


class TestClipTimeRange:
    def test_clip_15min(self):
        """Clipping to 15 min should keep only rows with Time_min <= 15."""
        block = _make_block(100, time_start_min=0.0)  # 0 to 49.5 min
        clipped = clip_time_range(block.df, 15)
        assert len(clipped) > 0
        assert clipped["Time_min"].max() <= 15.0

    def test_clip_30min(self):
        """30 min clip should include more rows than 15 min."""
        block = _make_block(100, time_start_min=0.0)
        clip_15 = clip_time_range(block.df, 15)
        clip_30 = clip_time_range(block.df, 30)
        assert len(clip_15) <= len(clip_30)

    def test_clip_none_returns_all(self):
        """None minutes should return all rows."""
        block = _make_block(50)
        clipped = clip_time_range(block.df, None)
        assert len(clipped) == len(block.df)

    def test_returns_copy(self):
        """clip_time_range should return a copy, not modify original."""
        block = _make_block(50)
        original_len = len(block.df)
        clip_time_range(block.df, 5)
        assert len(block.df) == original_len

    def test_missing_time_col_raises(self):
        """Should raise ValueError if Time_min column missing."""
        df = pd.DataFrame({"A": [1, 2, 3]})
        with pytest.raises(ValueError, match="Time_min"):
            clip_time_range(df, 15)


class TestClipHeatingValueRange:
    def test_tpd_temperature_clip_keeps_only_heating_segment(self):
        """TPD clipping should not include cooling rows that fall back below cutoff."""
        df = pd.DataFrame(
            {
                "Reactor_C": [143.0, 150.0, 445.0, 452.0, 300.0, 185.0],
                "H2_total_wt": [0.0, 0.1, 4.49, 4.48, 4.50, 4.52],
            }
        )

        clipped = clip_heating_value_range(df, 450, "Reactor_C")

        assert clipped["Reactor_C"].tolist() == pytest.approx([143.0, 150.0, 445.0])
        assert clipped["H2_total_wt"].tolist() == pytest.approx([0.0, 0.1, 4.49])

    def test_tpd_temperature_clip_includes_selected_peak_when_before_cooling(self):
        """TPD clipping should keep heating rows through the selected cutoff."""
        df = pd.DataFrame(
            {
                "Reactor_C": [143.0, 150.0, 445.0, 452.0, 300.0],
                "H2_total_wt": [0.0, 0.1, 4.49, 4.50, 4.52],
            }
        )

        clipped = clip_heating_value_range(df, 500, "Reactor_C")

        assert clipped["Reactor_C"].tolist() == pytest.approx([143.0, 150.0, 445.0, 452.0])


# --- Integration with real file ---


class TestFilterIntegration:
    def test_sample_file_filtering(self):
        """Test filtering with real sample file."""
        if not SAMPLE_FILE.exists():
            pytest.skip("Sample file not found")
        blocks = parse_txt(SAMPLE_FILE)
        blocks = mark_auto_filter(blocks, min_rows=10)

        # First block (1 row) should be filtered
        assert blocks[0].is_auto_filtered is True
        # Second block (~438 rows) should not be filtered
        assert blocks[1].is_auto_filtered is False

    def test_time_clip_monotonic(self):
        """15min rows <= 30min rows <= full rows."""
        if not SAMPLE_FILE.exists():
            pytest.skip("Sample file not found")
        blocks = parse_txt(SAMPLE_FILE)
        df = blocks[1].df  # the real data block

        full = clip_time_range(df, None)
        clip_15 = clip_time_range(df, 15)
        clip_30 = clip_time_range(df, 30)
        clip_60 = clip_time_range(df, 60)

        assert len(clip_15) <= len(clip_30) <= len(clip_60) <= len(full)

    def test_time_bounds(self):
        """max(Time_min) should respect clip value."""
        if not SAMPLE_FILE.exists():
            pytest.skip("Sample file not found")
        blocks = parse_txt(SAMPLE_FILE)
        df = blocks[1].df

        for minutes in [15, 30, 45, 60]:
            clipped = clip_time_range(df, minutes)
            if not clipped.empty:
                assert clipped["Time_min"].max() <= minutes
