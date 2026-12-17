"""Tests for the extracted output-panel builder."""

from types import SimpleNamespace
from unittest.mock import MagicMock, call, patch

from views.output_panel import build_output_panel


def test_build_output_panel_preserves_widget_contract():
    app = SimpleNamespace(
        _on_select_outdir=MagicMock(),
        _on_export_excel=MagicMock(),
        _on_export_origin=MagicMock(),
        _on_show_log=MagicMock(),
    )
    center = MagicMock()
    output_frame = MagicMock()
    actions_frame = MagicMock()
    output_dir_var = MagicMock()
    output_name_var = MagicMock()
    origin_status_var = MagicMock()
    output_dir_button = MagicMock()
    excel_button = MagicMock()
    origin_button = MagicMock()
    log_button = MagicMock()
    buttons = [output_dir_button, excel_button, origin_button, log_button]

    with patch(
        "views.output_panel.tk.StringVar",
        side_effect=[output_dir_var, output_name_var, origin_status_var],
    ) as string_var:
        with patch(
            "views.output_panel.ttk.LabelFrame", return_value=output_frame
        ) as label_frame:
            with patch("views.output_panel.ttk.Frame", return_value=actions_frame):
                with patch("views.output_panel.ttk.Button", side_effect=buttons) as button:
                    with patch("views.output_panel.ttk.Label"):
                        with patch("views.output_panel.ttk.Entry"):
                            build_output_panel(app, center)

    label_frame.assert_called_once_with(center, text="输出", padding=4)
    string_var.assert_has_calls([call(), call(), call(value="Origin: 检测中...")])
    assert app.var_outdir is output_dir_var
    assert app.var_output_name is output_name_var
    assert app.var_origin_status is origin_status_var
    assert app.btn_excel is excel_button
    assert app.btn_origin is origin_button
    button.assert_has_calls(
        [
            call(output_frame, text="输出目录", command=app._on_select_outdir),
            call(
                actions_frame,
                text="导出 Excel",
                style="Primary.TButton",
                command=app._on_export_excel,
                state="disabled",
            ),
            call(
                actions_frame,
                text="导出 Excel+Origin",
                style="Ghost.TButton",
                command=app._on_export_origin,
                state="disabled",
            ),
            call(actions_frame, text="查看日志", command=app._on_show_log),
        ]
    )
    output_dir_button.pack.assert_called_once_with(side="left")
    excel_button.pack.assert_called_once_with(side="left", padx=4)
    origin_button.pack.assert_called_once_with(side="left", padx=4)
    log_button.pack.assert_called_once_with(side="right", padx=4)
