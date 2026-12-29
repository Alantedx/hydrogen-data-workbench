"""Upload adapters for fresh per-session working directories."""
import io
import os
import re
import stat
import struct
import zipfile
from pathlib import Path, PureWindowsPath
from threading import Lock
from xml.etree import ElementTree

import numpy as np

from .phaselib import PhaseCheckError, PhaseEntry, check_cif

LIMIT = 100 * 1024**2
EXPANDED = 150 * 1024**2
FIT_LOCK = Lock()


def safe_name(name):
    if (not name or len(name) > 180 or name.endswith((' ', '.')) or
            PureWindowsPath(name).is_reserved() or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)):
        raise ValueError('无效文件名或路径')
    return name


def matches(key, path):
    return bool(re.match(re.escape(key) + r'(?:$|[_. -])', Path(path).stem, re.I))


def discover_builtin_cifs(cif_dir: Path, library: dict[str, PhaseEntry]) -> dict[str, list[Path]]:
    result = {key: [] for key in library}
    for path in sorted(cif_dir.glob('*.cif')):
        keys = [key for key in library if matches(key, path)]
        if not keys or path.is_symlink():
            continue
        key = max(keys, key=len)
        try:
            check_cif(library[key], path)
        except PhaseCheckError:
            continue
        result[key].append(path)
    return result


def _archive(raw):
    offset = raw.rfind(b'PK\x05\x06', max(0, len(raw)-65557))
    if offset < 0 or offset + 22 > len(raw):
        raise ValueError('ZIP 目录不完整')
    count, size = struct.unpack_from('<HI', raw, offset+10)
    if (count > 2048 or size > 2*1024**2 or size > offset or
            raw.count(b'PK\x01\x02', offset-size, offset) > 2048 or
            raw[max(0,offset-20):offset-16] == b'PK\x06\x07'):
        raise ValueError('ZIP 目录过大或不支持 ZIP64')
    return zipfile.ZipFile(io.BytesIO(raw))


def _members(archive):
    seen = set()
    total = 0
    if len(archive.filelist) > 2048:
        raise ValueError('压缩包条目过多')
    for item in archive.infolist():
        total += item.file_size
        parts = item.filename.removesuffix('/').split('/')
        if (total > EXPANDED or len(parts) > 20 or item.orig_filename != item.filename
                or stat.S_ISLNK(item.external_attr >> 16) or item.flag_bits & 1
                or item.filename.casefold() in seen or item.compress_type not in (0, 8)):
            raise ValueError('压缩包不安全或解压超过 150 MB')
        for part in parts:
            safe_name(part)
        seen.add(item.filename.casefold())
    return archive.infolist()


def _rigaku(raw):
    if len(raw) < 3166:
        raise ValueError('RAW 文件截断')
    start, stop, step = struct.unpack_from('<fff', raw, 2962)
    count, = struct.unpack_from('<I', raw, 3154)
    if (not 2 <= count <= 500000 or len(raw) != 3158 + count * 4 or
            not step > 0 or not count - 1.001 <= (stop-start)/step <= count + .001):
        raise ValueError('未知 Rigaku RAW 布局，请导出 RASX')
    return start + np.arange(count) * float(f'{step:.7g}'), np.frombuffer(raw, '<f4', offset=3158)


def _table(raw, profile=False):
    rows = []
    for line in io.BytesIO(raw):
        if len(line) > 8192 or len(rows) >= 500000:
            raise ValueError('谱线过长或点数过多')
        fields = line.removeprefix(b'\xef\xbb\xbf').split(b'#')[0].replace(b',', b' ').split()
        if not fields:
            continue
        try:
            row = tuple(map(float, fields[:2] if profile else fields))
        except ValueError:
            if not rows and not profile:
                continue
            raise ValueError('谱线含非数值数据') from None
        if len(row) not in (2, 3) or rows and len(rows[0]) != len(row):
            raise ValueError('需要两列或三列数据')
        rows.append(row)
    if len(rows) < 2:
        raise ValueError('有效数据不足')
    return np.asarray(rows).T


def prepare_xrd_upload(filename: str, raw_bytes: bytes, workdir: Path,
                       dwell_time_s: float | None = None) -> dict:
    path = workdir / safe_name(filename)
    ext = path.suffix.lower()
    if not raw_bytes or len(raw_bytes) > LIMIT or ext not in ('.raw','.fxye','.rasx','.xy','.xye','.csv','.txt'):
        raise ValueError('空文件、格式不支持或超过 100 MB')
    workdir.mkdir(parents=True, exist_ok=True)
    notes, wavelengths = [], []
    result = dict(notes=notes, wavelength_A=wavelengths, is_counts=False, data_file=path,
                  step_deg=None, two_theta_range_deg=None)
    sigma = None
    if ext == '.rasx':
        with _archive(raw_bytes) as archive:
            _members(archive)
            x, y = _table(archive.read('Data0/Profile0.txt'), True)
            xml = 'Data0/MesurementConditions0.xml'
            if xml in archive.namelist():
                if archive.getinfo(xml).file_size > 4*1024**2:
                    raise ValueError('测量条件文件过大')
                text = archive.read(xml).decode('utf-8-sig')
                if '<!DOCTYPE' in text or '\0' in text:
                    raise ValueError('不支持的 XML')
                tags = {node.tag.split('}')[-1]: node.text for node in ElementTree.fromstring(text).iter()}
                for key in ('WavelengthKalpha1', 'WavelengthKalpha2'):
                    if tags.get(key) and float(tags[key]) > 0:
                        wavelengths.append(float(tags[key]))
                notes.append('仪器记录：' + ' · '.join(f'{key}={tags[key]}' for key in ('Start','Stop','Step','Speed') if key in tags))
    elif ext in ('.raw', '.fxye'):
        path.write_bytes(raw_bytes)
        if ext != '.raw' or not raw_bytes.startswith((b'FI\0\0', b'RINT2000')):
            notes.append('由 GSAS-II 读取，请手动填写扫描条件并核对权重。')
            return result
        x, y = _rigaku(raw_bytes)
    else:
        x, y, *extra = _table(raw_bytes)
        if extra:
            sigma = extra[0]
            if not np.all(np.isfinite(sigma) & (sigma > 0)):
                raise ValueError('标准差必须为有限正数')
        elif dwell_time_s and dwell_time_s > 0:
            y = y * dwell_time_s
            result['is_counts'] = True
            notes.append(f'CPS × {dwell_time_s} s 转换为计数')
        elif not np.allclose(y, np.round(y)):
            notes.append('疑似 CPS，GOF 权重仅为近似；请提供单步停留时间或 RASX 原始计数。')
    if not np.isfinite(x).all() or not np.isfinite(y).all() or not np.all(np.diff(x) > 0):
        raise ValueError('需要有限数值及严格递增的 2θ')
    if ext in ('.rasx', '.raw'):
        if np.any(y != np.round(y)):
            raise ValueError('不是整数光子计数，请核对单位')
        result['is_counts'] = True
    if result['is_counts']:
        if np.any(y < 0):
            raise ValueError('光子计数不能为负')
        sigma = np.sqrt(np.maximum(y.astype(float), 1))
        path = path.with_name(path.stem + '_counts.xye')
    else:
        path = path.with_suffix('.xy' if sigma is None else '.xye')
    np.savetxt(path, np.column_stack((x,y) if sigma is None else (x,y,sigma)), fmt='%.15g')
    result.update(data_file=path, step_deg=float(np.median(np.diff(x))), two_theta_range_deg=[float(x[0]),float(x[-1])])
    return result
