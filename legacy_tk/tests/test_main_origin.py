"""Tests for GUI worker orchestration around Origin export."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from main import (
    HydrogenApp,
    _ACTIVATION_ENERGY_CATEGORY,
    _DESORPTION_CATEGORY,
    _flatten_tpd_capacity_after_peak,
    _tpd_leading_source_count,
)
from cycle_performance import CycleFolderScan, CycleSource
from parser import DataBlock


class _Var:
    def __init__(self, value=None):
        self.value = value

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


class _Button:
    def __init__(self):
        self.config = {}

    def configure(self, **_kwargs):
        self.config.update(_kwargs)


class _Widget:
    def __init__(self):
        self.visible = True
        self.config = {}

    def configure(self, **kwargs):
        self.config.update(kwargs)

    def grid(self, *_args, **_kwargs):
        self.visible = True

    def grid_remove(self):
        self.visible = False


class _Root:
    def wait_window(self, _window):
        pass


def test_do_write_excel_passes_ui_time_range_to_origin_plot(tmp_path):
    """The selected UI time range should become the Origin x-axis end."""
    app = object.__new__(HydrogenApp)
    app.engine = MagicMock()

    block = MagicMock()
    block.df = pd.DataFrame({"Time_min": [0.0, 1.0], "LP_bar": [1.0, 1.2]})

    with patch("main.write_to_excel") as write_excel:
        with patch("main.append_fit_parameters_to_excel") as append_fit:
            with patch.object(app, "_do_origin_plot", return_value=({}, {})) as origin_plot:
                app._do_write_excel(
                    blocks=[block],
                    out_path=tmp_path / "result.xlsx",
                    category="放氢",
                    include_origin=True,
                    zero_point=None,
                    mass="157",
                    graph_x_axis_to=30,
                )

    write_excel.assert_called_once()
    append_fit.assert_not_called()
    origin_plot.assert_called_once()
    call_kwargs = origin_plot.call_args.kwargs
    assert call_kwargs["params"]["MASS"] == "157"
    assert {"LP_VOL_ML", "SMALL_VOL_ML", "LARGE_VOL_ML"} <= set(call_kwargs["params"])
    assert call_kwargs["x_axis_to"] == 30


def test_do_export_activation_energy_starts_excel_workflow_without_blocks_or_outdir(tmp_path):
    """Activation-energy exports are driven by a selected Excel workbook, not TXT blocks."""
    app = object.__new__(HydrogenApp)
    source = tmp_path / "source.xlsx"
    app.var_category = _Var(_ACTIVATION_ENERGY_CATEGORY)
    app.activation_excel_path = str(source)
    app.activation_temperatures = {"100C": 100.0}
    app.activation_sheet_names = ["100C"]
    app.var_status = _Var()
    app.btn_excel = _Button()
    app.btn_origin = _Button()
    app.root = _Root()

    worker_instances = []

    class FakeWorker:
        def __init__(self, *args, **kwargs):
            self.args = args
            self.kwargs = kwargs
            worker_instances.append(self)

        def start(self):
            pass

    with patch("main._read_excel_sheet_names", return_value=["100C"]):
        with patch("main.Worker", FakeWorker):
            app._do_export(include_origin=True)

    worker_args = worker_instances[0].kwargs["args"]
    assert worker_instances[0].kwargs["task_func"] == app._do_activation_energy_export
    assert worker_args == (str(source), {"100C": 100.0}, True)


def test_do_activation_energy_export_writes_workbook_and_origin_graph(tmp_path):
    """Excel+Origin activation-energy export should plot the processed sheet results."""
    app = object.__new__(HydrogenApp)
    source = tmp_path / "source.xlsx"
    output = tmp_path / "sourcenihe.xlsx"
    sheet_results = [SimpleNamespace(sheet_name="100C", fit_points=[(0.0, -1.0), (1.0, 0.2)])]
    result = SimpleNamespace(output_path=output, sheet_results=sheet_results)
    plotter = MagicMock()
    plotter.available = True
    plotter.error_msg = ""

    with patch("main.process_activation_energy_workbook", return_value=result) as process:
        with patch("main.OriginPlotter", return_value=plotter):
            returned = app._do_activation_energy_export(str(source), {"100C": 100.0}, True)

    assert returned == result
    process.assert_called_once_with(str(source), {"100C": 100.0})
    plotter.create_activation_energy_graph.assert_called_once_with(
        sheet_results,
        title="source - 放氢活化能",
        output_path=output.with_suffix(""),
    )
    plotter.close.assert_called_once()


def test_select_activation_excel_button_switches_category_before_opening_dialog(tmp_path):
    """The dedicated Excel button should enter the activation-energy workflow directly."""
    app = object.__new__(HydrogenApp)
    app.var_category = _Var("放氢")
    app.lbl_range = _Widget()
    app.time_frame = _Widget()
    app.temperature_frame = _Widget()
    app.btn_select_files = _Button()
    app.btn_excel = _Button()
    app.btn_origin = _Button()
    app.activation_excel_path = ""
    app._set_preview_mode = MagicMock()

    source = tmp_path / "source.xlsx"
    with patch("main.filedialog.askopenfilename", return_value=str(source)):
        with patch.object(app, "_start_activation_workbook") as start_activation:
            app._on_select_activation_excel()

    assert app.var_category.get() == _ACTIVATION_ENERGY_CATEGORY
    assert app.lbl_range.visible is False
    assert app.time_frame.visible is False
    assert app.temperature_frame.visible is False
    start_activation.assert_called_once_with(str(source))


def test_activation_category_hides_time_and_temperature_range_controls():
    """Activation-energy mode should not show time range or TPD cutoff selectors."""
    app = object.__new__(HydrogenApp)
    app.var_category = _Var(_ACTIVATION_ENERGY_CATEGORY)
    app.lbl_range = _Widget()
    app.time_frame = _Widget()
    app.temperature_frame = _Widget()
    app.btn_select_files = _Button()
    app.btn_excel = _Button()
    app.btn_origin = _Button()
    app.activation_excel_path = ""
    app._set_preview_mode = MagicMock()

    app._on_category_changed()

    assert app.lbl_range.visible is False
    assert app.time_frame.visible is False
    assert app.temperature_frame.visible is False
    assert app.btn_select_files.config["state"] == "disabled"


def test_do_origin_plot_enables_boltzmann_fit_and_category_y_axis_direction(tmp_path):
    """Both categories fit; dehydrogenation uses reversed Origin axis, absorption does not."""
    app = object.__new__(HydrogenApp)
    app.engine = MagicMock()
    df = pd.DataFrame(
        {
            "Time_min": [0.0, 1.0, 2.0],
            "H2_total_wt": [0.0, 0.8, 1.6],
        }
    )
    app.engine.apply.return_value = SimpleNamespace(df=df, warnings=[])

    block = MagicMock()
    block.df = df
    block.block_index = 1
    block.metadata = {"sample_name": "sample", "_source_stem": "source-file"}

    plotter = MagicMock()
    plotter.available = True
    plotter.error_msg = ""
    plotter.create_graph.return_value = SimpleNamespace(
        fit_parameters=[],
        fitted_y_values=[],
    )

    app._do_origin_plot(
        [block],
        tmp_path / "result.xlsx",
        "放氢",
        params={"MASS": "157"},
        plotter=plotter,
        x_axis_to=60,
    )

    plotter.create_graph.assert_called_once()
    assert plotter.create_graph.call_args.kwargs["apply_boltzmann_fit"] is True
    assert plotter.create_graph.call_args.kwargs["reverse_y_axis"] is True
    assert plotter.create_graph.call_args.kwargs["show_legend"] is True
    assert plotter.create_graph.call_args.kwargs["legend_labels"] == ["source-file"]

    plotter.reset_mock()
    app._do_origin_plot(
        [block],
        tmp_path / "result.xlsx",
        "吸氢",
        params={"MASS": "157"},
        plotter=plotter,
        x_axis_to=60,
    )

    plotter.create_graph.assert_called_once()
    kwargs = plotter.create_graph.call_args.kwargs
    assert kwargs["apply_boltzmann_fit"] is True
    assert kwargs["reverse_y_axis"] is False
    assert kwargs["y_axis_title"] == "Hydrogenaton (wt%)"
    assert kwargs["show_legend"] is True
    assert kwargs["legend_labels"] == ["source-file"]


def test_do_origin_plot_combines_multiple_files_in_one_origin_graph(tmp_path):
    """Multiple selected TXT files should become multiple curves in one Origin graph."""
    app = object.__new__(HydrogenApp)
    app.engine = MagicMock()
    df_a = pd.DataFrame({"Time_min": [0.0, 1.0], "H2_total_wt": [0.0, 0.8]})
    df_b = pd.DataFrame({"Time_min": [0.0, 2.0], "H2_total_wt": [0.0, 1.2]})
    app.engine.apply.side_effect = [
        SimpleNamespace(df=df_a, warnings=[]),
        SimpleNamespace(df=df_b, warnings=[]),
    ]

    block_a = DataBlock(
        metadata={"sample_name": "sample-a", "_source_stem": "file-a"},
        df=df_a,
        block_index=10,
        raw_header="",
        warnings=[],
    )
    block_b = DataBlock(
        metadata={"sample_name": "sample-b", "_source_stem": "file-b"},
        df=df_b,
        block_index=11,
        raw_header="",
        warnings=[],
    )

    plotter = MagicMock()
    plotter.available = True
    plotter.error_msg = ""
    plotter.create_multi_curve_graph.return_value = SimpleNamespace(
        curve_fit_parameters={10: [("模型", "Boltzmann")]},
        curve_fitted_y_values={10: [0.0, 0.8]},
    )

    fit_tables, fitted_y_values = app._do_origin_plot(
        [block_a, block_b],
        tmp_path / "multi.xlsx",
        "吸氢",
        params={"MASS": "157"},
        plotter=plotter,
        x_axis_to=60,
    )

    plotter.create_graph.assert_not_called()
    plotter.create_multi_curve_graph.assert_called_once()
    kwargs = plotter.create_multi_curve_graph.call_args.kwargs
    curves = kwargs["curves"]
    assert [curve.label for curve in curves] == ["file-a", "file-b"]
    assert [curve.block_index for curve in curves] == [10, 11]
    assert kwargs["apply_boltzmann_fit"] is True
    assert kwargs["reverse_y_axis"] is False
    assert kwargs["show_legend"] is True
    assert fit_tables == {10: [("模型", "Boltzmann")]}
    assert fitted_y_values == {10: [0.0, 0.8]}


def test_do_origin_plot_uses_block_specific_mass_for_each_curve(tmp_path):
    """Origin plotting formulas should use each TXT file's own mass override."""
    app = object.__new__(HydrogenApp)
    app.engine = MagicMock()
    df_a = pd.DataFrame({"Time_min": [0.0, 1.0], "H2_total_wt": [0.0, 0.8]})
    df_b = pd.DataFrame({"Time_min": [0.0, 2.0], "H2_total_wt": [0.0, 1.2]})
    app.engine.apply.side_effect = [
        SimpleNamespace(df=df_a, warnings=[]),
        SimpleNamespace(df=df_b, warnings=[]),
    ]

    block_a = DataBlock(
        metadata={"sample_name": "sample-a", "_source_stem": "file-a", "_export_mass_mg": "111"},
        df=df_a,
        block_index=10,
        raw_header="",
        warnings=[],
    )
    block_b = DataBlock(
        metadata={"sample_name": "sample-b", "_source_stem": "file-b", "_export_mass_mg": "222"},
        df=df_b,
        block_index=11,
        raw_header="",
        warnings=[],
    )

    plotter = MagicMock()
    plotter.available = True
    plotter.error_msg = ""
    plotter.create_multi_curve_graph.return_value = SimpleNamespace(
        curve_fit_parameters={},
        curve_fitted_y_values={},
    )

    app._do_origin_plot(
        [block_a, block_b],
        tmp_path / "multi.xlsx",
        "鍚告阿",
        params={"MASS": "157"},
        plotter=plotter,
        x_axis_to=60,
    )

    assert [call.kwargs["params"] for call in app.engine.apply.call_args_list] == [
        {"MASS": "111"},
        {"MASS": "222"},
    ]


