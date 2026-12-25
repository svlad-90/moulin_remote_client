"""Main screen key handling workflow."""

from __future__ import annotations

import curses
from typing import Any

from components.jobs.api import jobs as job_api
from components.ui.api import dialogs as ui_dialog_api
from components.ui.api import input as ui_input_api
from components.ui.api import menu as ui_menu_api
from components.ui.api import panels as ui_panels_api


class MainKeyController:
    """Handle keyboard actions for the main screen."""

    def handle_key(self, port: Any, ch: int) -> None:
        if ch == 3:
            content = ui_dialog_api.exit_confirm_content(ctrl_c_confirms=True)
            if port.dialog_workflow_controller().run_confirm_dialog(port, content):
                port.quit()
            return
        if port.logs_expanded:
            self._handle_expanded_logs_key(port, ch)
            return
        self._sync_menu_state(port)
        if ch == curses.KEY_LEFT or ui_input_api.key_code_matches(ch, "h"):
            port.focus_panel = "actions"
            self._move_tab(port, -1)
        elif ch == curses.KEY_RIGHT or ui_input_api.key_code_matches(ch, "l"):
            port.focus_panel = "actions"
            self._move_tab(port, 1)
        elif ch == curses.KEY_UP or ui_input_api.key_code_matches(ch, "k"):
            self._move_vertical(port, -1)
        elif ch == curses.KEY_DOWN or ui_input_api.key_code_matches(ch, "j"):
            self._move_vertical(port, 1)
        elif ch == curses.KEY_MOUSE:
            self._handle_mouse(port)
        elif ch in (curses.KEY_ENTER, 10, 13) and port.focus_panel == "actions" and getattr(port, "menu_focus", "items") == "tabs":
            port.menu_focus = "items"
        elif ch in (curses.KEY_ENTER, 10, 13) or ui_input_api.key_code_matches(ch, "r"):
            port.run_selected()
        elif ui_input_api.key_code_matches(ch, "f"):
            port.focus_before_logs_expanded = port.focus_panel
            port.logs_expanded = True
            self._initialize_log_cursor(port)
            port.main_full_redraw = True
            port.render_cache.clear()
        elif ui_input_api.key_code_matches(ch, "s"):
            port.config_workflow_controller().run_project_configurations_screen(port)
            port.main_full_redraw = True
            port.menu_dirty = True
        elif ui_input_api.key_code_matches(ch, "q"):
            content = ui_dialog_api.exit_confirm_content()
            if port.dialog_workflow_controller().run_confirm_dialog(port, content):
                port.quit()
        elif ch == 27:
            self._handle_escape(port)
        else:
            port.status = f"Unknown key: {chr(ch)!r}" if 0 <= ch < 256 else f"Unknown key: {ch}"

    def _sync_menu_state(self, port: Any) -> None:
        if not hasattr(port, "menu_focus"):
            port.menu_focus = "items"
        if not hasattr(port, "active_menu_tab"):
            port.active_menu_tab = ""
        if not hasattr(port, "menu_tab_selection"):
            port.menu_tab_selection = {}
        if not port.items:
            return
        enabled = [port.item_enabled(item) for item in port.items]
        port.active_menu_tab = ui_menu_api.normalize_active_tab(port.active_menu_tab, port.items, port.selected)
        visible = ui_menu_api.visible_item_indices(port.items, port.active_menu_tab)
        if visible:
            port.selected = ui_menu_api.nearest_visible_selection(port.selected, visible, enabled)

    def _handle_expanded_logs_key(self, port: Any, ch: int) -> None:
        if ch in (curses.KEY_LEFT, curses.KEY_RIGHT) or ui_input_api.key_code_matches(
            ch, "h", "l"
        ):
            port.status = "Full Logs keeps the selected action; use f/Esc to return"
        elif ch == 27 and self._range_selected(port):
            self._clear_log_selection(port)
            port.status = "Log selection cancelled"
        elif ui_input_api.key_code_matches(ch, "f") or ch == 27:
            self._clear_log_cursor(port)
            port.logs_expanded = False
            port.focus_panel = port.focus_before_logs_expanded
            port.log_follow = True
            port.main_full_redraw = True
            port.render_cache.clear()
        elif ch == curses.KEY_UP or ui_input_api.key_code_matches(ch, "k"):
            self._move_log_cursor(port, -1, extend=False)
        elif ch == curses.KEY_DOWN or ui_input_api.key_code_matches(ch, "j"):
            self._move_log_cursor(port, 1, extend=False)
        elif ch == getattr(curses, "KEY_SR", -1):
            self._move_log_cursor(port, -1, extend=True)
        elif ch == getattr(curses, "KEY_SF", -1):
            self._move_log_cursor(port, 1, extend=True)
        elif ch in (curses.KEY_PPAGE, curses.KEY_SPREVIOUS):
            self._move_log_cursor(port, -10, extend=ch == curses.KEY_SPREVIOUS)
        elif ch in (curses.KEY_NPAGE, curses.KEY_SNEXT):
            self._move_log_cursor(port, 10, extend=ch == curses.KEY_SNEXT)
        elif ui_input_api.key_code_matches(ch, "c"):
            self._copy_logs(port)
        elif ch == curses.KEY_MOUSE:
            self._handle_mouse(port)
        else:
            port.status = "Use Shift+Up/Down/PgUp/PgDn to select, c to copy"

    @staticmethod
    def _range_selected(port: Any) -> bool:
        return getattr(port, "log_selection_anchor", None) is not None

    @staticmethod
    def _clear_log_selection(port: Any) -> None:
        port.render_cache.pop("log_dragging", None)
        port.log_selection_anchor = None
        port.main_full_redraw = True

    @staticmethod
    def _clear_log_cursor(port: Any) -> None:
        port.log_selection_anchor = None
        port.log_selection_cursor = None
        port.main_full_redraw = True

    def _display_job(self, port: Any) -> dict[str, Any] | None:
        if not port.items:
            return None
        item = port.items[min(max(port.selected, 0), len(port.items) - 1)]
        return ui_menu_api.display_job_for_item(
            item,
            active_job=port.active_job,
            board_job=port.board_job,
            last_board_job=port.last_board_job,
            last_job=port.last_job,
            last_board_jobs_by_label=getattr(port, "last_board_jobs_by_label", {}),
            last_jobs_by_label=getattr(port, "last_jobs_by_label", {}),
        )

    def _initialize_log_cursor(self, port: Any) -> None:
        job = self._display_job(port)
        source = job_api.job_output_lines(job)
        if not source:
            self._clear_log_cursor(port)
            port.status = "No command log"
            return
        port.log_selection_anchor = None
        port.log_selection_cursor = len(source) - 1
        self._reveal_log_cursor(port, job)
        port.log_follow = job_api.job_running(job)
        port.status = f"Current log line {len(source)}"

    def _move_log_cursor(self, port: Any, delta: int, *, extend: bool) -> None:
        job = self._display_job(port)
        source = job_api.job_output_lines(job)
        if not source:
            self._clear_log_cursor(port)
            port.status = "No command log"
            return
        previous = min(
            max(0, int(getattr(port, "log_selection_cursor", len(source) - 1))),
            len(source) - 1,
        )
        if extend:
            if not self._range_selected(port):
                port.log_selection_anchor = previous
        else:
            port.log_selection_anchor = None
        cursor = min(
            max(0, previous + delta),
            len(source) - 1,
        )
        port.log_selection_cursor = cursor
        self._reveal_log_cursor(port, job)
        if not self._range_selected(port) and cursor == len(source) - 1:
            port.log_follow = True
        if self._range_selected(port):
            anchor = int(port.log_selection_anchor)
            lower, upper = sorted((anchor, cursor))
            port.status = (
                f"Selected log lines {lower + 1}-{upper + 1}; "
                f"current line {cursor + 1}"
            )
        else:
            port.status = f"Current log line {cursor + 1}"

    def _reveal_log_cursor(self, port: Any, job: dict[str, Any]) -> None:
        cursor = int(port.log_selection_cursor)
        height, width = port.screen.getmaxyx()
        source_indices = job_api.wrapped_job_output_source_indices(job, width - 4)
        visual_index = next(
            (index for index, source_index in enumerate(source_indices) if source_index == cursor),
            0,
        )
        visible = max(1, height - 8)
        if visual_index < port.log_scroll:
            port.log_scroll = visual_index
        elif visual_index >= port.log_scroll + visible:
            port.log_scroll = max(0, visual_index - visible + 1)
        port.log_follow = False
        port.main_full_redraw = True

    def _copy_logs(self, port: Any) -> None:
        port.main_full_redraw = True
        job = self._display_job(port)
        if job is None:
            port.status = "No command log to copy"
            return
        source = job_api.job_output_lines(job)
        if not source:
            port.status = "Command log is empty"
            return
        cursor = min(
            max(0, int(getattr(port, "log_selection_cursor", len(source) - 1))),
            len(source) - 1,
        )
        start = cursor
        end = cursor
        if self._range_selected(port):
            start, end = sorted(
                (int(port.log_selection_anchor), int(port.log_selection_cursor))
            )
        text = job_api.clipboard_log_text(job, start, end)
        if not text:
            port.status = "Command log is empty"
            return
        if port.copy_to_clipboard(text):
            count = end - start + 1
            self._clear_log_selection(port)
            noun = "line" if count == 1 else "lines"
            port.status = f"Copied {count} log {noun}; current line {cursor + 1}"
        else:
            port.status = "Could not copy command log"

    def _handle_mouse(self, port: Any) -> None:
        try:
            _mouse_id, _x, y, _z, bstate = curses.getmouse()
        except curses.error:
            return
        delta = 0
        if bstate & getattr(curses, "BUTTON4_PRESSED", 0):
            delta = -1
        elif bstate & getattr(curses, "BUTTON5_PRESSED", 0):
            delta = 1
        if port.logs_expanded:
            self._log_mouse(port, y, bstate, delta * 3)
        elif delta:
            self._move_menu_wheel(port, delta)

    def _log_mouse(self, port: Any, y: int, buttons: int, delta: int) -> None:
        view = port.render_cache.get("log_view")
        if not view:
            return
        top, visible, indices = view
        dragging = port.render_cache.get("log_dragging", False)
        released = bool(buttons & curses.BUTTON1_RELEASED)
        if delta:
            # Scroll the viewport independently of the selected source lines.
            maximum = max(0, len(indices) - visible)
            port.log_scroll = min(maximum, max(0, port.log_scroll + delta))
            selected = self._range_selected(port)
            port.log_follow = delta > 0 and port.log_scroll == maximum and not selected and not dragging
            if not dragging:
                if not selected and indices:
                    # Keep the keyboard cursor visible without moving the viewport.
                    first = indices[port.log_scroll]
                    last = indices[min(port.log_scroll + visible, len(indices)) - 1]
                    cursor = port.log_selection_cursor
                    port.log_selection_cursor = first if cursor is None else min(last, max(first, cursor))
                return
        elif buttons & curses.BUTTON1_PRESSED and not dragging:
            if not 0 <= y - top < min(visible, len(indices) - port.log_scroll):
                return
            port.render_cache["log_dragging"] = True
            port.log_selection_anchor = indices[port.log_scroll + y - top]
        elif not dragging:
            return
        if released:
            port.render_cache.pop("log_dragging", None)
        offset = min(max(0, y - top), visible - 1)
        port.log_selection_cursor = indices[min(port.log_scroll + offset, len(indices) - 1)]
        port.log_follow = False
        port.status = "Log lines selected | c copy | Esc clear"

    def _move_menu_wheel(self, port: Any, delta: int) -> None:
        port.focus_panel = "actions"
        if getattr(port, "menu_focus", "items") == "tabs":
            port.menu_focus = "items"
            return
        self._move_items_or_focus_tabs(port, delta)
        port.log_follow = True

    def _move_vertical(self, port: Any, delta: int) -> None:
        port.focus_panel = "actions"
        if getattr(port, "menu_focus", "items") == "tabs":
            port.menu_focus = "items"
        else:
            self._move_items_or_focus_tabs(port, delta)
        port.log_follow = True

    def _move_items_or_focus_tabs(self, port: Any, delta: int) -> None:
        visible = ui_menu_api.visible_item_indices(port.items, getattr(port, "active_menu_tab", ""))
        enabled = [port.item_enabled(item) for item in port.items]
        candidates = [index for index in visible if 0 <= index < len(enabled) and enabled[index]]
        if not candidates:
            port.menu_focus = "tabs"
            return
        if port.selected not in candidates:
            port.selected = candidates[0]
            return
        position = candidates.index(port.selected)
        if delta < 0 and position == 0:
            port.selected = candidates[-1]
            return
        if delta > 0 and position == len(candidates) - 1:
            port.selected = candidates[0]
            return
        port.selected = candidates[position + delta]

    def _move_tab(self, port: Any, delta: int) -> None:
        tabs = ui_menu_api.menu_tabs(port.items)
        if not tabs:
            return
        active = ui_menu_api.normalize_active_tab(getattr(port, "active_menu_tab", ""), port.items, port.selected)
        self._remember_tab_selection(port, active)
        next_tab = tabs[(tabs.index(active) + delta) % len(tabs)]
        port.active_menu_tab = next_tab
        self._select_tab_item(port, next_tab)
        port.menu_scroll = 0

    def _remember_tab_selection(self, port: Any, tab: str) -> None:
        if not hasattr(port, "menu_tab_selection"):
            port.menu_tab_selection = {}
        visible = ui_menu_api.visible_item_indices(port.items, tab)
        if port.selected in visible:
            port.menu_tab_selection[tab] = port.selected

    def _select_tab_item(self, port: Any, tab: str) -> None:
        visible = ui_menu_api.visible_item_indices(port.items, tab)
        enabled = [port.item_enabled(item) for item in port.items]
        remembered = getattr(port, "menu_tab_selection", {}).get(tab)
        if remembered in visible and 0 <= remembered < len(enabled) and enabled[remembered]:
            port.selected = remembered
            return
        enabled_visible = [index for index in visible if 0 <= index < len(enabled) and enabled[index]]
        if enabled_visible:
            port.selected = enabled_visible[0]
        elif visible:
            port.selected = visible[0]

    def _handle_escape(self, port: Any) -> None:
        if job_api.has_active_job(port.active_job, port.board_job):
            port.status = "Command is running; use q after it finishes or open the command screen to stop it"
            return
        # A terminal can send Alt+Enter as Escape followed by Enter.
        content = ui_dialog_api.exit_confirm_content(enter_confirms=False)
        if port.dialog_workflow_controller().run_confirm_dialog(port, content):
            port.quit()


def main_key_controller() -> MainKeyController:
    return MainKeyController()
