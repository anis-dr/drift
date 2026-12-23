# Drift

Drift 1.0 is a native macOS terminal tool for finding what grew, which
project or tool might account for it, and what to check before removing it.
The usage browser ranks files and directories by **allocated
disk blocks** by default. Worktree comparisons and discovery history track
**logical bytes**. Recoverable disk space stays unknown.

## Get started

Run `drift` from any directory after installation. It opens your home
directory in the disk usage browser. No baseline is required. Pipe the
output to get the same plain report as `drift usage`.

```bash
drift
drift usage .          # Current directory
drift usage Downloads  # Downloads under the current directory
drift --help
```

## See what takes space now

`drift usage [PATH]` scans once, without reading or writing history. It ranks
immediate children by the allocated sizes of their regular files, including
small and unrecognized files. Give either PATH or `--root DIR` to override
`DRIFT_ROOT`. Relative paths start in the current directory. Without an
override, both `drift` and `drift usage` start at home. Large directories
can take time to scan and macOS may ask for access.

- **Enter** opens the selected directory. **Backspace** goes up. **a** changes
  the size metric and reorders the list. **s** shows any skipped paths.
- **q** cancels a scan or exits the browser. Cancellation takes effect between
  filesystem calls. A stalled directory read can delay it. The interactive
  view keeps the tree in memory so opening a folder uses the same measurements.
- Allocated bytes come from 512-byte filesystem blocks. Logical bytes measure
  file lengths. The share uses the selected metric. Neither figure predicts
  what deleting a file would recover. Directory metadata and symlinks are
  excluded. Hard links count once, at the first sorted path.
- The walk stays on the starting device. Mount boundaries and unreadable
  paths mark the report partial (exit 2). Interactive cancellation exits 130.
  This view never offers cleanup, even inside a recognized project.

```bash
drift usage --logical
drift usage --root . --json
```

## Track changes over time

```bash
drift discover
# After a build or another work session
drift discover
drift storage
```

Discovery starts at home. To track a smaller directory, use the same
`--root DIR` or `DRIFT_ROOT` for each command. For T3 worktrees, run
`drift scan` twice with a work session in between, then open `drift worktrees`.

## Watch live changes

`drift watch` monitors your home directory in the foreground. It takes an
initial sample, then reports three intervals with a two-second pause before
each scan. Press **Ctrl-C** to stop early. It saves no history, installs no
daemon and never starts at login. Process attribution is opt-in.

Watch tracks up to 250,000 regular files. If you reach that limit, change
to a smaller directory and run `drift watch --root .`.

```bash
drift watch
drift watch --root . --interval 3 --samples 5 --processes --json
```

## Choose a report

| Command | Result |
| --- | --- |
| `drift` or `drift usage [PATH]` | Browse home or a chosen directory, with no baseline |
| `drift scan` | Save a complete worktree snapshot, defaulting to `~/.t3/worktrees` |
| `drift worktrees` | Browse changes between the last two worktree scans, or print them when piped |
| `drift diff` | Print the same worktree comparison as text or JSON |
| `drift discover` | Save and show a general inventory with findings, skipped paths and growth |
| `drift storage` | Reopen the latest inventory without scanning |
| `drift alerts` | Show findings with unusual activity or possible duplication |
| `drift history` | List up to 12 inventories in UTC and compare their totals |
| `drift watch` | Observe changes over three two-second intervals in the foreground |
| `drift clean PATH` | Check one exact relative path from the latest discovery and show a preview |

**Terminal controls** · Move with ↑/↓ or **j/k**, inspect or go back with
**Enter**, switch views with **Tab** and quit with **q**. In storage,
**[** selects an older baseline and **]** a newer one. **p** runs a live
preview. It cannot move files. Set `NO_COLOR` for monochrome output.

Blood generates help and completions from the same command definitions. Try
`drift watch --help` or `drift --completions zsh` (also `bash` and `fish`).

**Scripts** · Piping a report gives plain text. Add `--json` to `diff`,
`usage`, `discover`, `storage`, `alerts`, `history`, `watch` or a cleanup preview.
Watch writes one object per interval. History JSON is an array of summaries.
Use `storage --since N --json` or `alerts --since N --json` for per-path
changes against N scans ago. The default is the immediately preceding scan.

```bash
drift history
drift storage --since 2 --json
```

## Read the evidence

Worktree scans assume `<root>/<project>/<worktree>`. Files above that level
appear under the project or `.`. The outermost `node_modules` or `.venv`
owns nested files. A worktree can change categories with no net growth.

Discovery recognizes project dependencies, Python and Conda environments,
compiler and package caches, Xcode data, simulators, Docker storage, models,
backups and downloads. It lists individual files from 100 MiB, logs from
10 MiB, and directories with at least 100 MiB of unexplained files. Grouped
stores can absorb files. Nested findings consume their bytes first, so the
parent shows only the remainder. Small unlisted files still count in the total.
Add `--docker` to request separate read-only Docker Desktop usage and exited
container counts through the local socket. These figures can overlap VM files.

- Two consecutive increases indicate sustained growth. A last increase of at
  least 100 MiB at twice the prior rate can flag runaway growth. Elapsed time
  must be positive for a rate comparison.
- Five new findings of one kind can flag a burst. Rising counts, direction
  reversals and 90 days without a recorded modification are clues. Age
  cannot establish abandonment.
- Three environments with matching Python package metadata, or large files
  with equal names and lengths, suggest duplication. Drift does not compare
  file contents. An MCP configuration or directory suggests context only.
- After a drop of at least half, a return to 80% of the peak flags recurrence.
  Improvement requires two further active intervals, at least an hour since
  the peak, and a size still at or below half. Idle or sparse samples cannot
  verify a fix. Inspect alternatives and tradeoffs before changing retention,
  rotation or environment reuse. Drift never edits configuration.

