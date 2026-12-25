"""Terminal tabs and input focus for the Moulin TUI."""

from __future__ import annotations

import curses
from collections.abc import Sequence
from contextlib import suppress
from dataclasses import dataclass
from itertools import groupby
from typing import Any

from components.terminal.api.session import TerminalSession
from components.terminal_multiplexer.src.colors import TerminalColors
from components.ui.api.input import decode_text_key, key_code_matches
from components.ui.api.menu import item_tab

CONTROLS_KEY = 0x1A  # Ctrl+Z
_WHEEL_LINES = 3
_WHEEL_UP = getattr(curses, "BUTTON4_PRESSED", 0)
_WHEEL_DOWN = getattr(curses, "BUTTON5_PRESSED", 0)


@dataclass(frozen=True)
class MenuOrigin:
    tab: str
    action: tuple[str, str] | None
    scroll: int
    logs_expanded: bool
    menu_focus: str
    focus_panel: str

    @classmethod
    def capture(cls, port: Any) -> MenuOrigin:
        tab = port.active_menu_tab
        items = port.items
        item = items[port.selected] if 0 <= port.selected < len(items) else None
        action = (item.group, item.label) if item is not None and item_tab(item) == tab else None
        return cls(
            tab, action, port.menu_scroll, getattr(port, "logs_expanded", False),
            getattr(port, "menu_focus", "items"), getattr(port, "focus_panel", "actions"),
        )

    def restore(self, port: Any) -> None:
        port.active_menu_tab = self.tab
        port.menu_scroll = self.scroll
        port.logs_expanded = self.logs_expanded
        port.menu_focus = self.menu_focus
        port.focus_panel = self.focus_panel
        if self.action is not None:
            for index, item in enumerate(port.items):
                if item_tab(item) == self.tab and (item.group, item.label) == self.action:
                    port.selected = index
                    break


@dataclass
class TerminalTab:
    label: str
    session: TerminalSession
    uart: tuple[str, str] | None
    board_id: str | None
    origin: MenuOrigin