def test_do_write_excel_appends_origin_fit_parameters_and_fitted_y(tmp_path):
    """Origin Boltzmann fit parameters and fitted y should be appended to Excel."""
    app = object.__new__(HydrogenApp)
    app.engine = MagicMock()
    block = MagicMock()
    block.df = pd.DataFrame({"Time_min": [0.0, 1.0], "LP_bar": [1.0, 1.2]})
    fit_tables = {1: [("模型", "Boltzmann"), ("A1", "-1.7787 ± 0.04439")]}
    fitted_y_values = {1: [0.0967338, 1.40256]}

    with patch("main.write_to_excel") as write_excel:
        with patch("main.append_fit_parameters_to_excel") as append_fit:
            with patch.object(app, "_do_origin_plot", return_value=(fit_tables, fitted_y_values)):
                app._do_write_excel(
                    blocks=[block],
                    out_path=tmp_path / "result.xlsx",
                    category="放氢",
                    include_origin=True,
                    zero_point=None,
                    mass="157",
                    graph_x_axis_to=30,
                )

    write_excel.assert_called_once()
    append_fit.assert_called_once_with(
        [block],
        tmp_path / "result.xlsx",
        fit_tables,
        fitted_y_values,
        fitted_y_header="拟合后放氢量",
    )

def test_do_write_excel_appends_extended_fitted_time_when_available(tmp_path):
    """Extended fit x-values should be forwarded to the Excel writer."""
    app = object.__new__(HydrogenApp)
    app.engine = MagicMock()
    block = MagicMock()
    block.df = pd.DataFrame({"Time_min": [0.0, 1.0], "LP_bar": [1.0, 1.2]})
    fit_tables = {1: [("妯″瀷", "Boltzmann")]}
    fitted_y_values = {1: [0.0, 0.5, 0.9]}
    fitted_x_values = {1: [0.0, 1.0, 2.0]}

    def fake_origin_plot(*_args, **_kwargs):
        app._last_fitted_x_values = fitted_x_values
        return fit_tables, fitted_y_values

    with patch("main.write_to_excel"):
        with patch("main.append_fit_parameters_to_excel") as append_fit:
            with patch.object(app, "_do_origin_plot", side_effect=fake_origin_plot):
                app._do_write_excel(
                    blocks=[block],
                    out_path=tmp_path / "result.xlsx",
                    category="鏀炬阿",
                    include_origin=True,
                    zero_point=None,
                    mass="157",
                    graph_x_axis_to=30,
                )

    append_fit.assert_called_once()
    assert append_fit.call_args.args[:4] == (
        [block],
        tmp_path / "result.xlsx",
        fit_tables,
        fitted_y_values,
    )
    assert append_fit.call_args.kwargs["fitted_x_values"] == fitted_x_values


