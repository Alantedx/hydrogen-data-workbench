"""Tests for the PCT / Van't Hoff folder workflow."""

from __future__ import annotations

import math
from pathlib import Path

import pandas as pd
import pytest
from openpyxl import load_workbook

import pct_vanthoff as pct
from config import PLOT_CATEGORIES


def _write_step_file(path: Path, *, start_lp: float, start_hp: float, rows: int = 6) -> None:
    lines = ["PCT synthetic step", "Time Temp LP HP Reactor"]
    for index in range(rows):
        lines.append(
            f"00:{index:02d}:00 25.0 {start_lp + 0.001 * index:.3f} "
            f"{start_hp - 0.01 * index:.3f} 300.0"
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def _make_pct_folder(tmp_path: Path, *, mass: float = 150.0) -> Path:
    root = tmp_path / f"PCT示例样品-{mass:g}mg"
    for temperature, reh_hp, deh_lp in ((280.0, 50.0, 0.5), (300.0, 55.0, 1.0), (320.0, 60.0, 1.5)):
        temp_folder = root / f"{temperature:g}℃"
        _write_step_file(
            temp_folder / "REH" / "01_pressure_step.txt",
            start_lp=0.1,
            start_hp=reh_hp,
        )
        _write_step_file(
            temp_folder / "DEH" / "01_pressure_step.txt",
            start_lp=deh_lp,
            start_hp=50.0,
        )
    return root


def test_pct_category_is_registered():
    assert PLOT_CATEGORIES["PCT/Van't Hoff"]["source"] == "folder"


def test_scan_pct_folder_finds_temperature_direction_sources(tmp_path):
    root = _make_pct_folder(tmp_path)

    scan = pct.scan_pct_folder(root, encoding="auto", min_rows=2)

    assert scan.mass_mg == pytest.approx(150.0)
    assert scan.temperatures_c == [280.0, 300.0, 320.0]
    assert len(scan.sources) == 6
    assert {(s.direction, s.temperature_c) for s in scan.sources} == {
        ("REH", 280.0),
        ("REH", 300.0),
        ("REH", 320.0),
        ("DEH", 280.0),
        ("DEH", 300.0),
        ("DEH", 320.0),
    }
    assert scan.naming_errors == []


def test_scan_supports_direction_first_layout(tmp_path):
    root = tmp_path / "样品-200mg"
    for temp in (280.0, 300.0):
        _write_step_file(root / "REH" / f"{temp:g}C" / "s1.txt", start_lp=0.1, start_hp=50.0)
        _write_step_file(root / "DEH" / f"{temp:g}C" / "s1.txt", start_lp=0.5, start_hp=50.0)

    scan = pct.scan_pct_folder(root, encoding="auto", min_rows=2)

    assert scan.mass_mg == pytest.approx(200.0)
    assert len(scan.sources) == 4
    assert {(s.direction, s.temperature_c) for s in scan.sources} == {
        ("REH", 280.0),
        ("REH", 300.0),
        ("DEH", 280.0),
        ("DEH", 300.0),
    }


def test_scan_missing_mass_in_folder_name_still_returns_none(tmp_path):
    root = tmp_path / "PCT示例样品"
    _write_step_file(root / "300℃" / "REH" / "s1.txt", start_lp=0.1, start_hp=50.0)

    scan = pct.scan_pct_folder(root, encoding="auto", min_rows=2)

    assert scan.mass_mg is None
    assert len(scan.sources) == 1


def test_capacity_wt_percent_is_positive_and_increases_for_reh(tmp_path):
    root = tmp_path / "PCT示例样品-150mg"
    _write_step_file(root / "300℃" / "REH" / "01.txt", start_lp=0.1, start_hp=50.0)
    _write_step_file(root / "300℃" / "REH" / "02.txt", start_lp=0.1, start_hp=49.0)
    scan = pct.scan_pct_folder(root, encoding="auto", min_rows=2)
    source = scan.get_source("REH", 300.0)

    capacity = source.capacity_wt_percent(150.0)

    assert capacity.iloc[0] == pytest.approx(0.0)
    assert capacity.iloc[-1] > 0.5
    assert (capacity.diff().dropna() >= -1e-9).all()


def test_suggest_peq_finds_plateau_mean(tmp_path):
    root = tmp_path / "PCT示例样品-150mg"
    folder = root / "300℃" / "DEH"
    folder.mkdir(parents=True)
    lines = ["Time Temp LP HP Reactor"]
    for index in range(20):
        lines.append(f"00:{index:02d}:00 25.0 {0.5 + 0.02 * index:.3f} 50.0 300.0")
    for index in range(20, 50):
        lines.append(f"00:{index:02d}:00 25.0 {1.5:.3f} 50.0 300.0")
    (folder / "01.txt").write_text("\n".join(lines), encoding="utf-8")

    scan = pct.scan_pct_folder(root, encoding="auto", min_rows=2)
    source = scan.get_source("DEH", 300.0)
    mean, half_width = source.suggest_peq()

    assert mean == pytest.approx(1.5, abs=1e-6)
    assert half_width == pytest.approx(0.0, abs=1e-9)


@pytest.mark.parametrize("direction", ["REH", "DEH"])
def test_vanthoff_fit_returns_expected_thermodynamics(direction, tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    slope = -14.0  # ln(Peq) = slope * 1000/T + intercept
    intercept = 25.0
    rows = [
        pct.PeqRow(
            temperature_c=temperature_c,
            direction=direction,
            peq_bar=math.exp(slope * (1000.0 / (temperature_c + 273.15)) + intercept),
        )
        for temperature_c in (280.0, 300.0, 320.0)
    ]

    fit = pct.fit_vanthoff(rows, direction)

    assert fit.valid
    assert len(fit.points) == 3
    assert fit.slope == pytest.approx(slope, rel=1e-9)
    assert fit.intercept == pytest.approx(intercept, rel=1e-9)
    assert fit.r_squared == pytest.approx(1.0)
    assert fit.enthalpy_kj_mol == pytest.approx(116.396)
    assert fit.entropy_j_mol_k == pytest.approx(207.85)


def test_vanthoff_requires_at_least_two_points():
    fit = pct.fit_vanthoff(
        [pct.PeqRow(temperature_c=280.0, direction="REH", peq_bar=1.0)],
        "REH",
    )
    assert not fit.valid
    assert math.isnan(fit.enthalpy_kj_mol)


def test_run_pct_vanthoff_writes_excel_with_peq_and_fit(tmp_path):
    root = _make_pct_folder(tmp_path)
    scan = pct.scan_pct_folder(root, encoding="auto", min_rows=2)
    peq_rows = [
        pct.PeqRow(temperature_c=280.0, direction="REH", peq_bar=1.0),
        pct.PeqRow(temperature_c=300.0, direction="REH", peq_bar=2.5),
        pct.PeqRow(temperature_c=320.0, direction="REH", peq_bar=5.0),
        pct.PeqRow(temperature_c=280.0, direction="DEH", peq_bar=0.5),
        pct.PeqRow(temperature_c=300.0, direction="DEH", peq_bar=1.0),
        pct.PeqRow(temperature_c=320.0, direction="DEH", peq_bar=1.5),
    ]
    output = tmp_path / "pct_result.xlsx"

    result = pct.run_pct_vanthoff(scan, peq_rows, output)

    assert result.output_path.exists()
    wb = load_workbook(output)
    assert "Peq与Van't Hoff" in wb.sheetnames
    assert len([name for name in wb.sheetnames if name.startswith(("280C", "300C", "320C"))]) == 6
    summary = wb["Peq与Van't Hoff"]
    values = [summary.cell(row=row, column=3).value for row in range(2, 8)]
    assert all(isinstance(value, (int, float)) for value in values)
    wb.close()


def test_vanthoff_export_preserves_known_enthalpy_units(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    scan = pct.scan_pct_folder(_make_pct_folder(tmp_path), encoding="auto", min_rows=2)
    # Generate dimensionless ln(Peq / 1 bar) from known thermodynamics.
    # Both branches retain the existing dehydrogenation-equivalent convention.
    expected = {"REH": (67.2, 124.5), "DEH": (78.1, 139.7)}
    rows = [
        pct.PeqRow(temp, direction, math.exp(
            -1000.0 * enthalpy / (8.314 * (temp + 273.15)) + entropy / 8.314
        ))
        for direction, (enthalpy, entropy) in expected.items()
        for temp in (280.0, 300.0, 320.0)
    ]
    output = tmp_path / "thermodynamics.xlsx"
    pct.run_pct_vanthoff(scan, rows, output)
    wb = load_workbook(output, data_only=True)
    try:
        sheet = wb["Peq" + "\u4e0e" + "Van't Hoff"]
        fit_rows = list(sheet.iter_rows(min_row=len(rows) + 5, values_only=True))
        assert len(fit_rows) == 2
        for row, direction in zip(fit_rows, ("REH", "DEH")):
            enthalpy, entropy = expected[direction]
            assert row[1] == pytest.approx(-enthalpy / 8.314)
            assert row[3] == pytest.approx(enthalpy)
            assert row[4] == pytest.approx(entropy)
            assert row[5] == pytest.approx(1.0)
            assert row[6] == 3
    finally:
        wb.close()


def test_run_pct_vanthoff_requires_positive_mass(tmp_path):
    root = _make_pct_folder(tmp_path)
    scan = pct.scan_pct_folder(root, encoding="auto", min_rows=2)

    with pytest.raises(pct.PCTProcessingError):
        pct.run_pct_vanthoff(scan, [], tmp_path / "out.xlsx", mass_mg=0)
