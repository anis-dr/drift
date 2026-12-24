# Drift

Drift 3.4.0 is a native macOS CLI and terminal browser for finding what takes
space and reviewing what you can remove. Run `drift` for current free space,
locations and a menu. Opening the menu leaves your files alone. Each scan
measures the chosen location on demand.

## Find the biggest items

```bash
drift
drift status --json
drift analyze --top 5
drift analyze --created 24h
drift usage .
drift scan --root "$HOME/Projects" --json
drift files --kind video --min-mib 100 --older 90
drift clean
```

Press **Enter** to open Clean. Use the arrow keys and **Enter**, or press
a number to open an action immediately.

1. **Clean** checks caches and logs, printing each result as it
   arrives. Nothing is removed until you choose **Clean now**.
2. **Uninstall** searches applications and shows individual cache entries.
   Mark each item explicitly. You can still cancel at final review.
3. **Optimize** checks 18 maintenance tasks, then applies the ones that are
   needed after one confirmation. It explains every task it skips.
4. **Analyze** names the places that hold the most, at whatever depth they
   are. Change the depth, look at recent files only or browse the whole tree.
5. **Status** shows current volume use, available space, CPU load, memory
   and uptime. **R** refreshes the readings. No background process runs.

**M** opens the command reference and additional tools including Storage,
Projects, file reports, duplicates, receipts and settings. **V** shows the
version and **Q** quits. Each action also has a direct command.

```bash
drift clean --dry-run
drift review
drift uninstall --json
drift optimize --dry-run
drift analyze
drift status
```

Run `drift settings --add DIR` to save a location.
The first saved location replaces the Home default. Remove a location with
`drift settings --remove DIR`. Up to 32 canonical directories can be saved.
A parent covers nested locations on its device. A mounted volume underneath
it needs a separate selection. Re-add a replaced directory after checking
its identity. The overview keeps available locations usable when a drive
is offline. An all-location CLI scan refuses unavailable selections and
names the affected path. Override saved locations with `--root DIR` or
`DRIFT_ROOT`. With multiple locations, choose one explicitly for purge
and single-path review. `drift review` can switch among available
locations while retaining its selection.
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
for review. Unknown sharing and clones cannot serve as keepers. Use `drift review` for a separate live check and keeper selection.

**Applications** associates storage by bundle ID and name. Shared owners,
system locations, incomplete coverage and uncertain matches limit plans.
Associated totals can overlap. Review excluded folders in the owning app.
Drift cannot certify that a folder is unused, scan for
malware or tune the system.

## See what takes space now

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
That is not growth: Drift cannot see what was deleted or replaced. Where a
file system keeps no creation time, those files are counted as undated and are
never guessed from another time.

In a terminal, **Tab** switches between **Size**, **Created**, **Modified** and
**Browse**. **d** changes the depth, **p** the period and **a** the size metric.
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

Analyze and single-root Storage use up to eight workers, limited by the
Blood task pool. A large branch can use workers that finish elsewhere.
Drift lowers concurrency under load and stops adding file readers when
batches slow down. Set `DRIFT_WORKERS` to 1–8 for a fixed limit.
`DRIFT_USAGE_WORKERS` still works when the new variable is unset.
Use `DRIFT_METADATA=stat` to compare per-entry metadata reads with the
default macOS bulk reader. Unsupported results fall back to per-entry reads.

### How shared files count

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

## Understand Scan results

`drift scan`, `drift storage` and `drift discover` run the same scan.
Use `--logical` to sort by length. A sparse virtual disk may legitimately
show **0 B allocated**. Storage sums regular file blocks reported by macOS
(`st_blocks × 512`). Shared APFS extents can count multiple times here.
Analyze additionally accounts for verified full clones.

Discovery recognizes project dependencies, Python and Conda environments,
compiler and package caches, Xcode data, simulators, Docker storage, models,
backups and downloads. It lists individual files from 100 MiB, logs from
10 MiB, and directories with at least 100 MiB of unexplained files. Grouped
stores can absorb files. Nested findings consume their bytes first, so the
parent shows only the remainder. Small unlisted files still count in the total.
Add `--docker` to request separate read-only Docker Desktop usage, the sizes
that Docker calls reclaimable and exited container counts through the local
socket. These figures can overlap VM files.

