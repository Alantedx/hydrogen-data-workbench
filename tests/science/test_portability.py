from pathlib import Path
from unittest.mock import MagicMock
import sys
import numpy as np
import pytest

from hdw_science.xrd import gsas
from hdw_science.resources import temporary, resource
from controllers import xrd_controller as xrd


def test_missing_backend_dialog(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM","offscreen")
    from PySide6.QtWidgets import QApplication, QMessageBox
    from PySide6.QtCore import QTimer
    from science_ui.backend_dialog import missing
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
    monkeypatch.setattr(sys,"frozen",True,raising=False)
    monkeypatch.setattr(sys,"platform","win32")
    paths = {"python":str(tmp_path/"python.exe"),"python3":str(tmp_path/"WindowsApps"/"python3.exe")}
    monkeypatch.setattr(backend_runner.shutil,"which", paths.get)
    assert backend_runner.default_python()==paths["python"]
    del paths["python"]
    assert backend_runner.default_python() is None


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
