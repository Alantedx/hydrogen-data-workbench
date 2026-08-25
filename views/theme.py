"""Theme palette and ttk style configuration for the workbench."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk


THEME_LIGHT = "light"
THEME_DARK = "dark"

THEME_COLORS = {
    THEME_LIGHT: {
        "bg": "#F5F5F7",
        "panel": "#FBFBFD",
        "inset": "#FFFFFF",
        "fg": "#1D1D1F",
        "muted": "#6E6E73",
        "accent": "#0A84FF",
        "accent_fg": "#ffffff",
        "border": "#D1D5DB",
        "selected": "#E5F0FF",
        "hover": "#EDF3FA",
        "pressed": "#DCEBFA",
        "status_ok": "#1E7A34",
        "status_warn": "#9A6A00",
        "status_bad": "#C40015",
        "title_bg": "#FBFBFD",
        "title_fg": "#1D1D1F",
        "top_border": "#E2E4E8",
    },
    THEME_DARK: {
        "bg": "#1C1D20",
        "panel": "#242529",
        "inset": "#2A2B30",
        "fg": "#E6E8EB",
        "muted": "#9EA4AD",
        "accent": "#0A84FF",
        "accent_fg": "#FFFFFF",
        "border": "#3B3D44",
        "selected": "#3A4A5E",
        "hover": "#32343A",
        "pressed": "#3B3D44",
        "status_ok": "#32D74B",
        "status_warn": "#FFD60A",
        "status_bad": "#FF453A",
        "title_bg": "#1C1D20",
        "title_fg": "#F5F5F7",
        "top_border": "#3B3D44",
    },
}


def apply_theme(root: tk.Misc, theme_name: str) -> None:
    """Apply the selected light or dark ttk theme to the whole application."""
    colors = THEME_COLORS[theme_name]
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    font_family = "Microsoft YaHei UI"

    style.configure(
        ".",
        background=colors["bg"],
        foreground=colors["fg"],
        font=(font_family, 10),
    )
    style.configure("TFrame", background=colors["bg"])
    style.configure("Panel.TFrame", background=colors["panel"])
    style.configure("Inset.TFrame", background=colors["inset"])

    style.configure("Top.TFrame", background=colors["title_bg"])
    style.configure(
        "Title.TLabel",
        background=colors["title_bg"],
        foreground=colors["title_fg"],
        font=(font_family, 12, "bold"),
    )
    style.configure(
        "TopMuted.TLabel",
        background=colors["title_bg"],
        foreground=colors["muted"],
    )

    style.configure(
        "Section.TLabel",
        background=colors["panel"],
        foreground=colors["fg"],
        font=(font_family, 10, "bold"),
    )
    style.configure(
        "PanelTitle.TLabel",
        background=colors["panel"],
        foreground=colors["fg"],
        font=(font_family, 11, "bold"),
    )
    style.configure(
        "Muted.TLabel",
        background=colors["panel"],
        foreground=colors["muted"],
    )
    style.configure("TLabel", background=colors["panel"], foreground=colors["fg"])
    style.configure(
        "Status.TLabel",
        background=colors["bg"],
        foreground=colors["status_ok"],
        font=(font_family, 9),
    )

    style.configure(
        "TLabelframe",
        background=colors["panel"],
        bordercolor=colors["border"],
        relief="solid",
        borderwidth=1,
    )
    style.configure(
        "TLabelframe.Label",
        background=colors["panel"],
        foreground=colors["fg"],
        font=(font_family, 9, "bold"),
    )

    style.configure(
        "TButton",
        background=colors["panel"],
        foreground=colors["fg"],
        bordercolor=colors["border"],
        lightcolor=colors["panel"],
        darkcolor=colors["border"],
        padding=(10, 5),
        borderwidth=1,
        focuscolor=colors["accent"],
    )
    style.map(
        "TButton",
        background=[
            ("pressed", colors["pressed"]),
            ("active", colors["hover"]),
            ("disabled", colors["bg"]),
        ],
        foreground=[("disabled", colors["muted"])],
    )
    style.configure(
        "Primary.TButton",
        background=colors["accent"],
        foreground=colors["accent_fg"],
        bordercolor=colors["accent"],
        lightcolor=colors["accent"],
        darkcolor=colors["accent"],
        font=(font_family, 10, "bold"),
    )
    style.map(
        "Primary.TButton",
        background=[("pressed", colors["pressed"]), ("disabled", colors["bg"])],
        foreground=[("disabled", colors["muted"])],
    )
    style.configure(
        "Ghost.TButton",
        background=colors["panel"],
        foreground=colors["fg"],
        bordercolor=colors["border"],
    )
    style.map(
        "Ghost.TButton",
        background=[
            ("pressed", colors["pressed"]),
            ("active", colors["hover"]),
            ("disabled", colors["bg"]),
        ],
        foreground=[("disabled", colors["muted"])],
    )
    style.configure(
        "Danger.TButton",
        background=colors["status_bad"],
        foreground="#FFFFFF",
        bordercolor=colors["status_bad"],
        font=(font_family, 10, "bold"),
    )

    style.configure(
        "TEntry",
        fieldbackground=colors["inset"],
        foreground=colors["fg"],
        bordercolor=colors["border"],
        lightcolor=colors["inset"],
        darkcolor=colors["border"],
        padding=(6, 3),
        insertcolor=colors["fg"],
    )
    style.map("TEntry", bordercolor=[("focus", colors["accent"])])
    style.configure(
        "TSpinbox",
        fieldbackground=colors["inset"],
        foreground=colors["fg"],
        bordercolor=colors["border"],
        arrowcolor=colors["fg"],
        buttoncolor=colors["panel"],
        padding=(6, 3),
    )
    style.map("TSpinbox", bordercolor=[("focus", colors["accent"])])
    style.configure(
        "TCombobox",
        fieldbackground=colors["inset"],
        background=colors["panel"],
        foreground=colors["fg"],
        bordercolor=colors["border"],
        arrowcolor=colors["fg"],
        padding=(6, 3),
    )
    style.map(
        "TCombobox",
        bordercolor=[("focus", colors["accent"])],
        fieldbackground=[("readonly", colors["inset"])],
        foreground=[("disabled", colors["muted"])],
    )

    style.configure(
        "TCheckbutton",
        background=colors["panel"],
        foreground=colors["fg"],
        padding=(4, 3),
    )
    style.map("TCheckbutton", foreground=[("disabled", colors["muted"])])
    style.configure(
        "TRadiobutton",
        background=colors["panel"],
        foreground=colors["fg"],
        padding=(4, 3),
    )
    style.map("TRadiobutton", foreground=[("disabled", colors["muted"])])

    style.configure(
        "Treeview",
        background=colors["panel"],
        fieldbackground=colors["panel"],
        foreground=colors["fg"],
        bordercolor=colors["border"],
        rowheight=24,
    )
    style.map(
        "Treeview",
        background=[("selected", colors["selected"])],
        foreground=[("selected", colors["fg"])],
    )
    style.configure(
        "Treeview.Heading",
        background=colors["panel"],
        foreground=colors["fg"],
        relief="flat",
        font=(font_family, 9, "bold"),
        padding=(6, 5),
    )
    style.map("Treeview.Heading", background=[("active", colors["hover"])])

    style.configure(
        "TNotebook",
        background=colors["panel"],
        bordercolor=colors["border"],
    )
    style.configure(
        "TNotebook.Tab",
        background=colors["bg"],
        foreground=colors["muted"],
        padding=(12, 6),
        borderwidth=0,
    )
    style.map(
        "TNotebook.Tab",
        background=[("selected", colors["panel"])],
        foreground=[("selected", colors["fg"])],
    )

    style.configure("TPanedwindow", background=colors["bg"])
    style.configure("TSeparator", background=colors["top_border"])
    style.configure(
        "Vertical.TScrollbar",
        background=colors["border"],
        troughcolor=colors["bg"],
        bordercolor=colors["bg"],
        arrowcolor=colors["fg"],
    )
    style.configure(
        "Horizontal.TScrollbar",
        background=colors["border"],
        troughcolor=colors["bg"],
        bordercolor=colors["bg"],
        arrowcolor=colors["fg"],
    )
    root.configure(background=colors["bg"])