def test_do_write_excel_appends_absorption_fit_with_absorption_header(tmp_path):
    """Absorption fitted y should be appended with an absorption-specific header."""
    app = object.__new__(HydrogenApp)
    app.engine = MagicMock()
    block = MagicMock()
    block.df = pd.DataFrame({"Time_min": [0.0, 1.0], "HP_bar": [1.0, 0.6]})
    fit_tables = {1: [("模型", "Boltzmann")]}
    fitted_y_values = {1: [0.0, 0.4]}

    with patch("main.write_to_excel"):
        with patch("main.append_fit_parameters_to_excel") as append_fit:
            with patch.object(app, "_do_origin_plot", return_value=(fit_tables, fitted_y_values)):
                app._do_write_excel(
                    blocks=[block],
                    out_path=tmp_path / "result.xlsx",
                    category="吸氢",
                    include_origin=True,
                    zero_point=None,
                    mass="157",
                    graph_x_axis_to=30,
                )

    append_fit.assert_called_once_with(
        [block],
        tmp_path / "result.xlsx",
        fit_tables,
        fitted_y_values,
        fitted_y_header="拟合后吸氢量",
    )


def test_do_write_excel_tpd_uses_desorption_fit_header_and_reactor_x_axis(tmp_path):
    """TPD should fit like desorption but plot against reactor temperature."""
    app = object.__new__(HydrogenApp)
    app.engine = MagicMock()
    df = pd.DataFrame(
        {
            "Time_min": [0.0, 1.0],
            "Reactor_C": [100.0, 200.0],
            "H2_total_wt": [0.0, 1.2],
        }
    )
    app.engine.apply.return_value = SimpleNamespace(df=df, warnings=[])
    block = MagicMock()
    block.df = df
    block.block_index = 1
    block.metadata = {"sample_name": "sample"}
    fit_tables = {1: [("模型", "Boltzmann")]}
    fitted_y_values = {1: [0.0, 1.2]}

    plotter = MagicMock()
    plotter.available = True
    plotter.error_msg = ""
    plotter.create_graph.return_value = SimpleNamespace(
        fit_parameters=fit_tables[1],
        fitted_y_values=fitted_y_values[1],
    )

    fit_result = app._do_origin_plot(
        [block],
        tmp_path / "result.xlsx",
        "TPD",
        params={"MASS": "157"},
        plotter=plotter,
        x_axis_to=400,
    )

    kwargs = plotter.create_graph.call_args.kwargs
    assert kwargs["x_col"] == "Temperature (℃)"
    assert kwargs["x_axis_title"] == "Temperature (℃)"
    assert kwargs["x_axis_from"] == 150
    assert kwargs["x_axis_major_step"] == 50
    assert kwargs["y_axis_title"] == "Dehydrogenation (wt%)"
    assert kwargs["x_axis_to"] == 400
    assert kwargs["apply_boltzmann_fit"] is True
    assert kwargs["reverse_y_axis"] is True
    assert kwargs["show_legend"] is True

    with patch("main.write_to_excel"):
        with patch("main.append_fit_parameters_to_excel") as append_fit:
            with patch.object(app, "_do_origin_plot", return_value=fit_result):
                app._do_write_excel(
                    blocks=[block],
                    out_path=tmp_path / "tpd.xlsx",
                    category="TPD",
                    include_origin=False,
                    zero_point=None,
                    mass="157",
                    graph_x_axis_to=400,
                )

    append_fit.assert_called_once_with(
        [block],
        tmp_path / "tpd.xlsx",
        fit_tables,
        fitted_y_values,
        fitted_y_header="拟合后放氢量",
    )


def test_tpd_origin_plot_pads_zero_capacity_points_from_150_degrees(tmp_path):
    """TPD should pad zero-capacity rows from 150 C to the first source temperature."""
    app = object.__new__(HydrogenApp)
    app.engine = MagicMock()
    df = pd.DataFrame(
        {
            "Time_min": [0.0, 1.0],
            "Reactor_C": [153.2, 155.0],
            "H2_total_wt": [0.4, 1.2],
        }
    )
    app.engine.apply.return_value = SimpleNamespace(df=df, warnings=[])
    block = MagicMock()
    block.df = df
    block.block_index = 1
    block.metadata = {"sample_name": "sample"}

    plotter = MagicMock()
    plotter.available = True
    plotter.error_msg = ""
    plotter.create_graph.return_value = SimpleNamespace(
        fit_parameters=[],
        fitted_y_values=[],
    )

    app._do_origin_plot(
        [block],
        tmp_path / "result.xlsx",
        "TPD",
        params={"MASS": "157"},
        plotter=plotter,
        x_axis_to=400,
    )

    plotted = plotter.create_graph.call_args.kwargs["data"]
    assert plotted["Temperature (℃)"].head(4).tolist() == [150.0, 151.0, 152.0, 153.0]
    assert plotted["Dehydrogenation (wt%)"].head(4).tolist() == [0.0, 0.0, 0.0, 0.0]
    assert plotted["Temperature (℃)"].iloc[4] == 153.2
    assert plotted["Dehydrogenation (wt%)"].iloc[4] == 0.4


def test_tpd_origin_plot_passes_zero_pad_count_to_origin_fit(tmp_path):
    """TPD Origin fitting should keep all synthetic zero rows pinned at zero."""
    app = object.__new__(HydrogenApp)
    app.engine = MagicMock()
    df = pd.DataFrame(
        {
            "Time_min": [0.0, 1.0],
            "Reactor_C": [153.2, 155.0],
            "H2_total_wt": [0.4, 1.2],
        }
    )
    app.engine.apply.return_value = SimpleNamespace(df=df, warnings=[])
    block = MagicMock()
    block.df = df
    block.block_index = 1
    block.metadata = {"sample_name": "sample"}

    plotter = MagicMock()
    plotter.available = True
    plotter.error_msg = ""
    plotter.create_graph.return_value = SimpleNamespace(fit_parameters=[], fitted_y_values=[])

    app._do_origin_plot(
        [block],
        tmp_path / "result.xlsx",
        "TPD",
        params={"MASS": "157"},
        plotter=plotter,
        x_axis_to=400,
    )

    assert plotter.create_graph.call_args.kwargs["leading_fit_zero_count"] == 4


def test_tpd_origin_plot_trims_padded_fit_values_before_excel_writeback(tmp_path):
    """TPD fitted values returned for Excel should line up with source rows, not padded rows."""
    app = object.__new__(HydrogenApp)
    app.engine = MagicMock()
    df = pd.DataFrame(
        {
            "Time_min": [0.0, 1.0],
            "Reactor_C": [153.2, 155.0],
            "H2_total_wt": [0.4, 1.2],
        }
    )
    app.engine.apply.return_value = SimpleNamespace(df=df, warnings=[])
    block = MagicMock()
    block.df = df
    block.block_index = 1
    block.metadata = {"sample_name": "sample"}

    plotter = MagicMock()
    plotter.available = True
    plotter.error_msg = ""
    plotter.create_graph.return_value = SimpleNamespace(
        fit_parameters=[],
        fitted_y_values=[0.0, 0.0, 0.0, 0.0, 0.41, 1.18],
    )

    _fit_tables, fitted_y_values = app._do_origin_plot(
        [block],
        tmp_path / "result.xlsx",
        "TPD",
        params={"MASS": "157"},
        plotter=plotter,
        x_axis_to=400,
    )

    assert fitted_y_values == {1: [0.41, 1.18]}


