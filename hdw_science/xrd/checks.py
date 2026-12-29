"""Pre-flight cross-checks: recorded conditions vs. files actually used."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .config import SampleConfig
from .phaselib import PhaseCheckError, PhaseEntry, check_cif

WAVELENGTH_TOL_A = 2e-4
STEP_REL_TOL = 0.05
RANGE_TOL_DEG = 0.05


@dataclass
class CheckReport:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    size_strain_enabled: bool = True

    @property
    def ok(self) -> bool:
        return not self.errors


def read_instprm(path) -> dict[str, str]:
    """Read wavelength and type from GSAS-II .instprm or legacy GSAS .prm/.inst/.ins."""
    out: dict[str, str] = {}
    with open(path, encoding="utf-8", errors="replace") as fp:
        for raw in fp:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if ":" in line and not line.startswith("INS"):
                k, v = line.split(":", 1)
                out[k.strip()] = v.strip()
            elif raw.startswith("INS"):
                tag = raw[:12].split()
                body = raw[12:].split()
                if len(tag) >= 2 and tag[-1] == "HTYPE" and body:
                    out.setdefault("Type", body[0][:3])
                elif len(tag) >= 3 and tag[-1] == "ICONS" and len(body) >= 2:
                    lam1, lam2 = float(body[0]), float(body[1])
                    if lam2 > 0:
                        out.setdefault("Lam1", str(lam1))
                        out.setdefault("Lam2", str(lam2))
                    else:
                        out.setdefault("Lam", str(lam1))
    return out


def instprm_wavelengths(iprm: dict[str, str]) -> list[float]:
    if "Lam1" in iprm:
        return [float(iprm["Lam1"]), float(iprm["Lam2"])]
    if "Lam" in iprm:
        return [float(iprm["Lam"])]
    return []


def preflight(cfg: SampleConfig, library: dict[str, PhaseEntry]) -> CheckReport:
    rep = CheckReport()
    c = cfg.conditions

    # 1. wavelength recorded vs instrument file
    iprm = read_instprm(cfg.instprm)
    lam_file = instprm_wavelengths(iprm)
    if not lam_file:
        rep.errors.append(f"仪器参数文件中没有波长 (Lam/Lam1): {cfg.instprm.name}")
    else:
        n = min(len(lam_file), len(c.wavelength_A))
        if len(lam_file) != len(c.wavelength_A):
            rep.warnings.append(
                f"波长个数不一致：记录 {c.wavelength_A}，仪器文件 {lam_file}（Kα1/Kα2 是否剥离？）")
        for a, b in zip(c.wavelength_A[:n], lam_file[:n]):
            if abs(a - b) > WAVELENGTH_TOL_A:
                rep.errors.append(f"波长不符：记录 {a} Å vs 仪器文件 {b} Å（单位是否为 Å？靶材是否一致？）")
    if iprm.get("Type", "").strip() not in ("PXC", "PXB"):
        rep.warnings.append(f"仪器类型 Type={iprm.get('Type')}，本流程按实验室 CW X 射线设计")

    # 2. phases vs library and CIF
    for p in cfg.phases:
        if p.cif.name.endswith("COD1008288.cif"):
            rep.warnings.append("COD 1008288 为 Mg2NiD4 氘化物结构，不得直接当作普通氢化物定量。")
        entry = library.get(p.library_key)
        if entry is None:
            rep.errors.append(f"物相 '{p.name}' 的 library_key='{p.library_key}' 未在物相库登记")
            continue
        if entry.role == "standard":
            rep.warnings.append(f"物相 '{p.name}' 在库中标记为标样，确认是否有意混入样品")
        try:
            rep.warnings.extend(check_cif(entry, p.cif))
        except PhaseCheckError as exc:
            rep.errors.append(str(exc))
        if p.pref_ori_axis is not None and len(p.pref_ori_axis) != 3:
            rep.errors.append(f"物相 '{p.name}' pref_ori_axis 应为 [h,k,l]")

    # 3. instrumental broadening
    mode = cfg.strategy.size_strain
    if mode == "off":
        rep.size_strain_enabled = False
    elif not c.instrument_standard:
        if mode == "on":
            rep.errors.append("size_strain=on 但未记录 instrument_standard（若仅需唯象拟合纳米宽峰，请显式设为 phenomenological）")
            rep.size_strain_enabled = False
        elif mode == "phenomenological":
            rep.warnings.append("未提供仪器标样，已启用 phenomenological 唯象峰宽拟合：输出的尺寸/微应变含仪器展宽贡献，仅供拟合峰形，勿直接作为绝对晶粒尺寸发表")
            rep.size_strain_enabled = True
        else:
            rep.warnings.append("未记录仪器标样 → 跳过晶粒尺寸/微应变精修")
            rep.size_strain_enabled = False
    return rep


def check_data_axis(cfg: SampleConfig, x: np.ndarray, rep: CheckReport) -> None:
    """Compare recorded 2θ range/step with the data actually loaded."""
    x = np.asarray(x, dtype=float)
    if x.size < 10:
        rep.errors.append("数据点过少（<10）")
        return
    step = float(np.median(np.diff(x)))
    c = cfg.conditions
    if abs(step - c.step_deg) > STEP_REL_TOL * c.step_deg:
        rep.errors.append(f"步长不符：记录 {c.step_deg}°，数据 {step:.5f}°")
    lo, hi = float(x.min()), float(x.max())
    r0, r1 = c.two_theta_range_deg
    if abs(lo - r0) > RANGE_TOL_DEG + step or abs(hi - r1) > RANGE_TOL_DEG + step:
        rep.warnings.append(f"扫描范围：记录 {r0}–{r1}°，数据 {lo:.3f}–{hi:.3f}°")
    rr = cfg.strategy.refine_range_deg
    if rr and (rr[0] < lo - step or rr[1] > hi + step):
        rep.errors.append(f"精修范围 {rr} 超出数据范围 {lo:.3f}–{hi:.3f}°")
