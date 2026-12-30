import curses
import os
import secrets
import socket
import unittest
from unittest.mock import Mock, call, patch

from components.terminal.src.session import _TerminalScreen, _TerminalStream
from components.ui.api.terminal_port import terminal_port_controller


class RawInputTests(unittest.TestCase):
    def test_private_sequences_are_always_keyboard_data(self) -> None:
        controller = terminal_port_controller()
        self.addCleanup(controller.close_job_event_channel)
        session = Mock()
        keys = b"\x1b[A\x1b[9001~\x1b[9002~\x1b[9003~"
        for mode in ("", "console"):
            controller._mouse_mode = mode
            with patch("os.read", side_effect=[bytes([b]) for b in keys] + [b""]):
                controller._forward_console_input(0, session)
            session.send.assert_called_once_with(keys)
            session.reset_mock()
        controller._mouse_mode = ""

    def test_drag_wheel_release_and_focus_reports_preserve_selection(self) -> None:
        controller = terminal_port_controller()
        self.addCleanup(controller.close_job_event_channel)
        controller._mouse_mode = "console"
        session, port = Mock(), Mock()
        data = b"\x1b[<0;4;5M\x1b[<32;2;3M\x1b[<64;2;3M\x1b[<0;2;3m\x1b[O\x1b[I"
        with patch("os.read", side_effect=[bytes([b]) for b in data] + [b""]):
            controller._forward_console_input(0, session, port)
        port.copy_to_clipboard.assert_not_called()
        session.scroll.assert_called_once_with(-3)
        port.terminals.mouse_selection.assert_called_with(port, session, 1, 2, begin=False, released=True)
        self.assertEqual([c.args[0] for c in session.send.call_args_list], [b"\x1b[O", b"\x1b[I"])
        controller._mouse_mode = ""

    def test_split_sgr_reports_never_enter_session(self) -> None:
        controller = terminal_port_controller()
        self.addCleanup(controller.close_job_event_channel)
        controller._mouse_mode = "console"
        session = Mock()
        for data in (b"\x1b", b"[", b"<6", b"5;9;1", b"7M"):
            with patch("os.read", side_effect=[bytes([b]) for b in data] + [b""]):
                controller._forward_console_input(0, session, Mock())
        session.scroll.assert_called_once_with(3)
        session.send.assert_not_called()
        controller._mouse_mode = ""

    def test_standalone_escape_is_forwarded_after_disambiguation(self) -> None:
        controller = terminal_port_controller()
        self.addCleanup(controller.close_job_event_channel)
        controller._mouse_mode = "console"
        session, port = Mock(), Mock()
        port.screen.getmaxyx.return_value = (24, 80)
        with (
            patch("os.read", side_effect=[b"\x1b", b""]),
            patch("time.monotonic", return_value=1.0),
        ):
            controller._forward_console_input(0, session, port)
        session.send.assert_not_called()
        with (
            patch("os.get_terminal_size", return_value=os.terminal_size((80, 24))),
            patch.object(controller, "_sync_console_modes"),
            patch("select.select", return_value=([], [], [])),
            patch("time.monotonic", return_value=1.2),
        ):
            controller._wait_for_console_input(port, 0, session, None)
        session.send.assert_called_once_with(b"\x1b")
        controller._mouse_mode = ""

    def test_copy_waits_for_complete_release_in_direct_input(self) -> None:
        controller = terminal_port_controller()
        self.addCleanup(controller.close_job_event_channel)
        controller._mouse_mode = "console"
        session, port = Mock(), Mock()
        port.screen.getmaxyx.return_value = (24, 80)
        channel = Mock()
        channel.fileno.return_value = 7
        controller._copy_socket = channel
        chunks = [b"\x1b[<0;4;", b"5m"]
        with (
            patch("os.get_terminal_size", return_value=os.terminal_size((80, 24))),
            patch.object(controller, "_sync_console_modes"),
            patch.object(controller, "_copy_request") as copy,
            patch("select.select", side_effect=[([0, 7], [], []), ([0], [], []), ([7], [], [])]) as poll,
        ):
            for chunk in chunks:
                with patch("os.read", side_effect=[bytes([b]) for b in chunk] + [b""]):
                    controller._wait_for_console_input(port, 0, session, None)
                copy.assert_not_called()
            self.assertNotIn(7, poll.call_args.args[0])
            port.terminals.mouse_selection.assert_called_once_with(port, session, 3, 4, begin=False, released=True)
            controller._wait_for_console_input(port, 0, session, None)
            copy.assert_called_once_with(port)
            session.send.assert_not_called()
        controller._copy_socket = None
        controller._mouse_mode = ""

    def test_incomplete_prefix_cannot_block_copy(self) -> None:
        for prefix in (b"\x1b[", b"\x1b[<0;4;"):
            with self.subTest(prefix=prefix):
                controller = terminal_port_controller()
                self.addCleanup(controller.close_job_event_channel)
                controller._mouse_mode = "console"
                session, port = Mock(), Mock()
                port.screen.getmaxyx.return_value = (24, 80)
                channel = Mock()
                channel.fileno.return_value = 7
                controller._copy_socket = channel
                with (
                    patch("os.get_terminal_size", return_value=os.terminal_size((80, 24))),
                    patch.object(controller, "_sync_console_modes"),
                    patch.object(controller, "_copy_request") as copy,
                    patch("select.select", side_effect=[([], [], []), ([7], [], [])]) as poll,
                    patch("time.monotonic", side_effect=[1.0, 1.0, 1.2]),
                    patch("os.read", side_effect=[bytes([b]) for b in prefix] + [b""]),
                ):
                    controller._forward_console_input(0, session, port)
                    controller._wait_for_console_input(port, 0, session, None)
                    self.assertAlmostEqual(poll.call_args.args[3], 0.15)
                    copy.assert_not_called()
                    controller._wait_for_console_input(port, 0, session, None)
                    copy.assert_called_once_with(port)
                if prefix == b"\x1b[":
                    session.send.assert_called_once_with(prefix)
                else:
                    session.send.assert_not_called()
                controller._copy_socket = None
                controller._mouse_mode = ""

    def test_controls_release_precedes_simultaneous_copy(self) -> None:
        controller = terminal_port_controller()
        self.addCleanup(controller.close_job_event_channel)
        controller._mouse_mode = "controls"
        controller._input_fd = 0
        channel = Mock()
        channel.fileno.return_value = 7
        controller._copy_socket = channel
        port = Mock()
        port.terminals.typing_session = None
        with (
            patch.object(controller, "read_key", side_effect=[-1, curses.KEY_MOUSE, -1]),
            patch.object(controller, "_copy_request") as copy,
            patch("select.select", side_effect=[([0, 7], [], []), ([7], [], [])]),
        ):
            self.assertEqual(controller.wait_for_key_or_job_event(port, None), curses.KEY_MOUSE)
            copy.assert_not_called()
            self.assertEqual(controller.wait_for_key_or_job_event(port, None), -1)
            copy.assert_called_once_with(port)
        controller._copy_socket = None
        controller._mouse_mode = ""

    def test_pasted_mouse_reports_are_literal(self) -> None:
        controller = terminal_port_controller()
        self.addCleanup(controller.close_job_event_channel)
        controller._console_modes = frozenset({2004}), False
        controller._mouse_mode = "console"
        session, port = Mock(), Mock()
        data = b"\x1b[200~\x1b[<64;2;3M\x1b[9003~\x1b[201~"
        with patch("os.read", side_effect=[bytes([b]) for b in data] + [b""]):
            controller._forward_console_input(0, session, port)
        session.send.assert_called_once_with(data)
        port.copy_to_clipboard.assert_not_called()
        controller._mouse_mode = ""

    def test_standalone_console_can_opt_out_of_mouse_reporting(self) -> None:
        controller = terminal_port_controller()
        self.addCleanup(controller.close_job_event_channel)
        with patch.dict(os.environ, {"MOULIN_CONSOLE_MOUSE": "0"}, clear=True), patch("sys.stdout") as output:
            controller._set_mouse_mode("console")
            output.write.assert_not_called()
            self.assertEqual(controller._mouse_mode, "")

    def test_standalone_console_scrolls_without_workspace_or_copy_channel(self) -> None:
        controller = terminal_port_controller()
        self.addCleanup(controller.close_job_event_channel)
        session, port = Mock(), Mock()
        with (
            patch.dict(os.environ, {}, clear=True),
            patch("sys.stdout") as output,
            patch("curses.mousemask") as mask,
        ):
            controller._set_mouse_mode("console")
            output.write.assert_called_once_with("\x1b[?1006;1002h")
            self.assertIsNone(controller._copy_socket)
            data = b"\x1b[<0;4;5M\x1b[<64;2;3M\x1b[<0;2;3m\x1b[<65;2;3M"
            with patch("os.read", side_effect=[bytes([b]) for b in data] + [b""]):
                controller._forward_console_input(0, session, port)
            self.assertEqual(session.scroll.call_args_list, [call(-3), call(3)])
            session.send.assert_not_called()
            self.assertEqual(port.terminals.mouse_selection.call_count, 2)
            controller._set_mouse_mode("controls")
            self.assertTrue(mask.call_args.args[0] & curses.BUTTON1_PRESSED)
            self.assertTrue(mask.call_args.args[0] & curses.BUTTON4_PRESSED)
            controller._set_mouse_mode("")
            self.assertEqual(output.write.call_args.args[0], "\x1b[?1002;1006l")

    def test_mouse_reports_survive_copy_channel_failure(self) -> None:
        controller = terminal_port_controller()
        self.addCleanup(controller.close_job_event_channel)
        with (
            patch.dict(os.environ, {"AGENT_WORKSPACE_COPY": "123:" + "a" * 32}, clear=True),
            patch("socket.socket", side_effect=OSError("unavailable")),
            patch("sys.stdout") as output,
        ):
            controller._set_mouse_mode("console")
            self.assertIsNone(controller._copy_socket)
            self.assertEqual(output.write.call_args.args[0], "\x1b[?1006;1002h")
            controller._set_mouse_mode("")

    @unittest.skipUnless(hasattr(socket, "SO_PASSCRED"), "Linux credentials required")
    def test_copy_channel_checks_sender_selection_and_lifetime(self) -> None:
        controller = terminal_port_controller()
        self.addCleanup(controller.close_job_event_channel)
        token = secrets.token_hex(16)
        address = "\0workspace-copy-" + token
        port = Mock()
        controller._input_fd = 0
        session = port.terminals.active.session
        session.selection_text.return_value = "first\nsecond"
        with (
            patch.dict(os.environ, {"AGENT_WORKSPACE_COPY": f"{os.getpid()}:{token}"}),
            patch("sys.stdout") as output,
            patch("curses.mousemask") as mask,
            patch("os.tcgetpgrp", return_value=os.getpgrp()),
            socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sender,
        ):
            controller._set_mouse_mode("console")
            sender.sendto(b"copy", address)
            controller._copy_request(port)
            session.selection_text.assert_called_once_with(explicit_only=True)
            port.copy_to_clipboard.assert_called_once_with("first\nsecond")
            port.copy_to_clipboard.reset_mock()
            controller._set_mouse_mode("controls")
            self.assertTrue(mask.call_args.args[0] & curses.BUTTON4_PRESSED)
            self.assertTrue(mask.call_args.args[0] & curses.BUTTON1_PRESSED)
            session.selection_text.return_value = ""
            sender.sendto(b"copy", address)
            controller._copy_request(port)
            session.selection_text.return_value = "ignore"
            sender.sendto(b"copy!", address)
            controller._copy_request(port)
            controller._workspace_pid += 1
            sender.sendto(b"copy", address)
            controller._copy_request(port)
            port.copy_to_clipboard.assert_not_called()
            session.send.assert_not_called()
            controller._set_mouse_mode("")
            with self.assertRaises(OSError):
                sender.sendto(b"copy", address)
            writes = [c.args[0] for c in output.write.call_args_list]
            self.assertEqual(writes, ["\x1b[?1006;1002h", "\x1b[?1006;1002h", "\x1b[?1002;1006l"])

    def test_terminal_stream_tracks_input_modes_across_chunks(self) -> None:
        screen = _TerminalScreen(20, 3, lambda _data: None)
        stream = _TerminalStream(screen)
        stream.feed(b"\x1b[?1;20")
        stream.feed(b"04h\x1b=")

        self.assertEqual(screen.input_modes, {1, 2004})
        self.assertTrue(screen.keypad_application)
        stream.feed(b"\x1b[?1;2004l\x1b>")
        self.assertEqual(screen.input_modes, set())
        self.assertFalse(screen.keypad_application)

    def test_forward_preserves_paste_and_leaves_keys_after_controls_for_curses(self) -> None:
        controller = terminal_port_controller()
        self.addCleanup(controller.close_job_event_channel)
        session = Mock()
        read_fd, write_fd = os.pipe()
        self.addCleanup(os.close, read_fd)
        self.addCleanup(os.close, write_fd)
        os.set_blocking(read_fd, False)
        controller._console_modes = frozenset({2004}), False
        # A paste boundary can span several reads from the outer terminal.
        first = b"\r\n\x1b[20"
        second = b"0~\xc3\xa9\x1a\x1b[201~"
        os.write(write_fd, first)
        # A tty in raw mode with VMIN=0 returns empty bytes when the queue drains.
        read = os.read

        def read_available(fd: int, size: int) -> bytes:
            try:
                return read(fd, size)
            except BlockingIOError:
                return b""

        with patch("components.ui.src.terminal_port.os.read", side_effect=read_available):
            self.assertEqual(controller._forward_console_input(read_fd, session), -1)
            os.write(write_fd, second + b"\x1a\r")
            self.assertEqual(controller._forward_console_input(read_fd, session), 0x1A)
        self.assertEqual([call.args[0] for call in session.send.call_args_list], [first, second])
        self.assertEqual(os.read(read_fd, 1), b"\r")
