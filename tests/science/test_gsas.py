"""Integration test: refine a synthetic Mg + MgH2 pattern and recover the truth."""
from pathlib import Path

import pytest
import yaml

from hdw_science.xrd.config import load_sample
from hdw_science.xrd.engine import refine_sample
from hdw_science.xrd.phaselib import load_library
from hdw_science.xrd.report import summarize
from .simulate import CIFS, INSTPRM, TRUTH, perturbed_cif, simulate

pytestmark = pytest.mark.gsas
pytest.importorskip("GSASII.GSASIIscriptable")


@pytest.fixture(scope="module")
def synthetic(tmp_path_factory):
    work = tmp_path_factory.mktemp("sim")
    return work, simulate(work)


def test_roundtrip_recovers_truth(synthetic):
    work, sim = synthetic
    # start from cells 0.3 % too large, so cell refinement has real work to do
    start = {n: perturbed_cif(CIFS[n], work / f"{n}_start.cif", 1.003) for n in CIFS}
    rec = {
        "sample_id": "SYN-01",
        "data_file": str(sim["xye"]),
        "instprm": str(INSTPRM),
        "conditions": {"target": "Cu", "wavelength_A": [1.540593, 1.544414],
                       "two_theta_range_deg": list(TRUTH["range"]), "step_deg": TRUTH["step"],
                       "instrument_standard": "synthetic (same instprm as simulation)"},
        "process": {"milling": {"time_h": 10}, "state": "synthetic"},
        "phases": [{"name": n, "cif": str(start[n])} for n in CIFS],
        "strategy": {"background_terms": 4},
    }
    p = work / "SYN-01.yaml"
    p.write_text(yaml.safe_dump(rec, allow_unicode=True), encoding="utf-8")

    lib = load_library()
    r = refine_sample(load_sample(p), lib, work / "results")
    assert r["status"] == "ok", r
    stages = {s["name"]: s for s in r["stages"]}
    assert stages["cell"]["accepted"] and stages["size"]["accepted"] and stages["mustrain"]["accepted"]
    assert r["fit"]["GOF"] < 1.5

    for n in CIFS:
        ph = r["phases"][n]
        true_cell = sim["cells"][n]
        assert abs(ph["a"]["value"] - true_cell["length_a"]) < 5e-4
        assert abs(ph["c"]["value"] - true_cell["length_c"]) < 5e-4
        assert abs(ph["wt_fraction"]["value"] - sim["wt_percent"][n]) < 1.5
        assert ph["wt_fraction"]["kind"] == "derived"
        assert ph["crystallite_size"]["kind"] == "refined"
        size_true_nm = TRUTH["size_um"][n] * 1000
        assert abs(ph["crystallite_size"]["value"] - size_true_nm) / size_true_nm < 0.25

    assert (Path(r["result_json"]).parent / "SYN-01_reflections.csv").is_file()
    csv = summarize([r], work / "results" / "summary.csv")
    assert csv.read_text(encoding="utf-8-sig").count("SYN-01") == 2


def test_rollback_on_bad_stage(synthetic, monkeypatch):
    """A stage that worsens the fit must be rejected and the project restored."""
    import hdw_science.xrd.engine as eng
    work, sim = synthetic

    def sabotage(gpx, ctx):
        for ph in gpx.phases():
            hap = ph.data["Histograms"][gpx.histograms()[0].name]
            hap["Scale"][0] *= 50.0          # wreck the scale, refine nothing
        gpx.data["Controls"]["data"]["max cyc"] = 0

    stages = eng.DEFAULT_STAGES[:1] + [eng.Stage("sabotage", "test", sabotage)]
    rec = {
        "sample_id": "SYN-RB", "data_file": str(sim["xye"]), "instprm": str(INSTPRM),
        "conditions": {"target": "Cu", "wavelength_A": [1.540593, 1.544414],
                       "two_theta_range_deg": list(TRUTH["range"]), "step_deg": TRUTH["step"]},
        "phases": [{"name": n, "cif": str(CIFS[n])} for n in CIFS],
    }
    p = work / "SYN-RB.yaml"
    p.write_text(yaml.safe_dump(rec), encoding="utf-8")
    lib = load_library()
    r = refine_sample(load_sample(p), lib, work / "results", stages=stages)
    st = {s["name"]: s for s in r["stages"]}
    assert st["background_scale"]["accepted"]
    assert not st["sabotage"]["accepted"]
    assert r["status"] == "ok"
    assert abs(r["fit"]["Rwp_percent"] - st["background_scale"]["rwp_after"]) < 1e-6


