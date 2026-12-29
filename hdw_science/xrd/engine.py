"""Staged Rietveld refinement with automatic rollback."""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import math
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np

from . import __version__, gsas
from .checks import CheckReport, check_data_axis, preflight
from .config import SampleConfig
from .phaselib import PhaseEntry


@dataclass
class StageRecord:
    name: str
    description: str
    accepted: bool
    rwp_before: float | None
    rwp_after: float | None
    gof_after: float | None
    reason: str = ""
    converged: bool | None = None


@dataclass
class Stage:
    name: str
    description: str
    apply: Callable                     # apply(gpx, ctx) -> None (sets refinement flags)
    enabled: Callable = lambda ctx: True


@dataclass
class Context:
    cfg: SampleConfig
    report: CheckReport
    displacement_key: str = "Shift"
    log: list[str] = field(default_factory=list)


MAX_CYCLES = 30      # least-squares cycles per stage (GSAS-II default is only 3)

# --------------------------------------------------------------------------- stages
def _stage_background_scale(gpx, ctx: Context):
    s = ctx.cfg.strategy
    hist = gpx.histograms()[0]
    # histogram scale is fixed; phase fractions carry the intensity (avoids 100 % correlation)
    hist.data["Sample Parameters"]["Scale"][1] = False
    gpx.set_refinement({"set": {
        "Background": {"type": s.background_type, "no. coeffs": s.background_terms, "refine": True},
        "Scale": True,
    }})


def _stage_displacement(gpx, ctx: Context):
    gpx.set_refinement({"set": {"Sample Parameters": [ctx.displacement_key]}})


def _stage_cell(gpx, ctx: Context):
    gpx.set_refinement({"set": {"Cell": True}})


def _stage_size(gpx, ctx: Context):
    hname = gpx.histograms()[0].name
    for ph in gpx.phases():
        hap = ph.data["Histograms"].get(hname)
        if hap and abs(hap["Size"][1][0] - 1.0) < 1e-6:
            hap["Size"][1][0] = 0.05  # seed at 50 nm to avoid flat gradient at 1.0 um
    gpx.set_refinement({"set": {"Size": {"type": "isotropic", "refine": True}}})


def _stage_mustrain(gpx, ctx: Context):
    gpx.set_refinement({"set": {"Mustrain": {"type": "isotropic", "refine": True}}})


def _stage_overall_uiso(gpx, ctx: Context):
    for ph in gpx.phases():
        atoms = ph.data["Atoms"]
        cx, ct, cs, cia = ph.data["General"]["AtomPtrs"]
        if atoms and all(float(a[cia + 1]) == 0.0 for a in atoms):
            for a in atoms:
                a[cia + 1] = 0.01  # seed away from 0.0 when CIF had placeholder 0
        if len(atoms) > 1:
            vlist = [f"{ph.id}::AUiso:{i}" for i in range(len(atoms))]
            gpx.add_EquivConstr(vlist, override=True)
        ph.set_refinements({"Atoms": {"all": "U"}})


def _stage_pref_ori(gpx, ctx: Context):
    hname = gpx.histograms()[0].name
    for spec in ctx.cfg.phases:
        if not spec.pref_ori_axis:
            continue
        po = gpx.phase(spec.name).data["Histograms"][hname]["Pref.Ori."]
        po[0] = "MD"
        po[3] = list(spec.pref_ori_axis)
        po[2] = True


DEFAULT_STAGES: list[Stage] = [
    Stage("background_scale", "背景 + 各相相分数", _stage_background_scale),
    Stage("displacement", "样品位移（BB 几何为 Shift）", _stage_displacement),
    Stage("cell", "晶格常数", _stage_cell),
    Stage("size", "各向同性晶粒尺寸（或唯象展宽）", _stage_size,
          enabled=lambda ctx: ctx.report.size_strain_enabled),
    Stage("mustrain", "各向同性微应变", _stage_mustrain,
          enabled=lambda ctx: ctx.report.size_strain_enabled),
    Stage("overall_uiso", "整体约束各向同性原子位移参数 Uiso", _stage_overall_uiso,
          enabled=lambda ctx: ctx.cfg.strategy.overall_uiso),
    Stage("pref_ori", "March-Dollase 择优取向（仅指定了轴的物相）", _stage_pref_ori,
          enabled=lambda ctx: any(p.pref_ori_axis for p in ctx.cfg.phases)),
]


