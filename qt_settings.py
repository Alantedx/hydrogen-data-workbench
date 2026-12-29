"""Configuration, diagnostics and workspace archives for the desktop window."""
from dataclasses import asdict
from pathlib import Path
import json
import math
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import QUrl
import sys
from PySide6.QtWidgets import (QDialog, QVBoxLayout, QFormLayout, QLineEdit, QPushButton,
    QMessageBox, QTabWidget, QWidget, QPlainTextEdit, QComboBox, QFileDialog, QLabel)
import config
import import_profiles as profiles
from origin_plotter import OriginPlotter
from worker import _LOG_FILE
from workspace import export_workspace_archive, import_workspace_archive


def folder():
    return config.device_config_path().parent / "profiles"


def refresh(combo):
    previous = combo.currentText()
    combo.clear()
    combo.addItem("默认")
    for path in profiles.list_profiles(folder()):
        combo.addItem(path.stem, str(path))
    combo.setCurrentText(previous)


def configure(parent):
    dialog = QDialog(parent)
    dialog.setWindowTitle("全局配置")
    dialog.resize(560, 500)
    layout = QVBoxLayout(dialog)
    tabs = QTabWidget()
    layout.addWidget(tabs)
    device = QWidget()
    tabs.addTab(device, "仪器参数")
    form = QFormLayout(device)
    config_data = config.load_device_config()
    entries = {}
    for key, title in (("device_name","设备名称"), ("reactor_pipe_volume_ml","反应器管路体积 (mL)"),
                       ("small_reservoir_volume_ml","小储气罐体积 (mL)"),
                       ("large_reservoir_volume_ml","大储气罐体积 (mL)"),
                       ("gas_constant_j_mol_k","气体常数 (J/mol/K)")):
        entries[key] = QLineEdit(str(config_data[key]))
        form.addRow(title, entries[key])

    def save_device():
        values = {k:v.text().strip() for k,v in entries.items()}
        try:
            if not values["device_name"] or any(not math.isfinite(float(v)) for k,v in values.items() if k!="device_name"):
                raise ValueError("请填写设备名和有效数值")
            config.save_device_config(values)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(dialog, "保存失败", str(exc))
            return
        parent._info("仪器参数已保存")
        dialog.accept()

    save = QPushButton("保存仪器参数")
    save.clicked.connect(save_device)
    form.addRow(save)
    page = QWidget()
    tabs.addTab(page, "TXT 导入格式")
    from science_ui.backend_dialog import settings_page
    tabs.addTab(settings_page(dialog), "XRD 后端")
    box = QVBoxLayout(page)
    choice = QComboBox()
    name = QLineEdit()
    name.setPlaceholderText("新格式文件名")
    editor = QPlainTextEdit()
    for widget in (choice, name, editor):
        box.addWidget(widget)

    def load():
        path = choice.currentData()
        name.setText(Path(path).stem if path else "")
        try:
            editor.setPlainText(Path(path).read_text(encoding="utf-8") if path else
                                json.dumps(asdict(profiles.default_profile()), indent=2, ensure_ascii=False))
        except OSError as exc:
            editor.clear()
            QMessageBox.warning(dialog, "读取失败", str(exc))

    def change(remove=False):
        stem = name.text().strip()
        path = folder() / (stem + ".json")
        try:
            if not stem or stem == "默认" or path.parent != folder() or ":" in stem or path.is_symlink():
                raise ValueError("格式文件名无效")
            if remove and str(path) != choice.currentData():
                raise ValueError("请选择已有格式")
            if path.exists() and QMessageBox.question(dialog, "确认", ("删除" if remove else "覆盖") + path.name + "？",
                                                     QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return
            if remove:
                path.unlink()
            else:
                profiles.save_profile(json.loads(editor.toPlainText()), path)
        except (OSError, RuntimeError, ValueError) as exc:
            QMessageBox.warning(dialog, "操作失败", str(exc))
            return
        refresh(parent.profile_combo)
        parent.profile_combo.setCurrentText(stem)
        parent._clear_data()
        dialog.accept()

    refresh(choice)
    choice.setItemText(0, "新建格式")
    choice.currentIndexChanged.connect(load)
    load()
    for title, remove in (("保存格式",False), ("删除所选格式",True)):
        button = QPushButton(title)
        button.clicked.connect(lambda checked=False, flag=remove: change(flag))
        box.addWidget(button)
    dialog.exec()
    dialog.deleteLater()


def diagnostics(parent):
    dialog = QDialog(parent)
    dialog.setWindowTitle("环境检测")
    layout = QVBoxLayout(dialog)
    result = QLabel()
    layout.addWidget(result)
    def check():
        try:
            origin = OriginPlotter(check_only=True)
            try:
                status = "已检测到安装" if origin.available else origin.error_msg
            finally:
                origin.close()
        except Exception as exc:
            status = str(exc)
        from science_ui.backend_dialog import options
        backend = options()["python"] or "自动探测（按需加载）"
        result.setText(f"Python {sys.version.split()[0]}\nOrigin  {status}\nXRD  {backend}\n"
                       f"设备配置  {config.device_config_path()}\n导入格式  {len(profiles.list_profiles(folder()))} 个\n"
                       f"工作区  {getattr(getattr(parent,'workspace',None),'name','未打开')}\n"
                       f"运行记录  {parent.runs_table.rowCount()} 条\n日志  {_LOG_FILE}")
    check()
    for title, fn in (("重新检测", check), ("查看日志", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(_LOG_FILE))))):
        button = QPushButton(title)
        button.clicked.connect(fn)
        layout.addWidget(button)
    dialog.exec()
    dialog.deleteLater()


def archive(parent, importing):
    try:
        if importing:
            path, _ = QFileDialog.getOpenFileName(parent, "导入工作区", "", "工作区 (*.hdw)")
            if not path:
                return
            target = QFileDialog.getExistingDirectory(parent, "选择空目录")
            if not target:
                return
            if any(Path(target).iterdir()):
                raise ValueError("为保护已有数据，请选择空目录")
            parent.workspace = import_workspace_archive(path, target)
            parent.chip.setText(parent.workspace.name)
            parent._refresh_tree()
            parent._load_runs()
            parent._info("已导入工作区")
        else:
            path, _ = QFileDialog.getSaveFileName(parent, "导出工作区", "", "工作区 (*.hdw)")
            if not path:
                return
            dest = Path(path).with_suffix(".hdw")
            if dest.exists() or dest.resolve().is_relative_to(parent.workspace.root.resolve()):
                raise ValueError("请在工作区之外使用新文件名")
            parent._info(f"已导出 {export_workspace_archive(parent.workspace, dest)}")
    except Exception as exc:
        QMessageBox.warning(parent, "归档操作失败", str(exc))
