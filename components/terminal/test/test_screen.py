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
        self.assertEqual(screen.selection_text(explicit_only=True), "first")
        screen.scroll(None)
        self.assertEqual(screen.selection_text(), "fourth")
        self.assertEqual(screen.selection_text(explicit_only=True), "")

    def test_keyboard_extension_replaces_mouse_range(self) -> None:
        screen = _Screen(10, 4, lambda _data: None, history=3)
        pyte.ByteStream(screen).feed(b"first\r\nsecond\r\nthird\r\nfourth")
        screen.mouse_select(0, 1, begin=True, released=False)
        screen.mouse_select(0, 3, begin=False, released=True)
        self.assertEqual(screen.selection_text(), "irs")
        screen.select(-1, extend=True)
        self.assertEqual(screen.selection_text(), "third\nfourth")
        self.assertEqual([row[1].reverse for row in screen.view()[0]], [False, False, True, True])

    def test_mouse_copy_keeps_selected_spaces(self) -> None:
        screen = _Screen(10, 2, lambda _data: None, history=3)
        pyte.ByteStream(screen).feed(b"a   b")
        screen.mouse_select(0, 1, begin=True, released=False)
        screen.mouse_select(0, 3, begin=False, released=True)
        self.assertEqual(screen.selection_text(explicit_only=True), "   ")

    def test_drag_extends_across_viewports_and_release_preserves_text(self) -> None:
        screen = _Screen(10, 2, lambda _data: None, history=8)
        stream = pyte.ByteStream(screen)
        stream.feed(b"first\r\nsecond\r\nthird\r\nfourth\r\nfifth")
        screen.mouse_select(1, 2, begin=True, released=False)
        screen.mouse_select(0, 1, begin=False, released=False)
        screen.scroll(-3)
        expected = "irst\nsecond\nthird\nfourth\nfif"
        self.assertEqual(screen.selection_text(), expected)
        screen.mouse_select(0, 1, begin=False, released=True)
        self.assertTrue(screen.view()[0][0][1].reverse)
        self.assertFalse(screen.view()[0][0][0].reverse)
        screen.scroll(3)
        self.assertEqual(screen.selection_text(), expected)
        self.assertTrue(screen.view()[0][1][2].reverse)
        self.assertFalse(screen.view()[0][1][3].reverse)
        stream.feed(b"\r\nsixth")
        self.assertEqual(screen.selection_text(), expected)
        screen.mouse_select(0, 2, begin=True, released=False)
        screen.mouse_select(0, 2, begin=False, released=True)
        self.assertEqual(screen.selection_text(), "")

    def test_wheel_extends_from_press_and_clamps_at_history_edges(self) -> None:
        screen = _Screen(10, 2, lambda _data: None, history=2)
        stream = pyte.ByteStream(screen)
        stream.feed(b"0abc\r\n1abc\r\n2abc\r\n3abc")
        screen.mouse_select(0, 0, begin=True, released=False)
        screen.scroll(-3)
        screen.scroll(-3)
        self.assertEqual(screen.selection_text(), "0abc\n1abc\n2")
        screen.mouse_select(0, 0, begin=False, released=True)
        screen.scroll(3)
        self.assertEqual(screen.selection_text(), "0abc\n1abc\n2")
        stream.feed(b"\r\n4abc")
        self.assertEqual(screen.selection_text(), "1abc\n2")
        stream.feed(b"\r\n5abc\r\n6abc")
        self.assertEqual(screen.selection_text(), "")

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
