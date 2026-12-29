"""Load and query phases/xps_library.yaml."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass
class StatePrior:
    label: str
    assignment: str
    center_eV: float
    window_eV: tuple[float, float]
    fwhm_eV: tuple[float, float]
    eta: float = 0.30
    asym: float = 0.0
    splitting_eV: float | None = None
    is_satellite_of: str | None = None


@dataclass
class ModelPreset:
    name: str
    states: list[StatePrior]


@dataclass
class SpinOrbitSpec:
    main_subshell: str
    partner_subshell: str
    area_ratio: float
    splitting_eV: float
    splitting_tol_eV: float = 0.05
    fwhm_ratio_bounds: tuple[float, float] = (1.0, 1.12)


@dataclass
class RegionPreset:
    key: str
    aliases: list[str]
    be_range_eV: tuple[float, float]
    background: str
    orbital_type: str
    rsf_al_ka: float
    models: list[ModelPreset]
    spin_orbit: SpinOrbitSpec | None = None
    caveat: str = ""


@dataclass
class XPSLibrary:
    charge_region: str
    charge_component: str
    target_be_eV: float
    regions: dict[str, RegionPreset] = field(default_factory=dict)
    base_target_be_eV: float = 284.80


from ..resources import resource


def load_xps_library(path: str | Path | None = None) -> XPSLibrary:
    path = Path(path) if path else resource("phases", "xps_library.yaml")
    with path.open(encoding="utf-8") as fp:
        raw = yaml.safe_load(fp) or {}

    cref = raw.get("charge_reference") or {}
    regions: dict[str, RegionPreset] = {}
    for key, rd in (raw.get("regions") or {}).items():
        so_raw = rd.get("spin_orbit")
        so = None
        if so_raw:
            so = SpinOrbitSpec(
                main_subshell=str(so_raw["main_subshell"]),
                partner_subshell=str(so_raw["partner_subshell"]),
                area_ratio=float(so_raw["area_ratio"]),
                splitting_eV=float(so_raw["splitting_eV"]),
                splitting_tol_eV=float(so_raw.get("splitting_tol_eV", 0.05)),
                fwhm_ratio_bounds=(float(so_raw.get("fwhm_ratio_bounds", [1.0, 1.12])[0]),
                                   float(so_raw.get("fwhm_ratio_bounds", [1.0, 1.12])[1])),
            )
        models = []
        for md in rd.get("models") or []:
            states = [
                StatePrior(
                    label=str(sd["label"]),
                    assignment=str(sd.get("assignment", sd["label"])),
                    center_eV=float(sd["center_eV"]),
                    window_eV=(float(sd["window_eV"][0]), float(sd["window_eV"][1])),
                    fwhm_eV=(float(sd["fwhm_eV"][0]), float(sd["fwhm_eV"][1])),
                    eta=float(sd.get("eta", 0.30)),
                    asym=float(sd.get("asym", 0.0)),
                    splitting_eV=float(sd["splitting_eV"]) if sd.get("splitting_eV") is not None else None,
                    is_satellite_of=sd.get("is_satellite_of"),
                )
                for sd in (md.get("states") or [])
            ]
            models.append(ModelPreset(name=str(md["name"]), states=states))
        regions[key] = RegionPreset(
            key=key,
            aliases=list(rd.get("aliases") or [key]),
            be_range_eV=(float(rd["be_range_eV"][0]), float(rd["be_range_eV"][1])),
            background=str(rd.get("background", "smart_shirley")),
            orbital_type=str(rd.get("orbital_type", "s")),
            rsf_al_ka=float(rd.get("rsf_al_ka", 1.0)),
            models=models,
            spin_orbit=so,
            caveat=str(rd.get("caveat", "")),
        )

    base_ref = float(cref.get("target_be_eV", 284.80))
    return XPSLibrary(
        charge_region=str(cref.get("region", "C1s")),
        charge_component=str(cref.get("component", "C-C/C-H")),
        target_be_eV=base_ref,
        regions=regions,
        base_target_be_eV=base_ref,
    )