Three matching sets of Python package names and versions can flag repeated
environments. Equal names and lengths can flag possible duplicates. Check
the actual contents before deciding. Modification dates cannot establish last
use or whether a project has been abandoned.

### Review application data

`drift uninstall` starts with user applications. With the default Home it
also lists shared and system applications for review only. An explicit root
or saved location limits discovery to that location. A partial catalog blocks
all selection. Eligible removal remains limited to verified user installations
in `~/Applications` and separately checked, exclusive caches.

Use **/** to search, **S** to switch between size and modification date,
**O** to reverse the order, and **h** or **l** to page. Sizes here are
logical lengths. **Space** marks one item and **Enter** opens review.
**Q** or **Esc** offers to keep or discard pending marks. Application data
and the app itself always require separate marks.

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
`drift protect --remove PATH`.
Rules live under `~/.config/drift` independently of the receipts directory.

Run `drift purge` for a live project review. **Tab** cycles through artifacts,
projects, worktrees and repositories. Project boundaries follow the nearest
recognized manifest or Git root. Only checkouts with Git metadata appear in
the worktree and repository views. Drift checks HEAD, objects and refs.
For a linked checkout, it reads the Git directory pointer, common directory
and reciprocal pointer to the same marker. These small metadata files can
be outside the chosen root. Incomplete or symlinked metadata can prevent
identification. A checkout label says nothing about which tool created it.

Use **/** to filter and **e** to show eligible items. Group totals reflect
the filter. **Enter** opens a group and **Backspace** goes up. **Space**
toggles individual eligible artifacts. Group selection requires seven quiet
days of live metadata. Review recent artifacts individually. **v** reviews the selection
from any view, including marks outside the current filter. **Enter** also
reviews from an artifact list. Check every path, consequence and the
logical total before typing the displayed phrase. Each item is rechecked
independently. A skipped item returns status 2. Piped output and
`drift purge --json` only preview. JSON repeats `project_total`,
`checkout_total` and `repository_total` for each member. Never sum
repeated totals. Rust, SwiftPM, Gradle and custom JavaScript outputs stay
review-only.

## Clean caches and logs

Press **Enter** on **Clean** or run `drift clean`. Output stays in the
terminal's scrollback. Drift checks 89 named jobs in fixed locations
under your home folder and never walks the rest of it. Named jobs cover app
caches and logs, browsers, cloud and office apps, developer tools, package
managers, utilities and virtual machines. Four more jobs look for the caches,
logs and crash reports of every other app.
Personal files, projects, installers and duplicates are never part of Clean.
Use `drift review` for those.

Named jobs know the app and its exact folders. The jobs under **Other apps**
work by location and leave out what could be more than a cache:

| Job | What it takes |
| --- | --- |
| Other app caches | Folders and files in `~/Library/Caches` |
| Other app logs | Folders and files in `~/Library/Logs` |
| Other app web caches | `Cache`, `Code Cache`, `GPUCache` and similar folders of a web engine in `~/Library/Application Support`, also for each partition |
| Other app crash reports | Finished `.dmp` reports in a web engine's `Crashpad/completed` folder in `~/Library/Application Support` |

The last two take nothing else from `~/Library/Application Support`. Each line
says which of them it means. The job of a named app can include its logs and
finished crash reports too. The list shows every app that these jobs matched,
before Drift asks. **Customize cleanup** keeps any of them. That keeps everything Clean
found in the app's folder, both web caches and crash reports. An app that a
named job covers stays with that job, so its age limit, running programs and
exclusion hold for its other caches too.

Drift keeps the folders of macOS, password managers, licences, security and
VPN software, mail, notes and messages, offline media, sync and backup tools,
database clients, AI tools, editors, developer environments and cleanup tools.
Unless a named job covers it, their cache stays. In any other app's folder one
file is enough to keep all of it: a cookie, session, account, document,
download, AI model, program or database. `Cache.db` and similar names count as
a cache. `customers.db` does not. Drift goes by names here and does not read
the files. It also keeps an app's folder while a program with a similar name
is running, or while any of its folders has an open file.

