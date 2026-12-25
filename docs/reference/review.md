# Review and remove items

## Review one item at a time

Run `drift review`. The first pass reads the chosen location and groups
results by type. Use the arrows and **Enter** to open a group. Personal files
have a separate tab because they may be your only copy. Check your backups
before proceeding.

- **Tab** changes groups. The focused row shows its path and the reason
  for its status. **p** checks a row and opens details without marking it.
  **Esc** returns to the summary with marks intact.
- Drift checks up to six candidates per group initially. **Space** toggles
  a **Ready** row. On **Check**, Space runs the same live check and marks
  the item only if eligible. **Blocked** rows cannot be selected. If the
  item changed since discovery, reopen the review to start again.
- **Enter** with marks in a list or **v** opens your selection. Go back to
  keep choosing, deselect individual items or clear everything. **l** switches
  saved locations when available. A cancelled or failed switch retains the
  previous list and selection. **q** offers to keep or discard pending marks.
  During scanning, **q** cancels between filesystem calls or individual
  checks.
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
Each operation on each volume needs a separate typed challenge. **DELETE**
permanently removes local items. There is no undo. **REMOVE DOWNLOAD** asks
iCloud to evict a local copy while retaining the cloud original. Return
cancels the current group and all remaining groups. Completed actions stand. A
confirmation expires with its review.

## Review and act from the CLI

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

See the [Drift skill](../../skills/drift/SKILL.md) for an agent workflow.
To install it from a stable checkout with Drift on PATH, run the following
from the repository root.

```bash
mkdir -p "$HOME/.codex/skills"
dest="$HOME/.codex/skills/drift"
if [ ! -e "$dest" ] && [ ! -L "$dest" ]; then
  ln -s "$PWD/skills/drift" "$dest"
fi
```

## What each action covers

These are the values of `drift clean PATH --kind`. Any other value is refused
with the list of valid ones and exit 1, before Drift looks at the path.

| Kind | Supported scope and cost |
| --- | --- |
| `installer` | Downloads or Desktop. A local ZIP with checked installer entries, a flat XAR package with distribution or package and payload metadata, or a single-segment UDIF v4 DMG with a block map. DMG requires a successful empty attachment list from `hdiutil info`. Even an unrelated attachment blocks it. No mounting or execution. A valid container may hold other files. Inspect them first. ISO, XIP, MPKG, package directories and ambiguous formats stay review-only. |
| `junk` | Individual VLC `.cache` files directly under `~/Library/Caches/org.videolan.vlc` and `~/Library/Logs/VLC/*.log` after 30 days. Also Chrome Default network cache entries named `f_*` under `Cache/Cache_Data`. The rules of the matching Clean job, its exclusions and protections apply. Quit the app first. Offline data and diagnostics may be lost. |
| `cache` | One location listed by `drift clean --json`. The same job rules, protections, exclusions and live checks apply. |
| `project` (default) | Exact eligible artifact from the current inventory. Rebuilds can require a network. See [Project safeguards](projects.md#project-safeguards). |
| `personal` | One recognized document, photo, audio or video file in Downloads, or at least 100 MiB in Documents, Desktop, Movies or Pictures. Check the backup yourself. |
| `duplicate` | Choose a separate keeper in the supported personal folders. Both copies must be independent with matching full bytes and acceptable metadata. Links, uncertain sharing, resource forks, ACLs and most extended attributes block removal. The keeper must stay outside all selected paths. |
| `app` | A simple, idle user bundle directly in a flat `~/Applications` with matching executable and bundle metadata. Choose Home as root. System apps, complex components, uncertain registration, shared ownership, receipts and recognized management signals require vendor guidance. |
| `app-data` | Separately select the exact exclusive `~/Library/Caches/<bundle-id>` while the owner is installed. Requires a cache signature and only supported flat cache files. Documents, support directories and preferences stay untouched. |
| `cloud` | A current, uploaded regular file under the standard iCloud Drive root. Requires provider, account, network and sync evidence. Missing or conflicting evidence keeps the file review-only. Check sync and use Finder’s Remove Download when available. Provider failures never fall back to deletion. |

## Receipts and interruptions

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
