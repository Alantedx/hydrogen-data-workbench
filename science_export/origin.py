"""Only invoked on explicit request, after confirmation in the GUI."""
import math
import re
import pandas as pd
from origin_plotter import (OriginPlotter, _ORIGIN_PAGE_WORKBOOK, _ORIGIN_PAGE_GRAPH,
                            _ORIGIN_COL_X, _ORIGIN_COL_Y, _ORIGIN_PLOT_LINE_SYMBOL)


def _to_origin_rows(frame: pd.DataFrame) -> list[list[float | None]]:
    arr = frame.to_numpy(dtype=float)
    return [[None if not math.isfinite(v) else float(v) for v in row] for row in arr]


def _page_name(prefix: str, suffix: str = "") -> str:
    clean = re.sub(r"[^a-zA-Z0-9]", "", prefix) or "Spectra"
    if not clean[0].isalpha():
        clean = "S" + clean
    return (clean[:10] + suffix)[:13]


def write(result, target):
    if target.exists():
        raise FileExistsError("Origin 工程已存在，请使用新文件名")
    plotter = OriginPlotter()
    try:
        if not plotter.available:
            raise RuntimeError(plotter.error_msg)
        plotter._start_fresh_origin_project()
        app = plotter._app
        for key, frame in result.curves.items():
            sheet_name = _page_name(key)
            sheet = app.FindWorksheet(app.CreatePage(_ORIGIN_PAGE_WORKBOOK, sheet_name))
            sheet.Cols = len(frame.columns)
            if not sheet.SetData(_to_origin_rows(frame), 0, 0):
                raise RuntimeError("Origin 数据写入失败")
            labels = []
            for i, col in enumerate(frame):
                sheet.Columns.Item(i).Type = _ORIGIN_COL_Y if i else _ORIGIN_COL_X
                label = re.sub(r"[^a-zA-Z0-9_ +.-]", "_", f"{key} {col}")
                app.Execute(f'wks.col({i+1}).setLongName("{label}");')
                labels.append(label)
            layer = app.FindGraphLayer(app.CreatePage(_ORIGIN_PAGE_GRAPH, _page_name(key, "Fig"), "Origin"))
            legend = []
            residual_idx = None
            for i, col in enumerate(frame):
                if not i:
                    continue
                if col in ("residual", "obs_minus_calc"):
                    residual_idx = i
                    continue
                if col.endswith(("_lower_baseline", "_net_peak")):
                    continue
                data = app.NewDataRange()
                data.Add("X", sheet, 0, 0, -1, 0)
                data.Add("Y", sheet, 0, i, -1, i)
                layer.DataPlots.Add(data, _ORIGIN_PLOT_LINE_SYMBOL)
                style = plotter._apply_activation_point_style if i == 1 else plotter._apply_activation_fit_style
                style(layer, len(legend), len(legend))
                legend.append(labels[i])
            layer.Execute("rescale;")
            x = frame.iloc[:, 0].dropna()
            if result.mode == "xps" and not x.empty:
                layer.Execute(f"layer.x.from={x.max()};layer.x.to={x.min()};")
                layer.Execute('label -xb "Binding Energy (eV)";')
            else:
                layer.Execute('label -xb "2 Theta (deg)";')
            layer.Execute('label -yl "Intensity";')
            plotter._apply_legend_labels(layer, legend)

            if residual_idx is not None:
                res_layer = app.FindGraphLayer(app.CreatePage(_ORIGIN_PAGE_GRAPH, _page_name(key, "Res"), "Origin"))
                rdata = app.NewDataRange()
                rdata.Add("X", sheet, 0, 0, -1, 0)
                rdata.Add("Y", sheet, 0, residual_idx, -1, residual_idx)
                res_layer.DataPlots.Add(rdata, _ORIGIN_PLOT_LINE_SYMBOL)
                plotter._apply_activation_fit_style(res_layer, 0, 0)
                res_layer.Execute("rescale;")
                if result.mode == "xps" and not x.empty:
                    res_layer.Execute(f"layer.x.from={x.max()};layer.x.to={x.min()};")
                    res_layer.Execute('label -xb "Binding Energy (eV)";')
                else:
                    res_layer.Execute('label -xb "2 Theta (deg)";')
                res_layer.Execute('label -yl "Residual";')
                plotter._apply_legend_labels(res_layer, [labels[residual_idx]])

        if result.mode == "xrd":
            ticks = result.folder / f"{result.sample}_reflections.csv"
            if ticks.is_file():
                bragg = pd.read_csv(ticks)
                if not bragg.empty:
                    bsheet = app.FindWorksheet(app.CreatePage(_ORIGIN_PAGE_WORKBOOK, "Bragg"))
                    bsheet.Cols = len(bragg.columns)
                    bsheet.SetData(bragg.values.tolist(), 0, 0)
                    for i, col in enumerate(bragg.columns):
                        app.Execute(f'wks.col({i+1}).setLongName("{re.sub(r"[^a-zA-Z0-9_ .-]", "_", str(col))}");')
        app.Save(str(target))
        if not target.is_file() or not target.stat().st_size:
            raise RuntimeError("Origin 未生成工程文件")
        return target
    finally:
        plotter.close()
