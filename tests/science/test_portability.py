from pathlib import Path
from unittest.mock import MagicMock
import sys
import numpy as np
import pytest

from hdw_science.xrd import gsas
from hdw_science.resources import temporary, resource
from controllers import xrd_controller as xrd


@pytest.mark.parametrize("profile", [False, True])
def test_zero_is_not_profile_calibration(tmp_path, monkeypatch, profile):
    path = tmp_path/"std.xy"
    path.write_text("10 100\n11 120\n")
    def run(job):
        job["output"].write_text("synthetic")
        return {"steps": [dict(step=k, accepted=ok, Rwp=5.0) for k,ok in
                [("scale+background",True), ("zero",True), ("U,V,W",profile),
                 ("X,Y",False), ("SH/L",False)]]}
    monkeypatch.setattr(xrd,"run",run)
    args = path,tmp_path,"cal","Si","",{}
    if profile:
        assert xrd.calibrate(*args).is_file()
    else:
        with pytest.raises(RuntimeError, match="核心步骤"):
            xrd.calibrate(*args)
        assert not (tmp_path/"cal").exists()


def test_missing_backend_dialog(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM","offscreen")
    from PySide6.QtWidgets import QApplication, QMessageBox
    from PySide6.QtCore import QTimer
    from science_ui.backend_dialog import missing, setup_gsas_url
    from app_update import RELEASES, VERSION
    assert setup_gsas_url() == f"{RELEASES}/download/v{VERSION}/setup_gsas.py"
    app = QApplication.instance() or QApplication([])
    shown = []
    def inspect():
        box = app.activeModalWidget()
        shown.append((box.informativeText(), box.detailedText(), [b.text() for b in box.buttons()]))
        box.reject()
    QTimer.singleShot(50,inspect)
    missing(None,"GSAS-II not found")
    instructions, detail, buttons = shown[0]
    assert "py -3.12 setup_gsas.py" in instructions and "全局配置" in instructions
    assert detail == "GSAS-II not found" and "下载安装脚本" in buttons


def test_frozen_python_avoids_store_alias(monkeypatch,tmp_path):
    from hdw_science.xrd import backend_runner
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "empty_home"))
    monkeypatch.setattr(sys,"frozen",True,raising=False)
    monkeypatch.setattr(sys,"platform","win32")
    paths = {"python":str(tmp_path/"python.exe"),"python3":str(tmp_path/"WindowsApps"/"python3.exe")}
    monkeypatch.setattr(backend_runner.shutil,"which", paths.get)
    assert backend_runner.default_python()==paths["python"]
    del paths["python"]
    assert backend_runner.default_python() is None


def test_default_python_prefers_managed_hdw_gsas(monkeypatch, tmp_path):
    from hdw_science.xrd import backend_runner
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    sub = "Scripts/python.exe" if sys.platform == "win32" else "bin/python"
    managed = tmp_path / ".hdw-gsas" / "env" / sub
    managed.parent.mkdir(parents=True)
    managed.write_text("", encoding="utf-8")
    assert backend_runner.default_python() == str(managed)


def test_gsas_load_discovers_sibling_directory(monkeypatch, tmp_path):
    monkeypatch.delitem(sys.modules, "GSASII.GSASIIscriptable", raising=False)
    monkeypatch.delenv("GSASII_PATH", raising=False)
    monkeypatch.setattr(sys, "path", sys.path.copy())
    fake_py = tmp_path / "env" / "Scripts" / "python.exe"
    fake_py.parent.mkdir(parents=True)
    fake_py.write_text("", encoding="utf-8")
    gsas_dir = tmp_path / "GSAS-II" / "GSASII"
    gsas_dir.mkdir(parents=True)
    (gsas_dir / "GSASIIscriptable.py").touch()
    monkeypatch.setattr(sys, "executable", str(fake_py))

    calls = []
    def fake_import(name):
        calls.append(sys.path[0])
        if sys.path[0] == str(tmp_path / "GSAS-II"):
            return MagicMock()
        raise ImportError(name)

    monkeypatch.setattr(gsas, "import_module", fake_import)
    gsas.load()
    assert str(tmp_path / "GSAS-II") in calls


