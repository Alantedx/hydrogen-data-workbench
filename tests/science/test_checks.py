"""Fast tests: no GSAS-II refinement involved."""
from pathlib import Path

import numpy as np
import pytest
import yaml

from hdw_science.xrd.checks import CheckReport, check_data_axis, preflight
from hdw_science.xrd.config import ConfigError, load_sample
from hdw_science.xrd.phaselib import PhaseCheckError, check_cif, load_library, normalize_hm, read_cif_spacegroup
from .simulate import CIFS, INSTPRM

LIB = load_library()


def write_record(tmp: Path, **over) -> Path:
    data = tmp / "d.xy"
    x = np.arange(20, 90.0001, 0.02)
    np.savetxt(data, np.column_stack([x, np.ones_like(x)]))
    rec = {
        "sample_id": "T1",
        "data_file": str(data),
        "instprm": str(INSTPRM),
        "conditions": {"target": "Cu", "wavelength_A": [1.540593, 1.544414],
                       "two_theta_range_deg": [20, 90], "step_deg": 0.02,
                       "instrument_standard": "LaB6"},
        "phases": [{"name": "Mg", "cif": str(CIFS["Mg"])},
                   {"name": "MgH2_beta", "cif": str(CIFS["MgH2_beta"])}],
    }
    for k, v in over.items():
        if k == "conditions":
            rec["conditions"].update(v)
        else:
            rec[k] = v
    p = tmp / "rec.yaml"
    p.write_text(yaml.safe_dump(rec, allow_unicode=True), encoding="utf-8")
    return p


def test_normalize_hm():
    assert normalize_hm("P 42/m n m") == normalize_hm("P4_2/mnm")
    assert normalize_hm("'P 63/m m c:1'") == "p63/mmc"


def test_cif_spacegroup_and_check():
    assert read_cif_spacegroup(CIFS["Mg"]) == (194, "P 63/m m c")
    assert check_cif(LIB["Mg"], CIFS["Mg"]) == []
    with pytest.raises(PhaseCheckError):
        check_cif(LIB["MgH2_beta"], CIFS["Mg"])     # wrong file for phase


def test_valid_record_passes(tmp_path):
    cfg = load_sample(write_record(tmp_path))
    rep = preflight(cfg, LIB)
    assert rep.ok, rep.errors
    assert rep.size_strain_enabled


def test_wavelength_mismatch_detected(tmp_path):
    cfg = load_sample(write_record(tmp_path, conditions={"wavelength_A": [1.5406, 1.7890]}))
    rep = preflight(cfg, LIB)
    assert any("波长不符" in e for e in rep.errors)


def test_wavelength_in_nm_rejected(tmp_path):
    # 0.154 nm typed where Å expected is still "positive" -> must be caught by mismatch
    cfg = load_sample(write_record(tmp_path, conditions={"wavelength_A": [0.15406, 0.15444]}))
    assert not preflight(cfg, LIB).ok


def test_missing_standard_disables_size_strain(tmp_path):
    cfg = load_sample(write_record(tmp_path, conditions={"instrument_standard": None}))
    rep = preflight(cfg, LIB)
    assert rep.ok and not rep.size_strain_enabled


def test_size_strain_on_without_standard_is_error(tmp_path):
    cfg = load_sample(write_record(tmp_path, conditions={"instrument_standard": None},
                                   strategy={"size_strain": "on"}))
    assert not preflight(cfg, LIB).ok


def test_unknown_phase_key(tmp_path):
    cfg = load_sample(write_record(tmp_path, phases=[{"name": "X", "library_key": "Unobtainium",
                                                      "cif": str(CIFS["Mg"])}]))
    assert any("未在物相库登记" in e for e in preflight(cfg, LIB).errors)


def test_missing_required_field(tmp_path):
    p = write_record(tmp_path)
    d = yaml.safe_load(p.read_text(encoding="utf-8"))
    del d["conditions"]["step_deg"]
    p.write_text(yaml.safe_dump(d), encoding="utf-8")
    with pytest.raises(ConfigError):
        load_sample(p)


def test_step_mismatch_detected(tmp_path):
    cfg = load_sample(write_record(tmp_path, conditions={"step_deg": 0.01}))
    rep = CheckReport()
    check_data_axis(cfg, np.arange(20, 90.0001, 0.02), rep)
    assert any("步长不符" in e for e in rep.errors)
