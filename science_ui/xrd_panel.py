from pathlib import Path
from PySide6.QtWidgets import (QWidget,QFormLayout,QComboBox,QLineEdit,QPushButton,QCheckBox,
                               QTableWidget,QTableWidgetItem,QHeaderView,QFileDialog,
                               QInputDialog,QMessageBox,QHBoxLayout)
from PySide6.QtCore import Qt
from .backend_dialog import options
from controllers import xrd_controller as xrd
from hdw_science.xrd.phaselib import load_library


class XrdPanel(QWidget):
    def __init__(self,view):
        super().__init__()
        self.view = view
        form = QFormLayout(self)
        form.setContentsMargins(0,0,0,0)
        self.target = QLineEdit("Cu")
        self.target.setMaximumWidth(68)
        self.wave = QLineEdit("1.540593, 1.544414")
        self.span = QLineEdit()
        self.span.setPlaceholderText("起点, 终点")
        self.step = QLineEdit()
        self.step.setPlaceholderText("步长 (°)")
        self.dwell = QLineEdit()
        self.dwell.setPlaceholderText("CPS 停留时间 (s)")
        self.inst = QLineEdit()
        self.inst.setPlaceholderText("Cu Kα1/2 起始模板（未标定）")
        self.standard = QLineEdit()
        self.standard.setPlaceholderText("标样记录，未标定留空")
        self.mode = QComboBox()
        self.mode.addItems(["自动","关闭","已标定","唯象展宽"])
        self.uiso = QCheckBox("整体 Uiso")
        def fields(title,*items):
            row = QHBoxLayout()
            for item in items:
                row.addWidget(item)
            form.addRow(title,row)
        fields("靶材 / 波长 (Å)",self.target,self.wave)
        fields("2θ (°)",self.span,self.step,self.dwell)
        choose = QPushButton("仪器文件")
        choose.clicked.connect(self.choose_inst)
        fields(choose,self.inst,self.standard)
        check = QPushButton("条件预检")
        check.clicked.connect(self.check)
        fields("尺寸 / 应变",self.mode,self.uiso,check)
        self.table = QTableWidget(0,2)
        self.table.setHorizontalHeaderLabels(["物相 / 空间群","结构文件"])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setMinimumHeight(186)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.files = {}
        self.keys = []
        builtin = xrd.builtins()
        for key, entry in load_library().items():
            if entry.role == "standard":
                continue
            i = len(self.keys)
            self.keys.append(key)
            self.table.insertRow(i)
            self.table.setRowHeight(i,37)
            item = QTableWidgetItem(f"{key}  #{entry.sg_number}")
            item.setCheckState(Qt.Unchecked)
            self.table.setItem(i,0,item)
            b = QPushButton(builtin.get(key,"选择 CIF"))
            b.clicked.connect(lambda _,idx=i:self.choose_cif(idx))
            self.table.setCellWidget(i,1,b)
        form.addRow(self.table)

    def choose_cif(self,i):
        path = QFileDialog.getOpenFileName(self,"选择 CIF","","CIF (*.cif *.CIF)")[0]
        if path:
            self.files[self.keys[i]] = path
            self.table.cellWidget(i,1).setText(Path(path).name)
            self.table.item(i,0).setCheckState(Qt.Checked)

    def choose_inst(self):
        path = QFileDialog.getOpenFileName(self,"选择仪器参数","","仪器 (*.instprm *.prm *.ins *.inst)")[0]
        if path:
            self.inst.setText(path)
            self.standard.clear()

    def choose(self):
        path = QFileDialog.getOpenFileName(self,"衍射谱","","XRD (*.xy *.xye *.rasx *.raw *.fxye *.csv *.txt);;所有文件 (*)")[0]
        return [path] if path else []

    def scan(self,paths):
        return xrd.scan(paths[0])

    def display(self,data):
        self.path,info,preview = data
        self.span.setText(", ".join(map(str,info["two_theta_range_deg"] or [])))
        self.step.setText(f"{info['step_deg']:.9g}" if info["step_deg"] else "")
        if info["wavelength_A"]:
            self.wave.setText(", ".join(map(str,info["wavelength_A"])))
        self.view.source.setText(self.path.name+"  "+"；".join(info["notes"]))
        return preview

    def task(self,root,name,check=False):
        phases = {k:self.files.get(k) for i,k in enumerate(self.keys)
                  if self.table.item(i,0).checkState()==Qt.Checked}
        for key in phases:
            if not phases[key] and key not in xrd.builtins():
                raise ValueError(f"请为 {key} 提供 CIF")
        if "Mg2NiH4_HT" in phases and not phases["Mg2NiH4_HT"]:
            if QMessageBox.question(self,"结构核对","COD 1008288 实为 Mg₂NiD₄ 氘化物，不可直接作为 Mg₂NiH₄ 定量。仍使用？",
                                    QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:
                raise ValueError("请核对结构")
        def numbers(field):
            return [float(x) for x in field.text().replace("，",",").split(",")]
        dwell = float(self.dwell.text() or 0)
        if dwell and not 0 < dwell < float("inf"):
            raise ValueError("停留时间必须为正数")
        settings = dict(target=self.target.text(),wavelengths=numbers(self.wave),range=numbers(self.span),
                        step=float(self.step.text()),dwell=dwell or None,standard=self.standard.text().strip(),
                        instrument=self.inst.text(),mode=["auto","off","on","phenomenological"][self.mode.currentIndex()],
                        phases=phases,uiso=self.uiso.isChecked())
        backend = options()
        path = self.path
        return lambda:xrd.refine(path,root,name,settings,backend,check)

    def check(self):
        if not self.view.loaded:
            return
        try:
            job = self.task(Path(),self.view.name.text(),True)
        except ValueError as exc:
            QMessageBox.warning(self,"条件预检",str(exc))
            return
        self.view.job("核对中",job,lambda msg:QMessageBox.information(self,"预检",msg))

    def calibrate(self):
        files = self.choose()
        if not files:
            return
        key,ok = QInputDialog.getItem(self,"标样","确认标样与所用 COD 结构一致",["LaB6","Si"],0,False)
        if not ok:
            return
        path = Path(files[0])
        root = QFileDialog.getExistingDirectory(self,"标定输出目录")
        if root:
            custom,backend = self.inst.text(),options()
            def finished(dest):
                self.inst.setText(str(dest))
                self.standard.setText(key)
                self.view.app.status_label.setText(str(dest))
            self.view.job("仪器标定中",lambda:xrd.calibrate(path,root,path.stem+"_cal",key,custom,backend),finished)