def test_xrd_controller_calibrate_accepts_optional_tail_rollback(monkeypatch, tmp_path):
    pat = tmp_path / "std.xy"
    x = np.linspace(20.0, 90.0, 351)
    np.savetxt(pat, np.c_[x, 100.0 + np.ones_like(x)])

    def fake_run_ok(req, **kw):
        Path(req["output"]).write_text("Type:PXC\nLam1:1.540593\nLam2:1.544414\n", encoding="utf-8")
        return {
            "steps": [
                {"step": "scale+background", "accepted": True, "Rwp": 9.0, "GOF": 1.3},
                {"step": "zero", "accepted": True, "Rwp": 8.0, "GOF": 1.2},
                {"step": "U,V,W", "accepted": True, "Rwp": 7.1, "GOF": 1.05},
                {"step": "X,Y", "accepted": True, "Rwp": 7.0, "GOF": 1.02},
                {"step": "SH/L", "accepted": False, "Rwp": 7.01, "GOF": 1.03, "error": "Rwp 恶化"},
            ]
        }

    monkeypatch.setattr(xrd, "run", fake_run_ok)
    dest = xrd.calibrate(pat, tmp_path, "lab6_cal", "LaB6", "", {})
    assert dest.is_file()

    def fake_run_fail(req, **kw):
        return {
            "steps": [
                {"step": "scale+background", "accepted": True, "Rwp": 9.0, "GOF": 1.3},
                {"step": "zero", "accepted": False, "Rwp": 9.5, "GOF": 1.4, "error": "Rwp 恶化"},
                {"step": "U,V,W", "accepted": False, "Rwp": 9.6, "GOF": 1.4, "error": "Rwp 恶化"},
                {"step": "X,Y", "accepted": False, "Rwp": 9.7, "GOF": 1.5, "error": "Rwp 恶化"},
                {"step": "SH/L", "accepted": False, "Rwp": 9.8, "GOF": 1.5, "error": "Rwp 恶化"},
            ]
        }

    monkeypatch.setattr(xrd, "run", fake_run_fail)
    with pytest.raises(RuntimeError, match="核心步骤未收敛"):
        xrd.calibrate(pat, tmp_path, "lab6_fail", "LaB6", "", {})
    assert not (tmp_path / "lab6_fail").exists()


def test_xrd_controller_pref_ori_and_refine_range_passthrough(tmp_path):
    x = np.linspace(20.0, 90.0, 351)
    p = tmp_path / "input.xy"
    np.savetxt(p, np.c_[x, 100.0 + x])
    msg = xrd.refine(
        p, tmp_path, "demo_po",
        dict(
            target="Cu", wavelengths=[1.540593, 1.544414], range=[20, 90], step=0.2,
            instrument="", standard="", phases={"Mg": None}, pref_ori={"Mg": [0, 0, 1]},
            refine_range=[25.0, 80.0], background_terms=8, mode="auto", uiso=False,
        ),
        {}, check_only=True,
    )
    assert "预检通过" in msg

    with pytest.raises(ValueError, match="超出数据范围"):
        xrd.refine(
            p, tmp_path, "demo_bad_rng",
            dict(
                target="Cu", wavelengths=[1.540593, 1.544414], range=[20, 90], step=0.2,
                instrument="", standard="", phases={"Mg": None}, refine_range=[10.0, 80.0],
                mode="auto", uiso=False,
            ),
            {}, check_only=True,
        )


def test_origin_export_nan_safe_residual_and_bragg(tmp_path, monkeypatch):
    import pandas as pd
    from hdw_science.models import Result
    from science_export import origin as science_origin

    created_pages = []
    written_data = []

    class FakeCol:
        Type = 0

    class FakeCols:
        def Item(self, idx):
            return FakeCol()

    class FakeSheet:
        Cols = 0
        Columns = FakeCols()
        def SetData(self, rows, r0, c0):
            written_data.append(rows)
            return True

    class FakeDataRange:
        def Add(self, *args):
            pass

    class FakeDataPlots:
        def Add(self, *args):
            pass

    class FakeLayer:
        DataPlots = FakeDataPlots()
        def Execute(self, cmd):
            pass

    class FakeApp:
        def CreatePage(self, ptype, name, *rest):
            created_pages.append((ptype, name))
            return name
        def FindWorksheet(self, name):
            return FakeSheet()
        def FindGraphLayer(self, name):
            return FakeLayer()
        def NewDataRange(self):
            return FakeDataRange()
        def Execute(self, cmd):
            pass
        def Save(self, path):
            Path(path).write_bytes(b"OPJU")

    class FakePlotter:
        available = True
        error_msg = ""
        _app = FakeApp()
        def _start_fresh_origin_project(self):
            pass
        def _apply_activation_point_style(self, *a):
            pass
        def _apply_activation_fit_style(self, *a):
            pass
        def _apply_legend_labels(self, *a):
            pass
        def close(self):
            pass

    monkeypatch.setattr(science_origin, "OriginPlotter", FakePlotter)
    (tmp_path / "demo_reflections.csv").write_text("phase,two_theta_deg\nMg,36.6\n", encoding="utf-8")
    frame = pd.DataFrame({
        "two_theta_deg": [20.0, 21.0],
        "yobs": [100.0, 110.0],
        "ycalc": [np.nan, 108.0],
        "background": [np.nan, 50.0],
        "obs_minus_calc": [np.nan, 2.0],
    })
    res = Result("xrd", tmp_path, {"sample_id": "demo"}, {"XRD": frame})
    out = science_origin.write(res, tmp_path / "demo.opju")
    assert out.is_file()
    # NaN entries must be converted to None for COM SetData safety.
    assert written_data[0][0][2] is None
    page_names = [name for _, name in created_pages]
    assert "XRD" in page_names and "XRDFig" in page_names and "XRDRes" in page_names and "Bragg" in page_names


