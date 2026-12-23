# Drift

Drift 3.3.0 is a native macOS terminal storage manager. Start with
`drift` to check capacity, explore a folder or investigate what grew.
The overview reads saved summaries without starting a scan, comparing
file contents or turning on monitoring. Use the arrow keys and Enter.
Esc or **q** returns from a section. Piping the overview or requesting
`drift --json` also leaves the filesystem inventory alone.

## Get started

1. Open **Settings** to choose locations or leave the default of Home.
   **Scan** measures a location and saves findings. Choose **History**
   after a second scan to see what changed.
2. Open **Explore** for a live folder ranking. Press **t** for the treemap,
   **Enter** to drill down and **Backspace** to go up. Tiles compare up to
   16 ranked entries per page. **a** switches between allocated blocks and
   logical lengths. **Storage** also starts with allocated space. Press **a**
   there to switch units while keeping the same finding selected.
3. Choose **Clean Up** to assemble a selection across locations. Review
   each volume separately. Local deletion is permanent. Remove Local
   Download keeps the iCloud original. No report promises recoverable space.

```bash
drift
drift settings --add "$HOME/Downloads"
drift scan --json
drift usage .
drift files --kind video --min-mib 100 --older 90
drift clean
```

The first saved location replaces the Home default. Remove a location with
`drift settings --remove DIR`. Up to 32 canonical directories can be saved.
A parent covers nested locations on its device. A mounted volume underneath
it needs a separate selection. Re-add a replaced directory after checking
its identity. The overview keeps available locations usable when a drive
is offline. An all-location CLI scan refuses unavailable selections and
names the affected path. Override saved locations with `--root DIR` or
`DRIFT_ROOT`. With multiple locations, choose one explicitly for storage
and single-path project review. Guided Clean Up can switch among available
locations while retaining its selection. Manual history defaults to the first saved location.
Multi-root scan JSON includes independent inventories plus combined
logical and allocated totals. Both totals count a shared file identity
once across locations.

## What to review

| View | Scope and limits |
| --- | --- |
| `drift installers` | DMG, PKG, MPKG, ISO, XIP and ZIPs with installer or app entries. Source hints include Desktop, Downloads, Homebrew, Mail, Messages, Telegram, WhatsApp, Slack, Discord and cloud folders inside selected roots. |
| `drift downloads --all` | Recursively lists files and archives in Downloads, or the explicit root. Without the flag, lists old direct files. |
| `drift junk` | Browser and communication caches, other app caches, logs, crashes and temporary files. Review in the owning app. |
| `drift files` | Files at least 100 MiB or last modified 90 days ago or earlier. Explicit filters replace that default and combine by intersection. |
| `drift apps` | Bundle versions, storage associations, possible leftovers and review-only uninstall plans. The default includes Home, /Applications and /System/Applications. Custom roots replace these defaults. |
| `drift duplicates` | Explicit opt-in to reading local file data. The overview requests confirmation before starting this review. |
| `drift media` | Photos, RAW, photo library members, exports, video, recordings, audio, documents, MobileSync backups and visible backup trees. |

**Filters** use `--kind`, `--min-mib`, `--max-mib`, `--older DAYS` and
`--newer DAYS`. Size means standalone logical length. Dates mean last
modification. Unknown and future times cannot satisfy age filters.
Cloud path recognition includes iCloud, Dropbox, Google Drive, OneDrive
and CloudStorage. A dataless flag indicates a placeholder. Provider paths
without that flag have unknown locality. A local label means no recognized
cloud evidence. Custom sync locations can escape recognition. Drift requests
macOS suppression of placeholder materialization and skips uncertain content
reads. It does not enumerate hidden APFS snapshots or check remote copies.

**Installers** reads the central directory and checks a matching local
header in local ZIPs. It does not extract or run packages. ZIP64, encrypted
or split archives and directories over 4,096 entries or 1 MiB can leave
coverage gaps. Names and structure cannot verify authenticity or prove that
software has been installed.

**Duplicates** groups equal lengths, samples data, hashes survivors and
compares every byte against a group reference. It rechecks file identities
and timestamps and omits unstable groups. This compares regular data forks
only. Permissions, extended attributes and resource forks may differ.
Hard-link aliases count once. A single-link copy with explicit independent
allocation evidence is kept before any other independent copy is suggested
for review. Unknown sharing and clones cannot serve as keepers. Use Clean Up for a separate live check and keeper selection.

