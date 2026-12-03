from __future__ import annotations

import os
import shlex
import signal
import subprocess
import sys
import unittest

import moulin_remote_client as client
from components.config.api import profiles as config_profiles
from components.remote.api import workflow
from components.remote.src.project import remote_project_maintenance_service
from components.remote.src.session import remote_session_command_service
from components.remote.test.command_adapter import commands

from components.remote.test.test_commands import sample_config


class RemoteCommandWorkflowServiceTests(unittest.TestCase):
    def test_session_commands_match_command_builders(self) -> None:
        config = sample_config()
        config_profiles.normalize_remote_profiles(config)
        config_profiles.normalize_project_profiles(config)
        service = self._service()

        self.assertIsInstance(service.session_service, commands.RemoteSessionCommandService)
        self.assertEqual(service.connect_command(config), commands.build_remote_connect_command_for_config(config))
        self.assertEqual(
            service.interactive_shell_command(config),
            commands.build_interactive_remote_shell_command_for_config(config),
        )

    def test_session_service_owns_connect_and_shell_use_cases(self) -> None:
        config = sample_config()
        config_profiles.normalize_remote_profiles(config)
        config_profiles.normalize_project_profiles(config)
        service = remote_session_command_service()
        calls: list[list[str]] = []

        self.assertEqual(service.connect_command_for_config(config), commands.build_remote_connect_command_for_config(config))
        self.assertEqual(
            service.interactive_shell_command_for_config(config),
            commands.build_interactive_remote_shell_command_for_config(config),
        )
        self.assertEqual(service.run_interactive_shell(config, lambda argv: calls.append(argv) or 31), 31)
        self.assertEqual(calls, [commands.build_interactive_remote_shell_command_for_config(config)])

    def test_project_repair_commands_match_command_builders(self) -> None:
        config = sample_config()
        config_profiles.normalize_remote_profiles(config)
        config_profiles.normalize_project_profiles(config)
        service = self._service()

        self.assertIsInstance(service.project_service, commands.RemoteProjectMaintenanceService)
        self.assertEqual(
            service.prepare_project_command(config),
            commands.build_remote_prepare_project_command_for_config(config),
        )
        self.assertIn("-tt", service.prepare_project_command(config))
        clean_project = shlex.join(service.clean_project_folder_command(config))
        self.assertIn("-tt", service.clean_project_folder_command(config))
        self.assertIn("Clean project folder", clean_project)
        self.assertIn("rm -rf", clean_project)
        self.assertIn("refusing to remove unsafe project directory", clean_project)
        self.assertEqual(
            service.checkout_git_ref_command(config),
            commands.build_remote_checkout_git_ref_command_for_config(config),
        )
        self.assertIn("-tt", service.checkout_git_ref_command(config))
        self.assertIn(
            "git stash push",
            shlex.join(service.stash_and_checkout_git_ref_command(config)),
        )
        stash_checkout = shlex.join(service.stash_and_checkout_git_ref_command(config))
        self.assertIn("-tt", service.stash_and_checkout_git_ref_command(config))
        self.assertIn("git add -A", stash_checkout)
        self.assertIn("git diff --cached --quiet", stash_checkout)
        clear_lock = shlex.join(service.clear_git_index_lock_command(config))
        self.assertIn(".git/index.lock", clear_lock)
        self.assertIn("rm -f", clear_lock)
        repair_checkout = shlex.join(service.repair_and_checkout_git_ref_command(config))
        self.assertIn("-tt", service.repair_and_checkout_git_ref_command(config))
        self.assertIn(".git/index.lock", repair_checkout)
        self.assertIn("rm -f", repair_checkout)
        self.assertIn("git add -A", repair_checkout)
        self.assertIn("git stash push", repair_checkout)
        self.assertIn("--include-untracked", repair_checkout)
        self.assertIn("git stash did not create a backup", repair_checkout)
        self.assertIn("working tree is still dirty", repair_checkout)
        self.assertIn("git reset --hard", repair_checkout)
        self.assertIn("git clean -fd", repair_checkout)
        self.assertIn("git checkout", repair_checkout)
        self.assertIn("git fetch origin --prune", repair_checkout)
        self.assertIn("git merge-base --is-ancestor", repair_checkout)
        self.assertIn("git merge --ff-only", repair_checkout)
        self.assertIn("moulin-backup-", repair_checkout)
        self.assertIn("saved divergent checkout", repair_checkout)
        self.assertIn('git reset --hard "origin/$selected_ref"', repair_checkout)

    def test_project_maintenance_service_owns_prepare_checkout_and_preflight(self) -> None:
        config = sample_config()
        config_profiles.normalize_remote_profiles(config)
        config_profiles.normalize_project_profiles(config)
        service = remote_project_maintenance_service()

        self.assertEqual(
            service.prepare_project_command_for_config(config),
            commands.build_remote_prepare_project_command_for_config(config),
        )
        clean_project = shlex.join(service.clean_project_folder_command_for_config(config))
        self.assertIn("Clean project folder", clean_project)
        self.assertIn("rm -rf", clean_project)
        self.assertIn("refusing to remove unsafe project directory", clean_project)
        self.assertEqual(
            service.checkout_git_ref_command_for_config(config),
            commands.build_remote_checkout_git_ref_command_for_config(config),
        )
        self.assertIn(
            "git stash push",
            shlex.join(service.stash_and_checkout_git_ref_command_for_config(config)),
        )
        stash_checkout = shlex.join(service.stash_and_checkout_git_ref_command_for_config(config))
        self.assertIn("git add -A", stash_checkout)
        self.assertIn("git diff --cached --quiet", stash_checkout)
        clear_lock = shlex.join(service.clear_git_index_lock_command_for_config(config))
        self.assertIn(".git/index.lock", clear_lock)
        self.assertIn("rm -f", clear_lock)
        repair_checkout = shlex.join(service.repair_and_checkout_git_ref_command_for_config(config))
        self.assertIn(".git/index.lock", repair_checkout)
        self.assertIn("rm -f", repair_checkout)
        self.assertIn("git add -A", repair_checkout)
        self.assertIn("git stash push", repair_checkout)
        self.assertIn("--include-untracked", repair_checkout)
        self.assertIn("git stash did not create a backup", repair_checkout)
        self.assertIn("working tree is still dirty", repair_checkout)
        self.assertIn("git reset --hard", repair_checkout)
        self.assertIn("git clean -fd", repair_checkout)
        self.assertIn("git checkout", repair_checkout)
        self.assertIn("git fetch origin --prune", repair_checkout)
        self.assertIn("git merge --ff-only", repair_checkout)
        self.assertEqual(
            service.preflight_command_for_config(config, "prod_img"),
            commands.build_remote_preflight_command_for_config(config, "prod_img"),
        )
        preflight = shlex.join(service.preflight_command_for_config(config, "prod_img"))
        self.assertIn("synced_ref=", preflight)
        self.assertIn("remote_ref=", preflight)
        self.assertIn("git_summary=clean", preflight)
        self.assertIn("diverged +$git_ahead/-$git_behind", preflight)
        self.assertIn("git=error:%s", preflight)

    def test_build_commands_match_command_builders(self) -> None:
        config = sample_config()
        config_profiles.normalize_remote_profiles(config)
        config_profiles.normalize_project_profiles(config)
        service = self._service()

        self.assertIsInstance(service.build_service, commands.RemoteBuildCommandService)
        self.assertFalse(hasattr(service.build_service, "run_cli_remote_command_for_config"))
        self.assertFalse(hasattr(service.build_service, "planner"))
        self.assertFalse(hasattr(service.build_service, "prepare_project_command_for_config"))
        self.assertFalse(hasattr(service.build_service, "checkout_git_ref_command_for_config"))
        self.assertFalse(hasattr(service.build_service, "preflight_command_for_config"))
        self.assertEqual(
            service.docker_image_command(config, docker_image="prod_img"),
            commands.build_remote_docker_command_for_config(
                config,
                docker_image="prod_img",
                default_dockerfile=client.DEFAULT_DOCKERFILE,
            ),
        )
        self.assertEqual(
            service.docker_shell_command(config, docker_image="prod_img"),
            commands.build_remote_docker_shell_command_for_config(config, docker_image="prod_img"),
        )
        repo_sync_command = service.repo_source_sync_command(
            config, docker_image="prod_img", force=False
        )
        repo_sync = shlex.join(repo_sync_command)
        self.assertIn("repo sync --fail-fast", repo_sync)
        self.assertNotIn("--force-sync", repo_sync)
        self.assertIn("-tt", repo_sync_command)
        self.assertIn(" -it --rm ", repo_sync)
        self.assertIn("ninja -t targets rule repo_init", repo_sync)
        self.assertIn("ninja -t targets rule repo_sync", repo_sync)
        self.assertIn("ninja $init_targets", repo_sync)
        self.assertIn("ninja $sync_targets", repo_sync)
        self.assertLess(
            repo_sync.index("ninja -t targets rule repo_init"),
            repo_sync.index("repo list -p"),
        )
        self.assertLess(
            repo_sync.index("repo list -p"),
            repo_sync.index("ninja $sync_targets"),
        )
        self.assertIn('[ -e "$project_dir/.git" ] || continue', repo_sync)
        self.assertIn('git -C "$project_dir" status --porcelain', repo_sync)
        self.assertIn("Inspecting Repo projects: %d/%d %s", repo_sync)
        self.assertIn("Inspected Repo projects: %d/%d", repo_sync)
        self.assertIn('"$project_index" "$project_count" "$project_dir"', repo_sync)
        self.assertIn("\\033[K", repo_sync)
        self.assertIn("Failed to list Repo projects", repo_sync)
        self.assertIn("Failed to inspect Repo workspace before synchronization", repo_sync)
        self.assertNotIn("repo forall -c", repo_sync)
        self.assertIn("exec \"$MRC_REPO_BIN\" sync --fail-fast \"$@\"", repo_sync)
        forced_repo_sync = shlex.join(
            service.repo_source_sync_command(config, docker_image="prod_img", force=True)
        )
        self.assertIn("repo sync --fail-fast --force-sync", forced_repo_sync)
        self.assertIn(
            "exec \"$MRC_REPO_BIN\" sync --fail-fast --force-sync \"$@\"",
            forced_repo_sync,
        )
        self.assertIn("repo list -p", forced_repo_sync)
        self.assertIn('git -C "$project_dir" status --porcelain', forced_repo_sync)
        self.assertNotIn("repo status --orphans", forced_repo_sync)
        components = [{"name": "domd", "builder_type": "yocto", "build_dir": "yocto", "work_dir": "build-domd"}]
        self.assertEqual(
            service.bitbake_cleanup_command(config, docker_image="prod_img", components=components),
            commands.build_remote_bitbake_cleanup_command_for_config(
                config,
                docker_image="prod_img",
                components=components,
            ),
        )
        self.assertEqual(
            service.moulin_regen_command(
                config,
                docker_image="prod_img",
                build_params={"ENABLE_ANDROID": "yes"},
            ),
            commands.build_remote_moulin_command_for_config(
                config,
                docker_image="prod_img",
                default_moulin_manifest=client.DEFAULT_MOULIN_MANIFEST,
                build_params={"ENABLE_ANDROID": "yes"},
            ),
        )
        self.assertEqual(
            service.product_build_command(
                config,
                docker_image="prod_img",
                targets="boot_artifacts full_ufs.img.gz",
            ),
            commands.build_remote_build_command_for_config(
                config,
                docker_image="prod_img",
                targets="boot_artifacts full_ufs.img.gz",
            ),
        )
        invalidate_components = [
            {"name": "doma_kernel", "builder_type": "bazel"},
            {"name": "doma", "builder_type": "android"},
        ]
        self.assertEqual(
            service.incremental_build_command(
                config,
                docker_image="prod_img",
                targets="doma_kernel doma",
                invalidate_components=invalidate_components,
            ),
            commands.build_remote_incremental_build_command_for_config(
                config,
                docker_image="prod_img",
                targets="doma_kernel doma",
                invalidate_components=invalidate_components,
            ),
        )
        yocto_impact = service.yocto_impact_command(
            config,
            docker_image="prod_img",
            targets="boot_artifacts full_ufs.img.gz",
        )
        self.assertIn("-tt", yocto_impact)
        self.assertIn("-it --rm prod_img", yocto_impact[-1])
        self.assertIn("-e PYTHONUNBUFFERED=1", yocto_impact[-1])
        self.assertIn("python3 -u - <<", yocto_impact[-1])
        self.assertIn("Impacted Yocto recipes", yocto_impact[-1])
        self.assertIn('ACTION = "analyze"', yocto_impact[-1])
        self.assertIn("[progress] step", yocto_impact[-1])
        self.assertIn("[progress] still running", yocto_impact[-1])
        self.assertIn("signal.signal(signal.SIGINT, handle_interrupt)", yocto_impact[-1])
        self.assertIn("signal.signal(signal.SIGINT, previous_handler)", yocto_impact[-1])
        self.assertIn("os.killpg(os.getpgrp(), signal.SIGINT)", yocto_impact[-1])
        self.assertIn("waiting for {label} to finish", yocto_impact[-1])
        self.assertIn("available_by_build_dir", yocto_impact[-1])
        self.assertIn("scan available recipes in", yocto_impact[-1])
        self.assertIn("elapsed:", yocto_impact[-1])
        self.assertIn("== yocto impact {ACTION} ==", yocto_impact[-1])
        self.assertIn('BUILD_DIRS = "".strip().split()', yocto_impact[-1])
        self.assertIn('ALLOW_EMPTY = "0" == "1"', yocto_impact[-1])
        self.assertIn('USE_CHANGED_FILES = "0" == "1"', yocto_impact[-1])
        self.assertIn(
            'BUILD_DIRS = "yocto/build-dom0".strip().split()',
            service.yocto_impact_command(
                config,
                docker_image="prod_img",
                targets="core-image-thin-initramfs",
                build_dirs=["yocto/build-dom0"],
            )[-1],
        )
        explicit_scope_impact = service.yocto_impact_command(
            config,
            docker_image="prod_img",
            targets="core-image-thin-initramfs",
            image_recipes=["core-image-thin-initramfs"],
            build_dirs=["yocto/build-dom0"],
        )[-1]
        self.assertIn("explicit_recipe_scope = bool(BUILD_DIRS and IMAGE_RECIPES)", explicit_scope_impact)
        self.assertIn("elif (recipes or IMAGE_RECIPES) and build_dirs:", explicit_scope_impact)
        self.assertIn(
            'IMAGE_RECIPES = "core-image-thin-initramfs".strip().split()',
            explicit_scope_impact,
        )
        changed_file_impact = service.yocto_impact_command(
            config,
            docker_image="prod_img",
            targets="core-image-thin-initramfs",
            changed_files=["layers/meta-xt-dom0-gen5/recipes-guests/domu/domu.bbappend"],
        )[-1]
        self.assertIn('USE_CHANGED_FILES = "1" == "1"', changed_file_impact)
        self.assertIn("CHANGED_FILES = json.loads", changed_file_impact)
        self.assertIn(
            'ALLOW_EMPTY = "1" == "1"',
            service.yocto_impact_command(
                config,
                docker_image="prod_img",
                targets="boot_artifacts full_ufs.img.gz",
                action="clean",
                allow_empty=True,
            )[-1],
        )
        self.assertIn(
            'ACTION = "clean-rebuild"',
            service.yocto_impact_command(
                config,
                docker_image="prod_img",
                targets="boot_artifacts full_ufs.img.gz",
                action="clean-rebuild",
            )[-1],
        )
        config_profiles.active_project(config)["yocto_image_recipes"] = "rcar-image-adas xt-rcar-image"
        yocto_clean_rebuild = service.yocto_impact_command(
            config,
            docker_image="prod_img",
            targets="boot_artifacts full_ufs.img.gz",
            action="clean-rebuild",
        )[-1]
        self.assertIn('IMAGE_RECIPES = "rcar-image-adas xt-rcar-image".strip().split()', yocto_clean_rebuild)
        self.assertIn("Configured Yocto image recipes", yocto_clean_rebuild)
        self.assertIn("cleansstate images", yocto_clean_rebuild)
        self.assertIn("rebuild images", yocto_clean_rebuild)

    def test_yocto_wrapper_waits_for_child_cleanup_after_interrupt(self) -> None:
        config = sample_config()
        config_profiles.normalize_remote_profiles(config)
        config_profiles.normalize_project_profiles(config)
        command = self._service().yocto_impact_command(
            config,
            docker_image="prod_img",
            targets="boot_artifacts",
        )
        remote_script = shlex.split(command[-1])[-1]
        generated = remote_script.split("python3 -u - <<'PY'\n", 1)[1].rsplit("\nPY", 1)[0]
        runtime = generated.split("\ndef bitbake_setup(", 1)[0]
        child = (
            "import signal, sys, time; "
            "signal.signal(signal.SIGINT, lambda *_: ("
            "print('child-cleanup-start', flush=True), "
            "time.sleep(0.2), "
            "print('child-cleanup-done', flush=True), "
            "sys.exit(9))); "
            "print('child-running', flush=True); "
            "time.sleep(30)"
        )
        child_command = f"{shlex.quote(sys.executable)} -c {shlex.quote(child)}"
        harness = runtime + f"\nraise SystemExit(run_shell({child_command!r}, label='test', step=1, total=1))\n"
        process = subprocess.Popen(
            [sys.executable, "-u", "-c", harness],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )

        output = ""
        while "child-running" not in output:
            line = process.stdout.readline()
            self.assertNotEqual(line, "", output)
            output += line
        os.killpg(process.pid, signal.SIGINT)
        remaining, _ = process.communicate(timeout=5)
        output += remaining

        self.assertEqual(process.returncode, 9)
        self.assertIn("Interrupt received; waiting for test to finish.", output)
        self.assertIn("child-cleanup-done", output)

    def test_yocto_wrapper_forwards_interrupt_received_during_child_spawn(self) -> None:
        config = sample_config()
        config_profiles.normalize_remote_profiles(config)
        config_profiles.normalize_project_profiles(config)
        command = self._service().yocto_impact_command(
            config,
            docker_image="prod_img",
            targets="boot_artifacts",
        )
        remote_script = shlex.split(command[-1])[-1]
        generated = remote_script.split("python3 -u - <<'PY'\n", 1)[1].rsplit("\nPY", 1)[0]
        runtime = generated.split("\ndef bitbake_setup(", 1)[0]
        harness = runtime + """
real_popen = subprocess.Popen
def interrupt_before_spawn(*args, **kwargs):
    os.kill(os.getpid(), signal.SIGINT)
    subprocess.Popen = real_popen
    return real_popen(*args, **kwargs)
subprocess.Popen = interrupt_before_spawn
raise SystemExit(run_shell("sleep 30", label="spawn", step=1, total=1))
"""

        process = subprocess.run(
            [sys.executable, "-u", "-c", harness],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=5,
            start_new_session=True,
            check=False,
        )

        self.assertNotEqual(process.returncode, 0)
        self.assertIn("Interrupt received; waiting for spawn to finish.", process.stdout)

    def test_workflow_owns_cli_remote_command_routing(self) -> None:
        config = sample_config()
        config_profiles.normalize_remote_profiles(config)
        config_profiles.normalize_project_profiles(config)
        service = self._service()
        calls: list[list[str]] = []
        context = {
            "docker_image": "prod_img",
            "build_params": {"ENABLE_ANDROID": "yes"},
            "build_targets": "boot_artifacts full_ufs.img.gz",
        }

        service.run_cli_command(
            config,
            "regen-moulin",
            runtime_context=lambda: context,
            structured_script=commands.build_structured_script,
            runner=lambda argv: calls.append(argv),
        )

        self.assertEqual(
            calls,
            [
                service.moulin_regen_command(
                    config,
                    docker_image="prod_img",
                    build_params={"ENABLE_ANDROID": "yes"},
                )
            ],
        )

    def test_workflow_routes_bitbake_cleanup_to_build_host_command(self) -> None:
        config = sample_config()
        config_profiles.normalize_remote_profiles(config)
        config_profiles.normalize_project_profiles(config)
        service = self._service()
        calls: list[list[str]] = []
        context = {
            "docker_image": "prod_img",
            "build_params": {"ENABLE_ANDROID": "yes"},
            "build_targets": "boot_artifacts full_ufs.img.gz",
            "component_builders": [{"name": "domd", "builder_type": "yocto", "build_dir": "yocto", "work_dir": "build-domd"}],
        }

        service.run_cli_command(
            config,
            "cleanup-bitbake",
            runtime_context=lambda: context,
            structured_script=commands.build_structured_script,
            runner=lambda argv: calls.append(argv),
        )

        self.assertEqual(
            calls,
            [
                service.bitbake_cleanup_command(
                    config,
                    docker_image="prod_img",
                    components=[{"name": "domd", "builder_type": "yocto", "build_dir": "yocto", "work_dir": "build-domd"}],
                )
            ],
        )

    def test_workflow_routes_yocto_impact_to_build_host_command(self) -> None:
        config = sample_config()
        config_profiles.normalize_remote_profiles(config)
        config_profiles.normalize_project_profiles(config)
        service = self._service()
        calls: list[list[str]] = []
        context = {
            "docker_image": "prod_img",
            "build_params": {"ENABLE_ANDROID": "yes"},
            "build_targets": "boot_artifacts full_ufs.img.gz",
        }

        service.run_cli_command(
            config,
            "yocto-impact",
            runtime_context=lambda: context,
            structured_script=commands.build_structured_script,
            runner=lambda argv: calls.append(argv),
        )

        self.assertEqual(
            calls,
            [
                service.yocto_impact_command(
                    config,
                    docker_image="prod_img",
                    targets="boot_artifacts full_ufs.img.gz",
                )
            ],
        )

    def test_workflow_routes_yocto_impact_action_commands(self) -> None:
        config = sample_config()
        config_profiles.normalize_remote_profiles(config)
        config_profiles.normalize_project_profiles(config)
        service = self._service()
        context = {
            "docker_image": "prod_img",
            "build_params": {"ENABLE_ANDROID": "yes"},
            "build_targets": "boot_artifacts full_ufs.img.gz",
        }
        expected_actions = {
            "yocto-impact-clean": "clean",
            "yocto-impact-rebuild": "rebuild",
            "yocto-impact-clean-rebuild": "clean-rebuild",
        }

        for command, action in expected_actions.items():
            with self.subTest(command=command):
                calls: list[list[str]] = []

                service.run_cli_command(
                    config,
                    command,
                    runtime_context=lambda: context,
                    structured_script=commands.build_structured_script,
                    runner=lambda argv: calls.append(argv),
                )

                self.assertEqual(
                    calls,
                    [
                        service.yocto_impact_command(
                            config,
                            docker_image="prod_img",
                            targets="boot_artifacts full_ufs.img.gz",
                            action=action,
                        )
                    ],
                )

    def test_workflow_routes_connect_without_runtime_context(self) -> None:
        config = sample_config()
        config_profiles.normalize_remote_profiles(config)
        config_profiles.normalize_project_profiles(config)
        service = self._service()
        calls: list[list[str]] = []

        service.run_cli_command(
            config,
            "connect",
            runtime_context=lambda: (_ for _ in ()).throw(AssertionError("runtime context should not be read")),
            structured_script=commands.build_structured_script,
            runner=lambda argv: calls.append(argv),
        )

        self.assertEqual(calls, [service.interactive_shell_command(config)])

    def _service(self) -> workflow.RemoteCommandWorkflowService:
        return workflow.remote_command_workflow_service(
            default_dockerfile=client.DEFAULT_DOCKERFILE,
            default_moulin_manifest=client.DEFAULT_MOULIN_MANIFEST,
        )


if __name__ == "__main__":
    unittest.main()
