# Cleanup decisions

Mandatory rules for any change to what Drift may remove, keep, exclude or
report as done. [Verification](../../VERIFICATION.md#cache-cleanup-and-maintenance)
describes the models and tests behind them.

## One decision per rule

Keep one decision for each cleanup rule and call it everywhere. Never add a
second check beside them.

| Decision | Use it for |
| --- | --- |
| `cache_refusal` | Caches and system files |
| `meets` | Any comparison of a target with a location that must stay |
| `excluded_by_user` | Saved exclusions |
| `review_current` | Expiry |
| `still_idle` | The check right before a removal |
| `outcome_code` | The exit status |

Never compare two paths as text to decide that something may go. Build both
with `place_of`, and treat an unknown answer as a refusal.

## Saved exclusions

Saved exclusions have one format: `job:ID`, `task:ID` or `path:LOCATION`, with
IDs of the current catalog. `read_preferences` checks it for every command.

The project owner wants no backward compatibility here. When a job is renamed
or removed, its old ID becomes invalid. Do not add an alias, a migration, a
list of retired jobs or a default for unknown entries. Anything invalid stops
the command with an error that names it, before any action and again under the
lock. Never skip such a rule and never rewrite the user's file.

## Caches and logs of unknown apps

Clean takes caches and logs of apps that it does not know by default. The
project owner chose this over a list of named apps only. It works by exclusion
and has four jobs in `other_jobs`, whose shapes `other_pattern` fixes:

- whole folders in `~/Library/Caches` and `~/Library/Logs`
- web engine caches and finished crash reports in
  `~/Library/Application Support`

A job that takes part of an app's folder needs a `scope`, and the preview may
promise nothing else. Never widen these jobs to a whole support folder,
containers, temporary folders or the home folder.

A named job always wins and reserves the app's folder. Its owners, age and
exclusion also hold for the app's other caches (`related_jobs`). Do not skip an
app because no rule names it. When a folder can hold more than a cache, add it
to `kept_apps`, or its file names to `unknown_app_name`, with a test. The
preview must name every such app before the question.

## Named jobs and installed tools

Add a named job only as an exact place with its owner programs, never with a
pattern for all apps. A folder where a tool installs programs and runs them
belongs in `installed_places`, not in the catalog.

## Optimize

Optimize only reports on databases, window states, routes, periodic scripts
and download history.
