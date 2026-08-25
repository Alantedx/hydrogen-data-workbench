"""Output destination and export-action controls for the main window."""

from __future__ import annotations

from typing import Any
import tkinter as tk
from tkinter import ttk


def build_output_panel(app: Any, center: ttk.Frame) -> None:
    """Build output-path fields, export actions, and Origin status controls."""
    output_frame = ttk.LabelFrame(center, text="输出", padding=4)
    output_frame.pack(fill="x", padx=2, pady=2)

    app.var_outdir = tk.StringVar()
    ttk.Button(
        output_frame,
        text="输出目录",
        command=app._on_select_outdir,
    ).pack(side="left")
    ttk.Label(
        output_frame,
        textvariable=app.var_outdir,
        width=20,
    ).pack(side="left", padx=4)

    app.var_output_name = tk.StringVar()
    ttk.Entry(
        output_frame,
        textvariable=app.var_output_name,
        width=21,
    ).pack(side="right")
    ttk.Label(output_frame, text="文件名:").pack(side="right", padx=(0, 4))

    actions_frame = ttk.Frame(center, padding=4)
    actions_frame.pack(fill="x", padx=2, pady=2)

    app.btn_excel = ttk.Button(
        actions_frame,
        text="导出 Excel",
        style="Primary.TButton",
        command=app._on_export_excel,
        state="disabled",
    )
    app.btn_excel.pack(side="left", padx=4)

    app.btn_origin = ttk.Button(
        actions_frame,
        text="导出 Excel+Origin",
        style="Ghost.TButton",
        command=app._on_export_origin,
        state="disabled",
    )
    app.btn_origin.pack(side="left", padx=4)

    app.var_origin_status = tk.StringVar(value="Origin: 检测中...")
    ttk.Label(
        actions_frame,
        textvariable=app.var_origin_status,
        style="Muted.TLabel",
    ).pack(side="left", padx=12)
    ttk.Button(
        actions_frame,
        text="查看日志",
        command=app._on_show_log,
    ).pack(side="right", padx=4)
