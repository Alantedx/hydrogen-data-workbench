"""Unit and synthetic roundtrip tests for hdw_science.xps."""
from pathlib import Path

import numpy as np
import pytest
from scipy.integrate import trapezoid

from hdw_science.xps.background import smart_shirley
from hdw_science.xps.fitter import fit_dataset, fit_region
from hdw_science.xps.io import Spectrum, classify_region
from hdw_science.xps.library import load_xps_library
from hdw_science.xps.lineshapes import area_pseudo_voigt
from hdw_science.xps.report import export_xps_outputs

XLIB = load_xps_library()


def test_partner_covariance():
    from hdw_science.xps.fitter import _partner_su
    cov = np.array([[4., -1.], [-1., 9.]])
    assert _partner_su(cov, 0, 1) == pytest.approx(np.sqrt(11))
    assert _partner_su(cov, 0, 1, 1.2, 2.) == pytest.approx(np.sqrt(36.96))


def test_clipped_doublet_rejected():
    axis = np.linspace(202, 208.5, 131)
    signal = 10 + area_pseudo_voigt(axis, 207.15, 1.4, 100, 0.25)
    with pytest.raises(ValueError, match='双峰'):
        fit_region(Spectrum('Nb', 'Nb3d', axis, signal), XLIB.regions['Nb3d'],
                   forced_model='Nb3d_Nb5_only')


def test_shirley_irregular_intervals():
    from scipy.ndimage import uniform_filter1d
    axis = np.array([0., 1., 3., 4., 8., 10., 11., 12.])
    signal = np.array([1., 1., 9., 12., 14., 10., 3., 3.])
    net = uniform_filter1d(signal, 3) - 1
    areas = np.array([trapezoid(net[:end], axis[:end]) for end in range(1, 9)])
    np.testing.assert_allclose(smart_shirley(axis, signal, max_iter=1), 1 + 2 * areas / areas[-1])


@pytest.mark.parametrize('case', ['empty', 'outside', 'flat', 'nan', 'duplicate', 'length'])
def test_invalid_region(case):
    axis = np.linspace(204, 212, 81)
    signal = axis.copy()
    if case == 'empty':
        axis, signal = axis[:0], signal[:0]
    elif case == 'outside':
        axis += 100
    elif case == 'flat':
        signal[:] = 2
    elif case == 'nan':
        signal[30] = np.nan
    elif case == 'duplicate':
        axis[30] = axis[29]
    else:
        signal = signal[:-1]
    with pytest.raises(ValueError, match='Nb3d'):
        fit_region(Spectrum('Nb', 'Nb3d', axis, signal), XLIB.regions['Nb3d'])


def test_descending_region_matches_ascending():
    axis = np.linspace(201, 214, 261)
    signal = 10 + area_pseudo_voigt(axis, 207.15, 1.4, 100, 0.25)
    signal += area_pseudo_voigt(axis, 209.9, 1.4, 66.7, 0.25)
    fits = [fit_region(Spectrum('Nb', 'Nb3d', axis[::step], signal[::step]),
                       XLIB.regions['Nb3d'], forced_model='Nb3d_Nb5_only') for step in (1, -1)]
    np.testing.assert_allclose(fits[0].y_calc, fits[1].y_calc)
    np.testing.assert_array_equal(fits[0].be_raw_eV, fits[1].be_raw_eV)


def test_library_has_all_requested_elements():
    expected = {"Mg1s", "Mg2p", "O1s", "C1s", "Ni2p", "Co2p", "Cr2p", "Nb3d", "V2p", "Y3d", "Ti2p", "N1s"}
    assert expected.issubset(set(XLIB.regions.keys()))
    for name, key in [("Nb3d Scan", "Nb3d"), ("V 2p", "V2p"), ("Y3d Scan", "Y3d"), ("Co2p Scan", "Co2p")]:
        assert classify_region(name) == key


def test_area_normalization_symmetric_and_asymmetric():
    # Integrate over wide domain (±150 eV) so Lorentzian tails are fully captured
    be = np.linspace(700.0, 1010.0, 31001)
    y_sym = area_pseudo_voigt(be, center=855.6, fwhm=2.1, area=1234.5, eta=0.35, asym=0.0)
    y_asym = area_pseudo_voigt(be, center=852.6, fwhm=1.2, area=987.6, eta=0.35, asym=0.15)
    assert abs(trapezoid(y_sym, be) - 1234.5) / 1234.5 < 5e-3
    assert abs(trapezoid(y_asym, be) - 987.6) / 987.6 < 5e-3


def test_smart_shirley_non_crossing():
    be = np.linspace(198.0, 215.0, 341)
    step_bg = 1000.0 + 800.0 / (1.0 + np.exp(-(be - 207.2) / 0.6))
    peaks = area_pseudo_voigt(be, 207.15, 1.2, 6000.0) + area_pseudo_voigt(be, 209.89, 1.2, 4000.0)
    y = step_bg + peaks
    bg = smart_shirley(be, y)
    assert bg.shape == y.shape
    # Monotonically non-decreasing and never crosses smoothed noise-free spectrum
    assert float(np.min(np.diff(bg))) >= -1e-9
    assert float(np.max(bg - y)) <= 1.0


