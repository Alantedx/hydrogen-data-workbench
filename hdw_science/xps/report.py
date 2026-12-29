"""XPS exports: summary CSV, Origin closed-baseline polygon-fill CSV, JSON audit, and plots."""
from __future__ import annotations

import csv
import datetime as _dt
import json
from pathlib import Path

import numpy as np

from .fitter import RegionFitResult
from .io import Spectrum




def export_xps_outputs(sample_id: str, fit_bundle: dict, outdir: str | Path) -> dict[str, str]:
    """Write CSV and JSON deliverables for one XPS sample."""
    from ..models import validate_name
    validate_name(sample_id)
    sdir = Path(outdir) / sample_id
    sdir.mkdir(parents=True, exist_ok=True)

    regions: dict[str, RegionFitResult] = fit_bundle["regions"]
    shift_eV = float(fit_bundle["charge_calibration"]["shift_eV"])

    peaks_csv = _write_peaks_csv(sample_id, regions, sdir / f"{sample_id}_xps_peaks.csv")
    origin_csv = _write_origin_fill_csv(regions, fit_bundle.get("survey"), shift_eV,
                                        sdir / f"{sample_id}_Origin_含基线闭合填充.csv")
    json_path = _write_json_summary(sample_id, fit_bundle, sdir / f"{sample_id}_xps_result.json")

    return {
        "peaks_csv": str(peaks_csv),
        "origin_fill_csv": str(origin_csv),
        "result_json": str(json_path),
    }


def _write_peaks_csv(sample_id: str, regions: dict[str, RegionFitResult], out_path: Path) -> Path:
    with open(out_path, "w", encoding="utf-8-sig", newline="") as fp:
        w = csv.writer(fp)
        w.writerow([
            "sample_id", "region", "selected_model", "state", "subshell",
            "corrected_BE_eV", "BE_su_eV", "raw_BE_eV",
            "FWHM_eV", "FWHM_su_eV", "subpeak_area", "subpeak_region_pct",
            "state_total_pct", "state_pct_su", "primary_valence_pct",
            "below_2sigma", "assignment", "kind", "constraint_note",
        ])
        for rkey, rf in regions.items():
            for st in rf.states:
                for i, sp in enumerate(st.subpeaks):
                    w.writerow([
                        sample_id, rkey, rf.selected_model, st.label, sp.subshell,
                        f"{sp.center_eV:.3f}", sp.center_su_eV, f"{sp.raw_center_eV:.3f}",
                        f"{sp.fwhm_eV:.3f}", sp.fwhm_su_eV,
                        f"{sp.area:.2f}", f"{sp.area_percent_of_region:.2f}",
                        f"{st.area_percent:.2f}" if i == 0 else "",
                        st.area_percent_su if i == 0 else "",
                        f"{st.primary_valence_percent:.2f}" if (i == 0 and st.primary_valence_percent is not None) else "",
                        st.below_2sigma if i == 0 else "",
                        st.assignment,
                        "refined" if i == 0 else "locked_spin_orbit_partner",
                        sp.constraint_note,
                    ])
    return out_path


