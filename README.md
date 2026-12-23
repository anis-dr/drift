# Drift

Drift compares two scans of your macOS development worktrees. It shows which
worktrees grew or shrank and how much of each change came from `node_modules`,
`.venv`, or other files.

## Try it

Build with Blood 0.0.19 and the macOS Command Line Tools on Apple silicon.
Selecting Apple Clang keeps the linker and SDK together.

```bash
export BLOOD_CC=/usr/bin/clang
blood build
./drift scan
# Work as usual, then take the second snapshot.
./drift scan
./drift
```

The default root is `~/.t3/worktrees`. Set `DRIFT_ROOT` or pass `--root PATH`
on each command to use another directory. Drift assumes a
`<root>/<project>/<worktree>` layout. It also counts files above worktree
level under the project name or `.` for the root. It never runs project code,
modifies scanned files, or offers cleanup.

Use ↑ and ↓ or **j/k** to move. **Enter** opens a breakdown and returns to
the selected row on the next press. **Tab** switches between worktrees and
dependencies. Press **q** to quit. Set `NO_COLOR` for a monochrome view.

`./drift diff` prints a plain report. Piping `./drift` does the same.
`./drift diff --json` includes exact signed byte changes and each changed
worktree's before and after totals by category. A worktree can have zero net
change while its dependencies change. Bars scale to the largest absolute
change in the current view.

## How Drift counts

- Drift sums logical lengths of regular files. Sparse files and APFS clones
  can share or omit physical storage. You cannot infer recoverable space
  from these totals.
- It skips symlinks and counts a hard-linked file once per scan by device
  and inode. The first path in sorted depth-first order gets the bytes.
  Adding or removing a link can shift attribution between worktrees.
- The outermost `node_modules` or `.venv` directory owns nested files.
  A directory name alone cannot identify the tool that created it.
- Scans walk live directories with UTF-8 names. Changes during a walk can
  affect the result. A traversal error stops the scan with exit status 2
  and leaves the last comparison intact. Other errors, including too few
  snapshots for a diff, return 1.

Drift keeps the last two complete snapshots per root under
`$XDG_STATE_HOME/drift` (default `~/.local/state/drift`). Set
`DRIFT_STATE_DIR` to choose a different location outside the scan root.
History contains paths, category totals and UTC timestamps. The interactive
view shows local time. Only `scan` writes history.

## Source map

Start in [src/main.blood](src/main.blood) for argument parsing and routing.
All sources share one Blood package.

| Directory | Responsibility |
| --- | --- |
| [commands](src/commands) | Storage commands and the independent cleanup policy |
| [discovery](src/discovery) | Filesystem walk, metadata collectors, detectors and inventory |
| [worktrees](src/worktrees) | T3 snapshots and change calculations |
| [analysis](src/analysis) | History, behavior alerts and prevention advice |
| [monitoring](src/monitoring) | Foreground sampling and the macOS process bridge |
| [terminal](src/terminal) | Keyboard navigation, layouts and drill-down |
| [tests](tests) | Black-box CLI and pseudo-terminal tests |

Blood unit tests live next to the code they exercise.

## Check a change

```bash
export BLOOD_CC=/usr/bin/clang
blood test --engine native
blood check
blood lint
blood build
python3 -m unittest discover -s tests -v
```

The Python standard-library tests run the built executable against temporary
fixtures on macOS, including a pseudo-terminal for keyboard navigation.
