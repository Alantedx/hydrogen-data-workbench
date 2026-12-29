"""Worker operations. Paths are staged by the client, never by a sample record."""
from pathlib import Path
from .config import load_sample
from .phaselib import load_library


def execute(job):
    lib = load_library()
    out = Path(job["output"])
    if job["action"] == "calibrate":
        from .instrument import calibrate_instrument
        return calibrate_instrument(
            job["data"], job["cif"], job["key"], job["instrument"],
            out, lib,
            refine_range_deg=job.get("refine_range_deg"),
            background_terms=int(job.get("background_terms", 6)),
            refine_displacement=bool(job.get("refine_displacement", False)),
            workdir=Path.cwd(),
        )
    from .engine import refine_sample
    from .report import summarize
    cfg = load_sample(job["sample"])
    result = refine_sample(cfg,lib,out)
    if result["status"] != "ok":
        raise ValueError(str(result["checks"]) + str(result["stages"])[-900:])
    summarize([result], out/cfg.sample_id/"summary.csv")
    return result["status"]
