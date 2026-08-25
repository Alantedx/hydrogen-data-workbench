"""Validation tests for specialized workflow input dialogs."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from views.workflow_dialogs import ActivationTemperatureDialog, KissingerInputDialog


def _value_var(value: str):
    return SimpleNamespace(get=lambda: value)


def test_activation_temperature_dialog_accepts_complete_numeric_values():
    dialog = object.__new__(ActivationTemperatureDialog)
    dialog._vars = {"100C": _value_var("100"), "150C": _value_var(" 150.5 ")}
    dialog.destroy = MagicMock()

    dialog._on_ok()

    assert dialog.confirmed is True
    assert dialog.temperatures == {"100C": 100.0, "150C": 150.5}
    dialog.destroy.assert_called_once_with()


def test_activation_temperature_dialog_rejects_missing_value():
    dialog = object.__new__(ActivationTemperatureDialog)
    dialog._vars = {"100C": _value_var("")}
    dialog.destroy = MagicMock()

    with patch("views.workflow_dialogs.messagebox.showerror") as showerror:
        dialog._on_ok()

    showerror.assert_called_once_with("提示", "请填写 100C 的温度。", parent=dialog)
    dialog.destroy.assert_not_called()


def test_kissinger_dialog_accepts_distinct_positive_points():
    dialog = object.__new__(KissingerInputDialog)
    dialog._beta_vars = [_value_var("5"), _value_var("10"), _value_var("20")]
    dialog._tp_vars = [_value_var("350"), _value_var("370"), _value_var("390")]
    dialog.destroy = MagicMock()

    dialog._on_ok()

    assert dialog.confirmed is True
    assert dialog.points == [(5.0, 350.0), (10.0, 370.0), (20.0, 390.0)]
    dialog.destroy.assert_called_once_with()


def test_kissinger_dialog_rejects_duplicate_heating_rate():
    dialog = object.__new__(KissingerInputDialog)
    dialog._beta_vars = [_value_var("5"), _value_var("5"), _value_var("20")]
    dialog._tp_vars = [_value_var("350"), _value_var("370"), _value_var("390")]
    dialog.destroy = MagicMock()

    with patch("views.workflow_dialogs.messagebox.showerror") as showerror:
        dialog._on_ok()

    showerror.assert_called_once_with("提示", "升温速率 β 不能重复。", parent=dialog)
    dialog.destroy.assert_not_called()
