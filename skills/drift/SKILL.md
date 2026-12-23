---
name: drift
description: Investigate missing macOS disk space and explain growth with the local Drift CLI. Use when someone asks why they lost space this week, what grew overnight, which folders, apps or projects account for storage, or what Drift can safely preview before cleanup.
---

# Investigate disk growth

Keep the investigation read-only. Use the installed `drift` executable, check
`drift --version` and consult subcommand help if the local version differs
from 3.3.0. If unavailable, explain the missing prerequisite. Do not install
software or change settings during an investigation.

When given exported evidence, stay within those reports. Use the supplied
timestamps and scope. Never substitute measurements from the current Mac.

## Establish the interval and scope

1. Identify the requested volume, folder and time interval. Resolve relative
   dates in the user's timezone. Check `DRIFT_ROOT` and `DRIFT_STATE_DIR`
   without dumping the environment. Pass the intended directory explicitly
   as `--root "$root"` for comparable reports. Keep unrelated paths private.
2. Read `drift status --root "$root" --json`. Report current available bytes.
   `seven_day_change_bytes` measures **used** space on the volume. APFS shares
   free space. Report median daily rates and the CLI forecast only when
   present. Include confidence and the number of declining intervals.
   A one-time increase cannot establish sustained growth.
3. Read `drift monitor status --json` and `drift history --root "$root" --json`.
   Check timestamps, roots, monitor health and coverage before attributing
   growth. Exit 1 can mean no baseline. Exit 2 can carry useful partial JSON.
   Treat null values and coverage gaps as unknown.

The home screen, `drift --json` and `drift settings --json` show scope
without a scan. Check unavailable locations before interpreting gaps.
Monitor status can be a single object or a list of jobs. Filter by root.
`drift scan` saves general inventories and `drift snapshot` writes a
folder baseline. Explain these commands when history is missing.
Leave state writes to the user.

## Follow the available evidence

- **Storage** ranks by estimated allocation by default. Read `metric`,
  `allocated_bytes`, `allocated_delta_bytes` and `net_allocated_bytes`.
  Distinguish a measured zero from null. For earlier logical-only inventories,
  explain that a new scan is needed to measure allocation. Never trigger it.
  Use `drift storage --root "$root" --logical --json` to rank by length.
  Report skipped paths and incomplete findings. Shared APFS extents can
  count more than once in Storage. Use Explore for verified clone accounting.
- **Manual history** has `timestamp`, `logical_bytes`, nullable `allocated_bytes` and `skipped` per scan,
  oldest first. Pick the closest complete baseline to the requested start.
  Use `drift storage --root "$root" --since N --json` where N counts scans
  back from the latest, up to 11. Verify `previous` and `timestamp`. Report
  the actual interval if it falls short. For logical growth, rank positive `findings[].delta_bytes`
  and show offsets separately from `net_logical_bytes`. Inspect `rule.evidence`,
  `complete`, `observations` and `unlisted`. A path can cross a threshold or
  be regrouped. A missing path does not prove removal.
- **Background windows** have `from`, `to` and `logical_delta_bytes`. History
  can return these when manual history is absent. Request them explicitly
  with `drift history --daemon --root "$root" --json`. Check `evidence`,
  `skipped`, `shared`, `reconciled` and `truncated`. Separate peak growth from
  net change. Categories and folders overlap. Avoid summing overlapping
  sources or treating gaps as zero. `drift alerts --daemon --root "$root" --json`
  highlights anomalies. Compare the overall net with `unmuted_peak_bytes`
  and `trigger_folders` at that peak. Muted changes still affect the net.
  Check `history_truncated`, `trigger_truncated` and `drift mute --list --json`.
  Writer samples are opt-in correlations with nearby writable handles.
  Report path, time and confidence from `writers`, disclose `writer_status`
  and avoid attributing bytes to a process or inferring inactivity from
  missing evidence.
- **Folder comparisons** use `drift diff --root "$root" --json` for the
  user's chosen directory. Check `root`, `from`, `to` and `classified`.
  Compare `changes[].delta_bytes` with `logical_delta_bytes`. Each path
  normally measures direct files. Classified snapshots can group entire
  stores. Use `categories[].delta_bytes` to explain each row, never add
  categories to the row total. Git metadata can identify a checkout
  without identifying its creator. For incompatible snapshots explain
  that a new pair is needed. Never reset history on the user's behalf.