def test_synthetic_c1s_charge_calibration_and_nb3d_bic_and_doublet_ratio(tmp_path):
    rng = np.random.default_rng(42)
    true_shift = 0.65  # raw spectra shifted by -0.65 eV due to charging

    # Synthetic C 1s (raw C-C at 284.15 eV -> shift = +0.65 eV)
    be_c = np.linspace(279.0, 296.0, 341)
    yc = (1500.0 + 15.0 * (be_c - 279.0)
          + area_pseudo_voigt(be_c, 284.80 - true_shift, 1.35, 3200.0, 0.30)
          + area_pseudo_voigt(be_c, 286.30 - true_shift, 1.45, 900.0, 0.30)
          + area_pseudo_voigt(be_c, 288.80 - true_shift, 1.55, 500.0, 0.30)
          + rng.normal(0.0, 12.0, size=be_c.size))
    sp_c = Spectrum(name="C1s Scan", region_key="C1s", be_eV=be_c, intensity=yc)

    # Synthetic single-valence Nb(V) 3d (true 3d5/2 = 207.15 eV, area ratio 3d3/2:3d5/2 = 2:3)
    be_nb = np.linspace(198.0, 215.0, 341)
    ynb1 = (600.0 + 300.0 / (1.0 + np.exp(-(be_nb - 206.8) / 0.8))
            + area_pseudo_voigt(be_nb, 207.15 - true_shift, 1.25, 9000.0, 0.25)
            + area_pseudo_voigt(be_nb, 207.15 + 2.74 - true_shift, 1.30, 6000.0, 0.25)
            + rng.normal(0.0, 18.0, size=be_nb.size))
    sp_nb1 = Spectrum(name="Nb3d Scan", region_key="Nb3d", be_eV=be_nb, intensity=ynb1)

    bundle = fit_dataset({"C1s": sp_c, "Nb3d": sp_nb1}, XLIB, auto_charge_correct=True)
    assert abs(bundle["charge_calibration"]["shift_eV"] - true_shift) < 0.03

    nb_fit = bundle["regions"]["Nb3d"]
    assert nb_fit.selected_model == "Nb3d_Nb5_only"  # BIC rejects unnecessary extra oxidation states!
    st = nb_fit.states[0]
    assert abs(st.main_center_eV - 207.15) < 0.04
    # Exact quantum-mechanical 2:3 area lock check despite different subpeak FWHMs
    ratio = st.subpeaks[1].area / st.subpeaks[0].area
    assert abs(ratio - (2.0 / 3.0)) < 1e-5

    outs = export_xps_outputs("SYN_XPS", bundle, tmp_path)
    assert Path(outs["origin_fill_csv"]).is_file()
    assert Path(outs["result_json"]).is_file()

    # Now test multi-valence reduced Nb 3d (Nb5+ + Nb2+ + Nb0): BIC must select 3-state model
    ynb3 = (ynb1
            + area_pseudo_voigt(be_nb, 204.45 - true_shift, 1.35, 3600.0, 0.25)
            + area_pseudo_voigt(be_nb, 204.45 + 2.74 - true_shift, 1.35, 2400.0, 0.25)
            + area_pseudo_voigt(be_nb, 202.85 - true_shift, 1.20, 2700.0, 0.30, asym=0.08)
            + area_pseudo_voigt(be_nb, 202.85 + 2.74 - true_shift, 1.20, 1800.0, 0.30, asym=0.08))
    sp_nb3 = Spectrum(name="Nb3d Scan", region_key="Nb3d", be_eV=be_nb, intensity=ynb3)
    nb3_fit = fit_region(sp_nb3, XLIB.regions["Nb3d"], charge_shift_eV=true_shift)
    assert nb3_fit.selected_model == "Nb3d_reduced_3state"


@pytest.mark.parametrize("asym", [0.0, 0.12, 0.25, 0.50])
def test_asymmetric_profile_actual_fwhm_and_area(asym):
    be = np.linspace(-150.0, 150.0, 300001)
    y = area_pseudo_voigt(be, center=0.0, fwhm=1.4, area=1000.0, eta=0.30, asym=asym)
    above = np.where(y >= 0.5 * float(np.max(y)))[0]
    actual_fwhm = float(be[above[-1]] - be[above[0]])
    assert actual_fwhm == pytest.approx(1.4, rel=2e-3)
    assert trapezoid(y, be) == pytest.approx(1000.0, rel=5e-3)


