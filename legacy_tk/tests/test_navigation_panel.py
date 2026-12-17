"""Tests for the extracted navigation-panel builder."""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from views.navigation_panel import build_navigation_panel


def test_build_navigation_panel_preserves_widget_contract():
    app = SimpleNamespace(
        _refresh_conditions_tree=MagicMock(),
        _add_tree_node=MagicMock(),
        _rename_tree_node=MagicMock(),
        _delete_tree_node=MagicMock(),
    )
    paned = MagicMock()
    left = MagicMock()
    add_row = MagicMock()
    edit_row = MagicMock()
    search_var = MagicMock()
    search = MagicMock()
    tree = MagicMock()
    buttons = [MagicMock() for _ in range(6)]

    with patch(
        "views.navigation_panel.ttk.Frame",
        side_effect=[left, add_row, edit_row],
    ):
        with patch("views.navigation_panel.ttk.Label"):
            with patch("views.navigation_panel.ttk.Entry", return_value=search):
                with patch("views.navigation_panel.ttk.Treeview", return_value=tree):
                    with patch("views.navigation_panel.ttk.Button", side_effect=buttons) as button:
                        with patch(
                            "views.navigation_panel.tk.StringVar",
                            return_value=search_var,
                        ):
                            build_navigation_panel(app, paned)

    paned.add.assert_called_once_with(left, weight=1)
    assert app.var_tree_search is search_var
    assert app.tree_conditions is tree
    tree.column.assert_called_once_with("#0", width=150, anchor="w")
    app._refresh_conditions_tree.assert_called_once_with()

    app._refresh_conditions_tree.reset_mock()
    search.bind.call_args.kwargs.get("func", search.bind.call_args.args[1])(None)
    app._refresh_conditions_tree.assert_called_once_with()

    button.call_args_list[2].kwargs["command"]()
    app._add_tree_node.assert_called_once_with("project")
    assert button.call_args_list[4].kwargs["command"] is app._rename_tree_node
    assert button.call_args_list[5].kwargs["command"] is app._delete_tree_node
