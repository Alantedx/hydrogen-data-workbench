"""Qt binding for workbook, folder and peak analyses."""
from pathlib import Path
import math
import tempfile
from PySide6.QtWidgets import QDialog, QVBoxLayout, QTableWidget, QTableWidgetItem, QDialogButtonBox, QLabel
from PySide6.QtCore import Qt
import special_export as jobs
from kissinger import KissingerScanItem, fit_kissinger, plot_kissinger
from qt_zero import collect


def parameters(parent, labels, headers, defaults):
    dialog = QDialog(parent)
    dialog.setWindowTitle(parent.category_combo.currentText())
    dialog.resize(620, 390)
    layout = QVBoxLayout(dialog)
    table = QTableWidget(len(labels), len(headers)+1)
    table.setHorizontalHeaderLabels(["数据源", *headers])
    table.setColumnWidth(0, 270)
    table.horizontalHeader().setStretchLastSection(True)
    for row, label in enumerate(labels):
        item = QTableWidgetItem(label)
        item.setFlags(item.flags() & ~Qt.ItemIsEditable)
        table.setItem(row, 0, item)
        for col, value in enumerate(defaults[row], 1):
            table.setItem(row, col, QTableWidgetItem(str(value)))
    layout.addWidget(table)
    error = QLabel()
    layout.addWidget(error)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    values = []

    def validate():
        try:
            values.clear()
            for row in range(len(labels)):
                pair = tuple(float(table.item(row, col).text()) for col in range(1, len(headers)+1))
                if not all(map(math.isfinite, pair)) or pair[0] <= (-273.15 if len(pair)==1 else 0):
                    raise ValueError
                if len(pair)==2 and pair[1] < (0 if headers[0].startswith("Peq") else -273.15):
                    raise ValueError
                values.append(pair)
            if headers[0].startswith("β") and len({p[0] for p in values}) != len(values):
                error.setText("升温速率不能重复")
                return
            dialog.accept()
        except ValueError:
            error.setText(f"请核对第 {row+1} 行的数值和单位")
    buttons.accepted.connect(validate)
    accepted = dialog.exec()
    dialog.deleteLater()
    return values if accepted else None


def prepare(parent, category, data):
    if category == jobs.CYCLE:
        return collect(parent, [(s.key, s.path.name, "吸氢" if s.kind == "x" else "放氢", s.block.df)
                                for s in data.sources], parent.mass_edit.text())
    if category == jobs.PCT:
        return parameters(parent, [s.display_name for s in data.sources], ["Peq (bar)", "半宽 (bar)"],
                          [s.suggest_peq() for s in data.sources])
    if category == jobs.KISS:
        if data and isinstance(data[0], KissingerScanItem):
            labels = [item.label for item in data]
            defaults = [
                (
                    f"{item.beta_c_per_min:g}" if item.beta_c_per_min is not None else "",
                    f"{item.tp_c:.2f}" if item.tp_c is not None else "",
                )
                for item in data
            ]
        else:
            labels = list(data)
            defaults = [("", "")] * len(labels)
        return parameters(parent, labels, ["β (℃/min)", "Tp (℃)"], defaults)
    rows = parameters(parent, data, ["温度 (℃)"], [("",)]*len(data))
    return dict(zip(data, (r[0] for r in rows))) if rows else None


def start(parent, category, paths):
    parent.category_combo.setCurrentText(category)
    parent._clear_data()
    token = parent._parse_id
    encoding = parent.encode_combo.currentText()
    threshold = parent.threshold_spin.value()
    parent.status_label.setText("读取中…")

    def loaded(data):
        if token != parent._parse_id:
            return
        inputs = None
        if category in (jobs.ACT, jobs.ISO, jobs.KISS):
            labels = (
                [item.label for item in data]
                if (category == jobs.KISS and data and isinstance(data[0], KissingerScanItem))
                else data
            )
            inputs = prepare(parent, category, data)
            if inputs is None:
                parent._info("已取消")
                return
            details = list(inputs.values()) if isinstance(inputs, dict) else inputs
        else:
            labels = [s.path.name if category == jobs.CYCLE else s.display_name for s in data.sources]
            details = [len((s.block if category == jobs.CYCLE else s).df) for s in data.sources]
            if getattr(data, "mass_mg", None):
                parent.mass_edit.setText(str(data.mass_mg))
        parent._special = data, inputs
        parent._file_paths = paths
        first = Path(paths[0])
        parent.source_label.setText(first.name)
        parent.name_edit.setText(first.stem + ("nihe" if category == jobs.ACT else "_" + category.replace("/", "_")))
        parent.outdir_label.setText(str(first.parent))
        table = parent.preview_table
        table.setHorizontalHeaderLabels(["来源", "温度 (℃)" if category in (jobs.ACT,jobs.ISO)
                                         else "β / Tp" if category == jobs.KISS else "行数", "状态"])
        table.setRowCount(len(labels))
        for row, name in enumerate(labels):
            detail = details[row]
            status_txt = "就绪"
            if category == jobs.KISS:
                detail = f"β={detail[0]:g}, Tp={detail[1]:.2f}℃"
                if data and isinstance(data[0], KissingerScanItem) and data[row].curve is not None:
                    status_txt = data[row].note or "自动提取"
            for col, value in enumerate((name, detail, status_txt)):
                table.setItem(row, col, QTableWidgetItem(str(value)))
        parent._sync_export_buttons()
        if category == jobs.KISS:
            try:
                curves = [item.curve if isinstance(item, KissingerScanItem) else None for item in data]
                fit = fit_kissinger(inputs, source_names=labels)
                if fit.valid:
                    preview_png = Path(tempfile.gettempdir()) / "hdw_kissinger_preview.png"
                    plot_kissinger(fit, preview_png, curves=curves, title=f"{first.stem} - Kissinger 预览")
                    parent._set_origin_preview(preview_png)
                    parent.capacity_label.setText("表观活化能 Ea")
                    parent.metric_labels["capacity"].setText(f"{fit.ea_kj_mol:.2f} kJ/mol")
                    ea_str = (
                        f"{fit.ea_kj_mol:.2f} ± {fit.ea_se_kj_mol:.2f} kJ/mol"
                        if math.isfinite(fit.ea_se_kj_mol)
                        else f"{fit.ea_kj_mol:.2f} kJ/mol"
                    )
                    parent.summary_label.setText(
                        f"Kissinger 预拟合完成\nEa = {ea_str}\nR² = {fit.r_squared:.5f}\n点击上方缩略图可查看大图"
                    )
            except Exception:
                pass
        parent._info(f"已加载 {len(labels)} 组数据")

    parent._run_in_background(lambda: jobs.scan(category, paths, encoding, threshold), loaded,
                              lambda exc: parent._info(str(exc)) if token == parent._parse_id else None)
