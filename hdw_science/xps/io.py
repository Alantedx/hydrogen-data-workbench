"""Multi-format XPS reader: Thermo Avantage .VGD (+ .xml), .xlsx/.xls, and .csv/.txt."""
from __future__ import annotations

import csv
import re
import struct
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

DEFAULT_AL_KA_EV = 1486.68


@dataclass
class Spectrum:
    name: str                       # raw scan title, e.g. "Nb3d Scan"
    region_key: str | None          # canonical key, e.g. "Nb3d", "Survey", or None
    be_eV: np.ndarray               # ascending binding energy (eV)
    intensity: np.ndarray           # intensity (CPS or counts)
    unit: str = "CPS"
    photon_energy_eV: float | None = None
    source_path: str = ""
    pre_shifted: bool = False       # True if reading an Avantage *_0/_1/_2 or already-shifted Excel sheet
    meta: dict = field(default_factory=dict)


_CANONICAL_PATTERNS = [
    ("Survey", r"survey"),
    ("MgKLL", r"mg\s*kll"),
    ("Mg1s", r"mg\s*1s"),
    ("Mg2p", r"mg\s*2p"),
    ("Nb3d", r"nb\s*3d"),
    ("Ni2p", r"ni\s*2p"),
    ("Co2p", r"co\s*2p"),
    ("Cr2p", r"cr\s*2p"),
    ("V2p", r"(?<![a-z])v\s*2p"),
    ("Ti2p", r"ti\s*2p"),
    ("Y3d", r"(?<![a-z])y\s*3d"),
    ("Zn2p", r"zn\s*2p"),
    ("Cu2p", r"cu\s*2p"),
    ("O1s", r"(?<![a-z])o\s*1s"),
    ("C1s", r"(?<![a-z])c\s*1s"),
    ("N1s", r"(?<![a-z])n\s*1s"),
]


def classify_region(name: str) -> str | None:
    low = name.strip().lower()
    for key, pat in _CANONICAL_PATTERNS:
        if re.search(pat, low):
            return key
    return None


def _extract_vgd_photon_energy(ole) -> float | None:
    """Scan Thermo OLE property streams for VT_R4 (0x04) Al/Mg Ka source photon energy."""
    for entry in ole.listdir():
        if not entry or not entry[0].startswith("\x05"):
            continue
        buf = ole.openstream(entry).read()
        for off in range(0, len(buf) - 7, 2):
            tag = struct.unpack_from("<I", buf, off)[0]
            if tag == 4:
                val = struct.unpack_from("<f", buf, off + 4)[0]
                if (1485.0 <= val <= 1488.0) or (1252.0 <= val <= 1255.0):
                    return round(float(val), 4)
    return None


def read_vgd(vgd_path: str | Path, xml_path: str | Path | None = None) -> Spectrum:
    import olefile  # type: ignore

    vgd_path = Path(vgd_path)
    xml = Path(xml_path) if xml_path else vgd_path.with_suffix(".xml")
    if not xml_path and not xml.exists():
        xml = next((f for f in vgd_path.parent.iterdir() if f.name.casefold()==xml.name.casefold()),xml)
    ole = olefile.OleFileIO(str(vgd_path))
    try:
        payload = ole.openstream("VGData").read()
        axes = ole.openstream("VGSpaceAxes").read()
        hv = _extract_vgd_photon_energy(ole)
    finally:
        ole.close()

    y = np.frombuffer(payload, dtype='<f8').copy()
    be = None
    if xml.is_file():
        ax = ET.parse(xml).find(".//AxisX")
        if ax is not None and "Minimum" in ax.attrib and "Maximum" in ax.attrib:
            lo, hi = float(ax.attrib["Minimum"]), float(ax.attrib["Maximum"])
            be = np.linspace(hi, lo, len(y))
    if be is None:
        k_start, k_step = struct.unpack_from("<dd", axes, 30)
        hv_eff = hv if hv is not None else DEFAULT_AL_KA_EV
        be = hv_eff - (k_start + k_step * np.arange(len(y), dtype=float))

    order = np.argsort(be)
    stem = vgd_path.stem
    m_ver = re.match(r"^(.+?)_(\d+)$", stem)
    has_base_sibling = False
    if m_ver and vgd_path.parent.is_dir():
        base_cf = m_ver.group(1).casefold()
        has_base_sibling = any(
            f.is_file() and f.suffix.lower() == ".vgd" and f.stem.casefold() == base_cf
            for f in vgd_path.parent.iterdir()
        )
    clean_name = m_ver.group(1) if has_base_sibling else stem
    return Spectrum(
        name=clean_name,
        region_key=classify_region(clean_name),
        be_eV=be[order],
        intensity=y[order],
        unit="CPS",
        photon_energy_eV=hv,
        source_path=str(vgd_path),
        pre_shifted=has_base_sibling,
        meta={"variant_suffix": m_ver.group(2) if has_base_sibling else None, "xml_used": xml.is_file()},
    )


