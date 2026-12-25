from __future__ import annotations

import unittest
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from unittest import mock

from components.ui.api import panels


@dataclass
class FakeMenuItem:
    label: str
    description: str
    group: str = "build / commands"


class FakeScreen:
    def __init__(self, *, height: int = 30, width: int = 120) -> None:
        self.height = height
        self.width = width
        self.erased = False

    def getmaxyx(self) -> tuple[int, int]:
        return self.height, self.width

    def erase(self) -> None:
        self.erased = True


class FakePanelPort:
    def __init__(self) -> None:
        self.config = {
            "ui": {"title": "Moulin Client"},
            "inventory": {"mapping_selection": "/tmp/mapping-selection.txt"},
            "local": {"project_dir": "/tmp/overlay"},
            "remote": {
                "name": "build",
                "label": "Build",
                "user": "builder",
                "host": "10.0.0.1",
                "project_dir": "/mnt/projects/prod",
            },
            "board_host": {"name": "board", "label": "Board", "user": "tester", "host": "10.0.0.2"},
            "active_project": "prod",
            "projects": [{"name": "prod", "moulin_manifest": "product.yaml", "local_project_dir": "/tmp/overlay"}],
        }
        self.screen = FakeScreen()
        self.items = [FakeMenuItem("Run product build", "Build selected targets.")]
        self.selected = 0
        self.menu_scroll = 0
        self.active_job: dict[str, Any] | None = None
        self.board_job: dict[str, Any] | None = None
        self.last_job: dict[str, Any] | None = None
        self.last_board_job: dict[str, Any] | None = None
        self.last_jobs_by_label: dict[str, dict[str, Any]] = {}
        self.last_board_jobs_by_label: dict[str, dict[str, Any]] = {}
        self.logs_expanded = False
        self.log_follow = True
        self.log_scroll = 0
        self.render_cache: dict[str, Any] = {}
        self.log_selection_anchor: int | None = None
        self.log_selection_cursor: int | None = None
        self.status = ""
        self.focus_panel = "logs"
        self.connection_state = "connected"
        self.board_connection_state = "connected"
        self.board_ownership_status = {"state": "owned", "text": "acquired by you", "owner": "host/tester"}
        self.build_params = {"ENABLE_ANDROID": "yes"}
        self.docker_image = "image"
        self.build_targets = "full_ufs.img.gz"
        self.build_target_candidates = ["full_ufs.img.gz"]
        self.preflight = "ssh ok"
        self.mapping_selection_cache = ["meta"]
        self.last_exit: int | None = 0
        self.rows: list[tuple[int, int, str, int | None]] = []
        self.segment_calls: list[list[tuple[str, int]]] = []
        self.boxes: list[tuple[int, int, int, int, str, int | None, int | None]] = []

    def add(self, row: int, col: int, text: str, attr: int | None = None) -> None:
        self.rows.append((row, col, text, attr))

    def add_segments(self, row: int, col: int, _width: int, segments: list[tuple[str, int]]) -> None:
        self.segment_calls.append(segments)
        self.rows.append((row, col, "".join(text for text, _attr in segments), None))

    def draw_box(
        self,
        top: int,
        left: int,
        height: int,
        width: int,
        title: str,
        attr: int | None = None,
        *,
        title_attr: int | None = None,
    ) -> None:
        self.boxes.append((top, left, height, width, title, attr, title_attr))

    def draw_wrapped(self, row: int, x: int, width: int, text: str, *, max_lines: int = 3) -> int:
        lines = [text[index : index + width] for index in range(0, len(text), width)] or [""]
        for offset, line in enumerate(lines[:max_lines]):
            self.add(row + offset, x, line)
        return row + min(max_lines, len(lines))

    def running_attr(self) -> int:
        return 1

    def group_attr(self) -> int:
        return 2

    def section_attr(self) -> int:
        return 14

    def disabled_attr(self) -> int:
        return 3

    def accent_attr(self) -> int:
        return 4

    def warn_attr(self) -> int:
        return 9

    def selected_attr(self) -> int:
        return 6

    def selected_active_attr(self) -> int:
        return 8

    def connection_attr_for(self, _state: str) -> int:
        return 7

    def role_attr(self, role: str) -> int:
        return {"ok": 10, "warn": 11, "error": 12, "disabled": 13, "section": 14}.get(role, 5)

    def item_enabled(self, _item: Any) -> bool:
        return True

    def disabled_reason(self, _item: Any) -> str:
        return "disabled"

    def mapping_status_snapshot(self) -> dict[str, str]:
        return {"text": "active", "role": "ok"}


