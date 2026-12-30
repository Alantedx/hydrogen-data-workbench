import numpy as np
from openpyxl import load_workbook
from controllers.xps_controller import fit, scan
from hdw_science.xps.lineshapes import area_pseudo_voigt
from science_export.pipeline import read_result
from science_export.excel import write
from hdw_science.plotting import figure


def test_xps_roundtrip(tmp_path):
    for key, x, center in [("Mg2p", np.linspace(45,56,233), 50.8),
                            ("C1s", np.linspace(279,296,341),284.8)]:
        y = 100 + area_pseudo_voigt(x,center,1.4,4000)
        np.savetxt(tmp_path/(key+".CSV"),np.column_stack((x,y)))
    r = fit(scan([tmp_path]),tmp_path,"sample",charge="none")
    other = read_result(r.folder/"sample_xps_result.json")
    for key, frame in r.curves.items():
        np.testing.assert_allclose(frame,other.curves[key])
        assert figure(other,key).axes[0].xaxis_inverted()
    dest = write(other,tmp_path/"out.xlsx")
    wb = load_workbook(dest, read_only=True)
    assert set(wb.sheetnames) >= {"Mg2p","C1s","模型比较","分峰参数"}
    wb.close()


def test_switch(monkeypatch, tmp_path):
    monkeypatch.setenv("QT_QPA_PLATFORM","offscreen")
    from qt_workbench import MainWindow, QApplication, XPS
    monkeypatch.setattr(MainWindow, "_history_root", lambda self: tmp_path / "history")
    app = QApplication.instance() or QApplication([])
    w = MainWindow()
    try:
        w.category_combo.setCurrentText(XPS)
        assert w.science and w.mass_edit.isHidden()
        w.category_combo.setCurrentText("吸氢")
        app.processEvents()
        assert not w.science and not w.mass_edit.isHidden()
    finally:
        w.close()