def test_smart_shirley_noise_calibrated_baseline_warning():
    pre = XLIB.regions["C1s"]
    be = np.arange(pre.be_range_eV[0] + 0.3, pre.be_range_eV[1] - 0.3, 0.05)
    peak = area_pseudo_voigt(be, 284.8, 1.1, 9000.0, eta=0.3) + area_pseudo_voigt(be, 286.3, 1.2, 2000.0, eta=0.3)
    cum = np.cumsum(peak) / np.sum(peak)
    truth = 1500.0 + 400.0 * cum + peak
    false_pos = 0
    for seed in range(15):
        y = np.random.default_rng(seed).poisson(truth).astype(float)
        fr = fit_region(Spectrum("C1s", "C1s", be.copy(), y), pre, 0.0)
        if any("基线" in w for w in fr.warnings):
            false_pos += 1
    assert false_pos == 0

    # Strongly decreasing background must still emit a baseline warning.
    y_dec = 2100.0 - 450.0 * (be - be[0]) / (be[-1] - be[0]) + peak
    fr_dec = fit_region(Spectrum("C1s", "C1s", be.copy(), np.random.default_rng(1).poisson(y_dec).astype(float)), pre, 0.0)
    assert any("基线" in w for w in fr_dec.warnings)


def test_custom_c1s_reference_shifts_priors_and_allows_forced_model():
    be_c = np.linspace(279.0, 296.0, 341)
    raw_cc = 283.90
    yc = (
        1000.0
        + area_pseudo_voigt(be_c, raw_cc, 1.2, 5000.0, 0.30)
        + area_pseudo_voigt(be_c, raw_cc + 1.5, 1.3, 1200.0, 0.30)
        + area_pseudo_voigt(be_c, raw_cc + 2.8, 1.3, 900.0, 0.30)
        + area_pseudo_voigt(be_c, raw_cc + 4.1, 1.4, 700.0, 0.30)
    )
    be_nb = np.linspace(198.0, 215.0, 341)
    true_shift = 284.20 - raw_cc  # +0.30 eV; 284.20 is outside default [284.4, 285.2]
    # Nb 3d5/2 at 207.15 + (284.20 - 284.80) = 206.55 eV on the 284.20 scale
    ynb = (
        500.0
        + area_pseudo_voigt(be_nb, 206.55 - true_shift, 1.2, 6000.0, 0.25)
        + area_pseudo_voigt(be_nb, 206.55 + 2.74 - true_shift, 1.2, 4000.0, 0.25)
    )
    lib = load_xps_library()
    lib.target_be_eV = 284.20
    bundle = fit_dataset(
        {"C1s": Spectrum("C1s", "C1s", be_c, yc), "Nb3d": Spectrum("Nb3d", "Nb3d", be_nb, ynb)},
        lib,
        auto_charge_correct=True,
        forced_models={"C1s": "C1s_4peak"},
    )
    assert bundle["charge_calibration"]["shift_eV"] == pytest.approx(true_shift, abs=0.03)
    assert bundle["regions"]["C1s"].selected_model == "C1s_4peak"
    assert bundle["regions"]["C1s"].states[0].main_center_eV == pytest.approx(284.20, abs=0.03)
    assert bundle["regions"]["Nb3d"].states[0].main_center_eV == pytest.approx(206.55, abs=0.04)


def test_read_excel_header_index_column_and_duplicate_sheets(tmp_path):
    from openpyxl import Workbook
    from hdw_science.xps.io import read_excel

    wb = Workbook()
    ws = wb.active
    ws.title = "C1s Scan"
    ws.append(["Index", "Binding Energy (eV)", "Intensity (CPS)"])
    for i, be_v in enumerate(np.linspace(280.0, 294.0, 60), start=1):
        ws.append([i, float(be_v), float(1000.0 + 50.0 * i)])

    ws_dup = wb.create_sheet("C1s Peak Table")
    ws_dup.append(["BE", "CPS"])
    for be_v in np.linspace(282.0, 290.0, 25):
        ws_dup.append([float(be_v), 10.0])

    ws_nohdr = wb.create_sheet("O1s Scan")
    for i, be_v in enumerate(np.linspace(527.0, 536.0, 40), start=1):
        ws_nohdr.append([i, float(be_v), float(2000.0 + i)])

    xlsx = tmp_path / "xps_sample.xlsx"
    wb.save(xlsx)
    loaded = read_excel(xlsx)
    assert set(loaded) == {"C1s", "O1s"}
    assert loaded["C1s"].name == "C1s Scan"
    assert loaded["C1s"].be_eV[0] == pytest.approx(280.0)
    assert loaded["C1s"].be_eV[-1] == pytest.approx(294.0)
    assert loaded["O1s"].be_eV[0] == pytest.approx(527.0)
    assert loaded["O1s"].be_eV[-1] == pytest.approx(536.0)


def test_load_xps_source_vgd_numbered_files_not_skipped(tmp_path, monkeypatch):
    from hdw_science.xps import io as xps_io

    (tmp_path / "Sample_C1s_1.VGD").write_bytes(b"dummy")
    (tmp_path / "Sample_O1s_1.VGD").write_bytes(b"dummy")

    def fake_read_vgd(path):
        name = Path(path).stem
        return Spectrum(name=name, region_key=classify_region(name),
                        be_eV=np.linspace(280.0, 290.0, 30), intensity=np.ones(30),
                        pre_shifted=False)

    monkeypatch.setattr(xps_io, "read_vgd", fake_read_vgd)
    loaded = xps_io.load_xps_source(tmp_path)
    assert set(loaded) == {"C1s", "O1s"}
