"""One interactive process, its pseudo-terminal and its screen history."""

from __future__ import annotations

import curses
import errno
import fcntl
import os
import pty
import select
import signal
import struct
import subprocess
import sys
import termios
import threading
from collections.abc import Callable, Sequence

import pyte  # type: ignore[import-untyped]
from pyte.screens import Char  # type: ignore[import-untyped]

# pyte shifts DEC private mode numbers by five bits.
_APPLICATION_CURSOR_KEYS = 1 << 5

_CURSOR_KEYS = {
    curses.KEY_UP: b"A", curses.KEY_DOWN: b"B",
    curses.KEY_RIGHT: b"C", curses.KEY_LEFT: b"D",
    curses.KEY_HOME: b"H", curses.KEY_END: b"F",
}
_KEY_BYTES = {
    curses.KEY_BACKSPACE: b"\x7f", curses.KEY_DC: b"\x1b[3~",
    curses.KEY_PPAGE: b"\x1b[5~", curses.KEY_NPAGE: b"\x1b[6~",
    curses.KEY_ENTER: b"\r", curses.KEY_IC: b"\x1b[2~",
    curses.KEY_F1: b"\x1bOP", curses.KEY_F2: b"\x1bOQ", curses.KEY_F3: b"\x1bOR",
    curses.KEY_F4: b"\x1bOS", curses.KEY_F5: b"\x1b[15~", curses.KEY_F9: b"\x1b[20~",
    curses.KEY_F6: b"\x1b[17~", curses.KEY_F7: b"\x1b[18~", curses.KEY_F8: b"\x1b[19~",
    curses.KEY_F10: b"\x1b[21~", curses.KEY_F11: b"\x1b[23~", curses.KEY_F12: b"\x1b[24~",
}


class _Screen(pyte.HistoryScreen):
    def __init__(self, columns: int, rows: int, reply: Callable[[bytes], None], history: int) -> None:
        super().__init__(columns, rows, history=history)
        self.reply = reply

    def write_process_input(self, data: str) -> None:
        self.reply(data.encode())


class _TerminalScreen:
    """Route parsed terminal events to the normal or alternate screen."""

    def __init__(self, columns: int, rows: int, reply: Callable[[bytes], None]) -> None:
        self._normal = _Screen(columns, rows, reply, history=1000)
        self._alternate: _Screen | None = None
        self.active = self._normal

    def __getattr__(self, name: str) -> Callable[..., None]:
        if name not in pyte.Stream.events:
            raise AttributeError(name)

        # pyte binds its event handlers once, so resolve the screen on each event.
        def dispatch(*args: object, **kwargs: object) -> None:
            getattr(self.active, name)(*args, **kwargs)

        return dispatch

    def resize(self, columns: int, rows: int) -> None:
        self._normal.resize(lines=rows, columns=columns)
        if self._alternate is not None:
            self._alternate.resize(lines=rows, columns=columns)

    def reset(self) -> None:
        self.active = self._normal
        self._alternate = None
        self.active.reset()

    def set_mode(self, *modes: int, private: bool = False) -> None:
        for mode in modes:
            if private and mode in (47, 1047, 1049):
                if self.active is self._normal:
                    if self._alternate is None or mode == 1049:
                        self._alternate = _Screen(
                            self._normal.columns, self._normal.lines, self._normal.reply, history=0,
                        )
                    self._alternate.mode = self._normal.mode.copy()
                    self.active = self._alternate
            elif private and mode == 1048:
                self.active.save_cursor()
            else:
                self.active.set_mode(mode, private=private)

    def reset_mode(self, *modes: int, private: bool = False) -> None:
        for mode in modes:
            if private and mode in (47, 1047, 1049):
                self.active = self._normal
                if mode != 47:
                    self._alternate = None
            elif private and mode == 1048:
                self.active.restore_cursor()
            else:
                self.active.reset_mode(mode, private=private)


