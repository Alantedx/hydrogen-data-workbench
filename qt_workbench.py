"""PySide6 储氢数据工作台。"""

from __future__ import annotations

import json
import app_update
import qt_settings
import os
import qt_special
import special_export as jobs
import math
from analysis_export import Analysis, clip_blocks, _annotate_source_blocks
from qt_zero import collect
from origin_plotter import OriginPlotter
from export_guard import target_path, revision, staged_excel
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QSize, Signal, Slot, QStandardPaths
from run_storage import create_run, list_runs, update_run_status
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QStatusBar,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from config import (
    MIN_ROWS_THRESHOLD,
    PLOT_CATEGORIES,
    TIME_RANGE_OPTIONS,
    TPD_TEMPERATURE_OPTIONS,
    device_formula_params,
)
from data_filter import mark_auto_filter
from excel_writer import write_to_excel
from formula_engine import FormulaEngine
from parser import parse_txt

_PCT_CATEGORY = "PCT/Van't Hoff"


def _default_output_stem(file_paths: list[str]) -> str:
    if not file_paths:
        return "hydrogen_export"
    if len(file_paths) == 1:
        return Path(file_paths[0]).stem
    return f"{Path(file_paths[0]).stem}_multi"


class ClickableLabel(QLabel):
    """支持单击信号的 QLabel（用于 Origin 缩略图点击查看大图）。"""

    clicked = Signal()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

from PySide6.QtGui import QIcon, QDesktopServices
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QGridLayout
from workbench_style import ASSETS, apply_style, heading
from science_ui import XPS, XRD


def _make_card(title: str, content: QWidget) -> QFrame:
    """圆角卡片：标题行 + 内容。"""
    card = QFrame()
    card.setObjectName("Card")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(14, 12, 14, 12)
    layout.setSpacing(8)
    layout.addWidget(heading(title))
    layout.addWidget(content)
    return card