def test_tpd_multi_origin_plot_trims_each_curve_fit_values_before_excel_writeback(tmp_path):
    """Each TPD curve should trim its own synthetic padding before fitted Y is appended to Excel."""
    app = object.__new__(HydrogenApp)
    app.engine = MagicMock()
    df_a = pd.DataFrame(
        {
            "Time_min": [0.0, 1.0],
            "Reactor_C": [153.2, 155.0],
            "H2_total_wt": [0.4, 1.2],
        }
    )
    df_b = pd.DataFrame(
        {
            "Time_min": [0.0, 1.0, 2.0, 3.0],
            "Reactor_C": [196.9, 197.1, 233.1, 445.0],
            "H2_total_wt": [0.0, 0.058, 0.41, 5.0],
        }
    )
    app.engine.apply.side_effect = [
        SimpleNamespace(df=df_a, warnings=[]),
        SimpleNamespace(df=df_b, warnings=[]),
    ]
    block_a = DataBlock(
        metadata={"sample_name": "sample-a", "_source_stem": "file-a"},
        df=df_a,
        block_index=10,
        raw_header="",
        warnings=[],
    )
    block_b = DataBlock(
        metadata={"sample_name": "sample-b", "_source_stem": "file-b"},
        df=df_b,
        block_index=11,
        raw_header="",
        warnings=[],
    )

    plotter = MagicMock()
    plotter.available = True
    plotter.error_msg = ""
    plotter.create_multi_curve_graph.return_value = SimpleNamespace(
        curve_fit_parameters={},
        curve_fitted_y_values={
            10: [0.0, 0.0, 0.0, 0.0, 0.41, 1.18],
            11: ([0.0] * 47) + [0.0, 0.058, 0.47, 4.9],
        },
    )

    _fit_tables, fitted_y_values = app._do_origin_plot(
        [block_a, block_b],
        tmp_path / "multi.xlsx",
        "TPD",
        params={"MASS": "157"},
        plotter=plotter,
        x_axis_to=450,
    )

    curves = plotter.create_multi_curve_graph.call_args.kwargs["curves"]
    assert curves[1].leading_fit_zero_count == 47
    assert curves[1].leading_fit_source_count == 2
    assert curves[1].leading_fit_source_offset == 47
    assert fitted_y_values == {
        10: [0.41, 1.18],
        11: [0.0, 0.058, 0.47, 4.9],
    }


def test_tpd_origin_plot_passes_low_temperature_baseline_count_to_origin_fit(tmp_path):
    """TPD fitting should preserve low-temperature baseline rows near 150 C."""
    app = object.__new__(HydrogenApp)
    app.engine = MagicMock()
    df = pd.DataFrame(
        {
            "Time_min": [0.0, 1.0, 2.0, 3.0, 4.0],
            "Reactor_C": [143.0, 149.5, 150.4, 159.3, 445.5],
            "H2_total_wt": [0.0, 0.05, 0.06, 0.12, 4.5],
        }
    )
    app.engine.apply.return_value = SimpleNamespace(df=df, warnings=[])
    block = MagicMock()
    block.df = df
    block.block_index = 1
    block.metadata = {"sample_name": "sample"}

    plotter = MagicMock()
    plotter.available = True
    plotter.error_msg = ""
    plotter.create_graph.return_value = SimpleNamespace(fit_parameters=[], fitted_y_values=[])

    app._do_origin_plot(
        [block],
        tmp_path / "result.xlsx",
        "TPD",
        params={"MASS": "157"},
        plotter=plotter,
        x_axis_to=450,
    )

    assert plotter.create_graph.call_args.kwargs["leading_fit_source_count"] == 3


def test_tpd_leading_source_count_keeps_baseline_at_axis_start():
    """Baseline preservation should cover low-capacity rows around 150 C."""
    df = pd.DataFrame(
        {
            "Temperature (℃)": [143.0, 149.5, 150.4, 159.3, 445.5],
            "Dehydrogenation (wt%)": [0.0, 0.05, 0.06, 0.12, 4.5],
        }
    )

    assert _tpd_leading_source_count(df, "Temperature (℃)", "Dehydrogenation (wt%)") == 3


def test_tpd_origin_plot_flattens_after_capacity_peak_inside_selected_range(tmp_path):
    """TPD should keep capacity flat after the maximum point when the peak is visible."""
    app = object.__new__(HydrogenApp)
    app.engine = MagicMock()
    df = pd.DataFrame(
        {
            "Reactor_C": [150.0, 185.0, 210.0, 235.0],
            "H2_total_wt": [0.2, 1.5, 1.1, 0.8],
        }
    )
    app.engine.apply.return_value = SimpleNamespace(df=df, warnings=[])
    block = MagicMock()
    block.df = df
    block.block_index = 1
    block.metadata = {"sample_name": "sample"}

    plotter = MagicMock()
    plotter.available = True
    plotter.error_msg = ""
    plotter.create_graph.return_value = SimpleNamespace(fit_parameters=[], fitted_y_values=[])

    app._do_origin_plot(
        [block],
        tmp_path / "result.xlsx",
        "TPD",
        params={"MASS": "131"},
        plotter=plotter,
        x_axis_to=450,
    )

    plotted = plotter.create_graph.call_args.kwargs["data"]
    assert plotted["Dehydrogenation (wt%)"].tolist() == pytest.approx([0.2, 1.5, 1.5, 1.5])


def test_tpd_peak_outside_selected_temperature_range_keeps_curve_unchanged():
    """When the true TPD peak is beyond the cutoff, local clipped maxima should not flatten."""
    clipped = pd.DataFrame(
        {
            "Reactor_C": [160.0, 210.0, 430.0],
            "H2_total_wt": [0.2, 1.0, 0.7],
        }
    )
    full_source = pd.DataFrame(
        {
            "Reactor_C": [160.0, 210.0, 430.0, 460.0],
            "H2_total_wt": [0.2, 1.0, 0.7, 1.8],
        }
    )

    result = _flatten_tpd_capacity_after_peak(
        clipped,
        x_col="Reactor_C",
        y_col="H2_total_wt",
        x_axis_to=450,
        reference_df=full_source,
    )

    assert result["H2_total_wt"].tolist() == pytest.approx([0.2, 1.0, 0.7])


def test_tpd_peak_detection_ignores_cooling_segment_capacity_artifact():
    """TPD peak should be selected from the heating segment before the first max temperature."""
    df = pd.DataFrame(
        {
            "Reactor_C": [150.0, 430.0, 450.0, 300.0, 185.0],
            "H2_total_wt": [0.1, 1.4, 1.5, 1.52, 1.6],
        }
    )

    result = _flatten_tpd_capacity_after_peak(
        df,
        x_col="Reactor_C",
        y_col="H2_total_wt",
        x_axis_to=450,
        reference_df=df,
    )

    assert result["H2_total_wt"].tolist() == pytest.approx([0.1, 1.4, 1.5, 1.5, 1.5])