**Applications** associates storage by bundle ID and name. Shared owners,
system locations, incomplete coverage and uncertain matches limit plans.
Associated totals can overlap. Review excluded folders in the owning app.
Drift cannot certify that a folder is unused, scan for
malware or tune the system.

## Investigate with Codex

The [Drift skill](skills/drift/SKILL.md) guides a read-only investigation.
To make it available locally, link the skill directory from a stable checkout
into your skills directory. Skip this step if it is already linked. Run from
the repository root with Drift on PATH.

```bash
mkdir -p "$HOME/.codex/skills"
dest="$HOME/.codex/skills/drift"
if [ ! -e "$dest" ] && [ ! -L "$dest" ]; then
  ln -s "$PWD/skills/drift" "$dest"
fi
```

In a new session, try “$drift Why did I lose 40 GB this week?” The skill
checks available capacity records, background windows and manual history.
It explains coverage gaps, separates current size from growth and limits
cleanup advice to previews. Only you can confirm an action in the terminal.

## See what takes space now

`drift usage [PATH]` refreshes live sizes independently of Storage history. It ranks
immediate children by the allocated sizes of their regular files, including
small and unrecognized files. Give either PATH or `--root DIR` to override
`DRIFT_ROOT`. Relative paths start in the current directory. Without an
override, `drift usage` starts at home. Large directories
can take time to scan and macOS may ask for access.

Open a finished folder as soon as it appears, including from the home
screen’s **Explore** view. While **Scanning** is visible, totals and shares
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

Live Explore keeps the root listing, directory summaries and sharing evidence.
Opening a folder reads metadata for its direct files as needed. Drift keeps
four recent pages, so revisiting an older folder can trigger another
one-level read. It never needs to walk the whole subtree to open it. If a
folder changed or the observations disagree, refresh before opening it.
This is a scan over time. Displayed rows and marks do not track later writes.

Explore and single-root Storage use up to eight workers, limited by the
Blood task pool. A large branch can use workers that finish elsewhere.
Drift lowers concurrency under load and stops adding file readers when
batches slow down. Set `DRIFT_WORKERS` to 1–8 for a fixed limit.
`DRIFT_USAGE_WORKERS` still works when the new variable is unset.
Use `DRIFT_SCALAR=1` to troubleshoot bulk metadata reads. Explicit refresh
retains all files for offline browsing and can use more memory.

### What a repeat scan shows

**Last scan** identifies an earlier measurement by time. The terminal can
show it while the new scan runs. Explore saves up to 512 rows for this
first screen when a root has at least 32 entries or a reusable index.
The screen serves as a read-only preview. JSON waits for the current
measurement. A live result has `cached: false` even when Drift has reused
validated folder totals.

Drift can keep a private index after a complete scan of at least 131,072
eligible files. It stores summaries of folders containing only regular
files, with 32 to 65,536 entries each. A root can retain up to 32,768
summaries. On a supported local APFS volume, Drift uses the macOS event
journal to identify changes since the start of the preceding scan.
It requires the same boot session and volume as `/private/tmp`, where it
creates and removes empty event markers. No background job is required.

Each refresh still opens directories and reads live metadata. An unchanged
folder can skip name sorting, file classification and aggregation when its
identity, timestamps and metadata fingerprint agree. A missing checkpoint,
event loss, changed directory or damaged index forces fresh measurement.
Shared files, special files and cleanup evidence are measured directly.
Multi-location Storage and scans following a recorded removal use ordered
traversal. Custom detector rules disable Storage index reuse. Explore
skips automatic persistence when the root and state directory overlap.
Use a separate `DRIFT_STATE_DIR` to enable it in that case.

