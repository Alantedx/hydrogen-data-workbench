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


def test_analyze_tpd_cumulative_curve_and_ea_recovery():
    import numpy as np

    ea_true = 120.0
    slope_true = -ea_true / 8.314
    intercept_true = 14.0
    tp_targets = [295.0, 315.0, 335.0, 355.0]
    extracted = []
    curves = []
    for tp_c in tp_targets:
        tp_k = tp_c + 273.15
        beta = math.exp(slope_true * 1000.0 / tp_k + intercept_true) * tp_k * tp_k
        temp = np.linspace(150.0, 450.0, 301)
        time_min = (temp - temp[0]) / beta
        # Logistic cumulative desorption curve whose derivative d(wt%)/dT peaks exactly at tp_c.
        wt = 6.5 / (1.0 + np.exp(-(temp - tp_c) / 10.0))
        curve = kissinger.analyze_curve(temp, wt, time_min=time_min, label=f"run_{beta:.2f}", signal_name="H2_total_wt")
        assert curve is not None
        assert curve.signal_kind == "cumulative"
        assert curve.detected_beta == pytest.approx(beta, rel=0.02)
        assert curve.detected_tp_c == pytest.approx(tp_c, abs=0.8)
        extracted.append((curve.detected_beta, curve.detected_tp_c))
        curves.append(curve)

    fit = kissinger.fit_kissinger(extracted)
    assert fit.valid
    assert fit.ea_kj_mol == pytest.approx(ea_true, rel=0.02)
    assert math.isfinite(fit.ea_se_kj_mol) and fit.ea_se_kj_mol >= 0.0


def test_scan_dsc_endothermic_csv_and_multisheet_excel(tmp_path):
    import numpy as np
    from openpyxl import Workbook

    csv_paths = []
    wb = Workbook()
    wb.remove(wb.active)
    for beta, tp_c in [(2.0, 310.0), (5.0, 326.0), (10.0, 341.0)]:
        temp = np.linspace(200.0, 440.0, 241)
        # Endothermic DSC peak pointing downward with tilted baseline.
        heat_flow = -0.02 * (temp - 200.0) - 12.0 * np.exp(-0.5 * ((temp - tp_c) / 9.0) ** 2)
        csv_file = tmp_path / f"MgH2_{beta:g}Kmin.csv"
        lines = ["Temp_C,HeatFlow_mW"] + [f"{t:.2f},{h:.5f}" for t, h in zip(temp, heat_flow)]
        csv_file.write_text("\n".join(lines), encoding="utf-8")
        csv_paths.append(csv_file)

        ws = wb.create_sheet(f"{beta:g}Cmin")
        ws.append(["Temp_C", "DSC_mW"])
        for t, h in zip(temp, heat_flow):
            ws.append([float(t), float(h)])

    items_csv = kissinger.scan_kissinger_sources(csv_paths)
    assert len(items_csv) == 3
    for item, (beta, tp_c) in zip(items_csv, [(2.0, 310.0), (5.0, 326.0), (10.0, 341.0)]):
        assert item.beta_c_per_min == pytest.approx(beta)
        assert item.tp_c == pytest.approx(tp_c, abs=0.8)
        assert item.curve is not None and item.curve.signal_kind == "peak"

    xlsx = tmp_path / "dsc_runs.xlsx"
    wb.save(xlsx)
    wb.close()
    items_xl = kissinger.scan_kissinger_sources([xlsx])
    assert len(items_xl) == 3
    assert [it.beta_c_per_min for it in items_xl] == pytest.approx([2.0, 5.0, 10.0])
    assert [it.tp_c for it in items_xl] == pytest.approx([310.0, 326.0, 341.0], abs=0.8)


def test_scan_lab_tpd_txt_plot_and_excel_curves(tmp_path):
    import numpy as np

    txt_paths = []
    for beta, tp_c in [(2.0, 305.0), (5.0, 322.0), (10.0, 338.0)]:
        p = tmp_path / f"sample_{beta:g}.txt"
        lines = ["样品: MgH2", "Time Temp LP HP Reactor"]
        temps = np.linspace(180.0, 420.0, 121)
        for temp in temps:
            elapsed_min = (temp - temps[0]) / beta
            sec_total = int(round(elapsed_min * 60))
            hh, rem = divmod(sec_total, 3600)
            mm, ss = divmod(rem, 60)
            lp = 0.2 + 2.5 / (1.0 + math.exp(-(temp - tp_c) / 10.0))
            lines.append(f"{hh:02d}:{mm:02d}:{ss:02d} 25.0 {lp:.5f} 0.0 {temp:.2f}")
        p.write_text("\n".join(lines), encoding="utf-8")
        txt_paths.append(p)

    items = kissinger.scan_kissinger_sources(txt_paths, min_rows=5)
    assert [it.beta_c_per_min for it in items] == pytest.approx([2.0, 5.0, 10.0], rel=0.03)
    assert [it.tp_c for it in items] == pytest.approx([305.0, 322.0, 338.0], abs=1.0)

    fit = kissinger.fit_kissinger(
        [(it.beta_c_per_min, it.tp_c) for it in items],
        source_names=[it.label for it in items],
    )
    curves = [it.curve for it in items]

    png_dual = kissinger.plot_kissinger(fit, tmp_path / "kiss_dual.png", curves=curves)
    assert png_dual.read_bytes().startswith(b"\x89PNG")
    png_single = kissinger.plot_kissinger(fit, tmp_path / "kiss_single.png")
    assert png_single.read_bytes().startswith(b"\x89PNG")

    xlsx = kissinger.write_kissinger_excel(fit, tmp_path / "kiss_full.xlsx", curves=curves)
    wb = load_workbook(xlsx)
    assert set(wb.sheetnames) == {"Kissinger拟合数据", "Kissinger汇总", "峰温提取曲线"}
    wb.close()


