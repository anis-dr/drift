# Drift

Drift 3.3.0 is a native macOS CLI and terminal browser for finding what takes
space and reviewing what you can remove. Run `drift` for current free space,
locations and a menu. Opening the menu leaves your files alone. Each scan
measures the chosen location on demand.

## Find the biggest items

```bash
drift
drift status --json
drift usage .
drift scan --root "$HOME/Projects" --json
drift files --kind video --min-mib 100 --older 90
drift clean
```

- **Scan** groups storage by project and source. Open a row with **Enter**.
  During the scan, rows are provisional and read-only. After it finishes,
  press **p** on a complete scan to check a finding. A preview explains
  blockers and consequences.
- **Explore** ranks files and folders. Open a finished folder with **Enter**
  while the rest of the scan runs. **Backspace** goes up, **/** filters and
  **t** shows a treemap. Press **a** in either view to switch between allocated
  blocks and logical file lengths.
- **Clean Up** lets you select specific items. Nothing starts selected.
  Local deletion is permanent. Removing a local iCloud download is a separate
  operation. Neither measurement tells you how much space you will recover.

Run `drift settings --add DIR` to save a location.
The first saved location replaces the Home default. Remove a location with
`drift settings --remove DIR`. Up to 32 canonical directories can be saved.
A parent covers nested locations on its device. A mounted volume underneath
it needs a separate selection. Re-add a replaced directory after checking
its identity. The overview keeps available locations usable when a drive
is offline. An all-location CLI scan refuses unavailable selections and
names the affected path. Override saved locations with `--root DIR` or
`DRIFT_ROOT`. With multiple locations, choose one explicitly for purge
and single-path review. Guided Clean Up can switch among available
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
for review. Unknown sharing and clones cannot serve as keepers. Use Clean Up for a separate live check and keeper selection.

**Applications** associates storage by bundle ID and name. Shared owners,
system locations, incomplete coverage and uncertain matches limit plans.
Associated totals can overlap. Review excluded folders in the owning app.
Drift cannot certify that a folder is unused, scan for
malware or tune the system.

## See what takes space now

`drift usage [PATH]` measures the folder you choose. It ranks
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
folder changed or the observations disagree, start a new scan.
This is a scan over time. Displayed rows and marks do not track later writes.

Explore and single-root Storage use up to eight workers, limited by the
Blood task pool. A large branch can use workers that finish elsewhere.
Drift lowers concurrency under load and stops adding file readers when
batches slow down. Set `DRIFT_WORKERS` to 1–8 for a fixed limit.
`DRIFT_USAGE_WORKERS` still works when the new variable is unset.
Use `DRIFT_METADATA=stat` to compare per-entry metadata reads with the
default macOS bulk reader. Unsupported results fall back to per-entry reads.

### How shared files count

Each Explore listing charges verified full APFS clones once, even across folders.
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
Cleanup previews report logical bytes.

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
Explore additionally accounts for verified full clones.

Discovery recognizes project dependencies, Python and Conda environments,
compiler and package caches, Xcode data, simulators, Docker storage, models,
backups and downloads. It lists individual files from 100 MiB, logs from
10 MiB, and directories with at least 100 MiB of unexplained files. Grouped
stores can absorb files. Nested findings consume their bytes first, so the
parent shows only the remainder. Small unlisted files still count in the total.
Add `--docker` to request separate read-only Docker Desktop usage and exited
container counts through the local socket. These figures can overlap VM files.

Three matching sets of Python package names and versions can flag repeated
environments. Equal names and lengths can flag possible duplicates. Check
the actual contents before deciding. Modification dates cannot establish last
use or whether a project has been abandoned.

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
with its review.

### Review and act from the CLI

Use a single explicit root and an exact relative path. The following
commands only inspect files. Comparing duplicates reads their contents.

```bash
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
`consequence` and `eligible` before deciding. A missing `confirmation` blocks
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
results. Inspect `reason` on refusal. Failures before review can write only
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

Build with Blood 0.0.19 and the macOS Command Line Tools on Apple silicon.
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
