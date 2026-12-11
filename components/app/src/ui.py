"""Application TUI use-case controller."""

from __future__ import annotations

import copy
import queue
import threading
from pathlib import Path
from typing import Any, Callable

from components.build_runtime.api import env as config_env
from components.main_menu.api import items as main_menu_items
from components.plugins.api import runtime as plugin_runtime_api
from components.terminal_multiplexer.api.controller import CONTROLS_KEY
from components.ui.api import action_execution as ui_action_execution
from components.ui.api.dialogs import ConfirmContent
from components.ui.api.input import key_code_matches
from components.ui.api import main_draw as ui_main_draw
from components.ui.api import main_keys as ui_main_keys
from components.ui.api import main_run_loop as ui_main_run_loop
from components.ui.api.menu import MenuItem


class AppUiController:
    """Own main TUI use cases for a session."""

    def __init__(
        self,
        *,
        app_dir: Path,
        default_config_path: Path,
        default_dockerfile: str,
        default_moulin_manifest: str,
        flash_bootloaders_tool: Path,
        xt_imager_tool: Path,
        remote_read_project_file: Callable[..., Any],
        manifest_cache: dict[tuple[str, ...], dict[str, Any]],
        env: dict[str, str],
        confirm_action: Callable[[Any, Any], bool],
    ) -> None:
        self.app_dir = app_dir
        self.default_config_path = default_config_path
        self.default_dockerfile = default_dockerfile
        self.default_moulin_manifest = default_moulin_manifest
        self.flash_bootloaders_tool = flash_bootloaders_tool
        self.xt_imager_tool = xt_imager_tool
        self.remote_read_project_file = remote_read_project_file
        self.manifest_cache = manifest_cache
        self.env = env
        self.confirm_action = confirm_action
        self.plugins = plugin_runtime_api.plugin_runtime(app_dir / "plugins")

    def build_items(self, port: Any) -> list[MenuItem]:
        items = main_menu_items.main_menu_builder(
            app_dir=self.app_dir,
            default_config_path=self.default_config_path,
            default_dockerfile=self.default_dockerfile,
            default_moulin_manifest=self.default_moulin_manifest,
            flash_bootloaders_tool=self.flash_bootloaders_tool,
            xt_imager_tool=self.xt_imager_tool,
            remote_read_project_file=self.remote_read_project_file,
            manifest_cache=self.manifest_cache,
        ).build_items(port)
        items.extend(self.plugins.build_items(port))
        return items

    def run(self, port: Any) -> None:
        ui_main_run_loop.main_run_loop_controller(
            auto_connect_enabled=config_env.auto_connect_enabled(self.env),
        ).run(port)

    def handle_main_key(self, port: Any, ch: int) -> None:
        terminals = getattr(port, "terminals", None)
        if terminals is None or (not terminals.expanded and ch != CONTROLS_KEY):
            if self.plugins.handle_view_key(port, ch):
                return
        if terminals is not None:
            active = terminals.active
            if terminals.command_pending and active is not None and key_code_matches(ch, "d"):
                confirmed = self.confirm_action(port, ConfirmContent(
                    title="Close terminal",
                    warning="Closing the terminal ends the session.",
                    subject=active.label,
                    details="Its terminal history will be discarded.",
                    footer="Enter/y: close | n/q/Esc: cancel",
                ))
                if confirmed:
                    terminals.close_selected(port)
                return
            if terminals.handle_key(port, ch):
                return
        ui_main_keys.main_key_controller().handle_key(port, ch)

    def draw(self, port: Any) -> None:
        terminals = getattr(port, "terminals", None)
        if terminals is not None and terminals.expanded:
            terminals.draw_full(port)
            return
        if self.plugins.draw_view(port):
            return
        ui_main_draw.main_draw_controller(app_dir=self.app_dir).draw(port)

    def poll_plugin_view(self, port: Any) -> None:
        self.plugins.poll_view(port)

    def schedule_mapping_selection_refresh(self, port: Any) -> None:
        """Read post-action mapping state without delaying return to the menu."""
        config = copy.deepcopy(port.config)
        results: queue.SimpleQueue[tuple[str, Any]] = queue.SimpleQueue()

        def load() -> None:
            try:
                selection = port.read_mapping_selection_cache(config)
            except Exception as exc:
                results.put(("error", exc))
            else:
                results.put(("ok", selection))
            finally:
                port.notify_job_state_changed()

        thread = threading.Thread(target=load, name="moulin-menu-refresh", daemon=True)
        port.mapping_selection_refresh_task = {
            "results": results,
            "thread": thread,
        }
        thread.start()

    def poll_mapping_selection_refresh(self, port: Any) -> None:
        """Apply a completed post-action refresh from the main UI thread."""
        task = getattr(port, "mapping_selection_refresh_task", None)
        if not isinstance(task, dict):
            return
        try:
            outcome, value = task["results"].get_nowait()
        except queue.Empty:
            return
        if task is not getattr(port, "mapping_selection_refresh_task", None):
            return
        port.mapping_selection_refresh_task = None
        if outcome == "error":
            port.status = f"Menu refresh failed: {value}"
        else:
            port.apply_mapping_selection_cache(value)
        port.menu_dirty = True
        port.main_full_redraw = True

    def run_selected(self, port: Any) -> None:
        ui_action_execution.action_execution_controller(
            confirm_dialog=lambda content: self.confirm_action(port, content),
            show_message=port.show_message,
            schedule_refresh_after_action=lambda: self.schedule_mapping_selection_refresh(port),
        ).run_selected(port)


def app_ui_controller(
    *,
    app_dir: Path,
    default_config_path: Path,
    default_dockerfile: str,
    default_moulin_manifest: str,
    flash_bootloaders_tool: Path,
    xt_imager_tool: Path,
    remote_read_project_file: Callable[..., Any],
    manifest_cache: dict[tuple[str, ...], dict[str, Any]],
    env: dict[str, str],
    confirm_action: Callable[[Any, Any], bool],
) -> AppUiController:
    return AppUiController(
        app_dir=app_dir,
        default_config_path=default_config_path,
        default_dockerfile=default_dockerfile,
        default_moulin_manifest=default_moulin_manifest,
        flash_bootloaders_tool=flash_bootloaders_tool,
        xt_imager_tool=xt_imager_tool,
        remote_read_project_file=remote_read_project_file,
        manifest_cache=manifest_cache,
        env=env,
        confirm_action=confirm_action,
    )
