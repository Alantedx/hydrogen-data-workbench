"""Tests for the Kissinger activation-energy module."""

from __future__ import annotations

import math

import pytest
from openpyxl import load_workbook

import kissinger


def test_fit_kissinger_recovers_synthetic_slope_and_ea():
    # ln(beta/Tp^2) = slope*1000/Tp + intercept, slope = -Ea/R
    ea_kj_mol = 150.0
    slope = -ea_kj_mol / 8.314
    intercept = 28.0
    points = []
    for tp_c in (280.0, 300.0, 320.0, 340.0):
        tp_k = tp_c + 273.15
        # Pick beta so the point lies exactly on the chosen line.
        beta = math.exp(slope * 1000.0 / tp_k + intercept) * tp_k * tp_k
        points.append((beta, tp_c))

    fit = kissinger.fit_kissinger(points)

    assert fit.valid
    assert fit.ea_kj_mol == pytest.approx(ea_kj_mol, rel=1e-6)
    assert fit.r_squared == pytest.approx(1.0)


def test_fit_kissinger_requires_three_points():
    with pytest.raises(kissinger.KissingerError):
        kissinger.fit_kissinger([(5.0, 300.0), (10.0, 320.0)])


def test_fit_kissinger_rejects_duplicate_beta():
    with pytest.raises(kissinger.KissingerError, match="不能重复"):
        kissinger.fit_kissinger([(5.0, 300.0), (5.0, 310.0), (10.0, 320.0)])


def test_fit_kissinger_rejects_invalid_heating_rate():
    with pytest.raises(kissinger.KissingerError):
        kissinger.fit_kissinger([(0.0, 300.0), (5.0, 310.0), (10.0, 320.0)])


def test_write_kissinger_excel(tmp_path):
    fit = kissinger.fit_kissinger([(5.0, 350.0), (10.0, 370.0), (20.0, 390.0)])
    output = tmp_path / "kissinger.xlsx"

    path = kissinger.write_kissinger_excel(fit, output)

    assert path.exists()
    wb = load_workbook(output)
    assert "Kissinger拟合数据" in wb.sheetnames
    assert "Kissinger汇总" in wb.sheetnames
    summary = wb["Kissinger汇总"]
    assert summary.cell(row=1, column=2).value == 3
    wb.close()
