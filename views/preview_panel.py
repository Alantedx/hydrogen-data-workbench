"""Data-block preview controls for the main window."""

from __future__ import annotations

from typing import Any
from tkinter import ttk


def build_preview_panel(app: Any, center: ttk.Frame) -> None:
    """Build the shared preview tree and checkbox container."""
    preview_frame = ttk.LabelFrame(center, text="数据块预览", padding=4)
    preview_frame.pack(fill="both", expand=True, padx=2, pady=2)

    columns = ("rows", "time_range", "status")
    app.tree = ttk.Treeview(
        preview_frame,
        columns=columns,
        show="headings",
        height=10,
        selectmode="none",
    )
    app.tree.heading("rows", text="行数")
    app.tree.heading("time_range", text="时间范围")
    app.tree.heading("status", text="状态")
    app.tree.column("rows", width=60, anchor="center")
    app.tree.column("time_range", width=150, anchor="center")
    app.tree.column("status", width=110, anchor="center")

    scrollbar = ttk.Scrollbar(
        preview_frame,
        orient="vertical",
        command=app.tree.yview,
    )
    app.tree.configure(yscrollcommand=scrollbar.set)
    app.tree.pack(side="left", fill="both", expand=True)
    scrollbar.pack(side="right", fill="y")

    app.chk_frame = ttk.Frame(center)
    app.chk_frame.pack(fill="x", padx=2)
