# Moulin Remote Client

## Table of Contents

- [Start With Moulin](#start-with-moulin)
- [Overview](#overview)
- [What It Does](#what-it-does)
- [Repository Layout](#repository-layout)
- [Requirements](#requirements)
- [Installation](#installation)
- [Screenshot Tour](#screenshot-tour)
- [Quick Start](#quick-start)
- [Main Menu](#main-menu)
- [Interactive Terminals](#interactive-terminals)
- [Configuration Model](#configuration-model)
- [Environment Overrides](#environment-overrides)
- [Source Mapping Workflow](#source-mapping-workflow)
- [Build Workflow](#build-workflow)
- [Board Workflow](#board-workflow)
- [Adding a Board Type](#adding-a-board-type)
- [CLI Commands](#cli-commands)
- [Keyboard Reference](#keyboard-reference)
- [Safety Notes](#safety-notes)
- [Development Notes](#development-notes)
- [Validation](#validation)

## Start With Moulin

This tool is an add-on for a Moulin-based build environment. It does not
replace Moulin and does not vendor Moulin itself. Before using this client,
become familiar with the upstream Moulin workflow and manifest format:

- Moulin repository: <https://github.com/xen-troops/moulin>
- Moulin documentation: <https://moulin.readthedocs.io/en/latest/>

## Overview

Moulin Remote Client is a local terminal UI for remote Moulin product
development. It keeps the heavy checkout, Docker image, Moulin generation, and
Ninja build on a build host while letting a developer edit a selected local
overlay and push only the active mapped source paths before each build.

The same UI can also operate a board access host: copy selected build artifacts,
flash bootloaders, flash a UFS image, and open build-host or board-host shells
without leaving the client.

![Main menu](docs/screenshots/main-menu.png)

## What It Does

- Manages build-host SSH profiles.
- Manages board-host SSH profiles and board type selection.
- Manages per-product project profiles: checkout name, Git URL/ref, Moulin
  manifest, Dockerfile, Docker image, Moulin parameters, Ninja targets, board
  artifacts, and local overlay path.
- Clones or repairs a remote checkout when preflight detects that the checkout
  is missing or points to a different Git origin.
- Reads the Moulin manifest to discover build parameters, targets, Docker image
  hints, and artifact locations where available.
- Lets users select source mappings from the remote project tree and activate
  only the mappings needed for the current task.
- Pushes active mappings from the local overlay to the build host before build
  commands with `rsync -az --delete`.
- Runs Docker image build, Moulin regeneration, and Ninja product builds on the
  build host.
- Copies selected build artifacts to the board host.
- Flashes board bootloaders and UFS images through board-type-specific command
  plans.
- Provides board-type-specific commands. The built-in type is `gen5_x5h`.

## Screenshot Tour

The screenshots below are rendered from the real TUI controllers with a fixed
demo configuration, so they show the same layout and availability rules as the
application.

### Main Build Flow

The build tab shows the current build host, project checkout, selected Moulin
parameters, Ninja targets, preflight state, mapping status, action details, and
the last command log.

![Main build menu](docs/screenshots/main-menu.png)

### Remote Project Preparation

Before build or sync workflows can use a remote checkout, preflight verifies
that the configured project directory exists and matches the expected Git
origin and ref. When the checkout is not ready yet, the menu exposes
**Prepare remote project** and disables checkout-dependent build and sync
actions until preparation completes.

![Prepare remote project](docs/screenshots/prepare-remote-project.png)

When the checkout exists and only the ref differs, **Checkout project Git ref**
is shown instead.

![Checkout project Git ref](docs/screenshots/checkout-git-ref.png)

### Configuration Screens

Build host profiles define SSH access and the parent directory for remote
project checkouts.

![Build host configuration](docs/screenshots/build-host-configuration.png)

Board host profiles define board access, flashing parameters, and network boot
locations.

![Board host configuration](docs/screenshots/board-host-configuration.png)

Project profiles define the product checkout, local overlay, Git ref, Moulin
manifest, build parameters, targets, board artifacts, and mappings.

![Project configuration](docs/screenshots/project-configurations.png)

### Source Sync

The sync screen lets a developer select source mappings, activate the subset
for the current task, pull mapped files locally, and push local edits back to
the build host.

![Sync mapped files](docs/screenshots/sync-mapped-files.png)

### Board And Network Boot

Board commands are provided by the selected board type.

![Board commands](docs/screenshots/board-commands.png)

The TFTP/NFS tab groups network-boot artifact deployment and workspace
maintenance commands.

Use **Unpack Android image on NFS** to expand the archive already on the
board host and republish the image in the DomD rootfs without uploading it
again. The archive is kept for subsequent unpack operations.

After updating the client, run **Install NFS deploy helper** once on the
board host to enable archive retention. If an older helper already removed
the archive, run **Deploy Android image to NFS** once to upload it again.

![TFTP and NFS commands](docs/screenshots/tftp-nfs-commands.png)

## Repository Layout

```text
moulin_remote_client.py              # executable entry point
moulin_remote_client.config.example.json
README.md
board_tools/
  flash_bootloaders.py               # GEN5 X5H adapter deploys and runs it
  xt-imager.py                       # GEN5 X5H adapter deploys it via helper
  gen5_x5h_flash_ufs.py              # wrapper used by the GEN5 X5H board type
components/
  app/                               # bootstrap and dependency wiring
  board/                             # generic board command services
  board_types/                       # board-specific action adapters
  build_runtime/                     # runtime config/env handling
  cli/                               # command-line parser
  config/                            # config normalization/accessors
  host_config_ui/                    # build/board host config screens
  jobs/                              # multi-step command lifecycle
  main_menu/                         # menu item construction
  moulin/                            # Moulin manifest parsing
  project/                           # mappings and project inventory domain
  project_config_ui/                 # project config screens
  project_mapping_ui/                # mapping browser screens
  plugins/                           # plugin discovery, capabilities, and custom views
  remote/                            # build-host commands
  sync/                              # mapping sync and explicit mapped-file copy
  terminal/                          # one terminal session, screen, and keyboard input
  terminal_multiplexer/              # terminal tabs and session switching
  ui/                                # curses rendering/session state
workspace/                           # local runtime state, ignored by Git
```

## Plugins

The client discovers extensions from `plugins/*/plugin.yaml`. Plugins are
disabled by default and can be enabled from **Settings**, where their declared
configuration is also editable. A declarative plugin can add tabs and actions
without implementing terminal rendering. Python handlers receive a restricted
context for commands, dialogs, plugin configuration, and all configured board
profiles.

Plugins that need a specialized screen can declare a custom view. The client
continues to own the curses event loop, redraws, resize handling, navigation,
background jobs, and dialogs; the view receives host-delivered events and a
bounded drawing canvas. See `plugins/README.md` for the manifest and API shape.

## Requirements

Local machine:

- Linux terminal with curses support.
- Python 3.10 or newer. The code is kept compatible with Python 3.10.
- `ssh`, `rsync`, `git`, and `docker` client tools as needed by the workflows.
- Python packages:
  - `PyYAML`, imported as `yaml`, for Moulin manifest parsing.
  - `pyserial`, imported as `serial`, for the vendored flashing helper.
  - `pyte` for rendering interactive terminal output.

Build host:

- SSH access from the local machine.
- Product checkout storage with enough disk space.
- `git`, `docker`, and `rsync`.
- A working product Dockerfile and Moulin setup.

Board host, only for board commands:

- SSH access from the local machine.
- Access to the target board console and power/boot helper commands required by
  the selected board type.
- For the built-in `gen5_x5h` type, the board host is expected to provide
  X5H helper commands such as `x5h_flash`, `x5h_boot`, and the console device
  `/dev/GEN5_CONSOLE*`.

## Installation

Clone or copy this directory, install the Python dependencies in your preferred
environment, then run the entry point from the tool directory:

```sh
cd moulin_remote_client
python3 -m pip install -r requirements.txt
./moulin_remote_client.py menu
```

The client stores local state in `moulin_remote_client.config.json`. That file
is intentionally ignored by Git because it contains machine-specific paths,
hosts, user names, and product settings.

## Quick Start

1. Start the TUI:

   ```sh
   ./moulin_remote_client.py menu
   ```

2. Open **Build host configuration**.

   Add or select a build host profile and fill at least `Name`, `Display
   label`, `SSH user`, `SSH host`, and `Projects dir`.

   ![Build host configuration](docs/screenshots/build-host-configuration.png)

3. Open **Project configurations**.

   Add or select the product profile and fill at least `Project dir`, `Local
   overlay dir`, `Project Git URL`, `Git branch/ref`, `Moulin manifest`,
   `Dockerfile`, `Build targets`, and `Board artifacts` when board artifact
   copy should differ from build targets.

   The effective build-host checkout path is:

   ```text
   <build host Projects dir>/<project Project dir>
   ```

   ![Project configurations](docs/screenshots/project-configurations.png)

4. Return to the main menu and connect the build host.

   The header and details panel show project, SSH, Git, Docker, origin, and ref
   status after preflight. If the checkout is missing, empty, not a Git
   checkout, or points at a wrong origin, the menu offers **Prepare remote
   project**. If only the checked-out ref differs, it offers **Checkout project
   Git ref**.

5. Run the initial build flow at least once: **Build Docker image** when the
   image is not available yet, **Regenerate Moulin/Ninja**, then **Run product
   build**.

   This creates the generated project tree on the build host. Mapping
   selection depends on that tree, so the sync screen has little useful content
   before the initial generation/build has populated it.

6. Optional: open **Sync mapped files** when you want to edit selected source
   paths locally.

   Use **Select mappings** to browse the remote project tree and save the files
   or directories you want to work on locally. Then use **Activate mappings** to
   choose the active subset for the current task.

   ![Sync mapped files](docs/screenshots/sync-mapped-files.png)

7. If you activated mappings, run **Pull selected apply** once.

   This creates or refreshes the local overlay from the remote checkout.

8. Edit files in the local overlay.

9. If you want local overlay changes on the build host, run **Copy mapped files
   to build host**.

   The copy action pushes active mappings from the local overlay back to the
   build host with `rsync -az --delete`. Build actions do not run this copy
   automatically.

10. Run **Run product build**.

## Main Menu

The main menu is generated from the active configuration, connection state,
preflight result, selected build targets, active mappings, and selected board
type. It is organized into tabs rather than a fixed global command list.

### Tabs

| Tab | Contains |
| --- | --- |
| Sessions | Build-host and board-host profile selection, connect/disconnect actions, and interactive shells. |
| Build | Build configuration, source-copy actions, Docker/Moulin/Ninja build commands, incremental build helpers, cleanup actions, and project preparation actions shown by preflight. |
| Board | Board-type commands such as artifact copy, bootloader flashing, UFS flashing, board restart, serial console, and U-Boot console. |
| TFTP/NFS | Network-boot artifact deployment, TFTP/NFS workspace pull/push/open actions, Dom0 initramfs workspace actions, and U-Boot network/UFS environment helpers. |

Configuration screens are opened from the menu and cover build hosts, board
hosts, project profiles, build targets, copied artifacts, and general settings.

Some actions are conditional:

- **Prepare remote project** is shown when preflight says the configured
  checkout is missing, inaccessible, not a Git checkout, or has a wrong origin.
- **Checkout project Git ref** is shown when the checkout exists and only the
  current ref differs from the project profile.
- Board commands come from the selected board type.
- Network deploy and artifact-copy commands use the active board host profile
  and copied-artifact configuration.
- **Stop running command** and **Stop current board command** appear in their
  respective command groups and target separate command slots.

Build commands are multi-step jobs. They stop on the first non-zero step exit.
The log header remains `RUNNING` until the whole sequence finishes or fails.
Command logs show compact step labels by default. Set
`MOULIN_TUI_SHOW_COMMANDS=1` before starting the tool to include full command
and generated script text in the log.

Stopping an interactive remote build first sends `Ctrl-C` through its SSH PTY
and keeps the job active while the remote build exits and prints its cleanup
output, without imposing a timeout. Invoking Stop again explicitly escalates to
`SIGTERM`; if the process still has not exited after 5 seconds, the client uses
`SIGKILL`. Non-interactive commands retain the shorter process-termination
path. Forced termination targets the local SSH session; Ctrl-C is the reliable
in-band request to the remote build, while a remote process that survives an
SSH disconnect must be cleaned up on the build host.

Incremental build and clean commands are described in the
[Build Workflow](#build-workflow) section.

### Availability

The menu keeps configuration actions available even when hosts are disconnected.
Build actions that require a live build host are disabled until the build host
is connected.

When preflight says the remote project needs preparation, build, sync, and
artifact-copy actions that depend on the checkout are disabled. **Prepare
remote project**, **Open build host shell**, **Clean project folder**, and board
flashing actions remain available so a user can inspect or recover the build
host and still use previously copied board artifacts.

When only the Git ref mismatches, **Checkout project Git ref** is shown and
build/sync actions are blocked until the checkout is repaired. Board flashing
actions remain available because they can use already copied artifacts.

## Interactive Terminals

Open a build-host shell, a shell in the remote Git checkout, a Docker shell,
a board-host shell, or a board serial or U-Boot console from its menu action.
The session opens full screen and accepts input immediately. Tab labels show
the machine and protocol, such as `build-host · SSH` or `board · UART`.
Multiple sessions with the same label get numbered tabs.
Each session keeps up to 3,000 lines of scrollback. In Agent Workspace GTK
shell tabs, hold the left button and turn the wheel to extend a selection
across screens. Release to keep it highlighted. Use Ctrl+Shift+C or Copy in
the context menu to copy it. Shift-drag selects visible text through VTE.
Wheel and drag use standard terminal mouse reports. Copy uses a separate
Linux socket scoped to the tab and active only while a console is open.
If the tab predates the Copy channel, use `Ctrl+Z` then `C` to copy.
For standalone terminals supporting SGR mouse reports, set
`MOULIN_CONSOLE_MOUSE=1` and use `Ctrl+Z`, then `C` to copy. Without this
option outside Workspace, use native selection and press `Ctrl+Z` to scroll with
the wheel. Enter returns to direct input.

Press `Ctrl+Z` in the main menu to open the controls for existing sessions.
Press `Ctrl+Z` while typing in a terminal to show the same controls.

| Key in terminal controls | Action |
| --- | --- |
| `Ctrl+Z` | Return to the menu you came from and keep the sessions running. |
| `←` / `→` | Switch tabs and stay in the controls. |
| `↑` / `↓`, `Page Up` / `Page Down` | Scroll through the selected terminal's output by line or page. |
| `Shift+↑` / `Shift+↓` | Select output lines. |
| `C` | Copy the selection or the current line to the clipboard. |
| `End` | Return to live output and stay in the controls. |
| `Enter` / `Esc` | Focus the selected terminal for typing. |
| `D` | Ask to close the selected session. The controls stay open while other tabs remain. |
| `Z` | Send a literal `Ctrl+Z` to the selected session. |

`C`, `D`, and `Z` also work on the Russian layout using the same physical keys
(`С`, `В`, and `Я`). While typing, `Ctrl+C` and `Ctrl+\` go to the active
session. Full-screen programs such as `htop` use a separate screen buffer so
the shell output and cursor reappear when the program exits.

Sessions stay open while you switch the active board or host profile. When a
shell exits, for example after `Ctrl+D` at an empty shell prompt, the tab shows
the exit status. Press `Enter` in that terminal to close its tab and return
to the menu where it was opened. Close an open UART session before restarting
the same board or opening its U-Boot console. Both operations need the same
serial port.

## Configuration Model

Default config path:

```text
moulin_remote_client.config.json
```

If the file does not exist, the client loads
`moulin_remote_client.config.example.json`, normalizes profiles, and writes
local changes to `moulin_remote_client.config.json`.

### Build Host Profile

Build host profiles live under `remotes` and the active profile name is stored
in `active_remote`.

| Field | Meaning |
| --- | --- |
| `name` | Stable local profile id. |
| `label` | Human-readable header label. |
| `user` | SSH user. |
| `host` | SSH host name or IP address. |
| `projects_dir` | Parent directory for remote product checkouts. |

### Board Host Profile

Board host profiles live under `board_hosts` and the active profile name is
stored in `active_board_host`.

| Field | Meaning |
| --- | --- |
| `name` | Stable local profile id. |
| `label` | Human-readable header label. |
| `type` | Board adapter id. Defaults to `gen5_x5h`. |
| `user` | SSH user. |
| `host` | SSH host name or IP address. |
| `work_dir` | Board-host working directory for artifacts and deployed helpers. |
| `console_device` | Serial console endpoint: a device path or pyserial URL such as `socket://127.0.0.1:36511`. Empty means auto-detect `/dev/GEN5_CONSOLE*`. |
| Board commands | Complete shell commands for power, mode, console, and optional ownership operations. Edit them from the **Board commands** submenu. |
| `ufs_loadaddr` | Optional `xt-imager.py --loadaddr` override. |
| `ufs_buffersize` | Optional `xt-imager.py --buffersize` override. |
| `tftp_root` | Board-host TFTP server root. Defaults to `/srv/tftp`. |
| `nfs_root` | Board-host NFS export root. Defaults to `/srv/nfs`. |
| `deploy_subdir` | Shared subdirectory below TFTP/NFS roots, for example `demo/projects`. |
| `server_ip` | TFTP/NFS server IP visible from U-Boot. |
| `board_ip` | Board IP assigned in U-Boot before network boot. |
| `direct_copy` | `yes` allows build host to SSH directly to board host for artifact copy. |

Network deploy commands place files under
`<tftp_root>/<deploy_subdir>/<project-name>` and
`<nfs_root>/<deploy_subdir>/<project-name>`, then update matching `current`
symlinks. Keep U-Boot pointed at the `current` paths to switch projects without
rewriting U-Boot for every deploy.

### Project Profile

Project profiles live under `projects` and the active profile name is stored in
`active_project`.

| Field | Meaning |
| --- | --- |
| `name` | Stable local project profile id. |
| `label` | Human-readable label. |
| `project_dir` | Product checkout directory name under build host `projects_dir`, or an absolute remote path. |
| `local_project_dir` | Local overlay path. Relative paths are resolved under the tool directory. |
| `git_url` | Product repository URL for prepare/preflight. |
| `git_ref` | Branch, tag, or commit to checkout. |
| `moulin_manifest` | Moulin manifest file inside the product checkout. |
| `dockerfile` | Dockerfile path inside the product checkout. |
| `docker_image` | Docker image name used by build commands. |
| `parameters` | Moulin parameters, for example `ENABLE_ANDROID`. |
| `targets` | Ninja targets for **Run product build**. |
| `board_artifacts` | Artifact labels/targets to copy to the board host. Defaults to `targets` when empty. |
| `mappings` | Saved source mapping definitions for this project. |
| `active_mappings` | Active mapping names used by pull, push, and explicit mapped-file copy. |

### Configuration Discovery

Project configuration screens prefer discovered values but keep a manual
fallback:

1. Read the configured checkout on the build host.
2. If that fails or returns no useful candidates, query the configured Git
   remote/ref directly.
3. If discovery still cannot produce candidates, prompt for manual text input.

This applies to Moulin manifest selection, Dockerfile selection, build target
selection, and board artifact selection. Screens that use discovered values
show the source, for example `(source: Git remote)`, when that context is known.

## Environment Overrides

The following variables override loaded config values for one run:

```sh
MOULIN_REMOTE_SSH_USER=builder
MOULIN_REMOTE_SSH_HOST=build-host
MOULIN_REMOTE_PROJECT_DIR=/mnt/storage/user/projects/product
MOULIN_REMOTE_PROJECT_GIT_URL=git@example.com:org/product.git
MOULIN_REMOTE_PROJECT_GIT_REF=mirror
MOULIN_REMOTE_DOCKER_IMAGE=product-build
MOULIN_REMOTE_BUILD_TARGETS="boot_artifacts full_ufs.img.gz"
MOULIN_REMOTE_AUTO_CONNECT=no
```

`MOULIN_REMOTE_AUTO_CONNECT=no` keeps the TUI responsive at startup when the
network, VPN, or board/build hosts are unavailable.

Set `MOULIN_PTY_TRACE` to diagnose a live remote command whose terminal output
appears frozen. The client writes bounded JSON Lines events for incoming PTY
chunks and log-panel redraws without adding diagnostic text to the TUI:

```sh
MOULIN_PTY_TRACE=/tmp/moulin-pty-trace.jsonl python3 moulin_remote_client.py
```

The trace is capped at 2 MiB and is disabled when the variable is unset.

## Source Mapping Workflow

Mappings are stored in the active project profile, not globally. This lets
different products keep different mapping sets.

Each mapping has:

- `name`
- `remote` path relative to the remote project checkout
- `local` path relative to the local overlay
- `kind`: `file` or `directory`
- `push`: whether local-to-remote push is allowed

Pull uses:

```sh
rsync -az --delete <build-host>:<remote-project>/<mapping>/ <local-overlay>/<mapping>/
```

Push uses:

```sh
rsync -az --delete <local-overlay>/<mapping>/ <build-host>:<remote-project>/<mapping>/
```

Dry-run variants add:

```sh
--dry-run --itemize-changes
```

Configured excludes are passed to rsync. The example config excludes common
large/generated product paths such as `.git/`, `.repo/`, `out/`, `build/`,
`tmp/`, images, downloads, and sstate cache.

Directory mappings use trailing slashes, so rsync synchronizes directory
contents. Because `--delete` is enabled, deleting a local file inside an active
directory mapping deletes the corresponding file on the build host during push.

After selecting and activating mappings, run **Pull selected apply** before the
first **Copy mapped files to build host**. The copy action expects the active
mapped paths to exist in the local overlay. For a first build with no active
source mappings yet, there is nothing to pull or push: run the build directly
in the build-host checkout.

## Build Workflow

Build commands are run on the build host but driven from the local TUI.

1. Connect the build host. The connection step also runs project preflight.
2. If preflight offers **Prepare remote project**, run it before build/sync
   commands. It clones missing checkouts and accepts empty existing target
   directories. It refuses non-empty non-Git directories and tells the user to
   clean or remove the directory first.
3. If preflight offers **Checkout project Git ref**, run it before build/sync
   commands. The checkout flow handles a stale `.git/index.lock`, stages and
   stashes local changes, fetches origin, and checks out the configured ref.
4. Optional: run **Copy mapped files to build host** when local overlay changes
   should be pushed to the remote checkout.
5. The requested build command runs on the build host. Build commands do not
   copy mapped files automatically.

### Incremental Builds

**Incremental rebuild** starts with a component selector, regenerates
Moulin/Ninja, and rebuilds the selected targets without cleaning Yocto state.
Use it for the normal edit-build loop after copied mappings were pushed to the
build host.

**Clean incremental build** uses the same component selector, but first cleans
the impacted Yocto recipes before regenerating Moulin/Ninja and rebuilding the
selected targets. Use it when normal incremental rebuilds keep stale Yocto
state.

The clean/non-clean difference applies only to Yocto. Bazel and Android
components use the same rebuild commands in both modes.

Neither incremental mode automatically builds the configured full target list.
The final Ninja step receives the component names selected in the component
selector. Select image components such as `full.img.gz` or `full_ufs.img.gz`
when those image targets must be rebuilt, or use **Run product build** to build
the configured target list.

`yocto`, `bazel`, and `android` builders are supported. Other builder types are
shown disabled until a builder-specific incremental flow is added.

For copied source mappings, the client tracks which mapped files are already
accounted for by the last successful build. A regular copy updates the remote
working tree and records which files changed relative to that state. A
successful incremental build then advances the state for the selected
incremental components.

For Yocto components, the clean incremental flow maps changed layer paths back
to recipes and runs cleansstate for the impacted recipes. Some final image
recipes are build targets rather than directly changed files, so they may not
appear in the impacted-recipe list. The clean incremental flow also reads
`yocto_image_recipes`; any recipe names listed there, for example
`rcar-image-adas xt-rcar-image`, are cleaned together with the directly
impacted recipes.

**Reset incremental build state** forgets the tracked copied-file state. The
next incremental build treats all active mapped files as not yet accounted for
by the build, so the recipe/component impact calculation starts from the full
active mapping set.

### Cleaning Build State

**Clean Moulin components** asks for the Moulin components to clean and runs
the corresponding generated clean targets on the build host. It is useful when
the generated Ninja graph is still valid but selected build outputs need to be
rebuilt from scratch.

**Clean bitbake cache**, inside that menu, accepts one or more Yocto components.
It prepares their Moulin configuration, generates each image's recipe dependency
list with `bitbake -g`, and runs only `cleansstate` for those recipes. It removes
local sstate and build outputs, but keeps downloaded sources and does not start
a build. Stop other builds first: shared sstate may also be used by other domains.
Remote sstate mirrors are not cleared; use `--no-setscene` for a subsequent build
that must not restore their cached results. Component selection starts empty;
dry-run remains enabled by default.

**Clean-up BitBake server** stops the remote BitBake server for the configured
Yocto build directory.

**Clean project folder** removes the configured remote project checkout after
confirmation. This is a build-host workspace cleanup action; it does not clean
board artifacts or local source mappings.

The command shapes are:

```sh
# Build Docker image
ssh <build-host> 'cd <remote-project> && docker build <context> -f <dockerfile> ...'

# Open Docker image shell
ssh -t <build-host> 'cd <remote-project> && docker run ... -it --rm <image> ...'

# Regenerate Moulin/Ninja
ssh <build-host> 'cd <remote-project> && docker run ... moulin <manifest> [params]'

# Run product build
ssh <build-host> 'cd <remote-project> && docker run ... ninja <targets>'
```

The Docker run mounts the remote project checkout into the container as
`/home/builder/workspace` and forwards common Git/SSH files from the build host
user home.

## Board Workflow

Board support is intentionally type-based. A board host profile selects a
`type`; the type provides the list of board commands and command plans.

The built-in board configuration also exposes three optional ownership
commands: acquire, release, and status. They are complete shell commands run
unchanged on the board host; the client does not substitute board names,
accounts, profile paths, or lab-management-specific arguments. When both
acquire and release are configured, the Board tab adds an **OWNERSHIP** section.
The status command is polled in the background while the board host is
connected. Its result is shown on the `Board host` header line: a free board
shows only **Acquire board**, a board acquired by the current user shows only
**Release board**, and a board owned by someone else exposes neither action.
The status command may return JSON with `owner` and `user` fields, or one of the
plain states `free`, `owned`, or `busy`.
For example, a labgrid-managed board can use commands shaped like:

```sh
labgrid-client -p ironhide-2 acquire
labgrid-client -p ironhide-2 release
labctl --board ironhide-2 status
```

Board commands run through a Bash login shell on the board host, so environment
setup from its login profile is available without sourcing host-specific files
in every configured command.

The `console` command is the bidirectional transport used by interactive
console actions. The default `{mrc_serial_console}` placeholder asks the client
to deploy its content-addressed serial bridge under the board work directory
and open `console_device`. The same bridge accepts a local `/dev/...` path or a
pyserial URL, so a labgrid board can expose its owner-checked raw broker as
`socket://127.0.0.1:36511` without teaching the client about labgrid. A complete
host-specific interactive command remains supported when a board cannot expose
a byte-stream endpoint. Exit the managed interactive bridge with **Ctrl-A**
followed by **Ctrl-X**, matching the previous picocom workflow.

Noninteractive U-Boot actions open `console_device` directly before running the
configured boot-mode transition. This avoids routing binary serial traffic
through an interactive terminal frontend and still catches the short autoboot
window.

The `boot_mode` command is one complete transition into normal boot mode. It
must include any required power-off, mode-pin selection, and power-on steps.
The labgrid equivalent can use the noninteractive
`labgrid-client -c ... -p ironhide-2 -s normal power on` command. The strategy
transition happens before the final, idempotent power-on operation and does not
claim a second console frontend. A legacy host can use `x5h_boot`.

Boards without acquire and release commands retain the existing direct-board
workflow and show no ownership actions. The client does not acquire or release
a board automatically.

The built-in `gen5_x5h` workflow is:

1. **Copy build artifacts**
   - Resolve artifact paths from the Moulin manifest where possible.
   - Copy selected files/directories to `<board work dir>/artifacts`.
   - If `direct_copy=yes`, stream from build host directly to board host:

     ```text
     build host -> board host
     ```

   - If `direct_copy=no`, stream through the local machine:

     ```text
     build host -> local machine -> board host
     ```

   - Artifact copy uses tar streaming, not rsync. It overwrites matching files
     but does not delete unrelated stale files already present on the board
     host.

2. **Flash bootloaders (flash mode)**
   - Deploy `board_tools/flash_bootloaders.py` to the board host.
   - Run the X5H flash mode helper.
   - Unpack boot artifacts under `<work dir>/artifacts`.
   - Let the `gen5_x5h` board adapter locate exactly one
     `build-domd/.../ipls/x5h_bootloaders.yaml` and run the helper from that
     `ipls` directory. Both the direct `build-domd/ipls` layout and nested
     Yocto deploy layouts are supported; missing or ambiguous layouts stop the
     action before flashing:

     ```sh
     python3 ./flash_bootloaders.py --port /dev/GEN5_CONSOLE --config x5h_bootloaders.yaml --mode all
     ```

   - Switch the board to boot mode.

After selecting **Build host**, **Flash bootloaders** opens a TUI
multi-selection menu containing the UFS images from
`x5h_bootloaders.yaml` from prepared IPL files. **Copy build artifacts**, with
`boot_artifacts` selected, extracts IPLs once on the board host. Opening the
submenu reads the extracted YAML; all its UFS entries are checked by default.
Missing files cause an error before rebooting. Space toggles an image, `a`
selects all, and `n` clears the selection. No saved image list or compressed archive is read.
For previously copied artifacts, repeat **Copy build artifacts** once.
If no files are prepared, the action reports this without rebooting the board.
If boot artifacts have not been built, build `boot_artifacts` first; copying
does not trigger a build. Keep exactly one boot-artifacts archive in the
board-host artifacts directory during copying. Select all images or a subset
and confirm their UFS addresses before writing. Close any serial-console
session first. All selected files are validated before the action power-cycles the board once in boot
mode and interrupts autoboot. Existing U-Boot `ipaddr` and `serverip` are used
by default. Nonempty `board_ip` or `server_ip` in the board-host configuration
override only the corresponding variable and are verified. Empty values do not
change U-Boot networking. These environment changes are not saved.
Images are written sequentially in YAML order without reboots between them.
The first error stops the remaining writes; earlier writes are not rolled back.
Preparation failures stop the action before any IPL is written. After flashing,
the board stays at the U-Boot prompt. The configured board work directory
must be writable and served beneath the configured TFTP root.

Board power sequencing, autoboot interruption, and U-Boot commands live in
`board_tools/gen5_x5h_uboot.py`. Restart, U-Boot console, environment setup,
and IPL preparation use this shared helper. For an IPL subset, preparation
and flashing are separate steps; the archive/flashing helper does not reboot
the board. The shared helper source is sent over SSH, without a remote module
installation.

**Flash bootloaders (flash mode)** retains the separate original flash-mode flow
for boards that cannot reach U-Boot. It is not needed for normal UFS subset updates.

Prepared IPLs live under `artifacts/.moulin-ipls/`. Each update publishes a
new snapshot atomically; an existing selection stays bound to its snapshot.
Old snapshots are retained so a later copy cannot replace a selected image.

The single-IPL flasher supports TFTP subdirectories and zero-pads the final
UFS block. This flow is for debug reflashing only; use **Flash bootloaders**
for a complete release update.

3. **Flash UFS image**
   - Deploy `board_tools/xt-imager.py`.
   - Deploy `board_tools/gen5_x5h_flash_ufs.py`.
   - Power-cycle and switch the board to boot mode.
   - Auto-detect `/dev/GEN5_CONSOLE*` when no console device is configured.
   - Flash `full_ufs.img.gz` through the vendored imager helper.

Each of the three flash actions opens a source submenu. **Board host artifact**
uses the configured artifact already present in the active board host staging
directory. It does not open a remote file browser or require a build-host
connection. **Local file** opens a local filesystem browser, starting in
`~/Downloads` when that directory exists. The browser remembers its last
selected directory and reuses it for all three actions.
Directories can be traversed with Enter and Left/Backspace. The selected file
is streamed directly to the active board host, without using a build host or
project checkout. Normal bootloader flashing prepares the archive and writes
every UFS IPL from `x5h_bootloaders.yaml` through U-Boot. The explicit flash
mode action uses the board flash-mode helper instead. Bootloader input must be
a `.tar`, `.tar.gz`, or `.tar.bz2` boot-artifacts archive; UFS input must be a
compressed `.img.gz` image. The corresponding previously staged artifact is
replaced only after the upload finishes successfully.

Board commands run in the separate board command slot. A build command does not
lock board commands, and a board command does not lock build commands.

**Turn off board** executes the active board's configured `power_off` command.
**Restart board** opens the configured serial endpoint, runs the complete
`boot_mode` transition, interrupts U-Boot and starts the saved Moulin boot
command.

## Adding a Board Type

Add one Python module under:

```text
components/board_types/src/builtin/
```

The module must define a `BoardTypeAdapter` subclass with a non-empty
`type_id`. Built-in adapters are discovered automatically; no registry edit is
required.

Minimal skeleton:

```python
from components.board_types.src.base import BoardAction, BoardActionContext, BoardTypeAdapter


class MyBoardAdapter(BoardTypeAdapter):
    type_id = "my_board"
    label = "My Board"
    description = "My board connected through a board host."

    def actions(self, _config: dict[str, object]) -> list[BoardAction]:
        return [
            BoardAction(
                "copy_artifacts",
                "Copy artifacts",
                "Copy build artifacts to this board host.",
                requires_remote=True,
                requires_project=True,
            ),
        ]

    def action_commands(self, ctx: BoardActionContext, action_id: str) -> list[list[str]]:
        if action_id == "copy_artifacts":
            return ctx.transfer_service.copy_build_artifacts_commands(
                ctx.config,
                artifact_targets=ctx.artifact_targets,
                build_params=ctx.build_params or {},
            )
        return super().action_commands(ctx, action_id)
```

Use shared helpers from `BoardActionContext` for generic operations:

- `command_builder` for SSH command construction, remote shell quoting, helper
  deployment, and working-directory creation.
- `transfer_service` for generic artifact copy.

Keep board-specific command ordering, power control, serial console handling,
and flashing logic inside the board adapter or helper scripts owned by that
board type.

After adding a board type, it appears in the **Board host configuration**
`Board type` selector.

## CLI Commands

The TUI is the primary interface:

```sh
./moulin_remote_client.py menu
```

Useful direct commands:

```sh
./moulin_remote_client.py status
./moulin_remote_client.py remote-status
./moulin_remote_client.py build-docker
./moulin_remote_client.py regen-moulin
./moulin_remote_client.py build
./moulin_remote_client.py yocto-impact
./moulin_remote_client.py yocto-impact-clean
./moulin_remote_client.py yocto-impact-rebuild
./moulin_remote_client.py yocto-impact-clean-rebuild
./moulin_remote_client.py mappings
./moulin_remote_client.py select-mappings
./moulin_remote_client.py pull-selected-map-dry-run
./moulin_remote_client.py pull-selected-map
./moulin_remote_client.py push-selected-map-dry-run
./moulin_remote_client.py push-selected-map
```

Mapping commands can also target explicit mapping names:

```sh
./moulin_remote_client.py pull-map <name> [<name> ...]
./moulin_remote_client.py push-map <name> [<name> ...]
./moulin_remote_client.py pull-map-dry-run all
./moulin_remote_client.py push-map-dry-run all
```

Use another config file with:

```sh
./moulin_remote_client.py --config /path/to/config.json menu
```

## Keyboard Reference

Common TUI keys:

| Key | Meaning |
| --- | --- |
| Arrow keys / `j` / `k` | Move selection. |
| `Enter` | Run selected action or edit selected field. |
| `Space` | Toggle/select where supported. |
| `Esc` / `q` | Cancel or go back in dialogs and configuration screens. In the main menu, request exit. |
| `Ctrl+C` | Request exit from the main menu. Press it again in the confirmation dialog to exit. |
| `Ctrl+Z` | Open [terminal controls](#interactive-terminals). |
| `f` | Focus logs. |
| `Home` / `End` / Page keys | Navigate long lists/logs where supported. |

In the main menu, `q` (or `й` on a Russian layout) always asks before
exiting. Confirm with `Enter` or `Y`, or cancel with `Esc` or `q`.
If you opened the exit dialog with `Esc`, confirm with `Y`. Exiting Moulin
closes its terminal sessions.

Configuration screens show the currently available key hints in the footer.

## Safety Notes

- Do not commit `moulin_remote_client.config.json`; it is local state.
- Review dry-run output before the first push of a new mapping.
- Active directory mappings use `rsync --delete`; remote files can be removed
  when they no longer exist in the local overlay.
- Destructive cleanup commands ask for confirmation before execution.
- Multi-step command sequences stop on the first non-zero step exit.
- **Clean project folder** removes the configured remote project checkout
  directory. The command refuses empty, root, home, non-directory, and unsafe
  basename targets, but it is still destructive for a valid project directory.
- UFS flashing is destructive by design. Confirm the active board host and
  board artifacts before running **Flash UFS image**.
- Board helper scripts are vendored in `board_tools/` and deployed to the board
  host work directory when needed.

## Development Notes

Maintainer release validation lives in
[`docs/release-checklist.md`](docs/release-checklist.md).

README screenshots are rendered from the same TUI controllers used by the
application. Refresh them after UI changes with:

```sh
python3 scripts/render_readme_screenshots.py
```

The component boundary is service-oriented:

- `components.main_menu` decides what actions are visible.
- `components.jobs` owns command sequence lifecycle and status.
- `components.sync` owns mapping sync and explicit mapped-file copy.
- `components.board` owns generic board command services.
- `components.board_types` owns board-specific action lists and command plans.

Keep new product- or board-specific behavior behind project profiles or board
type adapters instead of hardcoding it in the main menu.

## Validation

Pull requests and pushes to `main` run flake8, mypy, Python compilation, and
the unit test suite in GitHub Actions. Install both dependency sets to run the
same Python checks directly:

```sh
python3 -m pip install -r requirements.txt -r requirements-dev.txt
python3 -m flake8 .
python3 -m mypy
python3 -m unittest discover -s . -p 'test_*.py'
```

The mypy file list in `mypy.ini` is the enforced typed baseline. Imported
legacy modules are not followed implicitly; add a module to that list when its
typing errors have been resolved. Flake8 currently blocks syntax errors and
undefined names (`E9,F63,F7,F82`) without forcing a repository-wide formatting
rewrite.

From the Agent Workspace root, the repository validation policy reproduces the
complete Actions job through `act` and its `moulin-act:22.04` runner image:

```sh
python3 -m agent_tools.tools.repo_guard validate \
  --repo tasks/gen5_virtio_backends/dev/moulin_remote_client \
  --include-heavy
```

The pre-push guard accepts the commit only while that Docker-backed validation
receipt is current for the exact commit being pushed.