**Explore** · Press **/** to filter names, **Space** to mark items across
folders, **f** to reveal the focused path in Finder, or **g** to inspect
related history. Marking a parent replaces nested marks and vice versa.
`drift downloads` lists direct files last modified at least 90 days ago in
Downloads or the selected root. Modification age cannot establish disuse.
In usage and purge, **Enter** finishes a filter and **Esc** clears it while
typing. Type **q** to search for that letter. **Ctrl-C** cancels even during
a search. Arrow keys never type letters. Matching ignores case and handles
composed and decomposed Unicode. Backspace removes one grapheme at a time.
Commands following a filter use the updated results.

### How shared files count

Each listing charges verified full APFS clones once, even across folders.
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
Cleanup and growth history continue to use logical bytes.

In JSON, `logical_bytes` and `allocated_bytes` give the row's contribution
to its listing. `standalone_logical_bytes` and `standalone_allocated_bytes`
measure the row on its own. A file's
`clone_shared` describes full clone references when available. After a write,
clones may share just some blocks. Drift keeps the separate allocations
when it cannot establish full sharing. `sharing_uncertain` flags possible
overlap or unavailable evidence. Even verified full clones cannot reveal
all overlap across data streams or snapshots. Recoverable space stays unknown.

**Optional cache** · Run `drift usage --refresh` or press **r** to save a
complete tree. Reuse it with `drift usage --cached`. Check the measurement
time before relying on it. Incomplete or cancelled scans preserve the
previous cache. Each tree is limited to 128 MiB and bound to the root
directory identity. `drift usage --invalidate` forgets the root’s offline
tree, Explore index and last-scan preview.
Live usage remains the default. Cache format 3 records hard-link membership
even when the entire data fork is shared. Drift leaves outdated caches
untouched and asks you to run `drift usage --refresh` for that root.

## Read Storage sizes

`drift scan` saves an inventory. `drift storage` reopens it. Both start with
estimated allocated space. A virtual disk can have a large logical length
and occupy far fewer blocks. A fully sparse file can legitimately show
**0 B allocated**. Press **a** in Storage or pass `--logical` to `scan`,
`discover` or `storage` for file lengths. Sorting, bars, sizes and changes
follow the selected metric. **Enter** shows both measures.

Storage sums the blocks macOS reports for regular files (`st_blocks × 512`).
A nested finding takes its bytes out of the parent. This estimate can count
shared APFS extents more than once. Explore additionally accounts for
verified full clones. Neither view can predict the space a deletion frees.
While **Scanning** is visible, use the arrow keys to move, **Enter** to
inspect a finding, **a** to switch units and **q** to cancel. Provisional
rows cannot start cleanup. A partial scan shows only measured entries.
Check **Skipped** for gaps. Partial and cancelled scans leave the last
complete journal intact. `drift storage` continues to show that journal.

Earlier inventories keep their logical history. If allocation is unknown,
run `drift scan` again for the same location to measure it. An allocated
change needs two complete scans with block counts. History, Alerts, cleanup
previews and the thresholds for listing large files use logical lengths.

## Track changes over time

```bash
drift scan
# After a build or another work session
drift scan
drift storage
```

Scan uses saved locations or Home. `discover` is an alias. To track a smaller
directory, use the same `--root DIR` or `DRIFT_ROOT` for each command.

### Compare any folder

Choose a directory and keep Drift's state outside it. Replace the example
path below. Take the first snapshot before a change, then run the second
snapshot afterward with the same root.

```bash
root="/path/to/photos"
drift snapshot --root "$root"
# After importing photos
drift snapshot --root "$root"
drift compare --root "$root"
```

**Folders** ranks paths by their change in logical bytes. Each folder owns
its direct files, including small files at any depth. A dot represents the
root's own files. Press **Enter** to see before and after sizes and **Tab**
to group siblings by parent. Open a parent to inspect changed paths.
Equal-size replacements within one folder can go undetected.

For a breakdown by type, add `--classify` to both snapshots. **Tab** then
groups changes by category. The same detectors used in discovery recognize
items such as videos, logs, build caches and Python environments. A grouped
store collects nested files once at its outer match. Mixed folders still
show individual subfolders. Use `--detectors tools.json` on both snapshots
to include [custom rules](#extend-discovery) and enable classification.
These comparison options are independent of saved inventory settings.

Use `drift diff --root "$root"` for text or add `--json` for a report.
Older comparison formats and changed detector settings require a fresh
pair. Use `drift snapshot --reset --root "$root"` with the desired options
to replace the old pair after a successful scan, then take the second
snapshot without `--reset`. This leaves general inventory history alone.

### Did the folder come back?

After a confirmed deletion, run another scan and open History or use
`drift history --cleanup --json`. Each path shows its latest retained
transfer, the count of confirmed deletions and the observation time.
**Absent** needs complete coverage and a missing name in the original
parent. **Recreated** needs a different observed identity on the same
device. **Unobserved** includes
interrupted actions, changed journal evidence and insufficient coverage.
A missing measurement stays null. A later scan can recognize recreation
even after an intervening absence. Check `drift clean history` for more
recent journal changes after the scan.

## Investigate overnight growth

Background monitoring is **off by default**. Installing Drift, opening the
browser and running `watch` leave it off. Check the current state at any time
with `drift monitor status`.

To enable monitoring for saved locations or Home now and at future logins, run
the installed executable from a stable location.

```bash
drift monitor start
drift monitor status
```

To monitor a smaller tree instead, run `drift monitor start --root .` from
that directory. Each location gets its own LaunchAgent. Overlapping roots
on the same device are refused. Status and stop address all jobs unless
given an explicit `--root`. Status JSON is one object for a single result
and an array for multiple results. Stop a job before changing its options.
Editing saved scan locations does not reconfigure running jobs. The Monitor
menu shows each job and offers opt-in controls. Each agent runs in your macOS login
session after Terminal closes. It requires no sudo. Logging out ends that
session. A restart or new login establishes a fresh baseline and records a
gap. Changes made while disabled cannot be reconstructed.

```bash
drift history
drift alerts
drift monitor stop
```

Stop removes the LaunchAgent from launchd and login startup. Recorded
windows remain available. Use `drift history --daemon` and
`drift alerts --daemon` to select only background records. They default to
the last monitored root unless you supply `--root` or `DRIFT_ROOT`.
Add `--json` for an array of windows including UTC timestamps, measured net
change, peak growth, affected folders and coverage. A null delta indicates
a baseline or coverage gap. A positive delta measures logical file growth,
which can differ from the physical space used.

When both sources exist, plain reports include a background section and
interactive `alerts` adds a **Background** tab. Manual scan JSON stays
unchanged. `--since` selects a manual scan. Use the same state directory
across commands if you override `DRIFT_STATE_DIR`.

### What the monitor records

- After the first metadata scan, Blood's macOS FSEvents stream wakes the
  agent. It groups events for 1.5 seconds, remeasures affected directories
  and indexes newly attached subtrees. Idle checks update a heartbeat every
  two minutes. No periodic home scans run. The in-memory index scales with
  directories, so large developer trees may take time and memory to index.
- A dropped batch triggers a full reconciliation. Comparable endpoints
  can still show net growth with an event gap. Uncertain coverage starts a
  new comparison. Short-lived changes between measurements can be missed.
  A stopped or interrupted worker can lose the last pending batch.
- Monitoring stays on the starting device, ignores symlinks, Trash and
  Drift state, and excludes multiply linked files. Check
  `drift monitor status --json` for the current launchd PID, heartbeat,
  last measurement, skipped and shared counts, rescans and last error.
  macOS privacy restrictions can leave parts of a tree unreadable.
- Drift keeps up to 1,024 active 15-minute UTC windows and gap markers
  per root in private `monitor/history-*.json` files, capped at 64 MiB each.
  A continuously active week needs 672 windows. Frequent gaps or unusually
  large records can shorten coverage. Check the first row for
  `history_truncated`. Quiet hours create no rows. A backwards clock change
  records a gap. Drift reads only per-root timelines. It leaves any older
  shared journal untouched.
- The overall net includes muted paths. Each window tracks up to 4,096
  folders for detail and shows up to eight, plus overlapping category totals.
  Omitted changes still affect the net. Check `truncated` and `trigger_truncated`.
- An alert records at least 100 MiB of net **unmuted** growth within a window.
  `unmuted_peak_bytes` and `trigger_folders` preserve the largest such rise
  and its leading positive contributors even if other paths shrink or
  later changes are muted. `unmuted_delta_bytes` is the current unmuted net.
  `peak_growth_bytes` measures the overall peak, which can be zero.
  Older windows may have unknown unmuted evidence. Mutes leave duplicate
  and repeated environment warnings visible.
- For optional macOS notifications, start with
  `drift monitor start --notify`. Drift requests at most one notification
  per root per hour via macOS Script Editor. Drift saves the cooldown before requesting
  delivery, so a failed request also consumes it. The message omits paths. Delivery
  depends on notification permissions and Focus settings.
- Writer sampling is off by default. `drift monitor start --processes` opts
  in until stopped. On growth, Drift considers up to 128 file events and
  asks macOS `lsof` about at most 16 files in growing folders, at most once
  per 30 seconds. It saves up to four directory, time and process name
  observations per window. `writers` and `writer_status` remain in history
  after stopping. A writable handle is weak evidence. Short-lived processes
  can disappear before sampling. Drift reads no file contents for monitoring
  and saves no process arguments, descriptor lists or PIDs in these samples.
  Directory and process names can be sensitive. The daemon performs no cleanup.

## Volume capacity

`drift status` shows the volume containing the selected root. Use
`drift status --json` for a read-only reading. Add `--record` to start
history manually. The optional background monitor samples once an hour.
Drift retains up to 336 hourly readings per volume UUID. macOS reports
used space and available space separately because APFS shares capacity.

Seven-day change compares actual volume use with a reading seven days
earlier (up to six hours older). Drift requires readings on at least six
UTC days, no gaps above 48 hours and a consistent volume capacity.
Daily rates use the median of at least five roughly daily intervals from
actual observations. A one-time download followed by flat days yields no
projection. Time to full requires an overall drop in available space, a
positive median loss, declines in at least two thirds of intervals and a
majority of rates within a factor of two of the median. Confidence is high
when all of at least six intervals agree, moderate for other qualifying
trends, low for inconsistent trends and `insufficient` when observations are missing.
JSON includes `confidence`, `declining_intervals` and `trend_intervals`.
These describe historical consistency. Snapshots, future writes and macOS
purging can change available space abruptly.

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
| `drift` | Open the overview and choose a section |
| `drift settings` | Inspect locations, protections and mutes |
| `drift usage [PATH]` | Browse home or a chosen directory with no baseline |
| `drift snapshot --root DIR` | Save a complete folder snapshot |
| `drift compare --root DIR` | Browse changes between the last two folder snapshots, or print them when piped |
| `drift diff --root DIR` | Print the same folder comparison as text or JSON |
| `drift scan` | Save and show a general inventory with findings, skipped paths and growth |
| `drift storage` | Reopen the latest inventory without scanning |
| `drift alerts` | Show findings with unusual activity or possible duplication |
| `drift history` | List up to 12 inventories in UTC and compare their totals |
| `drift monitor start` | Enable background monitoring now and at login |
| `drift monitor status` | Check service health and recent activity |
| `drift monitor stop` | Disable monitoring and keep recorded history |
| `drift watch` | Observe changes over three two-second intervals in the foreground |
| `drift status` | Inspect volume usage, available space and the seven-day trend |
| `drift downloads` | Inspect direct files at least 90 days old |
| `drift protect PATH` | Prevent cleanup of a directory and overlapping paths |
| `drift mute PATH` | Suppress expected growth alerts while retaining measurements |
| `drift purge` | Review project artifacts together |
| `drift clean` | Start guided review or print the category guide |
| `drift clean history` | Inspect permanent activity and interruptions |
| `drift clean PATH` | Preview one path with an optional --kind |

**Terminal controls** · Move with ↑/↓ or **j/k**, inspect or go back with
**Enter**, switch views with **Tab** and quit with **q**. In storage,
**[** selects an older baseline and **]** a newer one. **p** runs a live
preview. It cannot remove files. Set `NO_COLOR` for monochrome output.

Blood generates help and completions from the same command definitions. Try
`drift watch --help` or `drift --completions zsh` (also `bash` and `fish`).

**Scripts** · Piping a report gives plain text. Add `--json` to `diff`,
`usage`, `downloads`, `scan`, `files`, `apps`, `media`, `duplicates`, `installers`, `junk`, `storage`, `alerts`, `history`, `status`,
`monitor status`, `watch`, protection and mute lists or a cleanup preview.
Watch writes one object per interval. History JSON is an array of summaries.
Use `storage --since N --json` or `alerts --since N --json` for per-path
changes against N scans ago. The default is the immediately preceding scan.
`metric` identifies the current ranking. Use `allocated_bytes` for the
estimate, `allocated_delta_bytes` for a finding and `net_allocated_bytes` for
the inventory change. Null means unknown. For logical values use
`logical_bytes`, the finding's `delta_bytes` and `net_logical_bytes`.
`delta_bytes_metric` identifies the logical series, including observations
and alerts, even when the display ranks by allocation.

```bash
drift history
drift storage --since 2 --json
```

## Read the evidence

`drift diff --json` reports a signed `logical_delta_bytes` and one row per
changed path in `changes`. Each row includes `before_bytes`, `after_bytes`,
`delta_bytes` and the changed `categories` with their own signed deltas.
Category changes can offset each other. The folder and category views
explain the same bytes.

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
  with equal names and lengths, suggest duplication. Only the opt-in duplicates view compares
  file contents. An MCP configuration or directory suggests context only.
- After a drop of at least half, a return to 80% of the peak flags recurrence.
  Improvement requires two further active intervals, at least an hour since
  the peak, and a size still at or below half. Idle or sparse samples cannot
  verify a fix. Inspect alternatives and tradeoffs before changing retention,
  rotation or environment reuse. Drift leaves other tools’ configuration alone.

Watch samples file lengths and modification times. Both `--samples` and
`--interval` (seconds) accept values from 1 to 3,600.
`--processes` uses macOS `lsof` and a small native process bridge for visible
writable handles, parents and process-wide disk write counters. A handle
suggests a possible writer. Counters can include unrelated files. Short-lived
writers can be missed and permissions can hide activity. Sampling still
reports growth when attribution is unavailable. Ctrl-C stops monitoring.

### Review application data

Discovery groups app folders in Library/Caches, Application Support, Logs
and Group Containers. It also flags crash reports, old installer images in
Downloads and simulator runtimes inside the scan. Check compatibility in
Xcode before retiring a runtime. These findings are for review only.

For app folders Drift compares names and identifiers with applications in
the scan. It reads regular Info.plist metadata up to 1 MiB under application
bundles in Applications. For up to 512 unmatched candidate IDs it also
queries the local macOS application registry, including apps outside the
root. It never launches them or walks other application directories.

A possible orphan requires a complete scan, 90 days without a modification
and no matching bundle or registration. An unregistered app may still use
the data. Shared containers and system identifiers get separate treatment.
An inconclusive lookup leaves ownership uncertain. Registration alone cannot
establish active use or exclusive ownership.

## Protect projects and review artifacts

Run `drift protect PATH` to prevent deletion inside or above a directory.
Paths are relative to the current directory. Use `drift protect --list` or
`drift protect --remove PATH`. `drift mute` accepts the same options for
expected growth. Measurements remain visible. Mutes apply to manual alerts
and future background growth, without erasing earlier windows. Rules live
under `~/.config/drift`, independently of the selected history directory.

After `drift scan`, run `drift purge`. **Tab** cycles through artifacts,
projects, worktrees and repositories. Project boundaries follow the nearest
recognized manifest or Git root. Only checkouts with Git metadata appear in
the worktree and repository views. Drift checks HEAD, objects and refs.
For a linked checkout, it reads the Git directory pointer, common directory
and reciprocal pointer to the same marker. These small metadata files can
be outside the chosen root. Incomplete or symlinked metadata can prevent
identification. A checkout label says nothing about which tool created it.
Refresh older inventories with `drift scan` to collect Git evidence.

Use **/** to filter and **e** to show eligible items. Group totals reflect
the filter. **Enter** opens a group and **Backspace** goes up. **Space**
toggles individual eligible artifacts. Group selection skips recent changes and requires seven quiet days of live metadata. Review recent artifacts individually. **v** reviews the selection
from any view, including marks outside the current filter. **Enter** also
reviews from an artifact list. Check every path, consequence and the
logical total before typing the displayed phrase. Each item is rechecked
independently. A skipped item returns status 2. Piped output and
`drift purge --json` only preview. JSON repeats `project_total`,
`checkout_total` and `repository_total` for each member. Never sum
repeated totals. `delta_bytes` compares the last two recorded inventories.
Age and earlier size changes are clues, never permission. Rust, SwiftPM,
Gradle and custom JavaScript outputs stay review-only.