def test_do_write_excel_still_fits_hydrogen_categories_when_excel_only(tmp_path):
    """Excel-only exports for absorption/desorption should still output fitted data."""
    app = object.__new__(HydrogenApp)
    app.engine = MagicMock()
    block = MagicMock()
    block.df = pd.DataFrame({"Time_min": [0.0, 1.0], "LP_bar": [1.0, 1.2]})
    fit_tables = {1: [("模型", "Boltzmann")]}
    fitted_y_values = {1: [0.0, 1.2]}

    with patch("main.write_to_excel"):
        with patch("main.append_fit_parameters_to_excel") as append_fit:
            with patch.object(app, "_do_origin_plot", return_value=(fit_tables, fitted_y_values)) as origin_plot:
                app._do_write_excel(
                    blocks=[block],
                    out_path=tmp_path / "result.xlsx",
                    category="放氢",
                    include_origin=False,
                    zero_point=None,
                    mass="157",
                    graph_x_axis_to=30,
                )

    origin_plot.assert_called_once()
    call_kwargs = origin_plot.call_args.kwargs
    assert call_kwargs["params"]["MASS"] == "157"
    assert {"LP_VOL_ML", "SMALL_VOL_ML", "LARGE_VOL_ML"} <= set(call_kwargs["params"])
    assert call_kwargs["x_axis_to"] == 30
    append_fit.assert_called_once_with(
        [block],
        tmp_path / "result.xlsx",
        fit_tables,
        fitted_y_values,
        fitted_y_header="拟合后放氢量",
    )


def test_do_export_absorption_zero_point_uses_hp_column(tmp_path):
    """Absorption zero point selection should use HP_bar and pass it to export."""
    app = object.__new__(HydrogenApp)
    df = pd.DataFrame(
        {
            "Time": ["10:00:00", "10:01:00"],
            "Time_min": [0.0, 1.0],
            "Temp_C": [25.0, 25.1],
            "Reactor_C": [100.0, 101.0],
            "HP_bar": [50.0, 49.5],
            "LP_bar": [0.1, 0.1],
        }
    )
    block = DataBlock(
        metadata={"sample_name": "sample"},
        df=df,
        block_index=1,
        raw_header="",
        warnings=[],
    )
    app.blocks = [block]
    app._block_vars = [SimpleNamespace(get=lambda: True)]
    app.var_outdir = _Var(str(tmp_path))
    app.var_time = _Var("全部")
    app.var_category = _Var("吸氢")
    app.var_mass = _Var("157")
    app.file_path = str(tmp_path / "sample.txt")
    app.var_status = _Var()
    app.btn_excel = _Button()
    app.btn_origin = _Button()
    app.root = _Root()

    worker_instances = []

    class FakeWorker:
        def __init__(self, *args, **kwargs):
            self.args = args
            self.kwargs = kwargs
            worker_instances.append(self)

        def start(self):
            pass

    dialog = SimpleNamespace(confirmed=True, zero_point=50.0)
    with patch("main.ZeroPointDialog", return_value=dialog) as dialog_cls:
        with patch("main.Worker", FakeWorker):
            app._do_export(include_origin=True)

    dialog_args = dialog_cls.call_args.args
    assert dialog_args[1].equals(df["HP_bar"])
    assert dialog_args[2].equals(df["Time_min"])
    assert dialog_cls.call_args.kwargs["capacity_mode"] == "absorption"
    assert dialog_cls.call_args.kwargs["temp_data"].equals(df["Temp_C"])
    assert dialog_cls.call_args.kwargs["reactor_data"].equals(df["Reactor_C"])
    worker_args = worker_instances[0].kwargs["args"]
    assert worker_args[2] == "吸氢"
    assert worker_args[4] == {1: 50.0}


def test_do_export_collects_zero_point_once_per_selected_txt_file(tmp_path):
    """Each selected TXT source should get its own manually chosen zero point."""
    app = object.__new__(HydrogenApp)
    df_a = pd.DataFrame(
        {
            "Time": ["10:00:00", "10:01:00"],
            "Time_min": [0.0, 1.0],
            "Temp_C": [25.0, 25.1],
            "Reactor_C": [100.0, 101.0],
            "LP_bar": [10.0, 10.2],
            "HP_bar": [50.0, 49.8],
        }
    )
    df_b = pd.DataFrame(
        {
            "Time": ["10:00:00", "10:01:00"],
            "Time_min": [0.0, 1.0],
            "Temp_C": [26.0, 26.1],
            "Reactor_C": [110.0, 111.0],
            "LP_bar": [20.0, 20.3],
            "HP_bar": [51.0, 50.8],
        }
    )
    file_a = str(tmp_path / "a.txt")
    file_b = str(tmp_path / "b.txt")
    block_a = DataBlock(
        metadata={"sample_name": "sample-a", "_source_path": file_a},
        df=df_a,
        block_index=1,
        raw_header="",
        warnings=[],
    )
    block_b = DataBlock(
        metadata={"sample_name": "sample-b", "_source_path": file_b},
        df=df_b,
        block_index=1,
        raw_header="",
        warnings=[],
    )
    app.blocks = [block_a, block_b]
    app._block_vars = [SimpleNamespace(get=lambda: True), SimpleNamespace(get=lambda: True)]
    app.var_outdir = _Var(str(tmp_path))
    app.var_time = _Var("全部")
    app.var_category = _Var("放氢")
    app.var_mass = _Var("157")
    app.file_path = file_a
    app.file_paths = [file_a, file_b]
    app.var_output_name = _Var("multi")
    app.var_status = _Var()
    app.btn_excel = _Button()
    app.btn_origin = _Button()
    app.root = _Root()

    worker_instances = []

    class FakeWorker:
        def __init__(self, *args, **kwargs):
            self.args = args
            self.kwargs = kwargs
            worker_instances.append(self)

        def start(self):
            pass

    dialogs = [
        SimpleNamespace(confirmed=True, zero_point=10.0, mass_value="111"),
        SimpleNamespace(confirmed=True, zero_point=20.0, mass_value="222"),
    ]
    with patch("main.ZeroPointDialog", side_effect=dialogs) as dialog_cls:
        with patch("main.Worker", FakeWorker):
            app._do_export(include_origin=True)

    assert dialog_cls.call_count == 2
    assert dialog_cls.call_args_list[0].args[1].equals(df_a["LP_bar"])
    assert dialog_cls.call_args_list[1].args[1].equals(df_b["LP_bar"])
    assert dialog_cls.call_args_list[0].kwargs["mass_value"] == "157"
    assert dialog_cls.call_args_list[1].kwargs["mass_value"] == "157"
    assert dialog_cls.call_args_list[0].kwargs["capacity_mode"] == "desorption"
    assert dialog_cls.call_args_list[0].kwargs["temp_data"].equals(df_a["Temp_C"])
    assert dialog_cls.call_args_list[0].kwargs["reactor_data"].equals(df_a["Reactor_C"])
    worker_args = worker_instances[0].kwargs["args"]
    exported_blocks = worker_args[0]
    assert worker_args[4] == {file_a: 10.0, file_b: 20.0}
    assert exported_blocks[0].metadata["_export_mass_mg"] == "111"
    assert exported_blocks[1].metadata["_export_mass_mg"] == "222"


def test_do_export_passes_60_min_time_range_as_origin_x_axis_end(tmp_path):
    """Selecting 60min in the UI should make the Origin x-axis end at 60."""
    app = object.__new__(HydrogenApp)
    df = pd.DataFrame(
        {
            "Time": ["10:00:00", "10:30:00", "11:00:00", "11:30:00"],
            "Time_min": [0.0, 30.0, 60.0, 90.0],
            "HP_bar": [50.0, 49.5, 48.8, 48.0],
            "LP_bar": [0.1, 0.2, 0.3, 0.4],
        }
    )
    block = DataBlock(
        metadata={"sample_name": "sample"},
        df=df,
        block_index=1,
        raw_header="",
        warnings=[],
    )
    app.blocks = [block]
    app._block_vars = [SimpleNamespace(get=lambda: True)]
    app.var_outdir = _Var(str(tmp_path))
    app.var_time = _Var("60min")
    app.var_category = _Var("")
    app.var_mass = _Var("157")
    app.file_path = str(tmp_path / "sample.txt")
    app.var_status = _Var()
    app.btn_excel = _Button()
    app.btn_origin = _Button()
    app.root = _Root()

    worker_instances = []

    class FakeWorker:
        def __init__(self, *args, **kwargs):
            self.args = args
            self.kwargs = kwargs
            worker_instances.append(self)

        def start(self):
            pass

    with patch("main.Worker", FakeWorker):
        app._do_export(include_origin=True)

    worker_args = worker_instances[0].kwargs["args"]
    clipped_blocks = worker_args[0]
    assert worker_args[6] == 60
    assert clipped_blocks[0].df["Time_min"].max() == 60.0


