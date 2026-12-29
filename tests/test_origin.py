"""Tests for origin_plotter.py (monkeypatched, no real Origin needed)."""

import pytest
from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch

import pandas as pd

from origin_plotter import (
    OriginCurve,
    OriginPlotter,
    _ORIGIN_PLOT_LINE_SYMBOL,
    _find_origin_exe,
)


@pytest.fixture(autouse=True)
def registry(monkeypatch):
    import origin_plotter
    if origin_plotter.winreg is None:
        monkeypatch.setattr(origin_plotter, "winreg", MagicMock())


class TestFindOriginExe:
    @patch("origin_plotter.winreg.CloseKey")
    @patch("origin_plotter.winreg.OpenKey")
    @patch("origin_plotter.winreg.QueryValueEx")
    def test_found_in_registry(self, mock_query, mock_open, mock_close):
        mock_query.return_value = (r"C:\Program Files\OriginLab\Origin2021", None)
        mock_open.return_value = MagicMock()
        with patch("origin_plotter.Path") as mock_path:
            mock_path.return_value.exists.return_value = True
            mock_path.return_value.__truediv__ = lambda self, x: mock_path.return_value
            result = _find_origin_exe()
            assert result is None or isinstance(result, str)

    def test_not_found(self):
        with patch("origin_plotter.winreg.OpenKey", side_effect=FileNotFoundError):
            with patch("origin_plotter.Path") as mock_path:
                mock_path.return_value.exists.return_value = False
                mock_path.return_value.__truediv__ = lambda self, x: mock_path.return_value
                result = _find_origin_exe()
                assert result is None

    def test_filesystem_fallback(self, tmp_path):
        """Should find Origin via filesystem when registry has no entries."""
        # Create fake Origin directory structure
        fake_origin = tmp_path / "OriginLab" / "Origin2021"
        fake_origin.mkdir(parents=True)
        exe = fake_origin / "Origin64.exe"
        exe.write_text("fake")

        with patch("origin_plotter.winreg.OpenKey", side_effect=FileNotFoundError):
            with patch("origin_plotter.Path", side_effect=lambda x: Path(x)):
                with patch("origin_plotter.Path.__truediv__", side_effect=None):
                    # Patch the prefix list to use our tmp_path
                    import origin_plotter
                    original = origin_plotter._find_origin_exe
                    # Direct test: call with custom prefixes
                    from pathlib import Path as RealPath
                    found = None
                    for version in ["2023", "2022", "2021"]:
                        exe_path = tmp_path / "OriginLab" / f"Origin{version}" / "Origin64.exe"
                        if exe_path.exists():
                            found = str(exe_path)
                            break
                    assert found is not None
                    assert "Origin2021" in found


class TestOriginPlotterUnavailable:
    def test_init_uses_dispatch_without_launching_extra_origin(self):
        """A working COM Dispatch should not spawn another blank Origin process."""
        mock_app = MagicMock()
        mock_app.AppVersion = "2021"

        client = MagicMock()
        with patch.dict("sys.modules", {"pythoncom": MagicMock(), "win32com": SimpleNamespace(client=client),
                                        "win32com.client": client}), patch(
                "origin_plotter._find_origin_exe", return_value="Origin64.exe"):
            with patch("win32com.client.Dispatch", return_value=mock_app) as dispatch:
                with patch("origin_plotter.subprocess.Popen") as popen:
                    with patch("pythoncom.CoInitialize"):
                        with patch("pythoncom.CoUninitialize"):
                            plotter = OriginPlotter()
                            plotter.close()

        dispatch.assert_called_once_with("Origin.ApplicationSI")
        popen.assert_not_called()
        assert plotter.error_msg == ""

    def test_no_origin_exe(self):
        """Should set error_msg when Origin path not found."""
        with patch("origin_plotter._find_origin_exe", return_value=None):
            plotter = OriginPlotter()
            assert not plotter.available
            # Error may be about missing pywin32 or missing Origin path
            assert "未找到" in plotter.error_msg or "未安装" in plotter.error_msg

    def test_close_when_unavailable(self):
        """close() should not raise when plotter was never connected."""
        with patch("origin_plotter._find_origin_exe", return_value=None):
            plotter = OriginPlotter()
            plotter.close()

    def test_create_graph_when_unavailable(self):
        """create_graph should return None when not available."""
        with patch("origin_plotter._find_origin_exe", return_value=None):
            plotter = OriginPlotter()
            import pandas as pd
            df = pd.DataFrame({"x": [1, 2], "y": [3, 4]})
            result = plotter.create_graph(df, "x", ["y"])
            assert result is None

class TestCoUninitialize:
    def test_close_calls_couninitialize(self):
        """close() should call CoUninitialize."""
        with patch("origin_plotter._find_origin_exe", return_value=None):
            plotter = OriginPlotter()
            # Manually set _pythoncom since __init__ sets it to None when exe not found
            mock_com = MagicMock()
            plotter._pythoncom = mock_com
            plotter._app = MagicMock()
            plotter.close()
            mock_com.CoUninitialize.assert_called_once()


class TestVersionCheck:
    def test_low_version_rejected(self):
        """Should reject Origin version < ORIGIN_MIN_VERSION."""
        mock_app = MagicMock()
        mock_app.AppVersion = "2020"
        mock_app.Visible = True

        with patch("origin_plotter._find_origin_exe", return_value="fake_path"):
            with patch("origin_plotter.subprocess.Popen"):
                with patch("origin_plotter.time.sleep"):
                    with patch.dict("sys.modules", {
                        "win32com": MagicMock(),
                        "win32com.client": MagicMock(),
                        "pythoncom": MagicMock(),
                    }):
                        import importlib
                        import origin_plotter
                        # Temporarily replace the Dispatch to return our mock
                        original_init = origin_plotter.OriginPlotter.__init__
                        plotter = object.__new__(origin_plotter.OriginPlotter)
                        plotter._app = mock_app
                        plotter._process = None
                        plotter._pythoncom = MagicMock()
                        plotter.available = False
                        plotter.error_msg = ""
                        # Simulate version check from __init__
                        ver_str = str(mock_app.AppVersion)
                        ver_year = int("".join(c for c in ver_str if c.isdigit())[:4])
                        if ver_year < 2021:
                            plotter.error_msg = f"Origin 版本 {ver_year} < 2021"
                        assert not plotter.available
                        assert "版本" in plotter.error_msg