Clean leaves cookies, website storage,
profiles, documents, app group containers, offline music and temporary Office
files, also when they sit inside a cache folder that it knows. Sandboxed apps
are cleaned only by a named job, and only when macOS metadata names the app.
Clean never looks at temporary folders. It does not
guess which apps were removed. `drift apps` lists possible leftovers.

Folders where a tool installs programs and runs them from there are not
caches. A program can keep its only data beside its code. This covers
`~/.npm/_npx`, Yarn's and Bun's global package folders, Corepack and the type
packages that TypeScript installs. No command removes them. Use the tool
itself, such as `npm cache npx rm`. Drift still offers npm's download cache,
logs and prebuilt files. Deno's folder stays wherever `DENO_DIR` puts it. A
relative `DENO_DIR` could be any folder, so then Drift leaves all other apps
alone.

```bash
drift clean --dry-run
drift clean --json
drift clean --exclusions
```

In a terminal, Clean lists what it can remove and then asks one question.
Move with the arrow keys and press **Enter** on a choice:

| Choice | What it does |
| --- | --- |
| **Clean now** | Permanently removes your own files from the list. It never asks for administrator access |
| **Include system files** | Removes the system files as well, after macOS has asked for administrator access |
| **Customize cleanup** | Opens the list of exclusions, then shows a new review. Removes nothing |
| **Cancel** | Removes nothing, like **Esc** and **q** |

Each choice shows its number of items and their allocated size. System files
are offered only when there are any. When there is nothing else to remove, the
choice is called **Clean system files** and **Cancel** is marked first.

- Each line of the list shows the job, the number of items and their allocated
  size. Press **D** for every path and the reason of each item that stays, such
  as a running app, an open file, recent use or a protected name.
  `drift clean --dry-run` prints the same without a question.
- **Enter** counts only by itself, after the question has been on the screen
  for half a second and two seconds after the last **Enter**. Until then the
  last line says **Enter in a moment**. A held key, a pasted line and keys that
  were typed during the scan choose nothing. Neither do pipes or the end of
  input.
- A job stops looking after 20 seconds and reports what it could not check.
- A review expires after five minutes, including time spent in the exclusion
  list, at the password prompt or waiting for another Drift. Run Clean again
  after that.
- **q**, **Esc** or Ctrl-C stops at the next entry. Finished removals stand.
  A folder that stopped halfway is reported as partly removed.
- Drift reads your rules again and checks each location under lock just
  before removing it. A location that changed, opened or gained a file since
  the review is kept. So is one whose owning app is running. Tools that run
  through Node, Python or a shell are recognized by the script they run.
- When macOS does not answer a check, the item stays and is listed as not
  checked. Drift never reads a missing answer as idle, healthy or empty.
- "Already clean" means every check finished. Otherwise Drift says that the
  check is incomplete and lists what it could not read.
- The summary counts removed items and their allocated size. The measured
  change in free space is a separate figure. Other apps, snapshots and
  shared blocks also move it.

Exclusions are saved under `~/.config/drift` and apply at once and to every
later run of Clean, Review, Purge, Uninstall, Optimize and exact paths. Rules
are saved as `job:ID`, `task:ID` or `path:LOCATION`, so a job and a folder
with the same name stay apart. A job covers all of its locations, a location
covers everything in it. Capitals, accents typed in another form, links and
renames that macOS treats as the same name make no difference. If Drift cannot
look up a saved location, it removes nothing and says so. Excluding
`other-app-caches`, `other-app-logs`, `other-app-web-caches` or
`other-app-crash-reports` keeps that kind for all apps without a named job.

These three forms are the only ones. A location is relative to your home
folder or a full path, and `~` is not expanded. If `rules.json` holds a rule
in another form, a job or task that this version does not have, or an unknown
entry, every command that needs the settings stops with an error that names it.
Drift never guesses what such a rule meant, never skips it and never rewrites
it. Correct or remove the entry in `~/.config/drift/rules.json`, then choose
again with `drift clean --exclusions`. If the file becomes invalid while Drift
is removing, it starts nothing more and lists the rest as not started.
Built-in protections always apply and cannot be turned off.

