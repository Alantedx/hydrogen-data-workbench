import os
from pathlib import Path
from threading import get_ident

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
from PySide6.QtCore import QEventLoop, QTimer
from PySide6.QtWidgets import QApplication
from qt_workbench import MainWindow


@pytest.fixture
def window(tmp_path, monkeypatch):
    monkeypatch.setattr(MainWindow, "_history_root", lambda self: tmp_path / "history")
    app = QApplication.instance() or QApplication([])
    view = MainWindow()
    yield view
    view.close()
    view.deleteLater()
    app.processEvents()


def test_workspace_parent_and_search(window, tmp_path, monkeypatch):
    from workspace import create_workspace
    window.workspace = create_workspace(tmp_path / "ws", "test")
    window.workspace.save_conditions({"systems": [{"name": x, "samples": []} for x in "AB"]})
    window._refresh_tree()
    window.tree.setCurrentItem(window.tree.topLevelItem(1))
    monkeypatch.setattr("qt_workbench.QInputDialog.getText", lambda *args: ("B1", True))
    window._add_tree_node("sample")
    systems = window.workspace.conditions()["systems"]
    assert not systems[0]["samples"]
    assert systems[1]["samples"][0]["name"] == "B1"
    window.search_edit.setText("B1")
    assert window.tree.topLevelItem(0).isHidden()
    assert not window.tree.topLevelItem(1).isHidden()


@pytest.mark.parametrize("dark,bg,fg", [
    (False, "#ffffff", "#162e39"),
    (True, "#20282e", "#edf4f5"),
])
def test_dialogs_open(window, dark, bg, fg):
    from PySide6.QtWidgets import QLabel
    if dark:
        window._toggle_theme()
    titles = []
    colors = []
    for fn in (window._on_global_config, window._on_env_check):
        attempts = {"n": 0}
        def close():
            dialog = QApplication.activeModalWidget()
            if dialog is None or not dialog.isVisible():
                attempts["n"] += 1
                if attempts["n"] < 25:
                    QTimer.singleShot(30, close)
                return
            dialog.ensurePolished()
            QApplication.processEvents()
            titles.append(dialog.windowTitle())
            label = dialog.findChild(QLabel)
            colors.append((dialog.grab().toImage().pixelColor(5, 5).name(),
                           label.palette().color(label.foregroundRole()).name()))
            dialog.reject()
        QTimer.singleShot(50, close)
        fn()
        QApplication.processEvents()
    assert titles == ["全局配置", "环境检测"]
    assert colors == [(bg, fg)] * 2


def test_workspace_menu_theme(window):
    from PySide6.QtWidgets import QMenu

    for panel, selected in [("#ffffff", "#e3f6f1"), ("#20282e", "#164740")]:
        menu = QMenu(window)
        first = menu.addAction("New")
        second = menu.addAction("Open")
        disabled = menu.addAction("Disabled")
        disabled.setEnabled(False)
        menu.adjustSize()
        menu.setActiveAction(second)
        image = menu.grab().toImage()
        for action, expected in [(first, panel), (second, selected), (disabled, panel)]:
            rect = menu.actionGeometry(action)
            point = rect.center()
            point.setX(rect.left() + 9)
            assert image.pixelColor(point * image.devicePixelRatio()).name() == expected
        window._toggle_theme()


def run_job(window, start):
    loop = QEventLoop()
    threads = []

    def finished(*args):
        threads.append(get_ident())
        loop.quit()

    window._job_finished.connect(finished)
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(loop.quit)
    timer.start(10000)
    start()
    loop.exec()
    window._job_finished.disconnect(finished)
    assert threads == [get_ident()]


def test_workbench_layout_and_icon(window):
    window.show()
    assert not window.windowIcon().isNull()
    for size in ((1100, 820), (1280, 960)):
        window.resize(*size)
        for _ in range(2):
            window._toggle_theme()
            QApplication.processEvents()
            for widget in (window.preview_table, window.btn_excel, window.btn_origin):
                assert widget.isVisible()
                assert window.rect().contains(widget.mapTo(window, widget.rect().bottomRight()))


