# Tests, mutants and fixtures

Mandatory rules for changes to tests and their data. The safety rules for
every test and the rules for mutants are in
[AGENTS.md](../../AGENTS.md#required-verification).
[Verification](../../VERIFICATION.md) describes what each suite covers.

## Processes and replaced answers

Program tests see the real processes of this account. Use apps that are not
running for positive cases, and pass process evidence through the production
checks.

After a merge, the cases with `simulated` or `neighbor` in `tools/gate/src/cases.blood` run with the program of
`tests/native/simulated.blood`, where no other program runs and the time between
keys belongs to the test. Wait there with the clock of the session, never with
`time.sleep()`. A case about running programs, open files or how macOS itself
answers stays `live`. Every case has to pass with the
release binary too. See
[Simulated programs and time](../../VERIFICATION.md#simulated-programs-and-time).

Native tests can provide a layer for `ActivityInfo`, the clock or the file
system instead, as in `tests/native/effects_tests.blood`. Prefer that to a new Python helper. Only
`LiveActivity` calls macOS. Never add a switch for tests to the program. See
[Controlled effects](../../VERIFICATION.md#controlled-effects).

Registered cases run side by side. Make a case `alone` in `tools/gate/src/cases.blood` when
it starts a program that changes the answer for other homes, or when it measures
time or memory. See [Cases side by side](../../VERIFICATION.md#cases-side-by-side).

A new test of a business rule is a native test. To ask a whole command, run it
in the test process with `drift` from `tests/native/commands_tests.blood`. Use
Python only for what that cannot show: the arguments, a terminal, a signal,
real processes or the release binary itself. Say in the pull request why a new
Python helper is needed. See
[Whole commands in native tests](../../VERIFICATION.md#whole-commands-in-native-tests).

Start every shell of a native test or proof with `test_shell` from
`proofs/commit_tests.blood`. It hands on nothing from the developer, whose Git
hooks, templates or signing would change what a test makes.

Write every file that a native test or proof needs with `write_fixture` from
`tests/native/commands_tests.blood`. `std.sys.write_text` and `std.sys.Fs.write` flush
the disk for each file, which takes milliseconds and holds up the tests beside it.
Only what Drift itself saves has to be flushed.

## Generated and hostile input

Give generated tests a fixed seed and an oracle that shares no code with
production. Add every input that ever failed to `tests/fuzz_corpus.json`. See
[Generated cases](../../VERIFICATION.md#generated-cases) and
[Hostile input](../../VERIFICATION.md#hostile-input).

Never check only what an output must not hold. Printing nothing passes that
too, so also require what the page has to show.

## Weak and repeated tests

Hold a run at a known step before you say what it must not have done, and show
in the same test that it does so when nobody stops it. Never accept two results
because the order is unknown.

Remove a test only when you can name the test that holds each of its rules, and
have seen that one fail without them. Noticing the same mistakes in
the audit is a hint and no proof. See
[Which tests notice which mistake](../../VERIFICATION.md#which-tests-notice-which-mistake).

## Faults, order and terminal sessions

To fail, stop or hold the release binary at one step, use the rules of
`tests/edges.py`. Order processes with its pauses, never with a delay, and give
every terminal session a limit. See
[Stopped and overlapping runs](../../VERIFICATION.md#stopped-and-overlapping-runs).

Never assert that something came in time. A Python test that waits by itself
uses `heard`, `until` or `exits` from `tests/case.py`, which raise `Waited`, and
then compares what came. The gate and the audit count only the comparison.

## Saved screens

When a screen changes on purpose, run `python3 tests/test_screens.py --write`
and read the difference in `tests/screens` like code. See
[Whole screens](../../VERIFICATION.md#whole-screens).

## Budgets

Change a budget in `tests/test_performance.py` only with new figures and a
reason. The current figures are under
[Work and memory of a scan](../../VERIFICATION.md#work-and-memory-of-a-scan).

The [workflow budgets](workflow-budgets.md) are separate. They are time goals for
`mise run check`, `mise run test`, the push check and the integration tests on one
Mac, and nothing waits for them.
