from pathlib import Path
import pandas as pd
from hdw_science.models import Result
from hdw_science.xps import load_xps_library, load_xps_source, fit_dataset
from hdw_science.xps.report import export_xps_outputs
from science_export.pipeline import output_folder


def scan(paths):
    spectra = {}
    for path in paths:
        group = load_xps_source(path, bounded=True)
        overlap = group.keys() & spectra.keys()
        if overlap:
            raise ValueError("重复谱区，请分样品分析：" + ", ".join(overlap))
        spectra.update(group)
    if not spectra:
        raise ValueError("未找到有效谱图")
    return spectra


def fit(spectra, root, name, charge="auto", shift=0, reference=284.8, background=None, models=None):
    lib = load_xps_library()
    lib.target_be_eV = reference
    if background:
        for preset in lib.regions.values():
            preset.background = background
    if not set(spectra).intersection(lib.regions):
        raise ValueError("至少选择一个已识别的高分辨谱区")
    if charge == "auto" and "C1s" not in spectra:
        raise ValueError("自动校正需要 C 1s，请选择手动偏移或不校正。")
    with output_folder(root, name) as tmp:
        bundle = fit_dataset(spectra, lib, charge == "auto", shift if charge == "manual" else None, models)
        outputs = export_xps_outputs(name, bundle, tmp)
        import json
        meta = json.loads(Path(outputs["result_json"]).read_text(encoding="utf8"))
        curves = {}
        for key, rf in bundle["regions"].items():
            cols = dict(BE_eV=rf.be_corrected_eV, cps=rf.y_obs, baseline=rf.background,
                        total_fit=rf.y_calc, residual=rf.residual)
            for peak in rf.subpeaks:
                cols[peak.key+"_upper_baseline_plus_peak"] = rf.background + peak.curve
                cols[peak.key+"_lower_baseline"] = rf.background
                cols[peak.key+"_net_peak"] = peak.curve
            curves[key] = pd.DataFrame(cols)
        if bundle["survey"] is not None:
            survey = bundle["survey"]
            curves["Survey"] = pd.DataFrame(dict(
                BE_eV=survey.be_eV + bundle["charge_calibration"]["shift_eV"], cps=survey.intensity))
    return Result("xps", Path(root) / name, meta, curves)
