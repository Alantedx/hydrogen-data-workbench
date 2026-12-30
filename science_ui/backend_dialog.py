from PySide6.QtCore import QSettings, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QWidget, QFormLayout, QPushButton, QLineEdit, QFileDialog, QMessageBox
from app_update import RELEASES, VERSION


def setup_gsas_url() -> str:
    return f"{RELEASES}/download/v{VERSION}/setup_gsas.py"


def options():
    settings = QSettings("HydrogenWorkbench","Science")
    return dict(python=settings.value("python",""), configured=settings.value("gsas",""))


def guide():
    QDesktopServices.openUrl(QUrl("https://gsas-ii.readthedocs.io/en/latest/packages.html"))


def missing(parent, text):
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Information)
    box.setWindowTitle("安装或配置 GSAS-II")
    box.setText("未检测到可用的 GSAS-II。精修和仪器标定需要它，其他分析仍可使用。")
    box.setInformativeText(
        "已有安装：在「全局配置 → XRD 后端」选择对应的 Python 和 GSAS-II 目录，检测后保存。\n\n"
        "Windows 新安装：\n"
        "1. 安装 64 位 Python 3.12 和 Git for Windows。\n"
        "2. 下载 setup_gsas.py，在下载目录打开终端，运行：\n"
        "py -3.12 setup_gsas.py\n"
        "3. 将脚本末尾的 Python 与 GSASII_PATH 分别填入上述设置。")
    box.setDetailedText(text)
    download = box.addButton("下载安装脚本", QMessageBox.ActionRole)
    official = box.addButton("官方指南", QMessageBox.ActionRole)
    box.addButton("关闭", QMessageBox.RejectRole)
    box.exec()
    if box.clickedButton() is download:
        QDesktopServices.openUrl(QUrl(setup_gsas_url()))
    elif box.clickedButton() is official:
        guide()


def settings_page(parent):
    from hdw_science.xrd.backend_runner import run
    page = QWidget()
    form = QFormLayout(page)
    data = options()
    py = QLineEdit(data["python"])
    path = QLineEdit(data["configured"])
    def choose(field,folder):
        value = QFileDialog.getExistingDirectory(page) if folder else QFileDialog.getOpenFileName(page)[0]
        if value:
            field.setText(value)
    def save():
        settings = QSettings("HydrogenWorkbench","Science")
        settings.setValue("python",py.text().strip())
        settings.setValue("gsas",path.text().strip())
        settings.sync()
        parent.accept()
    def probe():
        test.setEnabled(False)
        def done(value):
            from shiboken6 import isValid
            if not isValid(test):
                return
            test.setEnabled(True)
            if getattr(value, "backend_missing", False):
                missing(page, str(value))
                return
            QMessageBox.information(page,"后端检测",str(value))
        args = dict(python=py.text().strip(),configured=path.text().strip())
        parent.parent()._run_in_background(lambda: run({"action":"probe"},timeout=45,**args),done,done)
    for title,field in [("选择 Python",py),("选择 GSAS-II",path)]:
        b = QPushButton(title)
        b.clicked.connect(lambda _,f=field: choose(f,f is path))
        form.addRow(b,field)
    test = QPushButton("检测后端")
    test.clicked.connect(probe)
    form.addRow(test)
    for title,fn in [("安装指引",guide),("保存后端设置",save)]:
        b = QPushButton(title)
        b.clicked.connect(fn)
        form.addRow(b)
    return page
