"""Translate the terminal emulator's ANSI styles into curses attributes."""

from __future__ import annotations

import curses
from functools import lru_cache

from pyte.graphics import FG_BG_256  # type: ignore[import-untyped]
from pyte.screens import Char  # type: ignore[import-untyped]

_ANSI_NAMES = ("black", "red", "green", "brown", "blue", "magenta", "cyan", "white")
_NAMES = {name: index for index, name in enumerate(_ANSI_NAMES)}
_NAMES.update({f"bright{name}": index + 8 for index, name in enumerate(_ANSI_NAMES)})
_NAMES["bfightmagenta"] = 13  # pyte 0.8.2's spelling for bright magenta backgrounds.
_FIRST_PAIR = 16  # Moulin's own UI uses pairs 1–10.


def _rgb(value: str) -> tuple[int, int, int]:
    return int(value[:2], 16), int(value[2:4], 16), int(value[4:6], 16)


_PALETTE = tuple(map(_rgb, FG_BG_256))


@lru_cache(maxsize=1024)
def _color(value: str, colors: int) -> int:
    if value == "default":
        return -1
    if value in _NAMES:
        return _NAMES[value] if colors >= 16 else _NAMES[value] % 8
    try:
        red, green, blue = _rgb(value)
    except ValueError:
        return -1
    return min(
        range(min(colors, len(_PALETTE))),
        key=lambda index: (
            (red - _PALETTE[index][0]) ** 2
            + (green - _PALETTE[index][1]) ** 2
            + (blue - _PALETTE[index][2]) ** 2
        ),
    )


class TerminalColors:
    """Allocate stable pairs without changing the colors of already drawn cells."""

    def __init__(self) -> None:
        self._pairs: dict[tuple[int, int], int] = {}

    def attr(self, cell: Char) -> int:
        attr = 0
        if cell.bold:
            attr |= curses.A_BOLD
        if cell.italics:
            attr |= getattr(curses, "A_ITALIC", 0)
        if cell.underscore:
            attr |= curses.A_UNDERLINE
        if cell.reverse:
            attr |= curses.A_REVERSE
        if cell.blink:
            attr |= curses.A_BLINK
        colors = getattr(curses, "COLORS", 0)
        if colors < 8 or (cell.fg, cell.bg) == ("default", "default"):
            return attr
        fg, bg = _color(cell.fg, colors), _color(cell.bg, colors)
        if colors < 16 and _NAMES.get(cell.fg, 0) >= 8:
            attr |= curses.A_BOLD
        pair = self._pairs.get((fg, bg))
        if pair is None:
            pair = _FIRST_PAIR + len(self._pairs)
            if pair >= min(getattr(curses, "COLOR_PAIRS", 0), 256):
                return attr
            try:
                curses.init_pair(pair, fg, bg)
            except curses.error:
                return attr
            self._pairs[fg, bg] = pair
        return attr | curses.color_pair(pair)
