"""Instrument-profile calibration from a line-broadening standard (LaB6 / Si).

The standard's lattice parameter is taken from its CIF / certificate and kept
FIXED; sample size/strain broadening of the standard is switched off so that
the instrumental profile (U, V, W, X, Y, SH/L) absorbs all peak width.
"""
from __future__ import annotations

import json
import math
import shutil
from pathlib import Path

from . import gsas
from .checks import instprm_wavelengths, read_instprm
from .phaselib import PhaseCheckError, PhaseEntry, check_cif

# GSAS-II isotropic size is in µm; a very large domain + zero strain ≈ no sample broadening
_NO_SIZE_UM = 100.0


def calibrate_instrument(data_file: str | Path, standard_cif: str | Path, standard_key: str,
                         start_instprm: str | Path, out_instprm: str | Path,
                         library: dict[str, PhaseEntry], refine_range_deg=None,
                         background_terms: int = 6, fmthint: str | None = None,
                         workdir: str | Path | None = None, verbose: bool = False,
                         refine_displacement: bool = False) -> dict:
    entry = library.get(standard_key)
    if entry is None or entry.role != "standard":
        raise PhaseCheckError(f"'{standard_key}' 不是物相库中登记的标样")
    warnings = check_cif(entry, standard_cif)

    G2sc = gsas.load(verbose)
    out_instprm = Path(out_instprm)
    workdir = Path(workdir or out_instprm.parent / f"_calib_{out_instprm.stem}")
    workdir.mkdir(parents=True, exist_ok=True)
    gpx = G2sc.G2Project(newgpx=str(workdir / "calibration.gpx"))
    gpx.data["Controls"]["data"]["max cyc"] = 20
    hist = gpx.add_powder_histogram(str(data_file), str(start_instprm), fmthint=fmthint)
    ph = gpx.add_phase(str(standard_cif), phasename=standard_key, histograms=[hist])
    if refine_range_deg:
        hist.set_refinements({"Limits": list(refine_range_deg)})

    hap = ph.data["Histograms"][hist.name]
    hap["Size"][0] = "isotropic"; hap["Size"][1][0] = _NO_SIZE_UM; hap["Size"][2][0] = False
    hap["Mustrain"][0] = "isotropic"; hap["Mustrain"][1][0] = 0.0; hap["Mustrain"][2][0] = False

    sample = hist.data["Sample Parameters"]
    disp = "Shift" if "Shift" in sample else "DisplaceX"
    if refine_displacement:
        zero_step = ("zero+displacement", {"set": {"Instrument Parameters": ["Zero"],
                                                   "Sample Parameters": [disp]}})
    else:
        # Refine instrument Zero only by default to avoid >95% Zero/Shift collinearity on a single scan.
        zero_step = ("zero", {"set": {"Instrument Parameters": ["Zero"]}})
    steps = [
        ("scale+background", {"set": {"Background": {"no. coeffs": background_terms, "refine": True},
                                      "Sample Parameters": ["Scale"]}}),
        zero_step,
        ("U,V,W", {"set": {"Instrument Parameters": ["U", "V", "W"]}}),
        ("X,Y", {"set": {"Instrument Parameters": ["X", "Y"]}}),
        ("SH/L", {"set": {"Instrument Parameters": ["SH/L"]}}),
    ]
    log = []
    for name, ref in steps:
        gpx.save()
        # GSAS-II reserves calibration.bak<number>.gpx and parses that number.
        bak = workdir / "rollback.gpx"
        shutil.copyfile(gpx.filename, bak)
        prev = gpx.data["Covariance"]["data"].get("Rvals", {}).get("Rwp")
        try:
            gpx.do_refinements([ref])
            rv = gpx.data["Covariance"]["data"].get("Rvals", {})
            ok = (not rv.get("Aborted") and rv.get("converged", True) and rv.get("Rwp") is not None
                  and math.isfinite(rv["Rwp"]) and (prev is None or rv["Rwp"] <= prev))
            if not ok:
                reason = "后端未返回有效 Rwp" if rv.get("Rwp") is None else "Rwp 恶化或精修中止"
                rv = dict(rv, error=reason)
        except Exception as exc:
            rv, ok = {"error": repr(exc)}, False
        log.append({"step": name, "accepted": bool(ok), "Rwp": rv.get("Rwp"), "GOF": rv.get("GOF"),
                    "error": rv.get("error")})
        if not ok:
            shutil.copyfile(bak, gpx.filename)
            gpx = G2sc.G2Project(gpxfile=str(gpx.filename))
    hist = gpx.histograms()[0]
    gsas.write_instprm(str(out_instprm), hist)

    inst = hist.data["Instrument Parameters"][0]
    accepted = [s for s in log if s["accepted"]]
    rolled_back = [s["step"] for s in log if not s["accepted"]]
    summary = {
        "standard": standard_key,
        "data_file": Path(data_file).name,
        "standard_cif": Path(standard_cif).name,
        "lattice_fixed_from_cif": True,
        "refine_displacement": bool(refine_displacement),
        "wavelength_A": instprm_wavelengths(read_instprm(out_instprm)),
        "profile": {k: float(inst[k][1]) for k in ("Zero", "U", "V", "W", "X", "Y", "SH/L") if k in inst},
        "units": {"U,V,W": "centideg^2", "X,Y": "centideg", "Zero": "deg 2theta"},
        "final_Rwp": accepted[-1]["Rwp"] if accepted else None,
        "final_GOF": accepted[-1]["GOF"] if accepted else None,
        "rolled_back_steps": rolled_back,
        "steps": log,
        "warnings": warnings,
        "out_instprm": Path(out_instprm).name,
    }
    with open(out_instprm.with_suffix(".calibration.json"), "w", encoding="utf-8") as fp:
        json.dump(summary, fp, ensure_ascii=False, indent=2)
    return summary