@pytest.mark.parametrize("key", ["Si", "LaB6"])
def test_calibration_persists_only_accepted_stages(tmp_path, key):
    import json
    import numpy as np
    from hdw_science.xrd import gsas
    from hdw_science.xrd.instrument import calibrate_instrument
    from hdw_science.resources import resource
    from controllers.xrd_controller import builtins

    cif = resource("phases", "cif", builtins()[key])
    project = gsas.load().G2Project(newgpx=str(tmp_path / "standard.gpx"))
    phase = project.add_phase(str(cif), phasename=key)
    hist = project.add_simulated_powder_histogram("std", str(INSTPRM), 25., 120.,
                                                 Tstep=.02, phases=[phase])
    hap = phase.data["Histograms"][hist.name]
    hap["Size"][1][0], hap["Mustrain"][1][0] = 100., 0.
    project.data["Controls"]["data"]["max cyc"] = 0
    project.do_refinements([{}])
    hist = project.histograms()[0]
    x = np.asarray(hist.getdata("x"), float)
    calc = np.asarray(hist.getdata("ycalc"), float)
    y = np.random.default_rng(11).poisson(np.maximum(calc - calc.min(), 0) + 200.)
    pattern = tmp_path / "std.xye"
    np.savetxt(pattern, np.c_[x,y,np.sqrt(y)], fmt="%.4f")
    dest = tmp_path / "standard.instprm"
    calibrate_instrument(pattern, cif, key, resource("instruments","CuKa12_start.instprm"),
                         dest, load_library())
    report = json.loads(dest.with_suffix(".calibration.json").read_text(encoding="utf8"))
    steps = report["steps"]
    assert report["lattice_fixed_from_cif"] and dest.stat().st_size
    assert len(steps) == 5 and steps[0]["accepted"]
    assert all(isinstance(s["accepted"], bool) and np.isfinite(s["Rwp"]) for s in steps)
    scores = [s["Rwp"] for s in steps if s["accepted"]]
    assert scores == sorted(scores, reverse=True)


def test_controller_calibrate_succeeds_when_optional_step_rolls_back(tmp_path):
    import json
    import sys
    import numpy as np
    from hdw_science.xrd import gsas
    from hdw_science.resources import resource
    from controllers import xrd_controller as xrd

    cif = resource("phases", "cif", xrd.builtins()["LaB6"])
    project = gsas.load().G2Project(newgpx=str(tmp_path / "std.gpx"))
    phase = project.add_phase(str(cif), phasename="LaB6")
    hist = project.add_simulated_powder_histogram("std", str(INSTPRM), 25.0, 120.0, Tstep=0.02, phases=[phase])
    hap = phase.data["Histograms"][hist.name]
    hap["Size"][1][0], hap["Mustrain"][1][0] = 100.0, 0.0
    project.data["Controls"]["data"]["max cyc"] = 0
    project.do_refinements([{}])
    hist = project.histograms()[0]
    x = np.asarray(hist.getdata("x"), float)
    calc = np.asarray(hist.getdata("ycalc"), float)
    y = np.random.default_rng(0).poisson(np.maximum(calc - calc.min(), 0) + 200.0)
    pattern = tmp_path / "std.xye"
    np.savetxt(pattern, np.c_[x, y, np.sqrt(y)], fmt="%.4f")

    dest = xrd.calibrate(pattern, tmp_path, "lab6_cal", "LaB6", "", {"python": sys.executable, "configured": ""})
    assert dest.is_file() and dest.stat().st_size > 0
    rep = json.loads(dest.with_suffix(".calibration.json").read_text(encoding="utf-8"))
    assert rep["steps"][0]["accepted"] and rep["final_Rwp"] is not None
    assert rep["refine_displacement"] is False
