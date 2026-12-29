from PySide6.QtWidgets import (QWidget, QFormLayout, QComboBox, QDoubleSpinBox,
                               QTableWidget, QHeaderView, QTableWidgetItem, QFileDialog)
from hdw_science.xps import load_xps_library
from controllers import xps_controller


class XpsPanel(QWidget):
    def __init__(self):
        super().__init__()
        self.lib = load_xps_library()
        form = QFormLayout(self)
        form.setContentsMargins(0,0,0,0)
        self.charge = QComboBox()
        self.charge.addItems(["自动 C 1s", "手动偏移", "不校正"])
        self.energy = QDoubleSpinBox()
        self.energy.setDecimals(3)
        self.energy.setSuffix(" eV")
        self.charge.currentIndexChanged.connect(self.set_charge)
        self.set_charge(0)
        self.background = QComboBox()
        self.background.addItems(["谱区默认", "Smart-Shirley", "线性"])
        form.addRow("荷电校正", self.charge)
        form.addRow("参考能量 / 偏移", self.energy)
        form.addRow("背景", self.background)
        self.table = QTableWidget(0,3)
        self.table.setHorizontalHeaderLabels(["扫描", "谱区", "模型"])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setMinimumHeight(110)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        form.addRow(self.table)

    def set_charge(self, i):
        self.energy.setRange(*((270,300) if not i else (-50,50)))
        self.energy.setValue(284.8 if not i else 0)
        self.energy.setEnabled(i != 2)

    def choose(self):
        return QFileDialog.getOpenFileNames(self, "同一样品的谱图", "",
            "XPS (*.vgd *.VGD *.xls *.xlsx *.txt *.csv *.xy);;所有文件 (*)")[0]

    def scan(self, paths):
        return xps_controller.scan(paths)

    def display(self, data):
        self.spectra = list(data.values())
        self.table.setRowCount(0)
        self.charge.setCurrentIndex(0 if "C1s" in data and not any(s.pre_shifted for s in self.spectra) else 2)
        for i, spec in enumerate(self.spectra):
            self.table.insertRow(i)
            self.table.setRowHeight(i, 39)
            self.table.setItem(i,0,QTableWidgetItem(spec.name))
            key, model = QComboBox(), QComboBox()
            key.addItems(["跳过", "Survey", *self.lib.regions])
            key.setCurrentText(spec.region_key or "跳过")
            def sync(text, box=model):
                box.clear()
                box.addItem("BIC 自动")
                if text in self.lib.regions:
                    box.addItems([m.name for m in self.lib.regions[text].models])
                box.setEnabled(text in self.lib.regions)
            key.currentTextChanged.connect(sync)
            sync(key.currentText())
            self.table.setCellWidget(i,1,key)
            self.table.setCellWidget(i,2,model)
        return None

    def task(self, root, name):
        selected, models = {}, {}
        for i, spec in enumerate(self.spectra):
            key = self.table.cellWidget(i,1).currentText()
            if key == "跳过":
                continue
            if key in selected:
                raise ValueError("不能重复选择同一谱区")
            selected[key] = spec
            model = self.table.cellWidget(i,2)
            if model.currentIndex() > 0:
                models[key] = model.currentText()
        mode = ["auto","manual","none"][self.charge.currentIndex()]
        if mode == "auto" and "C1s" in models:
            raise ValueError("自动校正需要自动选择 C 1s 模型")
        bg = [None,"smart_shirley","linear"][self.background.currentIndex()]
        energy = self.energy.value()
        return lambda: xps_controller.fit(selected,root,name,mode,energy,
                                          energy if mode=="auto" else 284.8,bg,models)
