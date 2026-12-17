"""Tests for the extracted ttk theme configuration."""

from unittest.mock import MagicMock, patch

from views.theme import THEME_COLORS, THEME_DARK, THEME_LIGHT, apply_theme


def test_apply_theme_configures_expected_light_palette():
    root = MagicMock()
    style = MagicMock()

    with patch("views.theme.ttk.Style", return_value=style):
        apply_theme(root, THEME_LIGHT)

    style.theme_use.assert_called_once_with("clam")
    style.configure.assert_any_call(
        "Primary.TButton",
        background=THEME_COLORS[THEME_LIGHT]["accent"],
        foreground=THEME_COLORS[THEME_LIGHT]["accent_fg"],
        bordercolor=THEME_COLORS[THEME_LIGHT]["accent"],
        lightcolor=THEME_COLORS[THEME_LIGHT]["accent"],
        darkcolor=THEME_COLORS[THEME_LIGHT]["accent"],
        font=("Microsoft YaHei UI", 10, "bold"),
    )
    style.map.assert_any_call(
        "Treeview",
        background=[("selected", THEME_COLORS[THEME_LIGHT]["selected"])],
        foreground=[("selected", THEME_COLORS[THEME_LIGHT]["fg"])],
    )
    root.configure.assert_called_once_with(
        background=THEME_COLORS[THEME_LIGHT]["bg"]
    )


def test_apply_theme_uses_dark_palette_and_tolerates_clam_failure():
    root = MagicMock()
    style = MagicMock()
    style.theme_use.side_effect = __import__("tkinter").TclError("missing")

    with patch("views.theme.ttk.Style", return_value=style):
        apply_theme(root, THEME_DARK)

    style.configure.assert_any_call(
        "Top.TFrame",
        background=THEME_COLORS[THEME_DARK]["title_bg"],
    )
    root.configure.assert_called_once_with(
        background=THEME_COLORS[THEME_DARK]["bg"]
    )
