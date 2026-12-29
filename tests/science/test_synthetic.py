"""Synthetic unit tests for migrated XPS/XRD pure-computation modules."""
import io
import math
import zipfile

import numpy as np
import pytest
from scipy.integrate import trapezoid
from scipy.ndimage import uniform_filter1d

from hdw_science.xps.background import smart_shirley
from hdw_science.xps.fitter import fit_region
from hdw_science.xps.io import Spectrum
from hdw_science.xps.library import load_xps_library
from hdw_science.xps.lineshapes import area_pseudo_voigt
from hdw_science.xrd.web_io import prepare_xrd_upload


def _rasx(profile: bytes, xml: str | None = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("Data0/Profile0.txt", profile)
        if xml is not None:
            zf.writestr("Data0/MesurementConditions0.xml", xml)
    return buf.getvalue()


@pytest.fixture(scope="module")
def xps_lib():
    return load_xps_library()


def test_nb3d_doublet_area_and_spin_orbit_ratio(xps_lib):
    preset = xps_lib.regions["Nb3d"]
    so = preset.spin_orbit
    model = next(m for m in preset.models if m.name == "Nb3d_Nb5_only")
    state = model.states[0]
    be = np.arange(199.0, 214.5001, 0.1)
    total = 12000.0
    main = total / (1.0 + so.area_ratio)
    partner = total * so.area_ratio / (1.0 + so.area_ratio)
    y = 100.0 + area_pseudo_voigt(be, 207.2, 1.5, main, eta=state.eta)
    y += area_pseudo_voigt(be, 207.2 + so.splitting_eV, 1.5, partner, eta=state.eta)

    xs = np.linspace(-200.0, 200.0, 16001)
    assert trapezoid(area_pseudo_voigt(xs, 0.0, 1.5, 500.0), xs) == pytest.approx(500.0, rel=2e-3)

    fit = fit_region(Spectrum("synthetic", "Nb3d", be, y), preset, forced_model=model.name)
    assert len(fit.subpeaks) == 2
    sp_main, sp_partner = fit.subpeaks
    assert sp_partner.area / sp_main.area == pytest.approx(so.area_ratio, rel=1e-6)
    assert sp_partner.center_eV - sp_main.center_eV == pytest.approx(so.splitting_eV, abs=0.03)
    assert sp_main.area + sp_partner.area == pytest.approx(total, rel=0.05)


def test_smart_shirley_never_crosses_smoothed_spectrum():
    be = np.linspace(280.0, 296.0, 321)
    y = 20.0 + 8.0 / (1.0 + np.exp(-(be - 288.0) / 0.7))
    y += 500.0 * np.exp(-0.5 * ((be - 284.8) / 0.45) ** 2)
    y += 120.0 * np.exp(-0.5 * ((be - 288.8) / 0.8) ** 2)
    bg = smart_shirley(be, y)
    y_smooth = uniform_filter1d(y, size=max(3, min(7, len(y) // 25)))
    assert np.isfinite(bg).all()
    assert np.all(bg <= y_smooth + 1e-9)
    assert np.all(np.diff(bg) >= -1e-9)


def test_mg2p_bic_selects_single_state(xps_lib):
    preset = xps_lib.regions["Mg2p"]
    state = preset.models[0].states[0]
    be = np.arange(46.0, 55.5001, 0.05)
    y = 100.0 + area_pseudo_voigt(be, 50.8, 1.4, 4000.0, eta=state.eta)
    fit = fit_region(Spectrum("synthetic", "Mg2p", be, y), preset)
    rows = {row["model"]: row for row in fit.model_comparison}
    assert set(rows) == {"Mg2p_1state", "Mg2p_metal_oxide"}
    assert fit.selected_model == "Mg2p_1state"
    assert sum(row["selected"] for row in fit.model_comparison) == 1
    # A lower BIC cannot rescue a model with insignificant trace states.
    assert rows["Mg2p_1state"]["all_primary_states_significant"]
    assert not rows["Mg2p_metal_oxide"]["non_trivial"]
    assert not rows["Mg2p_metal_oxide"]["all_primary_states_significant"]

    sse = max(float(np.sum(fit.residual**2)), np.finfo(float).tiny)
    expected = fit.n_points * math.log(sse / fit.n_points) + fit.n_params * math.log(fit.n_points)
    assert fit.bic == pytest.approx(expected, rel=1e-12, abs=1e-9)


def test_rasx_upload_profile_counts_and_metadata(tmp_path):
    xml = (
        "<Measurement>"
        "<WavelengthKalpha1>1.5406</WavelengthKalpha1>"
        "<WavelengthKalpha2>1.5444</WavelengthKalpha2>"
        "<Start>10</Start><Stop>12</Stop><Step>1</Step><Speed>2</Speed>"
        "</Measurement>"
    )
    raw = _rasx(b"10 100\n11 400\n12 900\n", xml)
    out = prepare_xrd_upload("scan.rasx", raw, tmp_path)
    assert out["is_counts"] is True
    assert out["wavelength_A"] == pytest.approx([1.5406, 1.5444])
    assert out["step_deg"] == pytest.approx(1.0)
    assert out["two_theta_range_deg"] == pytest.approx([10.0, 12.0])
    assert out["data_file"].name == "scan_counts.xye"
    data = np.loadtxt(out["data_file"])
    assert np.allclose(data[:, 1], [100.0, 400.0, 900.0])
    assert np.allclose(data[:, 2], np.sqrt([100.0, 400.0, 900.0]))
    assert any("仪器记录" in note for note in out["notes"])


def test_xye_upload_preserves_three_columns(tmp_path):
    raw = b"10 100 10\n20 400 20\n30 900 30\n"
    out = prepare_xrd_upload("scan.xye", raw, tmp_path)
    assert out["is_counts"] is False
    assert out["data_file"].name == "scan.xye"
    assert out["step_deg"] == pytest.approx(10.0)
    assert np.allclose(np.loadtxt(out["data_file"]), [[10, 100, 10], [20, 400, 20], [30, 900, 30]])


def test_xy_cps_to_counts_uses_dwell_time(tmp_path):
    raw = b"# angle cps\n10 2.5\n20 4.0\n30 8.5\n"
    out = prepare_xrd_upload("cps.csv", raw, tmp_path, dwell_time_s=2.0)
    assert out["is_counts"] is True
    assert out["data_file"].name == "cps_counts.xye"
    data = np.loadtxt(out["data_file"])
    assert np.allclose(data[:, 1], [5.0, 8.0, 17.0])
    assert np.allclose(data[:, 2], np.sqrt([5.0, 8.0, 17.0]))
    assert any("转换为计数" in note for note in out["notes"])


def test_rasx_rejects_non_integer_counts(tmp_path):
    raw = _rasx(b"10 1.5\n11 2.5\n12 3.5\n")
    with pytest.raises(ValueError, match="整数"):
        prepare_xrd_upload("bad.rasx", raw, tmp_path)


@pytest.mark.parametrize(
    ("name", "raw"),
    [
        ("empty.xy", b""),
        ("unsupported.bin", b"10 1\n20 2\n"),
        ("unsafe/../name.xy", b"10 1\n20 2\n"),
        ("too_few.xy", b"10 1\n"),
        ("not_increasing.xy", b"10 1\n10 2\n20 3\n"),
        ("nonfinite.xy", b"10 1\n20 inf\n30 3\n"),
        ("bad_sigma.xye", b"10 1 0\n20 2 1\n30 3 2\n"),
        ("broken.rasx", b"not a zip"),
    ],
)
def test_prepare_xrd_upload_rejects_bad_inputs(tmp_path, name, raw):
    with pytest.raises(ValueError):
        prepare_xrd_upload(name, raw, tmp_path)