def test_do_export_passes_selected_time_limit_to_zero_point_capacity_preview(tmp_path):
    """Live capacity preview should be limited by the selected time range after zero point."""
    app = object.__new__(HydrogenApp)
    df = pd.DataFrame(
        {
            "Time": ["10:00:00", "10:30:00", "11:00:00", "11:30:00"],
            "Time_min": [0.0, 30.0, 60.0, 90.0],
            "Temp_C": [25.0, 25.0, 25.0, 25.0],
            "Reactor_C": [100.0, 100.0, 100.0, 100.0],
            "HP_bar": [50.0, 49.5, 48.8, 48.0],
            "LP_bar": [0.1, 0.2, 0.3, 9.9],
        }
    )
    block = DataBlock(
        metadata={"sample_name": "sample"},
        df=df,
        block_index=1,
        raw_header="",
        warnings=[],
    )
    app.blocks = [block]
    app._block_vars = [SimpleNamespace(get=lambda: True)]
    app.var_outdir = _Var(str(tmp_path))
    app.var_time = _Var("60min")
    app.var_category = _Var(_DESORPTION_CATEGORY)
    app.var_mass = _Var("157")
    app.file_path = str(tmp_path / "sample.txt")
    app.var_status = _Var()
    app.btn_excel = _Button()
    app.btn_origin = _Button()
    app.root = _Root()

    worker_instances = []

    class FakeWorker:
        def __init__(self, *args, **kwargs):
            self.args = args
            self.kwargs = kwargs
            worker_instances.append(self)

        def start(self):
            pass

    dialog = SimpleNamespace(confirmed=True, zero_point=0.1, mass_value="157")
    with patch("main.ZeroPointDialog", return_value=dialog) as dialog_cls:
        with patch("main.Worker", FakeWorker):
            app._do_export(include_origin=True)

    dialog_kwargs = dialog_cls.call_args.kwargs
    assert dialog_cls.call_args.args[1].equals(df.loc[:2, "LP_bar"])
    assert dialog_kwargs["capacity_pressure_data"].equals(df["LP_bar"])
    assert dialog_kwargs["capacity_axis_data"].equals(df["Time_min"])
    assert dialog_kwargs["capacity_axis_limit"] == 60
    assert dialog_kwargs["capacity_axis_mode"] == "relative_zero"


def test_do_export_tpd_clips_by_reactor_temperature_not_time(tmp_path):
    """TPD cutoff selection should clip by Reactor_C and pass cutoff as x-axis end."""
    app = object.__new__(HydrogenApp)
    df = pd.DataFrame(
        {
            "Time": ["10:00:00", "10:30:00", "11:00:00", "11:30:00"],
            "Time_min": [0.0, 30.0, 60.0, 90.0],
            "Reactor_C": [320.0, 400.0, 450.0, 520.0],
            "Temp_C": [25.0, 30.0, 35.0, 40.0],
            "HP_bar": [50.0, 49.5, 48.8, 48.0],
            "LP_bar": [0.1, 0.2, 0.3, 0.4],
        }
    )
    block = DataBlock(
        metadata={"sample_name": "sample"},
        df=df,
        block_index=1,
        raw_header="",
        warnings=[],
    )
    app.blocks = [block]
    app._block_vars = [SimpleNamespace(get=lambda: True)]
    app.var_outdir = _Var(str(tmp_path))
    app.var_time = _Var("60min")
    app.var_temperature_cutoff = _Var("400℃")
    app.var_category = _Var("TPD")
    app.var_mass = _Var("157")
    app.file_path = str(tmp_path / "sample.txt")
    app.var_status = _Var()
    app.btn_excel = _Button()
    app.btn_origin = _Button()
    app.root = _Root()

    worker_instances = []

    class FakeWorker:
        def __init__(self, *args, **kwargs):
            self.args = args
            self.kwargs = kwargs
            worker_instances.append(self)

        def start(self):
            pass

    dialog = SimpleNamespace(confirmed=True, zero_point=0.1, mass_value="157")
    with patch("main.ZeroPointDialog", return_value=dialog) as dialog_cls:
        with patch("main.Worker", FakeWorker):
            app._do_export(include_origin=True)

    worker_args = worker_instances[0].kwargs["args"]
    clipped_blocks = worker_args[0]
    assert dialog_cls.call_args.args[1].equals(clipped_blocks[0].df["LP_bar"])
    assert dialog_cls.call_args.args[2].equals(clipped_blocks[0].df["Reactor_C"])
    assert dialog_cls.call_args.kwargs["axis_label"] == "反应器温度(℃)"
    assert dialog_cls.call_args.kwargs["capacity_mode"] == "tpd"
    assert dialog_cls.call_args.kwargs["temp_data"].equals(clipped_blocks[0].df["Temp_C"])
    assert dialog_cls.call_args.kwargs["reactor_data"].equals(clipped_blocks[0].df["Reactor_C"])
    assert worker_args[2] == "TPD"
    assert worker_args[4] == {1: 0.1}
    assert worker_args[6] == 400
    assert clipped_blocks[0].df["Reactor_C"].max() == 400.0
    assert clipped_blocks[0].df["Time_min"].max() == 30.0
    assert clipped_blocks[0].metadata["_tpd_peak_source_df"].equals(df)


def test_do_write_excel_applies_absorption_zero_point_before_export(tmp_path):
    """Absorption export should transform HP_bar before Excel/Origin use it."""
    app = object.__new__(HydrogenApp)
    app.engine = MagicMock()
    block = DataBlock(
        metadata={"sample_name": "sample"},
        df=pd.DataFrame(
            {
                "Time": ["10:00:00", "10:01:00", "10:02:00"],
                "Time_min": [0.0, 1.0, 2.0],
                "HP_bar": [50.0, 49.5, 50.2],
                "LP_bar": [0.1, 0.1, 0.1],
            }
        ),
        block_index=1,
        raw_header="",
        warnings=[],
    )

    with patch("main.write_to_excel") as write_excel:
        with patch.object(app, "_do_origin_plot", return_value=({}, {})):
            app._do_write_excel(
                blocks=[block],
                out_path=tmp_path / "result.xlsx",
                category="吸氢",
                include_origin=False,
                zero_point=50.0,
                mass="157",
            )

    exported_blocks = write_excel.call_args.args[0]
    exported_df = exported_blocks[0].df
    assert exported_df["HP_bar"].tolist() == pytest.approx([0.0, 0.5, 0.0])


