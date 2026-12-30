"""Dedicated analysis jobs. No GUI calls on worker threads."""
from pathlib import Path
from shutil import copyfile
from openpyxl import load_workbook
from activation_energy import process_activation_energy_workbook
from cycle_performance import process_cycle_sources, scan_cycle_folder, write_cycle_performance_excel
from pct_vanthoff import run_pct_vanthoff, scan_pct_folder, PeqRow
from kissinger import (
    KissingerScanItem,
    fit_kissinger,
    plot_kissinger,
    scan_kissinger_sources,
    write_kissinger_excel,
)
from isothermal_kinetics import fit_arrhenius, fit_jmak, judge_sharp_jones_batch, write_kinetics_excel
from export_guard import staged_excel
from origin_plotter import OriginPlotter

ACT = "放氢活化能"
ISO = "等温动力学"
CYCLE = "循环性能"
PCT = "PCT/Van't Hoff"
KISS = "Kissinger活化能"
BASIC = ("吸氢", "放氢", "TPD")


def scan(category, paths, encoding, threshold):
    if category in (ACT, ISO):
        book = load_workbook(paths[0], read_only=True)
        try:
            return book.sheetnames
        finally:
            book.close()
    if category == KISS:
        return scan_kissinger_sources(paths, encoding=encoding, min_rows=threshold)
    scanner = scan_cycle_folder if category == CYCLE else scan_pct_folder
    result = scanner(paths[0], encoding=encoding, min_rows=threshold)
    if result.has_blocking_errors or not result.sources:
        raise ValueError(f"无可用数据或命名冲突：{result.naming_errors} {getattr(result, 'conflicts', '')}")
    return result


def _do_isothermal_export(
    source_path: str,
    temperatures: dict[str, float],
    output_path: Path,
) -> Path:
    from openpyxl import load_workbook

    workbook = load_workbook(source_path)
    results = []
    batches = []
    try:
        for ws in workbook.worksheets:
            if ws.title not in temperatures:
                raise ValueError(f"缺少温度: {ws.title}")
            times: list[float] = []
            capacities: list[float] = []
            for row in ws.iter_rows(min_row=1, max_col=2, values_only=True):
                time_value, capacity = row
                if isinstance(time_value, (int, float)) and isinstance(capacity, (int, float)):
                    times.append(float(time_value))
                    capacities.append(float(capacity))
            if not capacities:
                raise ValueError(f"工作表 {ws.title} 没有数值数据")
            max_capacity = max(capacities)
            if max_capacity <= 0:
                raise ValueError(f"工作表 {ws.title} 最大容量必须为正")
            alphas = [capacity / max_capacity for capacity in capacities]
            temperature_c = temperatures[ws.title]
            results.append(
                fit_jmak(times, alphas, temperature_c=temperature_c)
            )
            batches.append((temperature_c, times, alphas))
    finally:
        workbook.close()
    if any(not fit.valid for fit in results):
        raise ValueError("部分工作表没有足够的有效 JMAK 拟合点")
    arrhenius = fit_arrhenius(results)
    sharp_jones = judge_sharp_jones_batch(batches)
    write_kinetics_excel(results, arrhenius, sharp_jones, output_path)
    return output_path


def export(category, paths, data, inputs, mass, output, expected, origin):
    warnings = []
    png_path = None
    metric_value = None
    kiss_fit = None
    kiss_curves = None
    with staged_excel(output, expected) as stage:
        if category == CYCLE:
            zeros = {k:v[0] for k,v in inputs.items()}
            masses = {k:v[1] for k,v in inputs.items()}
            processed = process_cycle_sources(data.sources, zeros, masses)
            write_cycle_performance_excel(processed, data, stage)
            warnings = data.missing_names
        elif category == PCT:
            rows = [PeqRow(src.temperature_c, src.direction, *pair)
                    for src, pair in zip(data.sources, inputs, strict=True)]
            warnings = run_pct_vanthoff(data, rows, stage, mass_mg=float(mass)).warnings
        elif category == KISS:
            items = data if (isinstance(data, list) and data and isinstance(data[0], KissingerScanItem)) else []
            source_names = [it.label for it in items] if items else (list(data) if isinstance(data, list) else None)
            kiss_curves = [it.curve for it in items] if items else None
            kiss_fit = fit_kissinger(inputs, source_names=source_names)
            if not kiss_fit.valid:
                raise ValueError("Kissinger 拟合无效，请核对峰温与升温速率")
            write_kissinger_excel(kiss_fit, stage, curves=kiss_curves)
            metric_value = kiss_fit.ea_kj_mol
        elif category == ISO:
            _do_isothermal_export(paths[0], inputs, stage)
        elif category == ACT:
            source = stage.parent / "source.xlsx"
            if source == stage:
                source = stage.parent / "input.xlsx"
            copyfile(paths[0], source)
            result = process_activation_energy_workbook(source, inputs)
            if result.output_path != stage:
                result.output_path.replace(stage)
        else:
            raise ValueError(category)
    if category == KISS and kiss_fit is not None:
        out_p = Path(output)
        png_path = plot_kissinger(
            kiss_fit,
            out_p.with_name(f"{out_p.stem}_kissinger.png"),
            curves=kiss_curves,
            title=f"{out_p.stem} - Kissinger 活化能",
        )
        if origin:
            plotter = OriginPlotter()
            try:
                if not plotter.available:
                    raise RuntimeError(plotter.error_msg)
                graph = plotter.create_kissinger_graph(
                    kiss_fit,
                    curves=kiss_curves,
                    title=f"{out_p.stem} - Kissinger 活化能",
                    output_path=output,
                )
                if not graph or not Path(graph.path).is_file():
                    raise RuntimeError("项目未生成")
            except Exception as exc:
                raise RuntimeError(f"Excel 已保存到 {output}，Origin 失败：{exc}") from exc
            finally:
                plotter.close()
    if category == ACT and origin:
        plotter = OriginPlotter()
        try:
            if not plotter.available:
                raise RuntimeError(plotter.error_msg)
            graph = plotter.create_activation_energy_graph(
                result.sheet_results, title=f"{Path(paths[0]).stem} - 放氢活化能", output_path=output)
            if not graph or not Path(graph.path).is_file():
                raise RuntimeError("项目未生成")
        except Exception as exc:
            raise RuntimeError(f"Excel 已保存到 {output}，Origin 失败：{exc}") from exc
        finally:
            plotter.close()
    return png_path, metric_value, warnings
