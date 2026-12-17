"""Result summary, run history, and output-location controls."""

from __future__ import annotations

from typing import Any
import tkinter as tk
from tkinter import ttk


def build_result_panel(app: Any, paned: ttk.Panedwindow) -> None:
    """Build the right-hand results panel while preserving app-owned state."""
    right = ttk.Frame(paned, style="Panel.TFrame", padding=6)
    paned.add(right, weight=2)
    ttk.Label(right, text="结果区", style="Section.TLabel").pack(
        anchor="w", pady=(0, 4)
    )

    tab_bar = ttk.Frame(right)
    tab_bar.pack(fill="x", pady=(0, 6))
    app.var_result_tab = tk.StringVar(value="summary")
    app.result_tab_buttons = {}
    for index, (key, label) in enumerate(
        (
            ("summary", "结果摘要"),
            ("runs", "运行记录"),
            ("output", "输出位置"),
        )
    ):
        button = ttk.Button(
            tab_bar,
            text=label,
            style="Ghost.TButton",
            command=lambda tab_key=key: app._show_result_tab(tab_key),
        )
        button.grid(
            row=0,
            column=index,
            sticky="ew",
            padx=(0, 4) if index < 2 else 0,
        )
        tab_bar.columnconfigure(index, weight=1)
        app.result_tab_buttons[key] = button

    app.result_panel = ttk.Frame(right, style="Inset.TFrame", padding=8)
    app.result_panel.pack(fill="both", expand=True)

    app.tab_summary = ttk.Frame(app.result_panel, style="Inset.TFrame")
    app.var_result_summary = tk.StringVar(
        value="尚无运行记录。\n\n完成一次计算后，结果摘要、运行文件与输出位置会显示在这里。"
    )
    app.summary_text = tk.Text(
        app.tab_summary,
        wrap="word",
        relief="flat",
        background=app._theme_color("inset"),
        foreground=app._theme_color("fg"),
        font=("Microsoft YaHei UI", 10),
        width=34,
        height=14,
        padx=8,
        pady=8,
    )
    app.summary_text.pack(fill="both", expand=True)
    app.summary_text.insert("1.0", app.var_result_summary.get())
    app.summary_text.configure(state="disabled")

    app.tab_runs = ttk.Frame(app.result_panel, style="Inset.TFrame")
    app.tree_runs = ttk.Treeview(
        app.tab_runs,
        columns=("time", "workflow", "status"),
        show="headings",
        height=16,
    )
    app.tree_runs.heading("time", text="批次")
    app.tree_runs.heading("workflow", text="流程")
    app.tree_runs.heading("status", text="状态")
    app.tree_runs.column("time", width=105, anchor="w")
    app.tree_runs.column("workflow", width=70, anchor="center")
    app.tree_runs.column("status", width=60, anchor="center")
    app.tree_runs.pack(fill="both", expand=True)
    app._refresh_runs_tree()

    app.tab_output = ttk.Frame(app.result_panel, style="Inset.TFrame")
    ttk.Label(
        app.tab_output,
        text="当前输出目录:",
        style="Section.TLabel",
    ).pack(padx=8, pady=(10, 2), anchor="w")
    ttk.Label(
        app.tab_output,
        textvariable=app.var_outdir,
        style="Muted.TLabel",
    ).pack(padx=8, pady=2, anchor="w")
    ttk.Button(
        app.tab_output,
        text="选择输出目录",
        command=app._on_select_outdir,
    ).pack(padx=8, pady=4, anchor="w")
    ttk.Button(
        app.tab_output,
        text="打开结果文件夹",
        command=app._open_output_folder,
    ).pack(padx=8, pady=2, anchor="w")
    app._show_result_tab("summary")
