"""Workspace condition-tree navigation controls."""

from __future__ import annotations

from typing import Any
import tkinter as tk
from tkinter import ttk


def build_navigation_panel(app: Any, paned: ttk.Panedwindow) -> None:
    """Build the left-hand searchable experiment tree and edit actions."""
    left = ttk.Frame(paned, style="Panel.TFrame", padding=6)
    paned.add(left, weight=1)
    ttk.Label(left, text="实验数据树", style="Section.TLabel").pack(anchor="w")

    app.var_tree_search = tk.StringVar()
    search = ttk.Entry(left, textvariable=app.var_tree_search)
    search.pack(fill="x", pady=(2, 4))
    search.bind("<KeyRelease>", lambda _event: app._refresh_conditions_tree())

    app.tree_conditions = ttk.Treeview(left, show="tree", height=22)
    app.tree_conditions.pack(fill="both", expand=True)
    app.tree_conditions.column("#0", width=150, anchor="w")

    add_row = ttk.Frame(left)
    add_row.pack(fill="x", pady=(4, 0))
    for index, (text, kind) in enumerate(
        (
            ("+体系", "system"),
            ("+样品", "sample"),
            ("+项目", "project"),
            ("+条件", "condition"),
        )
    ):
        row = index // 2
        column = index % 2
        ttk.Button(
            add_row,
            text=text,
            padding=(4, 3),
            command=lambda node_kind=kind: app._add_tree_node(node_kind),
        ).grid(
            row=row,
            column=column,
            sticky="ew",
            padx=(0, 4),
            pady=(0, 4),
        )
        add_row.columnconfigure(column, weight=1)

    edit_row = ttk.Frame(left)
    edit_row.pack(fill="x", pady=(4, 0))
    ttk.Button(
        edit_row,
        text="重命名",
        padding=(4, 3),
        command=app._rename_tree_node,
    ).pack(side="left", fill="x", expand=True, padx=(0, 4))
    ttk.Button(
        edit_row,
        text="删除",
        padding=(4, 3),
        command=app._delete_tree_node,
    ).pack(side="left", fill="x", expand=True)
    app._refresh_conditions_tree()
