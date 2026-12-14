"""Remote build command service."""

from __future__ import annotations

import base64
import json
import shlex
from typing import Any, Callable

from components.config.api import accessors as config_accessors
from components.remote.src import session as remote_session
from components.remote.src import transport


class RemoteBuildCommandService:
    """Own build-host Docker, Moulin, Ninja, and status command use cases."""

    def __init__(self) -> None:
        self.session_service = remote_session.remote_session_command_service()

    def docker_command(self, remote: str, project_dir: str, docker_image: str, dockerfile: str) -> list[str]:
        if not docker_image:
            raise SystemExit("Docker image name is not configured")
        if not dockerfile:
            raise SystemExit("Dockerfile is not configured")
        command = (
            f"DOCKER_BUILDKIT=1 docker build . -f {shlex.quote(dockerfile)} "
            '--build-arg "USER_ID=$(id -u)" '
            '--build-arg "USER_GID=$(id -g)" '
            f"-t {shlex.quote(docker_image + ':latest')}"
        )
        return self.session_service.remote_shell_command(
            remote,
            project_dir,
            command,
            tty="-tt",
        )

    def docker_command_for_config(
        self,
        config: dict[str, Any],
        *,
        docker_image: str,
        default_dockerfile: str,
    ) -> list[str]:
        return self.docker_command(
            config_accessors.remote_spec_for_config(config),
            config_accessors.remote_project_dir_for_config(config),
            docker_image,
            config_accessors.configured_dockerfile_for_config(config, default_dockerfile),
        )

    def run_docker_for_config(
        self,
        config: dict[str, Any],
        *,
        docker_image: str,
        default_dockerfile: str,
        runner: Callable[[list[str]], Any],
    ) -> None:
        runner(
            self.docker_command_for_config(
                config,
                docker_image=docker_image,
                default_dockerfile=default_dockerfile,
            )
        )

    def docker_shell_command(self, remote: str, project_dir: str, docker_image: str) -> list[str]:
        if not docker_image:
            raise SystemExit("Docker image name is not configured")
        if not project_dir:
            raise SystemExit("Remote project directory is not configured")
        command = self.product_docker_shell_command(project_dir, docker_image)
        return transport.ssh_command(remote, f"cd {shlex.quote(project_dir)} && {command}", tty="-t")

    def docker_shell_command_for_config(
        self,
        config: dict[str, Any],
        *,
        docker_image: str,
    ) -> list[str]:
        return self.docker_shell_command(
            config_accessors.remote_spec_for_config(config),
            config_accessors.remote_project_dir_for_config(config),
            docker_image,
        )

    def bitbake_cleanup_command(
        self,
        remote: str,
        project_dir: str,
        docker_image: str,
        components: list[dict[str, Any]],
    ) -> list[str]:
        if not docker_image:
            raise SystemExit("Docker image name is not configured")
        payload = base64.b64encode(json.dumps(components, sort_keys=True).encode("utf-8")).decode("ascii")
        script = r'''
from __future__ import annotations

import base64
import json
import shlex
import subprocess
from pathlib import Path, PurePosixPath


DOCKER_IMAGE = "__DOCKER_IMAGE__"
COMPONENTS = json.loads(base64.b64decode("__COMPONENTS_B64__").decode("utf-8"))


def run(command: str, *, label: str, check: bool = False) -> int:
    print()
    print(label)
    print("$", command)
    rc = subprocess.run(command, shell=True, executable="/bin/bash", check=False).returncode
    print("exit:", rc)
    if check and rc != 0:
        raise SystemExit(rc)
    return rc


def timeout_command(seconds: int, command: str) -> str:
    quoted = shlex.quote(command)
    return (
        f"if command -v timeout >/dev/null 2>&1; then "
        f"timeout {seconds}s bash -lc {quoted}; "
        f"else bash -lc {quoted}; fi"
    )


def safe_relative_path(raw: str) -> str:
    text = raw.strip()
    if not text or text.startswith("/") or text.startswith("~"):
        return ""
    path = PurePosixPath(text)
    if any(part in {"", ".", ".."} for part in path.parts):
        return ""
    return str(path)


def component_build_dir(component: dict[str, object]) -> str:
    if component.get("builder_type") != "yocto":
        return ""
    build_dir = safe_relative_path(str(component.get("build_dir", "")))
    work_dir = safe_relative_path(str(component.get("work_dir", "")))
    if work_dir:
        return str(PurePosixPath(build_dir or "yocto") / work_dir)
    if build_dir and PurePosixPath(build_dir).name.startswith("build-"):
        return build_dir
    name = safe_relative_path(str(component.get("name", "")))
    return str(PurePosixPath(build_dir or "yocto") / f"build-{name}") if name else ""


build_dirs: list[str] = []
seen: set[str] = set()
for component in COMPONENTS:
    build_dir = component_build_dir(component)
    if build_dir and build_dir not in seen:
        seen.add(build_dir)
        build_dirs.append(build_dir)

for conf in sorted(Path("yocto").glob("build-*/conf/bblayers.conf")):
    build_dir = str(conf.parent.parent)
    if build_dir not in seen:
        seen.add(build_dir)
        build_dirs.append(build_dir)

print("docker image:", DOCKER_IMAGE)
print("bitbake build dirs:", " ".join(build_dirs) or "<none>")

image_filters = [DOCKER_IMAGE]
if ":" not in DOCKER_IMAGE:
    image_filters.append(DOCKER_IMAGE + ":latest")
docker_ps_commands = " ".join(
    "docker ps -q --filter ancestor=" + shlex.quote(image) + " 2>/dev/null;"
    for image in image_filters
)
run(
    "ids=$( { " + docker_ps_commands + " } | sort -u); "
    "if [ -n \"$ids\" ]; then docker kill $ids; else echo 'no running containers for image'; fi",
    label="kill running Docker containers for configured image",
)

for build_dir in build_dirs:
    path = Path(build_dir)
    if not (path / "conf/bblayers.conf").exists():
        print()
        print("skip missing Yocto build dir:", build_dir)
        continue
    setup = f". yocto/openembedded-core/oe-init-build-env {shlex.quote(build_dir)} >/dev/null"
    run(timeout_command(10, setup + " && bitbake -m"), label=f"ask BitBake server to stop in {build_dir} with timeout")
    run(
        "pkill -f "
        + shlex.quote(f"bitbake.*{build_dir}|bitbake-server.*{build_dir}|bitbake-worker.*{build_dir}|hashserv.*{build_dir}")
        + " || true",
        label=f"kill stuck BitBake processes for {build_dir}",
    )
    run(
        "find "
        + shlex.quote(build_dir)
        + r" -maxdepth 2 \( -name 'bitbake.lock' -o -name '.lock' -o -name 'bitbake.sock' -o -name 'hashserve.sock' -o -name 'bitbake-cookerdaemon.log' \) -print -delete",
        label=f"remove BitBake locks and sockets in {build_dir}",
    )

if not build_dirs:
    raise SystemExit(1)
'''
        inner_script = (
            script.replace("__DOCKER_IMAGE__", docker_image.replace("\\", "\\\\").replace('"', '\\"'))
            .replace("__COMPONENTS_B64__", payload)
        )
        command = "python3 -u - <<'PY'\n" + inner_script + "\nPY"
        return self.session_service.remote_shell_command(
            remote,
            project_dir,
            command,
        )

    def bitbake_cleanup_command_for_config(
        self,
        config: dict[str, Any],
        *,
        docker_image: str,
        components: list[dict[str, Any]],
    ) -> list[str]:
        return self.bitbake_cleanup_command(
            config_accessors.remote_spec_for_config(config),
            config_accessors.remote_project_dir_for_config(config),
            docker_image,
            components,
        )

    def run_bitbake_cleanup_for_config(
        self,
        config: dict[str, Any],
        *,
        docker_image: str,
        components: list[dict[str, Any]],
        runner: Callable[[list[str]], Any],
    ) -> None:
        runner(
            self.bitbake_cleanup_command_for_config(
                config,
                docker_image=docker_image,
                components=components,
            )
        )

    def product_docker_command(
        self,
        project_dir: str,
        docker_image: str,
        inner_command: str,
        *,
        tty: bool = False,
    ) -> str:
        workspace = shlex.quote(project_dir)
        image = shlex.quote(docker_image)
        inner = shlex.quote(f"cd /home/builder/workspace && {inner_command}")
        docker_flags = "-it" if tty else "-i"
        return (
            "docker run --network=host --privileged --security-opt apparmor=unconfined "
            "-e PYTHONUNBUFFERED=1 "
            '-v "$HOME"/.ssh:/home/builder/.ssh '
            '--mount type=bind,source="$HOME"/.gitconfig,target=/home/builder/.gitconfig '
            '--mount type=bind,source="$HOME"/.git-credentials,target=/home/builder/.git-credentials '
            f"-v {workspace}:/home/builder/workspace "
            f"{docker_flags} --rm {image} /bin/bash -lc {inner}"
        )

    def product_docker_shell_command(self, project_dir: str, docker_image: str) -> str:
        workspace = shlex.quote(project_dir)
        image = shlex.quote(docker_image)
        return (
            "docker run --network=host --privileged --security-opt apparmor=unconfined "
            "-e PYTHONUNBUFFERED=1 "
            '-v "$HOME"/.ssh:/home/builder/.ssh '
            '--mount type=bind,source="$HOME"/.gitconfig,target=/home/builder/.gitconfig '
            '--mount type=bind,source="$HOME"/.git-credentials,target=/home/builder/.git-credentials '
            f"-v {workspace}:/home/builder/workspace "
            f"-it --rm {image} /bin/bash -lc 'cd /home/builder/workspace && exec bash -l'"
        )

    def product_docker_command_for_config(self, config: dict[str, Any], docker_image: str, inner_command: str) -> str:
        return self.product_docker_command(
            config_accessors.remote_project_dir_for_config(config),
            docker_image,
            inner_command,
        )

    def moulin_command(
        self,
        remote: str,
        project_dir: str,
        docker_image: str,
        manifest_name: str,
        build_params: dict[str, str],
    ) -> list[str]:
        params = " ".join(
            f"--{shlex.quote(name)} {shlex.quote(value)}"
            for name, value in sorted(build_params.items())
        )
        inner = f"moulin {shlex.quote(manifest_name)}" + (f" {params}" if params else "")
        return self.session_service.remote_shell_command(
            remote,
            project_dir,
            self.product_docker_command(project_dir, docker_image, inner, tty=True),
            tty="-tt",
        )

    def moulin_command_for_config(
        self,
        config: dict[str, Any],
        *,
        docker_image: str,
        default_moulin_manifest: str,
        build_params: dict[str, str],
    ) -> list[str]:
        return self.moulin_command(
            config_accessors.remote_spec_for_config(config),
            config_accessors.remote_project_dir_for_config(config),
            docker_image,
            config_accessors.moulin_manifest_name_for_config(config, default_moulin_manifest),
            build_params=build_params,
        )

    def repo_source_sync_command(
        self,
        remote: str,
        project_dir: str,
        docker_image: str,
        *,
        force: bool,
    ) -> list[str]:
        sync_flags = "--fail-fast --force-sync" if force else "--fail-fast"
        script = (
            "set -eu; "
            "init_targets=; sync_targets=; "
            "if [ -f build.ninja ]; then "
            "init_targets=$(ninja -t targets rule repo_init | sed 's/: repo_init$//'); "
            "sync_targets=$(ninja -t targets rule repo_sync | sed 's/: repo_sync$//'); "
            "if [ -n \"$init_targets\" ]; then "
            "printf 'Applying Repo manifests from generated Ninja targets:\\n%s\\n' \"$init_targets\"; "
            "ninja $init_targets; "
            "fi; "
            "fi; "
            "found=0; "
            "repo_dirs=$(find . -mindepth 2 -maxdepth 5 -type d -name .repo -print); "
            "for repo_dir in $repo_dirs; do source_dir=${repo_dir%/.repo}; found=1; "
            "printf 'Checking Repo workspace: %s\\n' \"$source_dir\"; "
            "if status=$(cd \"$source_dir\" && "
            "project_dirs=$(repo list -p) || { "
            "printf 'Failed to list Repo projects in: %s\\n' \"$source_dir\" >&2; exit 3; }; "
            "project_count=$(printf '%s\\n' \"$project_dirs\" | awk 'NF { count += 1 } END { print count + 0 }'); "
            "printf '%s\\n' \"$project_dirs\" | { "
            "project_index=0; "
            "while IFS= read -r project_dir; do "
            "[ -n \"$project_dir\" ] || continue; "
            "project_index=$((project_index + 1)); "
            "printf '\\rInspecting Repo projects: %d/%d %s\\033[K' "
            "\"$project_index\" \"$project_count\" \"$project_dir\" >&2; "
            "[ -e \"$project_dir/.git\" ] || continue; "
            "changes=$(git -C \"$project_dir\" status --porcelain) || { "
            "printf 'Failed to inspect Repo project: %s\\n' \"$project_dir\" >&2; exit 3; }; "
            "if [ -n \"$changes\" ]; then "
            "printf \"project %s\\n%s\\n\" \"$project_dir\" \"$changes\"; fi; "
            "done; "
            "printf '\\rInspected Repo projects: %d/%d\\033[K\\n' "
            "\"$project_index\" \"$project_count\" >&2; }); then :; else "
            "printf 'Failed to inspect Repo workspace before synchronization: %s\\n' "
            "\"$source_dir\" >&2; exit 3; fi; "
            "if [ -n \"$status\" ]; then "
            "printf 'Local Repo workspace changes prevent synchronization:\\n%s\\n' \"$status\" >&2; exit 2; fi; "
            f"if [ -z \"$sync_targets\" ]; then (cd \"$source_dir\" && repo sync {sync_flags}); fi; "
            "done; "
            "if [ \"$found\" -eq 0 ]; then printf 'No Repo source workspaces found; nothing to synchronize.\\n'; "
            "elif [ -n \"$sync_targets\" ]; then "
            "repo_bin=$(command -v repo); wrapper_dir=$(mktemp -d); "
            "trap 'rm -r -- \"$wrapper_dir\"' EXIT; "
            f"printf '%s\\n' '#!/bin/sh' 'if [ \"$1\" = sync ]; then' 'shift' "
            f"'exec \"$MRC_REPO_BIN\" sync {sync_flags} \"$@\"' 'fi' "
            "'exec \"$MRC_REPO_BIN\" \"$@\"' > \"$wrapper_dir/repo\"; "
            "chmod 0700 \"$wrapper_dir/repo\"; "
            "printf 'Synchronizing generated Ninja Repo targets:\\n%s\\n' \"$sync_targets\"; "
            "MRC_REPO_BIN=\"$repo_bin\" PATH=\"$wrapper_dir:$PATH\" ninja $sync_targets; "
            "fi"
        )
        return self.session_service.remote_shell_command(
            remote,
            project_dir,
            self.product_docker_command(project_dir, docker_image, script, tty=True),
            tty="-tt",
        )

    def repo_source_sync_command_for_config(
        self,
        config: dict[str, Any],
        *,
        docker_image: str,
        force: bool,
    ) -> list[str]:
        return self.repo_source_sync_command(
            config_accessors.remote_spec_for_config(config),
            config_accessors.remote_project_dir_for_config(config),
            docker_image,
            force=force,
        )

    def moulin_git_fetch_command(
        self, config: dict[str, Any], *, docker_image: str
    ) -> list[str]:
        script = """\
set -eu
if [ ! -f build.ninja ]; then
    printf '%s\\n' 'build.ninja is missing. Enable Regenerate Moulin/Ninja.' >&2
    exit 1
fi

targets=$(ninja -t targets rule git_checkout)
if [ -z "$targets" ]; then
    printf '%s\\n' 'No Moulin Git checkout targets found.'
    exit 0
fi
mapfile -t checkout_targets <<< "$targets"

export MRC_GIT_BIN
MRC_GIT_BIN=$(command -v git)
wrapper_dir=$(mktemp -d)
trap 'rm -r -- "$wrapper_dir"' EXIT
cat > "$wrapper_dir/git" <<'GIT_WRAPPER'
#!/bin/bash
set -eu
# Moulin emits: git -C <directory> checkout [options] <revision>
if [ "$#" -ge 4 ] && [ "$1" = -C ] && [ "$3" = checkout ]; then
    repository=$2
    revision=${@: -1}
    if ! "$MRC_GIT_BIN" -C "$repository" rev-parse --verify --quiet --end-of-options "$revision^{commit}" >/dev/null; then
        printf 'Fetching %s in %s\\n' "$revision" "$repository"
        if [[ $revision =~ ^([[:xdigit:]]{40}|[[:xdigit:]]{64})$ ]]; then
            "$MRC_GIT_BIN" -C "$repository" fetch --no-tags origin "$revision"
        else
            "$MRC_GIT_BIN" -C "$repository" fetch origin
        fi
    fi
fi
exec "$MRC_GIT_BIN" "$@"
GIT_WRAPPER
chmod 0700 "$wrapper_dir/git"
PATH="$wrapper_dir:$PATH" ninja -- "${checkout_targets[@]}"
"""
        project_dir = config_accessors.remote_project_dir_for_config(config)
        return self.session_service.remote_shell_command(
            config_accessors.remote_spec_for_config(config),
            project_dir,
            self.product_docker_command(project_dir, docker_image, script, tty=True),
            tty="-tt",
        )

    def run_moulin_for_config(
        self,
        config: dict[str, Any],
        *,
        docker_image: str,
        default_moulin_manifest: str,
        build_params: dict[str, str],
        runner: Callable[[list[str]], Any],
    ) -> None:
        runner(
            self.moulin_command_for_config(
                config,
                docker_image=docker_image,
                default_moulin_manifest=default_moulin_manifest,
                build_params=build_params,
            )
        )

    def build_command(self, remote: str, project_dir: str, docker_image: str, targets: str) -> list[str]:
        quoted_targets = " ".join(shlex.quote(target) for target in shlex.split(targets))
        return self.session_service.remote_shell_command(
            remote,
            project_dir,
            self.product_docker_command(
                project_dir,
                docker_image,
                f"ninja {quoted_targets}",
                tty=True,
            ),
            tty="-tt",
        )

    def incremental_build_command(
        self,
        remote: str,
        project_dir: str,
        docker_image: str,
        targets: str,
        invalidate_components: list[dict[str, Any]],
    ) -> list[str]:
        target_names = shlex.split(targets)
        expected_rules = {
            str(component.get("name", "")): {
                "android": "android_build",
                "bazel": "bazel_build",
            }.get(str(component.get("builder_type", "")), "")
            for component in invalidate_components
            if str(component.get("name", "")).strip()
        }
        expected_rules = {name: rule for name, rule in expected_rules.items() if rule}
        script = r'''
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


TARGETS = __TARGETS__
EXPECTED_RULES = __EXPECTED_RULES__


def query_edge(target: str) -> tuple[str, list[str]]:
    result = subprocess.run(
        ["ninja", "-t", "query", target],
        check=False,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    if result.returncode:
        print(result.stdout, end="")
        raise SystemExit(result.returncode)

    rule = ""
    inputs: list[str] = []
    reading_inputs = False
    for line in result.stdout.splitlines()[1:]:
        if line.startswith("  input: "):
            rule = line.removeprefix("  input: ").strip()
            reading_inputs = True
            continue
        if line == "  outputs:":
            break
        if reading_inputs and line.startswith("    "):
            inputs.append(line.strip())
    return rule, inputs


def builder_output(target: str, expected_rule: str) -> str:
    rule, inputs = query_edge(target)
    if rule == expected_rule:
        return target
    if rule != "phony":
        raise SystemExit(
            f"Cannot invalidate {target}: expected phony or {expected_rule} edge, got {rule or '<none>'}"
        )
    for candidate in inputs:
        candidate_rule, _candidate_inputs = query_edge(candidate)
        if candidate_rule == expected_rule:
            return candidate
    raise SystemExit(f"Cannot find {expected_rule} output behind Ninja target {target}")


def remove_path(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


def restore_backups(backups: list[tuple[Path, Path]]) -> None:
    for output, backup in backups:
        remove_path(output)
        backup.rename(output)


root = Path.cwd()
outputs: list[tuple[str, Path]] = []
seen: set[Path] = set()
for target, expected_rule in EXPECTED_RULES.items():
    raw_output = builder_output(target, expected_rule)
    output = Path(os.path.abspath(raw_output))
    if os.path.commonpath((str(root), str(output))) != str(root):
        raise SystemExit(f"Refusing to invalidate output outside the project: {raw_output}")
    if output in seen:
        continue
    seen.add(output)
    outputs.append((target, output))

backup_root = Path(tempfile.mkdtemp(prefix=".mrc-ninja-backup-", dir=root))
backups: list[tuple[Path, Path]] = []
try:
    for target, output in outputs:
        print(f"Invalidate Ninja target {target}: {output.relative_to(root)}")
        if os.path.lexists(output):
            backup = backup_root / str(len(backups))
            output.rename(backup)
            backups.append((output, backup))

    ninja = subprocess.Popen(["ninja", *TARGETS])
    try:
        result = ninja.wait()
    except KeyboardInterrupt:
        print("Interrupt received; waiting for Ninja cleanup to finish.", file=sys.stderr)
        while True:
            try:
                result = ninja.wait()
                break
            except KeyboardInterrupt:
                continue
    if result == 0:
        missing = [str(output.relative_to(root)) for _target, output in outputs if not os.path.lexists(output)]
        if missing:
            print("Ninja did not recreate invalidated outputs: " + ", ".join(missing))
            result = 1

    if result != 0:
        raise SystemExit(result)
except KeyboardInterrupt:
    print("Incremental build interrupted before Ninja started; restoring invalidated outputs.", file=sys.stderr)
    restore_backups(backups)
    raise SystemExit(130)
except BaseException:
    restore_backups(backups)
    raise
finally:
    shutil.rmtree(backup_root, ignore_errors=True)
'''
        inner = "python3 - <<'PY'\n" + script.replace("__TARGETS__", repr(target_names)).replace(
            "__EXPECTED_RULES__", repr(expected_rules)
        ) + "\nPY"
        return self.session_service.remote_shell_command(
            remote,
            project_dir,
            self.product_docker_command(project_dir, docker_image, inner, tty=True),
            tty="-tt",
        )

    def component_clean_command(
        self,
        remote: str,
        project_dir: str,
        docker_image: str,
        components: list[dict[str, Any]],
        *,
        mode: str,
        dry_run: bool = True,
    ) -> list[str]:
        mode = mode.strip()
        if mode not in {"artifacts", "directory", "build_output", "yocto_component_clean", "yocto_component_sstate", "bitbake_cache", "all"}:
            raise ValueError(f"unsupported clean mode: {mode}")
        payload = base64.b64encode(json.dumps(components, sort_keys=True).encode("utf-8")).decode("ascii")
        script = r'''
from __future__ import annotations

import base64
import json
import os
import shlex
import subprocess
from pathlib import Path, PurePosixPath


MODE = "__MODE__"
DRY_RUN = "__DRY_RUN__" == "1"
COMPONENTS = json.loads(base64.b64decode("__COMPONENTS_B64__").decode("utf-8"))


def run(command: str, *, label: str) -> int:
    print()
    print(label)
    print("$", command)
    if DRY_RUN:
        return 0
    return subprocess.run(command, shell=True, executable="/bin/bash", check=False).returncode


def safe_relative_path(raw: str) -> str:
    text = raw.strip()
    if not text or text.startswith("/") or text.startswith("~"):
        return ""
    path = PurePosixPath(text)
    if any(part in {"", ".", ".."} for part in path.parts):
        return ""
    return str(path)


def artifact_paths(component: dict[str, object]) -> list[str]:
    result: list[str] = []
    for key in ("target_images", "artifacts"):
        values = component.get(key, [])
        if isinstance(values, list):
            result.extend(str(value) for value in values)
    target = str(component.get("target", "")).strip()
    suffixes = (".img", ".img.gz", ".wic", ".wic.gz", ".bmap", ".dtb", ".dtbo", ".cpio", ".cpio.gz")
    if "/" in target or target.endswith(suffixes):
        result.append(target)
    seen: set[str] = set()
    clean: list[str] = []
    for raw in result:
        path = safe_relative_path(raw)
        if path and path not in seen:
            seen.add(path)
            clean.append(path)
    return clean


def ninja_clean_target(component: dict[str, object]) -> str:
    target = str(component.get("target", "") or component.get("name", "")).strip()
    if not target or target.startswith("-") or target.startswith("//"):
        return ""
    return target


def remove_artifacts(component: dict[str, object]) -> int:
    paths = artifact_paths(component)
    if paths:
        quoted = " ".join(shlex.quote(path) for path in paths)
        return run(f"rm -rf -- {quoted}", label=f"remove artifacts for {component.get('name')}")
    target = ninja_clean_target(component)
    if not target:
        print(f"skip artifact cleanup for {component.get('name')}: no manifest artifacts or Ninja target")
        return 0
    return run(f"ninja -t clean {shlex.quote(target)}", label=f"clean ninja target for {component.get('name')}")


def remove_component_directory(component: dict[str, object]) -> int:
    build_dir = safe_relative_path(str(component.get("build_dir", "")))
    if not build_dir:
        return 0
    if component.get("builder_type") == "yocto":
        build_path = PurePosixPath(build_dir)
        if not build_path.name.startswith("build-"):
            name = safe_relative_path(str(component.get("name", "")))
            if not name:
                return 0
            build_dir = str(build_path / f"build-{name}")
    return run(f"rm -rf -- {shlex.quote(build_dir)}", label=f"remove component directory for {component.get('name')}")


def build_output_paths(component: dict[str, object]) -> list[str]:
    build_dir = safe_relative_path(str(component.get("build_dir", "")))
    if not build_dir:
        return []
    builder_type = str(component.get("builder_type", ""))
    if builder_type == "android":
        return [str(PurePosixPath(build_dir) / "out")]
    return []


def remove_build_output(component: dict[str, object]) -> int:
    is_yocto = component.get("builder_type") == "yocto"
    paths = yocto_build_output_paths(component) if is_yocto else build_output_paths(component)
    if not paths:
        if not is_yocto:
            print(f"ERROR: build output cleanup is not supported for {component.get('name')}")
        return 1
    quoted = " ".join(shlex.quote(path) for path in paths)
    return run(f"rm -rf -- {quoted}", label=f"remove build output for {component.get('name')}")


def bitbake_setup(build_dir: Path) -> str:
    return f". yocto/openembedded-core/oe-init-build-env {shlex.quote(str(build_dir))} >/dev/null"


def output_tail(text: str, *, limit: int = 12) -> str:
    lines = [line.rstrip() for line in text.splitlines() if line.strip()]
    return "\n".join(lines[-limit:])


def bitbake_env_value(build_dir: Path, recipe: str, variable: str) -> tuple[str, int, str]:
    command = f"{bitbake_setup(build_dir)} && bitbake -e {shlex.quote(recipe)}"
    result = subprocess.run(command, shell=True, executable="/bin/bash", text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode != 0:
        detail = output_tail(result.stderr) or output_tail(result.stdout)
        return "", result.returncode, detail
    prefix = f'{variable}="'
    for line in result.stdout.splitlines():
        if line.startswith(prefix) and line.endswith('"'):
            return line[len(prefix):-1], 0, ""
    return "", 1, f"{variable} was not present in bitbake -e output"


def safe_resolved_output_path(build_dir: Path, raw: str) -> str:
    text = raw.strip()
    if not text:
        return ""
    path = Path(text)
    if path.is_absolute():
        try:
            return str(path.resolve().relative_to(Path.cwd().resolve()))
        except ValueError:
            return ""
    clean = safe_relative_path(text)
    if not clean:
        return ""
    return str(build_dir / clean)


def yocto_build_output_paths(component: dict[str, object]) -> list[str]:
    name = str(component.get("name", "")).strip()
    recipe = str(component.get("target", "")).strip()
    if not recipe:
        print(f"ERROR: no Yocto recipe target for {name or '<unnamed>'}")
        return []
    build_dirs, exact_build_dir = yocto_component_build_dirs(component)
    if not build_dirs:
        print(f"ERROR: no Yocto build directories found for {name or recipe}")
        return []
    paths: list[str] = []
    for build_dir in build_dirs:
        if not exact_build_dir:
            found, probe_rc = bitbake_recipe_probe(build_dir, recipe)
            if not found:
                reason = f"probe exit {probe_rc}" if probe_rc not in (0, 1) else "recipe not available"
                print(f"skip {name or recipe} in {build_dir}: {reason}")
                continue
        tmpdir, env_rc, env_detail = bitbake_env_value(build_dir, recipe, "TMPDIR")
        if env_rc != 0:
            print(f"skip {name or recipe} in {build_dir}: failed to read TMPDIR with bitbake -e rc={env_rc}")
            if env_detail:
                print(env_detail)
            continue
        path = safe_resolved_output_path(build_dir, tmpdir)
        if not path:
            print(f"skip {name or recipe} in {build_dir}: unsafe TMPDIR {tmpdir!r}")
            continue
        paths.append(path)
        break
    if not paths:
        print(f"ERROR: selected Yocto component {name or recipe} target {recipe} has no safe BitBake TMPDIR")
    return paths


def bitbake_recipe_probe(build_dir: Path, recipe: str) -> tuple[bool, int]:
    command = f"{bitbake_setup(build_dir)} && bitbake -s {shlex.quote(recipe)}"
    result = subprocess.run(command, shell=True, executable="/bin/bash", text=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    if result.returncode not in (0, 1):
        return False, result.returncode
    return any(line.split()[:1] == [recipe] or line.split()[:1] == [f"{recipe}:"] for line in result.stdout.splitlines()), result.returncode


def yocto_component_build_dirs(component: dict[str, object]) -> tuple[list[Path], bool]:
    build_dir = safe_relative_path(str(component.get("build_dir", "")))
    work_dir = safe_relative_path(str(component.get("work_dir", "")))
    if work_dir:
        base = build_dir or "yocto"
        return [Path(base) / work_dir], True
    if build_dir and PurePosixPath(build_dir).name.startswith("build-"):
        return [Path(build_dir)], True
    return sorted(path for path in Path("yocto").glob("build-*") if (path / "conf/bblayers.conf").exists()), False


def clean_yocto_work(component: dict[str, object], *, task: str, dependencies: bool = False) -> int:
    name = str(component.get("name", "")).strip()
    recipe = str(component.get("target", "")).strip()
    if not recipe:
        print(f"ERROR: no Yocto recipe target for {name or '<unnamed>'}")
        return 1
    if dependencies:
        if not safe_relative_path(name):
            print("ERROR: no safe Moulin component name for configuration")
            return 1
        config_rc = run(f"ninja {shlex.quote('conf-' + name)}", label=f"prepare configuration for {name}")
        if config_rc:
            return config_rc
    task_command = f"bitbake -c {shlex.quote(task)} {shlex.quote(recipe)}"
    if dependencies:
        task_command = (
            f"bitbake -g {shlex.quote(recipe)} && test -s pn-buildlist && "
            "xargs -r -a pn-buildlist bitbake -c cleansstate"
        )
    rc = 0
    matched = 0
    build_dirs, exact_build_dir = yocto_component_build_dirs(component)
    if not build_dirs:
        print(f"ERROR: no Yocto build directories found for {name or recipe}")
        return 1
    for build_dir in build_dirs:
        if exact_build_dir:
            command = f"{bitbake_setup(build_dir)} && {task_command}"
            matched += 1
            rc = run(command, label=f"{task} {recipe} in {build_dir}") or rc
            continue
        found, probe_rc = bitbake_recipe_probe(build_dir, recipe)
        if not found:
            reason = f"probe exit {probe_rc}" if probe_rc not in (0, 1) else "recipe not available"
            print(f"skip {name or recipe} in {build_dir}: {reason}")
            continue
        matched += 1
        command = f"{bitbake_setup(build_dir)} && {task_command}"
        rc = run(command, label=f"{task} {recipe} in {build_dir}") or rc
    if matched == 0:
        print(f"ERROR: selected Yocto component {name or recipe} target {recipe} was not found in any yocto/build-* directory")
        return rc or 1
    return rc


def main() -> int:
    print("mode:", MODE)
    print("dry_run:", DRY_RUN)
    print("components:", " ".join(str(component.get("name", "")) for component in COMPONENTS) or "<none>")
    rc = 0
    for component in COMPONENTS:
        if MODE in {"artifacts", "all"}:
            rc = remove_artifacts(component) or rc
        if MODE == "directory":
            rc = remove_component_directory(component) or rc
        if MODE == "build_output":
            rc = remove_build_output(component) or rc
        if component.get("builder_type") == "yocto" and MODE == "bitbake_cache":
            rc = clean_yocto_work(component, task="cleansstate", dependencies=True) or rc
        if component.get("builder_type") == "yocto" and MODE in {"yocto_component_clean", "yocto_component_sstate", "all"}:
            task = "clean" if MODE == "yocto_component_clean" else "cleansstate"
            rc = clean_yocto_work(component, task=task) or rc
    if rc == 0:
        print("clean-component completed")
    return rc


raise SystemExit(main())
'''
        script = (
            script.replace("__MODE__", mode)
            .replace("__DRY_RUN__", "1" if dry_run else "0")
            .replace("__COMPONENTS_B64__", payload)
        )
        inner = "python3 - <<'PY'\n" + script + "\nPY"
        return self.session_service.remote_shell_command(
            remote,
            project_dir,
            self.product_docker_command(project_dir, docker_image, inner, tty=True),
            tty="-tt",
        )

    def ninja_tool_command(self, remote: str, project_dir: str, docker_image: str, args: str) -> list[str]:
        quoted_args = " ".join(shlex.quote(arg) for arg in shlex.split(args))
        return self.session_service.remote_shell_command(
            remote,
            project_dir,
            self.product_docker_command(project_dir, docker_image, f"ninja {quoted_args}", tty=True),
            tty="-tt",
        )

    def target_output_clean_command(
        self,
        remote: str,
        project_dir: str,
        docker_image: str,
        targets: list[str],
    ) -> list[str]:
        quoted_targets = " ".join(shlex.quote(target) for target in targets)
        inner = (
            "set -eu; "
            f"for target in {quoted_targets}; do "
            "if [ -d \"$target\" ]; then "
            "printf 'refusing to remove directory target: %s\\n' \"$target\" >&2; exit 2; "
            "fi; "
            "case \"$target\" in "
            "*.img.gz) image=${target%.gz}; "
            "if [ -d \"$image\" ]; then "
            "printf 'refusing to remove directory image: %s\\n' \"$image\" >&2; exit 2; "
            "fi; "
            "printf 'invalidate Moulin output: %s\\n' \"$image\"; rm -f -- \"$image\";; "
            "esac; "
            "printf 'invalidate Moulin output: %s\\n' \"$target\"; rm -f -- \"$target\"; "
            "done"
        )
        return self.session_service.remote_shell_command(
            remote,
            project_dir,
            self.product_docker_command(project_dir, docker_image, inner, tty=True),
            tty="-tt",
        )

    def bazel_config_command(self, remote: str, project_dir: str, docker_image: str, targets: str) -> list[str]:
        quoted_targets = " ".join(shlex.quote(target) for target in shlex.split(targets))
        inner = f"cd android_kernel && tools/bazel --max_idle_secs=1 build {quoted_targets}; BUILD_RESULT=$?; tools/bazel shutdown; exit ${{BUILD_RESULT}}"
        return self.session_service.remote_shell_command(
            remote,
            project_dir,
            self.product_docker_command(project_dir, docker_image, inner, tty=True),
            tty="-tt",
        )

    def bazel_component_command(
        self,
        remote: str,
        project_dir: str,
        docker_image: str,
        component: dict[str, Any],
    ) -> list[str]:
        build_dir = str(component.get("build_dir") or ".").strip() or "."
        tool = str(component.get("tool") or "tools/bazel").strip() or "tools/bazel"
        command = str(component.get("command") or "build").strip() or "build"
        args = [str(arg) for arg in component.get("args", []) if str(arg).strip()]
        target = str(component.get("target", "")).strip()
        target_patterns = [str(arg) for arg in component.get("target_patterns", []) if str(arg).strip()]
        target_images = [str(path) for path in component.get("target_images", []) if str(path).strip()]

        command_parts = [shlex.quote(tool), "--max_idle_secs=1", shlex.quote(command)]
        command_parts.extend(shlex.quote(arg) for arg in args)
        if target:
            command_parts.append(shlex.quote(target))
        if target_patterns:
            command_parts.append("--")
            command_parts.extend(shlex.quote(arg) for arg in target_patterns)
        bazel = " ".join(command_parts)

        touch = ""
        if target_images:
            touch_parts = " ".join(shlex.quote(path) for path in target_images)
            touch = f"; if [ $BUILD_RESULT -eq 0 ]; then for p in {touch_parts}; do [ -e \"$p\" ] && touch \"$p\"; done; fi"
        inner = f"cd {shlex.quote(build_dir)} && {bazel}; BUILD_RESULT=$?{touch}; {shlex.quote(tool)} shutdown; exit ${{BUILD_RESULT}}"
        return self.session_service.remote_shell_command(
            remote,
            project_dir,
            self.product_docker_command(project_dir, docker_image, inner, tty=True),
            tty="-tt",
        )

    def build_command_for_config(
        self,
        config: dict[str, Any],
        *,
        docker_image: str,
        targets: str,
    ) -> list[str]:
        return self.build_command(
            config_accessors.remote_spec_for_config(config),
            config_accessors.remote_project_dir_for_config(config),
            docker_image,
            targets,
        )

    def incremental_build_command_for_config(
        self,
        config: dict[str, Any],
        *,
        docker_image: str,
        targets: str,
        invalidate_components: list[dict[str, Any]],
    ) -> list[str]:
        return self.incremental_build_command(
            config_accessors.remote_spec_for_config(config),
            config_accessors.remote_project_dir_for_config(config),
            docker_image,
            targets,
            invalidate_components,
        )

    def component_clean_command_for_config(
        self,
        config: dict[str, Any],
        *,
        docker_image: str,
        components: list[dict[str, Any]],
        mode: str,
        dry_run: bool = True,
    ) -> list[str]:
        return self.component_clean_command(
            config_accessors.remote_spec_for_config(config),
            config_accessors.remote_project_dir_for_config(config),
            docker_image,
            components,
            mode=mode,
            dry_run=dry_run,
        )

    def ninja_tool_command_for_config(
        self,
        config: dict[str, Any],
        *,
        docker_image: str,
        args: str,
    ) -> list[str]:
        return self.ninja_tool_command(
            config_accessors.remote_spec_for_config(config),
            config_accessors.remote_project_dir_for_config(config),
            docker_image,
            args,
        )

    def target_output_clean_command_for_config(
        self,
        config: dict[str, Any],
        *,
        docker_image: str,
        targets: list[str],
    ) -> list[str]:
        return self.target_output_clean_command(
            config_accessors.remote_spec_for_config(config),
            config_accessors.remote_project_dir_for_config(config),
            docker_image,
            targets,
        )

    def bazel_config_command_for_config(
        self,
        config: dict[str, Any],
        *,
        docker_image: str,
        targets: str,
    ) -> list[str]:
        return self.bazel_config_command(
            config_accessors.remote_spec_for_config(config),
            config_accessors.remote_project_dir_for_config(config),
            docker_image,
            targets,
        )

    def bazel_component_command_for_config(
        self,
        config: dict[str, Any],
        *,
        docker_image: str,
        component: dict[str, Any],
    ) -> list[str]:
        return self.bazel_component_command(
            config_accessors.remote_spec_for_config(config),
            config_accessors.remote_project_dir_for_config(config),
            docker_image,
            component,
        )

    def run_build_for_config(
        self,
        config: dict[str, Any],
        *,
        docker_image: str,
        targets: str,
        runner: Callable[[list[str]], Any],
    ) -> None:
        runner(self.build_command_for_config(config, docker_image=docker_image, targets=targets))

    def yocto_impact_command(
        self,
        remote: str,
        project_dir: str,
        docker_image: str,
        targets: str,
        *,
        action: str = "analyze",
        image_recipes: list[str] | None = None,
        build_dirs: list[str] | None = None,
        allow_empty: bool = False,
        changed_files: list[str] | None = None,
    ) -> list[str]:
        script = r'''
from __future__ import annotations

import base64
import json
import signal
import subprocess
import sys
import selectors
import time
import os
from pathlib import Path


ACTION = "__ACTION__"
TARGETS = "__TARGETS__".strip()
IMAGE_RECIPES = "__IMAGE_RECIPES__".strip().split()
BUILD_DIRS = "__BUILD_DIRS__".strip().split()
ALLOW_EMPTY = "__ALLOW_EMPTY__" == "1"
USE_CHANGED_FILES = "__USE_CHANGED_FILES__" == "1"
CHANGED_FILES = json.loads(base64.b64decode("__CHANGED_FILES_B64__").decode() or "[]")


def run_lines(argv: list[str]) -> list[str]:
    result = subprocess.run(argv, check=False, text=True, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    if result.returncode not in (0, 1):
        return []
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def run_output(command: str, *, label: str, heartbeat_s: int = 30) -> tuple[int, str]:
    started = time.monotonic()
    next_heartbeat = started + heartbeat_s
    output: list[str] = []
    interrupted = False
    def handle_interrupt(_signum: int, _frame: object) -> None:
        nonlocal interrupted
        if not interrupted:
            print(f"Interrupt received; waiting for {label} to finish.", file=sys.stderr, flush=True)
        interrupted = True

    previous_handler = signal.signal(signal.SIGINT, handle_interrupt)
    try:
        process = subprocess.Popen(
            command,
            shell=True,
            executable="/bin/bash",
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            bufsize=1,
        )
        if interrupted:
            os.killpg(os.getpgrp(), signal.SIGINT)
        assert process.stdout is not None
        selector = selectors.DefaultSelector()
        selector.register(process.stdout, selectors.EVENT_READ)
        while process.poll() is None:
            events = selector.select(timeout=1)
            for key, _mask in events:
                line = key.fileobj.readline()
                if line:
                    output.append(line)
            now = time.monotonic()
            if now >= next_heartbeat:
                elapsed = int(now - started)
                print(f"[progress] still running after {elapsed}s: {label}", flush=True)
                next_heartbeat = now + heartbeat_s
        for line in process.stdout:
            output.append(line)
    finally:
        signal.signal(signal.SIGINT, previous_handler)
    elapsed = int(time.monotonic() - started)
    print(f"{label}: exit {process.returncode} elapsed {elapsed}s", flush=True)
    return int(process.returncode or 0), "".join(output)


def run_shell(command: str, *, label: str, step: int, total: int, heartbeat_s: int = 30) -> int:
    print()
    print(f"== yocto impact {ACTION} ==")
    print(f"step: {step}/{total}")
    print("label:", label)
    started = time.monotonic()
    next_heartbeat = started + heartbeat_s
    interrupted = False
    def handle_interrupt(_signum: int, _frame: object) -> None:
        nonlocal interrupted
        if not interrupted:
            print(f"Interrupt received; waiting for {label} to finish.", file=sys.stderr, flush=True)
        interrupted = True

    previous_handler = signal.signal(signal.SIGINT, handle_interrupt)
    try:
        process = subprocess.Popen(
            command,
            shell=True,
            executable="/bin/bash",
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            bufsize=1,
        )
        if interrupted:
            os.killpg(os.getpgrp(), signal.SIGINT)
        assert process.stdout is not None
        selector = selectors.DefaultSelector()
        selector.register(process.stdout, selectors.EVENT_READ)
        while process.poll() is None:
            events = selector.select(timeout=1)
            for key, _mask in events:
                line = key.fileobj.readline()
                if line:
                    print(line, end="")
            now = time.monotonic()
            if now >= next_heartbeat:
                elapsed = int(now - started)
                print(f"[progress] step {step}/{total} still running after {elapsed}s: {label}", flush=True)
                next_heartbeat = now + heartbeat_s

        for line in process.stdout:
            print(line, end="")
    finally:
        signal.signal(signal.SIGINT, previous_handler)
    elapsed = int(time.monotonic() - started)
    print(f"exit: {process.returncode} elapsed: {elapsed}s")
    return int(process.returncode or 0)


def bitbake_setup(build_dir: Path) -> str:
    return f". yocto/openembedded-core/oe-init-build-env {build_dir} >/dev/null"


def available_recipes(build_dir: Path) -> set[str]:
    rc, output = run_output(
        f"{bitbake_setup(build_dir)} && bitbake -s",
        label=f"scan available recipes in {build_dir}",
    )
    if rc != 0:
        print(f"WARN: failed to list recipes for {build_dir}")
        print(output[-4000:])
        return set()
    recipes: set[str] = set()
    for raw in output.splitlines():
        line = raw.strip()
        if not line or line.startswith(("Loading", "Loaded", "Parsing", "Recipe Name", "==")):
            continue
        name = line.split()[0]
        if name and (name[0].isalnum() or name[0] in "_-"):
            recipes.add(name)
    return recipes


def recipe_name(path: Path) -> str:
    name = path.name
    for suffix in (".bbappend", ".bb", ".inc"):
        if name.endswith(suffix):
            name = name[: -len(suffix)]
            break
    return name.split("_", 1)[0]


def recipe_dir_for(path: Path) -> Path | None:
    parts = path.parts
    for idx, part in enumerate(parts):
        if part.startswith("recipes-") and idx + 1 < len(parts):
            return Path(*parts[: idx + 2])
    return None


def recipes_for_path(raw: str) -> set[str]:
    path = Path(raw)
    recipes: set[str] = set()
    if path.suffix in {".bb", ".bbappend", ".inc"}:
        recipes.add(recipe_name(path))
    directory = recipe_dir_for(path)
    if directory and directory.exists():
        recipes.update(recipe_name(candidate) for candidate in directory.glob("*.bb"))
        recipes.update(recipe_name(candidate) for candidate in directory.glob("*.bbappend"))
        if not recipes and path.suffix == ".inc":
            recipes.add(recipe_name(path))
    return {recipe for recipe in recipes if recipe}


if USE_CHANGED_FILES:
    changed = [str(path) for path in CHANGED_FILES if str(path).strip()]
else:
    changed = run_lines(["git", "diff", "--name-only", "HEAD", "--"])
    changed.extend(run_lines(["git", "ls-files", "--others", "--exclude-standard"]))
changed = sorted(set(changed))

recipes_by_path: dict[str, set[str]] = {}
for item in changed:
    recipes = recipes_for_path(item)
    if recipes:
        recipes_by_path[item] = recipes

recipes = sorted({recipe for values in recipes_by_path.values() for recipe in values})
if BUILD_DIRS:
    build_dirs = [Path(raw) for raw in BUILD_DIRS if raw]
else:
    build_dirs = sorted(path for path in Path("yocto").glob("build-*") if (path / "conf/bblayers.conf").exists())
available_by_build_dir: dict[Path, set[str]] = {}
recipes_by_build_dir: dict[Path, list[str]] = {}
explicit_recipe_scope = bool(BUILD_DIRS and IMAGE_RECIPES)
if explicit_recipe_scope:
    for build_dir in build_dirs:
        if not (build_dir / "conf/bblayers.conf").exists():
            print(f"skip missing Yocto build dir: {build_dir}")
            continue
        available_by_build_dir[build_dir] = set(IMAGE_RECIPES)
        recipes_by_build_dir[build_dir] = [recipe for recipe in recipes if recipe in IMAGE_RECIPES]
elif (recipes or IMAGE_RECIPES) and build_dirs:
    for build_dir in build_dirs:
        if not (build_dir / "conf/bblayers.conf").exists():
            print(f"skip missing Yocto build dir: {build_dir}")
            continue
        print(f"Scanning available recipes in {build_dir}...")
        available = available_recipes(build_dir)
        available_by_build_dir[build_dir] = available
        recipes_by_build_dir[build_dir] = [recipe for recipe in recipes if recipe in available]

print("Changed files:", len(changed))
for item in changed:
    suffix = ""
    if item in recipes_by_path:
        suffix = " -> " + ", ".join(sorted(recipes_by_path[item]))
    print("  " + item + suffix)

print()
print("Impacted Yocto recipes:", len(recipes))
for recipe in recipes:
    print("  " + recipe)

print()
if not recipes:
    print("No directly impacted Yocto recipes detected from changed layer paths.")
else:
    recipe_args = " ".join(recipes)
    print("Suggested commands:")
    for build_dir in build_dirs:
        build_recipes = recipes_by_build_dir.get(build_dir, [])
        image_recipes = [recipe for recipe in IMAGE_RECIPES if recipe in available_by_build_dir.get(build_dir, set())] if IMAGE_RECIPES else []
        if not build_recipes and not image_recipes:
            print(f"  # {build_dir}: no impacted recipes available here")
            continue
        build_recipe_args = " ".join(build_recipes)
        print(f"  cd /home/builder/workspace && {bitbake_setup(build_dir)}")
        if build_recipes:
            print(f"  bitbake -c cleansstate {build_recipe_args}")
            print(f"  bitbake {build_recipe_args}")
        if image_recipes:
            image_recipe_args = " ".join(image_recipes)
            print(f"  bitbake -c cleansstate {image_recipe_args}")
            print(f"  bitbake {image_recipe_args}")
    if TARGETS:
        print(f"  cd /home/builder/workspace && ninja {TARGETS}")
if IMAGE_RECIPES:
    print()
    print("Configured Yocto image recipes:", len(IMAGE_RECIPES))
    for image_recipe in IMAGE_RECIPES:
        print("  " + image_recipe)

if not build_dirs:
    print("No yocto/build-* directories with conf/bblayers.conf were found.")

if ACTION == "analyze":
    raise SystemExit(0)

if ACTION not in {"clean", "rebuild", "clean-rebuild"}:
    print("Unsupported Yocto impact action:", ACTION)
    raise SystemExit(2)

if not recipes and not IMAGE_RECIPES and ALLOW_EMPTY:
    print("No impacted Yocto recipes or configured image recipes; nothing to clean.")
    raise SystemExit(0)
if not recipes and not IMAGE_RECIPES:
    raise SystemExit(1)
if not build_dirs:
    raise SystemExit(1)

commands: list[tuple[str, str]] = []
for build_dir in build_dirs:
    build_recipes = recipes_by_build_dir.get(build_dir, [])
    image_recipes = [recipe for recipe in IMAGE_RECIPES if recipe in available_by_build_dir.get(build_dir, set())] if IMAGE_RECIPES else []
    if not build_recipes and not image_recipes:
        print(f"skip {build_dir}: no impacted recipes available here")
        continue
    setup = bitbake_setup(build_dir)
    recipe_args = " ".join(build_recipes)
    if build_recipes and ACTION in {"clean", "clean-rebuild"}:
        commands.append((f"cleansstate {build_dir}: {recipe_args}", f"{setup} && bitbake -c cleansstate {recipe_args}"))
    if build_recipes and ACTION in {"rebuild", "clean-rebuild"}:
        commands.append((f"rebuild {build_dir}: {recipe_args}", f"{setup} && bitbake {recipe_args}"))
    if image_recipes and ACTION in {"clean", "clean-rebuild"}:
        image_args = " ".join(image_recipes)
        commands.append((f"cleansstate images {build_dir}: {image_args}", f"{setup} && bitbake -c cleansstate {image_args}"))
    if image_recipes and ACTION in {"rebuild", "clean-rebuild"}:
        image_args = " ".join(image_recipes)
        commands.append((f"rebuild images {build_dir}: {image_args}", f"{setup} && bitbake {image_args}"))

if not commands and ALLOW_EMPTY:
    print("No build directory contains the impacted recipes; nothing to clean.")
    raise SystemExit(0)
if not commands:
    print("No build directory contains the impacted recipes.")
    raise SystemExit(1)

for index, (label, command) in enumerate(commands, start=1):
    rc = run_shell(command, label=label, step=index, total=len(commands))
    if rc != 0:
        raise SystemExit(rc)

raise SystemExit(0)
'''
        quoted_targets = " ".join(shlex.quote(target) for target in shlex.split(targets))
        quoted_image_recipes = " ".join(shlex.quote(recipe) for recipe in (image_recipes or []))
        quoted_build_dirs = " ".join(shlex.quote(build_dir) for build_dir in (build_dirs or []))
        changed_files_payload = json.dumps(changed_files or [], sort_keys=True)
        changed_files_b64 = base64.b64encode(changed_files_payload.encode()).decode()
        script_targets = quoted_targets.replace("\\", "\\\\").replace('"', '\\"')
        script_action = action.replace("\\", "\\\\").replace('"', '\\"')
        script_image_recipes = quoted_image_recipes.replace("\\", "\\\\").replace('"', '\\"')
        script_build_dirs = quoted_build_dirs.replace("\\", "\\\\").replace('"', '\\"')
        script_allow_empty = "1" if allow_empty else "0"
        script_use_changed_files = "1" if changed_files is not None else "0"
        inner_script = (
            script.replace("__TARGETS__", script_targets)
            .replace("__ACTION__", script_action)
            .replace("__IMAGE_RECIPES__", script_image_recipes)
            .replace("__BUILD_DIRS__", script_build_dirs)
            .replace("__ALLOW_EMPTY__", script_allow_empty)
            .replace("__USE_CHANGED_FILES__", script_use_changed_files)
            .replace("__CHANGED_FILES_B64__", changed_files_b64)
        )
        inner = "python3 -u - <<'PY'\n" + inner_script + "\nPY"
        return self.session_service.remote_shell_command(
            remote,
            project_dir,
            self.product_docker_command(project_dir, docker_image, inner, tty=True),
            tty="-tt",
        )

    def yocto_impact_command_for_config(
        self,
        config: dict[str, Any],
        *,
        docker_image: str,
        targets: str,
        action: str = "analyze",
        image_recipes: list[str] | None = None,
        build_dirs: list[str] | None = None,
        allow_empty: bool = False,
        changed_files: list[str] | None = None,
    ) -> list[str]:
        return self.yocto_impact_command(
            config_accessors.remote_spec_for_config(config),
            config_accessors.remote_project_dir_for_config(config),
            docker_image,
            targets,
            action=action,
            image_recipes=image_recipes if image_recipes is not None else config_accessors.yocto_image_recipes_for_config(config),
            build_dirs=build_dirs,
            allow_empty=allow_empty,
            changed_files=changed_files,
        )

    def status_command_for_config(
        self,
        config: dict[str, Any],
        *,
        docker_image: str,
        structured_script: Callable[[list[tuple[str, str]]], str],
    ) -> list[str]:
        docker_cmd = (
            "docker image ls " + shlex.quote(f"{docker_image}:latest")
            if docker_image
            else "printf 'Docker image is not configured\\n'"
        )
        command = structured_script(
            [
                ("Project directory", "pwd"),
                ("Disk usage", "df -h ."),
                ("Git status", "git status --short --branch"),
                ("Docker image", docker_cmd),
            ]
        )
        return self.session_service.remote_shell_command(
            config_accessors.remote_spec_for_config(config),
            config_accessors.remote_project_dir_for_config(config),
            command,
        )

    def run_status_for_config(
        self,
        config: dict[str, Any],
        *,
        docker_image: str,
        structured_script: Callable[[list[tuple[str, str]]], str],
        runner: Callable[[list[str]], Any],
    ) -> None:
        runner(
            self.status_command_for_config(
                config,
                docker_image=docker_image,
                structured_script=structured_script,
            )
        )

def remote_build_command_service() -> RemoteBuildCommandService:
    return RemoteBuildCommandService()