class TerminalMultiplexer:
    """Own sessions independently of the currently selected board or menu."""

    def __init__(self) -> None:
        self.tabs: list[TerminalTab] = []
        self.selected = 0
        self._fullscreen_origin: MenuOrigin | None = None
        self._menu_mouse_mask: int | None = None
        self.command_pending = False
        self._colors = TerminalColors()
        self._clipboard_notice = ""

    @property
    def active(self) -> TerminalTab | None:
        return self.tabs[self.selected] if self.tabs else None

    @property
    def expanded(self) -> bool:
        return self._fullscreen_origin is not None

    @property
    def typing_session(self) -> TerminalSession | None:
        active = self.active
        if self.expanded and not self.command_pending and active is not None and active.session.exit_code is None:
            return active.session
        return None

    def _set_controls(self, enabled: bool) -> None:
        if self.expanded and self.command_pending != enabled:
            with suppress(curses.error):
                curses.mousemask((_WHEEL_UP | _WHEEL_DOWN) if enabled else 0)
        self.command_pending = enabled

    def _set_fullscreen(self, origin: MenuOrigin | None) -> None:
        self._fullscreen_origin = origin
        with suppress(curses.error):
            if origin is not None and self._menu_mouse_mask is None:
                _, self._menu_mouse_mask = curses.mousemask(0)
                # ncurses click aggregation can discard intervening wheel
                # events when the user releases the button after scrolling.
                curses.mouseinterval(0)
            elif origin is None and self._menu_mouse_mask is not None:
                curses.mousemask(self._menu_mouse_mask)
                self._menu_mouse_mask = None
                # Python exposes no getter for the previous ncurses interval.
                curses.mouseinterval(166)  # ncurses default, in milliseconds

    def open(
        self, port: Any, title: str, argv: Sequence[str], *,
        uart: tuple[str, str] | None = None, board_id: str | None = None,
    ) -> None:
        origin = MenuOrigin.capture(port)
        for index, tab in enumerate(self.tabs):
            if uart is not None and tab.uart == uart and tab.session.exit_code is None:
                self.selected = index
                self._set_fullscreen(origin)
                self.command_pending = False
                self._redraw(port)
                return
        label = title
        number = 2
        while any(tab.label == label for tab in self.tabs):
            label = f"{title} {number}"
            number += 1
        height, width = port.screen.getmaxyx()
        try:
            session = TerminalSession(argv, max(1, width - 1), max(1, height - 3))
        except OSError as error:
            port.status = f"Cannot open terminal: {error}"
            return
        self.tabs.append(TerminalTab(label, session, uart, board_id, origin))
        self.selected = len(self.tabs) - 1
        self._set_fullscreen(origin)
        self.command_pending = False
        self._redraw(port)

    def _redraw(self, port: Any) -> None:
        port.main_full_redraw = True
        port.render_cache.clear()

    def close_selected(self, port: Any) -> None:
        tab = self.active
        if tab is None:
            return
        was_expanded = self.expanded
        closing_from_controls = was_expanded and self.command_pending
        origin = self._fullscreen_origin if closing_from_controls else tab.origin
        self.tabs.pop(self.selected)
        tab.session.close()
        self.selected = min(self.selected, max(0, len(self.tabs) - 1))
        if closing_from_controls and self.tabs:
            self._redraw(port)
            return
        self._set_fullscreen(None)
        self.command_pending = False
        port.set_cursor(False)
        if was_expanded and origin is not None:
            origin.restore(port)
        self._redraw(port)

    def release_uart(self, board_id: str) -> None:
        for tab in self.tabs:
            if tab.uart is not None and tab.board_id == board_id:
                tab.session.close()

    def close(self) -> None:
        self._set_fullscreen(None)
        for tab in self.tabs:
            tab.session.close()

    def mouse_selection(self, port: Any, session: TerminalSession, x: int, y: int, *, begin: bool, released: bool) -> None:
        """Translate terminal coordinates past the tab bar and separator."""
        top = port.render_cache.get("terminal_top", 2)
        if begin and not top <= y < top + len(port.render_cache.get("terminal_lines", [])):
            return
        session.mouse_select(y - top, x, begin=begin, released=released)

    def handle_key(self, port: Any, key: int) -> bool:
        self._clipboard_notice = ""
        active = self.active
        if not self.expanded:
            if key != CONTROLS_KEY:
                return False
            if active is not None:
                self._set_fullscreen(MenuOrigin.capture(port))
                self._set_controls(True)
            else:
                port.status = "No open terminals"
            self._redraw(port)
            return True
        if key == curses.KEY_MOUSE:
            with suppress(curses.error):
                _, x, y, _, buttons = curses.getmouse()
                selection = curses.BUTTON1_PRESSED | curses.BUTTON1_RELEASED | curses.REPORT_MOUSE_POSITION
                if active is not None and buttons & selection and not buttons & (_WHEEL_UP | _WHEEL_DOWN):
                    self.mouse_selection(port, active.session, x, y, begin=bool(buttons & curses.BUTTON1_PRESSED),
                                         released=bool(buttons & curses.BUTTON1_RELEASED))
                if active is not None and buttons & (_WHEEL_UP | _WHEEL_DOWN):
                    active.session.scroll(-_WHEEL_LINES if buttons & _WHEEL_UP else _WHEEL_LINES)
            return True
        enter_keys = (curses.KEY_ENTER, 10, 13)
        if self.command_pending:
            typing_keys = (*enter_keys, 27)
            self._set_controls(key not in (*typing_keys, CONTROLS_KEY))
            if key in (curses.KEY_LEFT, curses.KEY_RIGHT) and self.tabs:
                self.selected = (self.selected + (-1 if key == curses.KEY_LEFT else 1)) % len(self.tabs)
            elif active is not None and key in (curses.KEY_UP, curses.KEY_DOWN):
                active.session.select_output(-1 if key == curses.KEY_UP else 1)
            elif active is not None and key in (curses.KEY_SR, curses.KEY_SF):
                active.session.select_output(-1 if key == curses.KEY_SR else 1, extend=True)
            elif active is not None and key in (curses.KEY_PPAGE, curses.KEY_NPAGE):
                active.session.select_output(-1 if key == curses.KEY_PPAGE else 1, page=True)
            elif active is not None and key in (curses.KEY_SPREVIOUS, curses.KEY_SNEXT):
                active.session.select_output(
                    -1 if key == curses.KEY_SPREVIOUS else 1, extend=True, page=True
                )
            elif active is not None and key_code_matches(key, "c"):
                selected_text = active.session.selection_text()
                if port.copy_to_clipboard(selected_text):
                    active.session.clear_selection()
                    self._clipboard_notice = "Copied to clipboard"
                else:
                    self._clipboard_notice = "Could not copy terminal output" if selected_text else "No text to copy"
            elif active is not None and key in (*typing_keys, curses.KEY_END):
                active.session.scroll(None)
            elif self._fullscreen_origin is not None and key == CONTROLS_KEY:
                port.set_cursor(False)
                self._fullscreen_origin.restore(port)
                self._set_fullscreen(None)
            elif key_code_matches(key, "z") and active is not None:
                active.session.send_key(CONTROLS_KEY)
            self._redraw(port)
            return True
        if key == CONTROLS_KEY:
            self._set_controls(True)
            self._redraw(port)
            return True
        if key in enter_keys and active is not None and active.session.exit_code is not None:
            self.close_selected(port)
            return True
        if active is not None:
            if key in (getattr(curses, "KEY_SPREVIOUS", -2), getattr(curses, "KEY_SNEXT", -3)):
                active.session.page(-1 if key == getattr(curses, "KEY_SPREVIOUS", -2) else 1)
            else:
                active.session.send_key(decode_text_key(key) or key)
        return True

    def draw_full(self, port: Any) -> None:
        height, width = port.screen.getmaxyx()
        active = self.active
        layout = (height, width, id(active))
        cache = port.render_cache
        full_redraw = cache.get("terminal_layout") != layout
        if full_redraw:
            port.screen.erase()
            cache["terminal_layout"] = layout
        changed = full_redraw
        if height >= 3:
            height -= 1
            code = active.session.exit_code if active is not None else None
            if self.command_pending:
                hint = "Ctrl+Z Back | ←/→ Tabs | Shift+↑/↓/PgUp/PgDn Select | C Copy | End Live | Enter/Esc | D Close"
                if self._clipboard_notice:
                    hint = f"Ctrl+Z Back | {self._clipboard_notice}"
            elif code is not None:
                hint = f"Exited ({code}) · Enter closes tab"
            else:
                hint = "Ctrl+Z controls"
            if full_redraw or cache.get("terminal_hint") != hint:
                hint_width = max(0, width - 1)
                if not full_redraw:
                    port.screen.move(height, 0)
                    port.screen.clrtoeol()
                port.add(height, 0, hint[:hint_width], curses.A_DIM)
                cache["terminal_hint"] = hint
                changed = True
        if self._draw_terminal(port, height, width, full_redraw=full_redraw, changed=changed):
            port.screen.refresh()

    def _draw_terminal(self, port: Any, height: int, width: int, *, full_redraw: bool, changed: bool) -> bool:
        if height < 2 or width < 4:
            return changed
        if full_redraw:
            self._draw_tabs(port, 0, 0, width)
        active = self.active
        if active is None:
            return changed
        first_row = 2 if height > 2 else 1
        if full_redraw and first_row == 2:
            port.add(1, 0, "-" * width, curses.A_DIM)
        rows = height - first_row
        if full_redraw:
            active.session.resize(width - 1, rows)
        lines, cursor = active.session.styled_snapshot()
        cache = port.render_cache
        cache["terminal_top"] = first_row
        previous_lines = [] if full_redraw else cache.get("terminal_lines", [])
        for row in range(rows):
            line = lines[row] if row < len(lines) else []
            previous_line = previous_lines[row] if row < len(previous_lines) else []
            if previous_line == line:
                continue
            changed = True
            target_row = first_row + row
            if not full_redraw:
                port.screen.move(target_row, 0)
                port.screen.clrtoeol()
            limit = width - 1
            if limit < len(line) and line[limit].data == "":
                # Avoid drawing half of a wide character at the panel edge.
                limit -= 1
            for _, run in groupby(enumerate(line[:limit]), key=lambda item: item[1][1:]):
                cells = list(run)
                column, style = cells[0]
                text = "".join(cell.data for _, cell in cells)
                if text:
                    port.add(target_row, column, text, self._colors.attr(style))
        cache["terminal_lines"] = lines[:rows]
        if active.session.exit_code is not None or self.command_pending:
            cursor = None
        if full_redraw or cache.get("terminal_cursor") != cursor:
            port.set_cursor(cursor is not None)
            cache["terminal_cursor"] = cursor
            changed = True
        if changed and cursor is not None:
            row, column = cursor
            port.screen.move(first_row + min(row, rows - 1), min(column, width - 2))
        return changed

    def _draw_tabs(self, port: Any, row: int, left: int, width: int) -> None:
        if not self.tabs:
            port.add(row, left, "Terminals"[:width], curses.A_BOLD)
            return
        index = 0
        available = max(1, width)
        labels = [f" {tab.label} " for tab in self.tabs]
        while index < self.selected:
            label_width = sum(map(len, labels[index:self.selected + 1]))
            if label_width + self.selected - index <= available:
                break
            index += 1
        for position, label in enumerate(labels[index:], index):
            if not available:
                break
            if position > index:
                if available <= 2:
                    break
                port.add(row, left, "│", curses.A_DIM)
                left += 1
                available -= 1
            shown = label[:available]
            attr = curses.A_REVERSE if position == self.selected else curses.A_DIM
            port.add(row, left, shown, attr)
            left += len(shown)
            available -= len(shown)