class MainWindow(QMainWindow):
    _job_finished = Signal(object, object)

    def __init__(self) -> None:
        super().__init__()
        self._job_finished.connect(self._deliver_job, Qt.ConnectionType.QueuedConnection)
        self._parse_id = 0
        self.setWindowTitle("储氢数据工作台")
        self.resize(1280, 960)
        self.setMinimumSize(1100, 820)
        self._dark = False
        self._file_paths: list[str] = []
        self.blocks = []
        self.status_label = QLabel("就绪")

        self._build_top_bar()
        self._build_body()
        self._build_status_bar()
        self.setWindowIcon(QIcon(str(ASSETS / "hydrogen.ico")))
        self.status_label.setObjectName("Status")
        self._refresh_tree()
        apply_style(self, self._dark)
        # 初始化时按当前工作流应用联动（currentTextChanged 只在用户切换时触发，
        # 默认 category 不是 PCT，需手动同步一次，否则平台压行会误显示）
        self._on_category_changed(self.category_combo.currentText())
        self._load_runs()

    # ------------------------------------------------------------------ 顶栏
    def _build_top_bar(self) -> None:
        bar = QWidget()
        bar.setObjectName("TopBar")
        bar.setFixedHeight(52)
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(16, 0, 16, 0)
        layout.setSpacing(6)

        logo = QLabel()
        logo.setPixmap(QIcon(str(ASSETS / "hydrogen.ico")).pixmap(32, 32))
        layout.addWidget(logo)
        title = QLabel("储氢数据工作台")
        title.setObjectName("Title")
        layout.addWidget(title)

        for text, slot in (
            ("工作区", self._on_workspace),
            ("全局配置", self._on_global_config),
            ("环境检测", self._on_env_check),
            ("检查更新", self._check_update),
        ):
            btn = QPushButton(text)
            btn.setObjectName("NavBtn")
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(slot)
            layout.addWidget(btn)

        layout.addStretch(1)

        self.chip = QLabel("当前体系: 未打开")
        self.chip.setObjectName("Chip")
        layout.addWidget(self.chip)

        self.chip.setFixedHeight(28)
        self.theme_btn = QPushButton()
        self.theme_btn.setObjectName("NavBtn")
        self.theme_btn.setCursor(Qt.PointingHandCursor)
        self.theme_btn.clicked.connect(self._toggle_theme)
        layout.addWidget(self.theme_btn)

        self.setMenuWidget(bar)

    # ------------------------------------------------------------------ 主体
    def _build_body(self) -> None:
        root = QWidget()
        root.setObjectName("Root")
        body = QHBoxLayout(root)
        body.setContentsMargins(12, 12, 12, 12)
        body.setSpacing(10)

        body.addWidget(self._build_left(), 0)
        body.addWidget(self._build_center(), 1)
        body.addWidget(self._build_right(), 0)
        self.setCentralWidget(root)

    def _build_left(self) -> QWidget:
        container = QWidget()
        container.setFixedWidth(248)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        tree_card = QFrame()
        tree_card.setObjectName("Card")
        t_layout = QVBoxLayout(tree_card)
        t_layout.setContentsMargins(12, 12, 12, 12)
        t_layout.setSpacing(8)

        header = QHBoxLayout()
        header.setSpacing(8)
        head_label = heading("实验数据树")
        header.addWidget(head_label)
        header.addStretch(1)
        t_layout.addLayout(header)

        self.search_edit = QLineEdit()
        self.search_action = self.search_edit.addAction(QIcon(), QLineEdit.LeadingPosition)
        self.search_edit.setPlaceholderText("搜索体系 / 样品 / 条件")
        self.search_edit.textChanged.connect(lambda _: self._refresh_tree())
        t_layout.addWidget(self.search_edit)

        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setMinimumHeight(260)
        t_layout.addWidget(self.tree)

        add_row = QHBoxLayout()
        add_row.setSpacing(6)
        for text, kind in (
            ("+体系", "system"),
            ("+样品", "sample"),
            ("+项目", "project"),
            ("+条件", "condition"),
        ):
            btn = QPushButton(text)
            btn.setObjectName("SmallGhostBtn")
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, k=kind: self._add_tree_node(k))
            add_row.addWidget(btn)
        t_layout.addLayout(add_row)

        edit_row = QHBoxLayout()
        edit_row.setSpacing(6)
        rename_btn = QPushButton("重命名")
        rename_btn.setObjectName("SmallGhostBtn")
        rename_btn.clicked.connect(self._rename_node)
        delete_btn = QPushButton("删除")
        delete_btn.setObjectName("SmallGhostBtn")
        delete_btn.clicked.connect(self._delete_node)
        edit_row.addWidget(rename_btn)
        edit_row.addWidget(delete_btn)
        t_layout.addLayout(edit_row)

        layout.addWidget(tree_card, 1)
        container.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        return container

    def _build_center(self) -> QWidget:
        container = QScrollArea()
        container.setWidgetResizable(True)
        container.setFrameShape(QFrame.NoFrame)
        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.input_card = self._build_input_card()
        layout.addWidget(self.input_card)
        layout.addWidget(self._build_params_card())
        self.preview_card = self._build_preview_card()
        self.output_card = self._build_output_card()
        layout.addWidget(self.preview_card, 1)
        layout.addWidget(self.output_card)
        layout.addWidget(self.status_label)
        self.center_layout = layout
        self.science = None
        container.setWidget(inner)
        return container

    def _build_input_card(self) -> QFrame:
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        head = QHBoxLayout()
        self.source_label = QLabel("未选择文件")
        self.source_label.setWordWrap(True)
        self.source_label.setObjectName("Muted")
        head.addWidget(self.source_label)
        head.addStretch(1)
        layout.addLayout(head)

        buttons = QHBoxLayout()
        buttons.setSpacing(4)
        for text, slot, primary in (
            ("选择TXT", self._on_select_txt, True),
            ("多TXT", self._on_select_multi_txt, False),
            ("循环文件夹", self._on_select_folder, False),
            ("PCT文件夹", self._on_select_pct_folder, False),
            ("Excel表格", self._on_select_excel, False),
        ):
            btn = QPushButton(text)
            btn.setObjectName("PrimaryBtn" if primary else "GhostBtn")
            btn.setProperty("source", True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(slot)
            buttons.addWidget(btn)
        buttons.addStretch(1)
        layout.addLayout(buttons)

        encode_row = QHBoxLayout()
        encode_row.setSpacing(8)
        encode_row.addWidget(QLabel("编码:"))
        self.encode_combo = QComboBox()
        self.encode_combo.addItems(["auto", "gbk", "utf-8", "utf-8-sig"])
        self.encode_combo.setFixedWidth(100)
        encode_row.addWidget(self.encode_combo)
        encode_row.addSpacing(16)
        encode_row.addWidget(QLabel("格式:"))
        self.profile_combo = QComboBox()
        qt_settings.refresh(self.profile_combo)
        self.profile_combo.setFixedWidth(150)
        encode_row.addWidget(self.profile_combo)
        encode_row.addStretch(1)
        layout.addLayout(encode_row)

        return _make_card("输入文件", content)

    def _build_params_card(self) -> QFrame:
        content = QWidget()
        grid = QGridLayout(content)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(9)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(3, 1)
        self.category_combo = QComboBox()
        self.category_combo.addItems([*PLOT_CATEGORIES, XPS, XRD])
        self.category_combo.currentTextChanged.connect(self._on_category_changed)
        self.range_label = QLabel("时间范围")
        self.time_combo = QComboBox()
        self.time_combo.addItems([f"{v}min" if v else "全部" for v in TIME_RANGE_OPTIONS])
        self.temp_combo = QComboBox()
        self.temp_combo.addItems([f"{v}℃" for v in TPD_TEMPERATURE_OPTIONS])
        self.mass_edit = QLineEdit("140")
        self.threshold_spin = QSpinBox()
        self.threshold_spin.setRange(1, 999)
        self.threshold_spin.setValue(MIN_ROWS_THRESHOLD)
        self.threshold_spin.setSuffix(" 行")
        self.threshold_spin.setToolTip("数据行数低于阈值的块自动标记为测试块")
        self.sample_widgets = []
        for r, c, label, field in (
            (0, 0, QLabel("工作流"), self.category_combo),
            (0, 2, self.range_label, self.time_combo),
            (1, 0, QLabel("质量 (mg)"), self.mass_edit),
            (1, 2, QLabel("过滤阈值"), self.threshold_spin),
        ):
            label.setObjectName("Muted")
            grid.addWidget(label, r, c)
            grid.addWidget(field, r, c + 1)
            if r == 1:
                self.sample_widgets.extend([label,field])
        grid.addWidget(self.temp_combo, 0, 3)
        self.plateau_layout = QHBoxLayout()
        self.plateau_value = QLabel("—")
        self.plateau_tag = QLabel("仅 PCT")
        for label in (QLabel("平台压"), self.plateau_value, self.plateau_tag):
            self.plateau_layout.addWidget(label)
        grid.addLayout(self.plateau_layout, 2, 0, 1, 2)
        return _make_card("分析参数", content)

    def _build_preview_card(self) -> QFrame:
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self.preview_table = QTableWidget(0, 3)
        self.preview_table.setHorizontalHeaderLabels(["行数", "时间范围", "状态"])
        self.preview_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.Stretch
        )
        self.preview_table.verticalHeader().setVisible(False)
        self.preview_table.verticalHeader().setDefaultSectionSize(28)
        self.preview_table.setMinimumHeight(108)
        self.preview_table.setAlternatingRowColors(True)
        self.preview_table.setShowGrid(False)
        self.preview_table.setEditTriggers(QTableWidget.NoEditTriggers)
        layout.addWidget(self.preview_table)
        return _make_card("数据预览", content)

    def _build_output_card(self) -> QFrame:
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        r1 = QHBoxLayout()
        r1.setSpacing(8)
        out_btn = QPushButton("输出目录")
        out_btn.setObjectName("GhostBtn")
        out_btn.setCursor(Qt.PointingHandCursor)
        out_btn.clicked.connect(self._on_select_outdir)
        self.outdir_label = QLabel("未选择")
        self.outdir_label.setWordWrap(True)
        self.status_label.setWordWrap(True)
        self.outdir_label.setObjectName("Muted")
        r1.addWidget(out_btn)
        r1.addWidget(self.outdir_label, 1)
        layout.addLayout(r1)

        r2 = QHBoxLayout()
        r2.setSpacing(8)
        r2.addWidget(QLabel("文件名:"))
        self.name_edit = QLineEdit("")
        r2.addWidget(self.name_edit, 1)
        layout.addLayout(r2)

        r3 = QHBoxLayout()
        r3.setSpacing(8)
        self.btn_excel = QPushButton("导出 Excel")
        self.btn_excel.setObjectName("PrimaryBtn")
        self.btn_excel.setCursor(Qt.PointingHandCursor)
        self.btn_excel.clicked.connect(self._on_export_excel)
        self.btn_origin = QPushButton("导出 Origin")
        self.btn_origin.setObjectName("GhostBtn")
        self.btn_origin.setCursor(Qt.PointingHandCursor)
        self.btn_origin.clicked.connect(self._on_export_origin)
        self.btn_pct = QPushButton("导出 PCT 数据")
        self.btn_pct.setObjectName("GhostBtn")
        self.btn_pct.setCursor(Qt.PointingHandCursor)
        self.btn_pct.clicked.connect(self._on_export_pct)
        r3.addWidget(self.btn_excel)
        r3.addWidget(self.btn_origin)
        r3.addWidget(self.btn_pct)
        r3.addStretch(1)
        layout.addLayout(r3)

        return _make_card("输出", content)

    def _build_right(self) -> QWidget:
        container = QWidget()
        container.setFixedWidth(300)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        card = QFrame()
        card.setObjectName("Card")
        c_layout = QVBoxLayout(card)
        c_layout.setContentsMargins(16, 14, 16, 14)
        c_layout.setSpacing(8)

        title = heading("结果区")
        c_layout.addWidget(title)

        # 3 个 tab 按钮
        tabs = QHBoxLayout()
        tabs.setSpacing(4)
        self._tab_buttons = []
        for text, index in (("结果摘要", 0), ("运行记录", 1), ("输出位置", 2)):
            tab = QPushButton(text)
            tab.setObjectName("TabActive" if index == 0 else "TabInactive")
            tab.setCursor(Qt.PointingHandCursor)
            tab.setFlat(True)
            tab.clicked.connect(lambda _=False, i=index: self._show_right_tab(i))
            self._tab_buttons.append(tab)
            tabs.addWidget(tab)
        c_layout.addLayout(tabs)

        self.right_stack = QStackedWidget()
        c_layout.addWidget(self.right_stack)

        # ---- 页 0：结果摘要（指标 + Origin 预览 + 摘要文字） ----
        page_summary = QWidget()
        s_layout = QVBoxLayout(page_summary)
        s_layout.setContentsMargins(0, 0, 0, 0)
        s_layout.setSpacing(8)

        metrics = QHBoxLayout()
        metrics.setSpacing(8)
        self.metric_labels = {}
        for key, label in (("capacity", "最大吸氢量"), ("plateau", "平台压力")):
            m = QFrame()
            m.setObjectName("Metric")
            m_layout = QVBoxLayout(m)
            m_layout.setContentsMargins(10, 8, 10, 8)
            m_layout.setSpacing(2)
            lbl = QLabel(label)
            if key == "capacity":
                self.capacity_label = lbl
            lbl.setObjectName("Muted")
            m_layout.addWidget(lbl)
            val = QLabel("—")
            val.setStyleSheet("font-size:20px;font-weight:700;color:#17924A;")
            m_layout.addWidget(val)
            self.metric_labels[key] = val
            metrics.addWidget(m)
        s_layout.addLayout(metrics)

        preview_title = QLabel("Origin 图预览")
        self.legacy_summary = [preview_title, *[metrics.itemAt(i).widget() for i in range(metrics.count())]]
        preview_title.setObjectName("CardTitle")
        s_layout.addWidget(preview_title)
        self.origin_preview = ClickableLabel("导出后在此预览 Origin 图")
        self.origin_preview.setObjectName("PreviewBox")
        self.origin_preview.setAlignment(Qt.AlignCenter)
        self.origin_preview.setMinimumHeight(180)
        self.origin_preview.setCursor(Qt.PointingHandCursor)
        self.origin_preview.clicked.connect(self._open_origin_large)
        s_layout.addWidget(self.origin_preview)

        self.summary_label = QLabel(
            "尚无运行记录。\n\n完成一次计算后，结果摘要、运行文件与输出位置会显示在这里。"
        )
        self.summary_label.setObjectName("Muted")
        self.summary_label.setWordWrap(True)
        s_layout.addWidget(self.summary_label)
        s_layout.addStretch(1)
        self.right_stack.addWidget(page_summary)

        # ---- 页 1：运行记录 ----
        page_runs = QWidget()
        r_layout = QVBoxLayout(page_runs)
        r_layout.setContentsMargins(0, 0, 0, 0)
        r_layout.setSpacing(6)
        self.runs_table = QTableWidget(0, 3)
        self.runs_table.setHorizontalHeaderLabels(["时间", "流程", "状态"])
        self.runs_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.Stretch
        )
        self.runs_table.verticalHeader().setVisible(False)
        r_layout.addWidget(self.runs_table)
        self.right_stack.addWidget(page_runs)

        # ---- 页 2：输出位置 ----
        page_output = QWidget()
        o_layout = QVBoxLayout(page_output)
        o_layout.setContentsMargins(0, 0, 0, 0)
        o_layout.setSpacing(8)
        o_layout.addWidget(QLabel("当前输出目录:"))
        self.right_outdir = QLabel(self.outdir_label.text())
        self.right_outdir.setObjectName("Muted")
        self.right_outdir.setWordWrap(True)
        o_layout.addWidget(self.right_outdir)
        o_layout.addWidget(QLabel("文件名:"))
        self.right_name = QLabel(self.name_edit.text())
        self.right_name.setObjectName("Muted")
        o_layout.addWidget(self.right_name)
        o_layout.addStretch(1)
        self.right_stack.addWidget(page_output)

        layout.addWidget(card, 1)
        container.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        return container

    def _show_right_tab(self, index: int) -> None:
        """切换右栏 结果摘要 / 运行记录 / 输出位置。"""
        self.right_stack.setCurrentIndex(index)
        for i, btn in enumerate(self._tab_buttons):
            btn.setObjectName("TabActive" if i == index else "TabInactive")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        if index == 2:
            self.right_outdir.setText(self.outdir_label.text())
            self.right_name.setText(self.name_edit.text())

    # ------------------------------------------------------------------ 状态栏
    def _build_status_bar(self) -> None:
        # 状态栏缩为 1px 分隔条，「就绪」状态挪到输出卡底部，使上下留白等高
        bar = QStatusBar()
        bar.setSizeGripEnabled(False)
        bar.setFixedHeight(1)
        bar.setStyleSheet("QStatusBar { background: #E5E6EB; border: none; }")
        self.setStatusBar(bar)

    # ------------------------------------------------------------------ 主题
    def _toggle_theme(self) -> None:
        self._dark = not self._dark
        apply_style(self, self._dark)

    # ------------------------------------------------------------------ 交互
    def _on_global_config(self):
        qt_settings.configure(self)

    def _check_update(self):
        self.setEnabled(False)
        self._info("正在检查 GitHub 更新…")
        self._run_in_background(app_update.check, self._update_available, self._update_failed)

    def _update_failed(self, exc):
        self.setEnabled(True)
        self._info("更新失败，当前版本已保留")
        QMessageBox.warning(self, "更新失败", f"{exc}\n可手动下载：{app_update.RELEASES}/latest")

    def _update_available(self, release):
        self.setEnabled(True)
        self._info(f"当前版本 v{app_update.VERSION}")
        if release is None:
            QMessageBox.information(self, "检查更新", f"已是最新版本 v{app_update.VERSION}")
            return
        if not getattr(sys, "frozen", False):
            QMessageBox.information(self, "发现新版", f"{release.tag}\n{app_update.RELEASES}/latest")
            return
        if QMessageBox.question(self, "检查更新",
            f"v{app_update.VERSION} → {release.tag}（{release.size / 1024**2:.1f} MiB）\n"
            "下载并重启工作台？未保存的输入将丢失。",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        self.setEnabled(False)
        self._info(f"正在下载并校验 {release.tag}…")

        def restart(path):
            try:
                app_update.install(path, release)
            except OSError as exc:
                path.unlink(missing_ok=True)
                self._update_failed(exc)
                return
            QApplication.quit()

        self._run_in_background(lambda: app_update.download(release, Path(sys.executable).parent),
                                restart, self._update_failed)

    def _on_env_check(self):
        qt_settings.diagnostics(self)

    def _on_select_txt(self) -> None:
        if self.category_combo.currentText() not in jobs.BASIC:
            self.category_combo.setCurrentText("吸氢")
        path, _ = QFileDialog.getOpenFileName(
            self, "选择 TXT 文件", "", "文本文件 (*.txt);;所有文件 (*)"
        )
        if path:
            self._file_paths = [path]
            self.source_label.setText(Path(path).name)
            self._start_parse(self._file_paths)

    def _on_select_multi_txt(self) -> None:
        is_kiss = self.category_combo.currentText() == jobs.KISS
        file_filter = (
            "TPD/DSC 曲线 (*.txt *.csv *.xy *.xlsx *.xlsm);;所有文件 (*)"
            if is_kiss
            else "文本文件 (*.txt)"
        )
        paths, _ = QFileDialog.getOpenFileNames(
            self, "选择多升温速率曲线文件" if is_kiss else "选择多个 TXT 文件", "", file_filter
        )
        if paths:
            if is_kiss:
                qt_special.start(self, jobs.KISS, list(paths))
                return
            if self.category_combo.currentText() not in jobs.BASIC:
                self.category_combo.setCurrentText("吸氢")
            self._file_paths = list(paths)
            self.source_label.setText(f"已选择 {len(paths)} 个 TXT 文件")
            self._start_parse(self._file_paths)

    def _on_select_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "选择循环文件夹")
        if folder:
            qt_special.start(self, jobs.CYCLE, [folder])

    def _on_select_pct_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "选择 PCT 文件夹")
        if folder:
            qt_special.start(self, jobs.PCT, [folder])

    def _on_select_excel(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择 Excel", "", "Excel (*.xlsx *.xlsm)")
        if path:
            cur = self.category_combo.currentText()
            category = cur if cur in (jobs.ISO, jobs.KISS) else jobs.ACT
            qt_special.start(self, category, [path])

    def _clear_data(self):
        self._parse_id += 1
        self._special = None
        self.blocks = []
        self._file_paths = []
        self.preview_table.setRowCount(0)
        self.preview_table.setHorizontalHeaderLabels(["行数", "时间范围", "状态"])
        self.name_edit.clear()
        self.source_label.setText("未选择文件")
        self._sync_export_buttons()
        self._clear_result()

    def _clear_result(self):
        self._last_preview_path = None
        self.origin_preview.setText("导出后在此预览 Origin 图")
        self.summary_label.setText("暂无本次分析结果")
        self.plateau_value.setText("—")
        for label in self.metric_labels.values():
            label.setText("—")
    def _start_parse(self, paths: list[str]) -> None:
        self._parse_id += 1
        self._clear_result()
        self._file_paths = list(paths)
        self.name_edit.setText(_default_output_stem(paths))
        request = self._parse_id
        self.blocks = []
        self.preview_table.setRowCount(0)
        self._sync_export_buttons()
        self.status_label.setText("解析中...")
        encoding = self.encode_combo.currentText()
        threshold = self.threshold_spin.value()
        profile_path = self.profile_combo.currentData()
        self._run_in_background(
            lambda: self._do_parse_many(paths, encoding, threshold, profile_path),
            lambda blocks: self._on_parse_done(blocks) if request == self._parse_id else None,
            lambda error: self._on_parse_error(error) if request == self._parse_id else None,
        )

    def _do_parse_many(self, paths, encoding, threshold, profile_path=None):
        blocks = []
        profile = qt_settings.profiles.load_profile(profile_path) if profile_path else None
        for path in paths:
            parsed = parse_txt(path, encoding=encoding, profile=profile)
            blocks.extend(_annotate_source_blocks(mark_auto_filter(parsed, min_rows=threshold), path))
        for index, block in enumerate(blocks):
            block.block_index = index
        return blocks

    def _on_parse_done(self, blocks) -> None:
        self.blocks = list(blocks)
        self._fill_preview()
        n_auto = sum(1 for b in self.blocks if b.is_auto_filtered)
        self.status_label.setText(
            f"解析完成: {len(self.blocks)} 个数据块 (自动标记 {n_auto} 个测试块)"
        )
        self._sync_export_buttons()
        if not self.name_edit.text().strip():
            self.name_edit.setText(_default_output_stem(self._file_paths))

    def _on_parse_error(self, exc: Exception) -> None:
        self.status_label.setText(f"解析失败: {exc}")

    def _fill_preview(self) -> None:
        self.preview_table.setRowCount(len(self.blocks))
        for i, block in enumerate(self.blocks):
            n = len(block.df)
            if n > 0 and "Time_min" in block.df.columns:
                t_min = block.df["Time_min"].min()
                t_max = block.df["Time_min"].max()
                time_str = f"{t_min:.1f} ~ {t_max:.1f} min"
            else:
                time_str = "-"
            sample = block.metadata.get("sample_name") or "?"
            item = QTableWidgetItem(str(n))
            item.setCheckState(Qt.Unchecked if block.is_auto_filtered else Qt.Checked)
            item.setToolTip(block.metadata.get("_source_path", sample))
            self.preview_table.setItem(i, 0, item)
            self.preview_table.setItem(i, 1, QTableWidgetItem(time_str))
            if block.is_auto_filtered:
                self.preview_table.setCellWidget(
                    i, 2, self._status_pill("测试块", "warn")
                )
            else:
                self.preview_table.setCellWidget(
                    i, 2, self._status_pill("通过", "ok")
                )

    @staticmethod
    def _status_pill(text: str, kind: str) -> QLabel:
        """soft 色底圆角 pill（通过=绿 / 测试块=橙）。"""
        pill = QLabel(text)
        pill.setAlignment(Qt.AlignCenter)
        if kind == "ok":
            pill.setStyleSheet(
                "background:#E6F4EA;color:#17924A;border-radius:9px;"
                "padding:2px 10px;font-size:11px;font-weight:600;"
            )
        else:
            pill.setStyleSheet(
                "background:#FDF3E0;color:#9A6A00;border-radius:9px;"
                "padding:2px 10px;font-size:11px;font-weight:600;"
            )
        return pill

    @Slot(object, object)
    def _deliver_job(self, callback, value) -> None:
        callback(value)

    def _run_in_background(self, fn, on_done, on_error) -> None:
        import threading

        def _run() -> None:
            try:
                result = fn()
            except Exception as exc:  # noqa: BLE001
                callback, result = on_error, exc
            else:
                callback = on_done
            try:
                self._job_finished.emit(callback, result)
            except RuntimeError:
                # The window may already have been deleted during shutdown.
                return

        threading.Thread(target=_run, daemon=True).start()

    def _on_select_outdir(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "选择输出目录")
        if path:
            self.outdir_label.setText(path)

    def _on_category_changed(self, text: str) -> None:
        science = text in (XPS, XRD)
        if hasattr(self, "center_layout"):
            if self.science:
                self.center_layout.removeWidget(self.science)
                self.science.hide()
                self.science.deleteLater()
                self.science = None
            for widget in [self.input_card, self.preview_card, *self.sample_widgets,
                           self.origin_preview, *self.legacy_summary]:
                widget.setVisible(not science)
            if science:
                from science_ui.spectrum_view import SpectrumView
                self.science = SpectrumView(self, text)
                self.center_layout.insertWidget(3, self.science, 1)
                apply_style(self, self._dark)
            self.output_card.setVisible(not science)
        if text not in jobs.BASIC or getattr(self, "_special", None) or not getattr(self,"blocks",[]):
            self._clear_data()
        else:
            self._clear_result()
        is_pct = text == _PCT_CATEGORY
        if is_pct:
            self.plateau_layout.itemAt(0).widget().show()
            self.plateau_value.show()
            self.plateau_tag.show()
        else:
            self.plateau_layout.itemAt(0).widget().hide()
            self.plateau_value.hide()
            self.plateau_tag.hide()
        if text not in jobs.BASIC:
            self.range_label.hide()
            self.temp_combo.hide()
            self.time_combo.hide()
            return
        self.range_label.show()
        is_tpd = text == "TPD"
        if is_tpd:
            self.range_label.setText("截止温度")
            self.time_combo.hide()
            self.temp_combo.show()
        else:
            self.range_label.setText("时间范围")
            self.temp_combo.hide()
            self.time_combo.show()
        self._sync_export_buttons()

    def _sync_export_buttons(self) -> None:
        category = self.category_combo.currentText()
        ready = bool(self.blocks) if category in jobs.BASIC else bool(getattr(self, "_special", None))
        self.btn_excel.setEnabled(ready)
        self.btn_origin.setEnabled(ready and category in (*jobs.BASIC, jobs.ACT, jobs.KISS))
        self.btn_pct.setEnabled(ready and category == jobs.PCT)

    def _add_tree_node(self, kind: str) -> None:
        if not getattr(self, "workspace", None):
            self._info("请先新建或打开工作区。")
            return
        name, ok = QInputDialog.getText(self, f"新建{kind}", "名称:")
        if not ok or not name.strip():
            return
        conditions = self.workspace.conditions()
        systems = conditions.setdefault("systems", [])
        clean = name.strip()
        if kind == "system":
            systems.append({"name": clean, "samples": []})
        else:
            selected = self.tree.currentItem()
            path = selected.data(0, Qt.UserRole) if selected else None
            levels = ("system", "sample", "project", "condition")
            depth = levels.index(kind)
            if not path or path[0] != levels[depth-1]:
                self._info("请先选择对应的上级节点")
                return
            keys = ("systems", "samples", "projects", "conditions")
            node = conditions
            for key, idx in zip(keys, path[1:]):
                node = node[key][idx]
            child = {"name": clean}
            if depth < 3:
                child[keys[depth+1]] = []
            node.setdefault(keys[depth], []).append(child)
        self.workspace.save_conditions(conditions)
        self._refresh_tree()
        self.status_label.setText(f"已新建{kind}: {clean}")

    def _rename_node(self) -> None:
        item = self.tree.currentItem()
        if item is None:
            self._info("请先选中要重命名的节点。")
            return
        new_name, ok = QInputDialog.getText(
            self, "重命名", "新名称:", text=item.text(0)
        )
        if not ok or not new_name.strip():
            return
        path = item.data(0, Qt.UserRole)
        if not isinstance(path, tuple) or not getattr(self, "workspace", None):
            self._info("该节点暂不支持重命名。")
            return
        conditions = self.workspace.conditions()
        systems = conditions.setdefault("systems", [])
        clean = new_name.strip()
        if path[0] == "system":
            systems[path[1]]["name"] = clean
        elif path[0] == "sample":
            systems[path[1]].setdefault("samples", [])[path[2]]["name"] = clean
        elif path[0] == "project":
            systems[path[1]]["samples"][path[2]].setdefault("projects", [])[path[3]]["name"] = clean
        elif path[0] == "condition":
            systems[path[1]]["samples"][path[2]]["projects"][path[3]].setdefault(
                "conditions", []
            )[path[4]]["name"] = clean
        self.workspace.save_conditions(conditions)
        self._refresh_tree()
        self.status_label.setText(f"已重命名: {clean}")

    def _delete_node(self) -> None:
        item = self.tree.currentItem()
        if item is None:
            self._info("请先选中要删除的节点。")
            return
        path = item.data(0, Qt.UserRole)
        if not isinstance(path, tuple) or not getattr(self, "workspace", None):
            self._info("该节点暂不支持删除。")
            return
        conditions = self.workspace.conditions()
        systems = conditions.setdefault("systems", [])
        if QMessageBox.question(self, "确认删除", f"删除 {item.text(0)} 和全部下级节点？",
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            return
        if path[0] == "system":
            systems.pop(path[1])
        elif path[0] == "sample":
            systems[path[1]].setdefault("samples", []).pop(path[2])
        elif path[0] == "project":
            systems[path[1]]["samples"][path[2]].setdefault("projects", []).pop(path[3])
        elif path[0] == "condition":
            systems[path[1]]["samples"][path[2]]["projects"][path[3]].setdefault(
                "conditions", []
            ).pop(path[4])
        self.workspace.save_conditions(conditions)
        self._refresh_tree()
        self.status_label.setText("已删除节点")

    # ---------------------------------------------------------- 工作区（C 块）
    def _on_workspace(self) -> None:
        menu = QMenu(self)
        menu.addAction("新建工作区", self._new_workspace)
        menu.addAction("打开工作区", self._open_workspace)
        menu.addAction("导入归档", lambda: qt_settings.archive(self, True))
        if getattr(self, "workspace", None):
            menu.addAction("保存条件", self._save_conditions)
            menu.addAction("导出归档", lambda: qt_settings.archive(self, False))
            menu.addAction("打开目录", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.workspace.root))))
            menu.addAction("工作区信息", lambda: QMessageBox.information(
                self, "工作区信息", f"{self.workspace.name}\n{self.workspace.root}\n{self.workspace.workspace_id}"))
        sender = self.sender()
        pos = sender.mapToGlobal(sender.rect().bottomLeft()) if sender else self.pos()
        menu.exec(pos)

    def _new_workspace(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "选择工作区目录")
        if not folder:
            return
        name, ok = QInputDialog.getText(self, "新建工作区", "名称:")
        if not ok or not name.strip():
            return
        from workspace import create_workspace

        try:
            self.workspace = create_workspace(Path(folder), name.strip())
        except (OSError, RuntimeError) as exc:
            self._info(str(exc))
            return
        self._load_runs()
        self.chip.setText(f"当前体系: {name.strip()}")
        self._refresh_tree()
        self.status_label.setText(f"已新建工作区: {name.strip()}")

    def _open_workspace(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "打开工作区")
        if not folder:
            return
        from workspace import Workspace

        ws_file = Path(folder) / "workspace.json"
        try:
            data = json.loads(ws_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self._info("该目录不是有效工作区（缺少 workspace.json）。")
            return
        self.workspace = Workspace(
            root=Path(folder),
            name=data.get("name", "未命名"),
            workspace_id=data.get("workspace_id", ""),
            lineage=data.get("lineage", []),
        )
        self.chip.setText(f"当前体系: {data.get('name', '未命名')}")
        self._load_runs()
        self._refresh_tree()
        self.status_label.setText(f"已打开工作区: {data.get('name', '未命名')}")

    def _save_conditions(self) -> None:
        if getattr(self, "workspace", None):
            self.workspace.save()
            self.status_label.setText("工作区已保存")

    def _refresh_tree(self) -> None:
        self.tree.clear()
        workspace = getattr(self, "workspace", None)
        if workspace is None:
            self.tree.addTopLevelItem(QTreeWidgetItem(["未打开工作区"]))
            return
        conditions = workspace.conditions()
        systems = conditions.get("systems", [])
        needle = self.search_edit.text().strip().casefold()
        for si, system in enumerate(systems):
            sys_name = system.get("name", f"体系{si + 1}")
            sys_match = needle in sys_name.casefold()
            sys_item = QTreeWidgetItem([sys_name])
            sys_item.setData(0, Qt.UserRole, ("system", si))
            self.tree.addTopLevelItem(sys_item)
            for mpi, sample in enumerate(system.get("samples", [])):
                smp_name = sample.get("name", f"样品{mpi + 1}")
                smp_match = needle in smp_name.casefold()
                smp_item = QTreeWidgetItem([smp_name])
                smp_item.setData(0, Qt.UserRole, ("sample", si, mpi))
                sys_item.addChild(smp_item)
                for pj, project in enumerate(sample.get("projects", [])):
                    prj_name = project.get("name", f"项目{pj + 1}")
                    prj_match = needle in prj_name.casefold()
                    prj_item = QTreeWidgetItem([prj_name])
                    prj_item.setData(0, Qt.UserRole, ("project", si, mpi, pj))
                    smp_item.addChild(prj_item)
                    for ci, condition in enumerate(project.get("conditions", [])):
                        cond_name = condition.get("name", f"条件{ci + 1}")
                        cond_match = needle in cond_name.casefold()
                        if sys_match or smp_match or prj_match or cond_match:
                            cond_item = QTreeWidgetItem([cond_name])
                            cond_item.setData(
                                0, Qt.UserRole, ("condition", si, mpi, pj, ci)
                            )
                            prj_item.addChild(cond_item)
                    prj_item.setHidden(not (sys_match or smp_match or prj_match or prj_item.childCount()))
                    prj_item.setExpanded(bool(needle))
                smp_item.setHidden(not (sys_match or smp_match or any(
                    not smp_item.child(i).isHidden() for i in range(smp_item.childCount()))))
                smp_item.setExpanded(bool(needle))
            sys_item.setHidden(not (sys_match or any(
                not sys_item.child(i).isHidden() for i in range(sys_item.childCount()))))
            sys_item.setExpanded(bool(needle))

    def _on_export_excel(self) -> None:
        self._start_export(include_origin=False)

    def _on_export_origin(self) -> None:
        self._start_export(include_origin=True)

    def _on_export_pct(self) -> None:
        if self.category_combo.currentText() != _PCT_CATEGORY:
            self._info("仅 PCT/Van't Hoff 工作流支持导出 PCT 数据。")
            return
        self._start_export(include_origin=False)

    # ---------------------------------------------------------- 导出（B 块）
    def _start_export(self, include_origin: bool) -> None:
        if not self.blocks and not getattr(self, "_special", None):
            self._info("没有数据，请先选择文件。")
            return
        outdir = self.outdir_label.text()
        if not outdir or outdir == "未选择":
            self._info("请选择输出目录。")
            return
        category = self.category_combo.currentText()
        stem = self.name_edit.text().strip() or _default_output_stem(self._file_paths)
        mass = self.mass_edit.text().strip()
        try:
            if category in (*jobs.BASIC, jobs.CYCLE, jobs.PCT) and (not math.isfinite(float(mass)) or float(mass) <= 0):
                raise ValueError("质量必须为正数")
            out_path = target_path(Path(outdir), stem, self._file_paths)
            expected = revision(out_path)
        except (ValueError, OSError) as exc:
            self._info(str(exc))
            return
        project = OriginPlotter._origin_project_path(out_path)
        targets = [out_path]
        if category == jobs.KISS:
            targets.append(out_path.with_name(f"{out_path.stem}_kissinger.png"))
        if category in jobs.BASIC or (category in (jobs.ACT, jobs.KISS) and include_origin):
            if not self._confirm_origin():
                return
            targets.append(project)
            if category in jobs.BASIC:
                targets.append(project.with_suffix(".png"))
        existing = [p.name for p in targets if p.exists()]
        if existing and QMessageBox.question(
            self, "确认覆盖", "替换已有文件？\n" + "\n".join(existing),
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        ) != QMessageBox.Yes:
            return
        if category not in jobs.BASIC:
            if not self._special:
                self._info("请重新选择对应数据源")
                return
            data, inputs = self._special
            if inputs is None:
                inputs = qt_special.prepare(self, category, data)
            if inputs is None:
                self._info("已取消")
                return
            self._clear_result()
            if category == jobs.PCT:
                value = " / ".join(f"{p[0]:g}" for p in inputs) + " bar"
                self.plateau_value.setText(f"{len(inputs)} 组")
                self.plateau_value.setToolTip(value)
                self.metric_labels["plateau"].setText(f"{inputs[0][0]:g} bar")
                self.metric_labels["plateau"].setToolTip(value)
            paths = list(self._file_paths)
            self.centralWidget().setEnabled(False)
            self.menuWidget().setEnabled(False)
            self._info("计算中…")
            self._run_in_background(
                lambda: jobs.export(category, paths, data, inputs, mass, out_path, expected, include_origin),
                lambda result: self._on_export_done(out_path, *result), self._on_export_error)
            return
        blocks = [b for i,b in enumerate(self.blocks)
                  if self.preview_table.item(i, 0).checkState() == Qt.Checked]
        if not blocks or any("_source_path" not in b.metadata for b in blocks):
            self._info("请勾选 TXT 数据块。")
            return
        limit = (TPD_TEMPERATURE_OPTIONS[self.temp_combo.currentIndex()] if category == "TPD"
                 else TIME_RANGE_OPTIONS[self.time_combo.currentIndex()])
        try:
            blocks = clip_blocks(blocks, category, limit)
            groups = {}
            for block in blocks:
                groups.setdefault(block.metadata["_source_path"], block)
            settings = collect(self, [(k, Path(k).name, category, b.df) for k,b in groups.items()], mass)
        except (ValueError, IndexError, KeyError) as exc:
            self._info(str(exc))
            return
        if settings is None:
            return
        self._clear_result()
        self.status_label.setText("计算并调用 Origin 拟合中…")
        self.centralWidget().setEnabled(False)
        self.menuWidget().setEnabled(False)
        self._run_in_background(
            lambda: Analysis().export(blocks, category, limit, settings, out_path, expected),
            lambda result: self._on_export_done(out_path, *result),
            self._on_export_error,
        )

    def _confirm_origin(self):
        return QMessageBox.question(
            self, "Origin 项目", "此流程会调用 Origin 并新建项目。请先保存当前项目，再继续。",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        ) == QMessageBox.Yes

    def _on_export_done(self, out_path: Path, png: Path | None, peak=None, warnings=None) -> None:
        self.centralWidget().setEnabled(True)
        self.menuWidget().setEnabled(True)
        if png and Path(png).is_file():
            self._set_origin_preview(Path(png))
        self.status_label.setText(f"导出完成: {out_path}")
        if warnings:
            self._info("已导出，注意：" + "、".join(warnings))
        self._record_run(self.category_combo.currentText(), "有警告" if warnings else "完成", out_path)
        cur_cat = self.category_combo.currentText()
        if cur_cat == jobs.KISS:
            self.capacity_label.setText("表观活化能 Ea")
            self.metric_labels["capacity"].setText("—" if peak is None else f"{peak:.2f} kJ/mol")
        else:
            self.capacity_label.setText("最大吸氢量" if cur_cat == "吸氢" else "最大放氢量")
            self.metric_labels["capacity"].setText("—" if peak is None else f"{peak:.3f} wt%")
        self.summary_label.setText(
            f"最近导出: {Path(out_path).name}\n输出目录: {Path(out_path).parent}"
        )

    def _history_root(self):
        if getattr(self, "workspace", None):
            return self.workspace.root
        return Path(QStandardPaths.writableLocation(QStandardPaths.GenericDataLocation)) / "HYDROGEN_EXE"

    def _load_runs(self):
        self.runs_table.setRowCount(0)
        self.runs_table.setEditTriggers(QTableWidget.NoEditTriggers)
        try:
            for item in list_runs(self._history_root()):
                self._insert_run(item.timestamp, item.workflow, item.status,
                                 (item.metadata.get("params") or {}).get("output", ""))
        except (OSError, AttributeError, TypeError) as exc:
            self.status_label.setText(f"历史记录读取失败：{exc}")

    def _insert_run(self, stamp, workflow, status, output, row=None):
        row = self.runs_table.rowCount() if row is None else row
        self.runs_table.insertRow(row)
        for col, value in enumerate((stamp, workflow, status)):
            cell = QTableWidgetItem(str(value))
            cell.setToolTip(f"{stamp}\n{output}")
            self.runs_table.setItem(row, col, cell)

    def _record_run(self, workflow, status, output):
        from datetime import datetime
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        try:
            run = create_run(self._history_root(), workflow, [], {"output": str(output)}, timestamp=stamp)
            update_run_status(run, status)
        except (OSError, RuntimeError) as exc:
            self.status_label.setText(f"已导出 {output}，历史记录保存失败：{exc}")
        self._insert_run(stamp, workflow, status, output, 0)


    def _on_export_error(self, exc: Exception) -> None:
        self.menuWidget().setEnabled(True)
        self.status_label.setText(f"导出失败: {exc}")
        self.centralWidget().setEnabled(True)

    def _set_origin_preview(self, png_path: Path) -> None:
        from PySide6.QtGui import QPixmap

        pixmap = QPixmap(str(png_path))
        if pixmap.isNull():
            return
        self.origin_preview.setPixmap(
            pixmap.scaledToWidth(280, Qt.SmoothTransformation)
        )
        self.origin_preview.setText("")
        self._last_preview_path = Path(png_path)

    def _open_origin_large(self) -> None:
        """单击缩略图 → 大图弹窗（全尺寸 PNG，可滚动查看）。"""
        path = getattr(self, "_last_preview_path", None)
        if not path or not Path(path).is_file():
            return
        from PySide6.QtGui import QPixmap

        dialog = QDialog(self)
        dialog.setWindowTitle(f"Origin 图预览 - {Path(path).name}")
        dialog.resize(960, 680)
        layout = QVBoxLayout(dialog)
        label = QLabel()
        pixmap = QPixmap(str(path))
        if pixmap.isNull():
            label.setText("无法加载图片")
        else:
            label.setPixmap(pixmap)
        scroll = QScrollArea()
        scroll.setWidget(label)
        scroll.setWidgetResizable(True)
        layout.addWidget(scroll)
        dialog.exec()

    def _info(self, text: str) -> None:
        self.status_label.setText(text)


def main() -> int:
    app = QApplication(sys.argv)
    window = MainWindow()
    if len(sys.argv) in (3,4) and sys.argv[1] == "--science-self-check":
        from science_ui.self_check import check
        return check(window, *sys.argv[2:])
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
