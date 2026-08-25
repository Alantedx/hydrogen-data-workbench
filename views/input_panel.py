"""Input and workflow parameter controls for the main window."""

from __future__ import annotations

from typing import Any
import tkinter as tk
from tkinter import ttk

from config import (
    MIN_ROWS_THRESHOLD,
    PLOT_CATEGORIES,
    TIME_RANGE_OPTIONS,
    TPD_TEMPERATURE_OPTIONS,
)


def build_input_panel(app: Any, center: ttk.Frame) -> None:
    """Build file-selection and workflow-parameter controls on ``center``.

    The app object remains the owner of widget attributes and callbacks during
    this first extraction step. That preserves the existing workflow contract
    while moving view construction out of ``main.py``.
    """
    frm_file = ttk.LabelFrame(center, text="输入文件", padding=4)
    frm_file.pack(fill="x", padx=2, pady=2)
    frm_file.columnconfigure(0, weight=1)

    app.var_file = tk.StringVar()
    buttons_row = ttk.Frame(frm_file)
    buttons_row.grid(row=0, column=0, columnspan=5, sticky="ew")
    for column_index in range(5):
        buttons_row.columnconfigure(column_index, weight=1)

    app.btn_select_file = ttk.Button(
        buttons_row, text="选择TXT", command=app._on_select_file
    )
    app.btn_select_file.grid(row=0, column=0, sticky="")
    app.btn_select_files = ttk.Button(
        buttons_row, text="多TXT", command=app._on_select_files
    )
    app.btn_select_files.grid(row=0, column=1, sticky="")
    app.btn_select_folder = ttk.Button(
        buttons_row,
        text="循环文件夹",
        command=app._on_select_cycle_folder,
        state="disabled",
    )
    app.btn_select_folder.grid(row=0, column=2, sticky="")
    app.btn_select_pct = ttk.Button(
        buttons_row,
        text="PCT文件夹",
        command=app._on_select_pct_folder,
        state="disabled",
    )
    app.btn_select_pct.grid(row=0, column=3, sticky="")
    app.btn_select_excel = ttk.Button(
        buttons_row, text="Excel表格", command=app._on_select_activation_excel
    )
    app.btn_select_excel.grid(row=0, column=4, sticky="")

    settings_row = ttk.Frame(frm_file)
    settings_row.grid(row=1, column=0, columnspan=5, sticky="ew", pady=(4, 0))
    settings_row.columnconfigure(0, weight=1)
    ttk.Label(settings_row, textvariable=app.var_file, style="Muted.TLabel").grid(
        row=0, column=0, sticky="w", padx=(0, 12)
    )
    ttk.Label(settings_row, text="样品质量(mg):").grid(
        row=0, column=1, sticky="e", padx=(12, 2)
    )
    app.var_mass = tk.StringVar(value="140")
    ttk.Entry(settings_row, textvariable=app.var_mass, width=8).grid(
        row=0, column=2, sticky="w"
    )
    ttk.Label(settings_row, text="编码:").grid(
        row=0, column=3, sticky="e", padx=(12, 2)
    )
    app.var_encoding = tk.StringVar(value="auto")
    ttk.Combobox(
        settings_row,
        textvariable=app.var_encoding,
        values=["auto", "gbk", "utf-8", "utf-8-sig"],
        width=9,
        state="readonly",
    ).grid(row=0, column=4, sticky="w")
    ttk.Label(settings_row, text="格式:").grid(
        row=0, column=5, sticky="e", padx=(12, 2)
    )
    app.var_profile = tk.StringVar(value="默认")
    app.combo_profile = ttk.Combobox(
        settings_row,
        textvariable=app.var_profile,
        values=["默认"] + [path.stem for path in app._profile_paths()],
        width=14,
        state="readonly",
    )
    app.combo_profile.grid(row=0, column=6, sticky="w")

    frm_params = ttk.LabelFrame(center, text="参数", padding=4)
    frm_params.pack(fill="x", padx=2, pady=2)

    ttk.Label(frm_params, text="工作流:").grid(row=0, column=0, sticky="w")
    app.var_category = tk.StringVar()
    app.combo_category = ttk.Combobox(
        frm_params,
        textvariable=app.var_category,
        values=list(PLOT_CATEGORIES.keys()),
        state="readonly",
        width=18,
    )
    app.combo_category.grid(row=0, column=1, sticky="w", padx=4)
    if PLOT_CATEGORIES:
        app.combo_category.current(0)

    app.lbl_range = ttk.Label(frm_params, text="时间范围:")
    app.lbl_range.grid(row=0, column=2, sticky="w", padx=(16, 0))
    app.var_time = tk.StringVar(value="全部")
    time_frame = ttk.Frame(frm_params)
    time_frame.grid(row=0, column=3, sticky="w", padx=4)
    time_values = [f"{value}min" if value else "全部" for value in TIME_RANGE_OPTIONS]
    app.combo_time = ttk.Combobox(
        time_frame,
        textvariable=app.var_time,
        values=time_values,
        width=9,
        state="readonly",
    )
    app.combo_time.pack(side="left")
    app.time_frame = time_frame

    app.var_temperature_cutoff = tk.StringVar(
        value=f"{TPD_TEMPERATURE_OPTIONS[0]}℃"
    )
    temp_frame = ttk.Frame(frm_params)
    temp_frame.grid(row=0, column=3, sticky="w", padx=4)
    app.combo_temp_cutoff = ttk.Combobox(
        temp_frame,
        textvariable=app.var_temperature_cutoff,
        values=[f"{value}℃" for value in TPD_TEMPERATURE_OPTIONS],
        width=9,
        state="readonly",
    )
    app.combo_temp_cutoff.pack(side="left")
    app.temperature_frame = temp_frame
    app.temperature_frame.grid_remove()

    app.combo_category.bind("<<ComboboxSelected>>", app._on_category_changed)

    ttk.Label(frm_params, text="阈值:").grid(row=1, column=0, sticky="w", padx=(0, 4))
    app.var_threshold = tk.IntVar(value=MIN_ROWS_THRESHOLD)
    ttk.Spinbox(
        frm_params,
        from_=1,
        to=999,
        textvariable=app.var_threshold,
        width=5,
    ).grid(row=1, column=1, sticky="w")
    ttk.Label(
        frm_params,
        text="数据行数低于阈值的块自动标记为测试块。",
        style="Muted.TLabel",
    ).grid(row=1, column=2, columnspan=3, sticky="w", padx=(8, 0))
