"""Tests for JSON import-profile configuration and parser integration."""

from __future__ import annotations

import pytest

import import_profiles as ip
from parser import parse_txt


def _write_txt(path, header: str, data_rows: list[str]) -> None:
    path.write_text(
        "\n".join(["样品: test", header, *data_rows]),
        encoding="utf-8",
    )


def test_default_profile_is_valid():
    profile = ip.default_profile()
    ip.validate_profile(profile.__dict__)
    assert profile.columns["time"] == 0
    assert profile.columns["reactor_temp_c"] == 4


def test_profile_roundtrip(tmp_path):
    profile = ip.default_profile().__dict__
    path = tmp_path / "custom.json"

    saved = ip.save_profile(profile, path)
    loaded = ip.load_profile(saved)

    assert loaded == profile


def test_validate_profile_rejects_missing_columns():
    with pytest.raises(ip.ProfileError, match="列映射"):
        ip.validate_profile({"columns": {"time": 0}})


def test_validate_profile_rejects_duplicate_indices():
    profile = ip.default_profile().__dict__
    profile["columns"]["room_temp_c"] = 0
    with pytest.raises(ip.ProfileError, match="互不相同"):
        ip.validate_profile(profile)


def test_list_profiles_sorted(tmp_path):
    for name in ("b.json", "a.json"):
        ip.save_profile(ip.default_profile().__dict__, tmp_path / name)

    profiles = ip.list_profiles(tmp_path)

    assert [path.name for path in profiles] == ["a.json", "b.json"]


def test_parse_txt_with_custom_column_order(tmp_path):
    # Instrument exports: Time, HP, LP, Reactor, Room
    profile = {
        "columns": {
            "time": 0,
            "room_temp_c": 4,
            "lp_pressure": 2,
            "hp_pressure": 1,
            "reactor_temp_c": 3,
        }
    }
    source = tmp_path / "custom.txt"
    _write_txt(
        source,
        "Time HP LP Reactor Room",
        ["00:00:01 50.0 1.0 300.0 25.0", "00:00:02 49.0 1.2 300.1 25.1"],
    )

    blocks = parse_txt(source, encoding="utf-8", profile=profile)

    assert len(blocks) == 1
    row = blocks[0].df.iloc[0]
    assert row["HP_bar"] == 50.0
    assert row["LP_bar"] == 1.0
    assert row["Reactor_C"] == 300.0
    assert row["Temp_C"] == 25.0


def test_parse_txt_without_profile_keeps_default_layout(tmp_path):
    source = tmp_path / "default.txt"
    _write_txt(
        source,
        "Time Temp LP HP Reactor",
        ["00:00:01 25.0 1.0 50.0 300.0"],
    )

    blocks = parse_txt(source, encoding="utf-8")

    assert len(blocks) == 1
    row = blocks[0].df.iloc[0]
    assert row["Temp_C"] == 25.0
    assert row["LP_bar"] == 1.0
    assert row["HP_bar"] == 50.0
    assert row["Reactor_C"] == 300.0
