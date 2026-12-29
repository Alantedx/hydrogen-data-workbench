"""Generate a synthetic Mg + beta-MgH2 pattern with known 'true' parameters.

Used only by the test-suite to check that the workflow recovers what was put in.
"""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np

FIX = Path(__file__).parent / "fixtures"
INSTPRM = FIX / "CuKa12_TESTONLY.instprm"
CIFS = {"Mg": FIX / "Mg_TESTONLY.cif", "MgH2_beta": FIX / "MgH2_TESTONLY.cif"}

TRUTH = {
    "phase_fraction": {"Mg": 1.0, "MgH2_beta": 2.0},  # GSAS-II phase fractions
    "size_um": {"Mg": 0.080, "MgH2_beta": 0.030},
    "mustrain": {"Mg": 800.0, "MgH2_beta": 1500.0},
    "background": 300.0,
    "peak_counts": 20000.0,
    "range": (20.0, 90.0),
    "step": 0.02,
}


def perturbed_cif(src: Path, dst: Path, factor: float) -> Path:
    """Copy a CIF with all cell lengths multiplied by `factor` (refinement start point)."""
    txt = src.read_text(encoding="utf-8")

    def rep(m):
        return f"{m.group(1)} {float(m.group(2)) * factor:.5f}"

    txt = re.sub(r"(_cell_length_[abc])\s+([\d.]+)", rep, txt)
    dst.write_text(txt, encoding="utf-8")
    return dst


def simulate(workdir: Path, seed: int = 7) -> dict:
    from hdw_science.xrd import gsas
    G2sc = gsas.load()
    workdir.mkdir(parents=True, exist_ok=True)
    gpx = G2sc.G2Project(newgpx=str(workdir / "simulate.gpx"))
    phases = [gpx.add_phase(str(CIFS[n]), phasename=n) for n in CIFS]
    lo, hi = TRUTH["range"]
    hist = gpx.add_simulated_powder_histogram("sim", str(INSTPRM), lo, hi, Tstep=TRUTH["step"],
                                              phases=phases)
    for ph in phases:
        hap = ph.data["Histograms"][hist.name]
        hap["Scale"][0] = TRUTH["phase_fraction"][ph.name]
        hap["Size"][0] = "isotropic"; hap["Size"][1][0] = TRUTH["size_um"][ph.name]
        hap["Mustrain"][0] = "isotropic"; hap["Mustrain"][1][0] = TRUTH["mustrain"][ph.name]
    gpx.data["Controls"]["data"]["max cyc"] = 0
    gpx.do_refinements([{}])
    hist = gpx.histograms()[0]
    x = np.asarray(hist.getdata("x"), float)
    yc = np.asarray(hist.getdata("ycalc"), float)
    yc = yc - yc.min()
    y_true = yc / yc.max() * TRUTH["peak_counts"] + TRUTH["background"]
    rng = np.random.default_rng(seed)
    y = rng.poisson(y_true).astype(float)
    xye = workdir / "synthetic_Mg_MgH2.xye"
    np.savetxt(xye, np.column_stack([x, y, np.sqrt(np.maximum(y, 1))]), fmt="%.4f",
               header="synthetic Mg + MgH2 (TEST ONLY)")

    masses = {ph.name: ph.data["General"]["Mass"] for ph in gpx.phases()}
    tot = sum(TRUTH["phase_fraction"][n] * masses[n] for n in masses)
    wt = {n: 100 * TRUTH["phase_fraction"][n] * masses[n] / tot for n in masses}
    cells = {ph.name: ph.get_cell() for ph in gpx.phases()}
    return {"xye": xye, "wt_percent": wt, "cells": cells}