@pytest.fixture
def zero_inputs(monkeypatch):
    monkeypatch.setattr(MainWindow, "_confirm_origin", lambda self: True)
    monkeypatch.setattr("qt_workbench.collect", lambda parent, items, mass: {
        key: (51 if cat == "吸氢" else .1, mass) for key, _, cat, _ in items
    })


@pytest.mark.parametrize("category", ["吸氢", "放氢", "TPD"])
def test_parse_export_and_failure(window, tmp_path, monkeypatch, zero_inputs, category):
    from unittest.mock import Mock
    from origin_plotter import OriginGraphResult
    from openpyxl import load_workbook

    window.category_combo.setCurrentText(category)
    project = tmp_path / "fake.opju"
    project.touch()
    plotter = Mock(available=True)
    plotter.create_graph.side_effect = lambda **kw: OriginGraphResult(
        project, fit_parameters=[("模型", "Boltzmann")],
        fitted_y_values=[0.] * len(kw["data"]))
    monkeypatch.setattr("analysis_export.OriginPlotter", lambda: plotter)
    source = Path(__file__).parent / "fixtures" / "sample_data.txt"
    window._file_paths = [str(source)]
    run_job(window, lambda: window._start_parse(window._file_paths))
    assert window.preview_table.rowCount() > 0, window.status_label.text()
    window.outdir_label.setText(str(tmp_path))
    window.name_edit.setText("check")
    run_job(window, window._on_export_excel)
    assert (tmp_path / "check.xlsx").is_file(), window.status_label.text()
    assert window.runs_table.rowCount() == 1
    plotter.create_graph.assert_called_once()
    kw = plotter.create_graph.call_args.kwargs
    assert kw["apply_boltzmann_fit"] and kw["show_legend"]
    assert kw["reverse_y_axis"] == (category != "吸氢")
    assert "wt%" in kw["y_cols"][0]
    assert kw["x_axis_to"] == (400 if category == "TPD" else 15)
    book = load_workbook(tmp_path / "check.xlsx")
    assert len(book.sheetnames) == 1
    assert any("拟合后" in str(c.value) for c in book.active[1])
    book.close()
    reopened = MainWindow()
    assert reopened.runs_table.rowCount() == 1
    assert "check.xlsx" in reopened.runs_table.item(0, 0).toolTip()
    reopened.close()
    assert window.btn_excel.isEnabled()
    run_job(window, lambda: window._start_parse([str(tmp_path / "missing.txt")]))
    assert "解析失败" in window.status_label.text()
    assert not window.blocks and not window.btn_origin.isEnabled()


def test_stale_parse_callbacks_are_ignored(window, monkeypatch):
    jobs = []
    monkeypatch.setattr(window, "_run_in_background", lambda *args: jobs.append(args))
    window._start_parse(["old"])
    window._start_parse(["new"])
    jobs[1][2](ValueError("new error"))
    jobs[0][1]([])
    jobs[0][2](ValueError("old error"))
    assert window.status_label.text().endswith("new error")


def test_origin_unavailable_keeps_excel_and_unlocks(window, monkeypatch, tmp_path, zero_inputs):
    from unittest.mock import Mock

    plotter = Mock(available=False, error_msg="offline")
    monkeypatch.setattr("analysis_export.OriginPlotter", lambda: plotter)
    source = Path(__file__).parent / "fixtures" / "sample_data.txt"
    window._file_paths = [str(source)]
    run_job(window, lambda: window._start_parse(window._file_paths))
    window.outdir_label.setText(str(tmp_path))
    window.name_edit.setText("partial")
    run_job(window, window._on_export_origin)
    assert (tmp_path / "partial.xlsx").is_file()
    assert "Excel 已保存" in window.status_label.text()
    assert "offline" in window.status_label.text()
    assert window.btn_excel.isEnabled() and window.btn_origin.isEnabled()
    assert window.runs_table.rowCount() == 0
    plotter.close.assert_called_once()
