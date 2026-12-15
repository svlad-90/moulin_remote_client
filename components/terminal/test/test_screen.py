import unittest

import pyte  # type: ignore[import-untyped]

from components.terminal.src.session import _Screen, _TerminalScreen


class TerminalScreenTests(unittest.TestCase):
    def test_copy_selection_spans_colored_history_and_live_output(self) -> None:
        screen = _Screen(10, 2, lambda _data: None, history=3)
        stream = pyte.ByteStream(screen)
        stream.feed(b"\x1b[31mfirst\x1b[0m\r\nsecond\r\nthird")
        screen.select(-1, extend=True)
        screen.select(-1, extend=True)
        self.assertEqual(screen.selection_text(), "first\nsecond\nthird")
        rows, _ = screen.view()
        self.assertEqual(rows[0][0].fg, "red")
        self.assertTrue(rows[0][0].reverse)
        stream.feed(b"\r\nfourth")
        self.assertEqual(screen.selection_text(), "first\nsecond\nthird")
        screen.clear_selection()
        self.assertEqual(screen.selection_text(), "first")

    def test_scrollback_stays_at_the_selected_row_as_output_arrives(self) -> None:
        screen = _Screen(10, 2, lambda _data: None, history=3)
        stream = pyte.ByteStream(screen)
        stream.feed(b"one\r\ntwo\r\nthree\r\nfour")
        screen.scroll(-1)

        def shown_rows() -> list[str]:
            rows, cursor = screen.view()
            self.assertIsNone(cursor)
            return ["".join(cell.data for cell in row).rstrip() for row in rows]

        self.assertEqual(shown_rows(), ["two", "three"])
        stream.feed(b"\r\nfive\r\nsix")
        self.assertEqual(shown_rows(), ["two", "three"])
        stream.feed(b"\r\nseven")
        self.assertEqual(shown_rows(), ["three", "four"])
        screen.scroll(None)
        rows, cursor = screen.view()
        self.assertEqual("".join(cell.data for cell in rows[-1]).strip(), "seven")
        self.assertIsNotNone(cursor)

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