Two groups of system files need administrator access: system crash reports
and rotated system logs that are at least a week old. They are part of the
same list, exclusions and final check as your own files, and are removed only
with **Include system files**. macOS `sudo` then asks for the password in the
terminal, or for Touch ID if you have set up macOS to use it for `sudo`. Drift
does not change that setup. It never reads or stores the password, never runs
as root itself, and only the listed files use the access.
Each file must still have its reviewed name, identity and change time, and
counts as removed only when the removal finished and the file is gone.
If access is refused, your own files are still removed and the summary says
how many system files were skipped. Ctrl-C at the password prompt starts
nothing. A dry run and JSON output never ask.
One run reviews up to 500 files in each system folder.

If Docker Desktop is installed, Clean also shows what its images, containers,
volumes and build cache take, and how much of it Docker calls reclaimable.
These figures come from Docker on this Mac, are never part of the cleanup or its
totals, and can overlap the disk image. Drift does not start Docker, never asks
an engine on another machine and removes nothing from it. Docker gets at most
two seconds after the scan. Without an answer Clean shows the size of the disk
image on this Mac, or says that the size is unknown. Use Docker's own commands
to free that space. JSON output leaves Docker out.

`drift clean --json` reports `entries` with `path`, `relative`, `group`,
`job`, `kind`, sizes, `eligible`, `reason` and `unknown`, plus `complete` and
`skipped`. `unknown: true` means that the reason is a check without an answer.
`kind` is `cache` or `system`. System entries carry an absolute path and can
only be removed from the interactive list. Preview a cache entry with
`drift clean RELATIVE --kind cache --json`.

| Exit | `drift clean` | Exact paths, Review, Purge and Uninstall |
| --- | --- | --- |
| 0 | Finished, or cancelled at the question | Everything approved is gone, or a preview finished |
| 2 | Something was kept, partly removed or could not be checked, or you declined administrator access | Only some of it is gone, or a preview could not check everything |
| 1 | The review expired, or a removal failed or could not be confirmed | Nothing was removed, or a removal failed or could not be confirmed |
| 130 | Interrupted | Interrupted |

Clean does not empty Trash or clear recent items, Mail downloads,
incomplete downloads, browser service workers, the Go module cache or
`.gradle`. It does not run `brew cleanup` or change Time Machine. Activity
checks see only your own processes. For your own files Drift uses a process
list that is at most a quarter of a second old, and macOS itself then refuses
to remove a file that any program has open. If macOS cannot make that check,
Drift removes nothing. System files are checked with one list per folder, so
an app that opens one after that can still lose it. An empty folder can be
removed while a program is using it. macOS may ask separately before letting the terminal read another app's data. Without that access the
check stays incomplete and exits 2.

## Optimize this Mac

`drift optimize` samples processor use, checks 18 tasks and shows which
would change something. Type `yes` to apply those marked **→**. Each task is
checked again before it runs and gets a record in `drift receipts`.

| Result | Tasks |
| --- | --- |
| Can apply | Quick Look cache, DNS cache, network `.DS_Store` setting, invalid legacy system overrides, home folder permissions, Spotlight |
| Reports only | Saved window states, unused space in Mail, Safari and Messages databases, network connection, periodic maintenance, download history, damaged preferences, Finder shared lists, disk health, launch agents, notification and usage database size |
| Always skipped | Login items. Reading them needs Automation permission. Drift points to System Settings |

Tasks report **Unchanged** when there is nothing to do, **Unavailable** when
this Mac lacks a tool and **Unknown** when something could not be read or
checked. A check without a full answer never counts as healthy, and Optimize
then exits 2. **Applied** means that
Drift checked the result afterwards. macOS gives no result to check for the
Quick Look, DNS and Spotlight requests, so those say **Requested**. Drift
never compacts databases, flushes network routes, runs periodic scripts or
deletes your download history.

Protected paths, saved exclusions and the five-minute expiry apply to every
file a task may change. Exclude a whole task from the list in
`drift clean --exclusions`.
Steps that need administrator access use the same `sudo` prompt as Clean,
after a question of their own. Decline it and the other tasks still run, with exit 2. Optimize works only on your own
account. It refuses `--root` and running as root. The DNS check looks up
`example.com`. Use `--dry-run` or `--json` to check without applying.

## Terminal status