def test_spectrum_view_reopen_root_and_status_label_ownership(monkeypatch, tmp_path):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    import pandas as pd
    from hdw_science.models import Result
    from qt_workbench import MainWindow, QApplication, XPS, XRD

    app = QApplication.instance() or QApplication([])
    w = MainWindow()
    try:
        orig_parent = w.status_label.parent()
        w.category_combo.setCurrentText(XPS)
        assert w.status_label.parent() is orig_parent
        sample_dir = tmp_path / "old_sample"
        sample_dir.mkdir()
        res = Result(
            "xps",
            sample_dir,
            {
                "sample_id": "old_sample",
                "charge_calibration": {"shift_eV": 0.0},
                "regions": {},
            },
            {"Survey": pd.DataFrame({"BE_eV": [100.0, 200.0], "cps": [10.0, 20.0]})},
        )
        w.science.opened(res)
        assert Path(w.science.root.text()) == tmp_path
        w.category_combo.setCurrentText(XRD)
        app.processEvents()
        assert w.status_label.parent() is orig_parent
        w.category_combo.setCurrentText("吸氢")
        app.processEvents()
        assert w.status_label.parent() is orig_parent
    finally:
        w.close()
        w.deleteLater()
        app.processEvents()


def test_portable_resources(tmp_path,monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MGXRD_TMPDIR",str(tmp_path/"中文"))
    with temporary() as directory:
        assert Path(directory).parent == tmp_path/"中文"
        files = xrd.builtins()
        assert len(files) == 11
        assert all("_cod_database_code" in resource("phases","cif",name).read_text(encoding="utf8")
                   for name in files.values())
    assert not Path(directory).exists()


def test_no_backend(tmp_path,monkeypatch):
    monkeypatch.delitem(sys.modules,"GSASII.GSASIIscriptable",raising=False)
    monkeypatch.delenv("GSASII_PATH",raising=False)
    def missing(key):
        raise ImportError(key)
    monkeypatch.setattr(gsas,"import_module",missing)
    with pytest.raises(gsas.BackendUnavailable):
        gsas.load()
    x = np.linspace(20,30,501)
    p = tmp_path/"input.XY"
    np.savetxt(p,np.c_[x,100+x])
    path,info,raw = xrd.scan(p)
    assert len(raw.curves["XRD"]) == 501
    msg = xrd.refine(path,tmp_path,"demo",dict(target="Cu",wavelengths=[1.540593,1.544414],
                     range=[20,30],step=.02,instrument="",standard="",phases={"Mg":None},
                     mode="auto",uiso=False),{},True)
    assert "跳过" in msg


def test_env_precedence(tmp_path,monkeypatch):
    monkeypatch.delitem(sys.modules,"GSASII.GSASIIscriptable",raising=False)
    monkeypatch.setattr(sys,"path",sys.path.copy())
    package = tmp_path/"GSASII"
    package.mkdir()
    (package/"GSASIIscriptable.py").touch()
    monkeypatch.setenv("GSASII_PATH",str(package))
    monkeypatch.setattr(gsas,"import_module",MagicMock())
    gsas.load(configured="unused")
    assert sys.path[0]==str(tmp_path)


def test_xrd_result_no_backend(tmp_path):
    import json
    from science_export.pipeline import read_result
    from science_export.excel import write
    from hdw_science.plotting import figure
    src = tmp_path/"test_result.json"
    src.write_text(json.dumps(dict(sample_id="test",status="ok",fit={"GOF":1},stages=[],
                                  phases={"Mg":{"space_group":"P","a":{"value":3,"kind":"fixed"}}})))
    (tmp_path/"test_curves.csv").write_text("two_theta_deg,yobs,ycalc,background,obs_minus_calc\n20,2,1,0,1\n21,4,5,0,-1")
    (tmp_path/"test_reflections.csv").write_text("phase,two_theta_deg\nMg,20.5")
    result = read_result(src)
    assert len(figure(result,"XRD").axes)==2
    assert write(result,tmp_path/"test.xlsx").is_file()
