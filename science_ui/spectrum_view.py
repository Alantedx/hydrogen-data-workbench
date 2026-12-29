from pathlib import Path
import sys
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel,
                               QFileDialog, QComboBox, QLineEdit, QMessageBox)
from . import XPS
from science_export.pipeline import read_result
from origin_plotter import OriginPlotter, _find_origin_exe


class SpectrumView(QWidget):
    def __init__(self, app, category):
        super().__init__()
        self.app, self.category = app, category
        self.xps = category == XPS
        self.result = self.canvas = None
        self.loaded = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        def row():
            box = QHBoxLayout()
            layout.addLayout(box)
            return box

        def button(box, text, fn, primary=False):
            b = QPushButton(text)
            b.setObjectName("PrimaryBtn" if primary else "GhostBtn")
            b.clicked.connect(fn)
            box.addWidget(b)
            return b

        top = row()
        button(top, "选择谱图", self.choose, True)
        if self.xps:
            from .xps_panel import XpsPanel
            self.panel = XpsPanel()
            button(top, "谱图文件夹", self.folder)
        else:
            from .xrd_panel import XrdPanel
            self.panel = XrdPanel(self)
            button(top, "仪器标定", self.panel.calibrate)
        button(top, "打开结果", self.reopen)
        top.addStretch()
        self.source = QLabel("未选择文件")
        self.source.setWordWrap(True)
        layout.addWidget(self.source)
        layout.addWidget(self.panel)
        out = row()
        button(out, "输出目录", self.choose_output)
        self.root = QLineEdit()
        self.root.setPlaceholderText("输出目录")
        out.addWidget(self.root, 2)
        self.name = QLineEdit()
        self.name.setPlaceholderText("样品名称")
        out.addWidget(self.name, 1)
        actions = row()
        self.start = button(actions,"开始拟合" if self.xps else "开始精修",self.run,True)
        self.excel = button(actions,"导出 Excel",lambda: self.export(False))
        self.origin = button(actions,"导出 Origin",lambda: self.export(True))
        self.select = QComboBox()
        self.select.currentTextChanged.connect(self.draw)
        actions.addWidget(self.select,1)
        self.chart = QVBoxLayout()
        layout.addLayout(self.chart,1)
        self._reopened = False
        self.clear()

    def clear(self):
        self.result = None
        self.start.setEnabled(self.loaded)
        self.excel.setEnabled(False)
        self.origin.setEnabled(False)
        self.select.clear()
        if self.canvas:
            self.chart.removeWidget(self.canvas)
            self.canvas.deleteLater()
            self.canvas = None

    def choose_output(self):
        path = QFileDialog.getExistingDirectory(self,"选择输出目录")
        if path:
            self.root.setText(path)

    def folder(self):
        path = QFileDialog.getExistingDirectory(self,"选择谱图文件夹")
        if path:
            self.load([path])

    def choose(self):
        paths = self.panel.choose()
        if paths:
            self.load(paths)

    def load(self, paths):
        self.loaded = False
        self.clear()
        path = Path(paths[0])
        self.source.setText("、".join(Path(p).name for p in paths))
        self.name.setText(path.stem)
        if not self.root.text() or self._reopened:
            self.root.setText(str(path.parent))
            self._reopened = False
        self.job("解析中",lambda: self.panel.scan(paths),self.scanned)

    def scanned(self, data):
        self.panel.show()
        raw = self.panel.display(data)
        self.loaded = True
        self.start.setEnabled(True)
        if raw:
            self.show_result(raw, preview=True)

    def job(self, text, fn, callback):
        app = self.app
        app.centralWidget().setEnabled(False)
        app.menuWidget().setEnabled(False)
        app.status_label.setText(text)
        def finish(value):
            app.centralWidget().setEnabled(True)
            app.menuWidget().setEnabled(True)
            app.status_label.setText("就绪")
            try:
                if isinstance(value,Exception):
                    raise value
                callback(value)
            except Exception as exc:
                app.status_label.setText(str(exc))
                if getattr(exc,"backend_missing",False):
                    from .backend_dialog import missing
                    missing(self,str(exc))
                else:
                    QMessageBox.warning(self,"分析提示",str(exc))
        app._run_in_background(fn,finish,finish)

    def run(self):
        try:
            if not self.root.text().strip():
                raise ValueError("请选择输出目录")
            task = self.panel.task(Path(self.root.text()),self.name.text().strip())
        except Exception as exc:
            QMessageBox.warning(self,"参数检查",str(exc))
            return
        self.clear()
        self.job("正在分析…",task,self.show_result)

    def reopen(self):
        path = QFileDialog.getOpenFileName(self,"选择结果 JSON","","结果 (*_result.json)")[0]
        if path:
            self.job("读取结果",lambda: read_result(path),self.opened)

    def opened(self,result):
        if (result.mode == "xps") != self.xps:
            raise ValueError("请切换到对应工作流")
        self.loaded = False
        self.clear()
        self.panel.hide()
        self.source.setText(str(result.folder))
        self.name.setText(result.sample)
        self.root.setText(str(result.folder.parent))
        self._reopened = True
        self.show_result(result, reopened=True)

    def show_result(self, result, preview=False, reopened=False):
        self.result = result
        self.select.clear()
        self.select.addItems(list(result.curves))
        if not preview:
            self.excel.setEnabled(True)
            self.origin.setEnabled(sys.platform=="win32" and bool(_find_origin_exe()))
            self.app.right_outdir.setText(str(result.folder))
            self.app.right_name.setText(result.sample)
            if not reopened:
                self.app._record_run(self.category,"完成",result.folder)
            self.app.status_label.setText(f"分析结果：{result.folder}")
        else:
            self.app.status_label.setText("原始谱图预览")

    def draw(self,key):
        if not key:
            return
        from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
        from hdw_science.plotting import figure
        if self.canvas:
            self.chart.removeWidget(self.canvas)
            self.canvas.deleteLater()
        self.canvas = FigureCanvasQTAgg(figure(self.result,key))
        self.canvas.setMinimumSize(300,300)
        self.chart.addWidget(self.canvas)
        meta = self.result.meta
        info = meta.get("regions",{}).get(key)
        if info:
            lines = [key, info["selected_model"], f"R²  {info['r2']}    BIC  {info['bic']}",
                     f"荷电偏移  {meta['charge_calibration']['shift_eV']} eV"]
            lines += [f"{s['label']}   {s['area_percent']['value']}%" for s in info["states"]]
            lines += info["warnings"] + [info["caveat"]]
        elif "fit" in meta:
            lines = [f"Rwp  {meta['fit']['Rwp_percent']}%", f"GOF  {meta['fit']['GOF']}"]
            for phase, data in meta["phases"].items():
                wt = data.get("wt_fraction",{}).get("value")
                lines.append(f"{phase}   {wt:.3f} wt%" if wt is not None else phase)
            lines += meta["checks"]["warnings"]
        else:
            lines = [key, f"{len(self.result.curves[key])} 点"]
        self.app.summary_label.setText("\n".join(lines))

    def export(self,origin):
        from science_export import excel, origin as com
        result = self.result
        suffix = ".opju" if origin else ".xlsx"
        path = QFileDialog.getSaveFileName(self,"另存为",str(result.folder/(result.sample+suffix)),
                                            f"文件 (*{suffix})")[0]
        if not path:
            return
        target = Path(path).with_suffix(suffix)
        if origin:
            if not self.app._confirm_origin():
                return
            target = OriginPlotter._origin_project_path(target)
        if target.exists():
            QMessageBox.warning(self,"保护已有文件","请指定未使用的文件名。")
            return
        self.job("导出中", lambda: (com if origin else excel).write(result,target),
                 lambda p: self.app.status_label.setText(f"已导出：{p}"))