Clean, Optimize, Analyze and `drift usage` report their state to terminals
that support the OSC 7501 program status sequence. States are working,
waiting for permission, done, idle after cancellation and error. Drift sends
them only to a terminal, never to pipes or JSON. Other terminals ignore them,
and tmux does not pass them on. The terminal decides how to display them.

## Review one item at a time

Run `drift review`. The first pass reads the
chosen location and groups results by type. Use the arrows and **Enter**
to open a group. Personal files have a separate tab because they may be your only copy. Check your backups before proceeding.

- **Tab** changes groups. The focused row shows its path and the reason
  for its status. **p** checks a row and opens details without marking it.
  **Esc** returns to the summary with marks intact.
- Drift checks up to six candidates per group initially. **Space** toggles
  a **Ready** row. On **Check**, Space runs the same live check and marks
  the item only if eligible. **Blocked** rows cannot be selected. If the
  item changed since discovery, reopen the review to start again.
- **Enter** with marks in a list or **v** opens your selection. Go back to keep choosing, deselect individual
  items or clear everything. **l** switches saved locations when available.
  A cancelled or failed switch retains the previous list and selection.
  **q** offers to keep or discard pending marks. During scanning, **q**
  cancels between filesystem calls or individual checks.
- **s** lists skipped paths on a partial scan. Choose a narrower, complete
  location before reviewing project cleanup.
- **m** opens application removal, local iCloud downloads and duplicate
  comparison. Comparing duplicates reads local file contents and requires
  choosing a keeper.

Discovery estimates disk use from allocated blocks. APFS clones can share
blocks. For eligible local items, Drift measures the files again during
review and uses that allocation for selection and confirmation. If a block
count is unavailable, allocation stays unknown. A mixed selection
shows how many measurements are available. Open details for logical lengths.
Neither figure predicts the change in free space.

**v → Final review** lists the exact paths, reasons, consequences and sizes.
Each operation on each volume needs a separate typed challenge. **DELETE** permanently removes local items.
There is no undo. **REMOVE DOWNLOAD** asks iCloud to evict a local copy
while retaining the cloud original. Return cancels the current group and
all remaining groups. Completed actions stand. A confirmation expires
with its review.

### Review and act from the CLI

For a read-only list, pipe `drift review` or run `drift review --json`.
The JSON returns `read_only`, `root`, `complete`,
`skipped` and `entries`. Each row includes the absolute `path`, `relative`
path, `kind`, sizes, `checked`, `eligible` and `reason`. Unchecked entries
need an individual preview. Discovery never supplies confirmation phrases.
Exit 2 signals partial coverage.

Use a single root and an exact relative path to preview one item. All of
these commands only inspect files.

```bash
drift clean --dry-run --root "$HOME"
drift clean --root "$HOME" --json
drift purge --root "$HOME/Projects" --json
drift clean web/.next/cache --root "$HOME/Projects" --json
drift downloads --all --root "$HOME/Downloads" --json
drift clean Downloads/Setup.pkg --kind installer --root "$HOME" --json
drift clean Downloads/notes.txt --kind personal --root "$HOME" --json
drift clean Downloads/copy.pdf --kind duplicate --keep Downloads/original.pdf --root "$HOME" --json
```

A project preview runs its own complete inventory. Other kinds inspect the
named item and required evidence directly. A successful preview can still
say `eligible: false`. Read `target`, `category`, `keeper`, `members`, `reason`,
`consequence`, `eligible` and `unknown` before deciding. A missing `confirmation` blocks
execution. Eligibility means Drift can perform the action under its policy.
Only you can decide whether you still need the data.

On a terminal, replace `--json` with `--apply` to review and type a challenge.
For agents, first show the user the exact target, keeper if any, action
and consequences. Obtain explicit approval. Only then pass the exact
`confirmation` from that preview as one argument for the same request.
For example, with `approved_phrase` set to the reviewed value, the following
command **permanently deletes** the approved file if all checks still pass.

```bash
drift clean Downloads/notes.txt --kind personal --root "$HOME" --apply --json --confirm "$approved_phrase"
```

The phrase binds one reviewed plan and expires after five minutes. It
guards against a changed plan. Anyone able to run Drift can request a
phrase, so the caller must enforce user consent. Never pipe previews into
deletion. Drift rebuilds the plan, checks live evidence under lock and
records intent before acting. A refusal requires a fresh review.