Watch samples file lengths and modification times. Both `--samples` and
`--interval` (seconds) accept values from 1 to 3,600.
`--processes` uses macOS `lsof` and a small native process bridge for visible
writable handles, parents and process-wide disk write counters. A handle
suggests a possible writer. Counters can include unrelated files. Short-lived
writers can be missed and permissions can hide activity. Sampling still
reports growth when attribution is unavailable. Ctrl-C stops monitoring.

## Review before moving anything

**Rebuildable** describes expected regeneration costs. **Review** means
local edits or unique contents are possible. **Protected** and **Unknown**
have no assisted action. No label guarantees safe removal.

```bash
drift clean web/.next/cache --json
# Only after reviewing the exact path, evidence and consequences
drift clean web/.next/cache --apply
```

Only `clean --apply` can move a directory. It requires an interactive
terminal and a typed challenge. Return cancels. Drift rechecks the path,
identity, contents, project markers, Git status, visible open handles,
ownership and Trash destination after confirmation. It blocks uncertain
checks, shared hard links and sensitive files it recognizes.

- Eligible project caches are limited to `.next/cache`, `.turbo/cache` and
  tagged `.pytest_cache` directories ignored by Git.
- For `node_modules`, preview reads bounded npm metadata. It requires a
  matching project manifest, npm v3 lock and hidden installation record,
  matching flat registry packages and no newer modifications or metadata
  changes. Linked workspaces, conflicting records, pnpm, Yarn, Bun and
  Python environments remain manual reviews. Timestamps and matching
  records cannot prove original package contents or future availability.

Stop writers first. A live check cannot exclude a concurrent change after
the final inspection. The move uses the existing same-volume `$HOME/.Trash`
and refuses to overwrite. It frees no space by itself. To undo, move the
displayed destination back to the original path before emptying Trash.
Check for a newly created directory first. Run `discover` again to refresh.

## Extend discovery

Pass `--detectors tools.json` to each `discover` with up to 128 rules.
Directory suffixes match whole trailing components. File suffixes match the
filename. Kinds are `cache`, `log`, `archive` and `data`. Built-ins take
priority. Extensions cannot authorize cleanup or execute code.

```json
[
  {
    "owner": "Demo compiler",
    "target": "directory",
    "suffix": ".compiler/objects",
    "kind": "cache",
    "impact": "Check the compiler's retention settings."
  }
]
```

## Coverage and privacy

- Scans skip symlinks and count each hard-linked regular file once by
  device and inode. The first sorted path gets the bytes. Link changes can
  shift attribution. APFS clones and sparse files may share or omit physical
  storage. Walks are live and support UTF-8 names. Non-UTF-8 names are skipped.
- Worktree scan errors return 2 and preserve the prior pair. Discovery saves
  partial results and lists skipped paths. A partial report or watch returns
  2. Net comparisons require complete endpoints. A missing finding can
  mean removal, regrouping or a threshold crossing. Unknown deltas stay
  null. Invalid arguments, unavailable baselines and failed actions return 1.
- History lives in `$XDG_STATE_HOME/drift` (default `$HOME/.local/state/drift`)
  or `DRIFT_STATE_DIR`. Use a private location outside worktree roots.
  Discovery excludes its state directory and Trash. Scans store paths,
  timestamps, sizes and classification evidence locally. Changing detector
  rules starts a new history for that root. Watch saves no history.

## Source map

Start in [src/main.blood](src/main.blood) for argument parsing and routing.
All sources share one Blood package.

| Directory | Responsibility |
| --- | --- |
| [commands](src/commands) | Storage commands and the independent cleanup policy |
| [discovery](src/discovery) | Filesystem walk, metadata collectors, detectors and inventory |
| [usage](src/usage) | Live disk usage totals, reports and interactive drill-down |
| [worktrees](src/worktrees) | T3 snapshots and change calculations |
| [analysis](src/analysis) | History, behavior alerts and prevention advice |
| [monitoring](src/monitoring) | Foreground sampling and the macOS process bridge |
| [platform](src/platform) | State path checks and bounded subprocess execution |
| [terminal](src/terminal) | Keyboard navigation, layouts and drill-down |
| [tests](tests) | Black-box CLI and pseudo-terminal tests |

Blood unit tests live next to the code they exercise.

## Build and install locally

Build with Blood 0.0.19 and the macOS Command Line Tools on Apple silicon.
Selecting Apple Clang keeps the linker and SDK together.

```bash
export BLOOD_CC=/usr/bin/clang
blood pkg fetch
blood build
./drift --version
```

Run `./drift` from the project directory or copy the executable to a
directory on your PATH. For a first install with `~/.local/bin` on PATH,
check `command -v drift` for an existing command before copying.

```bash
mkdir -p ~/.local/bin
cp -n ./drift ~/.local/bin/drift
drift --version
```

## Check a change

Install `tmux` for screen tests. Blood fetches the pinned terminal package
and its dependencies with `blood pkg fetch`.

```bash
export BLOOD_CC=/usr/bin/clang
blood test --engine native
blood check
blood lint src/
blood build
python3 -m unittest discover -s tests -v
python3 tests/benchmark.py
```

The Python standard-library tests run the built executable against temporary
fixtures on macOS. A pseudo-terminal tests restoration and fragmented input.
Isolated tmux sessions check screen contents after incremental redraws.

The benchmark creates 100 dependency trees, 1,000 Python environments and
20 sparse disk images. It checks the totals and measures five warm runs
with full history, including process startup and JSON output. Real home
directories, network volumes and permission prompts can take much longer.