def read_excel(xlsx_path: str | Path, *, bounded=False) -> dict[str, Spectrum]:
    """Read Thermo Avantage exported .xlsx or .xls workbooks."""
    xlsx_path = Path(xlsx_path)
    out: dict[str, Spectrum] = {}
    if xlsx_path.suffix.lower() == ".xls":
        import xlrd  # type: ignore

        with xlrd.open_workbook(str(xlsx_path), on_demand=True) as wb:
            sheets = []
            total = 0
            if bounded and wb.nsheets > 64:
                raise ValueError('工作表数量超过限制')
            for index in range(wb.nsheets):
                sheet = wb.sheet_by_index(index)
                total += sheet.nrows
                if bounded and (sheet.nrows > 51000 or total > 250000):
                    raise ValueError('工作簿行数超过限制')
                sheets.append((sheet.name, [sheet.row_values(row, 0, min(sheet.ncols, 6))
                                            for row in range(sheet.nrows)]))
                wb.unload_sheet(index)
    else:
        import openpyxl  # type: ignore

        wb = openpyxl.load_workbook(str(xlsx_path), read_only=True, data_only=True)
        try:
            sheets = []
            total = 0
            if bounded and len(wb.sheetnames) > 64:
                raise ValueError('工作表数量超过限制')
            for name in wb.sheetnames:
                rows = []
                for row in wb[name].iter_rows(max_col=6, values_only=True):
                    total += 1
                    if bounded and (len(rows) >= 51000 or total > 250000):
                        raise ValueError('工作簿行数超过限制')
                    rows.append(row)
                sheets.append((name, rows))
        finally:
            wb.close()

    def _extract_sheet_xy(rows):
        be_col = int_col = None
        be_pat = re.compile(r"\b(be|binding\s*energy|e\s*\(ev\))\b|结合能", re.I)
        int_pat = re.compile(r"\b(cps|counts?|intensity|raw)\b|强度|计数", re.I)
        for row in rows[:30]:
            b_idx = i_idx = None
            for c_idx, cell in enumerate(row):
                if not isinstance(cell, str):
                    continue
                txt = cell.strip()
                if not txt:
                    continue
                if b_idx is None and be_pat.search(txt):
                    b_idx = c_idx
                elif i_idx is None and int_pat.search(txt):
                    i_idx = c_idx
            if b_idx is not None and i_idx is not None and b_idx != i_idx:
                be_col, int_col = b_idx, i_idx
                break

        if be_col is not None and int_col is not None:
            xs, ys = [], []
            for row in rows:
                if len(row) <= max(be_col, int_col):
                    continue
                c_x, c_y = row[be_col], row[int_col]
                if isinstance(c_x, bool) or isinstance(c_y, bool):
                    continue
                try:
                    vx, vy = float(c_x), float(c_y)
                except (TypeError, ValueError):
                    continue
                if np.isfinite(vx) and np.isfinite(vy) and -30.0 <= vx <= 1490.0:
                    xs.append(vx)
                    ys.append(vy)
            if len(xs) >= 20:
                return xs, ys

        # Fallback: extract numeric rows and guard against a leading 0/1-based row-index column
        num_rows = []
        for row in rows:
            nums = []
            for cell in row:
                if cell is None or isinstance(cell, bool) or (isinstance(cell, str) and not cell.strip()):
                    continue
                try:
                    v = float(cell)
                except (TypeError, ValueError):
                    nums = []
                    break
                if np.isfinite(v):
                    nums.append(v)
                if len(nums) == 3:
                    break
            if len(nums) >= 2:
                num_rows.append(nums)

        if len(num_rows) >= 20 and all(len(r) >= 3 for r in num_rows):
            col0 = np.asarray([r[0] for r in num_rows], dtype=float)
            col1 = np.asarray([r[1] for r in num_rows], dtype=float)
            if (col0[0] in (0.0, 1.0)
                    and np.allclose(np.diff(col0), 1.0)
                    and np.all((col1 >= -30.0) & (col1 <= 1490.0))):
                return col1.tolist(), [r[2] for r in num_rows]

        xs, ys = [], []
        for nums in num_rows:
            if -30.0 <= nums[0] <= 1490.0:
                xs.append(nums[0])
                ys.append(nums[1])
        return xs, ys

    scores: dict[str, tuple[bool, int]] = {}
    secondary_pat = re.compile(r"peak|table|summary|param|fit|info", re.I)
    for sname, rows in sheets:
        rkey = classify_region(sname)
        if rkey is None:
            continue
        xs, ys = _extract_sheet_xy(rows)
        if len(xs) >= 20:
            score = (not bool(secondary_pat.search(sname)), len(xs))
            if rkey in scores and score <= scores[rkey]:
                continue
            be = np.asarray(xs, dtype=float)
            inten = np.asarray(ys, dtype=float)
            order = np.argsort(be)
            out[rkey] = Spectrum(
                name=sname,
                region_key=rkey,
                be_eV=be[order],
                intensity=inten[order],
                unit="CPS",
                source_path=f"{xlsx_path}#{sname}",
                pre_shifted=False,
            )
            scores[rkey] = score
    return out


