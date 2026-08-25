"""Category-dependent GUI state transitions."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class CategoryLabels:
    """Workflow names owned by the application configuration."""

    activation_energy: str
    cycle_performance: str
    pct: str
    kissinger: str
    isothermal_kinetics: str
    tpd: str


def update_category_controls(
    app: Any,
    labels: CategoryLabels,
    check_origin: Callable[[], tuple[bool, str]],
) -> None:
    """Apply the existing input and preview state for the selected workflow."""
    category = app.var_category.get()

    def clear_cycle_if_active() -> None:
        if getattr(app, "cycle_scan", None) is not None:
            app._clear_cycle_state()

    if category == labels.activation_energy:
        clear_cycle_if_active()
        app.lbl_range.grid_remove()
        app.time_frame.grid_remove()
        app.temperature_frame.grid_remove()
        app._configure_input_buttons(
            single_txt="disabled",
            multiple_txt="disabled",
            excel="normal",
            folder="disabled",
        )
        app._set_preview_mode(activation=True)
        if app.activation_excel_path:
            app._refresh_activation_preview()
            app.btn_excel.configure(state="normal")
            ok, _ = check_origin()
            app.btn_origin.configure(state="normal" if ok else "disabled")
        else:
            app.btn_excel.configure(state="disabled")
            app.btn_origin.configure(state="disabled")
        return

    if category == labels.cycle_performance:
        app.lbl_range.grid_remove()
        app.time_frame.grid_remove()
        app.temperature_frame.grid_remove()
        app._configure_input_buttons(
            single_txt="disabled",
            multiple_txt="disabled",
            excel="disabled",
            folder="normal",
            pct="disabled",
        )
        app._set_preview_mode(cycle=True)
        cycle_scan = getattr(app, "cycle_scan", None)
        app.btn_excel.configure(
            state="normal" if cycle_scan is not None and cycle_scan.sources else "disabled"
        )
        app.btn_origin.configure(state="disabled")
        return

    if category == labels.pct:
        clear_cycle_if_active()
        app.lbl_range.grid_remove()
        app.time_frame.grid_remove()
        app.temperature_frame.grid_remove()
        app._configure_input_buttons(
            single_txt="disabled",
            multiple_txt="disabled",
            excel="disabled",
            folder="disabled",
            pct="normal",
        )
        app._set_preview_mode(pct=True)
        pct_scan = getattr(app, "pct_scan", None)
        app.btn_excel.configure(
            state="normal" if pct_scan is not None and pct_scan.sources else "disabled"
        )
        app.btn_origin.configure(state="disabled")
        return

    if category == labels.kissinger:
        clear_cycle_if_active()
        app.lbl_range.grid_remove()
        app.time_frame.grid_remove()
        app.temperature_frame.grid_remove()
        app._configure_input_buttons(
            single_txt="disabled",
            multiple_txt="normal",
            excel="disabled",
            folder="disabled",
            pct="disabled",
        )
        app._set_preview_mode(kissinger=True)
        app.btn_origin.configure(state="disabled")
        if getattr(app, "kissinger_points", None):
            app._refresh_kissinger_preview()
            app.btn_excel.configure(state="normal")
        else:
            app.btn_excel.configure(state="disabled")
        return

    if category == labels.isothermal_kinetics:
        clear_cycle_if_active()
        app.lbl_range.grid_remove()
        app.time_frame.grid_remove()
        app.temperature_frame.grid_remove()
        app._configure_input_buttons(
            single_txt="disabled",
            multiple_txt="disabled",
            excel="normal",
            folder="disabled",
            pct="disabled",
        )
        app._set_preview_mode(activation=True)
        app.btn_origin.configure(state="disabled")
        if getattr(app, "isothermal_path", ""):
            app._refresh_isothermal_preview()
            app.btn_excel.configure(state="normal")
        else:
            app.btn_excel.configure(state="disabled")
        return

    clear_cycle_if_active()
    if category == labels.tpd:
        app.lbl_range.configure(text="截止温度:")
        app.lbl_range.grid()
        app.time_frame.grid_remove()
        app.temperature_frame.grid()
    else:
        app.lbl_range.configure(text="时间范围:")
        app.lbl_range.grid()
        app.temperature_frame.grid_remove()
        app.time_frame.grid()
    app._configure_input_buttons(
        single_txt="normal",
        multiple_txt="normal",
        excel="normal",
        folder="disabled",
        pct="disabled",
    )
    app._set_preview_mode(activation=False)
