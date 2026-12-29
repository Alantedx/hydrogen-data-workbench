"""Plots and summary tables."""
from __future__ import annotations

import csv
import json
from pathlib import Path

import numpy as np


SUMMARY_FIELDS = ["sample_id", "status", "Rwp_percent", "GOF", "phase", "wt_percent", "wt_su",
                  "a_A", "a_su", "c_A", "c_su", "V_A3", "size_nm", "size_su", "size_kind",
                  "microstrain_1e-6", "strain_su", "strain_kind", "below_2sigma"]


def summarize(results: list[dict], out_csv: str | Path) -> Path:
    """One row per (sample, phase); extra columns for process variables."""
    proc_keys = sorted({k for r in results for k in _flatten(r.get("process", {}))})
    out_csv = Path(out_csv)
    with open(out_csv, "w", newline="", encoding="utf-8-sig") as fp:
        w = csv.writer(fp)
        w.writerow(SUMMARY_FIELDS + [f"process.{k}" for k in proc_keys])
        for r in results:
            proc = _flatten(r.get("process", {}))
            fit = r.get("fit", {})
            phases = r.get("phases") or {"": {}}
            for name, p in phases.items():
                g = lambda k, f="value": (p.get(k) or {}).get(f)
                w.writerow([r["sample_id"], r.get("status"), fit.get("Rwp_percent"), fit.get("GOF"),
                            name, g("wt_fraction"), g("wt_fraction", "su"), g("a"), g("a", "su"),
                            g("c"), g("c", "su"), g("volume"),
                            g("crystallite_size"), g("crystallite_size", "su"),
                            g("crystallite_size", "kind"), g("microstrain"),
                            g("microstrain", "su"), g("microstrain", "kind"),
                            p.get("below_2sigma")]
                           + [proc.get(k) for k in proc_keys])
    return out_csv


def _flatten(d: dict, prefix: str = "") -> dict:
    out = {}
    for k, v in d.items():
        key = f"{prefix}{k}"
        if isinstance(v, dict):
            out.update(_flatten(v, key + "."))
        else:
            out[key] = v
    return out


def load_results(outdir: str | Path) -> list[dict]:
    res = []
    for f in sorted(Path(outdir).glob("*/*_result.json")):
        with open(f, encoding="utf-8") as fp:
            r = json.load(fp)
        r["result_json"] = str(f)
        res.append(r)
    return res
