"""Only invoked on explicit request, after confirmation in the GUI."""
import re
from origin_plotter import (OriginPlotter, _ORIGIN_PAGE_WORKBOOK, _ORIGIN_PAGE_GRAPH,
                            _ORIGIN_COL_X, _ORIGIN_COL_Y, _ORIGIN_PLOT_LINE_SYMBOL)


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
            sheet = app.FindWorksheet(app.CreatePage(_ORIGIN_PAGE_WORKBOOK, "Spectra"))
            sheet.Cols = len(frame.columns)
            if not sheet.SetData(frame.to_numpy(float).tolist(), 0, 0):
                raise RuntimeError("Origin 数据写入失败")
            labels = []
            for i, col in enumerate(frame):
                sheet.Columns.Item(i).Type = _ORIGIN_COL_Y if i else _ORIGIN_COL_X
                label = re.sub(r"[^a-zA-Z0-9_ +.-]", "_", f"{key} {col}")
                app.Execute(f'wks.col({i+1}).setLongName("{label}");')
                labels.append(label)
            layer = app.FindGraphLayer(app.CreatePage(_ORIGIN_PAGE_GRAPH, "", "Origin"))
            legend = []
            for i, col in enumerate(frame):
                if not i or col.endswith(("_lower_baseline","_net_peak")) or col in ("residual", "obs_minus_calc"):
                    continue
                data = app.NewDataRange()
                data.Add("X", sheet, 0, 0, -1, 0)
                data.Add("Y", sheet, 0, i, -1, i)
                layer.DataPlots.Add(data, _ORIGIN_PLOT_LINE_SYMBOL)
                style = plotter._apply_activation_point_style if i == 1 else plotter._apply_activation_fit_style
                style(layer, len(legend), len(legend))
                legend.append(labels[i])
            layer.Execute("rescale;")
            if result.mode == "xps":
                x = frame.iloc[:,0]
                layer.Execute(f"layer.x.from={x.max()};layer.x.to={x.min()};")
                layer.Execute('label -xb "Binding Energy (eV)";')
            else:
                layer.Execute('label -xb "2 Theta (deg)";')
            layer.Execute('label -yl "Intensity";')
            plotter._apply_legend_labels(layer, legend)
        app.Save(str(target))
        if not target.is_file() or not target.stat().st_size:
            raise RuntimeError("Origin 未生成工程文件")
        return target
    finally:
        plotter.close()