def read_delimited(path: str | Path, name: str | None = None) -> Spectrum:
    """Read a 2-column (BE, Intensity) .csv / .txt / .xy file."""
    path = Path(path)
    xs, ys = [], []
    with open(path, encoding="utf-8-sig", errors="replace") as fp:
        for line in fp:
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            parts = re.split(r"[,\t; ]+", s)
            if len(parts) < 2:
                continue
            try:
                xv, yv = float(parts[0]), float(parts[1])
            except ValueError:
                continue
            if np.isfinite(xv) and np.isfinite(yv):
                xs.append(xv)
                ys.append(yv)
    if len(xs) < 15:
        raise ValueError(f"未在 {path} 中读取到有效 XPS 两列谱图数据")
    be = np.asarray(xs, dtype=float)
    inten = np.asarray(ys, dtype=float)
    order = np.argsort(be)
    nm = name or path.stem
    return Spectrum(name=nm, region_key=classify_region(nm), be_eV=be[order],
                    intensity=inten[order], source_path=str(path))


def _matching(folder, suffix):
    return [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == suffix]


def load_xps_source(source: str | Path, variant: str | None = None, *, bounded=False) -> dict[str, Spectrum]:
    """Load all XPS regions from a .DATA directory, parent sample directory, .xlsx/.xls, or single spectrum.

    When loading a directory containing base `*.VGD` alongside `*_0.VGD`/`*_1.VGD` Avantage variants:
    - `variant=None` (default) loads the unshifted raw base `*.VGD` scans so `mgxrd.xps` performs
      traceable C 1s charge calibration from scratch.
    - `variant="0"` / `"1"` / `"2"` selects that specific Data Grid variant suffix.
    """
    p = Path(source)
    if p.is_file():
        ext = p.suffix.lower()
        if ext in (".xlsx", ".xls"):
            return read_excel(p, bounded=bounded)
        if ext == ".vgd":
            sp = read_vgd(p)
            return {sp.region_key or sp.name: sp}
        sp = read_delimited(p)
        return {sp.region_key or sp.name: sp}

    if not p.is_dir():
        raise FileNotFoundError(f"XPS 数据路径不存在: {p}")

    # Prefer direct *.VGD in p; if none, check immediate *.DATA child folder
    vgds = sorted(_matching(p, ".vgd"))
    if not vgds:
        data_dirs = sorted(d for d in p.iterdir() if d.is_dir() and d.name.upper().endswith(".DATA"))
        if data_dirs:
            vgds = sorted(_matching(data_dirs[0], ".vgd"))

    out: dict[str, Spectrum] = {}
    if vgds:
        base_stems = {vf.stem.casefold() for vf in vgds if not re.match(r"^(.+?)_(\d+)$", vf.stem)}
        selected_vgds = []
        for vf in vgds:
            m_ver = re.match(r"^(.+?)_(\d+)$", vf.stem)
            ver = m_ver.group(2) if (m_ver and m_ver.group(1).casefold() in base_stems) else None
            if ver == variant:
                selected_vgds.append(vf)
        if not selected_vgds and variant is None:
            selected_vgds = vgds
        for vf in selected_vgds:
            sp = read_vgd(vf)
            if sp.region_key and sp.region_key not in out:
                out[sp.region_key] = sp
        return out

    # Fallback: check for an Excel workbook or two-column text files in p
    excels = sorted([*_matching(p, ".xlsx"), *_matching(p, ".xls")])
    if excels:
        return read_excel(excels[0], bounded=bounded)
    for tf in sorted([*_matching(p, ".csv"), *_matching(p, ".txt"), *_matching(p, ".xy")]):
        try:
            sp = read_delimited(tf)
            if sp.region_key:
                out[sp.region_key] = sp
        except ValueError:
            continue
    return out
