from __future__ import annotations

import curses
import unittest
from types import SimpleNamespace
from typing import Any

from components.jobs.api import jobs
from components.ui.api import main_run_loop


class FakeScreen:
    def __init__(self, keys: list[int]) -> None:
        self.keys = keys
        self.keypad_values: list[bool] = []
        self.timeouts: list[int] = []

    def keypad(self, value: bool) -> None:
        self.keypad_values.append(value)

    def timeout(self, value: int) -> None:
        self.timeouts.append(value)


class FakeConnectionWorkflow:
    def __init__(self, events: list[str]) -> None:
        self.auto_connect_calls = 0
        self.events = events

    def auto_connect(self, _port: Any) -> None:
        self.auto_connect_calls += 1
        self.events.append("auto-connect")


class FakePort:
    def __init__(self, keys: list[int]) -> None:
        self.screen = FakeScreen(keys)
        self.done = False
        self.active_job: dict[str, Any] | None = None
        self.board_job: dict[str, Any] | None = None
        self.selected = 0
        self.events: list[str] = []
        self.connection_workflow = FakeConnectionWorkflow(self.events)
        self.configure_calls = 0
        self.configure_mouse_calls = 0
        self.cursor_values: list[bool] = []
        self.draw_calls = 0
        self.poll_calls = 0
        self.key_calls: list[int] = []
        self.unread_keys: list[int] = []
        self.profile_events: list[str] = []
        self.flush_calls = 0
        self.close_event_channel_calls = 0
        self.wait_timeouts: list[float | None] = []
        self.terminals = SimpleNamespace(expanded=False)

    def configure_escape_delay(self) -> None:
        self.configure_calls += 1

    def configure_mouse(self) -> None:
        self.configure_mouse_calls += 1

    def set_cursor(self, value: bool) -> None:
        self.cursor_values.append(value)

    def connection_workflow_service(self) -> FakeConnectionWorkflow:
        return self.connection_workflow

    def draw(self) -> None:
        self.draw_calls += 1
        self.events.append("draw")

    def poll_active_jobs(self) -> None:
        self.poll_calls += 1

    def read_key(self) -> int:
        if not self.screen.keys:
            raise AssertionError("fake key queue is empty")
        return self.screen.keys.pop(0)

    def wait_for_key_or_job_event(self, timeout: float | None) -> int:
        self.wait_timeouts.append(timeout)
        return self.read_key()

    def handle_main_key(self, ch: int) -> None:
        self.key_calls.append(ch)
        self.done = ch == ord("q")

    def unread_key(self, ch: int) -> None:
        self.unread_keys.append(ch)
        self.screen.keys.insert(0, ch)

    def ui_profile_slow(self, event: str, _started: float, **_fields: Any) -> float:
        self.profile_events.append(event)
        return 0.0

    def flush_ui_profile(self) -> None:
        self.flush_calls += 1

    def close_job_event_channel(self) -> None:
        self.close_event_channel_calls += 1