## Permanent cleanup

Open **Clean Up** from the home screen or run `drift clean`. Start with
**Review only** or choose one item, then **Add to selection**. Project
artifacts use Space to mark eligible rows and **v** to review the marks.
You can switch saved locations, remove individual selections or clear
everything. Leaving Clean Up discards all marks. Nothing starts selected.

**Review selection → Final review** lists the exact paths, reasons,
consequences and logical sizes. Each operation on each volume needs a
separate typed challenge. **DELETE** permanently removes local items.
There is no undo. **REMOVE DOWNLOAD** asks iCloud to evict a local copy
while retaining the cloud original. Return cancels the current group and
all remaining groups. Completed actions stand. A confirmation expires
with its review. Monitoring never performs cleanup.

Preview an exact path relative to the selected root. These examples
only report evidence.

```bash
drift clean web/.next/cache --json
drift clean Downloads/Setup.pkg --kind installer --json
drift clean Downloads/notes.txt --kind personal --json
drift clean Downloads/copy.pdf --kind duplicate --keep Downloads/original.pdf --json
drift clean history --json
```

For interactive execution, replace `--json` with `--apply` and check the
entire live review. A pipe or JSON request never grants permission. Size,
age, a discovery label or a custom detector cannot authorize an action.

| Kind | Supported scope and cost |
| --- | --- |
| `installer` | Downloads or Desktop. A local ZIP with checked installer entries, a flat XAR package with distribution or package and payload metadata, or a single-segment UDIF v4 DMG with a block map. DMG requires a successful empty attachment list from `hdiutil info`. Even an unrelated attachment blocks it. No mounting or execution. A valid container may hold other files. Inspect them first. ISO, XIP, MPKG, package directories and ambiguous formats stay review-only. |
| `junk` | Individual VLC `.cache` files directly under `~/Library/Caches/org.videolan.vlc`, `tmp/*.tmp` there after seven days, and `~/Library/Logs/VLC/*.log` after 30 days. Also Chrome Default network cache entries named `f_*` under `Cache/Cache_Data`. Quit the app first. Offline data and diagnostics may be lost. |
| `project` (default) | Exact eligible artifact from the current inventory. Rebuilds can require a network. See below. |
| `personal` | One recognized document, photo, audio or video file in Downloads, or at least 100 MiB in Documents, Desktop, Movies or Pictures. Check the backup yourself. |
| `duplicate` | Choose a separate keeper in the supported personal folders. Both copies must be independent with matching full bytes and acceptable metadata. Links, uncertain sharing, resource forks, ACLs and most extended attributes block removal. The keeper must stay outside all selected paths. |
| `app` | A simple, idle user bundle directly in a flat `~/Applications` with matching executable and bundle metadata. Choose Home as root. System apps, complex components, uncertain registration, shared ownership, receipts and recognized management signals require vendor guidance. |
| `app-data` | Separately select the exact exclusive `~/Library/Caches/<bundle-id>` while the owner is installed. Requires a cache signature and only supported flat cache files. Documents, support directories and preferences stay untouched. |
| `cloud` | A current, uploaded regular file under the standard iCloud Drive root. Requires provider, account, network and sync evidence. Missing or conflicting evidence keeps the file review-only. Check sync and use Finder’s Remove Download when available. Provider failures never fall back to deletion. |