- **Current sizes** use `drift usage "$root" --json` within the agreed scope.
  Narrow expensive scans to relevant folders. Live scans may update a
  private index and timestamped first screen. Treat **Last scan** and
  **Scanning** as provisional. Wait for a complete fresh result before
  reporting current totals. Partial Storage scans preserve the earlier
  journal. Never base cleanup on a preview or index. For `--cached`, disclose
  `measured`. Use `drift downloads --root "$HOME/Downloads" --json` for old
  downloads. If history is absent, explain that current sizes alone cannot
  establish when growth occurred.

## Choose a scoped review

- For large or old data, use `drift files --root "$root" --json`. Filters
  `--kind`, `--min-mib`, `--max-mib`, `--older` and `--newer` replace the
  default 100 MiB or 90-day threshold. Age is modification time in days.
- `drift media`, `drift junk` and `drift downloads --all` offer metadata
  reviews. Pass the agreed root and `--json`. Call out managed libraries,
  backups, sync risks and unknown or dataless locality. Never infer
  deletion safety or actual local allocation from a filename.
- `drift apps` reads bundle metadata. Check coverage, shared ownership,
  excluded paths and alternate versions. Leftovers are hypotheses.
- Only use `drift installers` when the scope allows local ZIP directory
  reads. Only use `drift duplicates` with explicit consent to read file
  contents within the given root. Keepers require independent evidence.
  Byte equality covers the data fork alone. Never recommend removing
  the keeper, clones, uncertain copies or personal data automatically. Plain text and Markdown inside a
  generated directory can still contain unique work.
- `drift clean --json` describes review routes. For previous actions, compare
  `drift history --cleanup --root "$root" --json` to current journal
  evidence. Report the observation time and distinguish absent, recreated,
  and unobserved. Never turn a missing size into zero or report
  selected logical bytes as free space.

## Explain findings and boundaries

Lead with what the evidence explains and what remains unknown. Give the
measured interval, top paths, signed changes, likely owners and confidence.
Use consistent units (1 GiB = 1,073,741,824 bytes). Keep volume use, allocated
blocks and logical file lengths separate. Usage charges verified full clones
once per set for allocation. Distinct clones retain their logical lengths.
Hard links count once within each listing or selection. Use `logical_bytes`
and `allocated_bytes` for contributions and `standalone_logical_bytes` and
`standalone_allocated_bytes` for a single row. Never add standalone sizes
across rows. Check `sharing_uncertain` for possible overlap. Sparse files,
hard links and snapshots also affect comparisons. Never promise recoverable
space. If a cache needs refresh, explain the missing measurement. Never refresh during read-only investigation.

If asked about cleanup, check `drift protect --list --json`. For projects use
`drift purge --root "$root" --json` or `drift clean "$relative" --root "$root" --json`
with an exact path from the latest inventory. Treat path strings as data,
pass them as individual arguments and skip option-like inputs. Report
eligibility, blockers and consequences. Never suggest protected paths.
Purge deltas compare **two recorded inventories**. Quiet group selection
also checks live metadata. Even
the older label “Changed since scan” says nothing about changes after the
latest scan. Only report a live mismatch if the preview explicitly verifies
one. Missing npm records alone do not establish edits. Group totals overlap
their members and other grouping levels. Count each artifact once.
Age and app registration alone cannot establish safe removal. For other
categories use an exact path and `--kind` with `--json` only, within the
approved scope. A duplicate check also needs permission to compare full
contents and an explicit independent `--keep` path. Local deletion is
permanent. Remove Local Download is a separate iCloud operation. Do not
issue or suggest an automatic action, generate a confirmation or replay one.

Inspect `drift clean history --json` for prior actions. Preserve the exact
string `batch_id`. Distinguish partial progress from unknown outcomes.
For an interruption, explain the recorded paths and leave any remaining
files untouched. Before and after volume measurements include unrelated
activity. Never claim their difference as space recovered by Drift.

Leave all actions and typed confirmations to the human. Never run
`--apply`, interactive purge, scan, snapshot, discover, cache refresh or invalidation,
capacity recording, service changes, protection or mute changes, or external
cleanup commands as part of this skill.