def _job(
    *,
    title: str = "Run product build",
    item_label: str = "Run product build",
    output: list[str] | None = None,
    rc: int = 0,
) -> dict[str, Any]:
    return {
        "title": title,
        "item_label": item_label,
        "output": deque(output or [], maxlen=1000),
        "process": None,
        "finished": True,
        "rc": rc,
    }


class MainPanelsControllerTests(unittest.TestCase):
    def test_scroll_logs_reports_missing_log(self) -> None:
        port = FakePanelPort()

        panels.main_panels_controller().scroll_logs(port, 1)

        self.assertEqual(port.status, "No log for selected action")

    def test_draw_logs_panel_renders_output_and_counter(self) -> None:
        port = FakePanelPort()
        port.last_job = _job(output=["line 1", "line 2"])

        panels.main_panels_controller().draw_logs_panel(port, 0, 0, 10, 80, port.items[0])

        rendered = [row[2] for row in port.rows]
        self.assertIn("Run product build [DONE]", rendered)
        self.assertIn("line 1", rendered)
        self.assertIn("line 2", rendered)
        self.assertTrue(any("lines 1-2/2 follow" in text for text in rendered))

    def test_draw_logs_panel_marks_failed_command(self) -> None:
        port = FakePanelPort()
        port.last_job = _job(output=["Traceback"], rc=1)

        panels.main_panels_controller().draw_logs_panel(port, 0, 0, 10, 80, port.items[0])

        rendered = [row[2] for row in port.rows]
        self.assertIn("Run product build [FAILED]", rendered)
        failed_row = next(row for row in port.rows if row[2] == "Run product build [FAILED]")
        self.assertEqual(port.warn_attr(), failed_row[3])

    def test_draw_logs_panel_marks_stopped_command(self) -> None:
        port = FakePanelPort()
        port.last_job = _job(output=["ninja: build stopped: interrupted by user."], rc=2)
        port.last_job["stopping"] = True

        panels.main_panels_controller().draw_logs_panel(port, 0, 0, 10, 80, port.items[0])

        rendered = [row[2] for row in port.rows]
        self.assertIn("Run product build [STOPPED]", rendered)

    def test_draw_logs_panel_wraps_long_output_lines(self) -> None:
        port = FakePanelPort()
        port.last_job = _job(output=["$ rm -rf -- alpha beta gamma delta epsilon"])

        panels.main_panels_controller().draw_logs_panel(port, 0, 0, 10, 30, port.items[0])

        rendered = [row[2] for row in port.rows]
        self.assertIn("$ rm -rf -- alpha beta", rendered)
        self.assertIn("  gamma delta epsilon", rendered)
        self.assertTrue(any("lines 1-2/2 follow" in text for text in rendered))

    def test_draw_logs_panel_uses_one_aligned_output_snapshot(self) -> None:
        port = FakePanelPort()
        port.last_job = _job(output=["current"])

        with (
            mock.patch(
                "components.ui.src.panels.job_api.wrapped_job_output_snapshot",
                return_value=(["first", "second"], [0, 1]),
            ),
            mock.patch(
                "components.ui.src.panels.job_api.wrapped_job_output_lines",
                return_value=["first", "second"],
            ),
            mock.patch(
                "components.ui.src.panels.job_api.wrapped_job_output_source_indices",
                return_value=[0],
            ),
        ):
            panels.main_panels_controller().draw_logs_panel(
                port, 0, 0, 10, 80, port.items[0]
            )

        rendered = [row[2] for row in port.rows]
        self.assertIn("first", rendered)
        self.assertIn("second", rendered)

    def test_draw_logs_panel_highlights_selected_source_lines(self) -> None:
        port = FakePanelPort()
        port.last_job = _job(output=["first", "second", "third"])
        port.log_selection_anchor = 0
        port.log_selection_cursor = 1

        panels.main_panels_controller().draw_logs_panel(
            port, 0, 0, 10, 80, port.items[0]
        )

        attrs = {text: attr for _row, _col, text, attr in port.rows}
        self.assertEqual(attrs["first"], port.selected_attr())
        self.assertEqual(attrs["second"], port.selected_active_attr())
        self.assertEqual(attrs["third"], 0)

    def test_draw_logs_panel_renders_cursor_cell_on_empty_source_line(self) -> None:
        port = FakePanelPort()
        port.logs_expanded = True
        port.log_follow = False
        port.log_selection_cursor = 1
        port.last_job = _job(output=["first", "", "third"])

        panels.main_panels_controller().draw_logs_panel(
            port, 0, 0, 10, 80, port.items[0]
        )

        cursor_cells = [
            (text, attr)
            for _row, _col, text, attr in port.rows
            if text == " " and attr == port.selected_active_attr()
        ]
        self.assertEqual(cursor_cells, [(" ", port.selected_active_attr())])

    def test_expanded_logs_allow_selection_to_scroll_off_screen(self) -> None:
        port = FakePanelPort()
        port.logs_expanded = True
        port.log_follow = False
        port.log_selection_anchor = 1
        port.log_selection_cursor = 2
        port.log_scroll = 8
        port.last_job = _job(output=[f"line {index}" for index in range(20)])

        panels.main_panels_controller().draw_logs_panel(port, 0, 0, 10, 80, port.items[0])

        self.assertEqual(port.log_scroll, 8)
        self.assertEqual(port.render_cache["log_view"], (4, 4, list(range(20))))
        self.assertIn("line 8", [text for _row, _col, text, _attr in port.rows])

    def test_expanded_logs_keep_cursor_row_inside_visible_window(self) -> None:
        port = FakePanelPort()
        port.logs_expanded = True
        port.log_follow = False
        port.log_selection_cursor = 10
        port.last_job = _job(output=[f"line {index}" for index in range(20)])

        panels.main_panels_controller().draw_logs_panel(
            port, 0, 0, 10, 80, port.items[0]
        )

        rendered = [text for _row, _col, text, _attr in port.rows]
        self.assertIn("line 10", rendered)
        self.assertLessEqual(port.log_scroll, 10)
        self.assertGreater(port.log_scroll + 4, 10)

    def test_expanded_running_logs_follow_latest_source_line(self) -> None:
        port = FakePanelPort()
        port.logs_expanded = True
        port.log_follow = True
        port.log_selection_cursor = 1
        port.last_job = _job(output=[f"line {index}" for index in range(20)])

        panels.main_panels_controller().draw_logs_panel(
            port, 0, 0, 10, 80, port.items[0]
        )

        rendered = [text for _row, _col, text, _attr in port.rows]
        self.assertEqual(port.log_selection_cursor, 19)
        self.assertIn("line 19", rendered)
        self.assertTrue(port.log_follow)

    def test_draw_logs_panel_uses_last_job_for_selected_action_label(self) -> None:
        port = FakePanelPort()
        port.items = [
            FakeMenuItem("Regenerate Moulin/Ninja", "Regenerate."),
            FakeMenuItem("Run product build", "Build selected targets."),
        ]
        port.selected = 0
        port.active_job = _job(title="Run product build", item_label="Run product build", output=["new build"])
        port.last_job = port.active_job
        port.last_jobs_by_label = {
            "Regenerate Moulin/Ninja": _job(
                title="Regenerate Moulin/Ninja",
                item_label="Regenerate Moulin/Ninja",
                output=["regen log"],
            ),
            "Run product build": port.active_job,
        }

        panels.main_panels_controller().draw_logs_panel(port, 0, 0, 10, 80, port.items[0])

        rendered = [row[2] for row in port.rows]
        self.assertIn("Regenerate Moulin/Ninja [DONE]", rendered)
        self.assertIn("regen log", rendered)
        self.assertNotIn("new build", rendered)

    def test_draw_details_panel_renders_mapping_context(self) -> None:
        port = FakePanelPort()
        port.items[0] = FakeMenuItem("Copy mapped files to build host", "Push selected mappings.", "build / files mapping")

        panels.main_panels_controller().draw_details_panel(port, 0, 0, 12, 100, port.items[0])

        rendered = [row[2] for row in port.rows]
        self.assertTrue(any("Selected mappings: meta" in text for text in rendered))
        self.assertTrue(any("Copy status: active" in text for text in rendered))
        self.assertFalse(any("Last exit:" in text for text in rendered))

    def test_draw_details_panel_wraps_long_mapping_selection(self) -> None:
        port = FakePanelPort()
        port.items[0] = FakeMenuItem("Copy mapped files to build host", "Push selected mappings.", "build / files mapping")
        port.mapping_selection_cache = [
            "product.yaml",
            "yocto-meta-xt-common",
            "layers-meta-xt-dom0-gen5",
            "layers-meta-xt-domd-gen5",
        ]

        panels.main_panels_controller().draw_details_panel(port, 0, 0, 12, 64, port.items[0])

        rendered = [row[2] for row in port.rows]
        mapping_lines = [text for text in rendered if "Selected mappings:" in text or "yocto-meta" in text or "layers-meta" in text]
        self.assertGreaterEqual(len(mapping_lines), 2)
        self.assertTrue(all(len(text) <= 60 for text in rendered))

    def test_draw_details_panel_uses_build_context_for_build_commands(self) -> None:
        port = FakePanelPort()
        port.items[0] = FakeMenuItem("Run product build", "Build selected targets.", "build / commands")

        panels.main_panels_controller().draw_details_panel(port, 0, 0, 16, 100, port.items[0])

        rendered = [row[2] for row in port.rows]
        self.assertFalse(any("Selected mappings:" in text for text in rendered))
        self.assertTrue(any("Targets:      full_ufs.img.gz" in text for text in rendered))
        self.assertTrue(any("Docker image: image" in text for text in rendered))
        self.assertTrue(any("Build params: ENABLE_ANDROID=yes" in text for text in rendered))

    def test_draw_details_panel_uses_project_recovery_context_for_prepare_action(self) -> None:
        port = FakePanelPort()
        port.items[0] = FakeMenuItem("Prepare remote project", "Set up project checkout.", "build")

        panels.main_panels_controller().draw_details_panel(port, 0, 0, 16, 100, port.items[0])

        rendered = [row[2] for row in port.rows]
        self.assertFalse(any("Targets:" in text for text in rendered))
        self.assertTrue(any("Build host:  builder@10.0.0.1" in text for text in rendered))
        self.assertTrue(any("Project dir: /mnt/projects/prod" in text for text in rendered))
        self.assertTrue(any("Preflight:   ssh ok" in text for text in rendered))

    def test_draw_details_panel_uses_network_context_for_tftp_nfs_items(self) -> None:
        port = FakePanelPort()
        port.items[0] = FakeMenuItem(
            "Deploy TFTP boot artifacts",
            "Deploy network boot artifacts.",
            "tftp/nfs / deploy artifacts",
        )

        panels.main_panels_controller().draw_details_panel(port, 0, 0, 16, 100, port.items[0])

        rendered = [row[2] for row in port.rows]
        self.assertFalse(any("Selected mappings:" in text for text in rendered))
        self.assertTrue(any("Network project: prod" in text for text in rendered))
        self.assertTrue(any("TFTP project:    /srv/tftp/prod" in text for text in rendered))
        self.assertTrue(any("NFS project:     /srv/nfs/prod" in text for text in rendered))

    def test_draw_header_renders_configured_state(self) -> None:
        port = FakePanelPort()
        port.config.update({
            "active_board_host": "lab-host",
            "active_board": "carla-3",
            "board_hosts": [
                {
                    "name": "lab-host",
                    "label": "testrpi5",
                    "user": "tester",
                    "host": "10.0.0.2",
                    "boards": [{"name": "carla-3", "label": "carla.ih3"}],
                }
            ],
        })
        port.config["projects"][0]["git_ref"] = "topic"
        port.build_targets = "dom0 full_ufs.img.gz"
        port.build_target_candidates = ["boot_artifacts", "dom0", "full_ufs.img.gz"]
        port.preflight = "project ok | origin ok | ref ok"
        port.preflight_values = {
            "disk": "48G free, 10% used",
            "remote_ref": "topic@abc1234",
            "synced_ref": "topic@abc1234",
            "ref": "ok",
        }

        panels.main_panels_controller().draw_header(port, 120)

        rendered = [row[2] for row in port.rows]
        self.assertEqual(port.boxes[0][-1], 9)
        self.assertFalse(any(text.startswith("Overlay:") for text in rendered))
        self.assertFalse(any(text.startswith("Mappings:") for text in rendered))
        self.assertTrue(any(text.startswith("--- Build host Build (builder@10.0.0.1) --") for text in rendered))
        self.assertTrue(any(text.startswith("--- Board host testrpi5 (tester@10.0.0.2) --") for text in rendered))
        self.assertTrue(any(text.startswith("--- Project product.yaml --") for text in rendered))
        build_section_segments = next(
            segments
            for segments in port.segment_calls
            if any("Build host " in text for text, _attr in segments)
        )
        self.assertEqual(build_section_segments[0], ("--- ", 14))
        self.assertEqual(build_section_segments[1], ("Build host ", 14))
        self.assertTrue(all(attr == 14 for _text, attr in build_section_segments))
        board_section_segments = next(
            segments
            for segments in port.segment_calls
            if any("Board host " in text for text, _attr in segments)
        )
        project_section_segments = next(
            segments
            for segments in port.segment_calls
            if any(text == "Project " for text, _attr in segments)
        )
        readiness_section_segments = next(
            segments
            for segments in port.segment_calls
            if any(text == "Readiness " for text, _attr in segments)
        )
        self.assertEqual(board_section_segments[1], ("Board host ", 14))
        self.assertEqual(project_section_segments[1], ("Project ", 14))
        self.assertEqual(readiness_section_segments[1], ("Readiness ", 14))
        self.assertTrue(all(attr == 14 for _text, attr in board_section_segments))
        self.assertTrue(all(attr == 14 for _text, attr in project_section_segments))
        self.assertTrue(all(attr == 14 for _text, attr in readiness_section_segments))
        self.assertTrue(
            any(
                "Connection: connected | Projects: /mnt/projects | Disk: 48G free, 10% used" in text
                for text in rendered
            )
        )
        project_section_row = next(
            row
            for row, _col, text, _attr in port.rows
            if text.startswith("--- Project product.yaml --")
        )
        params_row = next(row for row, _col, text, _attr in port.rows if text.startswith("Params: "))
        self.assertGreater(params_row, project_section_row)
        build_host_segments = next(
            segments
            for segments in port.segment_calls
            if any("Projects:" in text for text, _attr in segments)
        )
        self.assertEqual(build_host_segments[0], ("Connection: ", 4))
        self.assertEqual(build_host_segments[1], ("connected", 7))
        self.assertEqual(build_host_segments[2], (" | ", 14))
        self.assertEqual(build_host_segments[3], ("Projects: ", 4))
        self.assertEqual(build_host_segments[6], ("Disk: ", 4))
        self.assertEqual(build_host_segments[7], ("48G free, 10% used", 0))
        self.assertTrue(any("Board: carla.ih3" in text for text in rendered))
        self.assertTrue(any("Ownership: acquired by you" in text for text in rendered))
        self.assertFalse(any("Connections:" in text for text in rendered))
        ownership_segments = next(
            segments
            for segments in port.segment_calls
            if any("Ownership:" in text for text, _attr in segments)
        )
        self.assertIn(("acquired by you", 10), ownership_segments)
        self.assertEqual(ownership_segments[0], ("Connection: ", 4))
        self.assertEqual(ownership_segments[1], ("connected", 7))
        self.assertEqual(ownership_segments[2], (" | ", 14))
        self.assertEqual(ownership_segments[3], ("Board: ", 4))
        self.assertEqual(ownership_segments[5], (" | ", 14))
        self.assertEqual(ownership_segments[6], ("Ownership: ", 4))
        self.assertTrue(any("full_ufs.img.gz" in text for text in rendered))
        target_segments = next(
            segments
            for segments in port.segment_calls
            if segments and segments[0][0].startswith("Targets:")
        )
        self.assertEqual(target_segments[0], ("Targets: ", 4))
        self.assertEqual(
            target_segments[1:],
            [
                ("boot_artifacts", 3),
                (" | ", 14),
                ("dom0", 0),
                (" | ", 14),
                ("full_ufs.img.gz", 0),
            ],
        )
        self.assertTrue(any("Preflight: project ok" in text for text in rendered))
        self.assertFalse(any("origin ok" in text or "ref ok" in text for text in rendered))
        self.assertTrue(
            any(
                "Product ref: topic | Cached tip: abc1234 | HEAD: synced" in text
                for text in rendered
            )
        )

    def test_draw_header_wraps_full_project_details_at_narrow_width(self) -> None:
        port = FakePanelPort()
        port.build_params = {
            "BB_PRIORITY": "high",
            "DOMA_LAUNCH_TARGET": "aosp_xenvm_trout_arm64-trunk_staging-userdebug",
        }
        port.build_targets = "dom0 stale"
        port.build_target_candidates = ["dom0", "doma", "domd"]
        port.config["projects"][0]["git_ref"] = "topic"
        port.preflight_values = {
            "disk": "48G free, 10% used",
            "remote_ref": "topic@abc1234",
            "synced_ref": "topic@abc1234",
            "ref": "ok",
        }
        port.preflight = "project ok | git clean | docker ok"

        panels.main_panels_controller().draw_header(port, 80)

        rendered = [row[2] for row in port.rows]
        rendered_text = "\n".join(rendered)
        self.assertIn("Params: BB_PRIORITY=high", rendered_text)
        self.assertIn("DOMA_LAUNCH_TARGET=aosp_xenvm_trout_arm64-trunk_staging-userdebug", rendered_text)
        self.assertIn("Targets: dom0 | doma | domd | stale", rendered_text)
        self.assertTrue(any("Ref: topic@abc1234 | HEAD: synced" in text for text in rendered))
        self.assertTrue(any("Connection: connected | Disk: 48G free, 10% used" in text for text in rendered))
        self.assertTrue(any("Preflight: project ok | git clean" in text for text in rendered))
        self.assertTrue(any("Projects:" in text for text in rendered))
        self.assertEqual(port.boxes[0][2], 15)

    def test_draw_header_warns_for_selected_target_outside_candidates(self) -> None:
        port = FakePanelPort()
        port.build_targets = "dom0 stale"
        port.build_target_candidates = ["dom0", "doma"]

        panels.main_panels_controller().draw_header(port, 120)

        target_segments = next(
            segments
            for segments in port.segment_calls
            if segments and segments[0][0].startswith("Targets:")
        )
        self.assertIn(("stale", 9), target_segments)

    def test_draw_header_colors_ownership_by_state(self) -> None:
        expected = {
            "free": 10,
            "owned": 10,
            "busy": 11,
            "checking": 11,
            "error": 12,
            "unknown": 13,
        }

        for state, attr in expected.items():
            with self.subTest(state=state):
                port = FakePanelPort()
                port.board_ownership_status = {"state": state, "text": state, "owner": ""}

                panels.main_panels_controller().draw_header(port, 120)

                ownership_segments = next(
                    segments
                    for segments in port.segment_calls
                    if any("Ownership:" in text for text, _segment_attr in segments)
                )
                self.assertIn((state, attr), ownership_segments)

    def test_draw_actions_panel_renders_selected_item(self) -> None:
        port = FakePanelPort()
        port.focus_panel = "actions"
        menu_rows = [("BUILD COMMANDS", None), ("1. Run product build", 0)]

        panels.main_panels_controller().draw_actions_panel(
            port,
            3,
            10,
            40,
            menu_rows=menu_rows,
            menu_visible_rows=8,
            running_jobs=[],
        )

        self.assertTrue(any(row[2].strip() == "1. Run product build" for row in port.rows))
        self.assertTrue(any(row[2].strip() == "1. Run product build" and row[3] == 6 for row in port.rows))

    def test_draw_actions_panel_scrolls_tabs_to_active_tab(self) -> None:
        port = FakePanelPort()
        port.focus_panel = "actions"

        panels.main_panels_controller().draw_actions_panel(
            port,
            3,
            10,
            30,
            menu_rows=[("16. Flash UFS image", 0)],
            menu_visible_rows=6,
            running_jobs=[],
            menu_tabs=["configuration", "build", "sessions", "flashing", "tftp/nfs"],
            active_menu_tab="sessions",
            menu_focus="tabs",
        )

        rendered = "".join(row[2] for row in port.rows if row[0] == 4)
        self.assertIn("[Sessions]", rendered)
        self.assertNotIn("<", rendered)
        self.assertNotIn(">", rendered)
        self.assertTrue(any(row[2] == "[Sessions]" and row[3] == 9 for row in port.rows))
        self.assertTrue(any(row[2].strip() == "16. Flash UFS image" and row[3] == 0 for row in port.rows))

    def test_draw_actions_panel_marks_active_tab_even_when_items_are_focused(self) -> None:
        port = FakePanelPort()
        port.focus_panel = "actions"

        panels.main_panels_controller().draw_actions_panel(
            port,
            3,
            10,
            50,
            menu_rows=[("1. Build host configuration", 0)],
            menu_visible_rows=6,
            running_jobs=[],
            menu_tabs=["configuration", "build", "sessions"],
            active_menu_tab="configuration",
            menu_focus="items",
        )

        rendered = "".join(row[2] for row in port.rows if row[0] == 4)
        self.assertIn("[Configuration]", rendered)
        self.assertTrue(any(row[2] == "[Configuration]" and row[3] == 9 for row in port.rows))

    def test_draw_footer_renders_status(self) -> None:
        port = FakePanelPort()
        port.focus_panel = "actions"
        port.status = "Ready"

        footer = panels.main_panels_controller().draw_footer(port, 20, 100, active_job_exists=False)

        rendered = [row[2] for row in port.rows]
        self.assertIn("Ready".ljust(100), rendered)
        self.assertIn("Left/Right tabs", footer)

    def test_draw_footer_leads_with_repeat_to_stop_hint(self) -> None:
        port = FakePanelPort()
        port.focus_panel = "actions"

        footer = panels.main_panels_controller().draw_footer(
            port,
            20,
            100,
            active_job_exists=True,
            selected_action_running=True,
        )

        self.assertTrue(footer.startswith("Enter/r again stops selected action"))


if __name__ == "__main__":
    unittest.main()
