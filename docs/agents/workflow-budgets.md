# Workflow budgets

How long the daily commands may take on the maintainer's Mac, an Apple M1 Max
with 10 cores. These are goals for local work. No merge, push or release waits
for them, and releases have no time goal.

| Command | Budget | Applies to |
| --- | ---: | --- |
| `mise run check` | under 2 s | every case |
| `mise run test` | under 45 s | cold |
| `mise run test` | under 15 s | after an ordinary edit |
| Pre-push check | under 30 s | every case |
| `mise run integration` | under 3 min | the whole run |

Nobody set a goal for `mise run test` without a change or after a shared edit.
The benchmark reports those times without judging them.

## Measure

```bash
mise run budgets                      # check, test and push of HEAD
mise run budgets test --commit main   # one command, another commit
mise run budgets --trials 3           # medians of new clones
mise run budgets integration          # the whole integration run
```

It measures a commit, never the files beside it. `--save DIR` keeps every
figure and the output of each command in an absolute folder.

The [benchmark](../../tools/budgets/src/main.blood) is a Blood package of its own,
so building it changes nothing that it measures. Drift's checks and tests leave it
out. After a change to it, run `blood check && blood test` in `tools/budgets`.

| Case | State before the command |
| --- | --- |
| cold | A new clone after `mise run setup`. Blood has compiled and passed nothing. macOS may have files in its cache |
| no change | The same command just passed |
| ordinary edit | A function of the Analyze ranking is rewritten. 9 of 166 proofs and native tests reach its file |
| shared edit | A function of the cleanup decisions is rewritten too. 44 of 166 reach its file |
| broken edit | Any reply counts as consent. For `check`, an unknown name instead |
| still broken | The same again, so an earlier failure cannot turn into a pass |

The first two edits keep the behavior, so everything has to pass. A broken edit has to
fail and name the test that noticed it. The push case runs `git push` through
the real hook, to an empty repository beside the clone. It is right only when
the proof of commits on real files ran uncached, the passing commit arrived and
the broken one did not.

If a wrong outcome ends the benchmark with status 1, look at that first, because
its time means nothing. If an edit no longer fits the source, choose another one in
[cases.blood](../../tools/budgets/src/cases.blood) that leaves the text of every
[mutant](../../VERIFICATION.md#broken-decisions) alone, or the push check stops
there. Then measure both sides of a comparison again.

## Read the result

- **Time** is wall time of the command alone.
- **Waited before** is the time in the queue for this Mac. The benchmark takes
  the [lock of the program tests](../../VERIFICATION.md#before-a-merge) once for
  all cases of a command. An integration run takes it itself and has to say how
  long it waited, or its time is refused.
- **Other work** is how many cores everything else used meanwhile. Above one
  core, a time over its budget says `busy Mac: repeat`. A time within its budget
  stands, because other work only makes a command slower.

Take the lock for anything heavy while others work on this Mac, or their figures
are wrong. Compare two commits only with runs of the same day and similar other
work.

## Current results

RESULTS