### Project safeguards

Drift rechecks Git, visible handles, ownership, protection rules and live
membership. A sensitive descendant blocks the entire tree. The checks cover
recognized managed libraries, backups, secrets, databases, media and common
documents. Generated plain text and Markdown can still contain unique work.

- Eligible project caches are limited to `.next/cache`, `.turbo/cache` and
  tagged `.pytest_cache` directories ignored by Git.
- For `node_modules`, preview reads bounded npm metadata. It requires a
  matching project manifest, npm v3 lock and hidden installation record,
  matching flat registry packages and no newer modifications or metadata
  changes. Linked workspaces, conflicting records, pnpm, Yarn, Bun and
  Python environments remain manual reviews. Timestamps and matching
  records cannot prove original package contents or future availability.

### Activity and interruptions

Stop writers before confirming. Local removal requires owned, canonical
entries on the root’s local APFS device with ownership enabled. Drift
checks known cloud paths, provider metadata and iCloud status. macOS
cannot identify every custom sync tool, active process or managed install.
Keep synchronized and uncertain paths protected.

Drift visits only reviewed entries, children first. It records intent
before each action. An exclusive same-directory rename to a visible
`Drift-review-<nonce>` name allows an identity check before unlink.
If the check fails, Drift attempts to return the name without overwriting
anything. A crash or collision can leave the temporary name in place.
Inspect both paths in Activity. Drift never retries automatically.
Existing Trash and old move records remain untouched.