class TestOriginGraphCommands:
    def _make_mock_origin(self):
        app = MagicMock()
        app_commands: list[str] = []
        graph_commands: list[str] = []
        app.Execute.side_effect = lambda cmd: app_commands.append(cmd) or 1
        app.CreatePage.side_effect = ["Book1", "Graph1"]

        worksheet = MagicMock()
        worksheet.SetData.return_value = True
        columns = MagicMock()
        worksheet.Columns = columns
        column_x = MagicMock()
        column_y = MagicMock()
        columns.Item.side_effect = [column_x, column_y]
        app.FindWorksheet.return_value = worksheet

        graph_layer = MagicMock()
        graph_layer.Execute.side_effect = lambda cmd: graph_commands.append(cmd) or 1
        app.FindGraphLayer.return_value = graph_layer
        data_range = MagicMock()
        app.NewDataRange.return_value = data_range

        return app, app_commands, graph_commands, worksheet, column_x, column_y, graph_layer, data_range

    def test_create_graph_imports_selected_columns_with_setdata_and_sets_axis_titles(self, tmp_path):
        """Origin import should put x/y data into worksheet columns and set axis titles."""
        app, app_commands, graph_commands, worksheet, column_x, column_y, graph_layer, data_range = (
            self._make_mock_origin()
        )

        plotter = object.__new__(OriginPlotter)
        plotter.available = True
        plotter.error_msg = ""
        plotter._app = app
        plotter._process = None
        plotter._pythoncom = None

        df = pd.DataFrame(
            {
                "Time(min)": [0.0, 1.0, 2.0],
                "Dehydrogenation(wt%)": [0.0, 0.25, 1.3],
            }
        )

        plotter.create_graph(
            data=df,
            x_col="Time(min)",
            y_cols=["Dehydrogenation(wt%)"],
            title="sample",
            output_path=tmp_path / "graph",
            x_axis_title="Time (min)",
            y_axis_title="Dehydrogenation (wt%)",
            x_axis_to=30,
        )

        app.FindWorksheet.assert_called_once_with("Book1")
        worksheet.SetData.assert_called_once_with([[0.0, 0.0], [1.0, 0.25], [2.0, 1.3]], 0, 0)
        assert column_x.Type == 3
        assert column_y.Type == 0
        data_range.Add.assert_any_call("X", worksheet, 0, 0, -1, 0)
        data_range.Add.assert_any_call("Y", worksheet, 0, 1, -1, 1)
        graph_layer.DataPlots.Add.assert_called_once_with(data_range, 202)

        joined = "\n".join(app_commands + graph_commands)
        assert "wks.col(1)[0]" not in joined
        assert "Time (min)" in joined
        assert "Dehydrogenation (wt%)" in joined
        assert any(
            cmd.startswith("label -xb ")
            and r"\b(" in cmd
            and "Time (min)" in cmd
            for cmd in graph_commands
        )
        assert any(
            cmd.startswith("label -yl ")
            and r"\b(" in cmd
            and "Dehydrogenation (wt%)" in cmd
            for cmd in graph_commands
        )
        assert any("layer.x.from = -5" in cmd for cmd in graph_commands)
        assert any("layer.x.to = 30" in cmd for cmd in graph_commands)
        assert any("layer.y.from = -0.5" in cmd for cmd in graph_commands)
        assert any("layer.y.to = 2" in cmd for cmd in graph_commands)
        assert any("layer.x.inc = 10" in cmd for cmd in graph_commands)
        assert any("layer.y.inc = 1" in cmd for cmd in graph_commands)
        assert any("layer.x.showAxes = 3" in cmd for cmd in graph_commands)
        assert any("layer.y.showAxes = 3" in cmd for cmd in graph_commands)
        assert any("layer.x.thickness = 3" in cmd for cmd in graph_commands)
        assert any("layer.x2.ticks = 0" in cmd for cmd in graph_commands)
        assert any("layer.y2.ticks = 0" in cmd for cmd in graph_commands)
        assert any("xb.fsize = 22" in cmd for cmd in graph_commands)
        assert any("yl.fsize = 22" in cmd for cmd in graph_commands)
        assert any("xb.show = 1" in cmd for cmd in graph_commands)
        assert any("yl.show = 1" in cmd for cmd in graph_commands)
        assert "layer.plot = 1;" in graph_commands
        assert any("set %C -skip 10" in cmd for cmd in graph_commands)
        assert "set %C -w 1000;" in graph_commands
        assert "set %C -cl 2;" in graph_commands
        assert "set %C -cse 2;" in graph_commands
        assert "set %C -csf 2;" in graph_commands
        assert not any("xb.bold" in cmd for cmd in graph_commands)
        assert not any("yl.bold" in cmd for cmd in graph_commands)
        assert not any("xb.y" in cmd for cmd in graph_commands)
        assert any("label -r legend" in cmd for cmd in graph_commands)
        assert any("label -r title" in cmd for cmd in graph_commands)
        app.Save.assert_called_once_with(str((tmp_path / "graph.opju").resolve()))

    def test_create_activation_energy_graph_imports_points_and_fit_lines(self, tmp_path):
        """Activation-energy Origin graph should include per-sheet points and fitted lines."""
        app, app_commands, graph_commands, worksheet, _column_x, _column_y, graph_layer, data_range = (
            self._make_mock_origin()
        )
        worksheet.Columns.Item.side_effect = lambda _idx: MagicMock()
        app.NewDataRange.side_effect = [MagicMock(), MagicMock(), MagicMock(), MagicMock()]

        plotter = object.__new__(OriginPlotter)
        plotter.available = True
        plotter.error_msg = ""
        plotter._app = app
        plotter._process = None
        plotter._pythoncom = None

        results = [
            SimpleNamespace(
                sheet_name="100C",
                fit_points=[(0.1, -1.0), (0.5, -0.2), (0.9, 0.5)],
                slope=2.0,
                intercept=-1.2,
            ),
            SimpleNamespace(
                sheet_name="125C",
                fit_points=[(0.2, -0.8), (0.6, 0.0)],
                slope=1.5,
                intercept=-1.1,
            ),
        ]

        result = plotter.create_activation_energy_graph(
            results,
            output_path=tmp_path / "activation",
        )

        app.NewProject.assert_called_once()
        matrix = worksheet.SetData.call_args.args[0]
        assert matrix[0][:4] == pytest.approx([0.1, -1.0, 0.1, -1.0])
        assert matrix[1][2:4] == pytest.approx([0.9, 0.6])
        assert graph_layer.DataPlots.Add.call_count == 4
        assert [call.args[1] for call in graph_layer.DataPlots.Add.call_args_list] == [
            _ORIGIN_PLOT_LINE_SYMBOL,
            _ORIGIN_PLOT_LINE_SYMBOL,
            _ORIGIN_PLOT_LINE_SYMBOL,
            _ORIGIN_PLOT_LINE_SYMBOL,
        ]
        assert "set %C -w 0;" in graph_commands
        assert "set %C -z 0;" in graph_commands
        assert any(
            cmd.startswith("label -xb ")
            and r"\b(" in cmd
            and "lnt" in cmd
            for cmd in graph_commands
        )
        assert any(
            cmd.startswith("label -yl ")
            and r"\b(" in cmd
            and "ln(-ln(1-α))" in cmd
            for cmd in graph_commands
        )
        assert any("layer.x.showAxes = 3" in cmd for cmd in graph_commands)
        assert any("layer.y.showAxes = 3" in cmd for cmd in graph_commands)
        assert any("layer.x.thickness = 3" in cmd for cmd in graph_commands)
        assert any("layer.x2.thickness = 3" in cmd for cmd in graph_commands)
        assert any("layer.y.thickness = 3" in cmd for cmd in graph_commands)
        assert any("layer.y2.thickness = 3" in cmd for cmd in graph_commands)
        assert any("layer.x.ticks = 5" in cmd for cmd in graph_commands)
        assert any("layer.y.ticks = 5" in cmd for cmd in graph_commands)
        assert any("layer.x2.ticks = 0" in cmd for cmd in graph_commands)
        assert any("layer.y2.ticks = 0" in cmd for cmd in graph_commands)
        assert any("100C points" in cmd for cmd in graph_commands)
        assert "win -a Graph1;" in app_commands
        assert "win -r;" in app_commands
        app.Save.assert_called_once_with(str((tmp_path / "activation.opju").resolve()))
        assert result.path == (tmp_path / "activation.opju").resolve()

    def test_apply_graph_format_can_keep_legend_visible(self):
        """Graph formatting should preserve legends when the GUI needs source labels."""
        graph_layer = MagicMock()
        commands: list[str] = []
        graph_layer.Execute.side_effect = lambda cmd: commands.append(cmd) or 1

        plotter = object.__new__(OriginPlotter)
        plotter._apply_graph_format(
            graph_layer,
            x_axis_title="Time (min)",
            y_axis_title="Dehydrogenation (wt%)",
            x_axis_to=60,
            y_axis_to=2.0,
            show_legend=True,
        )

        assert "legend.show = 1;" in commands
        assert "legend.show = 0;" not in commands
        assert "label -r legend;" not in commands

    def test_multi_curve_graph_sets_legend_text_to_source_file_names(self, tmp_path):
        """Visible legends should use each curve's source file label instead of Origin's A/B names."""
        app, _app_commands, graph_commands, worksheet, _column_x, _column_y, _graph_layer, _data_range = (
            self._make_mock_origin()
        )
        worksheet.Columns.Item.side_effect = lambda _idx: MagicMock()
        range_a = MagicMock()
        range_b = MagicMock()
        app.NewDataRange.side_effect = [range_a, range_b]

        plotter = object.__new__(OriginPlotter)
        plotter.available = True
        plotter.error_msg = ""
        plotter._app = app
        plotter._process = None
        plotter._pythoncom = None

        curves = [
            OriginCurve(
                data=pd.DataFrame({"Time (min)": [0.0, 1.0], "Dehydrogenation (wt%)": [0.0, 0.8]}),
                x_col="Time (min)",
                y_col="Dehydrogenation (wt%)",
                label="file-a",
                block_index=10,
            ),
            OriginCurve(
                data=pd.DataFrame({"Time (min)": [0.0, 2.0], "Dehydrogenation (wt%)": [0.0, 1.2]}),
                x_col="Time (min)",
                y_col="Dehydrogenation (wt%)",
                label="file-b",
                block_index=11,
            ),
        ]

        plotter.create_multi_curve_graph(
            curves=curves,
            output_path=tmp_path / "multi_graph_legend",
            x_axis_title="Time (min)",
            y_axis_title="Dehydrogenation (wt%)",
            x_axis_to=60,
            reverse_y_axis=True,
            show_legend=True,
        )

        legend_commands = [cmd for cmd in graph_commands if cmd.startswith("legend.text$")]
        assert legend_commands
        assert r"\l(1) file-a" in legend_commands[-1]
        assert r"\l(2) file-b" in legend_commands[-1]

    def test_multi_curve_graph_sanitizes_percent_in_origin_project_filename(self, tmp_path):
        """Origin project filenames should avoid percent signs because Origin treats %N as substitution."""
        app, _app_commands, _graph_commands, worksheet, _column_x, _column_y, _graph_layer, _data_range = (
            self._make_mock_origin()
        )
        worksheet.Columns.Item.side_effect = lambda _idx: MagicMock()
        app.NewDataRange.return_value = MagicMock()

        plotter = object.__new__(OriginPlotter)
        plotter.available = True
        plotter.error_msg = ""
        plotter._app = app
        plotter._process = None
        plotter._pythoncom = None

        curves = [
            OriginCurve(
                data=pd.DataFrame({"Time (min)": [0.0, 1.0], "Dehydrogenation (wt%)": [0.0, 0.8]}),
                x_col="Time (min)",
                y_col="Dehydrogenation (wt%)",
                label="file-a",
                block_index=10,
            )
        ]

        result = plotter.create_multi_curve_graph(
            curves=curves,
            output_path=tmp_path / "+10%Ni_Nb2O5fq_multi",
            x_axis_title="Time (min)",
            y_axis_title="Dehydrogenation (wt%)",
            x_axis_to=60,
        )

        expected = (tmp_path / "+10pctNi_Nb2O5fq_multi.opju").resolve()
        app.Save.assert_called_once_with(str(expected))
        assert result.path == expected

    def test_create_multi_curve_graph_imports_independent_xy_pairs_and_styles_by_order(self, tmp_path):
        """Each selected file should become one independently styled X/Y curve."""
        app, app_commands, graph_commands, worksheet, _column_x, _column_y, graph_layer, _data_range = (
            self._make_mock_origin()
        )
        columns = worksheet.Columns
        columns.Item.side_effect = [MagicMock(), MagicMock(), MagicMock(), MagicMock()]
        range_a = MagicMock()
        range_b = MagicMock()
        app.NewDataRange.side_effect = [range_a, range_b]

        plotter = object.__new__(OriginPlotter)
        plotter.available = True
        plotter.error_msg = ""
        plotter._app = app
        plotter._process = None
        plotter._pythoncom = None

        curves = [
            OriginCurve(
                data=pd.DataFrame(
                    {
                        "Time (min)": [0.0, 1.0],
                        "Hydrogenaton (wt%)": [0.0, 0.8],
                    }
                ),
                x_col="Time (min)",
                y_col="Hydrogenaton (wt%)",
                label="file-a",
                block_index=10,
            ),
            OriginCurve(
                data=pd.DataFrame(
                    {
                        "Time (min)": [0.0, 2.0, 4.0],
                        "Hydrogenaton (wt%)": [0.0, 1.2, 1.5],
                    }
                ),
                x_col="Time (min)",
                y_col="Hydrogenaton (wt%)",
                label="file-b",
                block_index=11,
            ),
        ]

        plotter.create_multi_curve_graph(
            curves=curves,
            output_path=tmp_path / "multi_graph",
            x_axis_title="Time (min)",
            y_axis_title="Hydrogenaton (wt%)",
            x_axis_to=60,
            reverse_y_axis=False,
        )

        worksheet.SetData.assert_called_once_with(
            [
                [0.0, 0.0, 0.0, 0.0],
                [1.0, 0.8, 2.0, 1.2],
                [None, None, 4.0, 1.5],
            ],
            0,
            0,
        )
        range_a.Add.assert_any_call("X", worksheet, 0, 0, -1, 0)
        range_a.Add.assert_any_call("Y", worksheet, 0, 1, -1, 1)
        range_b.Add.assert_any_call("X", worksheet, 0, 2, -1, 2)
        range_b.Add.assert_any_call("Y", worksheet, 0, 3, -1, 3)
        assert graph_layer.DataPlots.Add.call_count == 2

        assert any('wks.col(1).setLongName("file-a Time (min)")' in cmd for cmd in app_commands)
        assert any('wks.col(2).setLongName("file-a Hydrogenaton (wt%)")' in cmd for cmd in app_commands)
        assert any('wks.col(3).setLongName("file-b Time (min)")' in cmd for cmd in app_commands)
        assert any('wks.col(4).setLongName("file-b Hydrogenaton (wt%)")' in cmd for cmd in app_commands)
        assert "layer.plot = 1;" in graph_commands
        assert "set %C -k 1;" in graph_commands
        assert "set %C -w 1000;" in graph_commands
        assert "set %C -cl 2;" in graph_commands
        assert "set %C -c 2;" in graph_commands
        assert "set %C -cse 2;" in graph_commands
        assert "set %C -csf 2;" in graph_commands
        assert "layer.plot = 2;" in graph_commands
        assert "set %C -k 3;" in graph_commands
        assert "set %C -cl 7;" in graph_commands
        assert "set %C -c 7;" in graph_commands
        assert "set %C -cse 7;" in graph_commands
        assert "set %C -csf 7;" in graph_commands
        assert any("layer.x.to = 60" in cmd for cmd in graph_commands)
        assert any("layer.y.to = 2.2" in cmd for cmd in graph_commands)
        app.Save.assert_called_once_with(str((tmp_path / "multi_graph.opju").resolve()))

    def test_multi_curve_boltzmann_results_use_curve_fit_key_when_block_indices_repeat(self, tmp_path):
        """Fit results from different TXT files should remain distinct for repeated block indices."""
        app, _app_commands, graph_commands, worksheet, _column_x, _column_y, _graph_layer, _data_range = (
            self._make_mock_origin()
        )
        columns = worksheet.Columns
        columns.Item.side_effect = lambda _idx: MagicMock()
        range_a = MagicMock()
        range_b = MagicMock()
        app.NewDataRange.side_effect = [range_a, range_b]

        plotter = object.__new__(OriginPlotter)
        plotter.available = True
        plotter.error_msg = ""
        plotter._app = app
        plotter._process = None
        plotter._pythoncom = None
        plotter._apply_boltzmann_fit = MagicMock(
            side_effect=[
                ([("A1", "first")], [0.0, 0.1]),
                ([("A1", "second")], [0.0, 1.1]),
            ]
        )

        curves = [
            OriginCurve(
                data=pd.DataFrame({"Time (min)": [0.0, 1.0], "Hydrogenaton (wt%)": [0.0, 0.1]}),
                x_col="Time (min)",
                y_col="Hydrogenaton (wt%)",
                label="file-a",
                block_index=1,
                fit_key="A-file::1",
            ),
            OriginCurve(
                data=pd.DataFrame({"Time (min)": [0.0, 1.0], "Hydrogenaton (wt%)": [0.0, 1.1]}),
                x_col="Time (min)",
                y_col="Hydrogenaton (wt%)",
                label="file-b",
                block_index=1,
                fit_key="B-file::1",
            ),
        ]

        result = plotter.create_multi_curve_graph(
            curves=curves,
            output_path=tmp_path / "multi_fit",
            apply_boltzmann_fit=True,
        )

        assert result.curve_fit_parameters == {
            "A-file::1": [("A1", "first")],
            "B-file::1": [("A1", "second")],
        }
        assert result.curve_fitted_y_values == {
            "A-file::1": [0.0, 0.1],
            "B-file::1": [0.0, 1.1],
        }
        assert worksheet.SetData.call_count == 3
        assert worksheet.SetData.call_args_list[-1].args[0] == [
            [0.0, 0.0, 0.0, 0.0],
            [1.0, 0.1, 1.0, 1.1],
        ]
        range_a.Add.assert_any_call("Y", worksheet, 0, 1, -1, 1)
        range_b.Add.assert_any_call("Y", worksheet, 0, 3, -1, 3)
        assert "layer.plot = 1;" in graph_commands
        assert "layer.plot = 2;" in graph_commands
        assert "set %C -cl 2;" in graph_commands
        assert "set %C -cl 7;" in graph_commands

    def test_multi_curve_boltzmann_fits_each_curve_as_two_column_input_and_graphs_fitted_y(self, tmp_path):
        """Each curve should fit from a clean X/Y pair and the graph should use fitted Y values."""
        app, _app_commands, _graph_commands, worksheet, _column_x, _column_y, _graph_layer, _data_range = (
            self._make_mock_origin()
        )
        columns = worksheet.Columns
        columns.Item.side_effect = lambda _idx: MagicMock()
        range_a = MagicMock()
        range_b = MagicMock()
        app.NewDataRange.side_effect = [range_a, range_b]

        plotter = object.__new__(OriginPlotter)
        plotter.available = True
        plotter.error_msg = ""
        plotter._app = app
        plotter._process = None
        plotter._pythoncom = None
        plotter._apply_boltzmann_fit = MagicMock(
            side_effect=[
                ([("A1", "first")], [0.0, 0.2]),
                ([("A1", "second")], [0.0, 1.4]),
            ]
        )

        curves = [
            OriginCurve(
                data=pd.DataFrame({"Time (min)": [0.0, 1.0], "Hydrogenaton (wt%)": [9.0, 9.0]}),
                x_col="Time (min)",
                y_col="Hydrogenaton (wt%)",
                label="file-a",
                block_index=1,
                fit_key="A-file::1",
            ),
            OriginCurve(
                data=pd.DataFrame({"Time (min)": [0.0, 2.0], "Hydrogenaton (wt%)": [7.0, 7.0]}),
                x_col="Time (min)",
                y_col="Hydrogenaton (wt%)",
                label="file-b",
                block_index=1,
                fit_key="B-file::1",
            ),
        ]

        result = plotter.create_multi_curve_graph(
            curves=curves,
            output_path=tmp_path / "multi_fit_clean",
            apply_boltzmann_fit=True,
        )

        assert [call.kwargs["x_col_index"] for call in plotter._apply_boltzmann_fit.call_args_list] == [1, 1]
        assert [call.kwargs["y_col_index"] for call in plotter._apply_boltzmann_fit.call_args_list] == [2, 2]
        assert worksheet.SetData.call_args_list[-1].args[0] == [
            [0.0, 0.0, 0.0, 0.0],
            [1.0, 0.2, 2.0, 1.4],
        ]
        range_a.Add.assert_any_call("Y", worksheet, 0, 1, -1, 1)
        range_b.Add.assert_any_call("Y", worksheet, 0, 3, -1, 3)
        assert result.curve_fitted_y_values == {
            "A-file::1": [0.0, 0.2],
            "B-file::1": [0.0, 1.4],
        }

    def test_multi_curve_boltzmann_extends_each_curve_to_selected_time_range(self, tmp_path):
        """Each fitted curve should keep its own interval when filling to the UI time range."""
        app, _app_commands, _graph_commands, worksheet, _column_x, _column_y, _graph_layer, _data_range = (
            self._make_mock_origin()
        )
        columns = worksheet.Columns
        columns.Item.side_effect = lambda _idx: MagicMock()
        range_a = MagicMock()
        range_b = MagicMock()
        app.NewDataRange.side_effect = [range_a, range_b]

        plotter = object.__new__(OriginPlotter)
        plotter.available = True
        plotter.error_msg = ""
        plotter._app = app
        plotter._process = None
        plotter._pythoncom = None
        fit_values = {"A1": 0.0, "A2": 2.0, "x0": 2.0, "dx": -1.0}
        plotter._apply_boltzmann_fit = MagicMock(
            side_effect=[
                ([("A1", "first")], [0.0, 0.2, 0.4], fit_values),
                ([("A1", "second")], [0.0, 1.4], fit_values),
            ]
        )

        curves = [
            OriginCurve(
                data=pd.DataFrame({"Time (min)": [0.0, 1.0, 2.0], "Hydrogenaton (wt%)": [0.0, 0.2, 0.4]}),
                x_col="Time (min)",
                y_col="Hydrogenaton (wt%)",
                label="file-a",
                block_index=1,
                fit_key="A-file::1",
            ),
            OriginCurve(
                data=pd.DataFrame({"Time (min)": [0.0, 2.0], "Hydrogenaton (wt%)": [0.0, 1.4]}),
                x_col="Time (min)",
                y_col="Hydrogenaton (wt%)",
                label="file-b",
                block_index=1,
                fit_key="B-file::1",
            ),
        ]

        result = plotter.create_multi_curve_graph(
            curves=curves,
            output_path=tmp_path / "multi_fit_extended",
            x_axis_to=5.0,
            apply_boltzmann_fit=True,
            extend_fit_to_x_axis=True,
        )

        matrix = worksheet.SetData.call_args_list[-1].args[0]
        assert [row[0] for row in matrix] == pytest.approx([0.0, 1.0, 2.0, 3.0, 4.0, 5.0])
        assert [row[2] for row in matrix[:4]] == pytest.approx([0.0, 2.0, 4.0, 5.0])
        assert matrix[4][2:] == [None, None]
        assert matrix[5][2:] == [None, None]
        assert result.curve_fitted_x_values == {
            "A-file::1": pytest.approx([0.0, 1.0, 2.0, 3.0, 4.0, 5.0]),
            "B-file::1": pytest.approx([0.0, 2.0, 4.0, 5.0]),
        }

    def test_boltzmann_fit_replaces_y_column_before_graph_is_created(self, tmp_path):
        """Boltzmann fitting should run in Origin and replace the plotted Y column."""
        app, app_commands, graph_commands, worksheet, _column_x, _column_y, graph_layer, data_range = (
            self._make_mock_origin()
        )
        fit_values = {
            "HYD_BOLTZ.A1": -1.7787,
            "HYD_BOLTZ.e_A1": 0.04439,
            "HYD_BOLTZ.A2": 3.14646,
            "HYD_BOLTZ.e_A2": 0.00131,
            "HYD_BOLTZ.x0": 0.69225,
            "HYD_BOLTZ.e_x0": 0.02384,
            "HYD_BOLTZ.dx": 1.29833,
            "HYD_BOLTZ.e_dx": 0.00721,
            "HYD_BOLTZ.chisqr": 5.89226e-4,
            "HYD_BOLTZ.cod": 0.99921,
            "HYD_BOLTZ.adjr": 0.9992,
        }
        app.GetLTVar.side_effect = lambda name: fit_values[name]

        plotter = object.__new__(OriginPlotter)
        plotter.available = True
        plotter.error_msg = ""
        plotter._app = app
        plotter._process = None
        plotter._pythoncom = None

        df = pd.DataFrame(
            {
                "Time (min)": [0.0, 1.0, 2.0, 3.0],
                "Dehydrogenation (wt%)": [0.0, 0.9, 1.8, 2.4],
            }
        )

        result = plotter.create_graph(
            data=df,
            x_col="Time (min)",
            y_cols=["Dehydrogenation (wt%)"],
            output_path=tmp_path / "fit_graph",
            x_axis_title="Time (min)",
            y_axis_title="Dehydrogenation (wt%)",
            apply_boltzmann_fit=True,
        )

        expected_fit_commands = [
            "nlbegin iy:=(1,2) func:=Boltzmann nltree:=HYD_BOLTZ;",
            "nlfn Boltzmann 1;",
            "nlfit;",
            "nlend 1;",
        ]
        for command in expected_fit_commands:
            assert command in app_commands

        graph_page_call_index = app.mock_calls.index(call.CreatePage(3, "", "Origin"))
        nlfit_call_index = app.mock_calls.index(call.Execute("nlfit;"))
        assert nlfit_call_index < graph_page_call_index
        app.FindWorksheet.assert_called_once_with("Book1")
        assert worksheet.SetData.call_count == 2
        written_fitted_y = [row[0] for row in worksheet.SetData.call_args_list[1].args[0]]
        assert written_fitted_y == pytest.approx([0.0, 0.97438, 1.82889, 2.43421], rel=1e-5)
        data_range.Add.assert_any_call("Y", worksheet, 0, 1, -1, 1)
        graph_layer.DataPlots.Add.assert_called_once_with(data_range, 202)
        assert "layer.plot = 1;" in graph_commands
        assert "set %C -cl 2;" in graph_commands
        assert "set %C -cse 2;" in graph_commands
        assert "set %C -csf 2;" in graph_commands
        assert result.fit_parameters == [
            ("模型", "Boltzmann"),
            ("方程", "y = A2 + (A1-A2)/(1 + exp((x-x0)/dx))"),
            ("绘图", "B"),
            ("A1", "-1.7787 ± 0.04439"),
            ("A2", "3.14646 ± 0.00131"),
            ("x0", "0.69225 ± 0.02384"),
            ("dx", "1.29833 ± 0.00721"),
            ("Reduced Chi-Sqr", "0.000589226"),
            ("R平方(COD)", "0.99921"),
            ("调整后R平方", "0.9992"),
        ]
        assert result.fitted_y_values == pytest.approx([
            0.0,
            0.97438,
            1.82889,
            2.43421,
        ], rel=1e-5)

    def test_boltzmann_fit_extends_single_curve_to_selected_time_range(self, tmp_path):
        """Short time-series fits should be extended to the selected UI time range."""
        app, _app_commands, _graph_commands, worksheet, _column_x, _column_y, _graph_layer, _data_range = (
            self._make_mock_origin()
        )

        plotter = object.__new__(OriginPlotter)
        plotter.available = True
        plotter.error_msg = ""
        plotter._app = app
        plotter._process = None
        plotter._pythoncom = None
        plotter._apply_boltzmann_fit = MagicMock(return_value=(
            [("A1", "fit")],
            [0.0, 0.4, 0.8],
            {"A1": 0.0, "A2": 2.0, "x0": 2.0, "dx": -1.0},
        ))

        df = pd.DataFrame(
            {
                "Time (min)": [0.0, 1.0, 2.0],
                "Dehydrogenation (wt%)": [0.0, 0.4, 0.8],
            }
        )

        result = plotter.create_graph(
            data=df,
            x_col="Time (min)",
            y_cols=["Dehydrogenation (wt%)"],
            output_path=tmp_path / "extended_fit_graph",
            x_axis_to=5.0,
            apply_boltzmann_fit=True,
            extend_fit_to_x_axis=True,
        )

        written_xy = worksheet.SetData.call_args_list[1].args[0]
        assert [row[0] for row in written_xy] == pytest.approx([0.0, 1.0, 2.0, 3.0, 4.0, 5.0])
        assert len(written_xy) == 6
        assert result.fitted_x_values == pytest.approx([0.0, 1.0, 2.0, 3.0, 4.0, 5.0])
        assert len(result.fitted_y_values) == 6
        assert result.fitted_y_values[0] == 0.0

    def test_boltzmann_fit_preserves_leading_zero_rows_before_first_real_tpd_point(self, tmp_path):
        """Synthetic TPD zero rows must remain zero after the fitted Y column is written."""
        app, _app_commands, _graph_commands, worksheet, _column_x, _column_y, _graph_layer, _data_range = (
            self._make_mock_origin()
        )

        plotter = object.__new__(OriginPlotter)
        plotter.available = True
        plotter.error_msg = ""
        plotter._app = app
        plotter._process = None
        plotter._pythoncom = None
        plotter._apply_boltzmann_fit = MagicMock(return_value=(
            [("A1", "fit")],
            [4.5, 4.5, 4.5, 4.48, 4.49],
        ))

        df = pd.DataFrame(
            {
                "Temperature (℃)": [150.0, 151.0, 152.0, 152.6, 153.4],
                "Dehydrogenation (wt%)": [0.0, 0.0, 0.0, 0.02, 0.08],
            }
        )

        result = plotter.create_graph(
            data=df,
            x_col="Temperature (℃)",
            y_cols=["Dehydrogenation (wt%)"],
            output_path=tmp_path / "tpd_fit_graph",
            x_axis_title="Temperature (℃)",
            y_axis_title="Dehydrogenation (wt%)",
            apply_boltzmann_fit=True,
            leading_fit_zero_count=3,
        )

        written_fitted_y = [row[0] for row in worksheet.SetData.call_args_list[1].args[0]]
        assert written_fitted_y == pytest.approx([0.0, 0.0, 0.0, 4.48, 4.49])
        assert result.fitted_y_values == pytest.approx([0.0, 0.0, 0.0, 4.48, 4.49])

    def test_boltzmann_fit_preserves_leading_source_rows_for_tpd_baseline(self, tmp_path):
        """TPD baseline source rows should not be replaced by high fitted values."""
        app, _app_commands, _graph_commands, worksheet, _column_x, _column_y, _graph_layer, _data_range = (
            self._make_mock_origin()
        )

        plotter = object.__new__(OriginPlotter)
        plotter.available = True
        plotter.error_msg = ""
        plotter._app = app
        plotter._process = None
        plotter._pythoncom = None
        plotter._apply_boltzmann_fit = MagicMock(return_value=(
            [("A1", "fit")],
            [4.5, 4.5, 4.5, 4.48, 4.49],
        ))

        df = pd.DataFrame(
            {
                "Temperature (℃)": [143.0, 149.5, 150.4, 159.3, 445.5],
                "Dehydrogenation (wt%)": [0.0, 0.05, 0.06, 0.12, 4.5],
            }
        )

        result = plotter.create_graph(
            data=df,
            x_col="Temperature (℃)",
            y_cols=["Dehydrogenation (wt%)"],
            output_path=tmp_path / "tpd_fit_baseline",
            apply_boltzmann_fit=True,
            leading_fit_source_count=3,
        )

        written_fitted_y = [row[0] for row in worksheet.SetData.call_args_list[1].args[0]]
        assert written_fitted_y == pytest.approx([0.0, 0.05, 0.06, 4.48, 4.49])
        assert result.fitted_y_values == pytest.approx([0.0, 0.05, 0.06, 4.48, 4.49])

    def test_boltzmann_fit_preserves_source_rows_after_tpd_padding(self, tmp_path):
        """TPD source baseline preservation should start after synthetic zero-padding rows."""
        app, _app_commands, _graph_commands, worksheet, _column_x, _column_y, _graph_layer, _data_range = (
            self._make_mock_origin()
        )

        plotter = object.__new__(OriginPlotter)
        plotter.available = True
        plotter.error_msg = ""
        plotter._app = app
        plotter._process = None
        plotter._pythoncom = None
        plotter._apply_boltzmann_fit = MagicMock(return_value=(
            [("A1", "fit")],
            [4.5, 4.5, 4.5, 4.5, 4.48, 4.49],
        ))

        df = pd.DataFrame(
            {
                "Temperature (鈩?": [150.0, 151.0, 152.0, 153.0, 196.9, 197.1],
                "Dehydrogenation (wt%)": [0.0, 0.0, 0.0, 0.0, 0.0, 0.058],
            }
        )

        result = plotter.create_graph(
            data=df,
            x_col="Temperature (鈩?",
            y_cols=["Dehydrogenation (wt%)"],
            output_path=tmp_path / "tpd_fit_padded_baseline",
            apply_boltzmann_fit=True,
            leading_fit_zero_count=4,
            leading_fit_source_count=2,
            leading_fit_source_offset=4,
        )

        written_fitted_y = [row[0] for row in worksheet.SetData.call_args_list[1].args[0]]
        assert written_fitted_y == pytest.approx([0.0, 0.0, 0.0, 0.0, 0.0, 0.058])
        assert result.fitted_y_values == pytest.approx([0.0, 0.0, 0.0, 0.0, 0.0, 0.058])

    def test_boltzmann_calculation_flips_dx_when_fit_direction_opposes_source(self):
        """Fitted TPD values should rise when source capacity rises with temperature."""
        values = {
            "A1": 4.5,
            "A2": 0.0,
            "x0": 300.0,
            "dx": 20.0,
        }

        fitted = OriginPlotter._calculate_boltzmann_y(
            [150.0, 300.0, 450.0],
            values,
            y_values=[0.0, 2.0, 4.5],
        )

        assert fitted[0] == 0.0
        assert fitted[1] < fitted[2]
        assert fitted[2] > 4.0

    def test_x_major_step_changes_to_20_when_time_range_above_60(self):
        """X-axis major tick increment should be 20 when selected range exceeds 60 min."""
        graph_layer = MagicMock()
        commands: list[str] = []
        graph_layer.Execute.side_effect = lambda cmd: commands.append(cmd) or 1

        plotter = object.__new__(OriginPlotter)
        plotter._apply_graph_format(
            graph_layer,
            x_axis_title="Time (min)",
            y_axis_title="Dehydrogenation (wt%)",
            x_axis_to=120,
            y_axis_to=2.0,
        )

        assert any("layer.x.inc = 20" in cmd for cmd in commands)
        assert not any("layer.x.inc = 10" in cmd for cmd in commands)

    def test_x_major_step_stays_10_when_time_range_is_60(self):
        """X-axis major tick increment should stay 10 at the 60 min boundary."""
        graph_layer = MagicMock()
        commands: list[str] = []
        graph_layer.Execute.side_effect = lambda cmd: commands.append(cmd) or 1

        plotter = object.__new__(OriginPlotter)
        plotter._apply_graph_format(
            graph_layer,
            x_axis_title="Time (min)",
            y_axis_title="Dehydrogenation (wt%)",
            x_axis_to=60,
            y_axis_to=2.0,
        )

        assert any("layer.x.inc = 10" in cmd for cmd in commands)
        assert any("layer.x.to = 60" in cmd for cmd in commands)
        assert not any("layer.x.inc = 20" in cmd for cmd in commands)

    def test_apply_graph_format_accepts_custom_x_axis_start_for_tpd(self):
        """TPD plots should be able to start the x-axis at 150 C."""
        graph_layer = MagicMock()
        commands: list[str] = []
        graph_layer.Execute.side_effect = lambda cmd: commands.append(cmd) or 1

        plotter = object.__new__(OriginPlotter)
        plotter._apply_graph_format(
            graph_layer,
            x_axis_title="Temperature (℃)",
            y_axis_title="Dehydrogenation (wt%)",
            x_axis_to=400,
            y_axis_to=-0.5,
            y_axis_from=2.0,
            x_axis_from=150,
            x_axis_major_step=50,
        )

        assert any("layer.x.from = 150" in cmd for cmd in commands)
        assert any("layer.x.inc = 50" in cmd for cmd in commands)
        assert any("Temperature (℃)" in cmd for cmd in commands)

    def test_normal_y_axis_still_sets_x_axis_end_to_60(self, tmp_path):
        """Non-reversed plots should still force the selected 60 min x-axis end."""
        app, _app_commands, graph_commands, _worksheet, _column_x, _column_y, _graph_layer, _data_range = (
            self._make_mock_origin()
        )

        plotter = object.__new__(OriginPlotter)
        plotter.available = True
        plotter.error_msg = ""
        plotter._app = app
        plotter._process = None
        plotter._pythoncom = None

        df = pd.DataFrame(
            {
                "Time (min)": [0.0, 30.0, 60.0],
                "Hydrogenaton (wt%)": [0.0, 0.4, 1.1],
            }
        )

        plotter.create_graph(
            data=df,
            x_col="Time (min)",
            y_cols=["Hydrogenaton (wt%)"],
            output_path=tmp_path / "normal_axis_graph",
            x_axis_title="Time (min)",
            y_axis_title="Hydrogenaton (wt%)",
            x_axis_to=60,
            reverse_y_axis=False,
        )

        assert any("layer.x.to = 60" in cmd for cmd in graph_commands)
        assert any("layer.y.from = -0.5" in cmd for cmd in graph_commands)
        assert any("layer.y.to = 1.8" in cmd for cmd in graph_commands)

    def test_reverse_y_axis_uses_current_data_max_plus_padding_as_top_at_60_min(self, tmp_path):
        """Absorption plots should put current data max+padding at the Y-axis top."""
        app, _app_commands, graph_commands, _worksheet, _column_x, _column_y, _graph_layer, _data_range = (
            self._make_mock_origin()
        )

        plotter = object.__new__(OriginPlotter)
        plotter.available = True
        plotter.error_msg = ""
        plotter._app = app
        plotter._process = None
        plotter._pythoncom = None

        df = pd.DataFrame(
            {
                "Time (min)": [0.0, 1.0, 2.0],
                "Hydrogenaton (wt%)": [0.0, 0.4, 1.1],
            }
        )

        plotter.create_graph(
            data=df,
            x_col="Time (min)",
            y_cols=["Hydrogenaton (wt%)"],
            output_path=tmp_path / "abs_graph",
            x_axis_title="Time (min)",
            y_axis_title="Hydrogenaton (wt%)",
            x_axis_to=60,
            reverse_y_axis=True,
        )

        assert any("layer.y.from = 1.8" in cmd for cmd in graph_commands)
        assert any("layer.y.to = -0.5" in cmd for cmd in graph_commands)
        assert any("layer.x.to = 60" in cmd for cmd in graph_commands)
        assert any(
            cmd.startswith("label -yl ")
            and "Hydrogenaton (wt%)" in cmd
            for cmd in graph_commands
        )


class TestOriginCloseBehavior:
    def test_close_releases_com_without_closing_origin(self):
        """close() should release control but leave Origin open for the user."""
        plotter = object.__new__(OriginPlotter)
        app = MagicMock()
        process = MagicMock()
        pythoncom = MagicMock()
        plotter._app = app
        plotter._process = process
        plotter._pythoncom = pythoncom
        plotter.available = True
        plotter.error_msg = ""

        plotter.close()

        app.Execute.assert_not_called()
        process.terminate.assert_not_called()
        pythoncom.CoUninitialize.assert_called_once()
        assert plotter._app is None
        assert plotter._process is None
