"""Curses terminal port controller."""

from __future__ import annotations

import base64
import curses
import os
import re
import select
import shutil
import socket
import struct
import subprocess
import sys
import termios
import time
from contextlib import suppress
from typing import Any

from components.jobs.api import jobs as job_api
from components.terminal.api.session import TerminalSession
from components.terminal_multiplexer.api.controller import CONTROLS_KEY
from components.ui.api import input as ui_input
from components.ui.api import layout as ui_layout
from components.ui.api import text as ui_text


class TerminalPortController:
    """Provide the curses-backed UI port used by higher-level controllers."""

    def __init__(self) -> None:
        self._event_read_fd, self._event_write_fd = os.pipe()
        os.set_blocking(self._event_read_fd, False)
        os.set_blocking(self._event_write_fd, False)
        try:
            self._input_fd: int | None = sys.stdin.fileno()
        except (AttributeError, OSError, ValueError):
            self._input_fd = None
        self._saved_input_termios: list[Any] | None = None
        self._menu_input_termios: list[Any] | None = None
        self._console_modes: tuple[frozenset[int], bool] | None = None
        self._log_mouse_mask: int | None = None
        self._mouse_mode = ""
        self._input_prefix = bytearray()
        self._prefix_deadline = 0.0
        self._copy_socket: socket.socket | None = None
        self._workspace_pid = 0
        self._paste_tail = bytearray()
        self._in_paste = False

    def configure_input_keys(self) -> None:
        """Keep terminal signal and flow-control keys available as input."""
        if self._input_fd is None or self._saved_input_termios is not None:
            return
        try:
            current = termios.tcgetattr(self._input_fd)
            updated = current.copy()
            updated[0] &= ~termios.IXON
            updated[6] = current[6].copy()
            disabled = bytes([os.fpathconf(self._input_fd, "PC_VDISABLE")])
            for control in (termios.VINTR, termios.VQUIT, termios.VSUSP):
                updated[6][control] = disabled
            if updated != current:
                termios.tcsetattr(self._input_fd, termios.TCSANOW, updated)
        except (OSError, TypeError, ValueError, termios.error):
            return
        self._saved_input_termios = current

    def restore_input_keys(self) -> None:
        """Restore terminal input settings after the curses session."""
        self._restore_menu_input()
        self._set_mouse_mode("")
        if self._input_fd is None or self._saved_input_termios is None:
            return
        saved = self._saved_input_termios
        self._saved_input_termios = None
        try:
            termios.tcsetattr(self._input_fd, termios.TCSANOW, saved)
        except (OSError, TypeError, ValueError, termios.error):
            pass

    def setup_colors(self) -> None:
        if not curses.has_colors():
            return
        curses.start_color()
        curses.use_default_colors()
        curses.init_pair(1, curses.COLOR_BLACK, curses.COLOR_CYAN)
        curses.init_pair(2, curses.COLOR_CYAN, -1)
        curses.init_pair(3, curses.COLOR_YELLOW, -1)
        curses.init_pair(4, curses.COLOR_GREEN, -1)
        curses.init_pair(5, curses.COLOR_RED, -1)
        curses.init_pair(6, curses.COLOR_WHITE, curses.COLOR_BLUE)
        curses.init_pair(7, curses.COLOR_GREEN, -1)
        curses.init_pair(8, curses.COLOR_BLACK, curses.COLOR_GREEN)
        curses.init_pair(9, curses.COLOR_BLACK, curses.COLOR_YELLOW)
        curses.init_pair(10, curses.COLOR_MAGENTA, -1)

    def configure_escape_delay(self) -> None:
        try:
            curses.set_escdelay(100)
        except (AttributeError, curses.error):
            pass

    def configure_mouse(self) -> None:
        try:
            if os.environ.get("MOULIN_TUI_MOUSE", "").lower() in {"1", "true", "yes", "on"}:
                curses.mousemask(curses.ALL_MOUSE_EVENTS | curses.REPORT_MOUSE_POSITION)
            else:
                curses.mousemask(0)
        except (AttributeError, curses.error):
            pass

    def set_cursor(self, visible: bool) -> None:
        try:
            curses.curs_set(1 if visible else 0)
        except curses.error:
            pass

    def read_key(self, port: Any) -> int:
        try:
            ch = port.screen.get_wch()
        except curses.error:
            return -1
        except AttributeError:
            return port.screen.getch()
        if isinstance(ch, str):
            if not ch:
                return -1
            return ui_input.encode_text_key(ch)
        return int(ch)

    def unread_key(self, ch: int) -> None:
        if ch < 0:
            return
        try:
            text = ui_input.decode_text_key(ch)
            if text:
                curses.unget_wch(text)
            else:
                curses.ungetch(ch)
        except (curses.error, ValueError, OverflowError):
            pass

    def notify_job_state_changed(self) -> None:
        """Wake a UI wait after a background job changes state."""
        try:
            os.write(self._event_write_fd, b"\0")
        except (BlockingIOError, OSError):
            pass

    def wait_for_key_or_job_event(self, port: Any, timeout: float | None) -> int:
        """Wait for terminal input or a background-job notification."""
        terminals = getattr(port, "terminals", None)
        session = terminals.typing_session if terminals is not None else None
        if session is not None and self._input_fd is not None and self._enable_console_input(self._input_fd):
            return self._wait_for_console_input(port, self._input_fd, session, timeout)
        self._restore_menu_input()
        mode = "controls" if terminals is not None and terminals.expanded else ""
        if not mode and getattr(port, "logs_expanded", False):
            mode = "logs"
        self._set_mouse_mode(mode)
        port.screen.timeout(0)
        ch = self.read_key(port)
        if ch != -1:
            if ch != curses.KEY_MOUSE and self._copy_socket is not None:
                self._copy_request(port)
            return ch

        readers = [self._event_read_fd]
        if self._input_fd is not None:
            readers.append(self._input_fd)
        if self._copy_socket is not None:
            readers.append(self._copy_socket.fileno())
        try:
            ready, _, _ = select.select(readers, [], [], timeout)
        except InterruptedError:
            return -1

        if self._event_read_fd in ready:
            self._drain_job_events()
            return job_api.JOB_STATE_WAKE_KEY
        # curses queues mouse input until the caller handles KEY_MOUSE.
        # Let the release update the selection before consuming Copy.
        if self._input_fd is not None and self._input_fd in ready:
            port.screen.timeout(-1)
            ch = self.read_key(port)
            if ch != -1 and ch == curses.KEY_MOUSE:
                return ch
        if self._copy_socket is not None and self._copy_socket.fileno() in ready:
            self._copy_request(port)
        if ch != -1:
            return ch
        return -1

    def _enable_console_input(self, fd: int) -> bool:
        if self._menu_input_termios is not None:
            return True
        try:
            current = termios.tcgetattr(fd)
            settings = current.copy()
            settings[0] &= ~(
                termios.IGNBRK | termios.BRKINT | termios.PARMRK | termios.ISTRIP
                | termios.INLCR | termios.IGNCR | termios.ICRNL | termios.IXON | termios.IXOFF
            )
            settings[3] &= ~(termios.ECHO | termios.ICANON | termios.IEXTEN | termios.ISIG)
            settings[6] = current[6].copy()
            settings[6][termios.VMIN] = 0
            settings[6][termios.VTIME] = 0
            termios.tcsetattr(fd, termios.TCSANOW, settings)
        except termios.error:
            return False
        self._menu_input_termios = current
        return True

    def _restore_menu_input(self) -> None:
        if self._input_fd is None or self._menu_input_termios is None:
            return
        saved = self._menu_input_termios
        self._menu_input_termios = None
        self._input_prefix.clear()
        self._paste_tail.clear()
        self._in_paste = False
        try:
            termios.tcsetattr(self._input_fd, termios.TCSANOW, saved)
            if self._console_modes is not None:
                # Restore the modes curses uses to read its own navigation keys.
                keypad = curses.tigetstr("smkx") or b""
                sys.stdout.write("\x1b[?1004;2004l" + keypad.decode("ascii"))
                sys.stdout.flush()
        except (OSError, termios.error, curses.error):
            pass
        self._console_modes = None

    def _set_mouse_mode(self, mode: str) -> None:
        """Receive standard SGR button and wheel reports in console tabs and expanded logs."""
        if self._mouse_mode == mode:
            return
        if not mode and self._copy_socket is not None:
            self._copy_socket.close()
            self._copy_socket = None
        if mode and not self._mouse_mode:
            # Older Workspace shells only advertise wheel support. VTE can
            # deliver SGR reports even when the Copy endpoint is unavailable.
            workspace = os.environ.get("AGENT_WORKSPACE_COPY") or os.environ.get("AGENT_WORKSPACE_MOULIN_WHEEL")
            if os.environ.get("MOULIN_CONSOLE_MOUSE", "1" if workspace else "0") != "1":
                return
            self._open_copy_channel()
        if self._mouse_mode == "logs" and self._log_mouse_mask is not None:
            with suppress(curses.error):
                curses.mousemask(self._log_mouse_mask)
                curses.mouseinterval(166)
            self._log_mouse_mask = None
        if mode == "logs":
            with suppress(curses.error):
                _, self._log_mouse_mask = curses.mousemask(curses.ALL_MOUSE_EVENTS | curses.REPORT_MOUSE_POSITION)
                curses.mouseinterval(0)
        if mode == "controls":
            with suppress(curses.error):
                curses.mousemask(curses.BUTTON1_PRESSED | curses.BUTTON1_RELEASED | curses.REPORT_MOUSE_POSITION
                                 | getattr(curses, "BUTTON4_PRESSED", 0) | getattr(curses, "BUTTON5_PRESSED", 0))
        sys.stdout.write("\x1b[?1006;1002h" if mode else "\x1b[?1002;1006l")
        sys.stdout.flush()
        self._mouse_mode = mode

    def _open_copy_channel(self) -> None:
        # Bind only for the lifetime of the expanded console. script(1) may
        # place us on a different PTY from the shell which launched us.
        address = os.environ.get("AGENT_WORKSPACE_COPY", "")
        match = re.fullmatch(r"([1-9][0-9]{0,9}):([0-9a-f]{32})", address)
        if not match or not hasattr(socket, "SO_PASSCRED"):
            return
        try:
            channel = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
        except OSError:
            return
        try:
            channel.setblocking(False)
            channel.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
            channel.bind("\0workspace-copy-" + match[2])
        except OSError:
            channel.close()
            return
        self._workspace_pid = int(match[1])
        self._copy_socket = channel

    def _copy_request(self, port: Any) -> None:
        channel = self._copy_socket
        if channel is None:
            return
        try:
            size = struct.calcsize("3i")
            data, ancillary, flags, _ = channel.recvmsg(5, socket.CMSG_SPACE(size))
            if data != b"copy" or flags or self._input_fd is None:
                return
            if os.tcgetpgrp(self._input_fd) != os.getpgrp():
                return
            for level, kind, value in ancillary:
                if level == socket.SOL_SOCKET and kind == socket.SCM_CREDENTIALS:
                    pid, uid, _ = struct.unpack("3i", value)
                    if pid != self._workspace_pid or uid != os.getuid():
                        return
                    if self._mouse_mode == "logs":
                        from components.ui.api import main_keys

                        if getattr(port, "log_selection_anchor", None) is not None:
                            main_keys.main_key_controller().handle_key(port, ord("c"))
                        return
                    active = port.terminals.active
                    if active is not None:
                        text = active.session.selection_text(explicit_only=True)
                        if text:
                            port.copy_to_clipboard(text)
                    return
        except (OSError, ValueError):
            return

    def _sync_console_modes(self, session: TerminalSession) -> None:
        modes, application_keypad = session.keyboard_modes()
        if (modes, application_keypad) == self._console_modes:
            return
        sequences = [f"\x1b[?{mode}{'h' if mode in modes else 'l'}" for mode in (1, 1004, 2004)]
        sequences.append("\x1b=" if application_keypad else "\x1b>")
        sys.stdout.write("".join(sequences))
        sys.stdout.flush()
        self._console_modes = modes, application_keypad

    def _wait_for_console_input(self, port: Any, fd: int, session: TerminalSession, timeout: float | None) -> int:
        self._set_mouse_mode("console")
        self._sync_console_modes(session)
        # curses normally checks for resize while reading a key.
        with_size = os.get_terminal_size(fd)
        if with_size.lines and with_size.columns and port.screen.getmaxyx() != (with_size.lines, with_size.columns):
            curses.resizeterm(with_size.lines, with_size.columns)
        try:
            readers = [self._event_read_fd, fd]
            # A datagram stays queued until the release report is complete.
            # Polling the socket during a split report would wake us in a loop.
            if self._copy_socket is not None and not self._input_prefix:
                readers.append(self._copy_socket.fileno())
            if self._input_prefix:
                remaining = max(0.0, self._prefix_deadline - time.monotonic())
                timeout = remaining if timeout is None else min(remaining, timeout)
            ready, _, _ = select.select(readers, [], [], timeout)
            if fd not in ready and self._input_prefix and time.monotonic() >= self._prefix_deadline:
                # Escape and Alt+[ are valid keys. A truncated SGR report
                # belongs to the outer terminal and must not reach the guest.
                if not self._input_prefix.startswith(b"\x1b[<"):
                    session.scroll(None)
                    session.send(bytes(self._input_prefix))
                self._input_prefix.clear()
            # Drain the terminal before Copy, including back-to-back reads.
            if fd in ready:
                return self._forward_console_input(fd, session, port)
            if self._copy_socket is not None and self._copy_socket.fileno() in ready:
                self._copy_request(port)
            if self._event_read_fd in ready:
                self._drain_job_events()
                return job_api.JOB_STATE_WAKE_KEY
        except InterruptedError:
            pass
        return -1

    def _forward_console_input(self, fd: int, session: TerminalSession, port: Any = None) -> int:
        data = bytearray()
        control = -1
        bracketed_paste = self._console_modes is not None and 2004 in self._console_modes[0]
        # Stop reading at Ctrl+Z so subsequent bytes remain available to curses.
        for _ in range(4096):
            byte = os.read(fd, 1)
            if not byte:
                # Keep partial reports across reads. The poller bounds
                # the wait so truncated reports cannot block Copy.
                if self._mouse_mode == "console" and self._input_prefix:
                    break
                data.extend(self._input_prefix)
                self._input_prefix.clear()
                break
            if byte[0] == CONTROLS_KEY and not self._in_paste:
                data.extend(self._input_prefix)
                self._input_prefix.clear()
                control = CONTROLS_KEY
                break
            if byte == b"\x1b" and self._input_prefix:
                data.extend(self._input_prefix)
                self._input_prefix.clear()
            if not self._in_paste and (self._input_prefix or byte == b"\x1b"):
                self._input_prefix.extend(byte)
                pending = bytes(self._input_prefix)
                mouse = self._mouse_mode == "console" and pending.startswith(b"\x1b[<")
                if mouse and len(pending) <= 30 and byte in b"<0123456789;":
                    continue
                report = re.fullmatch(rb"\x1b\[<(\d+);(\d+);(\d+)([Mm])", pending) if mouse else None
                if report or pending in (b"\x1b[I", b"\x1b[O"):
                    if data:
                        session.scroll(None)
                        session.send(bytes(data))
                        data.clear()
                    if report:
                        button, x, y = map(int, report.groups()[:3])
                        if button in (64, 65) and report[4] == b"M":
                            session.scroll(-3 if button == 64 else 3)
                        elif port is not None and button in (0, 32):
                            port.terminals.mouse_selection(port, session, x - 1, y - 1,
                                                           begin=button == 0 and report[4] == b"M",
                                                           released=report[4] == b"m")
                    else:
                        # Focus reports are not keystrokes: keep selection and scrollback.
                        session.send(pending)
                    self._input_prefix.clear()
                    continue
                if pending in (b"\x1b", b"\x1b["):
                    continue
                self._input_prefix.clear()
                byte = pending
            if bracketed_paste:
                self._paste_tail.extend(byte)
                del self._paste_tail[:-6]
                if self._paste_tail == b"\x1b[200~":
                    self._in_paste = True
                elif self._paste_tail == b"\x1b[201~":
                    self._in_paste = False
            data.extend(byte)
        if self._input_prefix:
            self._prefix_deadline = time.monotonic() + 0.15
        if data:
            session.scroll(None)
            session.send(bytes(data))
        if control != -1:
            self._restore_menu_input()
        return control

    def close_job_event_channel(self) -> None:
        """Close the wakeup pipe owned by this terminal controller."""
        self._set_mouse_mode("")
        for name in ("_event_read_fd", "_event_write_fd"):
            fd = getattr(self, name, -1)
            if fd < 0:
                continue
            try:
                os.close(fd)
            except OSError:
                pass
            setattr(self, name, -1)

    def _drain_job_events(self) -> None:
        while True:
            try:
                if not os.read(self._event_read_fd, 4096):
                    return
            except BlockingIOError:
                return
            except OSError:
                return

    def read_queued_text(self, port: Any, first_ch: int) -> str:
        text = ui_input.key_code_to_text(first_ch)
        if not text:
            return ""
        previous_timeout = -1
        port.screen.timeout(0)
        try:
            while True:
                ch = port.read_key()
                if ch == -1:
                    break
                char = ui_input.key_code_to_text(ch)
                if not char:
                    port.unread_key(ch)
                    break
                text += char
        finally:
            port.screen.timeout(previous_timeout)
        return text

    def selected_attr(self) -> int:
        if curses.has_colors():
            return curses.color_pair(1) | curses.A_BOLD
        return curses.A_REVERSE | curses.A_BOLD

    def selected_disabled_attr(self) -> int:
        if curses.has_colors():
            return curses.color_pair(1) | curses.A_DIM
        return curses.A_REVERSE | curses.A_DIM

    def active_row_attr(self) -> int:
        if curses.has_colors():
            return curses.color_pair(7) | curses.A_BOLD
        return curses.A_REVERSE | curses.A_BOLD

    def selected_active_attr(self) -> int:
        if curses.has_colors():
            return curses.color_pair(8) | curses.A_BOLD
        return curses.A_REVERSE | curses.A_BOLD

    def editing_attr(self) -> int:
        if curses.has_colors():
            return curses.color_pair(6) | curses.A_BOLD
        return curses.A_REVERSE | curses.A_BOLD

    def accent_attr(self) -> int:
        return curses.color_pair(2) | curses.A_BOLD if curses.has_colors() else curses.A_BOLD

    def warn_attr(self) -> int:
        return curses.color_pair(3) | curses.A_BOLD if curses.has_colors() else curses.A_BOLD

    def selected_warn_attr(self) -> int:
        if curses.has_colors():
            return curses.color_pair(9) | curses.A_BOLD
        return curses.A_REVERSE | curses.A_BOLD

    def running_attr(self) -> int:
        return self.warn_attr()

    def group_attr(self) -> int:
        return curses.color_pair(4) | curses.A_BOLD if curses.has_colors() else curses.A_BOLD

    def section_attr(self) -> int:
        return curses.color_pair(10) | curses.A_DIM if curses.has_colors() else curses.A_DIM

    def disabled_attr(self) -> int:
        return curses.A_DIM

    def ok_attr(self) -> int:
        return self.group_attr()

    def error_attr(self) -> int:
        if curses.has_colors():
            return curses.color_pair(5) | curses.A_BOLD
        return curses.A_BOLD

    def role_attr(self, role: str) -> int:
        attrs = {
            "accent": self.accent_attr,
            "disabled": self.disabled_attr,
            "error": self.error_attr,
            "ok": self.ok_attr,
            "section": self.section_attr,
            "warn": self.warn_attr,
        }
        attr_func = attrs.get(role)
        return attr_func() if attr_func is not None else 0

    def add(self, port: Any, y: int, x: int, text: str, attr: int = 0) -> None:
        try:
            port.screen.addstr(y, x, text, attr)
        except curses.error:
            pass

    def add_segments(self, port: Any, y: int, x: int, max_width: int, segments: list[tuple[str, int]]) -> None:
        remaining = max_width
        pos = x
        for text, attr in segments:
            if remaining <= 0:
                return
            chunk = text[:remaining]
            self.add(port, y, pos, chunk, attr)
            pos += len(chunk)
            remaining -= len(chunk)

    def draw_box(
        self,
        port: Any,
        top: int,
        left: int,
        height: int,
        width: int,
        title: str = "",
        attr: int = 0,
        *,
        title_attr: int | None = None,
    ) -> None:
        if height < 2 or width < 2:
            return
        horizontal = "-" * max(0, width - 2)
        self.add(port, top, left, "+" + horizontal + "+", attr)
        for row in range(top + 1, top + height - 1):
            self.add(port, row, left, "|", attr)
            self.add(port, row, left + 1, " " * max(0, width - 2))
            self.add(port, row, left + width - 1, "|", attr)
        self.add(port, top + height - 1, left, "+" + horizontal + "+", attr)
        if title:
            resolved_title_attr = title_attr if title_attr is not None else attr or self.accent_attr()
            self.add(port, top, left + 2, f" {title} "[: max(0, width - 4)], resolved_title_attr)

    def connection_attr_for(self, state: str) -> int:
        if state == "connected":
            return self.group_attr()
        if state in {"connecting", "disconnecting"}:
            return self.warn_attr()
        return self.disabled_attr()

    def draw_wrapped(self, port: Any, y: int, x: int, width: int, text: str, attr: int = 0, max_lines: int = 4) -> int:
        row = y
        for line in ui_text.wrap_text_lines(text, width, max_lines):
            self.add(port, row, x, line, attr)
            row += 1
        return row

    def draw_scrollbar(self, port: Any, top: int, left: int, height: int, total: int, visible: int, scroll: int) -> None:
        thumb = ui_layout.scrollbar_thumb(top, height, total, visible, scroll)
        if thumb is None:
            return
        thumb_top, thumb_height = thumb
        for row in range(top, top + height):
            selected = thumb_top <= row < thumb_top + thumb_height
            attr = self.accent_attr() if selected else self.disabled_attr()
            self.add(port, row, left, "#" if selected else "|", attr)

    def draw_label_value_wrapped(self, port: Any, row: int, x: int, width: int, label: str, value: str, *, max_lines: int = 3) -> int:
        layout = ui_layout.label_value_layout(x, width, label)
        self.add(port, row, x, layout.label_text.ljust(layout.label_width)[:width], self.accent_attr())
        return self.draw_wrapped(port, row, layout.value_x, layout.value_width, value or "<not set>", max_lines=max_lines)

    def suspend_tui(self) -> None:
        curses.def_prog_mode()
        curses.endwin()

    def restore_tui(self, port: Any) -> None:
        curses.reset_prog_mode()
        port.screen.keypad(True)
        self.configure_mouse()
        port.screen.timeout(250)

    def copy_to_clipboard(self, text: str) -> bool:
        """Copy text with a desktop helper, falling back to terminal OSC 52."""
        if not text:
            return False
        commands: list[list[str]] = []
        if os.environ.get("DISPLAY") and shutil.which("xclip"):
            commands.append(["xclip", "-selection", "clipboard"])
        if os.environ.get("DISPLAY") and shutil.which("xsel"):
            commands.append(["xsel", "--clipboard", "--input"])
        if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-copy"):
            commands.append(["wl-copy"])
        for command in commands:
            try:
                environment = os.environ.copy()
                for variable in (
                    "BAMF_DESKTOP_FILE_HINT",
                    "DESKTOP_STARTUP_ID",
                    "GIO_LAUNCHED_DESKTOP_FILE",
                    "GIO_LAUNCHED_DESKTOP_FILE_PID",
                    "STARTUP_ID",
                    "XDG_ACTIVATION_TOKEN",
                ):
                    environment.pop(variable, None)
                subprocess.run(
                    command,
                    input=text,
                    text=True,
                    check=True,
                    timeout=2,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    env=environment,
                )
            except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
                continue
            return True
        payload = base64.b64encode(text.encode("utf-8")).decode("ascii")
        sequence = f"\x1b]52;c;{payload}\x07"
        if os.environ.get("TMUX"):
            escaped = sequence.replace("\x1b", "\x1b\x1b")
            sequence = f"\x1bPtmux;{escaped}\x1b\\"
        try:
            sys.stdout.write(sequence)
            sys.stdout.flush()
        except (OSError, UnicodeError):
            return False
        return True


def terminal_port_controller() -> TerminalPortController:
    return TerminalPortController()
