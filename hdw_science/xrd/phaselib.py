"""Phase library: expected space groups for phases common in Mg-H systems.

The library stores *only* identity information (space-group number and
Hermann-Mauguin symbol). Lattice parameters and atomic positions always come
from CIF files supplied and verified by the user (ICSD / COD / literature).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml


class PhaseCheckError(ValueError):
    """Raised when a CIF does not match the expected phase."""


@dataclass
class PhaseEntry:
    key: str
    label: str
    sg_number: int
    sg_hm: str
    role: str = "sample"          # sample | standard | catalyst | impurity
    notes: str = ""
    aliases: list[str] = field(default_factory=list)


def load_library(path: str | Path | None = None) -> dict[str, PhaseEntry]:
    from ..resources import resource
    source = Path(path) if path else resource("phases", "phase_library.yaml")
    with source.open(encoding="utf-8") as fp:
        raw = yaml.safe_load(fp) or {}
    lib: dict[str, PhaseEntry] = {}
    for key, d in (raw.get("phases") or {}).items():
        lib[key] = PhaseEntry(
            key=key,
            label=d.get("label", key),
            sg_number=int(d["sg_number"]),
            sg_hm=str(d["sg_hm"]),
            role=d.get("role", "sample"),
            notes=d.get("notes", ""),
            aliases=list(d.get("aliases", [])),
        )
    return lib


def normalize_hm(symbol: str) -> str:
    """'P 42/m n m', 'P4_2/mnm', 'P 63/m m c:1' -> 'p42/mnm', 'p63/mmc'."""
    s = symbol.strip().strip("'\"").split(":")[0]
    return re.sub(r"[\s_]", "", s).lower()


_NUM_TAGS = ("_space_group_it_number", "_symmetry_int_tables_number")
_HM_TAGS = ("_space_group_name_h-m_alt", "_symmetry_space_group_name_h-m")


def read_cif_spacegroup(cif_path: str | Path) -> tuple[int | None, str | None]:
    """Return (IT number, H-M symbol) declared in a CIF (either may be None)."""
    number = hm = None
    with open(cif_path, encoding="utf-8", errors="replace") as fp:
        for line in fp:
            parts = line.strip().split(None, 1)
            if len(parts) != 2:
                continue
            tag, value = parts[0].lower(), parts[1].strip()
            if tag in _NUM_TAGS and number is None:
                try:
                    number = int(value.strip("'\""))
                except ValueError:
                    pass
            elif tag in _HM_TAGS and hm is None:
                hm = value.strip("'\"")
    return number, hm


def check_cif(entry: PhaseEntry, cif_path: str | Path) -> list[str]:
    """Verify a CIF against a library entry.

    Returns a list of warnings; raises PhaseCheckError on a definite mismatch.
    """
    cif_path = Path(cif_path)
    if not cif_path.is_file():
        raise PhaseCheckError(f"[{entry.key}] CIF 不存在: {cif_path}")
    number, hm = read_cif_spacegroup(cif_path)
    warnings: list[str] = []
    if number is None and hm is None:
        raise PhaseCheckError(f"[{entry.key}] CIF 中未找到空间群信息: {cif_path.name}")
    if number is not None and number != entry.sg_number:
        raise PhaseCheckError(
            f"[{entry.key}] 空间群编号不符: CIF={number}, 期望={entry.sg_number} ({entry.sg_hm})"
        )
    accepted_hm = {normalize_hm(entry.sg_hm), *(normalize_hm(a) for a in entry.aliases)}
    if hm is not None and normalize_hm(hm) not in accepted_hm:
        msg = f"[{entry.key}] H-M 符号不同: CIF='{hm}', 期望='{entry.sg_hm}'"
        if number is None:
            raise PhaseCheckError(msg)
        warnings.append(msg + "（编号一致，可能是设置/原点不同，请人工确认）")
    if number is None:
        warnings.append(f"[{entry.key}] CIF 未给出空间群编号，仅按 H-M 符号核对")
    return warnings
