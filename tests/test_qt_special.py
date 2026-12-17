import pytest
from openpyxl import load_workbook
from tests.test_qt_jobs import window, run_job
from tests.test_activation_energy import _make_workbook
from tests.test_cycle_performance import _write_txt
from tests.test_pct_vanthoff import _make_pct_folder
import qt_special
import special_export as jobs


@pytest.mark.parametrize("category", [jobs.ACT, jobs.ISO, jobs.KISS, jobs.CYCLE, jobs.PCT])
def test_special_roundtrip(window, tmp_path, monkeypatch, category):
    window.threshold_spin.setValue(2)
    path = tmp_path / "source.xlsx"
    _make_workbook(path)
    original = path.read_bytes()
    paths = [str(path)]
    if category == jobs.KISS:
        paths = [str(tmp_path / f"{i}.txt") for i in range(3)]
        for p in paths:
            _write_txt(jobs.Path(p))
    if category == jobs.CYCLE:
        _write_txt(tmp_path / "f-1.txt", 12)
        _write_txt(tmp_path / "x1.txt", 12)
        paths = [str(tmp_path)]
    if category == jobs.PCT:
        paths = [str(_make_pct_folder(tmp_path))]
    if category in (jobs.ACT, jobs.ISO):
        monkeypatch.setattr(qt_special, "parameters", lambda *args: [(100,), (125,)])
    if category == jobs.KISS:
        monkeypatch.setattr(qt_special, "parameters", lambda *args: [(5,300),(10,320),(20,340)])
    if category == jobs.CYCLE:
        monkeypatch.setattr(qt_special, "collect", lambda parent, items, mass: {
            k:(.1 if cat=="放氢" else 50, mass) for k,_,cat,_ in items})
    if category == jobs.PCT:
        monkeypatch.setattr(qt_special, "parameters", lambda *args: args[-1])
    run_job(window, lambda: qt_special.start(window, category, paths))
    assert window.btn_excel.isEnabled(), window.status_label.text()
    window.outdir_label.setText(str(tmp_path))
    window.name_edit.setText("source")
    if category in (jobs.ACT, jobs.ISO):
        window._on_export_excel()
        assert "禁止覆盖" in window.status_label.text()
    assert original == path.read_bytes()
    window.name_edit.setText("report")
    run_job(window, window._on_export_excel)
    result = tmp_path / "report.xlsx"
    assert result.is_file(), window.status_label.text()
    book = load_workbook(result)
    assert book.active.max_row > 1
    if category == jobs.CYCLE:
        assert len(book.sheetnames) == 3
    book.close()
    assert original == path.read_bytes()
    window.category_combo.setCurrentText("吸氢")
    assert not window.btn_excel.isEnabled()