`drift clean history` shows up to 256 item records, dropping whole earlier
batches when space is needed. Deleted, download removed, skipped, failed,
partial, unknown and not attempted are distinct outcomes. After interruption the completed
count is a lower bound. Concurrent external writes and renames can still
race the last system calls. Volume availability before and after includes
all activity on that filesystem. Neither the difference nor selected
logical bytes measures space recovered by Drift. Run another scan to see
what returned.


## Extend discovery

Run `drift scan --detectors tools.json` to replace up to 128 rules for the
location. Later CLI and terminal scans reuse them. Supply a JSON file
containing `[]` to clear them. A protected match inside a grouped artifact
blocks the group at discovery and again during live review. A rescan
invalidates an open confirmation if its timestamp or detector list changes.
Directory suffixes match whole trailing components. File suffixes match the
filename. Kinds are `cache`, `log`, `archive` and `data`. Conflicting rules retain the more restrictive classification. Extensions cannot authorize cleanup or execute code.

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

- Manual scans skip symlinks and count each hard-linked regular file once by
  device and inode. The first sorted path gets the bytes. Link changes can
  shift attribution. APFS clones and sparse files may share or omit physical
  storage. Walks are live and support UTF-8 names. Non-UTF-8 names are skipped.
- Snapshot errors return 2 and preserve the prior pair. Discovery saves
  partial results and lists skipped paths. A partial report or watch returns
  2. Net comparisons require complete endpoints. A missing finding can
  mean removal, regrouping or a threshold crossing. Unknown deltas stay
  null. Invalid arguments, unavailable baselines and failed actions return 1.
