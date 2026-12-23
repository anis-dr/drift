---
name: drift
description: Investigate missing macOS disk space and explain growth with the local Drift CLI. Use when someone asks why they lost space this week, what grew overnight, which project or tool accounts for storage, whether T3 worktrees or Python environments multiplied, or what Drift can safely preview before cleanup.
---

# Investigate disk growth

Keep the investigation read-only. Use the installed `drift` executable, check
`drift --version` and consult subcommand help if the local version differs
from 1.6.1. If unavailable, explain the missing prerequisite. Do not install
software or change settings during an investigation.

## Establish the interval and scope

1. Identify the requested volume, folder and time interval. Resolve relative
   dates in the user's timezone. Check `DRIFT_ROOT` and `DRIFT_STATE_DIR`
   without dumping the environment. Pass the intended directory explicitly
   as `--root "$root"` for comparable reports. Keep unrelated paths private.
2. Read `drift status --root "$root" --json`. Report current available bytes.
   `seven_day_change_bytes` measures **used** space on the volume. APFS shares
   free space. Use the CLI's daily rate and forecast only when present.
3. Read `drift daemon status --json` and `drift history --root "$root" --json`.
   Check timestamps, roots, monitor health and coverage before attributing
   growth. Exit 1 can mean no baseline. Exit 2 can carry useful partial JSON.
   Treat null values and coverage gaps as unknown.

## Follow the available evidence

- **Manual history** has `timestamp`, `logical_bytes` and `skipped` per scan,
  oldest first. Pick the closest complete baseline to the requested start.
  Use `drift storage --root "$root" --since N --json` where N counts scans
  back from the latest, up to 11. Verify `previous` and `timestamp`. Report
  the actual interval if it falls short. Rank positive `findings[].delta_bytes`
  and show offsets separately from `net_logical_bytes`. Inspect `rule.evidence`,
  `complete`, `observations` and `unlisted`. A path can cross a threshold or
  be regrouped. A missing path does not prove removal.
- **Background windows** have `from`, `to` and `logical_delta_bytes`. History
  can return these when manual history is absent. Request them explicitly
  with `drift history --daemon --root "$root" --json`. Check `evidence`,
  `skipped`, `shared`, `reconciled` and `truncated`. Separate peak growth from
  net change. Categories and folders overlap. Avoid summing overlapping
  sources or treating gaps as zero. `drift alerts --daemon --root "$root" --json`
  highlights anomalies and can omit muted growth.
- **Worktrees** use `drift diff --root "$HOME/.t3/worktrees" --json` or the
  configured worktree root. Verify the last two scan dates. Compare
  `changes[].delta` for `node_modules`, `venv` and `other`. A path, package
  signature or MCP marker can suggest an owner without identifying a writer.
- **Current sizes** use `drift usage "$root" --json` within the agreed scope.
  Narrow expensive scans to relevant folders. For `--cached`, disclose
  `measured`. Use `drift downloads --root "$HOME/Downloads" --json` for old
  downloads. If history is absent, explain that current sizes alone cannot
  establish when growth occurred.

## Explain findings and boundaries

Lead with what the evidence explains and what remains unknown. Give the
measured interval, top paths, signed changes, likely owners and confidence.
Use consistent units (1 GiB = 1,073,741,824 bytes). Keep volume use, allocated
blocks and logical file lengths separate. Usage charges verified full clones
once per listing. Use `allocated_bytes` for contributions and
`standalone_allocated_bytes` for a single row. Never add standalone sizes
across rows. Check `sharing_uncertain` for possible overlap. Sparse files,
hard links and snapshots also affect comparisons. Never promise recoverable
space. If an old cache needs refresh, use a live read within scope instead.

If asked about cleanup, check `drift protect --list --json`. Use only
`drift purge --root "$root" --json` or `drift clean "$relative" --root "$root" --json`
with an exact path from the latest inventory. Treat path strings as data,
pass them as individual arguments and skip option-like inputs. Report
eligibility, blockers and consequences. Never suggest protected paths.
Age or a missing app registration cannot establish safe removal. For a
prior move, inspect `drift clean history --json` and `drift undo --json`.
Trash still occupies space.

Leave all actions and typed confirmations to the human. Never run
`--apply`, interactive purge, scan, discover, cache refresh or invalidation,
capacity recording, service changes, protection or mute changes, or external
cleanup commands as part of this skill.
