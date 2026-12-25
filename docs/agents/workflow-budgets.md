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

`main` at 2666ddf on 25 December 2026, macOS 27.0.1, Blood 0.0.22. Every outcome
below was right. `check` and `test` are medians of three trials, push and integration
are one trial. The integration run is of b4d86ac, which adds only a fixed branch name to
a test of the screens and changes to the benchmark. Other work used 2 to 3 cores throughout, although nobody else held the
lock. The programs of a Mac in use take that much, so a quiet Mac may be somewhat faster.

| Command | Case | Time | Target | Result | Tests run | Reused |
| --- | --- | ---: | ---: | --- | ---: | ---: |
| check | cold | 2.9 s | 2 s | 0.9 s over | | |
| check | no change | 0.1 s | 2 s | met | | |
| check | ordinary edit | 0.1 s | 2 s | met | | |
| check | shared edit | 0.1 s | 2 s | met | | |
| test | cold | 74.5 s | 45 s | 29.5 s over | 199 | 0 |
| test | no change | 1.0 s | none | | 0 | 2 |
| test | ordinary edit | 14.4 s | 15 s | met, barely | 35 | 3 |
| test | shared edit | 68.9 s | none | | 79 | 3 |
| push | cold | 93.9 s | 30 s | 63.9 s over | 198 | 0 |
| push | no change | 79.6 s | 30 s | 49.6 s over | 143 | 55 |
| push | ordinary edit | 76.3 s | 30 s | 46.3 s over | 143 | 55 |
| push | shared edit | 78.3 s | 30 s | 48.3 s over | 143 | 55 |
| integration | cold | 267.8 s | 180 s | 87.8 s over | | |

The three trials of `test` after an ordinary edit took 14.3 to 14.5 s. An earlier single
run took 16.1 s, so a little more work in those tests breaks this budget.

Of a push, the proofs and native tests took 74 to 83 s and the build 1 to 7 s. Of the
integration run, 141 live cases beside the scanner matrix took 152 s. The proofs
and native tests that need a Mac took 104 s, with 83 simulated cases beside them. The two
builds took 12 s.

Measure a command again when a change to it is merged, and replace its rows.