class MainRunLoopControllerTests(unittest.TestCase):
    def test_run_initializes_screen_autoconnects_after_first_idle_and_handles_key(self) -> None:
        port = FakePort([-1, ord("q")])
        controller = main_run_loop.main_run_loop_controller(
            auto_connect_enabled=True,
            sleep=lambda _seconds: None,
            monotonic=lambda: 1.0,
        )

        controller.run(port)

        self.assertEqual(port.configure_calls, 1)
        self.assertEqual(port.configure_mouse_calls, 1)
        self.assertEqual(port.cursor_values, [False])
        self.assertEqual(port.screen.keypad_values, [True])
        self.assertEqual(port.connection_workflow.auto_connect_calls, 1)
        self.assertEqual(port.events[:2], ["draw", "auto-connect"])
        self.assertEqual(port.key_calls, [ord("q")])
        self.assertEqual(port.draw_calls, 3)
        self.assertEqual(port.poll_calls, 2)
        self.assertEqual(port.flush_calls, 1)
        self.assertEqual(port.close_event_channel_calls, 1)
        self.assertIn("draw-initial", port.profile_events)
        self.assertIn("draw-auto-connect-slow", port.profile_events)
        self.assertIn("draw-after-input-slow", port.profile_events)

    def test_first_key_can_exit_before_autoconnect_starts(self) -> None:
        port = FakePort([ord("q")])
        controller = main_run_loop.main_run_loop_controller(
            auto_connect_enabled=True,
            sleep=lambda _seconds: None,
            monotonic=lambda: 1.0,
        )

        controller.run(port)

        self.assertEqual(port.connection_workflow.auto_connect_calls, 0)
        self.assertEqual(port.events, ["draw", "draw"])
        self.assertEqual(port.key_calls, [ord("q")])

    def test_job_state_wake_polls_without_dispatching_menu_key(self) -> None:
        port = FakePort([jobs.JOB_STATE_WAKE_KEY, ord("q")])
        controller = main_run_loop.main_run_loop_controller(
            auto_connect_enabled=False,
            sleep=lambda _seconds: None,
            monotonic=lambda: 1.0,
        )

        controller.run(port)

        self.assertEqual(port.poll_calls, 3)
        self.assertEqual(port.key_calls, [ord("q")])

    def test_idle_timeout_redraws_and_sleeps_before_next_key(self) -> None:
        sleeps: list[float] = []
        port = FakePort([-1, ord("q")])
        controller = main_run_loop.main_run_loop_controller(
            auto_connect_enabled=False,
            sleep=sleeps.append,
            monotonic=lambda: 1.0,
        )

        controller.run(port)

        self.assertEqual(sleeps, [0.05])
        self.assertEqual(port.draw_calls, 3)
        self.assertEqual(port.poll_calls, 2)
        self.assertEqual(port.wait_timeouts, [0.25, 0.25])
        self.assertIn("draw-idle-slow", port.profile_events)

    def test_terminal_updates_without_the_menu_idle_pause(self) -> None:
        sleeps: list[float] = []
        port = FakePort([-1, ord("q")])
        port.terminals.expanded = True
        controller = main_run_loop.main_run_loop_controller(
            auto_connect_enabled=False,
            sleep=sleeps.append,
            monotonic=lambda: 1.0,
        )

        controller.run(port)

        self.assertEqual(port.draw_calls, 3)
        self.assertEqual(sleeps, [])

    def test_active_job_uses_short_input_timeout(self) -> None:
        port = FakePort([ord("q")])
        port.active_job = {"title": "running"}
        controller = main_run_loop.main_run_loop_controller(
            auto_connect_enabled=False,
            sleep=lambda _seconds: None,
            monotonic=lambda: 1.0,
        )

        controller.run(port)

        self.assertEqual(port.wait_timeouts, [0.05])

    def test_mouse_events_are_drained_before_single_draw_without_consuming_keyboard_input(self) -> None:
        port = FakePort([curses.KEY_MOUSE, curses.KEY_MOUSE, ord("q")])
        controller = main_run_loop.main_run_loop_controller(
            auto_connect_enabled=False,
            monotonic=lambda: 1.0,
        )

        controller._handle_input(port, curses.KEY_MOUSE)

        self.assertEqual(port.key_calls, [curses.KEY_MOUSE] * 3)
        self.assertEqual(port.unread_keys, [ord("q")])
        self.assertEqual(port.screen.keys, [ord("q")])
        self.assertEqual(port.draw_calls, 1)
        self.assertEqual(port.screen.timeouts, [0, 0, 0])

    def test_mouse_batch_yields_to_draw_after_time_budget(self) -> None:
        port = FakePort([curses.KEY_MOUSE])
        times = iter([1.0, 1.0, 1.02, 1.02])
        controller = main_run_loop.main_run_loop_controller(
            auto_connect_enabled=False,
            monotonic=lambda: next(times),
        )

        controller._handle_input(port, curses.KEY_MOUSE)

        self.assertEqual(port.key_calls, [curses.KEY_MOUSE])
        self.assertEqual(port.screen.keys, [curses.KEY_MOUSE])
        self.assertEqual(port.draw_calls, 1)
        self.assertEqual(port.screen.timeouts, [])


if __name__ == "__main__":
    unittest.main()
