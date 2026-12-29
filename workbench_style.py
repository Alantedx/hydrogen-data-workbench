"""Shared Qt palette and local Lucide assets."""
from pathlib import Path
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPixmap, QPainter
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QLabel, QPushButton

ASSETS = Path(__file__).parent / "assets" / "hydrogen"
ICONS = {
    "检查更新": "download",
    "工作区": "folder-open", "全局配置": "settings-2", "环境检测": "activity",
    "选择TXT": "file-text", "多TXT": "files", "循环文件夹": "folder-sync",
    "PCT文件夹": "folders", "Excel表格": "sheet", "输出目录": "folder",
    "导出 Excel": "file-spreadsheet", "导出 Origin": "chart-spline",
    "导出 PCT 数据": "download", "重命名": "pencil", "删除": "trash-2",
    "实验数据树": "network", "输入文件": "database", "分析参数": "sliders-horizontal",
    "数据预览": "table-2", "输出": "download", "结果区": "chart-no-axes-combined",
}


def icon(name, color):
    data = (ASSETS / (name + ".svg")).read_text(encoding="utf-8")
    renderer = QSvgRenderer(data.replace("currentColor", color).encode())
    pix = QPixmap(48, 48)
    pix.fill(Qt.transparent)
    painter = QPainter(pix)
    renderer.render(painter)
    painter.end()
    result = QIcon(pix)
    if color == "#ffffff":
        result.addPixmap(icon(name, "#778b94").pixmap(32, 32), QIcon.Disabled)
    return result


def apply_style(window, dark):
    bg, panel, ink, muted, line, soft, accent, tint = (
        ("#161b20", "#20282e", "#edf4f5", "#acbbc3", "#38454e", "#28333c", "#64dcca", "#164740")
        if dark else
        ("#eff3f5", "#ffffff", "#162e39", "#586d79", "#d9e2e6", "#f5f8fa", "#00796d", "#e3f6f1")
    )
    arrow = (ASSETS / "chevron-down.svg").as_posix()
    window.setStyleSheet(f"""
    QWidget {{font-family:'Microsoft YaHei UI'; font-size:13px; color:{ink};}}
    QMainWindow, #Root, QScrollArea, QScrollArea > QWidget > QWidget {{background:{bg};}}
    QDialog, QDialog QTabWidget::pane, QDialog QStackedWidget > QWidget {{
        background-color:{panel};color:{ink};}}
    QDialog QTabWidget::pane {{border:1px solid {line};}}
    QDialog QTabBar::tab {{background:{soft};color:{muted};padding:8px 14px;}}
    QDialog QTabBar::tab:selected {{background:{tint};color:{accent};}}
    QDialog QPlainTextEdit, QDialog QTextEdit {{
        background:{panel};color:{ink};border:1px solid {line};
        selection-background-color:{tint};selection-color:{accent};}}
    #TopBar {{background:{panel}; border-bottom:1px solid {line};}}
    #Title {{font-size:17px;font-weight:700;padding-right:18px;}}
    QFrame#Card {{background:{panel};border:1px solid {line};border-radius:8px;}}
    QLabel {{background:transparent;}}
    #CardTitle {{font-size:15px;font-weight:600;}}
    #Muted, #Status {{color:{muted};font-size:12px;}}
    #Chip {{background:{tint};color:{accent};border-radius:6px;padding:0 10px;}}
    #Metric, #PreviewBox {{background:{soft};border-radius:6px;color:{muted};}}
    QTableCornerButton::section {{background:{soft};border:none;}}
    QTableView::indicator:unchecked, QCheckBox::indicator:unchecked {{
        background:{panel};border:1px solid {muted};width:14px;height:14px;border-radius:3px;}}
    QTableView::indicator:checked, QCheckBox::indicator:checked {{
        background:{accent};border:1px solid {accent};width:14px;height:14px;border-radius:3px;}}
    QPushButton, QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
        background:{panel};border:1px solid {line};border-radius:5px;
        min-height:30px;padding:0 8px;}}
    QPushButton#SmallGhostBtn {{padding:0 2px;font-size:12px;}}
    QPushButton[source="true"] {{padding:0 5px;font-size:12px;}}
    QPushButton#NavBtn, #TabInactive {{border:none;background:transparent;color:{muted};}}
    QPushButton#TabActive {{background:{tint};border:none;color:{accent};font-weight:600;}}
    QPushButton:hover, QPushButton#NavBtn:hover, QPushButton#TabInactive:hover {{
        background:{tint};color:{accent};border-color:{accent};}}
    QPushButton#PrimaryBtn {{background:#00796d;color:white;border-color:#00796d;font-weight:600;}}
    QPushButton#PrimaryBtn:hover {{background:#006459;}}
    QPushButton:disabled, QPushButton#PrimaryBtn:disabled {{background:{soft};color:{muted};border-color:{line};}}
    QLineEdit:focus,QComboBox:focus,QSpinBox:focus {{border-color:{accent};}}
    QComboBox::drop-down {{border:none;width:22px;}}
    QComboBox::down-arrow {{image:url("{arrow}");width:14px;height:14px;}}
    QSpinBox::up-button,QSpinBox::down-button {{width:21px;background:{soft};border:none;}}
    QSpinBox::up-arrow {{image:url("{arrow.replace('down','up')}");width:12px;height:12px;}}
    QSpinBox::down-arrow {{image:url("{arrow}");width:12px;height:12px;}}
    QAbstractItemView {{background:{panel};alternate-background-color:{soft};border:1px solid {line};
        border-radius:5px;selection-background-color:{tint};selection-color:{accent};outline:0;}}
    QTreeWidget {{border:none;}}
    QTreeWidget::item {{height:32px;}}
    QHeaderView::section {{background:{soft};color:{muted};padding:8px;border:none;font-weight:600;}}
    QMenu {{background-color:{panel};color:{ink};border:1px solid {line};padding:4px;}}
    QMenu::item {{background-color:{panel};color:{ink};padding:7px 20px;border-radius:4px;}}
    QMenu::item:selected {{background-color:{tint};color:{accent};}}
    QMenu::item:disabled {{background-color:{panel};color:{muted};}}
    QMenu::separator {{height:1px;background:{line};margin:4px 8px;}}
    QToolTip {{background:{panel};color:{ink};border:1px solid {line};}}
    """)
    for button in window.findChildren(QPushButton):
        name = ICONS.get(button.text())
        if button is window.theme_btn:
            name = "sun" if dark else "moon"
            button.setToolTip("切换浅色" if dark else "切换深色")
        if name:
            button.setIcon(icon(name, "#ffffff" if button.objectName() == "PrimaryBtn" else accent))
            button.setIconSize(QSize(16, 16))
    for label in window.findChildren(QLabel, "SectionIcon"):
        label.setPixmap(icon(label.property("symbol"), accent).pixmap(18, 18))
    window.search_action.setIcon(icon("search", muted))
    for value in window.metric_labels.values():
        value.setStyleSheet(f"font-size:21px;font-weight:600;color:{accent};")


def heading(text):
    from PySide6.QtWidgets import QWidget, QHBoxLayout
    row = QWidget()
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    symbol = QLabel()
    symbol.setObjectName("SectionIcon")
    symbol.setProperty("symbol", ICONS.get(text, "flask-conical"))
    layout.addWidget(symbol)
    title = QLabel(text)
    title.setObjectName("CardTitle")
    layout.addWidget(title, 1)
    row.setFixedHeight(23)
    return row