# --------------------------------------------------------------------------- helpers
def _rvals(gpx) -> dict:
    return dict(gpx.data["Covariance"]["data"].get("Rvals", {}))


def _sig_lookup(gpx) -> dict[str, float]:
    cov = gpx.data["Covariance"]["data"]
    sig = cov.get("sig")
    if sig is None:
        return {}
    return {k: float(s) for k, s in zip(cov.get("varyList", []), sig) if s is not None}


def _physical_problems(gpx) -> list[str]:
    probs = []
    hname = gpx.histograms()[0].name
    for ph in gpx.phases():
        hap = ph.data["Histograms"].get(hname)
        if not hap:
            continue
        if hap["Scale"][0] < 0:
            probs.append(f"{ph.name} 相分数为负")
        if hap["Size"][1][0] <= 0 or (hap["Size"][2][0] and hap["Size"][1][0] >= 9.99):
            probs.append(f"{ph.name} 尺寸越界或触及 10 µm 上限夹断 ({hap['Size'][1][0]:.3f} µm)")
        if hap["Mustrain"][1][0] < 0:
            probs.append(f"{ph.name} 微应变 < 0")
        if hap["Pref.Ori."][2] and hap["Pref.Ori."][1] <= 0:
            probs.append(f"{ph.name} 择优取向比 ≤ 0")
        atoms = ph.data["Atoms"]
        if atoms:
            cia = ph.data["General"]["AtomPtrs"][3]
            u0 = float(atoms[0][cia + 1])
            if atoms[0][cia] == "I" and (u0 < -0.005 or u0 > 0.25):
                probs.append(f"{ph.name} Uiso 非物理 ({u0:.4f} Å^2)")
    return probs


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fp:
        for chunk in iter(lambda: fp.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _finite(x) -> bool:
    try:
        return x is not None and math.isfinite(float(x))
    except (TypeError, ValueError):
        return False


# --------------------------------------------------------------------------- main
def refine_sample(cfg: SampleConfig, library: dict[str, PhaseEntry], outdir: str | Path,
                  stages: list[Stage] | None = None, verbose: bool = False) -> dict:
    """Run the full staged refinement for one sample; returns a result dict
    (also written to ``<outdir>/<sample_id>/<sample_id>_result.json``)."""
    from .config import validate
    validate(cfg)
    stages = stages or DEFAULT_STAGES
    sdir = Path(outdir) / cfg.sample_id
    sdir.mkdir(parents=True, exist_ok=True)
    gpx_path = sdir / f"{cfg.sample_id}.gpx"

    rep = preflight(cfg, library)
    result = _base_result(cfg, rep)
    if not rep.ok:
        result["status"] = "preflight_failed"
        return _finish(result, sdir)

    G2sc = gsas.load(verbose)
    gpx = G2sc.G2Project(newgpx=str(gpx_path))
    hist = gpx.add_powder_histogram(str(cfg.data_file), str(cfg.instprm), fmthint=cfg.fmthint)
    check_data_axis(cfg, np.asarray(hist.getdata("x")), rep)
    result["checks"] = {"errors": rep.errors, "warnings": rep.warnings}
    if not rep.ok:
        result["status"] = "preflight_failed"
        return _finish(result, sdir)

    for spec in cfg.phases:
        gpx.add_phase(str(spec.cif), phasename=spec.name, histograms=[hist])
    if cfg.strategy.refine_range_deg:
        hist.set_refinements({"Limits": list(cfg.strategy.refine_range_deg)})

    sample = hist.data["Sample Parameters"]
    ctx = Context(cfg=cfg, report=rep,
                  displacement_key="Shift" if "Shift" in sample else "DisplaceX")
    result["geometry_in_gsas"] = sample.get("Type")
    gpx.data["Controls"]["data"]["max cyc"] = MAX_CYCLES
    gpx.save()

    rwp_prev: float | None = None
    tol = cfg.strategy.rwp_tolerance
    for i, st in enumerate(stages):
        if not st.enabled(ctx):
            result["stages"].append(StageRecord(st.name, st.description, False, rwp_prev,
                                                None, None, "未启用（条件不满足）").__dict__)
            continue
        backup = sdir / f".stage{i}_{st.name}.bak.gpx"
        gpx.save()
        shutil.copyfile(gpx_path, backup)
        reason, rv = "", {}
        try:
            st.apply(gpx, ctx)
            gpx.do_refinements([{}])
            rv = _rvals(gpx)
            rwp = rv.get("Rwp")
            if rv.get("Aborted") or not _finite(rwp):
                reason = "精修中止或 Rwp 非有限值"
            elif rwp_prev is not None and rwp > rwp_prev + tol:
                reason = f"Rwp 变差 {rwp_prev:.3f} → {rwp:.3f}"
            else:
                probs = _physical_problems(gpx)
                if probs:
                    reason = "物理不合理: " + "; ".join(probs)
        except Exception as exc:  # GSAS-II raises plain Exceptions
            reason = f"异常: {exc!r}"

        accepted = not reason
        rec = StageRecord(st.name, st.description, accepted, rwp_prev,
                          rv.get("Rwp"), rv.get("GOF"), reason,
                          None if rv.get("converged") is None else bool(rv.get("converged")))
        result["stages"].append(rec.__dict__)
        if accepted:
            rwp_prev = float(rv["Rwp"])
        else:
            shutil.copyfile(backup, gpx_path)
            gpx = G2sc.G2Project(gpxfile=str(gpx_path))
        backup.unlink(missing_ok=True)

    if rwp_prev is None:
        result["status"] = "refinement_failed"
        return _finish(result, sdir)

    result.update(extract_results(gpx, cfg))
    result["status"] = "ok"
    result["gpx"] = gpx_path.name
    import csv
    with (sdir / f"{cfg.sample_id}_reflections.csv").open("w", encoding="utf8", newline="") as fp:
        writer = csv.writer(fp)
        writer.writerow(["phase","two_theta_deg"])
        for phase, group in gpx.histograms()[0].reflections().items():
            for reflection in group["RefList"]:
                writer.writerow([phase,float(reflection[5])])
    _export_curves(gpx, sdir / f"{cfg.sample_id}_curves.csv")
    return _finish(result, sdir)


def _base_result(cfg: SampleConfig, rep: CheckReport) -> dict:
    files = {"data": cfg.data_file, "instprm": cfg.instprm}
    files.update({f"cif:{p.name}": p.cif for p in cfg.phases})
    return {
        "sample_id": cfg.sample_id,
        "timestamp": _dt.datetime.now().isoformat(timespec="seconds"),
        "mgxrd_version": __version__,
        "record": cfg.source_path.name if cfg.source_path else None,
        "conditions_kind": "fixed",
        "conditions": {**{k: v for k, v in cfg.conditions.__dict__.items() if k != "extra"},
                       **cfg.conditions.extra},
        "process": cfg.process,
        "strategy": cfg.strategy.__dict__,
        "files": {k: {"path": Path(v).name, "sha256": _sha256(v) if Path(v).is_file() else None}
                  for k, v in files.items()},
        "checks": {"errors": rep.errors, "warnings": rep.warnings},
        "stages": [],
    }


def extract_results(gpx, cfg: SampleConfig) -> dict:
    """Pull final values + s.u. from the project; label each as refined/derived."""
    hist = gpx.histograms()[0]
    hname, hId = hist.name, hist.id
    rv = _rvals(gpx)
    sig = _sig_lookup(gpx)
    try:
        mass = hist.ComputeMassFracs()
    except Exception:
        mass = {}
    resid = hist.residuals

    def q(value, su=None, kind="refined", unit="", note=""):
        d = {"value": None if value is None else float(value),
             "su": None if su is None else float(su), "kind": kind, "unit": unit}
        if note:
            d["note"] = note
        return d

    phases = {}
    for ph in gpx.phases():
        pId = ph.id
        hap = ph.data["Histograms"][hname]
        cell, cell_su = ph.get_cell_and_esd()
        sg = ph.data["General"]["SGData"]["SpGrp"]
        cell_refined = ph.data["General"]["Cell"][0]
        ck = "refined" if cell_refined else "fixed"
        entry = {
            "space_group": sg,
            "a": q(cell["length_a"], cell_su.get("length_a"), ck, "Å"),
            "b": q(cell["length_b"], cell_su.get("length_b"), ck, "Å"),
            "c": q(cell["length_c"], cell_su.get("length_c"), ck, "Å"),
            "volume": q(cell["volume"], cell_su.get("volume"),
                        "derived" if cell_refined else "fixed", "Å^3", "由晶格常数计算"),
            "phase_fraction": q(hap["Scale"][0], sig.get(f"{pId}:{hId}:Scale"),
                                "refined" if hap["Scale"][1] else "fixed", "",
                                "GSAS-II 相分数（非质量分数）"),
            "bragg_R_percent": q(resid.get(f"{pId}:{hId}:Rf"), None, "derived", "%",
                                 "Bragg R(F)"),
        }
        if ph.name in mass:
            v, su = mass[ph.name]
            entry["wt_fraction"] = q(100 * v, 100 * su, "derived", "wt%",
                                     "由相分数 × 晶胞质量归一化推得；未考虑非晶相")
            entry["below_2sigma"] = bool(su > 0 and v < 2 * su)
        size_ref = hap["Size"][2][0]
        uncal = not cfg.conditions.instrument_standard or cfg.strategy.size_strain == 'phenomenological'
        size_kind = ("phenomenological" if uncal else "refined") if size_ref else "fixed"
        size_note = "GSAS-II 各向同性相干衍射畴尺寸，不等于颗粒尺寸"
        if not size_ref:
            size_note += "；未精修，为默认值，勿引用"
        elif uncal:
            size_note += "；仅作唯象峰宽拟合，勿作为绝对粒径发表"
        entry["crystallite_size"] = q(
            1000 * hap["Size"][1][0],
            1000 * sig[f"{pId}:{hId}:Size;i"] if f"{pId}:{hId}:Size;i" in sig else None,
            size_kind, "nm", size_note)
        mu_ref = hap["Mustrain"][2][0]
        mu_kind = ("phenomenological" if uncal else "refined") if mu_ref else "fixed"
        mu_note = "各向同性微应变"
        if not mu_ref:
            mu_note += "；未精修，为默认值，勿引用"
        elif uncal:
            mu_note += "；仅为唯象峰形参数"
        entry["microstrain"] = q(
            hap["Mustrain"][1][0], sig.get(f"{pId}:{hId}:Mustrain;i"),
            mu_kind, "1e-6", mu_note)
        po = hap["Pref.Ori."]
        if po[2]:
            entry["march_dollase"] = q(po[1], sig.get(f"{pId}:{hId}:MD"), "refined", "",
                                       f"轴 {po[3]}")
        atoms = ph.data["Atoms"]
        if atoms and cfg.strategy.overall_uiso:
            cia = ph.data["General"]["AtomPtrs"][3]
            u_su = sig.get(f"{pId}::AUiso:0")
            entry["overall_Uiso"] = q(float(atoms[0][cia + 1]), u_su,
                                      "refined" if u_su is not None else "fixed", "Å^2",
                                      "全原子等值约束整体各向同性位移参数（含热振动与静态无序）")
        phases[ph.name] = entry

    sample = hist.data["Sample Parameters"]
    disp = {k: q(sample[k][0], sig.get(f":{hId}:{k}"), "refined" if sample[k][1] else "fixed", "µm")
            for k in ("Shift", "DisplaceX")
            if k in sample and (sample[k][1] or k == ("Shift" if "Shift" in sample else "DisplaceX"))}
    return {
        "fit": {
            "Rwp_percent": rv.get("Rwp"), "GOF": rv.get("GOF"), "chi2": rv.get("chisq"),
            "Nobs": rv.get("Nobs"), "Nvars": rv.get("Nvars"),
            "converged": rv.get("converged"), "Rp_percent": resid.get("R"),
            "wRb_percent": resid.get("wRb"),
        },
        "sample_displacement": disp,
        "phases": phases,
    }


def _export_curves(gpx, path: Path) -> None:
    hist = gpx.histograms()[0]
    cols = {k: np.ma.filled(hist.getdata(k).astype(float), np.nan)
            for k in ("x", "yobs", "ycalc", "background", "residual")}
    arr = np.column_stack([cols[k] for k in cols])
    np.savetxt(path, arr, delimiter=",", header="two_theta_deg,yobs,ycalc,background,obs_minus_calc",
               comments="")


def _finish(result: dict, sdir: Path) -> dict:
    out = sdir / f"{result['sample_id']}_result.json"
    with open(out, "w", encoding="utf-8") as fp:
        json.dump(result, fp, ensure_ascii=False, indent=2, default=_json_default)
    result["result_json"] = str(out)
    return result


def _json_default(o):
    if isinstance(o, (np.floating, np.integer)):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, Path):
        return str(o)
    return str(o)
