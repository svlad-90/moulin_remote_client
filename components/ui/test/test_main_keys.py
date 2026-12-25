from __future__ import annotations

import curses
import unittest
from typing import Any
from unittest.mock import patch

from components.ui.api import main_keys
from components.ui.api.menu import MenuItem


class FakePanels:
    def __init__(self) -> None:
        self.scrolls: list[int] = []

    def scroll_logs(self, _port: Any, delta: int) -> None:
        self.scrolls.append(delta)


class FakeDialogWorkflow:
    def __init__(self, result: bool) -> None:
        self.result = result
        self.calls = 0

    def run_confirm_dialog(self, _port: Any, _content: Any) -> bool:
        self.calls += 1
        return self.result


class FakeConfigWorkflow:
    def __init__(self) -> None:
        self.project_calls = 0

    def run_project_configurations_screen(self, _port: Any) -> None:
        self.project_calls += 1


class FakeScreen:
    def __init__(self, height: int = 30, width: int = 100) -> None:
        self.height = height
        self.width = width

    def getmaxyx(self) -> tuple[int, int]:
        return self.height, self.width


class FakePort:
    def __init__(self) -> None:
        self.items = [
            MenuItem("One", "group", "First", lambda _app: "", lambda _app: None),
            MenuItem("Two", "group", "Second", lambda _app: "", lambda _app: None),
        ]
        self.selected = 0
        self.active_menu_tab = ""
        self.menu_focus = "items"
        self.focus_panel = "actions"
        self.focus_before_logs_expanded = "actions"
        self.screen = FakeScreen()
        self.logs_expanded = False
        self.main_full_redraw = False
        self.render_cache = {"x": "y"}
        self.log_follow = False
        self.log_scroll = 0
        self.log_selection_anchor: int | None = None
        self.log_selection_cursor: int | None = None
        self.status = ""
        self.active_job: dict[str, Any] | None = None
        self.board_job: dict[str, Any] | None = None
        self.last_job: dict[str, Any] | None = None
        self.last_board_job: dict[str, Any] | None = None
        self.last_jobs_by_label: dict[str, dict[str, Any]] = {}
        self.last_board_jobs_by_label: dict[str, dict[str, Any]] = {}
        self.copied_text = ""
        self.run_selected_calls = 0
        self.quit_calls = 0
        self.dialog_workflow = FakeDialogWorkflow(True)
        self.config_workflow = FakeConfigWorkflow()

    def item_enabled(self, _item: MenuItem) -> bool:
        return True

    def run_selected(self) -> None:
        self.run_selected_calls += 1

    def quit(self) -> None:
        self.quit_calls += 1

    def copy_to_clipboard(self, text: str) -> bool:
        self.copied_text = text
        return True

    def dialog_workflow_controller(self) -> FakeDialogWorkflow:
        return self.dialog_workflow

    def config_workflow_controller(self) -> FakeConfigWorkflow:
        return self.config_workflow