def test_cycle_category_hides_ranges_and_disables_origin_export():
    app = object.__new__(HydrogenApp)
    app.var_category = _Var("循环性能")
    app.lbl_range = _Widget()
    app.time_frame = _Widget()
    app.temperature_frame = _Widget()
    app.btn_select_file = _Button()
    app.btn_select_files = _Button()
    app.btn_select_excel = _Button()
    app.btn_select_folder = _Button()
    app.btn_excel = _Button()
    app.btn_origin = _Button()
    source = CycleSource(
        Path("f1.txt"),
        "f",
        1,
        DataBlock({}, pd.DataFrame({"Time_min": [0.0]}), 0, ""),
    )
    app.cycle_scan = CycleFolderScan(sources=[source], max_cycle=1)
    app._set_preview_mode = MagicMock()

    app._on_category_changed()

    assert app.lbl_range.visible is False
    assert app.time_frame.visible is False
    assert app.temperature_frame.visible is False
    assert app.btn_select_file.config["state"] == "disabled"
    assert app.btn_select_files.config["state"] == "disabled"
    assert app.btn_select_excel.config["state"] == "disabled"
    assert app.btn_select_folder.config["state"] == "normal"
    assert app.btn_excel.config["state"] == "normal"
    assert app.btn_origin.config["state"] == "disabled"
    app._set_preview_mode.assert_called_with(cycle=True)


def test_select_cycle_folder_starts_background_scan(tmp_path):
    app = object.__new__(HydrogenApp)
    app.var_category = _Var("循环性能")
    app.var_encoding = _Var("auto")
    app.var_threshold = _Var(10)
    app.var_file = _Var()
    app.var_status = _Var()
    app.btn_excel = _Button()
    app.btn_origin = _Button()
    app.root = _Root()
    app.cycle_scan = None
    app.cycle_folder_path = ""
    workers = []

    class FakeWorker:
        def __init__(self, *args, **kwargs):
            self.args = args
            self.kwargs = kwargs
            workers.append(self)

        def start(self):
            pass

    with patch("main.filedialog.askdirectory", return_value=str(tmp_path)):
        with patch("main.Worker", FakeWorker):
            app._on_select_cycle_folder()

    assert app.cycle_scan is None
    assert app.cycle_folder_path == str(tmp_path)
    assert workers[0].kwargs["task_func"].__name__ == "scan_cycle_folder"
    assert workers[0].kwargs["args"] == (str(tmp_path),)
    assert workers[0].kwargs["kwargs"] == {"encoding": "auto", "min_rows": 10}
    assert app.btn_origin.config["state"] == "disabled"


def test_cycle_scan_done_enters_ready_state_and_sets_default_name(tmp_path):
    app = object.__new__(HydrogenApp)
    block = DataBlock({}, pd.DataFrame({"Time_min": [0.0]}), 0, "")
    source = CycleSource(tmp_path / "f1.txt", "f", 1, block)
    scan = CycleFolderScan(sources=[source], max_cycle=1, missing_names=["x1.txt"])
    app.cycle_folder_path = str(tmp_path)
    app.cycle_scan = None
    app.cycle_state = "SCANNING"
    app.var_file = _Var()
    app.var_output_name = _Var()
    app.var_status = _Var()
    app.btn_excel = _Button()
    app.btn_origin = _Button()
    app._refresh_cycle_preview = MagicMock()

    app._on_cycle_scan_done(scan)

    assert app.cycle_scan is scan
    assert app.cycle_state == "READY"
    assert app.var_output_name.get() == f"{tmp_path.name}_循环性能"
    assert "可用 1" in app.var_file.get()
    assert "缺失 1" in app.var_file.get()
    assert app.btn_excel.config["state"] == "normal"
    assert app.btn_origin.config["state"] == "disabled"
    app._refresh_cycle_preview.assert_called_once()


def test_collect_cycle_zero_points_uses_each_source_type_and_mass(tmp_path):
    app = object.__new__(HydrogenApp)
    df = pd.DataFrame(
        {
            "Time_min": [0.0, 1.0],
            "Temp_C": [25.0, 25.0],
            "Reactor_C": [100.0, 100.0],
            "LP_bar": [0.1, 0.2],
            "HP_bar": [50.0, 49.0],
        }
    )
    sources = [
        CycleSource(tmp_path / "f-1.txt", "f", 1, DataBlock({}, df, 0, "")),
        CycleSource(tmp_path / "x-1.txt", "x", 1, DataBlock({}, df, 0, "")),
    ]
    app.root = _Root()
    dialogs = [
        SimpleNamespace(confirmed=True, zero_point=0.1, mass_value="111"),
        SimpleNamespace(confirmed=True, zero_point=50.0, mass_value="222"),
    ]

    with patch("main.ZeroPointDialog", side_effect=dialogs) as dialog_cls:
        result = app._collect_cycle_zero_points(sources, "157")

    assert result == (
        {("f", 1): 0.1, ("x", 1): 50.0},
        {("f", 1): "111", ("x", 1): "222"},
    )
    first_call, second_call = dialog_cls.call_args_list
    assert first_call.args[1].equals(df["LP_bar"])
    assert first_call.kwargs["capacity_mode"] == "desorption"
    assert first_call.kwargs["category_label"] == "放氢 - f-1.txt"
    assert second_call.args[1].equals(df["HP_bar"])
    assert second_call.kwargs["capacity_mode"] == "absorption"
    assert second_call.kwargs["category_label"] == "吸氢 - x-1.txt"


def test_cycle_export_request_never_passes_origin_flag_to_worker(tmp_path):
    app = object.__new__(HydrogenApp)
    source = CycleSource(
        tmp_path / "f1.txt",
        "f",
        1,
        DataBlock({}, pd.DataFrame({"Time_min": [0.0], "LP_bar": [0.1]}), 0, ""),
    )
    scan = CycleFolderScan(sources=[source], max_cycle=1, missing_names=["x1.txt"])
    app.cycle_scan = scan
    app.cycle_state = "READY"
    app.var_outdir = _Var(str(tmp_path))
    app.var_output_name = _Var("cycles")
    app.var_mass = _Var("157")
    app.var_status = _Var()
    app.btn_excel = _Button()
    app.btn_origin = _Button()
    app.root = _Root()
    workers = []

    class FakeWorker:
        def __init__(self, *args, **kwargs):
            self.args = args
            self.kwargs = kwargs
            workers.append(self)

        def start(self):
            pass

    zero_points = {("f", 1): 0.1}
    masses = {("f", 1): "157"}
    with patch.object(app, "_collect_cycle_zero_points", return_value=(zero_points, masses)):
        with patch("main.Worker", FakeWorker):
            app._do_cycle_export_request(include_origin=True)

    assert workers[0].kwargs["task_func"] == app._do_cycle_export
    assert workers[0].kwargs["args"] == (
        scan,
        zero_points,
        masses,
        tmp_path / "cycles.xlsx",
    )
    assert app.btn_origin.config["state"] == "disabled"


def test_leaving_cycle_category_clears_folder_snapshot_and_display():
    app = object.__new__(HydrogenApp)
    app.var_category = _Var("放氢")
    app.lbl_range = _Widget()
    app.time_frame = _Widget()
    app.temperature_frame = _Widget()
    app.btn_select_file = _Button()
    app.btn_select_files = _Button()
    app.btn_select_excel = _Button()
    app.btn_select_folder = _Button()
    app.btn_excel = _Button()
    app.btn_origin = _Button()
    app.var_file = _Var("cycle-folder: 可用 2，缺失 0")
    app.file_paths = []
    app.activation_excel_path = ""
    app.cycle_folder_path = "C:/cycle-folder"
    app.cycle_scan = CycleFolderScan(sources=[], max_cycle=1)
    app.cycle_state = "READY"
    app._set_preview_mode = MagicMock()

    app._on_category_changed()

    assert app.cycle_scan is None
    assert app.cycle_folder_path == ""
    assert app.cycle_state == "IDLE"
    assert app.var_file.get() == ""


