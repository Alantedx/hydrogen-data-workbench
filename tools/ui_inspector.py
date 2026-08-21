"""UI geometry inspector.

Run the HYDROGEN_EXE window, resize it / drag the sashes by hand, and this
script keeps dumping the resulting widget geometry to ``ui_inspector.json``
(project root) plus a compact console line every second.

Usage::

    python tools/ui_inspector.py

Adjust the window and panes until the layout looks right, then tell the
assistant to read ``ui_inspector.json``; the snapshot contains sash
positions, pane widths, per-button geometry (with gaps) and any clipped /
squished widgets.
"""

from __future__ import annotations

import json
import sys
import time
import tkinter as tk
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

import main as appmod  # noqa: E402


SNAPSHOT_PATH = PROJECT_ROOT / "ui_inspector.json"
INTERVAL_MS = 1000
PANE_NAMES = ("left", "center", "right")
INPUT_BUTTONS = (
    "btn_select_file",
    "btn_select_files",
    "btn_select_folder",
    "btn_select_pct",
    "btn_select_excel",
)


def _geometry(widget) -> dict | None:
    try:
        return {
            "x": widget.winfo_x(),
            "y": widget.winfo_y(),
            "width": widget.winfo_width(),
            "height": widget.winfo_height(),
            "reqwidth": widget.winfo_reqwidth(),
        }
    except tk.TclError:
        return None


def _collect(app, root) -> dict:
    snapshot: dict = {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "window": {
            "width": root.winfo_width(),
            "height": root.winfo_height(),
        },
        "sash": [
            app.body_paned.sashpos(0),
            app.body_paned.sashpos(1),
        ],
        "panes": {},
        "input_buttons": [],
        "result_tabs": [],
        "issues": [],
    }

    for name, pane in zip(PANE_NAMES, app.body_paned.panes()):
        widget = root.nametowidget(pane)
        snapshot["panes"][name] = {
            "width": widget.winfo_width(),
            "reqwidth": widget.winfo_reqwidth(),
        }

    previous_end = None
    for attr in INPUT_BUTTONS:
        button = getattr(app, attr, None)
        geometry = _geometry(button) if button else None
        if geometry is not None:
            geometry["gap_to_prev"] = (
                geometry["x"] - previous_end if previous_end is not None else None
            )
            previous_end = geometry["x"] + geometry["width"]
        snapshot["input_buttons"].append(geometry)

    snapshot["result_tabs"] = [
        _geometry(button) for button in app.result_tab_buttons.values()
    ]

    def walk(widget, _depth: int = 0) -> None:
        geometry = _geometry(widget)
        if geometry is None:
            return
        width, reqwidth, x = geometry["width"], geometry["reqwidth"], geometry["x"]
        if width <= 1 and reqwidth > 50:
            return  # hidden frame (pack_forget / grid_remove)
        parent = widget.master
        if parent is not None:
            try:
                parent_width = parent.winfo_width()
            except tk.TclError:
                parent_width = 0
            if parent_width and (x + width > parent_width + 2):
                snapshot["issues"].append(
                    f"CLIP {widget.winfo_class()} {str(widget)[-28:]} "
                    f"x={x} w={width} parent_w={parent_width}"
                )
        if reqwidth and width < reqwidth - 1:
            snapshot["issues"].append(
                f"SQUISH {widget.winfo_class()} {str(widget)[-28:]} "
                f"w={width} req={reqwidth}"
            )
        for child in widget.winfo_children():
            walk(child, _depth + 1)

    for pane in app.body_paned.panes():
        walk(root.nametowidget(pane))

    return snapshot


def _write_snapshot(snapshot: dict) -> None:
    SNAPSHOT_PATH.write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def main() -> None:
    root = tk.Tk()
    app = appmod.HydrogenApp(root)

    def tick() -> None:
        snapshot = _collect(app, root)
        _write_snapshot(snapshot)
        panes = {name: value["width"] for name, value in snapshot["panes"].items()}
        gaps = [
            button["gap_to_prev"]
            for button in snapshot["input_buttons"]
            if button and button["gap_to_prev"] is not None
        ]
        widths = [
            button["width"] for button in snapshot["input_buttons"] if button
        ]
        print(
            f"[{snapshot['timestamp']}] window={snapshot['window']['width']}x"
            f"{snapshot['window']['height']} sash={snapshot['sash']} "
            f"panes={panes}",
            flush=True,
        )
        print(
            f"   buttons w={widths} gaps={gaps} "
            f"issues={len(snapshot['issues'])}",
            flush=True,
        )
        root.after(INTERVAL_MS, tick)

    root.after(800, tick)
    root.mainloop()


if __name__ == "__main__":
    main()
