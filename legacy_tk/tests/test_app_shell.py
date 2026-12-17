"""Tests for the extracted application-shell builder."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from views.app_shell import build_application_shell


def test_build_application_shell_preserves_widget_contract():
    app = SimpleNamespace(
        root=MagicMock(),
        _open_workspace_menu=MagicMock(),
        _global_config_dialog=MagicMock(),
        _environment_check_dialog=MagicMock(),
        _toggle_theme=MagicMock(),
    )
    main_container = MagicMock()
    top = MagicMock()
    body_paned = MagicMock()
    status = MagicMock()
    workspace_var = MagicMock()
    status_var = MagicMock()
    buttons = [MagicMock() for _ in range(4)]

    with patch(
        "views.app_shell.ttk.Frame",
        side_effect=[main_container, top, status],
    ):
        with patch("views.app_shell.ttk.Button", side_effect=buttons) as button:
            with patch("views.app_shell.ttk.Label"):
                with patch("views.app_shell.ttk.Separator"):
                    with patch(
                        "views.app_shell.ttk.Panedwindow",
                        return_value=body_paned,
                    ):
                        with patch(
                            "views.app_shell.tk.StringVar",
                            side_effect=[workspace_var, status_var],
                        ) as string_var:
                            returned = build_application_shell(app)

    assert returned is body_paned
    assert app.main_container is main_container
    assert app.body_paned is body_paned
    assert app.var_workspace_name is workspace_var
    assert app.var_status is status_var
    assert string_var.call_args_list[0].kwargs == {"value": "工作区: 未打开"}
    assert string_var.call_args_list[1].kwargs == {"value": "就绪"}
    body_paned.pack.assert_called_once_with(fill="both", expand=True, padx=6, pady=4)

    commands = [call.kwargs["command"] for call in button.call_args_list]
    assert commands == [
        app._open_workspace_menu,
        app._global_config_dialog,
        app._environment_check_dialog,
        app._toggle_theme,
    ]
