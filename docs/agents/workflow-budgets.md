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
| `mise run integration --here` | under 3 min | the whole run, without its wait |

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
| cold | A new clone after `mise run setup`. Blood has compiled and passed nothing. It has no `origin/main` to compare with, so `test` has to run everything. macOS may have files in its cache |
| no change | The same command just passed, and `origin/main` is the measured commit |
| ordinary edit | A function of the Analyze ranking is rewritten. `test` then picks 38 of 199 proofs and native tests |
| shared edit | A function of the cleanup decisions is rewritten too. `test` then picks 82 of 199 |
| broken edit | Any reply counts as consent. For `check`, an unknown name instead |
| still broken | The same again, so an earlier failure cannot turn into a pass |

The first two edits keep the behavior, so everything has to pass. A broken edit has to
fail for its own reason: `check` has to reject the unknown name, and in `test` and
push the proof of cleanup consent itself has to fail with the expected
counterexample. Its name in the output is not enough, because a failed push prints
the report of every test, also of those that passed. The push case runs `git push` through
the real hook, to an empty repository beside the clone. It is right only when
the proof of commits on real files ran uncached, the passing commit arrived and
the broken one did not.

The commands get the environment of your shell without its Git, Drift and Blood test
switches, and without the Git settings of you and of the Mac. A test that fails only
here may depend on one of them. Pin it in the test.

If a wrong outcome ends the benchmark with status 1, look at that first, because
its time means nothing and has no result against the budget. If an edit no longer fits the source, choose another one in
[cases.blood](../../tools/budgets/src/cases.blood) that leaves the text of every
[mutant](../../VERIFICATION.md#broken-decisions) alone, or the push check stops
there. Then measure both sides of a comparison again.

### What an integration run covers

The benchmark runs `mise run integration --here` in the new clone. That tests the
files of the clone: the checks before the lock, the proofs and native tests that need a
Mac, the release build, the scanner matrix and all critical cases. It leaves out what
the command does without `--here`: getting
`main` from GitHub, unpacking a clean copy of it and showing the result on GitHub. The
clone and its setup are not part of the time either. There is one case, cold.

## Read the result

- **Time** is wall time of the command alone, without its wait. With `--trials` it is
  the median.
- **Trials** is how many trials that median comes from. `2 of 3` means that one trial
  stopped before this case or has no known time.
- **Tests run** and **Reused** count proofs and native tests. A faster command
  that runs fewer of them shows it here. If the trials differ, it lists the count of
  each in order, such as `114, 9, 114`. `not reported` means that
  the command gave no count, as with `check`, a failed push and an integration run. A
  `0` is a real zero.
- **Waited before** is the time in the queue for this Mac. The benchmark takes
  the [lock of the program tests](../../VERIFICATION.md#before-a-merge) once for
  all cases of a command. An integration run takes it itself, so its
  output has to say when it waits (`Waiting for another run of the program tests`)
  and for how long (`waited: 41 s`). That wait counts for neither the time limit of
  30 minutes nor the other work. A commit that says only the first has an
  `unknown` time and other work if it had to wait, and no result against its budget.
- **Other work** is how many cores everything else used meanwhile. Above one
  core, a time over its budget says `busy Mac: repeat`. A time within its budget
  stands, because other work only makes a command slower. For a command of less
  than a second the figure is rough.

Take the lock for anything heavy while others work on this Mac, or their figures
are wrong. Compare two commits only with runs of the same day and similar other
work.

## Current results

`main` on 25 December 2026, macOS 27.0.1, Blood 0.0.22. Test, push and integration are of
0b91c47. The `check` rows are older, of 2666ddf. Every outcome was right. `check` and
`test` are medians of three trials, push and integration are one trial.

The Mac was in use, so every miss of 0b91c47 came with the advice to repeat it. A quiet Mac
may be faster. The rows of the two commits come from separate runs, and so do those of
earlier versions of this table, so they show no speedup.

| Command | Case | Time | Target | Result | Tests run | Reused | Other work |
| --- | --- | ---: | ---: | --- | ---: | ---: | ---: |
| check | cold | 2.9 s | 2 s | 0.9 s over | | | 2 to 3 cores |
| check | no change | 0.1 s | 2 s | met | | | 2 to 3 cores |
| check | ordinary edit | 0.1 s | 2 s | met | | | 2 to 3 cores |
| check | shared edit | 0.1 s | 2 s | met | | | 2 to 3 cores |
| test | cold | 62.4 s | 45 s | 17.4 s over | 199 | 0 | 4.4 cores |
| test | no change | 1.0 s | none | | 0 | 2 | 4.5 cores |
| test | ordinary edit | 15.6 s | 15 s | 0.6 s over | 35 | 3 | 3.8 cores |
| test | shared edit | 54.2 s | none | | 79 | 3 | 2.8 cores |
| push | cold | 66.9 s | 30 s | 36.9 s over | 198 | 0 | 2.6 cores |
| push | no change | 53.9 s | 30 s | 23.9 s over | 143 | 55 | 3.2 cores |
| push | ordinary edit | 55.6 s | 30 s | 25.6 s over | 143 | 55 | 3.3 cores |
| push | shared edit | 53.7 s | 30 s | 23.7 s over | 143 | 55 | 2.8 cores |
| integration | cold | 251.0 s | 180 s | 71.0 s over | | | 2.8 cores |

No time includes the wait for the lock. Push waited 20 s, the trials of `test` 341, 108 and
18 s, and integration 728 s.

The three trials of `test` after an ordinary edit took 15.2 to 17.1 s, so all of them missed
this budget. The slowest had the most other work, 5.2 cores.

Of a push, the proofs and native tests took 51 to 57 s and the build 1 to 7 s. Of the
integration run, 141 live cases beside the scanner matrix took 149 s. The proofs
and native tests that need a Mac took 89 s, with 83 simulated cases beside them. The two
builds took 13 s.

Measure a command again when a change to it is merged, and replace its rows.