def test_stale_cycle_scan_result_is_ignored():
    app = object.__new__(HydrogenApp)
    app.cycle_scan_token = 2
    app._on_cycle_scan_done = MagicMock()
    stale_scan = CycleFolderScan(sources=[], max_cycle=1)

    app._on_cycle_scan_done_if_current(stale_scan, token=1)

    app._on_cycle_scan_done.assert_not_called()


def test_collect_cycle_zero_points_can_backtrack_and_restore_drafts(tmp_path):
    app = object.__new__(HydrogenApp)
    df = pd.DataFrame(
        {
            "Time_min": [0.0, 1.0],
            "Temp_C": [25.0, 25.0],
            "Reactor_C": [100.0, 100.0],
            "LP_bar": [0.1, 0.2],
            "HP_bar": [50.0, 49.0],
        }
    )
    sources = [
        CycleSource(tmp_path / "f1.txt", "f", 1, DataBlock({}, df, 0, "")),
        CycleSource(tmp_path / "x1.txt", "x", 1, DataBlock({}, df, 0, "")),
        CycleSource(tmp_path / "f2.txt", "f", 2, DataBlock({}, df, 0, "")),
    ]
    app.root = _Root()
    dialogs = [
        SimpleNamespace(result_action="confirm", confirmed=True, zero_point=0.1, mass_value="101"),
        SimpleNamespace(result_action="confirm", confirmed=True, zero_point=50.0, mass_value="102"),
        SimpleNamespace(
            result_action="back",
            confirmed=False,
            draft_zero_text="0.333 ",
            draft_mass_text=" 303 ",
        ),
        SimpleNamespace(result_action="confirm", confirmed=True, zero_point=49.5, mass_value="202"),
        SimpleNamespace(result_action="confirm", confirmed=True, zero_point=0.3, mass_value="303"),
    ]

    with patch("main.ZeroPointDialog", side_effect=dialogs) as dialog_cls:
        result = app._collect_cycle_zero_points(sources, "157")

    assert result == (
        {("f", 1): 0.1, ("x", 1): 49.5, ("f", 2): 0.3},
        {("f", 1): "101", ("x", 1): "202", ("f", 2): "303"},
    )
    assert [call.kwargs["category_label"] for call in dialog_cls.call_args_list] == [
        "放氢 - f1.txt",
        "吸氢 - x1.txt",
        "放氢 - f2.txt",
        "吸氢 - x1.txt",
        "放氢 - f2.txt",
    ]
    assert [call.kwargs["allow_back"] for call in dialog_cls.call_args_list] == [
        False, True, True, True, True,
    ]
    assert dialog_cls.call_args_list[3].kwargs["initial_zero_text"] == "50.0"
    assert dialog_cls.call_args_list[3].kwargs["initial_mass_text"] == "102"
    assert dialog_cls.call_args_list[4].kwargs["initial_zero_text"] == "0.333 "
    assert dialog_cls.call_args_list[4].kwargs["initial_mass_text"] == " 303 "


def test_collect_standard_zero_points_backtracks_by_source_and_updates_all_blocks(tmp_path):
    app = object.__new__(HydrogenApp)
    df = pd.DataFrame(
        {
            "Time_min": [0.0, 1.0],
            "Temp_C": [25.0, 25.0],
            "Reactor_C": [100.0, 100.0],
            "LP_bar": [0.1, 0.2],
            "HP_bar": [50.0, 49.0],
        }
    )
    source_a = str(tmp_path / "A.txt")
    source_b = str(tmp_path / "B.txt")
    blocks = [
        DataBlock({"_source_path": source_a, "_source_stem": "A"}, df, 0, ""),
        DataBlock({"_source_path": source_a, "_source_stem": "A"}, df, 1, ""),
        DataBlock({"_source_path": source_b, "_source_stem": "B"}, df, 2, ""),
    ]
    app.root = _Root()
    dialogs = [
        SimpleNamespace(result_action="confirm", confirmed=True, zero_point=0.1, mass_value="111"),
        SimpleNamespace(
            result_action="back",
            confirmed=False,
            draft_zero_text="0.22",
            draft_mass_text="222",
        ),
        SimpleNamespace(result_action="confirm", confirmed=True, zero_point=0.15, mass_value="115"),
        SimpleNamespace(result_action="confirm", confirmed=True, zero_point=0.2, mass_value="220"),
    ]

    with patch("main.ZeroPointDialog", side_effect=dialogs) as dialog_cls:
        result = app._collect_zero_points(blocks, "放氢", "157")

    assert result == {source_a: 0.15, source_b: 0.2}
    assert [call.kwargs["category_label"] for call in dialog_cls.call_args_list] == [
        "放氢 - A", "放氢 - B", "放氢 - A", "放氢 - B",
    ]
    assert dialog_cls.call_args_list[3].kwargs["initial_zero_text"] == "0.22"
    assert dialog_cls.call_args_list[3].kwargs["initial_mass_text"] == "222"
    assert blocks[0].metadata["_export_mass_mg"] == "115"
    assert blocks[1].metadata["_export_mass_mg"] == "115"
    assert blocks[2].metadata["_export_mass_mg"] == "220"


def test_collect_standard_zero_points_skip_after_back_clears_old_source_values(tmp_path):
    app = object.__new__(HydrogenApp)
    df = pd.DataFrame(
        {
            "Time_min": [0.0],
            "Temp_C": [25.0],
            "Reactor_C": [100.0],
            "LP_bar": [0.1],
            "HP_bar": [50.0],
        }
    )
    source_a = str(tmp_path / "A.txt")
    source_b = str(tmp_path / "B.txt")
    blocks = [
        DataBlock({"_source_path": source_a, "_export_mass_mg": "old"}, df, 0, ""),
        DataBlock({"_source_path": source_b}, df, 1, ""),
    ]
    dialogs = [
        SimpleNamespace(result_action="confirm", confirmed=True, zero_point=0.1, mass_value="111"),
        SimpleNamespace(result_action="back", confirmed=False, draft_zero_text="0.2", draft_mass_text="222"),
        SimpleNamespace(result_action="skip", confirmed=False),
        SimpleNamespace(result_action="confirm", confirmed=True, zero_point=0.2, mass_value="222"),
    ]
    app.root = _Root()

    with patch("main.ZeroPointDialog", side_effect=dialogs):
        result = app._collect_zero_points(blocks, "放氢", "157")

    assert result == {source_b: 0.2}
    assert "_export_mass_mg" not in blocks[0].metadata
    assert blocks[1].metadata["_export_mass_mg"] == "222"


def test_cycle_export_skip_does_not_start_worker(tmp_path):
    app = object.__new__(HydrogenApp)
    source = CycleSource(
        tmp_path / "f1.txt",
        "f",
        1,
        DataBlock({}, pd.DataFrame({"Time_min": [0.0], "LP_bar": [0.1]}), 0, ""),
    )
    app.cycle_scan = CycleFolderScan(sources=[source], max_cycle=1)
    app.cycle_state = "READY"
    app.var_outdir = _Var(str(tmp_path))
    app.var_output_name = _Var("cycles")
    app.var_mass = _Var("157")
    app.var_status = _Var()
    app.btn_excel = _Button()
    app.btn_origin = _Button()
    app.root = _Root()
    app._set_cycle_busy = MagicMock()

    with patch.object(app, "_collect_cycle_zero_points", return_value=None):
        with patch("main.Worker") as worker_cls:
            app._do_cycle_export_request(include_origin=False)

    worker_cls.assert_not_called()
    assert app.cycle_state == "READY"
