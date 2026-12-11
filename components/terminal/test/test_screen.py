import unittest

import pyte  # type: ignore[import-untyped]

from components.terminal.src.session import _TerminalScreen


class TerminalScreenTests(unittest.TestCase):
    def test_switch_restores_normal_output_and_cursor(self) -> None:
        for mode in (47, 1047, 1049):
            with self.subTest(mode=mode):
                screen = _TerminalScreen(20, 3, lambda _data: None)
                stream = pyte.ByteStream(screen)
                stream.feed(b"shell> ")
                stream.feed(f"\x1b[?{mode}h".encode())
                stream.feed(b"fullscreen")
                self.assertEqual(screen.active.display[0].rstrip(), "fullscreen")

                screen.resize(25, 4)
                stream.feed(f"\x1b[?{mode}l".encode() + b"echo")

                self.assertEqual(screen.active.display[0].rstrip(), "shell> echo")
                self.assertEqual((screen.active.columns, screen.active.lines), (25, 4))

    def test_1049_clears_the_alternate_screen_on_each_entry(self) -> None:
        screen = _TerminalScreen(20, 3, lambda _data: None)
        stream = pyte.ByteStream(screen)

        stream.feed(b"\x1b[?1049hfirst\x1b[?1049l\x1b[?1049h")

        self.assertEqual(screen.active.display, [" " * 20] * 3)