def _write_origin_fill_csv(regions: dict[str, RegionFitResult], survey: Spectrum | None,
                           shift_eV: float, out_path: Path) -> Path:
    """Export Origin-ready table with baseline-closed upper/lower curves for 1-click peak shading."""
    ordered_keys = list(regions.keys())
    max_rows = max([len(regions[k].be_corrected_eV) for k in ordered_keys] + ([len(survey.be_eV)] if survey else [0]))

    with open(out_path, "w", encoding="utf-8-sig", newline="") as fp:
        w = csv.writer(fp)
        header: list[str] = []
        if survey is not None:
            header.extend(["Survey_BE_eV", "Survey_cps"])
        for rkey in ordered_keys:
            rf = regions[rkey]
            header.extend([f"{rkey}_BE_eV", f"{rkey}_cps", f"{rkey}_baseline", f"{rkey}_total_fit", f"{rkey}_residual"])
            for sp in rf.subpeaks:
                col = f"{rkey}_{sp.key}"
                header.extend([
                    f"{col}_upper_baseline_plus_peak",
                    f"{col}_lower_baseline",
                    f"{col}_net_peak",
                ])
        w.writerow(header)

        for i in range(max_rows):
            row: list[str] = []
            if survey is not None:
                if i < len(survey.be_eV):
                    row.extend([f"{survey.be_eV[i] + shift_eV:.17g}", f"{survey.intensity[i]:.17g}"])
                else:
                    row.extend(["", ""])
            for rkey in ordered_keys:
                rf = regions[rkey]
                if i < len(rf.be_corrected_eV):
                    bg_i = float(rf.background[i])
                    row.extend([
                        f"{rf.be_corrected_eV[i]:.17g}",
                        f"{rf.y_obs[i]:.17g}",
                        f"{bg_i:.17g}",
                        f"{rf.y_calc[i]:.17g}",
                        f"{rf.residual[i]:.17g}",
                    ])
                    for sp in rf.subpeaks:
                        net_i = float(sp.curve[i])
                        row.extend([f"{bg_i + net_i:.17g}", f"{bg_i:.17g}", f"{net_i:.17g}"])
                else:
                    row.extend([""] * (5 + 3 * len(rf.subpeaks)))
            w.writerow(row)
    return out_path


def _write_json_summary(sample_id: str, fit_bundle: dict, out_path: Path) -> Path:
    regions: dict[str, RegionFitResult] = fit_bundle["regions"]
    payload = {
        "sample_id": sample_id,
        "timestamp": _dt.datetime.now().isoformat(timespec="seconds"),
        "charge_calibration": fit_bundle["charge_calibration"],
        "surface_atomic_percent_rsf_estimate": fit_bundle["surface_atomic_percent_rsf_estimate"],
        "regions": {},
    }
    for rkey, rf in regions.items():
        payload["regions"][rkey] = {
            "scan_name": rf.scan_name,
            "selected_model": rf.selected_model,
            "background_mode": rf.background_mode,
            "n_points": rf.n_points,
            "n_params": rf.n_params,
            "rmse": round(rf.rmse, 4),
            "r2": round(rf.r2, 5),
            "bic": round(rf.bic, 2),
            "caveat": rf.caveat,
            "warnings": rf.warnings,
            "model_comparison": rf.model_comparison,
            "states": [
                {
                    "label": st.label,
                    "assignment": st.assignment,
                    "is_satellite": st.is_satellite,
                    "corrected_BE_eV": {"value": round(st.main_center_eV, 4), "su": None if st.center_su_eV is None else round(st.center_su_eV, 4), "kind": "refined"},
                    "raw_BE_eV": {"value": round(st.raw_main_center_eV, 4), "kind": "refined"},
                    "FWHM_eV": {"value": round(st.main_fwhm_eV, 4), "su": None if st.fwhm_su_eV is None else round(st.fwhm_su_eV, 4), "kind": "refined"},
                    "area_percent": {"value": round(st.area_percent, 2), "su": None if st.area_percent_su is None else round(st.area_percent_su, 2), "kind": "derived"},
                    "primary_valence_percent": None if st.primary_valence_percent is None else round(st.primary_valence_percent, 2),
                    "below_2sigma": st.below_2sigma,
                    "subpeaks": [
                        {
                            "subshell": sp.subshell,
                            "corrected_BE_eV": round(sp.center_eV, 4),
                            "FWHM_eV": round(sp.fwhm_eV, 4),
                            "area": round(sp.area, 2),
                            "region_percent": round(sp.area_percent_of_region, 2),
                            "constraint": sp.constraint_note,
                        }
                        for sp in st.subpeaks
                    ],
                }
                for st in rf.states
            ],
        }
    with open(out_path, "w", encoding="utf-8") as fp:
        json.dump(payload, fp, ensure_ascii=False, indent=2)
    return out_path
