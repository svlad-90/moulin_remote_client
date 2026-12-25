"""Regression tests for terminal identity and focus."""

import curses
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from pyte.screens import Char

from components.terminal_multiplexer.api.controller import TerminalMultiplexer
from components.ui.api.input import encode_text_key
from components.ui.api.menu import MenuItem


class TerminalTabsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.mux = TerminalMultiplexer()
        self.port = SimpleNamespace(
            screen=Mock(getmaxyx=Mock(return_value=(40, 100))),
            render_cache={}, active_menu_tab="build", set_cursor=Mock(),
            items=[], selected=0, menu_scroll=0,
        )

    def toggle_controls(self) -> None:
        self.assertTrue(self.mux.handle_key(self.port, 0x1A))

    def terminal_command(self, key: int) -> None:
        if not self.mux.command_pending:
            self.toggle_controls()
        self.assertTrue(self.mux.handle_key(self.port, key))

    @patch("components.terminal_multiplexer.src.controller.TerminalSession")
    def test_ctrl_z_opens_controls_from_menu_and_restores_logs(self, session: Mock) -> None:
        self.toggle_controls()
        self.assertEqual(self.port.active_menu_tab, "build")
        self.assertFalse(self.mux.expanded)
        self.assertEqual(self.port.status, "No open terminals")
        session.return_value.exit_code = None
        self.mux.open(self.port, "Host · SSH", ["ssh", "host"])
        self.terminal_command(0x1A)
        self.port.active_menu_tab = "build"
        self.port.logs_expanded = True
        self.port.menu_scroll = 2

        self.toggle_controls()
        self.assertEqual(self.port.active_menu_tab, "build")
        self.assertTrue(self.mux.expanded)
        self.assertTrue(self.mux.command_pending)
        self.assertTrue(self.mux.handle_key(self.port, 27))
        self.assertTrue(self.mux.expanded)
        self.assertFalse(self.mux.command_pending)
        self.terminal_command(0x1A)

        self.assertEqual(self.port.active_menu_tab, "build")
        self.assertEqual(self.port.menu_scroll, 2)
        self.assertTrue(self.port.logs_expanded)
        self.assertFalse(self.mux.expanded)
        session.return_value.close.assert_not_called()

    @patch("components.terminal_multiplexer.src.controller.TerminalSession")
    def test_fullscreen_footer_leaves_the_last_console_row_visible(self, session: Mock) -> None:
        self.port.add = Mock()
        terminal = session.return_value
        terminal.exit_code = None
        terminal.styled_snapshot.return_value = ([[]] * 36 + [[Char("X")]], (36, 1))
        self.mux.open(self.port, "Host · SSH", ["ssh", "host"])

        with patch.object(self.mux._colors, "attr", return_value=0):
            self.mux.draw_full(self.port)
            self.port.add.assert_any_call(1, 0, "-" * 100, curses.A_DIM)
            self.port.add.assert_any_call(38, 0, "X", 0)
            self.port.add.reset_mock()
            self.toggle_controls()
            self.mux.draw_full(self.port)

        self.port.add.assert_any_call(38, 0, "X", 0)
        self.port.add.assert_any_call(
            39, 0, "Ctrl+Z Back | ←/→ Tabs | Shift+↑/↓/PgUp/PgDn Select | C Copy | End Live | Enter/Esc | D Close",
            curses.A_DIM,
        )
        session.assert_called_once_with(["ssh", "host"], 99, 37)
        self.assertEqual([call.args for call in terminal.resize.call_args_list], [(99, 37), (99, 37)])

    @patch("components.terminal_multiplexer.src.controller.TerminalSession")
    def test_idle_frames_skip_refresh_and_updates_draw_only_changed_rows(self, session: Mock) -> None:
        self.port.add = Mock()
        terminal = session.return_value
        terminal.exit_code = None
        terminal.styled_snapshot.return_value = ([[Char("X")], [Char("Y"), Char("Z")]], None)
        self.mux.open(self.port, "Host · SSH", ["ssh", "host"])

        with patch.object(self.mux._colors, "attr", return_value=0):
            self.mux.draw_full(self.port)
            self.port.screen.reset_mock()
            self.port.add.reset_mock()
            self.mux.draw_full(self.port)
            self.port.screen.refresh.assert_not_called()
            self.port.add.assert_not_called()

            terminal.styled_snapshot.return_value = ([[Char("X")], [Char("Y")]], None)
            self.mux.draw_full(self.port)

        self.port.screen.erase.assert_not_called()
        self.port.screen.move.assert_called_once_with(3, 0)
        self.port.screen.clrtoeol.assert_called_once_with()
        self.port.add.assert_called_once_with(3, 0, "Y", 0)
        self.port.screen.refresh.assert_called_once_with()

    @patch("components.terminal_multiplexer.src.controller.TerminalSession")
    def test_history_navigation_keeps_controls_and_typing_separate(self, session: Mock) -> None:
        terminal = session.return_value
        terminal.exit_code = None
        self.mux.open(self.port, "Host · SSH", ["ssh", "host"])
        self.terminal_command(curses.KEY_UP)
        self.terminal_command(curses.KEY_PPAGE)
        self.terminal_command(curses.KEY_SPREVIOUS)
        self.terminal_command(curses.KEY_SNEXT)
        self.terminal_command(curses.KEY_END)
        self.assertTrue(self.mux.command_pending)
        terminal.send_key.assert_not_called()
        terminal.select_output.assert_any_call(-1)
        terminal.select_output.assert_any_call(-1, page=True)
        terminal.select_output.assert_any_call(-1, extend=True, page=True)
        terminal.select_output.assert_any_call(1, extend=True, page=True)
        terminal.scroll.assert_called_with(None)
        self.terminal_command(10)
        self.mux.handle_key(self.port, curses.KEY_PPAGE)
        terminal.send_key.assert_called_once_with(curses.KEY_PPAGE)

    @patch("components.terminal_multiplexer.src.controller.TerminalSession")
    def test_select_and_copy_with_russian_layout(self, session: Mock) -> None:
        terminal = session.return_value
        terminal.exit_code = None
        terminal.selection_text.return_value = "first\nsecond"
        self.port.copy_to_clipboard = Mock(return_value=True)
        self.mux.open(self.port, "Host · SSH", ["ssh", "host"])
        self.terminal_command(curses.KEY_SR)
        self.terminal_command(encode_text_key("с"))
        terminal.select_output.assert_called_once_with(-1, extend=True)
        self.port.copy_to_clipboard.assert_called_once_with("first\nsecond")
        terminal.clear_selection.assert_called_once_with()
        terminal.send_key.assert_not_called()
        self.assertTrue(self.mux.command_pending)
        self.terminal_command(27)
        self.assertFalse(self.mux.command_pending)
        terminal.scroll.assert_called_once_with(None)
        terminal.send_key.assert_not_called()

    @patch("components.terminal_multiplexer.src.controller.TerminalSession")
    def test_tab_switch_and_full_screen_keep_sessions(self, session: Mock) -> None:
        first, second = Mock(exit_code=None), Mock(exit_code=None)
        session.side_effect = [first, second]
        self.mux.open(self.port, "Host · SSH", ["ssh", "host"])
        self.assertTrue(self.mux.expanded)
        self.terminal_command(0x1A)
        self.assertFalse(self.mux.expanded)
        self.mux.open(self.port, "Host · SSH", ["ssh", "host"])
        self.assertEqual([tab.label for tab in self.mux.tabs], ["Host · SSH", "Host · SSH 2"])
        self.assertTrue(self.mux.expanded)
        self.terminal_command(curses.KEY_LEFT)
        self.assertTrue(self.mux.command_pending)
        self.assertIs(self.mux.active.session, first)
        self.assertTrue(self.mux.handle_key(self.port, curses.KEY_RIGHT))
        self.assertIs(self.mux.active.session, second)
        self.assertTrue(self.mux.handle_key(self.port, curses.KEY_LEFT))
        self.assertIs(self.mux.active.session, first)
        self.assertTrue(self.mux.handle_key(self.port, encode_text_key("я")))
        self.assertTrue(self.mux.command_pending)
        self.terminal_command(10)
        self.assertFalse(self.mux.command_pending)
        self.mux.handle_key(self.port, 1)
        self.mux.handle_key(self.port, 24)
        self.mux.handle_key(self.port, 29)
        self.mux.handle_key(self.port, 27)
        self.mux.handle_key(self.port, encode_text_key("в"))
        self.mux.handle_key(self.port, curses.KEY_UP)
        self.mux.handle_key(self.port, curses.KEY_DOWN)
        self.assertEqual(
            [call.args[0] for call in first.send_key.call_args_list],
            [0x1A, 1, 24, 29, 27, "в", curses.KEY_UP, curses.KEY_DOWN],
        )
        second.send_key.assert_not_called()
        self.terminal_command(curses.KEY_RIGHT)
        self.terminal_command(10)
        self.assertTrue(self.mux.expanded)
        self.assertFalse(self.mux.command_pending)
        second.send_key.assert_not_called()
        self.assertTrue(self.mux.handle_key(self.port, ord("x")))
        second.send_key.assert_called_once_with(ord("x"))
        self.terminal_command(0x1A)
        self.assertFalse(self.mux.expanded)
        self.assertEqual(self.port.active_menu_tab, "build")
        self.assertIs(self.mux.active.session, second)
        self.assertFalse(self.mux.handle_key(self.port, curses.KEY_UP))
        self.terminal_command(10)
        self.assertTrue(self.mux.expanded)
        self.assertIs(self.mux.active.session, second)
        first.close.assert_not_called()
        second.close.assert_not_called()

    @patch("components.terminal_multiplexer.src.controller.TerminalSession")
    def test_enter_closes_only_exited_session(self, session: Mock) -> None:
        first, second = Mock(exit_code=None), Mock(exit_code=None)
        session.side_effect = [first, second]
        build = MenuItem("Build shell", "build", "", Mock(), Mock())
        board = MenuItem("Board shell", "flashing", "", Mock(), Mock())
        self.port.items = [build, board]
        self.mux.open(self.port, "Host · SSH", ["ssh", "host"])
        self.terminal_command(0x1A)
        self.port.active_menu_tab = "flashing"
        self.port.selected = 1
        self.port.menu_scroll = 2
        self.mux.open(self.port, "Board · SSH", ["ssh", "board"])
        self.port.items = [board, build]
        self.assertTrue(self.mux.handle_key(self.port, 13))
        second.send_key.assert_called_once_with(13)
        second.exit_code = 0
        self.assertTrue(self.mux.handle_key(self.port, 13))
        second.close.assert_called_once()
        self.assertIs(self.mux.active.session, first)
        self.assertFalse(self.mux.expanded)
        self.assertEqual(self.port.active_menu_tab, "flashing")
        self.assertEqual(self.port.selected, 0)
        self.assertEqual(self.port.menu_scroll, 2)
        self.terminal_command(10)
        first.exit_code = 0
        self.assertTrue(self.mux.handle_key(self.port, 10))
        self.assertIsNone(self.mux.active)
        self.assertFalse(self.mux.expanded)
        self.assertEqual(self.port.active_menu_tab, "build")

    @patch("components.terminal_multiplexer.src.controller.TerminalSession")
    def test_return_restores_where_fullscreen_was_entered(self, session: Mock) -> None:
        first, second = Mock(exit_code=None), Mock(exit_code=None)
        session.side_effect = [first, second]
        build = MenuItem("Build shell", "build", "", Mock(), Mock())
        board = MenuItem("Board shell", "flashing", "", Mock(), Mock())
        self.port.items = [build, board]
        self.port.menu_scroll = 2
        self.mux.open(self.port, "Host · SSH", ["ssh", "host"])
        self.terminal_command(0x1A)
        self.assertEqual(self.port.active_menu_tab, "build")
        self.assertEqual(self.port.menu_scroll, 2)
        self.port.active_menu_tab = "flashing"
        self.port.selected = 1
        self.port.menu_scroll = 4
        self.mux.open(self.port, "Board · SSH", ["ssh", "board"])
        self.port.items = [board, build]
        self.terminal_command(curses.KEY_LEFT)

        self.terminal_command(10)
        self.assertTrue(self.mux.expanded)
        self.terminal_command(0x1A)
        self.assertEqual(self.port.active_menu_tab, "flashing")
        self.assertEqual(self.port.selected, 0)
        self.assertEqual(self.port.menu_scroll, 4)
        self.assertFalse(self.mux.expanded)
        self.assertIs(self.mux.active.session, first)

        self.port.active_menu_tab = "tftp/nfs"
        self.terminal_command(10)
        self.assertTrue(self.mux.expanded)
        self.terminal_command(curses.KEY_RIGHT)
        self.terminal_command(0x1A)
        self.assertFalse(self.mux.expanded)
        self.assertEqual(self.port.active_menu_tab, "tftp/nfs")
        self.assertIs(self.mux.active.session, second)

        first.close.assert_not_called()
        second.close.assert_not_called()

    @patch("components.terminal_multiplexer.src.controller.TerminalSession")
    def test_close_in_controls_keeps_chooser_until_the_last_session(self, session: Mock) -> None:
        first, second = Mock(exit_code=None), Mock(exit_code=None)
        session.side_effect = [first, second]
        self.mux.open(self.port, "Host · SSH", ["ssh", "host"])
        self.terminal_command(0x1A)
        self.port.active_menu_tab = "flashing"
        self.mux.open(self.port, "Board · SSH", ["ssh", "board"])
        self.terminal_command(curses.KEY_LEFT)

        self.mux.close_selected(self.port)

        self.assertTrue(self.mux.expanded)
        self.assertTrue(self.mux.command_pending)
        self.assertIs(self.mux.active.session, second)
        first.close.assert_called_once_with()
        second.close.assert_not_called()

        self.mux.close_selected(self.port)

        self.assertFalse(self.mux.expanded)
        self.assertEqual(self.port.active_menu_tab, "flashing")
        second.close.assert_called_once_with()

    @patch("components.terminal_multiplexer.src.controller.TerminalSession")
    @patch("components.terminal_multiplexer.src.controller.curses.mousemask")
    def test_fullscreen_releases_mouse_and_restores_menu_mask(self, mousemask: Mock, session: Mock) -> None:
        mousemask.return_value = (0, curses.ALL_MOUSE_EVENTS)
        session.return_value.exit_code = None
        self.mux.open(self.port, "Host · SSH", ["ssh", "host"])
        wheel = curses.BUTTON4_PRESSED | curses.BUTTON5_PRESSED
        mousemask.assert_called_once_with(0)
        self.mux.handle_key(self.port, 0x1A)
        mousemask.assert_called_with(wheel)
        self.mux.handle_key(self.port, 10)
        mousemask.assert_called_with(0)

        self.terminal_command(0x1A)
        mousemask.assert_called_with(curses.ALL_MOUSE_EVENTS)

        self.terminal_command(10)
        mousemask.assert_called_with(0)
        self.mux.close_selected(self.port)
        mousemask.assert_called_with(curses.ALL_MOUSE_EVENTS)
        self.assertEqual(mousemask.call_count, 10)

    @patch("components.terminal_multiplexer.src.controller.TerminalSession")
    @patch("curses.mousemask")
    def test_workspace_drag_in_controls(self, mask: Mock, session: Mock) -> None:
        mask.return_value = (0, 0)
        session.return_value.exit_code = None
        self.mux.open(self.port, "Board", ["ssh", "board"])
        self.mux.handle_key(self.port, 0x1A)
        with patch("curses.getmouse", return_value=(0, 4, 3, 0, curses.BUTTON4_PRESSED)):
            self.mux.handle_key(self.port, curses.KEY_MOUSE)
        session.return_value.scroll.assert_called_once_with(-3)
        self.assertTrue(mask.call_args.args[0] & curses.BUTTON4_PRESSED)
        self.port.render_cache.update(terminal_top=2, terminal_lines=[[], []])
        with patch("curses.getmouse", return_value=(0, 4, 3, 0, curses.BUTTON1_PRESSED)):
            self.mux.handle_key(self.port, curses.KEY_MOUSE)
        session.return_value.mouse_select.assert_called_once_with(1, 4, begin=True, released=False)
        self.assertTrue(self.mux.command_pending)

    @patch("components.terminal_multiplexer.src.controller.TerminalSession")
    def test_wheel_scrolls_only_active_tab_without_switching_focus(self, session: Mock) -> None:
        first, second = Mock(exit_code=None), Mock(exit_code=None)
        session.side_effect = [first, second]
        self.mux.open(self.port, "Host", ["ssh", "host"])
        self.mux.open(self.port, "Board", ["ssh", "board"])
        self.mux.handle_key(self.port, 0x1A)
        with patch.object(curses, "getmouse", return_value=(0, 5, 6, 0, curses.BUTTON4_PRESSED)):
            self.assertTrue(self.mux.handle_key(self.port, curses.KEY_MOUSE))
        second.scroll.assert_called_once_with(-3)
        second.send_key.assert_not_called()
        self.assertTrue(self.mux.command_pending)
        self.mux.handle_key(self.port, curses.KEY_LEFT)
        with patch.object(curses, "getmouse", return_value=(0, 5, 6, 0, curses.BUTTON5_PRESSED)):
            self.assertTrue(self.mux.handle_key(self.port, curses.KEY_MOUSE))
        self.assertTrue(self.mux.command_pending)
        first.scroll.assert_called_once_with(3)
        second.scroll.assert_called_once_with(-3)

    @patch("components.terminal_multiplexer.src.controller.TerminalSession")
    def test_uart_reopens_same_session_and_release_is_scoped(self, session: Mock) -> None:
        first, second = Mock(exit_code=None), Mock(exit_code=None)
        session.side_effect = [first, second]
        self.mux.open(self.port, "A · UART", ["serial-a"], uart=("host", "/dev/tty0"), board_id="A")
        self.mux.open(self.port, "B · UART", ["serial-b"], uart=("host", "/dev/tty1"), board_id="B")
        self.mux.open(self.port, "A · UART", ["serial-a"], uart=("host", "/dev/tty0"), board_id="A")
        self.assertEqual(session.call_count, 2)
        self.assertIs(self.mux.active.session, first)
        self.mux.release_uart("A")
        first.close.assert_called_once()
        second.close.assert_not_called()