- History lives in `$XDG_STATE_HOME/drift` (default `$HOME/.local/state/drift`)
  or `DRIFT_STATE_DIR`. Use a private location outside snapshot roots.
  Discovery excludes its state directory and Trash. Scans store paths,
  timestamps, sizes and classification evidence locally. Changing detector
  rules starts a new history for that root. Watch saves no history.

## Source map

Start in [src/main.blood](src/main.blood) for argument parsing and routing.
All sources share one Blood package.

| Directory | Responsibility |
| --- | --- |
| [commands](src/commands) | CLI routes, previews and presentation |
| [cleanup](src/cleanup) | Eligibility, protection, reviewed batches, permanent actions and activity records |
| [traversal](src/traversal) and [discovery](src/discovery) | Traversal, accounting, visitors and inventory |
| [detectors](src/detectors) | Evidence and classification, without deletion authority |
| [catalog](src/catalog), [apps](src/apps), [duplicates](src/duplicates) | File reviews, ownership associations and content comparisons |
| [config](src/config), [safety](src/safety), [history](src/history) | Locations, restrictions and saved observations |
| [usage](src/usage) | Shared accounting, selection, reports and interactive drill-down |
| [comparison](src/comparison) | Folder snapshots and change calculations |
| [analysis](src/analysis) | History, growth windows, notification cooldown and volume forecasts |
| [daemon](src/daemon) | User LaunchAgent, FSEvents, directory index and background reports |
| [monitoring](src/monitoring) | Foreground sampling and the macOS process bridge |
| [platform](src/platform) | State path checks and bounded subprocess execution |
| [terminal](src/terminal) | Keyboard navigation, layouts and drill-down |
| [tests/native](tests/native) | Blood tests and fixtures |
| [proofs](proofs) | Finite models and conformance against production decisions |
| [tests](tests) | Python CLI and pseudo-terminal tests, helpers and benchmarks |

