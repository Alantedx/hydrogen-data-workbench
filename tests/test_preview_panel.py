"""Tests for the extracted preview-panel builder."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from views.preview_panel import build_preview_panel


def test_build_preview_panel_preserves_widget_contract():
    app = SimpleNamespace()
    center = MagicMock()
    preview_frame = MagicMock()
    tree = MagicMock()
    scrollbar = MagicMock()
    checkbox_frame = MagicMock()

    with patch("views.preview_panel.ttk.LabelFrame", return_value=preview_frame) as label_frame:
        with patch("views.preview_panel.ttk.Treeview", return_value=tree) as treeview:
            with patch("views.preview_panel.ttk.Scrollbar", return_value=scrollbar) as scroll:
                with patch("views.preview_panel.ttk.Frame", return_value=checkbox_frame):
                    build_preview_panel(app, center)

    label_frame.assert_called_once_with(center, text="数据块预览", padding=4)
    treeview.assert_called_once_with(
        preview_frame,
        columns=("rows", "time_range", "status"),
        show="headings",
        height=10,
        selectmode="none",
    )
    assert app.tree is tree
    assert app.chk_frame is checkbox_frame
    tree.heading.assert_any_call("rows", text="行数")
    tree.heading.assert_any_call("time_range", text="时间范围")
    tree.heading.assert_any_call("status", text="状态")
    tree.column.assert_any_call("rows", width=60, anchor="center")
    tree.column.assert_any_call("time_range", width=150, anchor="center")
    tree.column.assert_any_call("status", width=110, anchor="center")
    scroll.assert_called_once_with(
        preview_frame,
        orient="vertical",
        command=tree.yview,
    )
    tree.configure.assert_called_once_with(yscrollcommand=scrollbar.set)
    tree.pack.assert_called_once_with(side="left", fill="both", expand=True)
    scrollbar.pack.assert_called_once_with(side="right", fill="y")
    checkbox_frame.pack.assert_called_once_with(fill="x", padx=2)
