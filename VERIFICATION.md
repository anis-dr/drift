# Verifying Drift

What the release gate checks, what each check can show and where it stops.
The rules for a change are in [AGENTS.md](AGENTS.md) and
[Tests, mutants and fixtures](docs/agents/testing.md).

| To find | Read |
| --- | --- |
| Commands, the gate, the hook and CI | [Required checks](#required-checks), [current counts](#current-counts), [what runs when](#what-runs-when) |
| Which code, model and test covers a rule | [Coverage matrix](#coverage-matrix) |
| Decisions of one command | [Analyze rankings](#rankings-of-analyze), [Clean discovery](#clean-discovery-and-selection), [cache cleanup and maintenance](#cache-cleanup-and-maintenance), [focus during a scan](#analyze-focus-during-a-scan) |
| Comparison with an independent scanner | [Differential tests](#differential-tests) |
| Proofs, graph sizes and assumptions | [Exhaustive checks](#exhaustive-checks): [traversal](#traversal-and-attribution), [authority](#authority-and-expiry), [permanent actions](#permanent-actions-and-interrupted-work) |
| Tests with replaced answers, drawn input or faults | [Controlled effects](#controlled-effects), [generated cases](#generated-cases), [stopped and overlapping runs](#stopped-and-overlapping-runs), [hostile input](#hostile-input) |
| How Drift saves its own files | [How a file is saved](#how-a-file-is-saved) |
| Terminal output, CPU time and memory | [Whole screens](#whole-screens), [work and memory of a scan](#work-and-memory-of-a-scan) |
| Mutants and contracts | [Broken decisions](#broken-decisions), [runtime contracts](#runtime-contracts) |

Timed comparisons on large trees are in [Benchmarks](BENCHMARK.md).

## Required checks

Run from the package root as a non-root user on Apple silicon macOS with
APFS, Command Line Tools, Blood 0.0.24, Python 3 and tmux. Use a private
temporary directory outside personal files. All filesystem tests must use
disposable targets and isolated HOME and DRIFT_STATE_DIR.

```bash
export BLOOD_CC=/usr/bin/clang
blood check
blood lint src/ tests/native/ proofs/
BLOOD_NO_VERDICT_CACHE=1 blood test --engine native
BLOOD_NO_VERDICT_CACHE=1 blood test --engine native --release
python3 -m unittest discover -s tests -v
python3 tests/contracts.py
```

While you work, `blood check`, [`mise run test`](#tests-while-you-work) and the
Python file of the command that you change answer soonest. They are for you only.
No push, pull request or release relies on their answer.

Run only one suite of a login at a time: one fixture is a program nobody can
identify, which changes the process checks of every other test. Only
a gate runs cases side by side, because it knows which ones have to be
[alone](#cases-side-by-side).

The gates are one Blood program, the package [tools/gate](tools/gate/src/gates.blood).
Each `scripts/verify-*` but the one for mutants only [compiles and starts it](tools/gate/start).
After a change there, run `blood check && blood test` in `tools/gate`. Two
parts that a gate starts are in Python: a process that runs Python cases with
`unittest`, and one that ends a command beside them when the gate is gone. Both
are in [tests/pool.py](tests/pool.py), and
[schedule.blood](tools/gate/src/schedule.blood) decides which case runs when and
whether it passed.

[The release gate](scripts/verify-release), `scripts/verify-release`, is for
releases only. It runs four mandatory stages.

1. [verify-proofs](scripts/verify-proofs) checks the compiler version, fetches
   locked dependencies and runs every registered proof and native test with
   the native engine and `BLOOD_NO_VERDICT_CACHE=1`. It checks exact names,
   counts and individual completion records. Filtering, cached results,
   skips, exclusions, refusals, incomplete exploration and extra or missing names fail. Each test has 180
   seconds, because one works on thousands of real files. Reaching the limit
   fails. Pass `--timeout 180` to `blood test` on a slow or busy Mac.
2. Build the release executable and run the [independent scanner](tests/differential.py)
   with seed 3300. Check the input count, backends, commands, worker limits,
   actual coverage, partial cases and refusals. Missing APFS support fails
   this gate. A standalone run reports whether clones were supported.
3. Run the individually registered critical cases against the exported
   source and binary. Require every expected success exactly once, without
   skips or expected failures. These include real terminal sessions,
   native probes, action and refusal tests, [stopped and overlapping runs](#stopped-and-overlapping-runs),
   [hostile input](#hostile-input), [whole screens](#whole-screens), [work and
   memory budgets](#work-and-memory-of-a-scan), [gate regressions](tests/test_verification.py)
   and the [release steps](tests/test_release.py).
   Run the broader suites above for the additional OS and category fixtures.
4. [verify-mutations](scripts/verify-mutations) breaks one decision at a
   time and requires that the named test fails at the named place. See
   [Broken decisions](#broken-decisions).

The gate accepts no report file or filter. Register a new proof,
native test or test of a gate as one row in [registry.blood](tools/gate/src/registry.blood),
and a Python case in [cases.blood](tools/gate/src/cases.blood). Then update the [current counts](#current-counts), the
bounds below and the [tests of the gates](tools/gate/tests/gates_tests.blood) in the same change. Keep independent specifications
separate from production decisions. Extend both the model and concrete
fixtures when adding a new rule or changing a decision.

### Current counts

The number of registered checks is written only here. Other documents link to
this table. When you register or remove a check, change its number here in the
same commit. Every check of a push, a pull request and a release compares them.

| Registered | Count | Defined in |
| --- | ---: | --- |
| Named proofs | 59: 53 positive graphs and 6 required counterexamples | [registry](tools/gate/src/registry.blood) |
| Native tests | 230 | [registry](tools/gate/src/registry.blood) |
| Critical cases | 173 | [cases](tools/gate/src/cases.blood) |
| Tests of the gates | 39 | [registry](tools/gate/src/registry.blood) |
| Mutants | 98: 84 for proofs and native tests, 14 for the program | [mutants](tools/gate/src/mutants.blood) |

### What runs when

| When | Command | Work |
| --- | --- | --- |
| While you work | `mise run test` | The proofs and native tests that your changes affect. It [never counts as verification](#tests-while-you-work) |
| Before a push | [`scripts/verify-push`](scripts/verify-push) in the [pre-push hook](.githooks/pre-push), on a Mac | The tests of the gate itself, the release build, all native tests and all proofs but one. It never starts the program |
| Pull request, and `main` after a merge | [`scripts/verify-linux`](scripts/verify-linux) in [GitHub Actions](.github/workflows/proofs.yml), on Linux | The source with `blood check`, every proof and native test that needs no Mac, uncached, the list of registered names and the tests of the gate itself |
| After merges into `main` that change the program | [`scripts/verify-integration`](scripts/verify-integration), on a Mac | The proofs and native tests that need a Mac, uncached, a new build of `main`, the scanner matrix and all critical cases, with the screens and the scan budgets. Cases that are not about macOS get [simulated programs and time](#simulated-programs-and-time) |
| For a release only | [`scripts/verify-release`](scripts/verify-release), on a Mac | Everything above in full, uncached, with nothing simulated, and the mutants |

Every push runs `drift.exhaustive commits on real files obey consent access
expiry rules and identity`. It is the slowest proof and holds the removal itself
to every rule, so it stays in the push check even though it takes time. The push
check leaves out only `drift.exhaustive catalog changes never open a personal
place`, which runs on Linux for every pull request.

A new proof or native test has to pass on Linux too, or have a row
with `mac` in [registry.blood](tools/gate/src/registry.blood).
Those run after a merge instead, with `scripts/verify-proofs --mac`, beside the
simulated cases. So the two checks of `main` together run every proof and native test.

#### Tests while you work

`mise run test` checks the source and then runs the proofs and native tests that
reach a file which differs from the last known `origin/main`, committed or not.
[tests/affected.blood](tests/affected.blood) lists the files and Blood finds the
tests, with `blood test --all-reaching`.

| What differs from `main` | What runs |
| --- | --- |
| Blood files | Every test that reaches one of them, also through a constant, a layer or a contract |
| C or Objective-C, `package.blood`, `package.lock`, `mise.toml`, a page in `docs/reference`, a removed or renamed Blood file, or any file that is not known to be harmless | Every test, because Blood does not follow these |
| Other documents, Python tests, screens, scripts, workflows and the packages in `tools/` | None of them. Run the Python file yourself |
| Git cannot tell | Every test |

It remembers nothing between runs. A test that failed or was interrupted is
chosen again for as long as the change is there. Blood still answers from an
earlier pass where it [does so on its own](#reused-verdicts), and never saves a failure.

It relies on `main` being verified, and a deleted function no longer leads to the
tests that called it before. So it never stands in for the check of a push, a
pull request or a release, and none of them uses it. `mise run proofs` runs everything
afresh. Arguments go to `blood test`, for example `mise run test -k journal`.

#### Before a merge

A pull request is ready to merge when all of these are done:

- The `Required checks` job passed. GitHub requires only this one, and not that
  the branch is up to date.
- The tests of what it changes passed on a Mac: the Python file of each changed
  command, the [differential tests](#differential-tests) for a change to
  scanning, and `tests/test_performance.py` for a change to its speed or memory.
  A new or changed [mutant](#broken-decisions) was caught in a run of its own.
- The code was reviewed.

Name the tests that you ran in the pull request. No merge waits for integration
tests, the other mutants or the full gate.

Program tests see every process of the login, so only one run may go on at a
time. The integration tests and the full gate take a lock and wait for each
other, from any worktree. Pushes need no such lock. For test files, mutants and
benchmarks that you start by hand, take it yourself:

```bash
lockf -k "$TMPDIR/drift-program-tests.lock" python3 -m unittest discover -s tests -p test_clean.py
```

`scripts/verify-mutations` takes no lock itself, because the full gate holds it
when it starts the script. `mise run mutations` takes it first. The other
[tasks](README.md#tasks) run their command as it is.

#### Integration tests

```bash
scripts/verify-integration          # main as it is on GitHub now
scripts/verify-integration 1a2b3c4  # any other commit
scripts/verify-integration --here   # the files as they are, shown nowhere
```

Start them on the local Mac after a merge that changes the program. Hosted Macs
cost money, so no workflow starts them. One run covers every merge before it. When
several pull requests are about to merge, run once after the last one. The run
keeps the commit that it started with. If `main` moved on meanwhile, start another
run afterwards. Other work, pushes and merges do not wait for it.

They test a clean copy of the commit, never the files beside it, and reuse
nothing. GitHub shows the result as `Integration tests (Mac)` at the commit:
running, passed or failed, with the time. Without an answer from GitHub, the exit
status and the output still say it.

#### Cases side by side

The critical cases run in several processes under the one lock of the run
([schedule.blood](tools/gate/src/schedule.blood)), and the scanner matrix runs
beside the live ones. Live cases use four processes, after a merge as in the
release gate, since each Drift asks macOS and too many at once get no answer. One
more process waits for them and then runs the cases that are alone. Simulated ones use twenty. Each case
makes its own home and state folder, so they share no file. What they do share is
the list of processes that Drift looks at, and the Mac itself. For new cases that
means:

- A case that starts a program nobody can identify, or an interpreter that runs a
  script named like a tool Drift knows, gets the row
  `alone` in [cases.blood](tools/gate/src/cases.blood). So does a case that
  measures time or memory. Those run after all others and the matrix, one by one.
  The process that runs them can make their files earlier, see `PREPARED`.
- A long case that repeats one check for many inputs may pass them through
  `mine()` and get a number of parts in its row. Each part runs its share in another
  process. The case passes only if all parts saw the same number of inputs and
  ran each exactly once. Started by hand, it runs whole.
- Clean ignores a Return until its question has rested on the screen. With the
  release binary, cases that do not test this pause use `hurried()` from
  [edges.py](tests/edges.py), which makes the clock of the terminal run ten times as
  fast. The tests of the question itself, `test_choice.py`, `test_sweep.py` and the
  random answers in `test_fuzz.py`, keep the real clock there.

#### Simulated programs and time

Drift asks macOS about the open files of every program of the login. On a Mac with
660 of them that is most of its work in a small home, many Drifts at once keep each
other from an answer, and a program of another project can have the name of an app
in a test. So after a merge the cases fall into two groups:

| Group | Program | Cases |
| --- | --- | --- |
| Simulated | The same source with the layers below | The cases with `simulated` or `neighbor` in [cases.blood](tools/gate/src/cases.blood) |
| Live | The release binary | All others and the scanner matrix |

The first program has a `main` of its own in
[simulated.blood](tests/native/simulated.blood), which provides two layers in
place of the live ones:

- `NothingRuns` answers `ActivityInfo`. No other program runs and no file is open.
- `TestPauses` answers `TtySession` about the time between two keys. It passes
  only when the case says so. Clean normally waits two seconds before a Return may
  answer.

Everything else is the program as it ships: files, records, locks, signals, the
terminal, `lsof`, and the kernel's refusal to remove an open file. The program that
ships has no switch for this and contains none of it. Every build of a gate checks
each layer by itself: the program that ships doesn't read the clock of a test, and it
has all five calls that ask macOS about other programs. The second program reads that
clock and has none of the calls. The cases get the second program only from the run that names it, and nothing in
the environment can.

Give a new case the row `live`. Make it `simulated` only when
it needs no answer about other programs or their open files. The second program would
hide exactly what such a case is about, and other checks of Drift can still let it pass.
So a simulated case fails when it holds one of its files or folders open, however it
opened it, or when it works in one or has started another program, while Drift starts, gets a key or is waited for.
Only the open files of the test tools themselves don't count.

A case about macOS stays live. These are the guards for processes and open files,
APFS clones and allocation, bulk reading, the budgets of a scan, held and pasted
keys at their real times, and every file that is opened while Drift already runs.
The release gate runs every case with the release binary, so each case has to pass
both ways.

What the simulated group leaves out after a merge: how those cases behave beside
the real programs of this Mac, and how long Drift takes to look at them.

A process that has no more cases ends by itself, so that it removes what it kept
for all of them, such as compiled libraries. After an interrupted or killed run,
the running case stops at its current input, cleans up and ends within 15
seconds. The matrix is killed with every program that it started, and its files
are removed. All these processes hold the lock of the run until they end, so
the next run cannot meet them. Only one that crashes, is killed itself or needs
longer can leave files or programs behind.

The output names the time of each group, the time spent waiting for the lock, and
the time and the starts of Drift of each case.

#### When a run fails

`main` has the mistake then, so somebody has to take it on right away:

1. Find the failed case in the output and run it alone on the same commit. Then
   look for the merge that caused it.
2. Fix the cause in a new pull request, with a test that fails without the fix. If
   the fix takes long, propose to revert the merge.
3. After the fix is merged, run the integration tests on `main` again.

A case that passes when it is repeated still needs a cause. Independent work and
merges continue meanwhile.

#### What can reach main

- Until the integration tests ran, a program that builds and behaves wrongly in
  a way that the chosen tests do not show: a failed critical case, a screen, a
  scan budget or a difference between scanners. With a push that skipped the
  hook, also whatever the tests that need a Mac check.
- Until the next release, a mutant that no test catches any more.
- With a push that skipped the hook, also a program that does not build, until the
  integration tests ran.

#### Reused verdicts

Of the required checks, only the push check lets Blood answer from an earlier pass. Blood
does this for a test that has no effects and no fibers, and only while the
compiler, its settings, the time limit and all the code that the test reaches
are the same. It never saves a failure. About a quarter of the native tests
qualify, all of them short. Tests of files, processes or time and the exhaustive proofs always run.
The proof of commits on real files has the row `fresh` in
[registry.blood](tools/gate/src/registry.blood) too, so a push that got an earlier pass for
it is refused.

The push check gives both suites to one run of Blood, because a second one has to load
the package and build its tests again. It still requires every registered name exactly once
and reports each suite on its own. That report names no folder, so the push check and
the check on Linux first compare the `test "..."` lines of `proofs/`, `tests/native/` and
`tools/gate/tests/` with what is registered for each. Begin such a line at the first column, or the check
calls the test missing. The release gate and `--mac` run the suites one after the other.

Blood also needs the package at the same place and its files with the same
times. So the hook checks every commit in one folder, `drift-push` in the Git
folder of the clone. It replaces each file whose content differs and removes what
the commit does not have. What passed is in Blood's own cache. One changed file is
enough for Blood to run a test again when the test reaches it. Delete the folder to
start fresh. A second push waits for the first, also from another worktree.

#### The hook

`mise run setup`, or `scripts/setup` without mise, enables the hook in a new clone.
It changes nothing if `core.hooksPath` is already set, or if the hooks folder of
Git holds a hook or cannot be listed. If you already use hooks, chain this hook
from your existing pre-push handler with the same arguments and ref input.
To enable it by hand, inspect `git config --show-origin --get core.hooksPath` and
existing hooks first, then run once from the checkout:

```bash
git config --local core.hooksPath .githooks
```

This config applies to the clone and its linked worktrees. The hook checks a
Git archive of every distinct outgoing branch tip (`refs/heads/*`),
even if HEAD or local edits differ. It skips deletions and non-branch refs.
Two branches pointing at the same commit share one check within that push. A
commit from before the push check is refused, so merge a newer `main` into it
first. A missing tool, failed package fetch or failed step blocks that push. Git can bypass local hooks with
`--no-verify`, a different hooks path or a checkout without the hook.
Other clones need their own setup. Only outgoing tips are verified.
Neither runner can decide whether a human
modeled every relevant hazard. Review the model and adapter together.

### Cut a release

Releases are made on an Apple silicon Mac with [`scripts/release`](scripts/release).
It starts a small [Blood program](tools/release/src/main.blood), a package of its own
without dependencies. Blood compiles it at the first start, which takes a few seconds.
The version is in `package.blood`, in `VERSION` in
[cli.blood](src/commands/cli.blood) and in the [Drift skill](skills/drift/SKILL.md).
A test on every push and pull request compares them. Merge the pull request that
changes all three first, then run this in a clean checkout of `main`, here for
version 3.4.0:

```bash
export BLOOD_CC=/usr/bin/clang
scripts/release check v3.4.0
scripts/release build .scratchpad/v3.4.0
git tag v3.4.0
git push origin v3.4.0
scripts/release publish v3.4.0 .scratchpad/v3.4.0
```

- `check` changes nothing. It requires that the tag is `v` and the stable
  version of `package.blood`, that `VERSION` in `src/` and the Drift skill have
  the same one, that `main` on GitHub contains the commit and that the version is
  not published yet.
- `build` refuses files that are not committed, runs the whole gate once and
  packs the program that passed it. The folder then holds
  `drift-3.4.0-macos-arm64.tar.gz` and `SHA256SUMS`. A failed gate leaves
  nothing, and there is no tag yet that you would have to move.
- `publish` makes the release. It requires that the tag on
  GitHub is this commit and that the archive was built from it and holds the
  whole executable `drift` and nothing else. It creates a
  draft with generated notes, uploads both files, compares them with the
  digests that GitHub reports, publishes the draft and reads it back.

Run `publish` again after an error. It adds only what the draft lacks. It never
replaces an uploaded file and never changes a published release. When a draft
holds another file or a damaged upload, it stops. Look at that draft, delete it
and run `publish` again. You can write a draft for the tag with your own notes
before, and `publish` completes it.

Every step treats an answer that is missing or unclear, from Git, GitHub or the
gate, as a refusal. It then prints `No release:` with the reason and ends with status 1.

The program is signed ad hoc, not notarized. macOS stops a copy that a browser
downloaded, but not one from `gh` or `curl`.

#### Let GitHub make the release

[The release workflow](.github/workflows/release.yml) runs the same three steps
for a pushed tag, with the build on a hosted Mac. It is off. Until the repository variable
`HOSTED_RELEASES` is `on`, a tag shows a skipped run, starts no machine and
publishes nothing. To test it and turn it on:

1. Start a manual run with `gh workflow run release.yml --ref main`. It needs no
   variable. It runs the gate on a hosted Mac and never publishes.
2. Look at its files with `gh run download RUN --name release`.
3. Turn it on with `gh variable set HOSTED_RELEASES --body on`.
4. Push the tag of the next version, and do not run `publish` yourself.
5. Turn it off with `gh variable delete HOSTED_RELEASES`.

When only the publication failed, `gh run rerun RUN --failed` repeats it without
a Mac, from the files that passed. They are kept for 30 days. When the gate
failed, nothing was published. Delete the tag, merge the fix and tag again.

`python3 -m unittest discover -s tests -p test_release.py` runs the real launcher and
program in a disposable package, against a stand-in for GitHub. It needs no network
and stops a publication before and after each change. It reads the archive with
Python, `tar` and `shasum`, not with the code that packed it. After a change in
`tools/release`, run it and `blood check && blood lint src` in that folder. It cannot show that GitHub itself behaves like the stand-in.

## Coverage matrix

The invariants assume fixed input, identities, options, permissions and
clock. Timings, in-flight ordering and the exact time of display may vary.
The final answer includes the completeness status and ownership of bytes.

| Invariant | Production path | Finite specification | Concrete checks and limits |
| --- | --- | --- | --- |
| 1. Scheduling cannot change results | `scan_folder`, `publish`, `collect_usage`, `rank_inventory` | [Parallel charges](proofs/traversal_tests.blood), [delivery prefixes](proofs/accounting_tests.blood), [inventory joins](proofs/inventory_tests.blood) | Differential runs with 1/2/4/8 limits. [Worker probes](tests/test_usage_workers.py) measure overlap under a dominant branch and late ownership changes. Actual concurrency depends on pool width and load. |
| 2. All traversal modes apply the same rules | `bulk_entries`, `scan_range`, `discover`, `combine_root` | [Ordered replay](proofs/replay_tests.blood), [directory joins](proofs/accounting_tests.blood), [locations](proofs/locations_tests.blood) | [Interrupted batches](tests/test_bulk.py), scalar restarts, missing fields, repeated directories, hard links and [multiple locations](tests/native/storage_tests.blood). Real device changes use injected metadata. |
| 3. Logical lengths and allocation follow documented ownership | `combine_root`, `collect_usage`, listing and mark accounting, `selection_size` | [Selection totals](proofs/clean_mark_tests.blood), [Storage](proofs/allocation_tests.blood), [Analyze](proofs/accounting_tests.blood), [marks](proofs/selection_tests.blood) | [APFS clones](tests/native/usage_tests.blood) and [their marks](tests/test_clones.py), resource forks, sparse files, hard links and [metric changes](tests/test_allocation.py). Partial extent overlap and recoverable space are unknown. |
| 4. Gaps remain visible and cannot authorize project cleanup | `scan_folder`, `discover`, `project_inventory`, Storage and Analyze terminal loops | [Depth and skipped paths](proofs/replay_tests.blood), [incomplete selection](proofs/selection_tests.blood), [eligibility](proofs/cleanup_tests.blood) | Seeded permission denials, exit 2, injected cloud and mount evidence, PTY cancellation and a moved directory. A changing tree has no atomic observation guarantee. |
| 5. Classification and signatures are independent of order | `enter`, `leave`, `emit_item`, `review_evidence` | [Classification](proofs/inventory_tests.blood), [attribution](proofs/attribution_tests.blood), [detectors](proofs/isolation_tests.blood), [app hints](proofs/leftovers_tests.blood) | Reversed package names, real [Git worktrees](tests/native/storage_tests.blood) and misleading markers. The Python oracle implements a documented subset of detector inputs. A matching fingerprint is only a hint. |
| 6. Only an approved, unchanged, eligible target can be acted on | `ready_for_review`, `scoped_approval`, `commit_batch`, `commit_sweep`, `sweep_system`, `apply_task`, `journal_item`, native claim or provider call | [Scoped approval](proofs/approval_tests.blood), [locked review](proofs/authority_tests.blood), [interleavings](proofs/interleavings_tests.blood), [journal](proofs/permanent_tests.blood), [cache removal and maintenance](proofs/sweep_tests.blood), [real cleanup commits](proofs/commit_tests.blood), [saved exclusions and exit statuses](proofs/outcome_tests.blood), [the choices of Clean](proofs/choice_tests.blood) and evidence models below | [Exact approvals](tests/native/approval_tests.blood), [durability](tests/test_permanent.py), [claim race and open files](tests/test_entry.py), [files that open last](tests/test_busy.py), [provider doubles](tests/test_provider.py). The caller obtains human authorization. A phrase alone cannot establish intent. |
| 7. Text, JSON and TUI use the same policy | `cache_refusal`, `governing_job`, `job_excluded`, `check_candidate`, `mark_candidate`, `clean`, `purge`, `review_selection`, terminal review and locked recheck | [Clean marks](proofs/clean_mark_tests.blood), [Consent](proofs/cleanup_tests.blood), [groups](proofs/group_consent_tests.blood), [quiet selection](proofs/review_tests.blood), [other apps](proofs/sweep_tests.blood), [protection](proofs/protection_tests.blood) | Compare project reason and eligibility in text, JSON, purge and PTY, then exercise stale scope and refusals. Terminal rendering and every possible combination of UI events remain outside the model. |
| 8. A ranking gives every byte to one location | `weigh_file`, `merge_mass`, `settle`, `gather`, `natural_depth`, `rank_spots`, `in_window` | [Rankings and periods](proofs/gravity_tests.blood) | [Generated trees](tests/native/gravity_tests.blood), every tree of the differential matrix as a root of its own, and [whole situations](tests/native/ranking_tests.blood) in JSON and text and [in a terminal](tests/test_gravity.py). |
| 9. A folder gets a name only from evidence in it, and a row the nearest project | `sign_of`, `recognize`, `context_of`, `part_of`, `row_name` | [Nesting and rank](proofs/context_tests.blood) | [Listings with lookalikes](tests/native/context_tests.blood), every rotation, real Git layouts, and the same names [in text and JSON](tests/native/ranking_tests.blood) and [in a terminal](tests/test_gravity.py), and the names in every tree of the differential matrix. [Folder recognition](RECOGNITION.md#what-the-rules-were-compared-with) lists what was compared with real folders. |
| 10. A comparison reports only what two finished scans show | `snapshot_of`, `join_scans`, `growth_in`, `default_reference`, `worth_keeping`, `save_scan`, `clear_scans` | [Comparisons, retention and references](proofs/history_tests.blood) | [Generated histories](tests/native/history_tests.blood) and whole situations: [unreadable folders, renames and damaged scans](tests/native/growth_tests.blood), and [with the program](tests/test_history.py) failed saves, overlapping and cancelled scans, every answer that a volume can give about its file numbers, reused numbers, and all views in a terminal. The differential matrix finds no growth between scans of an unchanged tree. |

### Rankings of Analyze

One scan keeps a tree of folder totals, large files and shared data. Every
view, depth and period is ranked from that tree. The reference works on a flat
list of paths instead. It charges each inode to its first path in scan order,
lets a location stand alone when it and every folder around it holds 1% of
everything and 10% of its folder, and gives each file to the innermost one.
What is left below 1% moves up.

The model has five files in three folders with three sizes each. Two of them
may be one inode, and its first name may be older than the period. It asks for
all files and for recent ones, at the automatic depth, at every level and at
levels 1 and 2, with the folders joined in both orders. A different question
is always asked first, so nothing may remain from it. The second model puts
both times of a file before, at and after both ends of a period, and at zero.
Drawn trees add up to 14 files, six levels and all depths up to 6.

The [differential matrix](#differential-tests) compares real files with a
second reference in Python. It also covers clones, sparse files, unreadable
folders and depth 96. Each of its 2,048 trees is ranked once more as a root of
its own, where links to its neighbours count in full. Metric, depth, period,
worker count and metadata path take turns there. Creation times come from
APFS. A file system without them is only covered by a native case.
The periods compare timestamps with the clock of this Mac. A wrong clock, or a
program that sets its own timestamps, changes what they show.

### Growth between scans

A snapshot lists the largest locations of a finished scan. Comparing two of
them must never call something new, gone or grown that one of the scans could not
see. The reference works on the places themselves instead of on snapshots.

The comparison model has a folder and another one beside or inside it. Each
can stay, be renamed, appear, disappear or be unreadable in either scan, and the
second can move into or out of the first. Every combination of zero and 1,000
bytes at three places is covered, with a full list and with a list of one
location. Growth and loss must be exact with a full list. With a short list the
sum must be exact when nothing was unreadable. Rows and the rest always add up,
and swapping the scans must swap growth and loss. The retention model takes 14
scans that are each 6 hours or 20 days older than the one before. The reference
model takes three saved scans that are damaged, or that finished before, at or
after the start of the new one.

[Generated histories](tests/native/history_tests.blood) change whole trees with
renames, moves, growth, deletions and unreadable folders. They compare every
listed row with the files behind it.

Two scans are only compared by file numbers, so there is no history on a volume
that can use a number again. macOS says so in `VOL_CAP_FMT_PATH_FROM_ID`.
`VOL_CAP_FMT_64BIT_OBJECT_IDS` only tells how wide the numbers are. The program
is given all 64 answers about both and about persistent numbers. It is also
given reused numbers for a new folder and a new file, once on such a volume and
once on one that says it never reuses them.

Known limits:

- Drift relies on what the volume answers. A volume that wrongly says it never
  reuses a number can make a new file look like a renamed one.
- A file below 1 MiB, or anything outside the 10,000 listed locations, is only
  known as part of its folder. Changes that cancel out in there are not seen.
- When a place becomes readable that the other scan left unlisted, a
  difference below that limit in the folder around it is not reported.
- A folder too small to be listed that moves and holds an unreadable place can
  add at most the size of the listing limit to the wrong side.
- An inode number that the file system uses again for a new file of the same
  kind makes it look like the old one.
- Dates come from the clock of this Mac. Scans dated later than the start of
  the current one are never the default reference.
- Whether a volume keeps file identities comes from macOS. What Drift
  does with each answer is a native case, not a real volume without them.

### Clean discovery and selection

[Discovery cases](tests/test_clean.py) compare JSON, exact preview and
terminal results on isolated roots, and [native lists](tests/native/listings_tests.blood)
compare text, JSON and exact previews. Candidates come from the final
inventory walk. A replay discards provisional rows. The native lists check linked
paths across both metadata modes and 1/2/4/8 workers. Only the first
six rows per group get automatic checks. Enter and Space
share the same on-demand check. Only Space requests a mark.

The mark model varies duplicate, project, app, cache, shared and system
application rows, coverage, path, category, keeper,
checked status, both eligibility decisions and member presence. It checks
`same_mark` and `mark_candidate` with an empty selection and requires a
counterexample when comparing paths alone. The size model combines two
logical GiB files with independent unknown, zero, 4 KiB or maximum signed
allocations. The adapter gives discovery a conflicting size and checks
`reviewed_allocation` for one manifest and `selection_size` for two.
Directory metadata contributes zero. Overflow or a missing measurement
leaves the aggregate unknown. The [nested project fixture](tests/test_clean.py)
replaces a file with a sparse file of equal length under an unchanged
cache directory. Clean, targeted preview and purge must use the blocks
observed on the same descriptors as the reviewed file identities.
The PTY fixtures exercise sparse and mixed selections, conflicting
actions, partial projects, narrow screens, review, cancellation, independent
confirmations and actual outcomes on disposable files and a provider double.
The summary model varies both status flags and allocation availability on
two rows. Unchecked rows stay outside both the ready and blocked counts.
[Launcher](tests/test_launch.py), [Analyze](tests/test_analyze.py) and
[Uninstall](tests/test_uninstall.py) fixtures exercise real terminal input,
numbered routes, filtering, measurement and cancellation. The checks substitute synthetic shared and system application roots and use
local disposable apps and folders. Partial app catalogs block every mark. They do not assess real installations.
The discovery identity model varies target device, inode, change time,
length, supporting identity and path for six categories. The adapter checks
`discovery_matches` on review members, app or owner metadata and duplicate
keepers. Project discovery has directory identity and a logical total.
It relies on the existing project preview for content and Git checks.
PTY tests replace a deferred file and app, change bundle metadata, and
cancel or fail a second location scan while retaining earlier marks.
These models assume fixed measurements. They cover neither concurrent file
changes nor physical space recovered.

### Cache cleanup and maintenance

[Clean sessions](tests/test_sweep.py) and [Optimize sessions](tests/test_optimize.py)
run the release binary in a real terminal with a disposable home, a
substitute system root and [test doubles](tests/machine.py) for `sudo` and
every system tool. `DRIFT_SYSTEM_ROOT` selects those doubles, also for the
[native cases of Optimize](tests/native/optimize_tests.blood), which hold its rules. No test asks
for a real password, runs real maintenance or reads the user's home.
[Native cases](tests/native/sweep_tests.blood) cover patterns, protected
names, links and changed locations. [Guard cases](tests/test_guards.py)
compare every file, link and time of a disposable home before and after a
confirmed run. Only the expected caches may be gone. They also cover programs
that run through an interpreter, were replaced or start late.
[Whole commands](#whole-commands-in-native-tests) cover private content inside
known caches, a container whose metadata names another app, unreadable
settings, saved locations against every `--kind`, and Clean's exclusions
against `--kind junk`, including `--apply`.

`cache_refusal` is the only decision that makes a cache or system file
removable. Scan, JSON, exact preview and the locked check before removal all
call it. The removal model gives each of its 10 facts the values yes, no and
unknown and crosses them with consent and an unchanged review. An unknown fact
must refuse and be reported as unknown. It proves the decision for given
facts. It does not show that the facts were gathered correctly.

The catalog model takes away each job in the home folder once, adds one of nine careless
patterns and asks about 44 personal places and four known caches. A careless
pattern may never open a personal place or take over a known cache. Four of
those places are folders where a package manager installs programs and runs
them from there. `installed_places` lists them once. No pattern may reach
them, and every `--kind` refuses them without any saved rule. Matching
patterns without the other rules must fail conformance.

Four jobs take caches, logs and crash reports of apps that no named job knows.
Their model crosses 16 app names with 24 places and 10 catalogs: as shipped,
six wider patterns, a named job that claims every cache, no named jobs and no
job for other apps. Whole folders may open only in the cache and log folders,
and in the support folder only what lies in a web engine's folder. The model
also states which job takes each place, since its label is what the preview
shows. A named app, a kept app and an installed tool must stay closed under
any letter case. Patterns without the reserved folders must fail conformance.
The model decides from names. It does not show that a list of names is
complete, and an unknown app can use a cache folder in ways that no name
shows. [Cases for other apps](tests/test_other.py) compare a whole disposable
home around a confirmed run. They cover programs that only resemble the folder's
name and changes after the review. [Native cases](tests/native/other_apps_tests.blood)
cover databases beside a reply cache in all three places, private and
executable content, folders under another name or behind a link, a moved Deno
folder, saved rules, unreadable folders and exact paths. The preview must name each of 40 apps on a
narrow and a wide terminal. All of them fail on the release before this
change.

One question decides what Clean removes. `clean_choices` offers the rows,
`choice_takes` says which items a row covers and `choice_consent` whether it
counts. The [choice model](proofs/choice_tests.blood) crosses up to two items
of the user and two of the system with each row, a terminal, a deliberate
Return, an unchanged review and administrator access. It states which items go,
the number on the screen, the row that is marked first and whether macOS is
asked. A **Clean now** that takes system files along must fail conformance.
`return_counts` judges one Return from four measurements. Its model puts each on
both sides of its limit, among them the 1.8 seconds that a held key can pause on
macOS. The measurements come from [tty.c](src/platform/tty.c), which no model
covers.

[Sessions at the question](tests/test_choice.py) hold Return from the launcher
at three speeds, type during the scan, paste, leave the details and the
exclusions with a held key, go to the shell and back, and block the terminal
between two keys of a paste. Nothing may start. They also check that **Clean
now** never calls `sudo`, that a refused or interrupted prompt removes no system
file, that a changed exclusion leads to a new review, and that a window that
shrinks shows one whole question. A Return is judged by its time and what
surrounds it. A program that sends a single Return after two quiet seconds
looks like a person, and a key set by other software to repeat more slowly than
macOS allows would too.

A [stand-in for Docker](tests/test_choice.py) answers, hangs, fails, or writes
ten kinds of wrong output. Its question may take two seconds after the scan and
its process must be gone afterwards, also when Clean is cancelled. Its
environment must name the socket in the home folder and no other engine, even
if the user's own names one. No test talks to a real Docker, so a change of its
output format would show as **no answer from Docker**. Only the location of
Docker Desktop is known, so other engines are not shown.

`meets` is the only comparison between a target and a saved, protected or
private location. `place_of` gives it every name of both sides, as written and
as the volume stores it, without case and in one Unicode form, and the
identities from the item up to the root. Either is enough. A location that
macOS does not describe is unknown and stops the action. The protection model
crosses six name relations, a second name, four identities and three gaps
with Drift's own files, protected folders and installed programs.
`excluded_by_user` is the only decision about saved exclusions. Its model
crosses 12 rules and no rule with five places and three callers. An excluded
job for other apps reaches an unknown app and never one that a named job knows. The place is
reached by its own name or by an unrelated one with the same identity, and
either side may be unknown. Comparing names alone must fail conformance.

`read_preferences` is the only reader of saved rules and accepts one format.
[Native cases](tests/native/sweep_tests.blood) accept every current job and
task ID, including the jobs for system files, and refuse each without its kind
or under the other kind. They also refuse 12 IDs of earlier releases and
unknown, repeated or malformed entries. [Native commands](tests/native/kept_places_tests.blood)
and [starts on a terminal](tests/test_guards.py) meet such a file, 29 in all. Each
must stop, name the rule and leave the file and the home as they were. Clean, Optimize and reviewed items read the
rules again under the lock. Cases that break the file at the question, in the
exclusion list, after the first removed job and between two steps must start
nothing more. These are examples, not a proof over all texts.

Both models use a stated volume, so they do not show that macOS resolves names
as `place_of` expects. [Native cases](tests/native/places_tests.blood) ask the
real volume instead: 17 pairs of names must fold alike exactly when they open
the same file. [Location cases](tests/test_places.py) save an exclusion in
Clean's list, rename the file to other cases and Unicode forms, and look at it
again after confirmed runs that remove a control beside it. They also cover
replaced files and rules saved while the question is open.
[Native cases](tests/native/kept_places_tests.blood) cover links, folders around
and inside a rule and folders that cannot be read. A volume that
keeps names of different case apart gets the same answers, so there one rule
can keep two files. An exact path must use the stored name, because the rules
about cloud, private and personal names read that text. `outcome_code` is the only exit status for exact paths, Review, Purge
and Uninstall. Its model covers up to three results in every order, each with a
run that a lock, the settings or the receipts stopped and one that they did not.
`group_turn` decides after each confirmed group whether the next one may be
offered. Its table crosses the status so far, acceptance, failure and the ends
of two items. A failure always ends the review with exit 1, and only a refused
or expired answer keeps the status of the groups before it. Outcome, plan, system result and maintenance
tables cover short or uncertain removals, overlapping paths, unfit rows,
stale phrases, changed steps and steps without an observed result. These
tables also take their observations as given.

The commit model covers the path from facts to files. It runs the production
`commit_sweep` 1,568 times on disposable files and then looks at the disk. The
inputs cross a home cache, system file, sandbox container or the cache of an
unknown app, consent,
administrator access and a current or expired review with seven rules and
seven changes. The rules are none, a protection, a job, a location, the
location in capitals, a job without its kind and a job that does not exist,
all saved after the review. The changes are none, a rewritten, renamed,
replaced or hard-linked file, a new time or document, and a redirected folder,
open file or other container owner. Only the unchanged, permitted file may
disappear, and its record must agree. With either of the last two rules the run stops before its
first job, and the record says that the item was not attempted. A cache of macOS, a document in the
container and a report with another ending must survive every run. System inputs use the real `find`
behind a stand-in `sudo` that runs the command it receives. A result that
removed an excluded system file must fail conformance.

The sweep journal model finishes two locations in either order with a crash
or lost result at any point. Its adapter calls the production outcome and
record functions in its own event loop. It does not run `sweep_job`,
`commit_sweep`, the thread pool or a real crash, and covers only what the
records say. An adapter that assumes an uncertain removal succeeded must fail
conformance. The terminal cases cover open files, running apps, editing
exclusions in a session, rules saved while the question or password prompt is
open, a refused prompt, incomplete checks and partly removed folders. The
commit model has no running apps, and open files only for system files.
Review, Purge and Uninstall commit through `commit_batch`. Native cases give
it expired reviews and settings that cannot be read, and a terminal case opens
a file while its folder is being removed. Both commits check the review again
after every wait for the rules lock, and count only the waiting. Native cases
let a review end behind a real lock. Nothing starts, and every item is
recorded as not attempted.

Optimize checks the same protections and exclusions for every file a task may
change, before the list and again under lock. `Applied` needs a complete run
and a changed observation. Quick Look, DNS and Spotlight give no observation
and end as `Requested`.

Terminal cases compare the program status bytes for completion, refusal,
cancellation, interruption and error, and require none in pipes or JSON.
macOS can refuse to describe a process that is starting or ending. Drift asks
again for 32 ms. Then it takes the whole view anew for up to three seconds, so
what it knows about the other processes stays as fresh as before, and reports
that it could not check. A service that launchd started on this Mac refused for
367 ms, which stopped two Clean cases before Drift waited this long. One guard
case starts and ends programs all the time during repeated previews. Another
makes one process refuse for 700 ms and then forever. A process that never
answers costs the wait once, keeps every named app unknown, and nothing is
removed.

The models assume that process and open-file observations are correct. They
do not cover processes of other users, the rules a third-party app uses for
its own cache or what a real maintenance tool does. The owner of a cache
folder is inferred from its name, running programs and open files. For
home caches and for the older removal path the last check of each file uses a
process snapshot that began at most 250 ms earlier. The removal itself then
passes `AT_NODELETEBUSY`, so the kernel refuses a file, a symbolic link or
another name of a shared file that any process has open, mapped or running at
that moment. `attempt` combines both answers for Clean and for reviewed items.
A kernel that does not know the flag reports `could not check open files` and
nothing is removed. The build targets macOS 15. These cases run on macOS 27
locally and on macOS 26 in CI, not on macOS 15. A descriptor that only watches
for events does not count as open, and macOS has no such refusal for folders.
`rmdir` takes only an empty folder. System files are removed by `find`, which
has no such flag, and share one snapshot per folder and run. A write or open
of a system file after that snapshot, or while `find` compares and removes it,
can go unnoticed. An access rule that forbids deletion is found
only when the removal fails, and is then reported. Native cases cover the
five-minute limit and the commit model covers its refusal. No terminal case
waits that long. Real `sudo` and real maintenance programs are untested.

### Analyze focus during a scan

For invariant 1, `usage_loop` resolves the focused name after reranking,
delivery and filtering, before dispatching the next key. Two required
[terminal cases](tests/test_usage_workers.py) hold an input read across a
refresh. One changes the size metric with a filtered row selected. The
other lets a larger sibling finish as the user returns to the parent.
Each sends Space with the transition and checks the marked name and size.
These tests exercise real terminal input and rendering. They do not
exhaust every timing or key sequence.

## Differential tests

```bash
python3 tests/differential.py --seed 3300 --binary ./drift
```

The harness prints the replay command before generating any data. A failure
identifies the mode, field or fixture. Two independent roots batch 1,024
distinct subtrees each. A permutation of lengths 1–2,048 distinguishes
even identical marker layouts. One root is complete. The other contains
three unreadable directories and a depth gap. The generator mixes nested
stores, marker files, thresholds, aliases, symlink cycles, early and late
hard links, Unicode, sparse files, APFS clones and a separate resource fork.

[The oracle](tests/differential_oracle.py) uses Python directory enumeration
and lstat, component ordering, separate classification logic and known
sharing relationships. It compares the full parsed scan, usage and Analyze objects
including skips, complete flags, order, fingerprints and byte counts. Only
the validated observation timestamp is removed. The trees never change, so
every Analyze scan of a root also has to list the saved scans before it and
report no growth, whatever the metadata path and worker limit of either
scan, and the same places as not compared. It names projects,
packages, environments, marked caches and folders with virtual disks by a
separate statement of the rules, checks every field of each answer, and
requires that each kind of name occurs. Each of the 96 CLI launches
on the two roots must also return the expected exit code. A [native probe](tests/differential_probe.c)
checks which metadata path actually ran. Six project previews test
refusals. The oracle does not simulate a race, classify every application
or execute deletions. Separate tests cover those decisions.

Two regression fixtures also run across worker limits and metadata modes.
A nine-byte leaf at depth 97 plus a three-byte file linked across siblings
must produce three logical bytes, one gap and exit 2, including combined
locations. Two Python package markers encountered in reverse lexical order
must produce signature `2723840307364816464`. Both fixtures failed on the
earlier implementation. Reordering or removing the corresponding evidence
must also trip the negative controls below.

## Exhaustive checks

The lockfile pins Blood's `pkg/verify` as a test-only dependency.
All positive models require `.Proved` for exact graph exploration and for
conformance against every reachable edge. They run without depth or state budgets,
symmetry folding or random sampling. The tests also assert the graph sizes.
A bounded, sampled or unknown result fails the proof gate.

| Finite model | Reachable states | Edges | Exploration | Conformance |
| --- | ---: | ---: | --- | --- |
| [Clean mark identity and eligibility](proofs/clean_mark_tests.blood) | 1,537 | 1,536 | Proved | Proved |
| [Discovery and live review](proofs/clean_mark_tests.blood) | 385 | 384 | Proved | Proved |
| [Group readiness and sizes](proofs/clean_mark_tests.blood) | 65 | 64 | Proved | Proved |
| [Clean allocation totals](proofs/clean_mark_tests.blood) | 17 | 16 | Proved | Proved |
| [Cleanup consent and eligibility](proofs/cleanup_tests.blood) | 1,025 | 1,024 | Proved | Proved |
| [Permanent journal and crashes](proofs/permanent_tests.blood) | 15 | 120 | Proved | Proved |
| [Scope, prefix outcomes and space observations](proofs/permanent_tests.blood) | 6,145 | 6,144 | Proved | Proved |
| [Action, volume and keeper isolation](proofs/group_consent_tests.blood) | 129 | 128 | Proved | Proved |
| [Duplicate pair validation](proofs/keeper_tests.blood) | 32,257 | 32,256 | Proved | Proved |
| [Provider evidence](proofs/provider_tests.blood) | 2,157 | 2,156 | Proved | Proved |
| [Exclusive app ownership](proofs/app_removal_tests.blood) | 1,537 | 1,536 | Proved | Proved |
| [Protection](proofs/protection_tests.blood) | 433 | 432 | Proved | Proved |
| [Parallel charges](proofs/traversal_tests.blood) | 129 | 128 | Proved | Proved |
| [Directory joins](proofs/accounting_tests.blood) | 65 | 64 | Proved | Proved |
| [Progressive allocation](proofs/accounting_tests.blood) | 97 | 96 | Proved | Proved |
| [Accounting](proofs/accounting_tests.blood) | 385 | 384 | Proved | Proved |
| [Selection](proofs/selection_tests.blood) | 6 | 24 | Proved | Proved |
| [Saved locations](proofs/locations_tests.blood) | 33 | 32 | Proved | Proved |
| [Storage metrics and identities](proofs/allocation_tests.blood) | 9 | 8 | Proved | Proved |
| [Folder attribution and Git evidence](proofs/attribution_tests.blood) | 129 | 128 | Proved | Proved |
| [Detector isolation and content restrictions](proofs/isolation_tests.blood) | 129 | 128 | Proved | Proved |
| [Personal data and locality](proofs/personal_tests.blood) | 65 | 64 | Proved | Proved |
| [Quiet selection and cloud paths](proofs/review_tests.blood) | 49 | 48 | Proved | Proved |
| [Independent duplicate keeper](proofs/duplicates_tests.blood) | 2,198 | 2,197 | Proved | Proved |
| [Locked approval inputs](proofs/authority_tests.blood) | 129 | 128 | Proved | Proved |
| [Competing reviews](proofs/interleavings_tests.blood) | 120 | 1,560 | Proved | Proved |
| [App absence evidence](proofs/leftovers_tests.blood) | 97 | 96 | Proved | Proved |
| [Classification and signatures](proofs/inventory_tests.blood) | 1,025 | 1,024 | Proved | Proved |
| [Ordered replay and coverage](proofs/replay_tests.blood) | 97 | 96 | Proved | Proved |
| [Scoped approval and expiry](proofs/approval_tests.blood) | 4,097 | 4,096 | Proved | Proved |
| [Cache removal facts and consent](proofs/sweep_tests.blood) | 236,197 | 236,196 | Proved | Proved |
| [Sweep outcomes](proofs/sweep_tests.blood) | 1,459 | 1,458 | Proved | Proved |
| [Sweep plans and phrases](proofs/sweep_tests.blood) | 292 | 291 | Proved | Proved |
| [Maintenance decisions](proofs/sweep_tests.blood) | 24,577 | 24,576 | Proved | Proved |
| [System removal results](proofs/sweep_tests.blood) | 65 | 64 | Proved | Proved |
| [Cleanup commits on real files](proofs/commit_tests.blood) | 1,569 | 1,568 | Proved | Proved |
| [Catalog changes and personal places](proofs/sweep_tests.blood) | 432 for each named job in the home folder, plus 1 | 432 for each job | Proved | Proved |
| [Other apps, reserved folders and hostile shapes](proofs/sweep_tests.blood) | 3,841 | 3,840 | Proved | Proved |
| [Exit statuses](proofs/outcome_tests.blood) | 1,459 | 1,458 | Proved | Proved |
| [Saved exclusions](proofs/outcome_tests.blood) | 781 | 780 | Proved | Proved |
| [Removal attempts](proofs/outcome_tests.blood) | 43 | 42 | Proved | Proved |
| [Reviews of several groups](proofs/outcome_tests.blood) | 257 | 256 | Proved | Proved |
| [Leftovers of a save](proofs/outcome_tests.blood) | 73 | 72 | Proved | Proved |
| [Choices of Clean](proofs/choice_tests.blood) | 577 | 576 | Proved | Proved |
| [Returns that choose](proofs/choice_tests.blood) | 161 | 160 | Proved | Proved |
| [Rankings by size, depth and period](proofs/gravity_tests.blood) | 15,553 | 15,552 | Proved | Proved |
| [Ends of a period](proofs/gravity_tests.blood) | 73 | 72 | Proved | Proved |
| [Project of a nested row](proofs/context_tests.blood) | 8,193 | 8,192 | Proved | Proved |
| [Name of a listing](proofs/context_tests.blood) | 3,073 | 3,072 | Proved | Proved |
| [Growth between two scans](proofs/history_tests.blood) | 10,753 | 10,752 | Proved | Proved |
| [Scans that are kept](proofs/history_tests.blood) | 8,193 | 8,192 | Proved | Proved |
| [Default reference](proofs/history_tests.blood) | 65 | 64 | Proved | Proved |
| [Sweep journal and crashes](proofs/sweep_tests.blood) | 23 | 184 | Proved | Proved |

The positive graphs include [one-step tables](proofs/cases_tests.blood)
with a distinct terminal point for each finite input. Six additional
named tests and controls within positive tests require counterexamples
for unsorted signatures, lost gaps, wrong ownership, changed approval,
system files that nobody chose,
interrupted consent, stale rules, invalid keepers, missing upload and
competing ownership, and for the closest recognized folder as the owner of a
row. Failure to detect the modeled fault fails verification.
No claim extends beyond these explicit domains.

A proof can declare its inputs on a struct with
[`@derive(TestMatrix)`](proofs/matrix_tests.blood). Blood then writes the
combinations, and refuses a value that is malformed, repeated or missing. The
expected results stay written by hand from the index, and the proof states the
number of combinations itself, so an added or lost value fails until someone has
reviewed both. A [native test](tests/native/matrix_tests.blood) compares the
combinations of a small struct with a written list.

### Traversal and attribution

The 128 parallel inputs vary two identities across three branches and
two orders. The join must preserve charges or request ordered replay.
The replay model runs actual discovery on 16 disposable layouts, varying
depth 96 or 97, sibling placement, shared identity and creation order.
Each runs with one or two workers or combined accounting, with both bulk
and scalar reads. It checks the reset, final charges, ownership, gap and
classification after traversal. The classification model varies eight
marker layouts, package evidence, delivery order, file profiles and
completeness. The allocation table varies metric, sparse allocation and
cross-root identity. Locations assume canonical paths and supplied devices.

The directory join proof covers all 64 placements of two identities across
three branches. A single repeated identity must invalidate the result. A
fixture moves a completed folder beneath a later sibling during a live scan
and requires a refusal.

The progressive allocation proof checks each prefix of all 24 completion
orders for four folders. Two share an inode, a third shares their data fork
and the last is independent. For stable observations it checks ownership by
name and conservation after each update and rerank.

[Worker and PTY fixtures](tests/test_usage_workers.py) exercise the real
scheduler under one deep branch. A test-only macOS library measures concurrent
metadata calls, checks each thread’s no-materialization policy and injects
mount and online-only attributes. It also slows one branch while a terminal
opens another, filters, marks, changes size metric, resizes and cancels.
Three late-delivery tests require the cleared filter, changed metric or
marked row while scanning. A signal outside the scanned root then ends
the artificial delays. Each test requires the final screen and focus.
Independent cases cover replacement, eviction and live navigation.
One test gives every command that scans a load of its choice. It requires at most
four workers on an idle Mac, two on a very busy one, more than four with a fixed
eight, and the same answer each time. A [native test](tests/native/workers_tests.blood)
checks the number itself for each load, fixed number and size of the task pool.
A delayed sibling fixture occupies every slot before a large child starts.
It checks that both commands can divide the remaining work as capacity
returns without double charging the prefix. The metadata test compares
both commands against scalar traversal at 65,535, 65,536 and 65,537 files.
It also supplies an underestimated directory length to force a mixture
of retained observations and individual lookups. Directory length only
guides reader choice. Real read and parse errors require a fresh cursor.
The graph does not model task scheduling or concurrent filesystem changes.

The accounting proof visits all 24 permutations and 16 subsets of four
files on one device. Two names share an inode, a second inode shares the
same full data fork and a third has unknown sharing. Residual blocks stay
independent. The oracle counts distinct inodes and forks directly. The
adapter checks the listing, selected subset and filtered downloads.
Observations are valid, stable and fit signed 64-bit totals. The proof
cannot infer partial block overlap or recoverable space. Real APFS tests
exercise clones, sparse hard links, drill-down, page eviction and the TUI.

Selection explores every reachable marking of a parent, child and prefix
neighbor, plus toggles of an incomplete entry.

The protected-path models include personal collections, custom detector
conflicts, unknown locality, dataless markers and protected ancestors.
Group selection checks six times, eligibility and four path contexts.
The app absence model crosses five evidence bits and three registry results.
The decisions depend on metadata and registry lookups supplied by macOS.

### Authority and expiry

The 4,096 scoped cases cross four time boundaries, two operation types,
changed membership, category, eligibility, state location, reply, keeper,
item count and final live identity or eligibility. The adapter invokes
the real phrase, readiness, expiry, preview comparison and action gates.
It assumes accurate time and stable serialization. The five-minute limit
is checked at submission. It cannot authenticate a caller. The terminal
uses a separate typed challenge for each action and volume.

The competing-review model covers two clients, one artifact and 13 events.
Rule changes, protection, replacement evidence, interruption and restart
can intervene. It assumes a batch lock serializes writers, and a guard lock
serializes rule changes with each action. The journal model handles the
individual durable steps.

### Permanent actions and interrupted work

The [batch runner](src/cleanup/batch.blood) handles one confirmed review at a time.
The cleanup table crosses terminal and phrase faults, stale plan identity,
unsupported layouts, protected targets and repeated selections. The group
table crosses seven binary inputs representing overlap, operation mismatch,
device mismatch, eligibility, keeper overlap, wrong phrase and cloud mode.
The adapter invokes the actual selection, readiness and challenge functions.

The [journal model](proofs/permanent_tests.blood) follows a two-member item
through eight events. It distinguishes the completed prefix from the last
durable prefix. Crash and write failure terminate authority. After a write
failure the run still says how much is gone, and never with exit 0. The adapter
uses production consent, authorization, checkpoint and outcome functions.
An adapter that resumes after interruption and one that reports a failed write
as a run that changed nothing must return a counterexample.
The separate 6,144-case table crosses path containment, device, descendant
protection, linkage, consent, eligibility, freshness, durable outcome,
action, the three prefix lengths, and two independent volume observations.
The adapter cannot infer deletion from an eviction, an incomplete prefix,
or an unavailable volume sample. The graph abstracts a single item.
[CLI tests](tests/test_permanent.py) cover group behavior and actual writes.
The [claim fixture](tests/test_entry.py) substitutes a racing rename in a
disposable build of the production C routine. It replaces the selected
name, removes a keeper and obstructs a return rename in separate cases.
The second fixture there holds files, shared files, links, mappings and
folders open from another process and runs the same routine on each, beside
an idle control. The [late open cases](tests/test_busy.py) run the release
binary and open a file after its last check and before its removal, for Clean
and for personal files, duplicates and project caches.

The keeper adapter crosses identity, metadata, selection and per-copy
independence evidence. The provider adapter crosses ten evidence bits and
the request to execute. It also sets each of the 54 bits without a meaning
beside all ten, in both modes, and each must refuse. Two or more such bits at
once are not covered. Both reject deliberately weakened versions.
The app model crosses six selection types, eight installation scenarios
and 32 combinations of registration, layout, management, activity and
cache evidence. Ignoring a second owner must fail conformance.

The models assume trustworthy OS metadata, locks and durable file replacement.
They do not verify Darwin, the binary parsers, external process visibility,
hardware persistence, Apple’s sync service or arbitrary background writers.
The local executor keeps the parent and entry open, claims a visible random
name exclusively, compares the inode again and removes only that entry.
An empty-directory operation cannot remove late arrivals. A failed return
rename or process loss may leave the recorded temporary name. No operation
resumes from the journal. Darwin has no single atomic comparison of the
entire reviewed tree, keeper and final unlink. A concurrent writer could
still interfere after the last lookup. Foundation eviction is URL-based
and also has a final race window. Third-party sync outside recognizable
locations or metadata may escape detection. Provider tests compile doubles
in a separate disposable package. No test contacts a live cloud account,
mounts a disk image or removes a user app.

## Controlled effects

[Effect tests](tests/native/effects_tests.blood) run the production review and
removal on disposable folders and replace only what macOS answers. Drift asks
about programs and open files through the `ActivityInfo` service. The program
provides `LiveActivity`, which calls macOS. A test provides `KnownActivity`,
which answers idle, running or unknown for each name, or changes its answer at
the nth file or snapshot. `RefusingFs` refuses one operation on one path from
the nth time, or acts as another program that replaces or links a file while
Drift saves it. `LaterClock` makes every snapshot too old to use again. The
program has no switch for any of this.

The tests cross three programs with three answers. They open a file and start
an app at every step of a removal, once as running and once as unknown. They
refuse the look at the rules, break the rules before every job, save a rule
after the review, refuse each write of the journal before and after it is in
place and hide a folder from the protection check. The expected files are written in each test.

The stand-ins show what Drift does with an answer, not that macOS gives the
right one. The native probes and [open file cases](tests/test_busy.py) still
use real processes. The final kernel refusal is real in every test, but no
effect test holds a file open.

### Whole commands in native tests

`run` in [main.blood](src/main.blood) is one command after its arguments were
read. [Command tests](tests/native/commands_tests.blood) call it in the test
process with a disposable home, the real disk and the real answers of APFS
about names, links and identities. They read the exit status, both outputs and
the files. `TestMac` keeps every service real except the environment, the
output, the clock and what macOS says about programs and open files.

| Tests | What they ask |
| --- | --- |
| [Rules and exact paths](tests/native/commands_tests.blood) | What each rule keeps, in any order and under every name of a place, exact paths and words close to a confirmation, as an option and typed |
| [Generated answers](tests/native/answers_tests.blood) | The marked choice, consent, exit status, final message and program state, files and receipt after each sequence ending on Clean now or Cancel |
| [Named jobs and older kinds](tests/native/kept_places_tests.blood) | Private content, containers, `--kind` against rules and age, unusable settings, aliases, installed programs and projects of npx |
| [Other apps](tests/native/other_apps_tests.blood) | Reserved folders, private content, databases, unreadable folders, links, Deno, age and exact paths |
| [File names](tests/native/names_tests.blood) | Names that steer a terminal, in Storage, Clean and receipts |
| [One path until it is gone](tests/native/approval_tests.blood) | Projects, installers, downloads, copies and older junk: what blocks them, whose words count, what changes while the question is open, and what a program learns when a record or a lock is refused |
| [Optimize](tests/native/optimize_tests.blood) | What each check may offer, rules, changes between the review and each step, refusals of macOS, records and locks. Scripts stand in for `sudo` and every system tool, and a layer types the answers |
| [Findings](tests/native/storage_tests.blood) | Stores, backups, environments, detectors, real Git metadata, depth, links across findings and old state |
| [Lists](tests/native/listings_tests.blood) | Locations, Files, Installers, Media, Junk, Review, Purge, Apps, Uninstall and Duplicates |
| [Sizes](tests/native/usage_tests.blood) | Links, clones, sparse files and unreadable folders, against `stat` |
| [Rankings](tests/native/ranking_tests.blood) and [growth](tests/native/growth_tests.blood) | Whole situations of Analyze, with every number of workers and both ways to read metadata |

They do not cover reading the arguments, a terminal, a signal, the start of
the program or its real processes. The Python tests keep those. The standard
library refuses to start a program under a stand-in for processes, so
`--kind junk`, `--kind personal` and `--kind project` ask the real `lsof`,
`pgrep` and Git here. Optimize finds its tools below `DRIFT_SYSTEM_ROOT`, so
real processes run scripts of the test instead. Its Python tests keep the real
keys, signals and password prompt.

## Generated cases

[Properties](tests/native/property_tests.blood) draw inputs from seed 2583 and
compare production with an oracle that shares no code with it.

| Property | Inputs | What the oracle knows |
| --- | ---: | --- |
| Exclusions, and more, reversed or repeated rules | 400 | Folder numbers behind several spellings on the real volume |
| Settings used whole or refused | 300 | Whether a rule was damaged |
| Sizes of folders and their sum | 1,000 | Sets of inodes and shared streams |
| Sizes of several locations, in both orders | 500 | One set of inodes |
| Order of findings | 1,000 | The number of rows before each row |
| Replies, changed plans and expiry | 1,500 | The kind of edit and five minutes |
| Plans with items inside each other | 1,000 | Lists of folder numbers |
| Interrupted removals of real folders | 60 | Counting the questions |

A failure prints the smallest input found, both answers, the seed and a token.
To run that input alone, put the token in the options of its property as
`replay: "bt1_…"`, run the test by name and remove it again. A control uses a
wrong rule and requires a counterexample that repeats from its token. These
tests sample. They add shapes that the finite models leave out and prove
nothing about inputs that were not drawn. Another seed or generator changes the
pinned counterexamples below, and so can another version of Blood.

[Relations between runs](tests/native/commands_tests.blood) ask Clean about one
disposable home. A table written by hand says what each of 16 rules keeps.
Fifteen seeded sets of rules must give the same preview in another order and
with repeated rules, and one more rule may only keep more. A place named in
capitals, in another Unicode form, as a full path, by something inside it or
through a link must be the same rule. The whole home is compared before and
after all previews. [One confirmed run](tests/test_metamorphic.py) of the
release binary must take exactly what its preview offered.

## Stopped and overlapping runs

[Fault tests](tests/test_faults.py) and [overlap tests](tests/test_overlap.py)
run the release binary on a disposable home. [edges.c](tests/edges.c) is loaded
into it with `DYLD_INSERT_LIBRARIES` and stands between Drift and the calls that
lock, record, write, sync, replace, claim, remove, return, unlink and release.
Reading the names in a folder is a step too, so a rule can hold a scan. A rule
names one call by its kind, its path and its number and makes it fail, write
only a part, end the process with SIGKILL or wait. The steps that were reached
are read back in order. No disk is filled, and the program has no switch for
any of this.

| Case | What is tried | What must hold |
| --- | --- | --- |
| Sudden end | Every step of a Clean run with two jobs, of one reviewed item with three entries and of saving a rule | Something that moved or went has its intent on the disk. The record has exactly the state of its last finished write. A name in doubt is in the record. Looking resumes nothing. The next run gets the locks, asks again and keeps the old record. An unfinished save leaves one file at most, and the next save removes it if its record exists |
| Record not saved | No space, quota or I/O error at each journal write, sync and replace, also after half of a write | Exit 1, no "Cleanup complete", nothing removed after the failure. The screen and the JSON count what is gone, name what did not start and say that receipts are behind. No unfinished file is left. [Native cases](tests/native/approval_tests.blood) ask for the JSON |
| Short writes | Seven bytes at a time | The same result as whole writes |
| Refused removal | Six answers of macOS while a file is claimed or removed | The file has its own name again, the result is partial and the other job goes on. If the name cannot be given back, the run ends in doubt |
| No lock | `ENOLCK` for each lock, and an interrupted wait | Nothing starts, and the path and the cause are named, also by the commands that save a rule. An interrupted wait asks again |
| Several confirmations | A refused lock and a failed record in the first and the second group of a review, in Uninstall and Purge, beside plain refusals. [Native cases](tests/native/optimize_tests.blood) do the same at each of four Optimize tasks | A failure ends the review with exit 1 and no further question. The warning is above the list of items |
| Files that are not from Drift | An empty file, `[`, the beginning of a journal and other text at the name of an unfinished save. A replaced one, a link, a folder and a second name. The same for the lock file, and other text in it | Nothing of it is changed or removed. A save uses the next free name. A lock with a second name or other text is refused |
| Two runs, one file | Both confirmed before either starts, two kinds each, with the first run held at five steps | One removal, two records, and the second run changes nothing |
| A run that ends | While it removes, and while it waits | Locks pass on and no record is lost |
| Rules | Two saved at once, and one saved between two jobs | Both are kept, and the next job obeys the new one |
| Another program | Seven changes at three moments before the removal, six at three moments during it | Before it, the whole item stays. During it, whatever changed stays |

Processes wait on named pipes and never on a delay, so each order is chosen.
While the holder of a lock is paused, the test itself asks for a shared lock on
the same file and must be refused, whichever process would be faster later. A
process that does not arrive within 20 seconds fails the test, and the library
ends itself 30 seconds after its test is gone.

SIGKILL loses no data that the kernel already has, so these tests say nothing
about power loss. They choose certain orders and do not explore all of them.
The model of [interleavings](proofs/interleavings_tests.blood) does that for
small plans. The remaining race after the last lookup is described
[above](#permanent-actions-and-interrupted-work).

### How a file is saved

The journal, the rules and the detectors are saved by one function,
`save_file` in [saved.blood](src/safety/saved.blood). It needs the held lock.
Each new version is a new file such as `.activity.json.drift-new-1` beside the
old one. Before anything is written to it, its name, device and inode go into
the lock file, through the descriptor that holds the lock. After the content
has reached the disk, Drift looks at the new file again and renames it over the
old one. The next save removes an unfinished file only when it is a regular
file with one name and the recorded identity. Its name and its content prove
nothing. A lock file with a second name or with any other content is refused
and never written. The lock files are 256 bytes long from the first save on.

These limits remain:

- A sudden end between the creation of the new file and its record leaves an
  empty file. Nothing proves who made it, so it stays and the next save takes
  the next of nine names. When all nine are taken, a save fails and names them.
- The record is not flushed on its own. After a power loss an unfinished file
  can stay without a record that names it, and is then left alone too.
- macOS has no call that compares and replaces or removes in one step. Another
  program could still put its file there between the last look and that call.
- If only the flush of the folder fails, the new version is in place while Drift
  reports a failed save. The journal can then call something unknown that never
  started.
- `.activity.json.blood-tmp-*` files come from earlier versions. Drift cannot
  tell whose they are and leaves them. They can be deleted when no Drift runs.

## Hostile input

Native tests give generated names and paths to whole commands, and settings to
`show_settings`, the function behind `drift settings`. The 3,000 generated ones
use a file system in memory and the corpus a real one.
[Fuzz tests](tests/test_fuzz.py) give words, keys and a few paths to the release
binary. Each case follows from a seed. The expected answer is worked out in the test a second
time, from the documentation and without code from Drift.

| Kind | Cases in the gate | Input | What must hold |
| --- | ---: | --- | --- |
| [Settings](tests/native/settings_tests.blood) | 3,000 | Settings with damaged bytes, tokens, fields, types and names | Exactly the settings that the bytes say, or exit 1 with the path. The file never changes |
| [Names](tests/native/names_tests.blood) | 10 homes of 24 | Folder names with control, bidirectional and invisible characters, accents in both forms, quotes and long names | Every name has its row in Storage and in the dry run of Clean, with a mark for each character that could steer the terminal. Clean offers the plain ones, keeps the excluded ones and removes only the one that was confirmed |
| [Paths](tests/native/commands_tests.blood) | 400 | Paths with parts inserted, removed or repeated | Only the exact spelling of an offered place is eligible |
| `answers` | 30 sequences with 278 groups of keys | Keys at the question of Clean, each group sent at once | The mark is where the keys put it. Only a Return by itself chooses, and only on **Clean now** does it remove |
| [Words](tests/native/commands_tests.blood) | 203 | Words close to the exact confirmation, given as an option | Refused, and nothing changes |
| `keys` | 40 | Random keys on ten screens, half of them before the screen is there | Nothing changes, the screen can be left, the terminal works afterwards and no program starts that does more than answer a question |

Of the 30 generated answers, 20 end with Return on **Clean now** or **Cancel**.
[Native tests](tests/native/answers_tests.blood) give each a fresh home and
a whole Clean command. The terminal layer delivers the [decoded groups](tests/native/answers.json)
50 ms apart, with a rest before the first and the final Return. The Mac
terminal translates CR to LF before Drift reads a key. The groups include
that translation for pasted keys and for the final Return. Python checks
the groups and the expected marks against the seed. It sends every
raw group before the final Return to a real terminal too. Sequences ending
on the same choice share a prompt in batches of five to stay within the
30-second limit. Between sequences the test checks the mark, moves back
to **Clean now** and waits for **Enter choose**. The last Return of each
batch goes through to the end in that terminal. Each native run checks
that the menu stopped reading keys after Return. Otherwise end of input
could be mistaken for the user's choice of **Cancel**.
The other ten sequences each have their own terminal for Exclusions,
cancellation or a signal. That makes 14 terminal sessions in all.

[The corpus](tests/fuzz_corpus.json) holds 81 single inputs with the answer
written beside each. The release binary gets its names and keys, and native tests
its settings. All 24 answers have separate terminals. Navigation and exit
keys can go in as soon as the menu appears. Pasted, encoded and single
Returns wait for the prompt to accept a choice. Settings are also tried at their limits of 2 MiB and 64
levels. The keys leave out `y`, and a Return in Clean comes with a second one
behind it, so any removal is an accident. `open` is
refused, so no test starts Finder.

Typed replies come from a fixed list. Clean and the older kinds each read a reply
in code of their own, so the [native test](tests/native/commands_tests.blood) types
17 and 21 replies there: empty, cut, doubled, in other capitals, and with spaces, a
tab or another character around the words. The words themselves come last and do
remove the file. The release binary gets a space before, a space after and other
capitals for each of the two, in a real terminal and as an option.

A native test prints the smallest input and its token, as [above](#generated-cases).
The names test stops at the first wrong name instead and prints what differs.
A failure of the others prints the command that repeats it. The same command
searches further with a last number and another seed:

```bash
python3 tests/test_fuzz.py answers 2583 17
python3 tests/test_fuzz.py keys 71 0 300
```

Add every input that ever failed to the corpus, with the right answer. If Drift
is right and the test is wrong, correct the oracle and add the input too. Do
not remove a kind of input to make a seed pass.

Each terminal session may last 30 seconds altogether, whatever it draws. At the
limit its processes are ended and the case fails with its seed and number.
`Limit` tests this with programs that draw forever, never read or close their
terminal. Each case closes its files before the next one, and the test compares
the number of open files.

These are samples and no proof. The input is not guided by coverage. JSON output
escapes what JSON must escape and prints other control characters as they are,
because it is for programs. An unknown field at the top of the settings stops
Drift, but one inside a saved location is ignored.

## Whole screens

[Screen tests](tests/test_screens.py) type fixed keys in tmux and compare each
whole screen with the reviewed one in [tests/screens](tests/screens): the
launcher, Clean with its details, exclusions, system files and Docker, a dry
run, Optimize, Usage, Storage, Review, Purge,
Uninstall and Settings, each with 100 by 30 and 44 by 24 cells, and the message
for a terminal that is too small.

Only values of this Mac or this moment are replaced: free and total space, the
measured change, the stamp of a confirmation, the device number, the version if
it is the one of the package, the line about
the system, dates and the random part of the temporary path. The line about the
system goes on in a second row on a narrow terminal. tmux says which rows belong
to it, and a test with real rows checks that the line after it stays, also when
the first ends exactly at the last column. Everything else is compared as it is,
including spaces inside lines. Colors are not compared.
Status is left out because its values belong to the Mac, and Duplicates, Apps
and Receipts are left out too. Their own tests check them in part.

```bash
python3 tests/test_screens.py            # shows what differs
python3 tests/test_screens.py --write    # takes the new screens over
```

Use `--write` only for a change that you intended, and read the change of
`tests/screens` like code. The gate never writes. The saved screens show what
Drift does today, not that every choice in them is good.

A line of keys comes from [hints.blood](src/terminal/hints.blood), which picks
the longest wording that fits. A [native test](tests/native/hints_tests.blood)
measures every line in every state at each width from the smallest one that its
page supports to 199 columns, and requires the key that leaves the page. The
chosen tab of Review is always whole, and `‹` and `›` stand for hidden tabs. A
screen test then resizes real sessions of Analyze, Usage, the treemap, Storage,
Review and Purge to 24 widths between 90 and 40 columns and reads the last line.
Names, paths and reasons are still shortened with `…`.

## Work and memory of a scan

[Performance tests](tests/test_performance.py) scan generated trees of 30,000
and 90,000 entries with `usage` and `scan`, with one worker, with two and with
the usual ones. Each result must have the right sizes, or the run does not count.

Wall time is printed and never compared. The CPU time of Drift is divided by
that of a plain walk over the same files, which takes turns with it. Peak memory
is what macOS reports for the process. The lowest of five runs counts, because
other programs can only add to it.

Without a fixed number, Drift takes four workers, or two on a very busy Mac, and
adapts during the scan. With four it ends sooner and costs more CPU time, so that
figure says more about the Mac than about Drift. It is printed and has no budget.
A fixed number switches both off.

| Measure | Seen | Budget | With a mistake |
| --- | ---: | ---: | ---: |
| CPU, one worker | 0.67 to 0.95 walks | 1.5 | 2.4 to 7.6 |
| CPU, two workers | 0.77 to 1.12 walks | 1.5 | 3.2 to 10.7 |
| CPU, usual workers | 0.92 to 1.94 walks | none | |
| CPU for three times the entries, one or two workers | 2.0 to 3.0 times | 5 | over 5 |
| Memory, one worker | 8.4 to 9.5 MiB | 16 MiB | 29 to 68 MiB |
| Memory, two workers | 9.3 to 10.8 MiB | 16 MiB | 29 to 70 MiB |
| Memory, usual workers | 10.9 to 14.6 MiB | 24 MiB | 31 to 72 MiB |
| Memory for three times the entries | up to 1.5 MiB more | 6 MiB more | over 6 MiB |

The figures are from 24 December 2026: an M1 Max with a system load between 3 and
40, and CI runs. The usual workers were up to eight then, and are up to four now.
The number of workers is also limited by the Mac, so two need at least two cores.

[slower.c](tests/slower.c) makes the mistakes in the release binary: it asks about every entry again, costs more with every entry, keeps memory for
every entry or leaves out a folder. Each must break exactly its own budgets, the
same library without a mistake must break none, and the scan that leaves out a
folder must be rejected for its sizes. Mistakes that only cost CPU time are not
tried with the usual workers, which have no budget for it.

The budgets notice about one and a half to two times the usual work, not a loss
of a few percent. They cover scans, not Clean or Duplicates. The files are in the
cache of macOS. If a budget fails, run `python3 tests/test_performance.py` alone
and compare the table with this one. Change a budget only together with new
figures and the reason for it. For larger trees use
[benchmark_scale.py](tests/benchmark_scale.py).

## Broken decisions

[verify-mutations](scripts/verify-mutations) copies the sources to a temporary
folder for every mutant and replaces one piece of production code there. The
mutants for proofs and native tests run up to four at a time. Those for the
program are built and then run alone, one by one. No mutant touches
the checkout or an installed Drift, and all targets are disposable. They cover
consent, changed and expired reviews, overlapping items, running programs and
open files, saved rules under the lock, the journal, unfinished saves, linked
lock files, reviews of several groups, lines of keys, protection, accounting,
rankings and periods, names of folders, unknown sizes, provider evidence,
browser settings, containers, folders of other apps, exact paths, damaged
settings, projects of npx, exit statuses, the answer
at the end of input and control characters in file names.

First every named test must pass on an unchanged copy. A mutant then counts as
caught only with all of this evidence:

- The process ended by itself, with exit 1 and a report that says the same.
  The [process of a program test](tests/case.py) must end with 0.
- Exactly the named test ran, once, on the native engine, without a listing,
  refusal, skip or old result.
- Blood reports another source than the control, or the built program differs.
- An assertion failed, and the output holds the named line and the compared
  values, or the named counterexample.
- A program test compared something that Drift showed or did. A failure that
  only says that nothing came is `Waited` in [case.py](tests/case.py). It never
  counts, even when the mutant names its text.

A compile error, time limit, trap, broken contract or failure at any other
place fails the gate, and so does original text that is missing or occurs
twice. [Tests of the runner](tools/gate/tests/mutations_tests.blood) run all of it
with a stand-in for Blood through each of these paths.

When you change a decision, change its mutant in
[mutants.blood](tools/gate/src/mutants.blood) with it. `scripts/verify-mutations --list`
prints them all as JSON. When you add a cleanup
rule, add a mutant and pin its evidence from a run that you have read. If a
contract stops the program first, change the contract in the same replacement.
The chosen changes show that these tests notice these mistakes. They are
not a mutation score for the rest of the source.

### Which tests notice which mistake

The [audit](tools/audit/src/main.blood) answers another question than the gate. The
gate asks whether one named test notices a mutant. The audit runs every test
that can reach the mistake and writes down who notices it: one test only,
several, or none. It takes the mutants of the gate and the
[probes](tools/audit/src/probes.blood) in places where the gate has none. It needs a Mac.

```sh
mise run audit /tmp/audit                       # everything, or what is left of it
mise run audit /tmp/audit "a cancelled scan"    # mistakes with this in their name
mise run audit /tmp/audit --quick               # only what native tests miss gets program tests
mise run audit /tmp/audit --report              # writes report.md again
cd tools/audit && blood test                    # what counts as a detection
```

It is a Blood package of its own, so its tests are not registered and the
program never contains it. `scripts/verify-mutations` gives it the mutants with
`--list` and the places of the critical cases with `--cases`. Program tests run
as they do in the gate. Those that it runs with
[simulated answers of macOS](tests/native/simulated.blood) use that program here
too, twenty at once, and long ones in the same parts. The others run four at once
with the real program, and those that the gate runs alone run alone.

A mistake in what the simulation replaces is not in the simulated program, so all
its tests use the real one. The audit does so when nobody can tell how a test gets
to the mistake, and when the simulated program does not build or is the same as
without the mistake.

A mistake can also be in the simulated program and never show, because no other
program runs there and no file is open. So these tests use the real program too:

- a `neighbor`, which expects the simulated program to miss the program that it starts
- a test that fails on the unchanged source with the simulated program
- a test that has a file open or a program running while Drift starts or gets a key,
  with this mistake or without any. The gate fails such a test for the same reason

Whatever a test uses, its second run and its run on the unchanged source use the same.

The parts of a test have to run every input once, as in the gate. If they did not and
none of them noticed the mistake, the test runs again whole. Each part has to notice
a mistake twice by itself.

With `--quick` a mistake that a native test notices gets no program tests. That
still finds every mistake that no test notices, but not which program tests overlap
with native ones, so the report leaves those parts out. An audit without `--quick`
in the same folder measures those mistakes again, with all their tests.

Another run of program tests may have the Mac between two turns of the audit.
A free lane takes the next test that should still end within 150 seconds of the
start of the turn, by the time that it took on the unchanged source. That time
never decides which tests run. The 150 seconds are a target: a test that takes
longer than expected extends the turn, up to its own limit. This is most likely
in the first pass over the unchanged source, where no time is known yet and each
test counts as 67 seconds.

Tests with the longest limit are preferred, then those that come first by name.
This is no isolation. Any two tests that are not alone can run beside each other,
so a test that starts a program gives it a name that no other test looks for.

The folder for the results has to be new, empty or from an earlier audit, and
outside the repository. The audit marks it with `.drift-audit`, adds to it and
replaces only its own report. It refuses links and files that are not its own.
All copies of the source are in a temporary folder. If the audit is killed, that
folder can stay behind.

An answer counts only for the same files and tools. Every copied file counts,
documents too, because tests read some of them. Left out are only the page with
the last results, the tests of the audit, the Blood tests of the gates, the
package `tools/budgets`, the text of the report and the lists of mistakes. The
small Python cases in `tools/gate/tests/small` do count, because a program test
runs them. `NO_INPUT` in [main.blood](tools/audit/src/main.blood) names what is
left out by its whole path. The tools are Blood, Python, Git, macOS, the SDK
and each compiler, including the one in `BLOOD_CC`, and the settings that change
what they make. Answers for other ones stay in the file and are not used.
After measuring or rebuilding the control and after each mistake, the audit
checks the Blood executable and its reported version again. If either has
changed, the audit stops before saving that result. Restore the original
compiler to resume with earlier answers. A switch back between checks can
go unnoticed.

If a tool crashes, or any run of a test gives no report, nothing is kept of that
mistake and the next start tries it again. On the unchanged source this stops
the audit. A test that skips itself is no such case. It is counted apart. Exit
status 1 says that some are left.

A detection is an assertion that fails twice at the same place, while the same
test passes on the unchanged source under the same conditions. The report
counts all other ends apart: a test that only [`Waited`](tests/case.py), an error that
is no assertion, a broken contract, a time limit, an end that did not repeat and
a changed source that does not build. A test that fails on the unchanged source
is left out and named.

Which tests can reach a mistake comes from two sources. Blood gives each native
test and proof a digest of the code that it depends on. It leaves out C, so a
mistake there runs all of them. A profiled build records which functions each
program test calls. The compiler can merge a small function into its callers, so
tests that call those count as well.

Every program test runs when the way to a mistake is not certain: a layer calls
the code, another C file does, the mistake is in no function, or a caller cannot
be found. The same happens when the test that the gate names for a mutant is not
among the chosen ones.

A test runs for every mistake when its calls are not fully known: it has no
profile or a damaged one, it never calls Drift, it failed in the profiled run,
or it reads or compiles the source itself or starts a program without a profile.
[watch.py](tools/audit/watch.py) notes what a test reads, compiles and starts. It is Python because only
the process of the test can see them, list the tests as Python loads them, and
end a test at its limit so that the test still cleans up.

So a test that gives Drift a new environment has to hand on `LLVM_PROFILE_FILE`.
Without it the test stays right but runs for every mistake. `environment` in
[benchmark_usage.py](tests/benchmark_usage.py) does so for the performance tests,
which take more than a minute and run alone.

The audit decides nothing and replaces no check. A missed mistake is a question:
the assertion may be weak, or the change may make no difference. Two tests that
notice the same mistakes can still hold different rules, so overlap alone is
never a reason to remove one. See [the last results](docs/reference/test-audit.md).

## Runtime contracts

Blood 0.0.24 checks `requires` and `ensures` at runtime. Run the disposable
[contract probe](tests/contracts.py) with `python3 tests/contracts.py`. It
builds an isolated package with a nonnegative argument requirement and a
positive result guarantee. Passing −1 triggers `requires_violation`.
Returning zero triggers `ensures_violation`. Both development and release
executables exited 101 for each violation and both native test modes
reported failure with exit 1. These eight checks exercise actual enforcement.

Use preconditions only for internal obligations. Keep ordinary refusal
paths for missing consent, changed identities and protected files.
Contracts check executed paths. They cannot validate OS observations
or prove all executions.
