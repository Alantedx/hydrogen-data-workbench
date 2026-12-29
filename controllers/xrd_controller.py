"""Prepare and check local measurements before starting an external interpreter."""
from contextlib import ExitStack
from pathlib import Path
import hashlib
import json
import numpy as np
import pandas as pd
import yaml
from hdw_science.resources import temporary, materialize, resource
from hdw_science.models import Result, validate_name
from hdw_science.xrd.config import load_sample
from hdw_science.xrd.checks import preflight, check_data_axis
from hdw_science.xrd.phaselib import check_cif, load_library
from hdw_science.xrd.web_io import prepare_xrd_upload, LIMIT
from hdw_science.xrd.backend_runner import run
from science_export.pipeline import output_folder, read_result


def builtins():
    return {item.name.split("_COD")[0]:item.name
            for item in resource("phases","cif").iterdir() if item.name.endswith(".cif")}


def prepare(path, tmp, dwell=None):
    if path.stat().st_size > LIMIT:
        raise ValueError("衍射文件大于 100 MB")
    return prepare_xrd_upload(path.name,path.read_bytes(),Path(tmp),dwell)


def scan(path):
    path = Path(path)
    with temporary() as tmp:
        info = prepare(path,tmp)
        preview = None
        if info["step_deg"] is not None:
            arr = np.loadtxt(info["data_file"])
            preview = Result("xrd",path.parent,{"sample_id":path.stem},
                             {"XRD":pd.DataFrame(arr[:,:2],columns=["two_theta_deg","yobs"])})
        info.pop("data_file")
        return path,info,preview


def instrument(stack, custom):
    return Path(custom).resolve() if custom else materialize(stack,"instruments","CuKa12_start.instprm")


def refine(path,root,name,settings,backend,check_only=False):
    validate_name(name)
    with ExitStack() as stack:
        tmp = Path(stack.enter_context(temporary())).resolve()
        info = prepare(path,tmp,settings.get("dwell"))
        phases = []
        pref_ori = settings.get("pref_ori") or {}
        for key, custom in settings["phases"].items():
            cif = Path(custom).resolve() if custom else materialize(stack,"phases","cif",builtins()[key])
            entry = dict(name=key, cif=str(cif))
            if pref_ori.get(key):
                entry["pref_ori_axis"] = list(pref_ori[key])
            phases.append(entry)
        inst = instrument(stack,settings["instrument"])
        if not settings["instrument"] and settings["standard"]:
            raise ValueError("起始仪器模板未经标定，不能填写标样作为已标定依据")
        sample = tmp/"sample.yaml"
        strategy = dict(size_strain=settings["mode"], overall_uiso=settings["uiso"])
        if settings.get("refine_range"):
            strategy["refine_range_deg"] = list(settings["refine_range"])
        if settings.get("background_terms") is not None:
            strategy["background_terms"] = int(settings["background_terms"])
        record = dict(sample_id=name,data_file=str(info["data_file"]),instprm=str(inst),
                      conditions=dict(target=settings["target"],wavelength_A=settings["wavelengths"],
                                      two_theta_range_deg=settings["range"],step_deg=settings["step"],
                                      instrument_standard=settings["standard"] or None),
                      phases=phases,strategy=strategy)
        sample.write_text(yaml.safe_dump(record,allow_unicode=True),encoding="utf8")
        cfg = load_sample(sample)
        rep = preflight(cfg,load_library())
        if info["step_deg"] is not None:
            check_data_axis(cfg,np.loadtxt(cfg.data_file,usecols=0),rep)
        if info["wavelength_A"] and not np.allclose(info["wavelength_A"],settings["wavelengths"],atol=2e-4):
            rep.errors.append("文件记录波长与输入不一致")
        if rep.errors:
            raise ValueError("；".join(rep.errors))
        if check_only:
            return "预检通过。"+"；".join(info["notes"]+rep.warnings)
        with output_folder(root,name) as out:
            run(dict(action="refine",sample=sample,output=out.resolve()),**backend)
            dest = out/name/f"{name}_result.json"
            meta = json.loads(dest.read_text(encoding="utf8"))
            meta["checks"]["warnings"].extend(info["notes"])
            meta["files"]["source"] = dict(path=path.name,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
            meta["record"] = None
            meta["dwell_s"] = settings.get("dwell")
            dest.write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding="utf8")
        return read_result(Path(root)/name/dest.name)


def calibrate(path, root, name, key, custom, backend, standard_cif=None, refine_displacement=False):
    validate_name(name)
    lib = load_library()
    entry = lib.get(key)
    if entry is None or entry.role != "standard":
        raise ValueError(f"'{key}' 不是物相库中登记的标样")
    with ExitStack() as stack:
        work = stack.enter_context(temporary())
        info = prepare(path, work)
        if standard_cif:
            cif = Path(standard_cif).resolve()
            check_cif(entry, cif)
        else:
            cif = materialize(stack, "phases", "cif", builtins()[key])
        with output_folder(root, name) as out:
            (out / name).mkdir()
            target = (out / name / f"{name}.instprm").resolve()
            report = run(
                dict(
                    action="calibrate",
                    data=info["data_file"],
                    key=key,
                    cif=cif,
                    instrument=instrument(stack, custom),
                    output=target,
                    refine_displacement=bool(refine_displacement),
                ),
                **backend,
            )
            steps = report.get("steps") or []
            # Core scale+background must converge, and at least one instrument profile step must be accepted.
            # Optional tail steps (e.g. SH/L) may roll back cleanly while keeping the last converged state.
            accepted = {s["step"] for s in steps if s.get("accepted") and
                        s.get("Rwp") is not None and np.isfinite(s["Rwp"])}
            if "scale+background" not in accepted or not accepted.intersection({"U,V,W", "X,Y", "SH/L"}):
                failures = [f"{s['step']}: {s.get('error') or 'Rwp 未改善'} (Rwp: {s.get('Rwp')})"
                            for s in steps if not s.get("accepted")]
                raise RuntimeError("仪器标定核心步骤未收敛，未发布标定文件。\n" + "\n".join(failures))
        return Path(root) / name / target.name
