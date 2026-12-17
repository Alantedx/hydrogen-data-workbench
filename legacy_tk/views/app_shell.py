"""Application shell controls for the main workbench window."""

from __future__ import annotations

from typing import Any
import tkinter as tk
from tkinter import ttk


def build_application_shell(app: Any) -> ttk.Panedwindow:
    """Build the top toolbar, three-pane host, and status bar.

    The application continues to own all widget attributes and callbacks. This
    module deliberately builds only the shared frame around the workflow
    panels, leaving panel content and state management in ``HydrogenApp``.
    """
    app.main_container = ttk.Frame(app.root)
    app.main_container.pack(fill="both", expand=True)

    top = ttk.Frame(app.main_container, style="Top.TFrame", padding=(12, 7))
    top.pack(fill="x")
    ttk.Label(top, text="储氢数据工作台", style="Title.TLabel").pack(side="left")
    ttk.Button(
        top,
        text="工作区",
        style="Ghost.TButton",
        command=app._open_workspace_menu,
    ).pack(side="left", padx=(18, 0))
    ttk.Button(
        top,
        text="全局配置",
        style="Ghost.TButton",
        command=app._global_config_dialog,
    ).pack(side="left", padx=(6, 0))
    ttk.Button(
        top,
        text="环境检测",
        style="Ghost.TButton",
        command=app._environment_check_dialog,
    ).pack(side="left", padx=(6, 0))
    ttk.Button(
        top,
        text="浅色/深色",
        style="Ghost.TButton",
        command=app._toggle_theme,
    ).pack(side="left", padx=(6, 0))
    app.var_workspace_name = tk.StringVar(value="工作区: 未打开")
    ttk.Label(
        top,
        textvariable=app.var_workspace_name,
        style="TopMuted.TLabel",
    ).pack(side="right")
    ttk.Separator(app.main_container, orient="horizontal").pack(fill="x")

    app.body_paned = ttk.Panedwindow(app.main_container, orient="horizontal")
    app.body_paned.pack(fill="both", expand=True, padx=6, pady=4)

    app.var_status = tk.StringVar(value="就绪")
    status = ttk.Frame(app.main_container, padding=4)
    status.pack(fill="x", side="bottom")
    ttk.Label(
        status,
        textvariable=app.var_status,
        style="Status.TLabel",
    ).pack(side="left")

    return app.body_paned
