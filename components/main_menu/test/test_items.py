from __future__ import annotations

import curses
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import Mock, patch

from components.build_runtime.api import runtime as runtime_api
from components.config.api.store import config_store
from components.main_menu.api import items
from components.main_menu.api import state
from components.main_menu.src import commands as main_menu_commands
from components.ui.api import menu as menu_api


class FakeWorkflow:
    def __init__(self) -> None:
        self.build_calls: list[dict[str, Any]] = []
        self.command_calls: list[tuple[str, list[list[str]]]] = []
        self.command_options: list[dict[str, Any]] = []

    def run_build_command(self, _port: Any, title: str, command: list[str], **kwargs: Any) -> int:
        self.build_calls.append({"title": title, "command": command, **kwargs})
        return 0

    def run_commands(self, _port: Any, title: str, commands: list[list[str]], **kwargs: Any) -> int:
        self.command_calls.append((title, commands))
        self.command_options.append(kwargs)
        return 0


class FakeTerminalSession:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.commands: list[list[str]] = []
        self.directory_paths: list[str] = []
        self.tab_labels: list[str] = []

    def open_remote_shell(self, _port: Any) -> None:
        self.calls.append("remote")

    def open_board_shell(self, _port: Any) -> None:
        self.calls.append("board")

    def open_local_directory_shell(self, _port: Any, title: str, _path: Path) -> None:
        self.calls.append(f"local:{title}")

    def open_build_host_directory_shell(self, _port: Any, title: str, _path: str) -> None:
        self.calls.append(f"build-dir:{title}")
        self.directory_paths.append(_path)

    def open_board_host_directory_shell(self, _port: Any, title: str, _path: str) -> None:
        self.calls.append(f"board-dir:{title}")

    def open_command_shell(self, _port: Any, title: str, _details: list[str], command: list[str], *, tab_label: str) -> None:
        self.calls.append(f"command:{title}")
        self.commands.append(command)
        self.tab_labels.append(tab_label)


class FakeConfigWorkflow:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.board_artifacts_result = True

    def run_remote_configurations_screen(self, _port: Any) -> None:
        self.calls.append("remote")

    def select_active_remote(self, _port: Any) -> None:
        self.calls.append("select-remote")

    def run_board_host_configurations_screen(self, _port: Any) -> None:
        self.calls.append("board")

    def select_active_board_host(self, _port: Any) -> None:
        self.calls.append("select-board")

    def run_project_configurations_screen(self, _port: Any) -> None:
        self.calls.append("project")

    def select_build_targets(self, _port: Any) -> None:
        self.calls.append("targets")

    def select_board_artifacts(self, _port: Any) -> bool:
        self.calls.append("board-artifacts")
        return self.board_artifacts_result


class FakeDialogWorkflow:
    def __init__(self) -> None:
        self.confirm_calls: list[Any] = []
        self.confirm_result = True
        self.confirm_results: list[bool] = []

    def run_confirm_dialog(self, _port: Any, content: Any, **_kwargs: Any) -> bool:
        self.confirm_calls.append(content)
        if self.confirm_results:
            return self.confirm_results.pop(0)
        return self.confirm_result


class FakeApp:
    def __init__(self, config: dict[str, Any]) -> None:
        self.config = config
        self.preflight_values: dict[str, str] = {}
        self.connection_state = "connected"
        self.board_connection_state = "connected"
        self.active_job = None
        self.board_job = None
        self.docker_image = "demo-image"
        self.build_params = {"ENABLE_ANDROID": "yes"}
        self.build_targets = "full_ufs.img.gz"
        self.board_artifacts = "boot_artifacts domd domu android_only.img.gz"
        self.workflow = FakeWorkflow()
        self.terminal_session = FakeTerminalSession()
        self.config_workflow = FakeConfigWorkflow()
        self.dialog_workflow = FakeDialogWorkflow()
        self.reload_config_calls = 0
        self.saved_configs: list[dict[str, Any]] = []
        self.dependencies = SimpleNamespace(save_config=lambda config: self.saved_configs.append(config))
        self.config_store = config_store(self.config, save=self.dependencies.save_config)
        self.status = ""
        self.menu_dirty = False
        self.main_full_redraw = False

    def command_workflow_service(self) -> FakeWorkflow:
        return self.workflow

    def terminal_session_controller(self) -> FakeTerminalSession:
        return self.terminal_session

    def config_workflow_controller(self) -> FakeConfigWorkflow:
        return self.config_workflow

    def dialog_workflow_controller(self) -> FakeDialogWorkflow:
        return self.dialog_workflow

    def reload_config_from_disk(self) -> None:
        self.reload_config_calls += 1

    def toggle_connection(self) -> None:
        return None

    def stop_running_preview(self, _slot: str) -> str:
        return "stop preview"

    def stop_running_command(self, _slot: str) -> None:
        return None

    def toggle_board_connection(self) -> None:
        return None

    def sync_screen(self) -> None:
        return None


class FakeMenuScreen:
    def __init__(self, keys: list[int]) -> None:
        self.keys = keys
        self.timeouts: list[int] = []

    def timeout(self, value: int) -> None:
        self.timeouts.append(value)

    def erase(self) -> None:
        return None

    def getmaxyx(self) -> tuple[int, int]:
        return (24, 100)

    def refresh(self) -> None:
        return None


class FakeMenuApp(FakeApp):
    def __init__(self, config: dict[str, Any], keys: list[int]) -> None:
        super().__init__(config)
        self.screen = FakeMenuScreen(keys)
        self.status = ""
        self.add_calls: list[tuple[int, int, str, int | None]] = []

    def add(self, *_args: Any) -> None:
        row = int(_args[0])
        col = int(_args[1])
        text = str(_args[2])
        attr = int(_args[3]) if len(_args) > 3 and isinstance(_args[3], int) else None
        self.add_calls.append((row, col, text, attr))

    def draw_box(self, *_args: Any) -> None:
        return None

    def read_key(self) -> int:
        return self.screen.keys.pop(0)

    def accent_attr(self) -> int:
        return 1

    def warn_attr(self) -> int:
        return 2

    def selected_warn_attr(self) -> int:
        return 5

    def selected_attr(self) -> int:
        return 3

    def disabled_attr(self) -> int:
        return 4


def _config(app_dir: Path) -> dict[str, Any]:
    return {
        "__config_path": str(app_dir / "config.json"),
        "state": {"build_settings": "state/build-settings.json"},
        "inventory": {"mapping_selection": str(app_dir / "mapping-selection.txt")},
        "local": {"project_dir": str(app_dir / "overlay")},
        "active_remote": "build",
        "remotes": [
            {
                "name": "build",
                "user": "builder",
                "host": "10.0.0.1",
                "projects_dir": "/mnt/projects",
            }
        ],
        "active_board_host": "board",
        "active_board": "board-1",
        "board_hosts": [
            {
                "name": "board",
                "user": "tester",
                "host": "10.0.0.2",
                "work_dir": "/srv/tftp/demo",
                "boards": [{"name": "board-1", "type": "gen5_x5h"}],
            }
        ],
        "active_project": "prod",
        "projects": [
            {
                "name": "prod",
                "project_dir": "meta-product",
                "local_project_dir": str(app_dir / "overlay"),
                "git_url": "https://example.invalid/prod.git",
                "git_ref": "main",
                "moulin_manifest": "product.yaml",
                "dockerfile": "doc/Dockerfile",
            }
        ],
    }


