# Analyze and usage

## Rank locations with Analyze

`drift analyze` ranks where the space is, not only the folders at the top.
A single large file is named by its own path. Thousands of small files are
named by the deepest folder that holds them together.

```bash
drift analyze                          # ranked views in a terminal
drift analyze --root ~/Movies --top 5
drift analyze --depth 2                # or --depth all
drift analyze --created 24h --json
drift analyze --modified 7d
```

A location gets its own row when it holds at least 1% of everything and 10%
of its folder, and so does each folder around it. Files below 1 MiB are only
ranked with their folder. Every file belongs to exactly one row, so the rows and
**Everything else** add up to the total. A folder marked **other files** has
rows of its own for some of its content and shows only the rest.

Without `--depth`, Drift picks the first level at which 90% of the ranked bytes
are in their final place. Sizes are allocated disk blocks. `--logical` ranks by
file length. A hard link or a verified full clone is charged once, to its first
path in name order. A folder that could not be read is marked **?**, listed
under `skipped`, and the command ends with exit code 2.

`--created` and `--modified` take a period such as `30m`, `24h`, `7d` or `2w`.
They show how much space the files with a timestamp in that period use now.
That is not growth: Drift cannot see what was deleted or replaced. For that,
[compare two scans](history.md). Where a
file system keeps no creation time, those files are counted as undated and are
never guessed from another time.

### Names of projects and apps

Analyze says what a location belongs to when its files show it:

```text
5.7 MiB      47.8%            1  Work/engine/target/debug/engine  [Build output in Rust project]
2.9 MiB      23.9%            1  Work/site/media/intro.mov  [Video]
```

This is the text output. In a terminal the rows show only paths and numbers. The
line at the bottom names the project of the chosen row, and **Enter** on a file
also shows what was seen, such as `Cargo.toml`.

In JSON, `context` has the `path`, `name` and `kind` of the nearest recognized
folder, the `basis` and `evidence` for it, the `part` of it that holds the row,
and the recognized folder `around` it. `format` says what a file is by its
extension. A field without an answer is `null`. The `context` of the report
describes the scanned folder itself.

A name comes only from a folder that this scan listed. It never changes a size or
the order, and does not mean that something can be deleted.
[Folder recognition](../../RECOGNITION.md) has the rules.

### Views and keys

In a terminal, **Tab** switches between **Growth**, **Size**, **Created**,
**Modified**, **History** and **Browse**. The first scan of a folder opens on
**Size** and later ones on **Growth**. **d** changes the depth, **p** the period and **a** the size metric.
**Enter** opens a location with its own ranking and **Esc** goes back. All of
this comes from one scan, so no view reads the disk again. **r** does. Analyze
never deletes anything.

**b** opens the file tree with the children of the current folder, largest first.
**l** lists locations discovered within it. These can include the user
Library, Applications, old Downloads and logs. **Esc** returns.
A shortcut never expands the scan beyond the selected root. Locations can
overlap. Old Downloads includes direct files last modified at least 90 days
ago. Redirected and JSON output is the ranking.

In the tree, **Enter**, **→**, **O** or a row number opens a folder. **P** previews
metadata. **F** filters to files, **/** searches, **Space** marks items to
measure together and **a** changes size metrics. **Esc** backs out one
level, **R** starts a new scan and clears marks, and **Q** leaves Analyze.
These marks never select files for cleanup.

## Measure one folder with usage

`drift usage [PATH]` measures the folder you choose. It ranks
immediate children by the allocated sizes of their regular files, including
small and unrecognized files. Give either PATH or `--root DIR` to override
`DRIFT_ROOT`. Relative paths start in the current directory. Without an
override, `drift usage` starts at home. Large directories
can take time to scan and macOS may ask for access.

Open a finished folder as soon as it appears, including from the home
screen’s **Analyze** view. While **Scanning** is visible, totals and shares
cover only the rows measured so far. A new row can change the order or take
over shared blocks if its name sorts earlier. The cursor stays on the same
name. A **?** marks an incomplete row.

- **Enter** opens the selected directory. **Backspace** goes up. **a** changes
  the size metric and reorders the list. **s** shows any skipped paths.
- **q** cancels a scan or exits the browser. Cancellation takes effect between
  filesystem calls. A stalled directory read can delay it.
- Allocated bytes come from 512-byte filesystem blocks. Logical bytes measure
  file lengths. The share uses the selected metric. Neither figure predicts
  what deleting a file would recover. Directory metadata and symlinks are
  excluded. Hard links count once, at the first sorted path.
- The walk stays on the starting device. Mount boundaries, unreadable
  paths, online-only items and folders deeper than 96 levels mark the report
  partial (exit 2). Cancelling an interactive scan exits 130.
  This view never offers cleanup, even inside a recognized project.

```bash
drift usage --logical
drift usage --root . --json
DRIFT_WORKERS=2 drift usage .
```

Live Analyze keeps the root listing, directory summaries and sharing evidence.
Opening a folder reads metadata for its direct files as needed. Drift keeps
four recent pages, so revisiting an older folder can trigger another
one-level read. It never needs to walk the whole subtree to open it. If a
folder changed or the observations disagree, start a new scan.
This is a scan over time. Displayed rows and marks do not track later writes.

### Workers and metadata reads

Analyze, Usage, Storage, Review and Purge scan with at most four workers. So does
the preview of one project path, `drift clean PATH`. Clean's own jobs do not use
this scan. Drift takes two workers when the load at the start is at least twice the
number of cores, and never more than the Blood task pool has. A large branch can
use workers that finish elsewhere. Drift stops adding file readers when batches slow
down. Storage of several locations uses one worker.

Set `DRIFT_WORKERS` to 1–8 for a fixed limit whatever the load is. Eight end a scan
of a home folder about 0.1 s sooner for about 60% more CPU time, and take longer
on very large trees. See the [measurements](../../BENCHMARK.md#number-of-workers).
`DRIFT_USAGE_WORKERS` still works when the new variable is unset.
Use `DRIFT_METADATA=stat` to compare per-entry metadata reads with the
default macOS bulk reader. Unsupported results fall back to per-entry reads.

## How shared files count

Each Analyze listing charges verified full APFS clones once, even across folders.
Drift checks the file identity, length, data-fork allocation, sharing flag,
reference count and a matching nonzero macOS data-stream ID on one volume.
A matching name, size or reference count alone cannot establish sharing.
Resource forks remain independently charged. Sparse holes add no blocks.

The first path in sorted traversal order gets the shared allocation before
ranking. A second clone can therefore show zero allocated bytes. Opening its
folder, selecting it alone or filtering to old downloads counts the stream
once within that set. Selecting both copies still counts it once. Search
only changes which rows are visible. Two clones count as two logical
files. Hard links count once per set, even for a sparse file with zero
allocated blocks. Selecting only its second name shows the full length.
Cleanup reports distinguish allocated estimates from logical lengths.

In JSON, `logical_bytes` and `allocated_bytes` give the row's contribution
to its listing. `standalone_logical_bytes` and `standalone_allocated_bytes`
measure the row on its own. A file's
`clone_shared` describes full clone references when available. After a write,
clones may share just some blocks. Drift keeps the separate allocations
when it cannot establish full sharing. `sharing_uncertain` flags possible
overlap or unavailable evidence. Even verified full clones cannot reveal
all overlap across data streams or snapshots. Recoverable space stays unknown.
