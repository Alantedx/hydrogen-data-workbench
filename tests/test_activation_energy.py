"""Tests for activation-energy workbook processing."""

from pathlib import Path
import math

from openpyxl import Workbook, load_workbook
import pytest

from activation_energy import linear_fit, process_activation_energy_workbook


def _make_workbook(path: Path) -> None:
    wb = Workbook()
    ws = wb.active
    ws.title = "100C"
    ws.append(["Time(min)", "Fitted"])
    for row in [
        (1.0, 0.10),
        (2.0, 0.25),
        (4.0, 0.50),
        (8.0, 0.75),
        (16.0, 1.00),
    ]:
        ws.append(row)

    ws2 = wb.create_sheet("125C")
    ws2.append(["Time(min)", "Fitted"])
    for row in [
        (1.0, 0.20),
        (2.0, 0.40),
        (4.0, 0.80),
        (8.0, 1.00),
    ]:
        ws2.append(row)
    wb.save(path)
    wb.close()


def test_linear_fit_returns_equation_rss_and_r_squared():
    slope, intercept, rss, r_squared = linear_fit([(1.0, 3.0), (2.0, 5.0), (3.0, 7.0)])

    assert slope == pytest.approx(2.0)
    assert intercept == pytest.approx(1.0)
    assert rss == pytest.approx(0.0)
    assert r_squared == pytest.approx(1.0)


def test_process_activation_energy_workbook_writes_nihe_copy(tmp_path):
    source = tmp_path / "source.xlsx"
    _make_workbook(source)

    result = process_activation_energy_workbook(source, {"100C": 100.0, "125C": 125.0})

    assert result.output_path == tmp_path / "sourcenihe.xlsx"
    assert source.exists()
    assert result.output_path.exists()

    wb = load_workbook(result.output_path, data_only=True)
    ws = wb["100C"]

    assert ws.cell(row=1, column=6).value == "ln(t)"
    assert ws.cell(row=1, column=7).value == "α"
    assert ws.cell(row=1, column=8).value == "ln(-ln(1-α))"
    assert ws.cell(row=3, column=6).value == pytest.approx(math.log(2.0))
    assert ws.cell(row=3, column=7).value == pytest.approx(0.25)
    assert ws.cell(row=3, column=8).value == pytest.approx(math.log(-math.log(0.75)))

    assert ws.cell(row=1, column=10).value == "线性方程"
    assert "x" in ws.cell(row=1, column=11).value
    assert ws.cell(row=2, column=10).value == "残差平方和"
    assert ws.cell(row=3, column=10).value == "R^2"
    assert ws.cell(row=4, column=10).value == "x = 1000/(T+273.15)"
    assert ws.cell(row=5, column=10).value == "y = 截距/斜率"
    assert ws.cell(row=4, column=11).value == pytest.approx(1000 / 373.15)

    summary = wb["活化能汇总"]
    assert summary.max_row == 3
    assert summary.cell(row=2, column=1).value == "100C"
    assert summary.cell(row=3, column=1).value == "125C"
    wb.close()


def test_process_activation_energy_uses_alpha_02_to_08_points(tmp_path):
    source = tmp_path / "fit_source.xlsx"
    _make_workbook(source)

    result = process_activation_energy_workbook(source, {"100C": 100.0, "125C": 125.0})

    first = result.sheet_results[0]
    assert [round(point[0], 6) for point in first.fit_points] == [
        round(math.log(2.0), 6),
        round(math.log(4.0), 6),
        round(math.log(8.0), 6),
    ]
    assert math.isfinite(first.slope)
    assert math.isfinite(first.intercept)
    assert first.arrhenius_y == pytest.approx(first.intercept / first.slope)