class MainKeyControllerTests(unittest.TestCase):
    def test_down_moves_action_selection_and_enables_log_follow(self) -> None:
        port = FakePort()

        main_keys.main_key_controller().handle_key(port, curses.KEY_DOWN)

        self.assertEqual(port.selected, 1)
        self.assertTrue(port.log_follow)

    def test_up_from_first_item_wraps_to_last_item(self) -> None:
        port = FakePort()
        port.items = [
            MenuItem("Configure", "configuration", "Setup", lambda _app: "", lambda _app: None),
            MenuItem("Edit", "configuration", "Edit setup", lambda _app: "", lambda _app: None),
            MenuItem("Build", "build", "Build", lambda _app: "", lambda _app: None),
            MenuItem("Rebuild", "build", "Rebuild", lambda _app: "", lambda _app: None),
            MenuItem("Flash", "flashing", "Flash", lambda _app: "", lambda _app: None),
        ]

        main_keys.main_key_controller().handle_key(port, curses.KEY_UP)

        self.assertEqual(port.menu_focus, "items")
        self.assertEqual(port.active_menu_tab, "configuration")
        self.assertEqual(port.selected, 1)

    def test_down_from_last_item_wraps_to_first_item(self) -> None:
        port = FakePort()
        port.selected = len(port.items) - 1

        main_keys.main_key_controller().handle_key(port, curses.KEY_DOWN)

        self.assertEqual(port.selected, 0)
        self.assertEqual(port.menu_focus, "items")

    def test_stale_log_focus_moves_action_selection_instead_of_scrolling_logs(self) -> None:
        port = FakePort()
        port.focus_panel = "logs"
        panels = FakePanels()

        with patch("components.ui.src.main_keys.ui_panels_api.main_panels_controller", return_value=panels):
            main_keys.main_key_controller().handle_key(port, curses.KEY_DOWN)

        self.assertEqual(port.focus_panel, "actions")
        self.assertEqual(port.selected, 1)
        self.assertEqual(panels.scrolls, [])

    def test_left_right_switch_tabs_and_restore_last_tab_selection(self) -> None:
        port = FakePort()
        port.items = [
            MenuItem("Configure", "configuration", "Setup", lambda _app: "", lambda _app: None),
            MenuItem("Edit", "configuration", "Edit setup", lambda _app: "", lambda _app: None),
            MenuItem("Build", "build", "Build", lambda _app: "", lambda _app: None),
            MenuItem("Rebuild", "build", "Rebuild", lambda _app: "", lambda _app: None),
        ]
        port.active_menu_tab = "configuration"
        port.selected = 1

        controller = main_keys.main_key_controller()
        controller.handle_key(port, curses.KEY_RIGHT)
        self.assertEqual(port.active_menu_tab, "build")
        self.assertEqual(port.selected, 2)

        controller.handle_key(port, curses.KEY_DOWN)
        self.assertEqual(port.selected, 3)

        controller.handle_key(port, curses.KEY_LEFT)
        self.assertEqual(port.focus_panel, "actions")
        self.assertEqual(port.active_menu_tab, "configuration")
        self.assertEqual(port.selected, 1)

    def test_log_wheel_reverses_immediately_inside_wrapped_line(self) -> None:
        port = FakePort()
        port.logs_expanded = True
        port.last_job = {"item_label": "One", "output": ["first", "wrapped", "third", "fourth", "last"]}
        port.render_cache["log_view"] = (4, 3, [0, 1, 1, 1, 1, 2, 3, 4])
        port.log_scroll = 5
        port.log_follow = True
        port.log_selection_cursor = 4
        controller = main_keys.main_key_controller()

        def mouse(y: int, state: int) -> None:
            with patch("components.ui.src.main_keys.curses.getmouse", return_value=(0, 2, y, 0, state)):
                controller.handle_key(port, curses.KEY_MOUSE)

        for button, expected in (
            (curses.BUTTON4_PRESSED, 2),
            (curses.BUTTON5_PRESSED, 5),
            (curses.BUTTON5_PRESSED, 5),
            (curses.BUTTON4_PRESSED, 2),
            (curses.BUTTON4_PRESSED, 0),
            (curses.BUTTON5_PRESSED, 3),
        ):
            mouse(6, button)
            self.assertEqual(port.log_scroll, expected)
            self.assertEqual(port.log_follow, expected == 5)

    def test_expanded_log_drag_scrolls_then_keeps_selected_lines_for_copy(self) -> None:
        port = FakePort()
        port.logs_expanded = True
        port.last_job = {"item_label": "One", "output": ["first", "wrapped", "third", "fourth", "last"]}
        port.render_cache["log_view"] = (4, 3, [0, 1, 1, 1, 1, 2, 3, 4])
        controller = main_keys.main_key_controller()

        def mouse(y: int, state: int) -> None:
            with patch("components.ui.src.main_keys.curses.getmouse", return_value=(0, 2, y, 0, state)):
                controller.handle_key(port, curses.KEY_MOUSE)

        mouse(5, curses.BUTTON1_PRESSED)
        mouse(6, curses.REPORT_MOUSE_POSITION)
        mouse(6, curses.BUTTON5_PRESSED)
        mouse(6, curses.BUTTON1_RELEASED)
        self.assertEqual(port.log_scroll, 3)
        self.assertEqual((port.log_selection_anchor, port.log_selection_cursor), (1, 2))
        mouse(6, curses.BUTTON5_PRESSED)
        mouse(6, curses.BUTTON5_PRESSED)
        self.assertEqual(port.log_scroll, 5)
        self.assertFalse(port.log_follow)
        self.assertEqual((port.log_selection_anchor, port.log_selection_cursor), (1, 2))
        self.assertEqual(port.copied_text, "")
        controller.handle_key(port, ord("c"))
        self.assertEqual(port.copied_text, "wrapped\nthird")

    def test_mouse_wheel_moves_action_selection_one_item(self) -> None:
        port = FakePort()
        button_down = getattr(curses, "BUTTON5_PRESSED", 0x200000)

        with patch("components.ui.src.main_keys.curses.getmouse", return_value=(0, 0, 0, 0, button_down)):
            main_keys.main_key_controller().handle_key(port, curses.KEY_MOUSE)

        self.assertEqual(port.selected, 1)
        self.assertTrue(port.log_follow)

    def test_mouse_wheel_does_not_scroll_collapsed_logs_when_logs_were_focused(self) -> None:
        port = FakePort()
        port.focus_panel = "logs"
        panels = FakePanels()
        button_down = getattr(curses, "BUTTON5_PRESSED", 0x200000)

        with (
            patch("components.ui.src.main_keys.curses.getmouse", return_value=(0, 0, 0, 0, button_down)),
            patch("components.ui.src.main_keys.ui_panels_api.main_panels_controller", return_value=panels),
        ):
            main_keys.main_key_controller().handle_key(port, curses.KEY_MOUSE)

        self.assertEqual(port.focus_panel, "actions")
        self.assertEqual(port.selected, 1)
        self.assertEqual(panels.scrolls, [])

    def test_expanded_logs_escape_restores_previous_focus_and_clears_cache(self) -> None:
        port = FakePort()
        port.logs_expanded = True
        port.focus_before_logs_expanded = "logs"
        port.log_follow = False

        main_keys.main_key_controller().handle_key(port, 27)

        self.assertFalse(port.logs_expanded)
        self.assertEqual(port.focus_panel, "logs")
        self.assertTrue(port.log_follow)
        self.assertTrue(port.main_full_redraw)
        self.assertEqual(port.render_cache, {})

    def test_expanded_logs_horizontal_keys_cannot_change_selected_action(self) -> None:
        port = FakePort()
        port.items = [
            MenuItem("One", "first", "First", lambda _app: "", lambda _app: None),
            MenuItem("Two", "second", "Second", lambda _app: "", lambda _app: None),
        ]
        port.selected = 1
        port.active_menu_tab = "first"
        port.logs_expanded = True

        controller = main_keys.main_key_controller()
        for ch in (curses.KEY_LEFT, curses.KEY_RIGHT, ord("h"), ord("l")):
            controller.handle_key(port, ch)

        self.assertEqual(port.selected, 1)
        self.assertEqual(port.active_menu_tab, "first")
        self.assertTrue(port.logs_expanded)
        self.assertIn("keeps the selected action", port.status)

    def test_opening_expanded_logs_places_cursor_on_last_source_line(self) -> None:
        port = FakePort()
        port.last_job = {
            "item_label": "One",
            "output": ["first", "second", "third"],
        }

        main_keys.main_key_controller().handle_key(port, ord("f"))

        self.assertTrue(port.logs_expanded)
        self.assertEqual(port.log_selection_cursor, 2)
        self.assertIsNone(port.log_selection_anchor)
        self.assertTrue(port.log_follow)
        self.assertEqual(port.status, "Current log line 3")

    def test_expanded_logs_copy_current_line_and_keep_cursor(self) -> None:
        port = FakePort()
        port.logs_expanded = True
        port.log_selection_cursor = 2
        port.last_job = {
            "item_label": "One",
            "output": ["first   ", "", "", "second"],
        }

        main_keys.main_key_controller().handle_key(port, ord("c"))

        self.assertEqual(port.copied_text, "second")
        self.assertEqual(port.log_selection_cursor, 2)
        self.assertIsNone(port.log_selection_anchor)
        self.assertEqual(port.status, "Copied 1 log line; current line 3")

    def test_expanded_logs_visual_selection_copies_only_selected_source_lines(self) -> None:
        port = FakePort()
        port.logs_expanded = True
        port.log_selection_cursor = 0
        port.last_job = {
            "item_label": "One",
            "output": ["first", "second", "third", "fourth"],
        }

        controller = main_keys.main_key_controller()
        controller.handle_key(port, curses.KEY_SF)
        controller.handle_key(port, curses.KEY_SF)
        self.assertEqual(
            port.status,
            "Selected log lines 1-3; current line 3",
        )
        controller.handle_key(port, ord("c"))

        self.assertIsNone(port.log_selection_anchor)
        self.assertEqual(port.log_selection_cursor, 2)
        self.assertEqual(port.copied_text, "first\nsecond\nthird")
        self.assertEqual(port.status, "Copied 3 log lines; current line 3")

    def test_expanded_logs_escape_cancels_selection_before_closing(self) -> None:
        port = FakePort()
        port.logs_expanded = True
        port.log_selection_anchor = 1
        port.log_selection_cursor = 2

        controller = main_keys.main_key_controller()
        controller.handle_key(port, 27)

        self.assertTrue(port.logs_expanded)
        self.assertIsNone(port.log_selection_anchor)
        self.assertEqual(port.log_selection_cursor, 2)
        self.assertEqual(port.status, "Log selection cancelled")

    def test_plain_cursor_move_clears_existing_range(self) -> None:
        port = FakePort()
        port.logs_expanded = True
        port.log_follow = False
        port.log_selection_cursor = 0
        port.last_job = {
            "item_label": "One",
            "output": ["first", "second", "third"],
        }

        controller = main_keys.main_key_controller()
        controller.handle_key(port, curses.KEY_SF)
        controller.handle_key(port, curses.KEY_DOWN)

        self.assertIsNone(port.log_selection_anchor)
        self.assertEqual(port.log_selection_cursor, 2)
        self.assertTrue(port.log_follow)
        self.assertEqual(port.status, "Current log line 3")

    def test_visual_selection_at_last_line_keeps_log_follow_disabled(self) -> None:
        port = FakePort()
        port.logs_expanded = True
        port.log_follow = False
        port.log_selection_cursor = 1
        port.last_job = {
            "item_label": "One",
            "output": ["first", "second", "third"],
        }

        main_keys.main_key_controller().handle_key(port, curses.KEY_SF)

        self.assertEqual(port.log_selection_anchor, 1)
        self.assertEqual(port.log_selection_cursor, 2)
        self.assertFalse(port.log_follow)

    def test_visual_selection_scrolls_to_keep_current_line_visible(self) -> None:
        port = FakePort()
        port.screen = FakeScreen(height=10)
        port.logs_expanded = True
        port.log_selection_cursor = 0
        port.last_job = {
            "item_label": "One",
            "output": [f"line {index}" for index in range(20)],
        }

        controller = main_keys.main_key_controller()
        controller.handle_key(port, curses.KEY_NPAGE)

        self.assertEqual(port.log_selection_cursor, 10)
        self.assertLessEqual(port.log_scroll, 10)
        self.assertGreater(port.log_scroll + 2, 10)

        controller.handle_key(port, curses.KEY_SPREVIOUS)
        self.assertEqual(port.log_selection_anchor, 10)
        self.assertEqual(port.log_selection_cursor, 0)
        self.assertFalse(port.log_follow)

        controller.handle_key(port, curses.KEY_SNEXT)
        controller.handle_key(port, curses.KEY_SNEXT)
        self.assertEqual(port.log_selection_anchor, 10)
        self.assertEqual(port.log_selection_cursor, 19)
        self.assertFalse(port.log_follow)

    def test_settings_hotkey_runs_project_configuration_screen(self) -> None:
        port = FakePort()

        main_keys.main_key_controller().handle_key(port, ord("s"))

        self.assertEqual(port.config_workflow.project_calls, 1)
        self.assertTrue(port.main_full_redraw)
        self.assertTrue(port.menu_dirty)

    def test_escape_with_active_job_does_not_open_exit_confirm(self) -> None:
        port = FakePort()
        port.active_job = {"process": object()}

        main_keys.main_key_controller().handle_key(port, 27)

        self.assertEqual(port.dialog_workflow.calls, 0)
        self.assertEqual(port.quit_calls, 0)
        self.assertIn("Command is running", port.status)

    def test_escape_without_active_job_uses_exit_confirm(self) -> None:
        port = FakePort()

        main_keys.main_key_controller().handle_key(port, 27)

        self.assertEqual(port.dialog_workflow.calls, 1)
        self.assertEqual(port.quit_calls, 1)

    def test_ctrl_c_confirms_even_when_a_job_is_running(self) -> None:
        port = FakePort()
        port.active_job = {"process": object()}
        port.dialog_workflow.result = False

        main_keys.main_key_controller().handle_key(port, 3)

        self.assertEqual(port.dialog_workflow.calls, 1)
        self.assertEqual(port.quit_calls, 0)

    def test_quit_key_requires_confirmation(self) -> None:
        controller = main_keys.main_key_controller()
        port = FakePort()
        port.dialog_workflow.result = False

        controller.handle_key(port, ord("q"))

        self.assertEqual(port.dialog_workflow.calls, 1)
        self.assertEqual(port.quit_calls, 0)

        port.dialog_workflow.result = True
        controller.handle_key(port, ord("q"))

        self.assertEqual(port.dialog_workflow.calls, 2)
        self.assertEqual(port.quit_calls, 1)


if __name__ == "__main__":
    unittest.main()
