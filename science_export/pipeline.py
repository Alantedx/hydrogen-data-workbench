"""Pair curve files with their metrics; never run a second fit on export."""
from contextlib import contextmanager
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

from hdw_science.models import Result, validate_name


@contextmanager
def output_folder(root, name):
    """Publish a complete, new sample directory on the destination filesystem."""
    root = Path(root)
    target = root / validate_name(name)
    if not root.is_dir():
        raise ValueError("请先选择输出目录")
    if target.exists() or target.is_symlink():
        raise FileExistsError(f"目录 {target.name} 已存在，请更换文件名。")
    with TemporaryDirectory(dir=root, prefix=".hdw-") as tmp:
        yield Path(tmp)
        if target.exists() or target.is_symlink():
            raise FileExistsError(target)
        (Path(tmp) / name).rename(target)


def read_result(path):
    path = Path(path)
    meta = json.loads(path.read_text(encoding="utf-8-sig"))
    folder = path.parent
    sample = validate_name(meta["sample_id"])
    if "regions" not in meta:
        if meta.get("status") != "ok":
            raise ValueError("不是成功的精修结果")
        frame = pd.read_csv(folder / f"{sample}_curves.csv")
        columns = ["two_theta_deg", "yobs", "ycalc", "background", "obs_minus_calc"]
        return Result("xrd", folder, meta, {"XRD": frame[columns]})
    wide = pd.read_csv(folder / f"{sample}_Origin_含基线闭合填充.csv", float_precision="round_trip")
    curves = {}
    for key, region in meta["regions"].items():
        frame = wide.filter(regex="^" + re.escape(key + "_")).dropna(how="all")
        frame.columns = [col[len(key)+1:] for col in frame]
        if (len(frame) != region["n_points"] or not np.isfinite(frame.to_numpy(float)).all()
                or not {"BE_eV", "cps", "baseline", "total_fit", "residual"} <= set(frame)):
            raise ValueError(f"{key} 曲线与指标不匹配")
        for col in frame:
            if col.endswith("_net_peak"):
                prefix = col[:-8]
                if not np.allclose(frame[prefix+"upper_baseline_plus_peak"] -
                                   frame[prefix+"lower_baseline"], frame[col], atol=0.00016):
                    raise ValueError(f"{key} 闭合填充数据不一致")
        curves[key] = frame
    if "Survey_BE_eV" in wide:
        curves["Survey"] = wide[["Survey_BE_eV","Survey_cps"]].dropna().rename(
            columns={"Survey_BE_eV":"BE_eV","Survey_cps":"cps"})
    if not curves:
        raise ValueError("结果中没有可绘制的谱区")
    return Result("xps", folder, meta, curves)