def test_kissinger_origin_export_mock(tmp_path, monkeypatch):
    from pathlib import Path
    import numpy as np
    from origin_plotter import OriginPlotter

    created_pages = []
    saved_paths = []

    class FakeCol:
        Type = 0

    class FakeCols:
        def Item(self, idx):
            return FakeCol()

    class FakeSheet:
        Cols = 0
        Columns = FakeCols()
        def ClearData(self):
            pass
        def SetData(self, rows, r0, c0):
            return True

    class FakeLayer:
        class DataPlots:
            @staticmethod
            def Add(*args):
                pass
        def Execute(self, cmd):
            pass

    class FakeApp:
        def CreatePage(self, ptype, name, *rest):
            created_pages.append((ptype, name))
            return name or f"Graph{len(created_pages)}"
        def FindWorksheet(self, name):
            return FakeSheet()
        def FindGraphLayer(self, name):
            return FakeLayer()
        def NewDataRange(self):
            class _DR:
                def Add(self, *args):
                    pass
            return _DR()
        def Execute(self, cmd):
            pass
        def Save(self, path):
            saved_paths.append(Path(path))
            Path(path).write_bytes(b"OPJU")

    plotter = OriginPlotter.__new__(OriginPlotter)
    plotter._app = FakeApp()
    plotter._error_msg = ""
    plotter._start_fresh_origin_project = lambda: None
    plotter._activate_origin_page = lambda name: None
    monkeypatch.setattr(OriginPlotter, "available", property(lambda self: True))

    fit = kissinger.fit_kissinger([(2.0, 305.0), (5.0, 322.0), (10.0, 338.0)])
    temp = np.linspace(200.0, 400.0, 50)
    curves = [
        kissinger.KissingerCurve(f"r{i}", temp, np.ones_like(temp), np.ones_like(temp), "peak")
        for i in range(3)
    ]
    res = plotter.create_kissinger_graph(fit, curves=curves, output_path=tmp_path / "out.xlsx")
    assert res is not None and res.path.is_file()
    names = [n for _, n in created_pages]
    assert "KISSINGER_WKS" in names and "KISSINGER_TPD" in names


def test_qt_kissinger_auto_prefill_preview_and_origin_button(tmp_path, monkeypatch):
    import numpy as np
    from tests.test_qt_jobs import run_job
    from PySide6.QtWidgets import QApplication
    import qt_workbench
    import qt_special
    import special_export as jobs

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    w = qt_workbench.MainWindow()
    try:
        w.threshold_spin.setValue(5)

        paths = []
        for beta, tp_c in [(2.0, 305.0), (5.0, 322.0), (10.0, 338.0)]:
            p = tmp_path / f"tpd_{beta:g}Kmin.csv"
            temp = np.linspace(180.0, 420.0, 121)
            wt = 5.0 / (1.0 + np.exp(-(temp - tp_c) / 10.0))
            lines = ["Temp_C,H2_total_wt"] + [f"{t:.2f},{v:.5f}" for t, v in zip(temp, wt)]
            p.write_text("\n".join(lines), encoding="utf-8")
            paths.append(str(p))

        captured_defaults = []
        def fake_params(parent, labels, headers, defaults):
            captured_defaults.extend(defaults)
            return [(float(b), float(tp)) for b, tp in defaults]

        monkeypatch.setattr(qt_special, "parameters", fake_params)
        run_job(w, lambda: qt_special.start(w, jobs.KISS, paths))
        assert len(captured_defaults) == 3
        assert all(b and tp for b, tp in captured_defaults)
        assert w.btn_excel.isEnabled() and w.btn_origin.isEnabled()
        assert w._last_preview_path is not None and w._last_preview_path.is_file()

        w.outdir_label.setText(str(tmp_path))
        w.name_edit.setText("kiss_export")
        run_job(w, w._on_export_excel)
        assert (tmp_path / "kiss_export.xlsx").is_file()
        assert (tmp_path / "kiss_export_kissinger.png").is_file()
    finally:
        w.close()
        w.deleteLater()
        app.processEvents()