class TerminalSession:
    """Keep reading the PTY even when its terminal tab is hidden."""

    def __init__(self, argv: Sequence[str], columns: int, rows: int) -> None:
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._master, slave = pty.openpty()
        try:
            self._display = _TerminalScreen(columns, rows, self.send)
            self._stream = pyte.ByteStream(self._display)
            self._set_size(slave, columns, rows)
            os.set_blocking(self._master, False)
            # Popen establishes the session. Its child acquires the controlling
            # terminal before replacing itself with the requested command.
            acquire_tty = "import fcntl, os, sys, termios; "
            acquire_tty += "fcntl.ioctl(0, termios.TIOCSCTTY, 0); os.execvp(sys.argv[1], sys.argv[1:])"
            self._process = subprocess.Popen(
                [sys.executable, "-c", acquire_tty, *argv],
                stdin=slave, stdout=slave, stderr=slave, start_new_session=True,
                env=dict(os.environ, TERM="xterm-256color"),
            )
        except BaseException:
            os.close(self._master)
            raise
        finally:
            os.close(slave)
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    @staticmethod
    def _set_size(fd: int, columns: int, rows: int) -> None:
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, columns, 0, 0))

    def _read(self) -> None:
        fd = self._master
        try:
            while not self._stop.is_set():
                ready, _, _ = select.select([fd], [], [], 0.1)
                if not ready:
                    continue
                try:
                    data = os.read(fd, 16384)
                except BlockingIOError:
                    continue
                except OSError as error:
                    if error.errno != errno.EIO:
                        raise
                    break
                if not data:
                    break
                with self._lock:
                    self._stream.feed(data)
        finally:
            with self._lock:
                os.close(fd)
                self._master = -1

    def send(self, data: bytes) -> None:
        with self._lock:
            if self._master >= 0:
                try:
                    os.write(self._master, data)
                except OSError:
                    pass

    def send_key(self, key: int | str) -> None:
        """Send a TUI key using this session's terminal mode."""
        with self._lock:
            if isinstance(key, str):
                data = key.encode()
            elif key in _CURSOR_KEYS:
                prefix = b"\x1bO" if _APPLICATION_CURSOR_KEYS in self._display.active.mode else b"\x1b["
                data = prefix + _CURSOR_KEYS[key]
            elif 0 <= key < 256:
                data = chr(key).encode()
            else:
                data = _KEY_BYTES.get(key, b"")
            if data:
                self.send(data)

    @property
    def exit_code(self) -> int | None:
        return self._process.poll()

    def resize(self, columns: int, rows: int) -> None:
        with self._lock:
            screen = self._display.active
            if (columns, rows) == (screen.columns, screen.lines):
                return
            self._display.resize(columns, rows)
            if self._master >= 0:
                self._set_size(self._master, columns, rows)

    def page(self, direction: int) -> None:
        with self._lock:
            if direction < 0:
                self._display.active.prev_page()
            else:
                self._display.active.next_page()

    def snapshot(self) -> tuple[list[str], tuple[int, int] | None]:
        with self._lock:
            screen = self._display.active
            cursor = screen.cursor
            position = None if cursor.hidden else (cursor.y, cursor.x)
            return screen.display, position

    def styled_snapshot(self) -> tuple[list[list[Char]], tuple[int, int] | None]:
        with self._lock:
            screen = self._display.active
            rows = [[screen.buffer[y][x] for x in range(screen.columns)] for y in range(screen.lines)]
            cursor = screen.cursor
            return rows, None if cursor.hidden else (cursor.y, cursor.x)

    def close(self) -> None:
        if self.exit_code is None:
            try:
                os.killpg(self._process.pid, signal.SIGHUP)
            except ProcessLookupError:
                pass
            try:
                self._process.wait(timeout=0.25)
            except subprocess.TimeoutExpired:
                try:
                    self._process.kill()
                except ProcessLookupError:
                    pass
                self._process.wait()
        self._stop.set()
        self._reader.join(timeout=0.25)