class MainMenuBuilderTests(unittest.TestCase):
    def test_camera_stream_action_opens_configured_url_in_default_browser(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            config = _config(app_dir)
            config["board_hosts"][0]["boards"][0]["camera_stream_url"] = (
                "https://camera.example/ironhide-1"
            )
            app = FakeApp(config)

            camera_item = next(
                item
                for item in builder.command_items.board_action_items(app)
                if item.label == "Open camera stream"
            )
            with patch("components.main_menu.src.commands.webbrowser.open", return_value=True) as opener:
                result = camera_item.handler(app)

            self.assertTrue(result)
            opener.assert_called_once_with("https://camera.example/ironhide-1")
            self.assertEqual(
                app.status,
                "Opened camera stream: https://camera.example/ironhide-1",
            )
            self.assertEqual(camera_item.group, "flashing / board")
            self.assertFalse(camera_item.confirm)
            board_labels = [
                item.label
                for item in builder.command_items.board_action_items(app)
                if item.group == "flashing / board"
            ]
            self.assertLess(
                board_labels.index("Open U-Boot console"),
                board_labels.index("Open camera stream"),
            )
            self.assertLess(
                board_labels.index("Open camera stream"),
                board_labels.index("Turn off board"),
            )

    def test_camera_stream_action_is_hidden_without_url(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))

            labels = [item.label for item in builder.command_items.board_action_items(app)]

            self.assertNotIn("Open camera stream", labels)

    def test_build_items_includes_main_workflow_groups(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )

            self.assertIsInstance(builder.command_items, items.MainMenuCommandItemsService)
            self.assertIsInstance(builder.setup_items, items.MainMenuSetupItemsService)

            menu_items = builder.build_items(FakeApp(_config(app_dir)))

            labels = [item.label for item in menu_items]
            self.assertIn("Build host configuration", labels)
            self.assertIn("Select build host", labels)
            self.assertIn("Copy mapped files to build host", labels)
            self.assertIn("Run product build", labels)
            self.assertIn("Incremental rebuild", labels)
            self.assertIn("Clean incremental build", labels)
            self.assertIn("Select board", labels)
            self.assertIn("Copy build artifacts", labels)
            self.assertIn("Sync mapped files", labels)
            self.assertNotIn("Analyze changed Yocto recipes", labels)
            self.assertNotIn("Clean impacted Yocto recipes", labels)
            self.assertNotIn("Rebuild impacted Yocto recipes", labels)
            build_host_labels = [item.label for item in menu_items if item.group == "build / build host"]
            docker_labels = [item.label for item in menu_items if item.group == "build / docker"]
            configuration_labels = [item.label for item in menu_items if item.group == "configuration"]
            build_labels = [item.label for item in menu_items if item.group == "build / build"]
            command_labels = [item.label for item in builder.command_items.build_items(FakeApp(_config(app_dir)))]
            self.assertEqual(
                command_labels[:4],
                [
                    "Open build host shell",
                    "Open build host git repo",
                    "Build Docker image",
                    "Update product",
                ],
            )
            self.assertEqual(
                build_host_labels,
                [
                    "Open build host shell",
                    "Open build host git repo",
                ],
            )
            self.assertEqual(
                docker_labels,
                [
                    "Build Docker image",
                ],
            )
            self.assertEqual(
                configuration_labels,
                [
                    "Build host configuration",
                    "Board host configuration",
                    "Project configuration",
                    "Settings",
                ],
            )
            self.assertEqual(
                build_labels,
                [
                    "Update product",
                    "Select build targets",
                    "Regenerate Moulin/Ninja",
                    "Run product build",
                ],
            )
            incremental_labels = [
                item.label
                for item in menu_items
                if item.group == "build / incremental build"
            ]
            self.assertEqual(
                incremental_labels,
                [
                    "Incremental rebuild",
                    "Clean incremental build",
                ],
            )
            cleanup_labels = [
                item.label
                for item in menu_items
                if item.group == "build / cleanup"
            ]
            self.assertEqual(
                cleanup_labels,
                [
                    "Clean-up BitBake server",
                    "Clean Moulin components",
                    "Clean project folder",
                ],
            )
            mapping_labels = [item.label for item in menu_items if item.group == "build / files mapping"]
            self.assertEqual(
                mapping_labels,
                [
                    "Copy mapped files to build host",
                    "Reset incremental build state",
                    "Sync mapped files",
                    "Open mapped workspace",
                ],
            )
            build_group_sequence = list(dict.fromkeys(
                item.group
                for item in menu_items
                if item.group.startswith("build / ")
            ))
            self.assertEqual(
                build_group_sequence,
                [
                    "build / build host",
                    "build / docker",
                    "build / build",
                    "build / incremental build",
                    "build / cleanup",
                    "build / files mapping",
                ],
            )
            self.assertIn("Select build host", [item.label for item in menu_items if item.group == "sessions / build host"])
            self.assertIn("Select board", [item.label for item in menu_items if item.group == "sessions / board host"])
            flashing_labels = [item.label for item in menu_items if item.group == "flashing / flashing"]
            flashing_configuration_labels = [item.label for item in menu_items if item.group == "flashing / configuration"]
            flashing_host_labels = [item.label for item in menu_items if item.group == "flashing / hosts"]
            board_labels = [item.label for item in menu_items if item.group == "flashing / board"]
            board_setup_labels = [item.label for item in menu_items if item.group == "flashing / board setup"]
            self.assertEqual(flashing_configuration_labels, [])
            self.assertEqual(flashing_labels[0], "Copy build artifacts")
            self.assertNotIn("Configure copied artifacts", flashing_labels)
            self.assertIn("Flash bootloaders (flash mode)", flashing_labels)
            self.assertIn("Flash bootloaders", flashing_labels)
            self.assertIn("Flash UFS image", flashing_labels)
            self.assertNotIn("Flash bootloaders from local file", flashing_labels)
            self.assertNotIn("Flash UFS image from local file", flashing_labels)
            self.assertEqual(flashing_host_labels, ["Open board host shell", "Open build host shell"])
            flashing_order = [
                (item.group, item.label)
                for item in menu_items
                if item.group.startswith("flashing / ")
            ]
            self.assertLess(
                flashing_order.index(("flashing / hosts", "Open board host shell")),
                flashing_order.index(("flashing / flashing", "Copy build artifacts")),
            )
            flashing_groups = [group for group, _label in flashing_order]
            collapsed_flashing_groups = [
                group
                for index, group in enumerate(flashing_groups)
                if index == 0 or group != flashing_groups[index - 1]
            ]
            self.assertEqual(collapsed_flashing_groups.count("flashing / flashing"), 1)
            self.assertEqual(
                collapsed_flashing_groups[-2:],
                ["flashing / flashing", "flashing / board setup"],
            )
            self.assertEqual(
                board_labels,
                [
                    "Restart board",
                    "Open board serial console",
                    "Open U-Boot console",
                    "Turn off board",
                ],
            )

            self.assertIn("Open board serial console", board_labels)
            self.assertIn("Open U-Boot console", board_labels)
            confirmations = {
                item.label: item.confirm
                for item in menu_items
                if item.group in {"flashing / hosts", "flashing / board"}
            }
            self.assertFalse(confirmations["Open board host shell"])
            self.assertFalse(confirmations["Open board serial console"])
            self.assertTrue(confirmations["Open U-Boot console"])
            self.assertIn("Restart board", board_labels)
            self.assertIn("Turn off board", board_labels)
            self.assertNotIn("Turn on board", board_labels)
            self.assertEqual(
                board_setup_labels,
                ["Apply U-Boot UFS env", "Inject invasive U-Boot parameters"],
            )
            self.assertNotIn("Stop current board command", flashing_labels)
            tftp_deploy_labels = [item.label for item in menu_items if item.group == "tftp/nfs / deploy artifacts"]
            tftp_control_labels = [item.label for item in menu_items if item.group == "tftp/nfs / board control"]
            tftp_setup_labels = [item.label for item in menu_items if item.group == "tftp/nfs / board setup"]
            tftp_workspace_labels = [item.label for item in menu_items if item.group == "tftp/nfs / tftp/nfs workspace"]
            dom0_workspace_labels = [item.label for item in menu_items if item.group == "tftp/nfs / dom0 initramfs workspace"]
            tftp_remote_labels = [item.label for item in menu_items if item.group == "tftp/nfs / open remote roots"]
            tftp_labels = [item.label for item in menu_items if item.group.startswith("tftp/nfs / ")]
            self.assertIn("Deploy full TFTP/NFS set", tftp_deploy_labels)
            self.assertNotIn("Stop current board command", tftp_control_labels)
            self.assertEqual(
                tftp_workspace_labels,
                [
                    "Pull TFTP/NFS workspace",
                    "Push TFTP/NFS workspace",
                    "Open local TFTP workspace",
                    "Open local NFS workspace",
                ],
            )
            self.assertEqual(
                dom0_workspace_labels,
                [
                    "Pull Dom0 initramfs workspace",
                    "Push Dom0 initramfs workspace",
                    "Open local Dom0 initramfs workspace",
                ],
            )
            self.assertEqual(tftp_remote_labels, ["Open remote TFTP root", "Open remote NFS root"])
            self.assertEqual(
                tftp_setup_labels,
                [
                    "Install NFS deploy helper",
                    "Apply U-Boot network env",
                ],
            )
            self.assertEqual(
                tftp_labels,
                [
                    "Deploy TFTP boot artifacts",
                    "Deploy DomD NFS rootfs",
                    "Deploy DomU NFS rootfs",
                    "Deploy Android image to NFS",
                    "Unpack Android image on NFS",
                    "Deploy full TFTP/NFS set",
                    "Pull TFTP/NFS workspace",
                    "Push TFTP/NFS workspace",
                    "Open local TFTP workspace",
                    "Open local NFS workspace",
                    "Pull Dom0 initramfs workspace",
                    "Push Dom0 initramfs workspace",
                    "Open local Dom0 initramfs workspace",
                    "Install NFS deploy helper",
                    "Apply U-Boot network env",
                    "Open remote TFTP root",
                    "Open remote NFS root",
                ],
            )

    def test_moulin_target_cleanup_runs_ninja_clean_for_selected_targets(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            manifest_text = "\n".join(
                [
                    "min_ver: '1.0'",
                    "images:",
                    "  full:",
                    "    desc: Full image",
                    "  full_ufs:",
                    "    desc: Full UFS image",
                ]
            )
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: manifest_text,
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))
            builder.command_items.select_moulin_clean_targets = (
                lambda _app, _targets: ["full.img.gz", "full_ufs.img.gz"]
            )

            result = builder.command_items.run_moulin_target_clean(app)

            self.assertEqual(result, 0)
            self.assertEqual(app.reload_config_calls, 1)
            self.assertEqual(len(app.dialog_workflow.confirm_calls), 1)
            title, commands = app.workflow.command_calls[0]
            self.assertEqual(title, "Clean Moulin targets")
            self.assertEqual(len(commands), 1)
            script = commands[0][-1]
            self.assertNotIn("ninja -t clean", script)
            self.assertIn("invalidate Moulin output", script)
            self.assertIn("image=${target%.gz}", script)
            self.assertIn("for target in full.img.gz full_ufs.img.gz", script)

    def test_moulin_target_cleanup_includes_configured_target_missing_from_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "min_ver: '1.0'\n",
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))
            app.build_targets = "custom-output"

            targets = builder.command_items.cleanable_moulin_targets(app)

            self.assertEqual(
                targets,
                [{"target": "custom-output", "source": "project selection", "desc": "Configured build target"}],
            )

    def test_moulin_target_cleanup_selector_supports_multiple_targets(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            app = FakeMenuApp(_config(app_dir), [ord(" "), curses.KEY_DOWN, ord(" "), 10])
            targets = [
                {"target": "full.img.gz", "source": "manifest", "desc": "Full image"},
                {"target": "full_ufs.img.gz", "source": "manifest", "desc": "Full UFS image"},
            ]

            selected = builder.command_items.select_moulin_clean_targets(app, targets)

            self.assertEqual(selected, ["full.img.gz", "full_ufs.img.gz"])
            self.assertEqual(app.screen.timeouts, [-1, 250])

    def test_local_artifact_actions_persist_the_last_selected_directory(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            selected_dir = app_dir / "downloads" / "release"
            selected_dir.mkdir(parents=True)
            image = selected_dir / "full_ufs.img.gz"
            image.write_bytes(b"image")
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))
            with patch(
                "components.main_menu.src.commands.ui_file_picker_api.select_local_file",
                side_effect=[image, None],
            ) as picker:
                builder.command_items.run_local_artifact_flash(app, "flash_ufs_image")
                restarted_config = json.loads(json.dumps(app.config))
                restarted_app = FakeApp(restarted_config)
                rebuilt = items.main_menu_builder(
                    app_dir=app_dir,
                    default_config_path=app_dir / "config.json",
                    default_dockerfile="doc/Dockerfile",
                    default_moulin_manifest="product.yaml",
                    flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                    xt_imager_tool=app_dir / "xt-imager.py",
                    remote_read_project_file=lambda *_args, **_kwargs: "",
                    manifest_cache={},
                )
                rebuilt.command_items.run_local_artifact_flash(restarted_app, "flash_single_ipl")

            self.assertEqual(picker.call_args_list[1].kwargs["initial_directory"], selected_dir)
            self.assertEqual(app.config["ui"]["local_artifact_directory"], str(selected_dir))
            self.assertTrue(app.saved_configs)

    def test_flash_source_menu_selects_local_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            app = FakeMenuApp(_config(app_dir), [curses.KEY_DOWN, 10])

            source = builder.command_items.select_artifact_source(app, title="Flash UFS image")

            self.assertEqual(source, "local_file")
            self.assertEqual(app.screen.timeouts, [-1, 1000])
            rendered_text = "\n".join(call[2].strip() for call in app.add_calls)
            self.assertIn("1. Board host artifact", rendered_text)
            self.assertNotIn("1. Build host", rendered_text)

    def test_cancelling_file_picker_returns_to_source_menu(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            app = FakeMenuApp(_config(app_dir), [curses.KEY_DOWN, 10, ord("q")])

            with patch(
                "components.main_menu.src.commands.ui_file_picker_api.select_local_file",
                return_value=None,
            ) as picker:
                builder.command_items.run_artifact_source_flash(app, "flash_ufs_image", "Flash UFS image")

            picker.assert_called_once()
            self.assertEqual(app.status, "Flash UFS image: source selection cancelled")
            self.assertEqual(app.screen.timeouts, [-1, 1000, -1, 1000])

    def test_board_host_part_selection_escape_returns_to_source_menu(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))

            with patch.object(
                builder.command_items,
                "select_artifact_source",
                side_effect=["board_host", None],
            ) as source_menu, patch.object(
                builder.command_items,
                "run_board_action",
                return_value=main_menu_commands.LOCAL_ARTIFACT_BACK,
            ):
                builder.command_items.run_artifact_source_flash(
                    app, "flash_single_ipl", "Flash bootloaders"
                )

            self.assertEqual(source_menu.call_count, 2)

    def test_local_part_selection_escape_returns_to_file_picker(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            archive = app_dir / "boot-artifacts.tar.gz"
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            app = FakeMenuApp(_config(app_dir), [])

            with patch(
                "components.main_menu.src.commands.ui_file_picker_api.select_local_file",
                side_effect=[archive, None],
            ) as picker, patch.object(
                builder.command_items.board_command_workflow,
                "local_artifact_parts",
                return_value=[SimpleNamespace(part_id="ipl.srec", label="ipl.srec", detail="UFS 0x0")],
            ), patch.object(
                builder.command_items,
                "select_artifact_parts",
                return_value=None,
            ):
                result = builder.command_items.run_local_artifact_flash(app, "flash_single_ipl")

            self.assertIs(result, main_menu_commands.LOCAL_ARTIFACT_BACK)
            self.assertEqual(picker.call_count, 2)

    def test_session_select_items_become_add_items_when_no_hosts_exist(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            cfg = _config(app_dir)
            cfg["remotes"] = []
            cfg["board_hosts"] = []
            app = FakeApp(cfg)
            menu_items = builder.setup_items.build_items(app)

            build_item = next(item for item in menu_items if item.label == "Add build host")
            board_item = next(item for item in menu_items if item.label == "Configure board hosts")

            build_item.handler(app)
            board_item.handler(app)

            self.assertEqual(app.config_workflow.calls, ["remote", "board"])

    def test_build_items_does_not_read_remote_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            remote_reads: list[str] = []

            def read_remote_manifest(_config: dict[str, Any], path: str) -> str:
                remote_reads.append(path)
                return ""

            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=read_remote_manifest,
                manifest_cache={},
            )

            builder.build_items(FakeApp(_config(app_dir)))

            self.assertEqual(remote_reads, [])

    def test_build_command_handler_uses_command_workflow_service(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))
            menu_items = builder.build_items(app)
            build_item = next(item for item in menu_items if item.label == "Run product build")

            build_item.handler(app)

            self.assertEqual(app.reload_config_calls, 1)
            title, commands = app.workflow.command_calls[0]
            self.assertEqual(title, "Run product build")
            self.assertIn("ninja full_ufs.img.gz", commands[0][-1])
            self.assertIn("mark_runtime_mapping_build_applied", commands[-1][-1])
            self.assertEqual(app.workflow.command_options[0], {})
            self.assertEqual(app.workflow.build_calls, [])

    def test_build_tab_target_selector_delegates_to_config_workflow(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))
            menu_items = builder.build_items(app)
            target_item = next(item for item in menu_items if item.label == "Select build targets")

            self.assertEqual(target_item.preview(app), "Current build targets: full_ufs.img.gz")
            target_item.handler(app)

            self.assertEqual(app.config_workflow.calls, ["targets"])
            self.assertEqual(app.workflow.build_calls, [])
            self.assertEqual(app.workflow.command_calls, [])

    def test_incremental_handler_runs_selected_component_builds_then_product_build(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            manifest_text = "\n".join(
                [
                    "min_ver: '1.0'",
                    "variables:",
                    "  DOM0_IMAGE: core-image-thin-initramfs",
                    "  DOMD_IMAGE: rcar-image-adas",
                    "components:",
                    "  dom0:",
                    "    builder:",
                    "      type: yocto",
                    "      build_target: '%{DOM0_IMAGE}'",
                    "  domd:",
                    "    builder:",
                    "      type: yocto",
                    "      build_target: '%{DOMD_IMAGE}'",
                    "  doma_kernel:",
                    "    build-dir: android_kernel",
                    "    builder:",
                    "      type: bazel",
                    "      tool: tools/bazel",
                    "      command: run",
                    "      args:",
                    "        - --verbose_failures",
                    "      target: '//common-modules/xen-virtual-device:xen_virtual_device_aarch64_dist'",
                    "      target-patterns:",
                    "        - '--destdir=../android/out/android_kernel/deploy/common-modules/xen-virtual-device/xen_virtual_device_aarch64'",
                    "      target_images:",
                    "        - '../android/out/android_kernel/deploy/common-modules/xen-virtual-device/xen_virtual_device_aarch64/Image'",
                    "  doma:",
                    "    builder:",
                    "      type: android",
                    "  boot_artifacts:",
                    "    builder:",
                    "      type: custom_script",
                ]
            )
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: manifest_text,
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))
            command_items = builder.command_items.build_items(app)
            builder.command_items.select_incremental_component_names = lambda _app, _components: [
                "domd",
                "doma_kernel",
                "doma",
                "boot_artifacts",
            ]
            yocto_item = next(item for item in command_items if item.label == "Clean incremental build")

            yocto_item.handler(app)

            self.assertEqual(app.reload_config_calls, 1)
            title, commands = app.workflow.command_calls[0]
            self.assertEqual(title, "Clean incremental build")
            self.assertEqual(len(commands), 5)
            self.assertIn('ACTION = "clean"', commands[0][-1])
            self.assertIn('TARGETS = "rcar-image-adas".strip()', commands[0][-1])
            self.assertNotIn('TARGETS = "full_ufs.img.gz"', commands[0][-1])
            self.assertIn('IMAGE_RECIPES = ""', commands[0][-1])
            self.assertIn('BUILD_DIRS = "yocto/build-domd"', commands[0][-1])
            self.assertIn('ALLOW_EMPTY = "1" == "1"', commands[0][-1])
            self.assertIn("moulin product.yaml", commands[1][-1])
            self.assertIn(
                "tools/bazel --max_idle_secs=1 build //common-modules/xen-virtual-device:xen_virtual_device_aarch64/.config",
                commands[2][-1],
            )
            self.assertIn("TARGETS = [", commands[3][-1])
            self.assertIn("doma_kernel", commands[3][-1])
            self.assertIn("bazel_build", commands[3][-1])
            self.assertIn("doma", commands[3][-1])
            self.assertIn("android_build", commands[3][-1])
            self.assertIn("boot_artifacts", commands[3][-1])
            self.assertIn('subprocess.Popen(["ninja", *TARGETS])', commands[3][-1])
            self.assertIn("marked mapped-file changes as applied by build", commands[4][-1])
            settings_path = app_dir / "state" / "build-settings.json"
            self.assertEqual(
                json.loads(settings_path.read_text(encoding="utf-8"))["incremental_components"],
                ["domd", "doma_kernel", "doma", "boot_artifacts"],
            )

    def test_incremental_rebuild_skips_yocto_clean(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            manifest_text = "\n".join(
                [
                    "min_ver: '1.0'",
                    "components:",
                    "  dom0:",
                    "    build-dir: yocto",
                    "    builder:",
                    "      type: yocto",
                    "      work_dir: build-dom0",
                    "      build_target: core-image-thin-initramfs",
                ]
            )
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: manifest_text,
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))
            command_items = builder.command_items.build_items(app)
            builder.command_items.select_incremental_component_names = lambda _app, _components: ["dom0"]
            incremental_item = next(item for item in command_items if item.label == "Incremental rebuild")

            incremental_item.handler(app)

            title, commands = app.workflow.command_calls[0]
            command_text = "\n".join(command[-1] for command in commands if command)
            self.assertEqual(title, "Incremental rebuild")
            self.assertEqual(app.dialog_workflow.confirm_calls, [])
            self.assertNotIn('ACTION = "clean"', command_text)
            self.assertIn("moulin product.yaml", commands[0][-1])
            self.assertIn("ninja dom0", commands[-2][-1])
            self.assertIn("marked mapped-file changes as applied by build", commands[-1][-1])

    def test_incremental_rebuild_invalidates_and_builds_selected_moulin_output(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            manifest_text = "\n".join(
                [
                    "min_ver: '1.0'",
                    "components:",
                    "  doma:",
                    "    builder:",
                    "      type: android",
                    "images:",
                    "  full_ufs:",
                    "    desc: Full UFS image",
                ]
            )
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: manifest_text,
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))
            builder.command_items.select_incremental_component_names = lambda _app, scope: [
                "doma",
                next(str(item["name"]) for item in scope if item["name"] == "moulin-target:full_ufs.img.gz"),
            ]
            incremental_item = next(
                item for item in builder.command_items.build_items(app) if item.label == "Incremental rebuild"
            )

            incremental_item.handler(app)

            title, commands = app.workflow.command_calls[0]
            self.assertEqual(title, "Incremental rebuild")
            self.assertEqual(len(app.dialog_workflow.confirm_calls), 1)
            self.assertIn("moulin product.yaml", commands[0][-1])
            self.assertIn("invalidate Moulin output", commands[1][-1])
            self.assertIn("for target in full_ufs.img.gz", commands[1][-1])
            self.assertIn("TARGETS = [", commands[2][-1])
            self.assertIn("doma", commands[2][-1])
            self.assertIn("full_ufs.img.gz", commands[2][-1])
            self.assertIn("marked mapped-file changes as applied by build", commands[3][-1])
            self.assertEqual(
                runtime_api.load_runtime_incremental_components(app.config, app_dir),
                ["doma", "moulin-target:full_ufs.img.gz"],
            )

    def test_incremental_handler_limits_yocto_scan_to_selected_component_build_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            manifest_text = "\n".join(
                [
                    "min_ver: '1.0'",
                    "components:",
                    "  dom0:",
                    "    build-dir: yocto",
                    "    builder:",
                    "      type: yocto",
                    "      work_dir: build-dom0",
                    "      build_target: core-image-thin-initramfs",
                    "  domd:",
                    "    build-dir: yocto",
                    "    builder:",
                    "      type: yocto",
                    "      work_dir: build-domd",
                    "      build_target: rcar-image-adas",
                ]
            )
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: manifest_text,
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))
            command_items = builder.command_items.build_items(app)
            builder.command_items.select_incremental_component_names = lambda _app, _components: ["dom0"]
            yocto_item = next(item for item in command_items if item.label == "Clean incremental build")

            yocto_item.handler(app)

            _title, commands = app.workflow.command_calls[0]
            self.assertIn('TARGETS = "core-image-thin-initramfs".strip()', commands[0][-1])
            self.assertIn('IMAGE_RECIPES = ""', commands[0][-1])
            self.assertIn('BUILD_DIRS = "yocto/build-dom0"', commands[0][-1])
            self.assertNotIn("yocto/build-domd", commands[0][-1])

    def test_incremental_yocto_clean_cancel_skips_build(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            manifest_text = "\n".join(
                [
                    "min_ver: '1.0'",
                    "components:",
                    "  dom0:",
                    "    build-dir: yocto",
                    "    builder:",
                    "      type: yocto",
                    "      work_dir: build-dom0",
                    "      build_target: core-image-thin-initramfs",
                ]
            )
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: manifest_text,
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))
            app.dialog_workflow.confirm_result = False
            builder.command_items.select_incremental_component_names = lambda _app, _components: ["dom0"]
            incremental_item = next(item for item in builder.command_items.build_items(app) if item.label == "Clean incremental build")

            incremental_item.handler(app)

            self.assertEqual(len(app.dialog_workflow.confirm_calls), 1)
            self.assertEqual(app.dialog_workflow.confirm_calls[0].subject, "Clean impacted Yocto recipes")
            self.assertEqual(app.workflow.command_calls, [])
            self.assertEqual(app.status, "Clean incremental build cancelled")

    def test_incremental_clean_includes_image_recipe_when_mapped_content_changed(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            local_base = app_dir / "overlay"
            layer = local_base / "layers/meta-xt-dom0-gen5"
            layer.mkdir(parents=True)
            recipe = layer / "dom0.bbappend"
            recipe.write_text("old\n", encoding="utf-8")
            manifest_text = "\n".join(
                [
                    "min_ver: '1.0'",
                    "components:",
                    "  dom0:",
                    "    build-dir: yocto",
                    "    builder:",
                    "      type: yocto",
                    "      work_dir: build-dom0",
                    "      build_target: core-image-thin-initramfs",
                ]
            )
            config = _config(app_dir)
            config["state"] = {"build_settings": str(app_dir / "state/build-settings.json")}
            project = config["projects"][0]
            project["mappings"] = [
                {
                    "name": "layers-meta-xt-dom0-gen5",
                    "role": "dom0",
                    "remote": "layers/meta-xt-dom0-gen5",
                    "local": "layers/meta-xt-dom0-gen5",
                    "kind": "directory",
                    "push": True,
                }
            ]
            project["active_mappings"] = ["layers-meta-xt-dom0-gen5"]
            runtime_api.save_runtime_mapping_snapshot(config, app_dir, project["mappings"])
            runtime_api.mark_runtime_mapping_build_applied(config, app_dir, project["mappings"])
            recipe.write_text("new\n", encoding="utf-8")
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: manifest_text,
                manifest_cache={},
            )
            app = FakeApp(config)

            commands = builder.command_items.incremental_product_build_commands(app, selected_names=["dom0"], clean_yocto=True)

            self.assertIn('IMAGE_RECIPES = "core-image-thin-initramfs"', commands[0][-1])
            self.assertIn('USE_CHANGED_FILES = "1" == "1"', commands[0][-1])

    def test_incremental_clean_skips_image_recipe_after_unchanged_copy_baseline(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            local_base = app_dir / "overlay"
            layer = local_base / "layers/meta-xt-dom0-gen5"
            layer.mkdir(parents=True)
            (layer / "dom0.bbappend").write_text("same\n", encoding="utf-8")
            manifest_text = "\n".join(
                [
                    "min_ver: '1.0'",
                    "components:",
                    "  dom0:",
                    "    build-dir: yocto",
                    "    builder:",
                    "      type: yocto",
                    "      work_dir: build-dom0",
                    "      build_target: core-image-thin-initramfs",
                ]
            )
            config = _config(app_dir)
            config["state"] = {"build_settings": str(app_dir / "state/build-settings.json")}
            project = config["projects"][0]
            project["mappings"] = [
                {
                    "name": "layers-meta-xt-dom0-gen5",
                    "role": "dom0",
                    "remote": "layers/meta-xt-dom0-gen5",
                    "local": "layers/meta-xt-dom0-gen5",
                    "kind": "directory",
                    "push": True,
                }
            ]
            project["active_mappings"] = ["layers-meta-xt-dom0-gen5"]
            runtime_api.save_runtime_mapping_snapshot(config, app_dir, project["mappings"])
            runtime_api.mark_runtime_mapping_build_applied(config, app_dir, project["mappings"])
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: manifest_text,
                manifest_cache={},
            )
            app = FakeApp(config)

            commands = builder.command_items.incremental_product_build_commands(app, selected_names=["dom0"], clean_yocto=True)

            self.assertIn('TARGETS = "core-image-thin-initramfs".strip()', commands[0][-1])
            self.assertIn('IMAGE_RECIPES = ""', commands[0][-1])
            self.assertIn('CHANGED_FILES = json.loads(base64.b64decode("W10=")', commands[0][-1])

    def test_incremental_selector_prefers_stored_selection_over_auto_selection(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            manifest_text = "\n".join(
                [
                    "min_ver: '1.0'",
                    "components:",
                    "  dom0:",
                    "    build-dir: yocto",
                    "    builder:",
                    "      type: yocto",
                    "      work_dir: build-dom0",
                    "      build_target: core-image-thin-initramfs",
                    "  domd:",
                    "    build-dir: yocto",
                    "    builder:",
                    "      type: yocto",
                    "      work_dir: build-domd",
                    "      build_target: rcar-image-adas",
                    "  domu:",
                    "    build-dir: yocto",
                    "    builder:",
                    "      type: yocto",
                    "      work_dir: build-domu",
                    "      build_target: core-image-minimal",
                ]
            )
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: manifest_text,
                manifest_cache={},
            )
            app = FakeMenuApp(_config(app_dir), [10])
            runtime_api.save_runtime_incremental_components(app.config, app_dir, ["dom0"])
            builder.command_items.incremental_change_state = lambda _app, _components: {
                "mappings": ["layers-meta-xt-domd-gen5"],
                "components": ["domd", "domu"],
            }

            selected = builder.command_items.select_incremental_component_names(
                app,
                builder.command_items.incremental_components(app),
            )

            self.assertEqual(selected, ["dom0"])

    def test_incremental_selector_leaves_moulin_outputs_disabled_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            manifest_text = "\n".join(
                [
                    "min_ver: '1.0'",
                    "components:",
                    "  doma:",
                    "    builder:",
                    "      type: android",
                    "images:",
                    "  full_ufs:",
                    "    desc: Full UFS image",
                ]
            )
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: manifest_text,
                manifest_cache={},
            )
            app = FakeMenuApp(_config(app_dir), [10])
            components = builder.command_items.incremental_components(app)
            scope = builder.command_items.incremental_build_scope(app, components)

            selected = builder.command_items.select_incremental_component_names(app, scope)

            self.assertEqual(selected, ["doma"])
            self.assertIn("moulin-target:full_ufs.img.gz", [str(item["name"]) for item in scope])
            self.assertNotIn("moulin-target:doma", [str(item["name"]) for item in scope])

    def test_incremental_selector_restores_stored_moulin_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            manifest_text = "\n".join(
                [
                    "min_ver: '1.0'",
                    "components:",
                    "  doma:",
                    "    builder:",
                    "      type: android",
                    "images:",
                    "  full_ufs:",
                    "    desc: Full UFS image",
                ]
            )
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: manifest_text,
                manifest_cache={},
            )
            app = FakeMenuApp(_config(app_dir), [10])
            runtime_api.save_runtime_incremental_components(
                app.config,
                app_dir,
                ["doma", "moulin-target:full_ufs.img.gz"],
            )
            scope = builder.command_items.incremental_build_scope(
                app,
                builder.command_items.incremental_components(app),
            )

            selected = builder.command_items.select_incremental_component_names(app, scope)

            self.assertEqual(selected, ["doma", "moulin-target:full_ufs.img.gz"])

    def test_incremental_selector_ignores_missing_stored_items_before_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            manifest_text = "\n".join(
                [
                    "min_ver: '1.0'",
                    "components:",
                    "  doma:",
                    "    builder:",
                    "      type: android",
                ]
            )
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: manifest_text,
                manifest_cache={},
            )
            app = FakeMenuApp(_config(app_dir), [10])
            runtime_api.save_runtime_incremental_components(
                app.config,
                app_dir,
                ["removed-component", "moulin-target:removed.img.gz"],
            )
            scope = builder.command_items.incremental_build_scope(
                app,
                builder.command_items.incremental_components(app),
            )

            selected = builder.command_items.select_incremental_component_names(app, scope)

            self.assertEqual(selected, ["doma"])

    def test_incremental_handler_ignores_android_components_when_android_is_disabled(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            manifest_text = "\n".join(
                [
                    "min_ver: '1.0'",
                    "components:",
                    "  domu:",
                    "    builder:",
                    "      type: yocto",
                    "      build_target: rcar-image-adas",
                    "  doma_kernel:",
                    "    build-dir: android_kernel",
                    "    builder:",
                    "      type: bazel",
                    "      target: //common-modules/xen-virtual-device:xen_virtual_device_aarch64_dist",
                    "  doma:",
                    "    builder:",
                    "      type: android",
                ]
            )
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: manifest_text,
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))
            app.build_params = {"ENABLE_ANDROID": "no"}
            app.build_targets = "boot_artifacts"
            command_items = builder.command_items.build_items(app)
            builder.command_items.select_incremental_component_names = lambda _app, _components: [
                "domu",
                "doma_kernel",
                "doma",
            ]
            yocto_item = next(item for item in command_items if item.label == "Clean incremental build")

            yocto_item.handler(app)

            _title, commands = app.workflow.command_calls[0]
            command_text = "\n".join(command[-1] for command in commands if command)
            self.assertIn('IMAGE_RECIPES = ""', command_text)
            self.assertNotIn("tools/bazel", command_text)
            self.assertNotIn("ninja doma", command_text)
            self.assertNotIn("ninja doma_kernel", command_text)

    def test_incremental_handler_reconfigures_bazel_for_changed_config_mapping(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            local_base = app_dir / "overlay"
            config_path = local_base / "android_kernel/common/drivers/firmware/arm_scmi/transports/Kconfig"
            config_path.parent.mkdir(parents=True)
            config_path.write_text("default y\n", encoding="utf-8")
            config = _config(app_dir)
            config["state"] = {"build_settings": str(app_dir / "state/build-settings.json")}
            project = config["projects"][0]
            project["mappings"] = [
                {
                    "name": "android-kernel-scmi-virtio-kconfig",
                    "role": "android-kernel-scmi-virtio-kconfig",
                    "remote": "android_kernel/common/drivers/firmware/arm_scmi/transports/Kconfig",
                    "local": "android_kernel/common/drivers/firmware/arm_scmi/transports/Kconfig",
                    "kind": "file",
                    "push": True,
                }
            ]
            project["active_mappings"] = ["android-kernel-scmi-virtio-kconfig"]
            runtime_api.save_runtime_mapping_snapshot(config, app_dir, project["mappings"])
            config_path.write_text("default n\n", encoding="utf-8")
            manifest_text = "\n".join(
                [
                    "min_ver: '1.0'",
                    "components:",
                    "  doma_kernel:",
                    "    build-dir: android_kernel",
                    "    builder:",
                    "      type: bazel",
                    "      command: run",
                    "      target: '//common-modules/xen-virtual-device:xen_virtual_device_aarch64_dist'",
                    "      target-patterns:",
                    "        - '--destdir=../android/out/android_kernel/deploy/common-modules/xen-virtual-device/xen_virtual_device_aarch64'",
                    "      target_images:",
                    "        - '../android/out/android_kernel/deploy/common-modules/xen-virtual-device/xen_virtual_device_aarch64/Image'",
                    "  doma:",
                    "    builder:",
                    "      type: android",
                ]
            )
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: manifest_text,
                manifest_cache={},
            )
            app = FakeApp(config)
            command_items = builder.command_items.build_items(app)
            builder.command_items.select_incremental_component_names = lambda _app, _components: ["doma_kernel", "doma"]
            yocto_item = next(item for item in command_items if item.label == "Clean incremental build")

            yocto_item.handler(app)

            self.assertEqual(app.dialog_workflow.confirm_calls, [])
            _title, commands = app.workflow.command_calls[0]
            self.assertEqual(len(commands), 4)
            command_text = "\n".join(command[-1] for command in commands if command)
            self.assertNotIn('ACTION = "clean"', command_text)
            self.assertIn("moulin product.yaml", commands[0][-1])
            self.assertIn(
                "tools/bazel --max_idle_secs=1 build //common-modules/xen-virtual-device:xen_virtual_device_aarch64/.config",
                commands[1][-1],
            )
            self.assertIn("TARGETS = [", commands[2][-1])
            self.assertIn("doma_kernel", commands[2][-1])
            self.assertIn("bazel_build", commands[2][-1])
            self.assertIn("doma", commands[2][-1])
            self.assertIn("android_build", commands[2][-1])
            self.assertIn("marked mapped-file changes as applied by build", commands[3][-1])

    def test_incremental_handler_skips_yocto_impact_without_selected_yocto_component(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            manifest_text = "\n".join(
                [
                    "min_ver: '1.0'",
                    "components:",
                    "  doma:",
                    "    builder:",
                    "      type: android",
                ]
            )
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: manifest_text,
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))
            command_items = builder.command_items.build_items(app)
            builder.command_items.select_incremental_component_names = lambda _app, _components: ["doma"]
            yocto_item = next(item for item in command_items if item.label == "Clean incremental build")

            yocto_item.handler(app)

            self.assertEqual(app.reload_config_calls, 1)
            self.assertEqual(app.dialog_workflow.confirm_calls, [])
            _title, commands = app.workflow.command_calls[0]
            self.assertEqual(len(commands), 3)
            command_text = "\n".join(command[-1] for command in commands if command)
            self.assertNotIn('ACTION = "clean"', command_text)
            self.assertNotIn("Scanning available recipes", command_text)
            self.assertIn("moulin product.yaml", commands[0][-1])
            self.assertIn("TARGETS = [", commands[1][-1])
            self.assertIn("doma", commands[1][-1])
            self.assertIn("android_build", commands[1][-1])
            self.assertIn("marked mapped-file changes as applied by build", commands[2][-1])

    def test_incremental_handler_runs_custom_script_target(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            manifest_text = "\n".join(
                [
                    "min_ver: '1.0'",
                    "components:",
                    "  boot_artifacts:",
                    "    builder:",
                    "      type: custom_script",
                ]
            )
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: manifest_text,
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))
            components = builder.command_items.incremental_components(app)
            builder.command_items.select_incremental_component_names = lambda _app, _components: ["boot_artifacts"]
            incremental_item = next(item for item in builder.command_items.build_items(app) if item.label == "Incremental rebuild")

            incremental_item.handler(app)

            self.assertEqual(components[0]["name"], "boot_artifacts")
            self.assertTrue(components[0]["supported"])
            _title, commands = app.workflow.command_calls[0]
            self.assertIn("ninja boot_artifacts", commands[-2][-1])
            self.assertIn("marked mapped-file changes as applied by build", commands[-1][-1])

    def test_reset_incremental_build_state_handler_runs_local_reset(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))
            reset_item = next(item for item in builder.command_items.build_items(app) if item.label == "Reset incremental build state")

            reset_item.handler(app)

            self.assertEqual(app.reload_config_calls, 1)
            title, commands = app.workflow.command_calls[0]
            self.assertEqual(title, "Reset incremental build state")
            self.assertEqual(len(commands), 1)
            self.assertIn("reset_runtime_mapping_state", commands[0][-1])
            self.assertIn("queued local workspace changes", commands[0][-1])

    def test_bitbake_cleanup_uses_popup_confirm(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            manifest_text = "\n".join(
                [
                    "min_ver: '1.0'",
                    "components:",
                    "  dom0:",
                    "    build-dir: yocto",
                    "    builder:",
                    "      type: yocto",
                    "      work_dir: build-dom0",
                    "      build_target: core-image-thin-initramfs",
                ]
            )
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: manifest_text,
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))
            cleanup_item = next(item for item in builder.command_items.build_items(app) if item.label == "Clean-up BitBake server")

            cleanup_item.handler(app)

            self.assertEqual(len(app.dialog_workflow.confirm_calls), 1)
            self.assertEqual(app.dialog_workflow.confirm_calls[0].subject, "Clean-up BitBake server")
            self.assertEqual(app.workflow.build_calls[0]["title"], "Clean-up BitBake server")

    def test_bitbake_cleanup_cancel_skips_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))
            app.dialog_workflow.confirm_result = False
            cleanup_item = next(item for item in builder.command_items.build_items(app) if item.label == "Clean-up BitBake server")

            cleanup_item.handler(app)

            self.assertEqual(len(app.dialog_workflow.confirm_calls), 1)
            self.assertEqual(app.workflow.build_calls, [])
            self.assertEqual(app.status, "Clean-up BitBake server cancelled")

    def test_component_clean_popup_cancel_returns_to_component_selection(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            manifest_text = "\n".join(
                [
                    "min_ver: '1.0'",
                    "components:",
                    "  domd:",
                    "    builder:",
                    "      type: yocto",
                    "      build_target: rcar-image-adas",
                    "      target_images:",
                    "        - yocto/build-domd/tmp/deploy/images/x5h/rcar-image-adas.ext4",
                    "  domu:",
                    "    builder:",
                    "      type: yocto",
                    "      build_target: domu-image",
                    "      target_images:",
                    "        - yocto/build-domu/tmp/deploy/images/x5h/domu-image.ext4",
                ]
            )
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: manifest_text,
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))
            app.dialog_workflow.confirm_results = [False, True]
            command_items = builder.command_items.build_items(app)
            builder.command_items.select_component_clean_action = lambda _app: {
                "mode": "artifacts",
                "dry_run": False,
            }
            selections = iter([["domd"], ["domu"]])
            builder.command_items.select_incremental_component_names = lambda _app, _components, **_kwargs: next(selections)
            captured_clean: list[dict[str, Any]] = []
            builder.command_items.component_clean_commands = lambda _app, *, selected_names, mode, dry_run: (
                captured_clean.append({"selected_names": selected_names, "mode": mode, "dry_run": dry_run}) or [["clean"]]
            )
            clean_item = next(item for item in command_items if item.label == "Clean Moulin components")

            self.assertFalse(clean_item.confirm)
            clean_item.handler(app)

            self.assertEqual(app.reload_config_calls, 1)
            self.assertEqual(len(app.dialog_workflow.confirm_calls), 2)
            self.assertEqual(app.workflow.command_calls[0][0], "Clean components (artifacts)")
            self.assertEqual(captured_clean, [{"selected_names": ["domu"], "mode": "artifacts", "dry_run": False}])

    def test_artifact_cleanup_supports_android_and_custom_script_targets(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            manifest_text = "\n".join(
                [
                    "min_ver: '1.0'",
                    "components:",
                    "  doma:",
                    "    builder:",
                    "      type: android",
                    "  boot_artifacts:",
                    "    builder:",
                    "      type: custom_script",
                ]
            )
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: manifest_text,
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))

            cleanable = builder.command_items.cleanable_components(app, mode="artifacts")

            self.assertEqual(
                [(component["name"], component["builder_type"], component["supported"]) for component in cleanable],
                [("doma", "android", True), ("boot_artifacts", "custom_script", True)],
            )

    def test_directory_cleanup_uses_manifest_build_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            manifest_text = "\n".join(
                [
                    "min_ver: '1.0'",
                    "components:",
                    "  doma:",
                    "    build-dir: android",
                    "    builder:",
                    "      type: android",
                    "  boot_artifacts:",
                    "    builder:",
                    "      type: custom_script",
                ]
            )
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: manifest_text,
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))

            cleanable = builder.command_items.cleanable_components(app, mode="directory")

            self.assertEqual(
                [(component["name"], component.get("build_dir", ""), component["supported"]) for component in cleanable],
                [("doma", "android", True), ("boot_artifacts", "", False)],
            )

    def test_directory_cleanup_lists_manifest_components_even_when_disabled_by_params(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            manifest_text = "\n".join(
                [
                    "min_ver: '1.0'",
                    "parameters:",
                    "  ENABLE_DOMU:",
                    "    no:",
                    "      default: true",
                    "    yes:",
                    "      overrides:",
                    "        variables:",
                    "          DOMU_DIR: selected-domu",
                    "components:",
                    "  domd:",
                    "    build-dir: yocto",
                    "    builder:",
                    "      type: yocto",
                    "      build_target: rcar-image-adas",
                    "  domu:",
                    "    build-dir: '%{DOMU_DIR}'",
                    "    builder:",
                    "      type: yocto",
                    "      build_target: xt-rcar-image",
                    "  doma_kernel:",
                    "    build-dir: android_kernel",
                    "    builder:",
                    "      type: bazel",
                    "      target: //kernel:dist",
                    "  doma:",
                    "    build-dir: android",
                    "    builder:",
                    "      type: android",
                ]
            )
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: manifest_text,
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))
            app.build_params = {"ENABLE_ANDROID": "no", "ENABLE_DOMU": "yes"}

            cleanable = builder.command_items.cleanable_components(app, mode="directory")

            self.assertEqual(
                [(component["name"], component.get("build_dir", ""), component["supported"]) for component in cleanable],
                [
                    ("domd", "yocto", True),
                    ("domu", "selected-domu", True),
                    ("doma_kernel", "android_kernel", True),
                    ("doma", "android", True),
                ],
            )

    def test_directory_cleanup_filters_missing_remote_component_directories(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            manifest_text = "\n".join(
                [
                    "min_ver: '1.0'",
                    "components:",
                    "  domd:",
                    "    build-dir: yocto",
                    "    builder:",
                    "      type: yocto",
                    "      work_dir: build-domd",
                    "      build_target: rcar-image-adas",
                    "  doma_kernel:",
                    "    build-dir: android_kernel",
                    "    builder:",
                    "      type: bazel",
                    "      target: //kernel:dist",
                    "  doma:",
                    "    build-dir: android",
                    "    builder:",
                    "      type: android",
                    "  boot_artifacts:",
                    "    build-dir: artifacts",
                    "    builder:",
                    "      type: custom_script",
                ]
            )
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: manifest_text,
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))
            captured_commands: list[list[str]] = []
            app.remote_capture_command = lambda argv: captured_commands.append(argv) or "domd\nboot_artifacts\n"

            cleanable = builder.command_items.cleanable_components(app, mode="directory")

            self.assertEqual(
                [(component["name"], component.get("build_dir", ""), component["supported"]) for component in cleanable],
                [("domd", "yocto", True), ("boot_artifacts", "artifacts", True)],
            )
            probe_script = captured_commands[0][-1]
            self.assertIn("; if [ -d", probe_script)
            self.assertIn("yocto/build-domd", probe_script)
            self.assertIn("android_kernel", probe_script)
            self.assertIn("android", probe_script)
            self.assertIn("artifacts", probe_script)

    def test_directory_cleanup_rechecks_removed_and_recreated_components(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            manifest_text = "\n".join(
                [
                    "min_ver: '1.0'",
                    "components:",
                    "  doma_kernel:",
                    "    build-dir: android_kernel",
                    "    builder:",
                    "      type: bazel",
                    "      target: //kernel:dist",
                    "  doma:",
                    "    build-dir: android",
                    "    builder:",
                    "      type: android",
                    "  domd:",
                    "    build-dir: yocto",
                    "    builder:",
                    "      type: yocto",
                    "      build_target: rcar-image-adas",
                ]
            )
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: manifest_text,
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))
            builder.command_items.select_incremental_component_names = (
                lambda _app, _components, **_kwargs: ["doma_kernel", "doma"]
            )
            builder.command_items.confirm_component_clean = lambda _app, **_kwargs: True

            result = builder.command_items.run_component_clean(app, mode="directory", dry_run=False)
            app.remote_capture_command = lambda _argv: "domd\n"
            cleanable = builder.command_items.cleanable_components(app, mode="directory")

            self.assertEqual(result, 0)
            self.assertEqual(
                [(component["name"], component.get("build_dir", ""), component["supported"]) for component in cleanable],
                [("domd", "yocto", True)],
            )
            app.remote_capture_command = lambda _argv: "domd\ndoma_kernel\ndoma\n"
            recreated = builder.command_items.cleanable_components(app, mode="directory")

            self.assertEqual([component["name"] for component in recreated], ["doma_kernel", "doma", "domd"])

    def test_cleanup_modes_start_without_selected_components(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            components = [{"name": "domu", "builder_type": "yocto", "supported": True}]
            builder.command_items.cleanable_components = lambda _app, **_kwargs: components
            builder.command_items.incremental_change_state = lambda _app, _components: {
                "mappings": ["product.yaml"],
                "components": ["domu"],
            }
            for mode in (
                "directory", "artifacts", "build_output",
                "yocto_component_clean", "yocto_component_sstate", "bitbake_cache", "all",
            ):
                for dry_run in (True, False):
                    with self.subTest(mode=mode, dry_run=dry_run):
                        app = FakeMenuApp(_config(app_dir), [10])
                        runtime_api.save_runtime_incremental_components(app.config, app_dir, ["domu"])

                        builder.command_items.run_component_clean(app, mode=mode, dry_run=dry_run)

                        self.assertEqual(app.status, "Back to cleanup mode selection: no components selected")
                        self.assertEqual(app.workflow.command_calls, [])
                        self.assertEqual(app.dialog_workflow.confirm_calls, [])

    def test_bitbake_cache_menu_supports_yocto_and_warns_about_shared_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            app = FakeMenuApp(_config(app_dir), [ord("j")] * 5 + [10])
            action = builder.command_items.select_component_clean_action(app)
            self.assertEqual(action["label"], "Clean bitbake cache")
            self.assertEqual(action["mode"], "bitbake_cache")
            builder.command_items.manifest_components = lambda _app: [
                {"name": "domu", "builder_type": "yocto", "target": "rcar-image-adas"},
                {"name": "doma", "builder_type": "android", "build_dir": "android"},
                {"name": "doma_kernel", "builder_type": "bazel", "build_dir": "android_kernel"},
            ]
            components = builder.command_items.cleanable_components(app, mode="bitbake_cache")
            self.assertEqual([component["supported"] for component in components], [True, False, False])
            self.assertTrue(builder.command_items.confirm_component_clean(
                app, selected_names=["dom0", "domu"], mode="bitbake_cache", dry_run=False,
            ))
            content = app.dialog_workflow.confirm_calls[-1]
            self.assertIn("Shared sstate", content.warning)
            self.assertIn("dom0, domu", content.subject)

    def test_component_clean_confirm_uses_popup_dialog(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))

            result = builder.command_items.confirm_component_clean(
                app,
                selected_names=["boot_artifacts"],
                mode="directory",
                dry_run=False,
            )

            self.assertTrue(result)
            self.assertEqual(len(app.dialog_workflow.confirm_calls), 1)
            content = app.dialog_workflow.confirm_calls[0]
            self.assertEqual(content.title, "Confirm")
            self.assertEqual(content.subject, "Clean Moulin components: boot_artifacts")
            self.assertIn("Mode: directory.", content.details)

    def test_build_output_cleanup_supports_android_and_yocto_targets(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            manifest_text = "\n".join(
                [
                    "min_ver: '1.0'",
                    "components:",
                    "  domd:",
                    "    build-dir: yocto",
                    "    builder:",
                    "      type: yocto",
                    "      work_dir: build-domd",
                    "      build_target: rcar-image-adas",
                    "  doma:",
                    "    build-dir: android",
                    "    builder:",
                    "      type: android",
                    "  doma_kernel:",
                    "    build-dir: android_kernel",
                    "    builder:",
                    "      type: bazel",
                    "      target: //kernel:dist",
                ]
            )
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: manifest_text,
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))

            cleanable = builder.command_items.cleanable_components(app, mode="build_output")

            self.assertEqual(
                [(component["name"], component["builder_type"], component["supported"]) for component in cleanable],
                [("domd", "yocto", True), ("doma", "android", True), ("doma_kernel", "bazel", False)],
            )

    def test_component_selection_cursor_skips_unsupported_components(self) -> None:
        components = [
            {"name": "dom0", "supported": True},
            {"name": "doma_kernel", "supported": False},
            {"name": "doma", "supported": False},
            {"name": "domd", "supported": True},
        ]

        self.assertEqual(items.MainMenuCommandItemsService.clamp_supported_component_index(components, 1), 3)
        self.assertEqual(items.MainMenuCommandItemsService.move_supported_component_index(components, 0, 1), 3)
        self.assertEqual(items.MainMenuCommandItemsService.move_supported_component_index(components, 3, 1), 0)
        self.assertEqual(items.MainMenuCommandItemsService.move_supported_component_index(components, 0, -1), 3)

    def test_component_clean_mode_selection_preserves_stack_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            app = FakeMenuApp(_config(app_dir), [ord("j"), ord("j"), ord("j"), ord("j"), ord(" "), 10])

            first = builder.command_items.select_component_clean_action(app)
            app.screen.keys = [10]
            second = builder.command_items.select_component_clean_action(app)

            self.assertEqual(first, {"label": "Yocto component sstate", "mode": "yocto_component_sstate", "description": "Run BitBake cleansstate for each selected Yocto component build target.", "dry_run": False})
            self.assertEqual(second, first)

    def test_component_clean_component_cancel_returns_to_mode_selection(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            manifest_text = "\n".join(
                [
                    "min_ver: '1.0'",
                    "components:",
                    "  doma:",
                    "    builder:",
                    "      type: android",
                ]
            )
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: manifest_text,
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))
            choices = iter([
                {"mode": "artifacts", "dry_run": True},
                None,
            ])
            builder.command_items.select_component_clean_action = lambda _app: next(choices)
            builder.command_items.select_incremental_component_names = lambda _app, _components, **_kwargs: None

            builder.command_items.run_component_clean_menu(app)

            self.assertEqual(app.workflow.command_calls, [])
            self.assertEqual(app.status, "Component cleanup cancelled")

    def test_incremental_change_state_auto_selects_component_from_changed_mapping(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            local_base = app_dir / "overlay"
            layer = local_base / "layers/meta-xt-dom0-gen5"
            layer.mkdir(parents=True)
            (layer / "doma.bbappend").write_text("old\n", encoding="utf-8")
            config = _config(app_dir)
            config["state"] = {"build_settings": str(app_dir / "state/build-settings.json")}
            project = config["projects"][0]
            project["mappings"] = [
                {
                    "name": "layers-meta-xt-dom0-gen5",
                    "role": "layers-meta-xt-dom0-gen5",
                    "remote": "layers/meta-xt-dom0-gen5",
                    "local": "layers/meta-xt-dom0-gen5",
                    "kind": "directory",
                    "push": True,
                }
            ]
            project["active_mappings"] = ["layers-meta-xt-dom0-gen5"]
            mapping = project["mappings"][0]
            runtime_api.save_runtime_mapping_snapshot(config, app_dir, [mapping])
            (layer / "doma.bbappend").write_text("new\n", encoding="utf-8")
            manifest_text = "\n".join(
                [
                    "min_ver: '1.0'",
                    "components:",
                    "  dom0:",
                    "    builder:",
                    "      type: yocto",
                    "      build_target: core-image-thin-initramfs",
                    "  boot_artifacts:",
                    "    builder:",
                    "      type: custom_script",
                    "  doma:",
                    "    builder:",
                    "      type: android",
                ]
            )
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: manifest_text,
                manifest_cache={},
            )
            app = FakeApp(config)

            components = builder.command_items.incremental_components(app)
            state = builder.command_items.incremental_change_state(app, components)

            self.assertEqual(state["mappings"], ["layers-meta-xt-dom0-gen5"])
            self.assertEqual(state["components"], ["dom0", "boot_artifacts"])

    def test_incremental_change_state_ignores_push_disabled_changed_mapping(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            local_base = app_dir / "overlay"
            crate = local_base / "_synced/build-host/crates/vhost-0.14.0.crate"
            crate.parent.mkdir(parents=True)
            crate.write_text("old\n", encoding="utf-8")
            config = _config(app_dir)
            config["state"] = {"build_settings": str(app_dir / "state/build-settings.json")}
            project = config["projects"][0]
            project["mappings"] = [
                {
                    "name": "rust-vmm-vhost-crate",
                    "role": "rust-vmm-vhost-crate",
                    "remote": "yocto/common_data/downloads/vhost-0.14.0.crate",
                    "local": "_synced/build-host/crates/vhost-0.14.0.crate",
                    "kind": "file",
                    "push": False,
                }
            ]
            project["active_mappings"] = ["rust-vmm-vhost-crate"]
            runtime_api.save_runtime_mapping_snapshot(config, app_dir, project["mappings"])
            crate.write_text("new\n", encoding="utf-8")
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            app = FakeApp(config)

            state = builder.command_items.incremental_change_state(app, [])

            self.assertEqual(state["mappings"], [])
            self.assertEqual(state["components"], [])

    def test_copy_mapped_files_handler_runs_active_push_enabled_mappings(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            local_base = app_dir / "overlay"
            (local_base / "layers/meta-xt-dom0-gen5").mkdir(parents=True)
            (local_base / "layers/meta-xt-domd-gen5").mkdir(parents=True)
            (local_base / "_synced/build-host/crates").mkdir(parents=True)
            (local_base / "_synced/build-host/crates/vhost-0.14.0.crate").write_text("crate\n", encoding="utf-8")
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            config = _config(app_dir)
            config["projects"][0]["mappings"] = [
                {
                    "name": "layers-meta-xt-dom0-gen5",
                    "role": "dom0",
                    "remote": "layers/meta-xt-dom0-gen5",
                    "local": "layers/meta-xt-dom0-gen5",
                    "kind": "directory",
                    "push": True,
                },
                {
                    "name": "layers-meta-xt-domd-gen5",
                    "role": "domd",
                    "remote": "layers/meta-xt-domd-gen5",
                    "local": "layers/meta-xt-domd-gen5",
                    "kind": "directory",
                    "push": True,
                },
                {
                    "name": "rust-vmm-vhost-crate",
                    "role": "rust-vmm-vhost-crate",
                    "remote": "yocto/common_data/downloads/vhost-0.14.0.crate",
                    "local": "_synced/build-host/crates/vhost-0.14.0.crate",
                    "kind": "file",
                    "push": False,
                },
            ]
            (app_dir / "mapping-selection.txt").write_text(
                "layers-meta-xt-dom0-gen5\nlayers-meta-xt-domd-gen5\nrust-vmm-vhost-crate\n",
                encoding="utf-8",
            )
            app = FakeApp(config)
            command_items = builder.command_items.build_items(app)

            def fail_component_selection(*_args: Any, **_kwargs: Any) -> list[str]:
                raise AssertionError("copy mapped files should not open component selection")

            builder.command_items.select_incremental_component_names = fail_component_selection
            copy_item = next(item for item in command_items if item.label == "Copy mapped files to build host")

            copy_item.handler(app)

            self.assertEqual(app.reload_config_calls, 1)
            self.assertEqual(app.workflow.command_calls[0][0], "Copy mapped files to build host")
            self.assertEqual(len(app.dialog_workflow.confirm_calls), 1)
            self.assertEqual(app.dialog_workflow.confirm_calls[0].subject, "Copy mapped files")
            self.assertIn("layers-meta-xt-dom0-gen5", app.dialog_workflow.confirm_calls[0].details)
            self.assertIn("layers-meta-xt-domd-gen5", app.dialog_workflow.confirm_calls[0].details)
            self.assertNotIn("rust-vmm-vhost-crate", app.dialog_workflow.confirm_calls[0].details)
            commands = app.workflow.command_calls[0][1]
            command_text = "\n".join(command[2] for command in commands[:2] if len(command) > 2)
            command_args = [arg for command in commands for arg in command]
            self.assertIn("layers-meta-xt-dom0-gen5", command_text)
            self.assertIn("layers-meta-xt-domd-gen5", command_text)
            self.assertNotIn("rust-vmm-vhost-crate", command_text)
            self.assertTrue(any("layers/meta-xt-dom0-gen5" in arg for arg in command_args))
            self.assertTrue(any("layers/meta-xt-domd-gen5" in arg for arg in command_args))
            self.assertFalse(any("vhost-0.14.0.crate" in arg for arg in command_args))

    def test_copy_mapped_files_handler_cancels_without_push_enabled_active_mappings(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            config = _config(app_dir)
            config["projects"][0]["mappings"] = [
                {
                    "name": "rust-vmm-vhost-crate",
                    "role": "rust-vmm-vhost-crate",
                    "remote": "yocto/common_data/downloads/vhost-0.14.0.crate",
                    "local": "_synced/build-host/crates/vhost-0.14.0.crate",
                    "kind": "file",
                    "push": False,
                },
            ]
            (app_dir / "mapping-selection.txt").write_text("rust-vmm-vhost-crate\n", encoding="utf-8")
            app = FakeApp(config)
            command_items = builder.command_items.build_items(app)
            copy_item = next(item for item in command_items if item.label == "Copy mapped files to build host")

            result = copy_item.handler(app)

            self.assertEqual(result, 0)
            self.assertEqual(app.status, "Copy mapped files cancelled: no push-enabled active mappings")
            self.assertEqual(app.dialog_workflow.confirm_calls, [])
            self.assertEqual(app.workflow.command_calls, [])

    def test_copy_mapped_files_handler_cancels_after_confirm(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            local_base = app_dir / "overlay"
            (local_base / "layers/meta-xt-dom0-gen5").mkdir(parents=True)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            config = _config(app_dir)
            config["projects"][0]["mappings"] = [
                {
                    "name": "layers-meta-xt-dom0-gen5",
                    "role": "dom0",
                    "remote": "layers/meta-xt-dom0-gen5",
                    "local": "layers/meta-xt-dom0-gen5",
                    "kind": "directory",
                    "push": True,
                },
            ]
            (app_dir / "mapping-selection.txt").write_text("layers-meta-xt-dom0-gen5\n", encoding="utf-8")
            app = FakeApp(config)
            app.dialog_workflow.confirm_result = False
            command_items = builder.command_items.build_items(app)
            copy_item = next(item for item in command_items if item.label == "Copy mapped files to build host")

            result = copy_item.handler(app)

            self.assertEqual(result, 0)
            self.assertEqual(app.status, "Copy mapped files cancelled")
            self.assertEqual(len(app.dialog_workflow.confirm_calls), 1)
            self.assertEqual(app.workflow.command_calls, [])

    def test_command_items_service_builds_board_command_handlers(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))
            command_items = builder.command_items.build_items(app)
            copy_item = next(item for item in command_items if item.label == "Copy build artifacts")

            copy_item.handler(app)

            self.assertFalse(copy_item.confirm)
            self.assertEqual(app.config_workflow.calls, ["board-artifacts"])
            self.assertEqual(len(app.dialog_workflow.confirm_calls), 1)
            self.assertEqual(app.workflow.command_calls[0][0], "Copy build artifacts")
            self.assertIn("Copy build artifacts", app.workflow.command_calls[0][1][1][2])

    def test_copy_build_artifacts_cancelled_confirmation_does_not_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))
            app.dialog_workflow.confirm_result = False
            copy_item = next(
                item for item in builder.command_items.build_items(app)
                if item.label == "Copy build artifacts"
            )

            copy_item.handler(app)

            self.assertEqual(app.config_workflow.calls, ["board-artifacts"])
            self.assertEqual(len(app.dialog_workflow.confirm_calls), 1)
            self.assertEqual(app.workflow.command_calls, [])
            self.assertEqual(app.status, "Cancelled: Copy build artifacts")

    def test_board_ownership_commands_add_the_ownership_menu_group(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            config = _config(app_dir)
            config["board_hosts"][0]["boards"][0]["commands"] = {
                "ownership_acquire": "labgrid-client -p ironhide-2 acquire",
                "ownership_release": "labgrid-client -p ironhide-2 release",
                "ownership_status": "labctl --board ironhide-2 status",
            }
            app = FakeApp(config)
            app.board_ownership_status = {"state": "free", "text": "free", "owner": ""}
            command_items = builder.command_items.build_items(app)
            ownership_items = [item for item in command_items if item.group == "flashing / ownership"]

            self.assertEqual(
                [item.label for item in ownership_items],
                ["Acquire board"],
            )
            self.assertEqual(ownership_items[0].availability(app), (True, ""))
            app.board_ownership_status = {"state": "owned", "text": "acquired by you", "owner": "lab/user"}
            command_items = builder.command_items.build_items(app)
            ownership_items = [item for item in command_items if item.group == "flashing / ownership"]
            self.assertEqual([item.label for item in ownership_items], ["Release board"])
            self.assertEqual(ownership_items[0].availability(app), (True, ""))

            app.board_ownership_status = {
                "state": "busy",
                "text": "acquired by lab/pilot-a",
                "owner": "lab/pilot-a",
            }
            command_items = builder.command_items.build_items(app)
            ownership_items = [item for item in command_items if item.group == "flashing / ownership"]
            self.assertEqual([item.label for item in ownership_items], ["Acquire board"])
            self.assertEqual(ownership_items[0].availability(app), (True, ""))

    def test_setup_items_service_adds_preflight_action_handlers(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))
            app.preflight_values = {"project": "missing", "origin": "mismatch", "ref": "mismatch"}
            setup_items = builder.setup_items.build_items(app)
            labels = [item.label for item in setup_items]
            prepare_item = next(item for item in setup_items if item.label == "Prepare remote project")

            self.assertNotIn("Checkout project Git ref", labels)
            prepare_item.handler(app)

            self.assertEqual(app.workflow.command_calls[0][0], "Prepare remote project")
            self.assertIn("git clone", app.workflow.command_calls[0][1][0][-1])

    def test_command_items_service_adds_confirmed_clean_project_folder_action(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))
            app.preflight_values = {"project": "ok", "origin": "ok", "ref": "ok"}
            command_items = builder.command_items.build_items(app)
            clean_item = next(item for item in command_items if item.label == "Clean project folder")

            self.assertTrue(clean_item.confirm)
            self.assertTrue(clean_item.requires_remote)
            self.assertFalse(clean_item.requires_project)
            self.assertEqual(clean_item.group, "build / cleanup")

            clean_item.handler(app)

            self.assertEqual(app.workflow.command_calls[0][0], "Clean project folder")
            command = app.workflow.command_calls[0][1][0][-1]
            self.assertIn("Clean project folder", command)
            self.assertIn("rm -rf", command)
            self.assertIn("refusing to remove unsafe project directory", command)

    def test_command_items_service_always_adds_product_update_action(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))
            app.preflight_values = {"project": "ok", "origin": "ok", "ref": "mismatch:mirror"}
            setup_items = builder.setup_items.build_items(app)
            command_items = builder.command_items.build_items(app)
            labels = [item.label for item in setup_items]
            self.assertNotIn("Checkout project Git ref", labels)
            self.assertNotIn("Clear stale Git index lock", labels)
            self.assertNotIn("Stash changes and checkout project Git ref", labels)
            update_items = [item for item in command_items if item.label == "Update product"]
            self.assertEqual(len(update_items), 1)
            update_item = update_items[0]

            with patch.object(
                builder.command_items,
                "select_product_update_steps",
                return_value=({"checkout"}, False, "repair"),
            ):
                update_item.handler(app)

            self.assertEqual(app.workflow.command_calls[0][0], "Update product")
            self.assertIn(".git/index.lock", app.workflow.command_calls[0][1][0][-1])
            self.assertIn("rm -f", app.workflow.command_calls[0][1][0][-1])
            self.assertIn("git add -A", app.workflow.command_calls[0][1][0][-1])
            self.assertIn("git stash push", app.workflow.command_calls[0][1][0][-1])
            self.assertIn("git merge --ff-only", app.workflow.command_calls[0][1][0][-1])

    def test_product_update_runs_only_selected_stages_in_order(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))
            update_item = next(
                item for item in builder.command_items.build_items(app) if item.label == "Update product"
            )

            with patch.object(
                builder.command_items,
                "select_product_update_steps",
                return_value=({"checkout", "regenerate", "sync", "git"}, True, "safe"),
            ):
                update_item.handler(app)

            title, commands = app.workflow.command_calls[0]
            self.assertEqual(title, "Update product")
            self.assertEqual(len(commands), 4)
            self.assertIn("git fetch origin --prune", commands[0][-1])
            self.assertNotIn("git stash push", commands[0][-1])
            self.assertIn("moulin", commands[1][-1])
            self.assertIn("ninja -t targets rule git_checkout", commands[2][-1])
            self.assertIn("repo sync --fail-fast --force-sync", commands[3][-1])
            self.assertIn("-tt", commands[1])
            self.assertIn("-tt", commands[2])
            self.assertIn("-tt", commands[3])

    def test_product_update_menu_selects_nested_checkout_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            app = FakeMenuApp(
                _config(app_dir),
                [curses.KEY_DOWN] * 2 + [ord(" "), 10],
            )

            selection = builder.command_items.select_product_update_steps(app)

            self.assertEqual(selection, ({"checkout", "regenerate", "git"}, False, "stash"))
            self.assertEqual(builder.command_items.product_update_checkout_mode, "stash")
            self.assertEqual(
                app.config["ui"]["product_update"],
                {
                    "steps": ["checkout", "regenerate"],
                    "checkout_mode": "stash",
                    "force_sync": False,
                    "fetch_moulin_git": True,
                },
            )
            self.assertEqual(len(app.saved_configs), 1)
            stash_row = [
                row for row in app.add_calls if "Stash local changes" in row[2]
            ][-1]
            self.assertTrue(stash_row[2].startswith("    (x)"))

    def test_product_update_menu_force_sync_is_nested_under_repo_sync(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            app = FakeMenuApp(
                _config(app_dir),
                [curses.KEY_DOWN] * 7 + [ord(" "), 10],
            )

            selection = builder.command_items.select_product_update_steps(app)

            self.assertEqual(selection, ({"checkout", "regenerate", "sync", "git"}, True, "safe"))
            self.assertTrue(builder.command_items.product_update_force_sync)
            sync_row = [
                row for row in app.add_calls if "Synchronize Repo source workspaces" in row[2]
            ][-1]
            force_row = [
                row for row in app.add_calls if "Repair Repo metadata links" in row[2]
            ][-1]
            self.assertEqual(sync_row[0] + 1, force_row[0])
            self.assertTrue(force_row[2].startswith("    [x]"))

    def test_product_update_menu_deselecting_repo_sync_clears_force_sync(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            config = _config(app_dir)
            config["ui"] = {
                "product_update": {
                    "steps": ["checkout", "regenerate", "sync"],
                    "checkout_mode": "safe",
                    "force_sync": True,
                }
            }
            app = FakeMenuApp(
                config,
                [curses.KEY_DOWN] * 6 + [ord(" "), 10],
            )

            selection = builder.command_items.select_product_update_steps(app)

            self.assertEqual(selection, ({"checkout", "regenerate", "git"}, False, "safe"))
            self.assertFalse(builder.command_items.product_update_force_sync)

    def test_product_update_menu_restores_persisted_options(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            config = _config(app_dir)
            config["ui"] = {
                "product_update": {
                    "steps": ["checkout", "sync"],
                    "checkout_mode": "repair",
                    "force_sync": True,
                }
            }
            app = FakeMenuApp(config, [10])

            selection = builder.command_items.select_product_update_steps(app)

            self.assertEqual(selection, ({"checkout", "sync", "git"}, True, "repair"))

            app.screen.keys = [curses.KEY_DOWN] * 4 + [ord(" "), 10]
            selection = builder.command_items.select_product_update_steps(app)
            self.assertEqual(selection, ({"checkout", "sync"}, True, "repair"))
            self.assertFalse(app.config["ui"]["product_update"]["fetch_moulin_git"])

    def test_missing_project_workflow_exposes_prepare_and_blocks_checkout_dependent_actions(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))
            app.preflight_values = {"project": "missing", "origin": "missing", "ref": "missing"}
            menu_items = builder.build_items(app)
            labels = [item.label for item in menu_items]

            self.assertIn("Prepare remote project", labels)
            self.assertNotIn("Checkout project Git ref", labels)

            prepare = next(item for item in menu_items if item.label == "Prepare remote project")
            run_build = next(item for item in menu_items if item.label == "Run product build")
            select_targets = next(item for item in menu_items if item.label == "Select build targets")
            open_shell = next(item for item in menu_items if item.label == "Open build host shell")
            flash_ufs = next(item for item in menu_items if item.label == "Flash UFS image")

            common = {
                "active_job": None,
                "board_job": None,
                "board_host_has_ssh": True,
                "board_connected": True,
                "build_connected": True,
                "remote_has_ssh": True,
                "remote_has_project_dir": True,
                "prepare_remote_project_needed": True,
                "checkout_git_ref_needed": False,
            }
            self.assertTrue(menu_api.item_enabled(prepare, **common))
            self.assertTrue(menu_api.item_enabled(flash_ufs, **common))
            self.assertTrue(menu_api.item_enabled(open_shell, **common))
            self.assertFalse(menu_api.item_enabled(run_build, **common))
            self.assertFalse(menu_api.item_enabled(select_targets, **common))

            self.assertEqual(
                menu_api.disabled_reason(
                    run_build,
                    active_job=None,
                    board_job=None,
                    board_host_user="board",
                    board_host_host="host",
                    board_connected=True,
                    build_connected=True,
                    remote_has_user=True,
                    remote_has_host=True,
                    remote_has_project_dir=True,
                    prepare_remote_project_needed=True,
                    checkout_git_ref_needed=False,
                ),
                "remote project needs preparation",
            )

    def test_git_ref_mismatch_workflow_exposes_update_and_blocks_build_actions(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))
            app.preflight_values = {"project": "ok", "origin": "ok", "ref": "mismatch:mirror"}
            menu_items = builder.build_items(app)
            labels = [item.label for item in menu_items]

            self.assertIn("Update product", labels)
            self.assertNotIn("Checkout project Git ref", labels)
            self.assertNotIn("Prepare remote project", labels)

            update = next(item for item in menu_items if item.label == "Update product")
            run_build = next(item for item in menu_items if item.label == "Run product build")
            select_targets = next(item for item in menu_items if item.label == "Select build targets")
            copy_artifacts = next(item for item in menu_items if item.label == "Copy build artifacts")

            common = {
                "active_job": None,
                "board_job": None,
                "board_host_has_ssh": True,
                "board_connected": True,
                "build_connected": True,
                "remote_has_ssh": True,
                "remote_has_project_dir": True,
                "prepare_remote_project_needed": False,
                "checkout_git_ref_needed": True,
            }
            self.assertTrue(menu_api.item_enabled(update, **common))
            self.assertFalse(menu_api.item_enabled(run_build, **common))
            self.assertFalse(menu_api.item_enabled(select_targets, **common))
            self.assertTrue(menu_api.item_enabled(copy_artifacts, **common))

            self.assertEqual(
                menu_api.disabled_reason(
                    run_build,
                    active_job=None,
                    board_job=None,
                    board_host_user="board",
                    board_host_host="host",
                    board_connected=True,
                    build_connected=True,
                    remote_has_user=True,
                    remote_has_host=True,
                    remote_has_project_dir=True,
                    prepare_remote_project_needed=False,
                    checkout_git_ref_needed=True,
                ),
                "remote project Git ref mismatch",
            )

    def test_project_preflight_state_matrix_matches_tui_workflow_policy(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            controller = state.main_menu_state_controller(app_dir=app_dir)
            labels = (
                "Prepare remote project",
                "Update product",
                "Open build host shell",
                "Open build host git repo",
                "Select build targets",
                "Copy mapped files to build host",
                "Run product build",
                "Clean project folder",
                "Flash UFS image",
                "Open board host shell",
            )
            cases = [
                (
                    "missing project dir",
                    {"project": "missing", "origin": "missing", "ref": "missing"},
                    True,
                    {
                        "Prepare remote project": (True, ""),
                        "Update product": (False, "remote project needs preparation"),
                        "Open build host shell": (True, ""),
                        "Open build host git repo": (True, ""),
                        "Select build targets": (False, "remote project needs preparation"),
                        "Copy mapped files to build host": (False, "remote project needs preparation"),
                        "Run product build": (False, "remote project needs preparation"),
                        "Clean project folder": (True, ""),
                        "Flash UFS image": (True, ""),
                        "Open board host shell": (True, ""),
                    },
                ),
                (
                    "non-git project dir",
                    {"project": "not-git", "origin": "missing", "ref": "missing"},
                    True,
                    {
                        "Prepare remote project": (True, ""),
                        "Update product": (False, "remote project needs preparation"),
                        "Open build host shell": (True, ""),
                        "Open build host git repo": (True, ""),
                        "Select build targets": (False, "remote project needs preparation"),
                        "Copy mapped files to build host": (False, "remote project needs preparation"),
                        "Run product build": (False, "remote project needs preparation"),
                        "Clean project folder": (True, ""),
                        "Flash UFS image": (True, ""),
                        "Open board host shell": (True, ""),
                    },
                ),
                (
                    "wrong git ref",
                    {"project": "ok", "origin": "ok", "ref": "mismatch:mirror"},
                    True,
                    {
                        "Prepare remote project": None,
                        "Update product": (True, ""),
                        "Open build host shell": (True, ""),
                        "Open build host git repo": (True, ""),
                        "Select build targets": (False, "remote project Git ref mismatch"),
                        "Copy mapped files to build host": (False, "remote project Git ref mismatch"),
                        "Run product build": (False, "remote project Git ref mismatch"),
                        "Clean project folder": (True, ""),
                        "Flash UFS image": (True, ""),
                        "Open board host shell": (True, ""),
                    },
                ),
                (
                    "no build-host connection",
                    {},
                    False,
                    {
                        "Prepare remote project": None,
                        "Update product": (False, "connect to the build host first"),
                        "Open build host shell": (False, "connect to the build host first"),
                        "Open build host git repo": (False, "connect to the build host first"),
                        "Select build targets": (True, ""),
                        "Copy mapped files to build host": (False, "connect to the build host first"),
                        "Run product build": (False, "connect to the build host first"),
                        "Clean project folder": (False, "connect to the build host first"),
                        "Flash UFS image": (True, ""),
                        "Open board host shell": (True, ""),
                    },
                ),
            ]
            for name, preflight_values, connected, expected in cases:
                with self.subTest(name=name):
                    app = FakeApp(_config(app_dir))
                    app.preflight_values = preflight_values
                    app.connection_state = "connected" if connected else "disconnected"
                    menu_items = {item.label: item for item in builder.build_items(app)}
                    for label in labels:
                        expectation = expected[label]
                        if expectation is None:
                            self.assertNotIn(label, menu_items)
                            continue
                        self.assertIn(label, menu_items)
                        enabled, reason = expectation
                        item = menu_items[label]
                        self.assertEqual(controller.item_enabled(app, item), enabled)
                        if not enabled:
                            self.assertEqual(controller.disabled_reason(app, item), reason)

    def test_shell_handlers_use_terminal_session_service(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            app = FakeMenuApp(_config(app_dir), [10])
            app.preflight_values = {"docker": "ok"}
            remote_capture_commands: list[list[str]] = []
            app.remote_capture_command = (
                lambda argv: remote_capture_commands.append(argv)
                or "dirty\t/mnt/projects/meta-product\nclean\t/mnt/projects/meta-product/yocto/meta-xt-common\n"
            )
            menu_items = builder.build_items(app)

            next(item for item in menu_items if item.label == "Open build host shell").handler(app)
            next(item for item in menu_items if item.label == "Open build host git repo").handler(app)
            next(item for item in menu_items if item.label == "Open Docker image shell").handler(app)
            next(item for item in menu_items if item.label == "Open board host shell" and item.group == "sessions / board host").handler(app)
            next(item for item in menu_items if item.label == "Open build host shell" and item.group == "flashing / hosts").handler(app)
            next(item for item in menu_items if item.label == "Open board host shell" and item.group == "flashing / hosts").handler(app)
            next(item for item in menu_items if item.label == "Open mapped workspace").handler(app)
            next(item for item in menu_items if item.label == "Open remote TFTP root").handler(app)
            next(item for item in menu_items if item.label == "Open local NFS workspace").handler(app)
            next(item for item in menu_items if item.label == "Open board serial console").handler(app)
            next(item for item in menu_items if item.label == "Open U-Boot console").handler(app)

            self.assertEqual(
                app.terminal_session.calls,
                [
                    "remote",
                    "build-dir:Open build host git repo",
                    "command:Open Docker image shell",
                    "board",
                    "remote",
                    "board",
                    "local:Open mapped workspace",
                    "board-dir:Open remote TFTP root",
                    "local:Open local NFS workspace",
                    "command:Open board serial console",
                    "command:Open U-Boot console",
                ],
            )
            self.assertEqual(len(remote_capture_commands), 1)
            self.assertIn("git -C \"$candidate\" rev-parse --show-toplevel", remote_capture_commands[0][-1])
            self.assertIn("timeout 3s git -C \"$root\" status --porcelain --untracked-files=no", remote_capture_commands[0][-1])
            self.assertEqual(app.terminal_session.directory_paths[0], "/mnt/projects/meta-product")
            self.assertTrue(any("* /mnt/projects/meta-product" in call[2] for call in app.add_calls))
            self.assertTrue(any("* /mnt/projects/meta-product" in call[2] and call[3] == 5 for call in app.add_calls))
            self.assertEqual(app.terminal_session.commands[0][0], "ssh")
            self.assertIn("-t", app.terminal_session.commands[0])
            self.assertIn("docker run", app.terminal_session.commands[0][-1])
            self.assertIn("-it --rm", app.terminal_session.commands[0][-1])
            self.assertIn("exec bash -l", app.terminal_session.commands[0][-1])
            self.assertEqual(app.terminal_session.commands[1][0], "ssh")
            self.assertIn("-tt", app.terminal_session.commands[1])
            self.assertIn("tester@10.0.0.2", app.terminal_session.commands[1])
            self.assertIn("serial.serial_for_url", app.terminal_session.commands[1][-1])
            self.assertIn("managed serial endpoint auto", app.terminal_session.commands[1][-1])
            self.assertIn("--device auto --baud 1843200", app.terminal_session.commands[1][-1])
            self.assertNotIn("x5h_off", app.terminal_session.commands[1][-1])
            self.assertIn("x5h_boot", app.terminal_session.commands[2][-1])
            self.assertIn("serial.serial_for_url", app.terminal_session.commands[2][-1])
            self.assertIn("managed serial endpoint auto", app.terminal_session.commands[2][-1])
            self.assertEqual(app.terminal_session.tab_labels[0], "build · SSH")

            app.terminals = Mock()
            next(item for item in menu_items if item.label == "Open board serial console").handler(app)
            next(item for item in menu_items if item.label == "Open U-Boot console").handler(app)
            self.assertEqual(
                [call.args[1] for call in app.terminals.open.call_args_list],
                ["board-1 · UART", "board-1 · UART"],
            )

    def test_docker_menu_items_follow_preflight_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )

            cases = [
                ("missing", ["Build Docker image"]),
                ("not-configured", ["Build Docker image"]),
                ("ok", ["Open Docker image shell", "Rebuild Docker image"]),
            ]
            for docker_state, expected_labels in cases:
                with self.subTest(docker_state=docker_state):
                    app = FakeApp(_config(app_dir))
                    app.preflight_values = {"docker": docker_state}
                    menu_items = builder.build_items(app)
                    docker_labels = [item.label for item in menu_items if item.group == "build / docker"]
                    self.assertEqual(docker_labels, expected_labels)

    def test_build_host_git_repo_discovery_command_reports_dirty_state(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            repo = app_dir / "repo"
            mapped_dir = repo / "layers" / "meta-demo"
            mapped_dir.mkdir(parents=True)
            subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True)
            (mapped_dir / "changed.txt").write_text("dirty\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "layers/meta-demo/changed.txt"], check=True)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )

            command = builder.command_items.build_host_git_repo_discovery_command(
                str(repo),
                [{"kind": "directory", "remote": "layers/meta-demo"}],
            )
            result = subprocess.run(command, shell=True, executable="/bin/bash", text=True, capture_output=True)

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), f"dirty\t{repo}")
            self.assertIn("timeout 3s git -C \"$root\" status --porcelain --untracked-files=no", command)

    def test_copy_build_artifacts_cancelled_selection_does_not_confirm_or_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))
            app.config_workflow.board_artifacts_result = False
            menu_items = builder.build_items(app)

            self.assertNotIn("Configure copied artifacts", [item.label for item in menu_items])
            item = next(item for item in menu_items if item.label == "Copy build artifacts")
            self.assertEqual(item.group, "flashing / flashing")

            item.handler(app)

            self.assertEqual(app.config_workflow.calls, ["board-artifacts"])
            self.assertEqual(app.dialog_workflow.confirm_calls, [])
            self.assertEqual(app.workflow.command_calls, [])

    def test_settings_screen_toggles_show_commands_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            app = FakeMenuApp(_config(app_dir), [ord(" "), ord("q")])
            item = next(item for item in builder.build_items(app) if item.label == "Settings")

            self.assertEqual(item.preview(app), "Show commands in logs: no")

            item.handler(app)

            self.assertEqual(app.config["ui"], {"show_commands": True})
            self.assertEqual(item.preview(app), "Show commands in logs: yes")
            self.assertEqual(app.status, "Settings closed")
            self.assertEqual(app.saved_configs, [app.config])
            self.assertTrue(app.menu_dirty)
            self.assertTrue(app.main_full_redraw)

    def test_network_deploy_menu_keeps_individual_actions_visible(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda *_args, **_kwargs: "",
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))
            app.board_artifacts = "boot_artifacts domd domu"

            labels = [
                item.label
                for item in builder.command_items.board_action_items(app)
                if item.group == "tftp/nfs / deploy artifacts"
            ]

            self.assertEqual(
                labels,
                [
                    "Deploy TFTP boot artifacts",
                    "Deploy DomD NFS rootfs",
                    "Deploy DomU NFS rootfs",
                    "Deploy Android image to NFS",
                    "Unpack Android image on NFS",
                    "Deploy full TFTP/NFS set",
                ],
            )

    def test_network_deploy_menu_uses_active_manifest_domains(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            app_dir = Path(tmpdir)
            manifest_text = "\n".join(
                [
                    "min_ver: '1.0'",
                    "components:",
                    "  boot_artifacts:",
                    "    builder:",
                    "      type: custom_script",
                    "  domd:",
                    "    builder:",
                    "      type: yocto",
                    "      build_target: rcar-image-adas",
                    "  domu:",
                    "    builder:",
                    "      type: yocto",
                    "      build_target: domu-image",
                    "  doma:",
                    "    builder:",
                    "      type: android",
                ]
            )
            (app_dir / "overlay").mkdir()
            (app_dir / "overlay" / "product.yaml").write_text(manifest_text, encoding="utf-8")
            remote_reads: list[str] = []
            builder = items.main_menu_builder(
                app_dir=app_dir,
                default_config_path=app_dir / "config.json",
                default_dockerfile="doc/Dockerfile",
                default_moulin_manifest="product.yaml",
                flash_bootloaders_tool=app_dir / "flash_bootloaders.py",
                xt_imager_tool=app_dir / "xt-imager.py",
                remote_read_project_file=lambda _config, path: remote_reads.append(path) or "",
                manifest_cache={},
            )
            app = FakeApp(_config(app_dir))
            app.build_params = {"ENABLE_ANDROID": "no"}
            app.board_artifacts = "boot_artifacts domd domu doma"

            labels = [
                item.label
                for item in builder.command_items.board_action_items(app)
                if item.group == "tftp/nfs / deploy artifacts"
            ]

            self.assertEqual(
                labels,
                [
                    "Deploy TFTP boot artifacts",
                    "Deploy DomD NFS rootfs",
                    "Deploy DomU NFS rootfs",
                    "Deploy full TFTP/NFS set",
                ],
            )
            self.assertEqual(remote_reads, [])


if __name__ == "__main__":
    unittest.main()