Check the exit status and JSON together. `accepted` reports acceptance of
the batch, `done` counts completed items and `outcomes` lists individual
results. `failed` says that a lock, the settings or the receipts stopped the
run, and `reason` names the file and the cause. `saved` is false when the
receipts do not have these results, so trust `outcomes` and not
`drift receipts` for that run. A failed run always exits 1, also when
everything is already gone. Failures before review can write only
a diagnostic to stderr. After interruption inspect `drift receipts --json`
before doing anything else.

See the [Drift skill](skills/drift/SKILL.md) for an agent workflow.
To install it from a stable checkout with Drift on PATH, run the following
from the repository root.

```bash
mkdir -p "$HOME/.codex/skills"
dest="$HOME/.codex/skills/drift"
if [ ! -e "$dest" ] && [ ! -L "$dest" ]; then
  ln -s "$PWD/skills/drift" "$dest"
fi
```

### What each action covers

| Kind | Supported scope and cost |
| --- | --- |
| `installer` | Downloads or Desktop. A local ZIP with checked installer entries, a flat XAR package with distribution or package and payload metadata, or a single-segment UDIF v4 DMG with a block map. DMG requires a successful empty attachment list from `hdiutil info`. Even an unrelated attachment blocks it. No mounting or execution. A valid container may hold other files. Inspect them first. ISO, XIP, MPKG, package directories and ambiguous formats stay review-only. |
| `junk` | Individual VLC `.cache` files directly under `~/Library/Caches/org.videolan.vlc` and `~/Library/Logs/VLC/*.log` after 30 days. Also Chrome Default network cache entries named `f_*` under `Cache/Cache_Data`. The rules of the matching Clean job, its exclusions and protections apply. Quit the app first. Offline data and diagnostics may be lost. |
| `cache` | One location listed by `drift clean --json`. The same job rules, protections, exclusions and live checks apply. |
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

### Receipts and interruptions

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
Inspect both paths in Receipts. Drift never retries automatically.

If a receipt cannot be saved, for example because the disk is full, Drift stops
there and exits with 1. It still says what is gone and what did not start, and
that the receipts may show an earlier state. A sudden end while Drift saves can
leave one file such as `.activity.json.drift-new-1` beside the receipts. The next
save removes it if Drift can prove that it is its own. Otherwise it stays.

`drift receipts` shows up to 256 item records, dropping whole earlier
batches when space is needed. Deleted, download removed, skipped, failed,
partial, unknown and not attempted are distinct outcomes. After interruption the completed
count is a lower bound. Concurrent external writes and renames can still
race the last system calls. Volume availability before and after includes
all activity on that filesystem. Neither the difference nor selected
logical bytes measures space recovered by Drift.

## Extend discovery

Run `drift scan --detectors tools.json` to replace up to 128 rules for the
location. Later CLI and terminal scans reuse them. Supply a JSON file
containing `[]` to clear them. A protected match inside a grouped artifact
blocks the group at discovery and again during live review. Changing the detector
list invalidates an open confirmation.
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

Scans skip symlinks, stay on the selected device and support UTF-8 names.
A report with gaps returns 2. Read `skipped` and `complete` before using a
total. A cancelled interactive scan can return 130. Invalid arguments,
failed actions and unavailable locations return 1. Partial actions can
return 2. A live walk can span concurrent changes. Stop writers before review.

Drift stores locations, protections and explicitly supplied detectors under
`~/.config/drift`. Cleanup records and locks use `DRIFT_STATE_DIR` or
`$XDG_STATE_HOME/drift` (default `~/.local/state/drift`). Keep that directory
private. Receipts can contain paths. Discovery excludes its state and Trash.
Ordinary scans do not save a file inventory.

## Build and install locally

Build with Blood 0.0.22 and the macOS Command Line Tools on Apple silicon.
Selecting Apple Clang keeps the linker and SDK together.

```bash
export BLOOD_CC=/usr/bin/clang
blood pkg fetch
blood build --release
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

Read [Verification](VERIFICATION.md) for the required checks and their limits.
[Benchmarks](BENCHMARK.md) describes the hardware, fixtures and results.
