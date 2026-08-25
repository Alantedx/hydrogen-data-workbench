"""Tests for the extracted result-panel builder."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from views.result_panel import build_result_panel


def test_build_result_panel_preserves_widget_contract():
    app = SimpleNamespace(
        var_outdir=MagicMock(),
        _theme_color=MagicMock(side_effect=lambda key: f"color-{key}"),
        _show_result_tab=MagicMock(),
        _refresh_runs_tree=MagicMock(),
        _on_select_outdir=MagicMock(),
        _open_output_folder=MagicMock(),
    )
    paned = MagicMock()
    right = MagicMock()
    tab_bar = MagicMock()
    result_panel = MagicMock()
    tab_summary = MagicMock()
    tab_runs = MagicMock()
    tab_output = MagicMock()
    frames = [right, tab_bar, result_panel, tab_summary, tab_runs, tab_output]
    result_tab_var = MagicMock()
    summary_var = MagicMock()
    summary_var.get.return_value = "initial summary"
    summary_text = MagicMock()
    tree_runs = MagicMock()
    tab_buttons = [MagicMock(), MagicMock(), MagicMock()]
    output_buttons = [MagicMock(), MagicMock()]
    buttons = tab_buttons + output_buttons

    with patch("views.result_panel.ttk.Frame", side_effect=frames):
        with patch("views.result_panel.ttk.Label"):
            with patch("views.result_panel.ttk.Button", side_effect=buttons) as button:
                with patch("views.result_panel.ttk.Treeview", return_value=tree_runs):
                    with patch(
                        "views.result_panel.tk.StringVar",
                        side_effect=[result_tab_var, summary_var],
                    ):
                        with patch("views.result_panel.tk.Text", return_value=summary_text):
                            build_result_panel(app, paned)

    paned.add.assert_called_once_with(right, weight=2)
    assert app.var_result_tab is result_tab_var
    assert app.var_result_summary is summary_var
    assert app.result_panel is result_panel
    assert app.tab_summary is tab_summary
    assert app.tab_runs is tab_runs
    assert app.tab_output is tab_output
    assert app.summary_text is summary_text
    assert app.tree_runs is tree_runs
    assert app.result_tab_buttons == {
        "summary": tab_buttons[0],
        "runs": tab_buttons[1],
        "output": tab_buttons[2],
    }
    tree_runs.heading.assert_any_call("time", text="批次")
    tree_runs.heading.assert_any_call("workflow", text="流程")
    tree_runs.heading.assert_any_call("status", text="状态")
    tree_runs.column.assert_any_call("time", width=105, anchor="w")
    tree_runs.column.assert_any_call("workflow", width=70, anchor="center")
    tree_runs.column.assert_any_call("status", width=60, anchor="center")
    summary_text.insert.assert_called_once_with("1.0", "initial summary")
    summary_text.configure.assert_called_once_with(state="disabled")
    app._refresh_runs_tree.assert_called_once_with()
    app._show_result_tab.assert_called_once_with("summary")

    app._show_result_tab.reset_mock()
    button.call_args_list[1].kwargs["command"]()
    app._show_result_tab.assert_called_once_with("runs")
