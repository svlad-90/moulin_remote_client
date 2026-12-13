import os
import unittest
from unittest.mock import Mock, patch

from components.terminal.src.session import _TerminalScreen, _TerminalStream
from components.ui.api.terminal_port import terminal_port_controller


class RawInputTests(unittest.TestCase):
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
