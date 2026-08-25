"""Tests for selected-workflow control-state transitions."""

from types import SimpleNamespace
from unittest.mock import MagicMock

from controllers.category_state import CategoryLabels, update_category_controls


LABELS = CategoryLabels(
    activation_energy="放氢活化能",
    cycle_performance="循环性能",
    pct="PCT/Van't Hoff",
    kissinger="Kissinger活化能",
    isothermal_kinetics="等温动力学",
    tpd="TPD",
)


class _Var:
    def __init__(self, value: str):
        self.value = value

    def get(self) -> str:
        return self.value


def _app(category: str, **values):
    defaults = {
        "var_category": _Var(category),
        "cycle_scan": None,
        "pct_scan": None,
        "activation_excel_path": "",
        "kissinger_points": [],
        "isothermal_path": "",
        "lbl_range": MagicMock(),
        "time_frame": MagicMock(),
        "temperature_frame": MagicMock(),
        "btn_excel": MagicMock(),
        "btn_origin": MagicMock(),
        "_clear_cycle_state": MagicMock(),
        "_configure_input_buttons": MagicMock(),
        "_set_preview_mode": MagicMock(),
        "_refresh_activation_preview": MagicMock(),
        "_refresh_kissinger_preview": MagicMock(),
        "_refresh_isothermal_preview": MagicMock(),
    }
    defaults.update(values)
    return SimpleNamespace(**defaults)


def test_activation_energy_restores_excel_and_origin_when_workbook_exists():
    app = _app(LABELS.activation_energy, activation_excel_path="source.xlsx")

    update_category_controls(app, LABELS, lambda: (True, ""))

    app._configure_input_buttons.assert_called_once_with(
        single_txt="disabled",
        multiple_txt="disabled",
        excel="normal",
        folder="disabled",
    )
    app._set_preview_mode.assert_called_once_with(activation=True)
    app._refresh_activation_preview.assert_called_once_with()
    app.btn_excel.configure.assert_called_once_with(state="normal")
    app.btn_origin.configure.assert_called_once_with(state="normal")


def test_pct_mode_clears_cycle_state_and_uses_ready_pct_scan():
    app = _app(
        LABELS.pct,
        cycle_scan=object(),
        pct_scan=SimpleNamespace(sources=[object()]),
    )

    update_category_controls(app, LABELS, lambda: (False, "unused"))

    app._clear_cycle_state.assert_called_once_with()
    app._configure_input_buttons.assert_called_once_with(
        single_txt="disabled",
        multiple_txt="disabled",
        excel="disabled",
        folder="disabled",
        pct="normal",
    )
    app._set_preview_mode.assert_called_once_with(pct=True)
    app.btn_excel.configure.assert_called_once_with(state="normal")
    app.btn_origin.configure.assert_called_once_with(state="disabled")


def test_tpd_mode_shows_temperature_cutoff_and_txt_inputs():
    app = _app(LABELS.tpd)

    update_category_controls(app, LABELS, lambda: (False, "unused"))

    app.lbl_range.configure.assert_called_once_with(text="截止温度:")
    app.time_frame.grid_remove.assert_called_once_with()
    app.temperature_frame.grid.assert_called_once_with()
    app._configure_input_buttons.assert_called_once_with(
        single_txt="normal",
        multiple_txt="normal",
        excel="normal",
        folder="disabled",
        pct="disabled",
    )
    app._set_preview_mode.assert_called_once_with(activation=False)