The walker delegates file handling to a feature-specific visitor. Inventory
alone needs bundle metadata, usage needs clone information, and snapshot
and foreground watch scans need neither. Cleanup policy runs outside the walk.
Blood discovers `*_tests.blood` across this package. Native tests and proofs
use its private functions and stay out of production builds.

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

## Benchmark Explore

See the [Drift and Mole benchmark](BENCHMARK.md) for the generated tree,
disk reserve, interleaved trials and checks for a usable terminal listing.

## Check a change

Install `tmux` for screen tests. `blood pkg fetch` retrieves the pinned
terminal package and the test-only `verify` dependency. See
[verification notes](VERIFICATION.md) for the finite proofs, failure
control, stress commands, measurements and their limits.

```bash
export BLOOD_CC=/usr/bin/clang
blood test --engine native
blood check
blood lint src/ tests/native/ proofs/
scripts/verify-proofs
python3 tests/contracts.py
blood build
python3 -m unittest discover -s tests -v
python3 tests/benchmark.py
```

The proof gate runs 34 named checks against independent finite models.
Runtime contracts also check caller obligations and guarantees. Extend
the specification and its production adapter when a
modeled decision changes. The [proof check](VERIFICATION.md#required-proof-check)
runs locally and in GitHub Actions. Follow the setup there to check the
outgoing commit before pushing to `main`.

The Python standard-library tests run the built executable against temporary
fixtures on macOS. A pseudo-terminal tests terminal restoration and fragmented input.
Isolated tmux sessions check screen contents after incremental redraws.
Daemon tests need a logged-in macOS GUI session. They register temporary
LaunchAgents with distinct labels and disposable home directories, exercise
automatic restart and remove the test jobs. No test enables monitoring for
your actual home directory.

The benchmark creates 100 dependency trees, 1,000 Python environments and
20 sparse disk images. It checks the totals and measures five warm runs
with full history, including process startup and JSON output. Real home
directories, network volumes and permission prompts can take much longer.
