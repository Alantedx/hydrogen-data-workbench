"""Sample record (YAML) loading and validation."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


class ConfigError(ValueError):
    pass


@dataclass
class PhaseSpec:
    name: str                       # phase name used in GSAS-II and in outputs
    library_key: str                # key in phase_library.yaml
    cif: Path
    pref_ori_axis: list[int] | None = None


@dataclass
class Conditions:
    """Measurement conditions as recorded by the operator (units in key names)."""
    target: str
    wavelength_A: list[float]
    two_theta_range_deg: list[float]
    step_deg: float
    geometry: str = "Bragg-Brentano"
    instrument_standard: str | None = None   # e.g. "LaB6 SRM 660c"; None = uncalibrated
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class Strategy:
    background_type: str = "chebyschev-1"
    background_terms: int = 6
    refine_range_deg: list[float] | None = None
    size_strain: str = "auto"       # auto | on | off | phenomenological
    rwp_tolerance: float = 0.0      # allowed Rwp increase (percentage points) to accept a stage
    overall_uiso: bool = False      # refine one constrained overall Uiso per phase (useful when CIF has Uiso=0)


@dataclass
class SampleConfig:
    sample_id: str
    data_file: Path
    instprm: Path
    conditions: Conditions
    phases: list[PhaseSpec]
    strategy: Strategy
    process: dict[str, Any] = field(default_factory=dict)
    fmthint: str | None = None
    source_path: Path | None = None


def _req(d: dict, key: str, where: str):
    if key not in d or d[key] in (None, ""):
        raise ConfigError(f"{where}: 缺少必填字段 '{key}'")
    return d[key]


def _path(base: Path, p: str) -> Path:
    q = Path(p)
    return q if q.is_absolute() else (base / q).resolve()


def load_sample(path: str | Path) -> SampleConfig:
    path = Path(path).resolve()
    base = path.parent
    with open(path, encoding="utf-8") as fp:
        d = yaml.safe_load(fp) or {}
    where = path.name

    c = _req(d, "conditions", where)
    wl = _req(c, "wavelength_A", where + ":conditions")
    wl = [float(x) for x in (wl if isinstance(wl, list) else [wl])]
    rng = [float(x) for x in _req(c, "two_theta_range_deg", where + ":conditions")]
    known = {"target", "wavelength_A", "two_theta_range_deg", "step_deg", "geometry",
             "instrument_standard"}
    cond = Conditions(
        target=str(_req(c, "target", where + ":conditions")),
        wavelength_A=wl,
        two_theta_range_deg=rng,
        step_deg=float(_req(c, "step_deg", where + ":conditions")),
        geometry=str(c.get("geometry", "Bragg-Brentano")),
        instrument_standard=c.get("instrument_standard") or None,
        extra={k: v for k, v in c.items() if k not in known},
    )

    phases = []
    for i, p in enumerate(_req(d, "phases", where)):
        w = f"{where}:phases[{i}]"
        axis = p.get("pref_ori_axis")
        phases.append(PhaseSpec(
            name=str(_req(p, "name", w)),
            library_key=str(p.get("library_key", p.get("name"))),
            cif=_path(base, _req(p, "cif", w)),
            pref_ori_axis=[int(v) for v in axis] if axis else None,
        ))

    s = d.get("strategy") or {}
    strat = Strategy(
        background_type=s.get("background_type", "chebyschev-1"),
        background_terms=int(s.get("background_terms", 6)),
        refine_range_deg=[float(x) for x in s["refine_range_deg"]] if s.get("refine_range_deg") else None,
        size_strain=str(s.get("size_strain", "auto")).lower(),
        rwp_tolerance=float(s.get("rwp_tolerance", 0.0)),
        overall_uiso=bool(s.get("overall_uiso", False)),
    )

    cfg = SampleConfig(
        sample_id=str(_req(d, "sample_id", where)),
        data_file=_path(base, _req(d, "data_file", where)),
        instprm=_path(base, _req(d, "instprm", where)),
        conditions=cond,
        phases=phases,
        strategy=strat,
        process=d.get("process") or {},
        fmthint=d.get("fmthint"),
        source_path=path,
    )
    validate(cfg)
    return cfg


def validate(cfg: SampleConfig) -> None:
    from ..models import validate_name
    import math
    w = validate_name(cfg.sample_id)
    if not all(math.isfinite(x) for x in [*cfg.conditions.wavelength_A,
               *cfg.conditions.two_theta_range_deg, cfg.conditions.step_deg, cfg.strategy.rwp_tolerance]):
        raise ConfigError("扫描条件必须为有限数值")
    if not cfg.data_file.is_file():
        raise ConfigError(f"{w}: 数据文件不存在 {cfg.data_file}")
    if not cfg.instprm.is_file():
        raise ConfigError(f"{w}: 仪器参数文件不存在 {cfg.instprm}")
    c = cfg.conditions
    if not c.wavelength_A or any(x <= 0 or x > 3.0 for x in c.wavelength_A):
        raise ConfigError(f"{w}: wavelength_A 应为 Å 单位的正数（实验室 X 射线约 0.5–2.3 Å）")
    if len(c.two_theta_range_deg) != 2 or c.two_theta_range_deg[0] >= c.two_theta_range_deg[1]:
        raise ConfigError(f"{w}: two_theta_range_deg 应为 [起始, 结束]，单位 °")
    if not (0 < c.step_deg < 1):
        raise ConfigError(f"{w}: step_deg={c.step_deg} 不合理（单位 °2θ）")
    names = [p.name for p in cfg.phases]
    if not names:
        raise ConfigError(f"{w}: 至少需要一个物相")
    if len(set(names)) != len(names):
        raise ConfigError(f"{w}: 物相名称重复 {names}")
    s = cfg.strategy
    if s.size_strain not in ("auto", "on", "off", "phenomenological"):
        raise ConfigError(f"{w}: strategy.size_strain 只能是 auto/on/off/phenomenological")
    if s.background_terms < 1 or s.background_terms > 36:
        raise ConfigError(f"{w}: background_terms 超出范围 1–36")
    if s.refine_range_deg and s.refine_range_deg[0] >= s.refine_range_deg[1]:
        raise ConfigError(f"{w}: refine_range_deg 顺序错误")
