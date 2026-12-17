"""Modal per-source zero selection on the Qt thread."""
from math import isfinite
from PySide6.QtWidgets import (QDialog, QLineEdit, QLabel, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QHBoxLayout, QHeaderView)
from zero_math import _build_zero_point_preview, calculate_zero_point_capacity_preview


def collect(parent, items, mass):
    drafts, settings = {}, {}
    index = 0
    while index < len(items):
        key, label, category, df = items[index]
        pressure = df["HP_bar" if category == "吸氢" else "LP_bar"]
        axis = df["Reactor_C" if category == "TPD" else "Time_min"]
        end, values, xs = _build_zero_point_preview(pressure, axis)
        default = str(pressure.iloc[max(0, end - 1)])
        zero_text, mass_text = drafts.get(key, (default, mass))
        dialog = QDialog(parent)
        dialog.setWindowTitle(f"{index+1}/{len(items)}  {label} · {category}零点")
        dialog.resize(540, min(940, int(parent.screen().availableGeometry().height() * .88)))
        layout = QVBoxLayout(dialog)
        table = QTableWidget(len(values), 2)
        table.setHorizontalHeaderLabels(["反应器温度 (℃)" if category == "TPD" else "时间 (min)", "压力 (bar)"])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.verticalHeader().setDefaultSectionSize(22)
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        for row, (x, y) in enumerate(zip(xs, values)):
            table.setItem(row, 0, QTableWidgetItem(f"{x:g}"))
            table.setItem(row, 1, QTableWidgetItem(str(y)))
        layout.addWidget(table)
        fields = QHBoxLayout()
        zero, weight = QLineEdit(zero_text), QLineEdit(mass_text)
        table.cellClicked.connect(lambda r, c: zero.setText(str(values.iloc[r])))
        for title, entry in (("零点 (bar)", zero), ("质量 (mg)", weight)):
            fields.addWidget(QLabel(title))
            fields.addWidget(entry)
        layout.addLayout(fields)
        preview = QLabel()
        layout.addWidget(preview)
        actions = QHBoxLayout()
        back, cancel, ok = (QPushButton(x) for x in ("返回上一数据", "取消", "确认"))
        back.setEnabled(index > 0)
        back.clicked.connect(lambda: dialog.done(2))
        cancel.clicked.connect(dialog.reject)
        ok.clicked.connect(dialog.accept)
        ok.setDefault(True)
        for button in (back, cancel, ok):
            actions.addWidget(button)
        layout.addLayout(actions)

        def refresh():
            try:
                z, m = float(zero.text()), float(weight.text())
                if not isfinite(z) or not isfinite(m) or m <= 0:
                    raise ValueError
                cap = calculate_zero_point_capacity_preview(
                    pressure, zero_point=z, mass_mg=m, temp_data=df["Temp_C"],
                    reactor_data=df["Reactor_C"], mode="absorption" if category == "吸氢" else "desorption")
                if not isfinite(cap.max()):
                    raise ValueError
                preview.setText(f"最大{'吸' if category == '吸氢' else '放'}氢量  {cap.max():.5f} wt%")
                ok.setEnabled(True)
            except (ValueError, OverflowError):
                ok.setEnabled(False)
                preview.setText("请检查零点、质量和数据。")

        zero.textChanged.connect(refresh)
        weight.textChanged.connect(refresh)
        refresh()
        action = dialog.exec()
        drafts[key] = zero.text(), weight.text()
        dialog.deleteLater()
        if action == 2:
            index -= 1
        elif action == QDialog.Accepted:
            settings[key] = float(zero.text()), weight.text()
            index += 1
        else:
            return None
    return settings
