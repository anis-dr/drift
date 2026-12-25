# Tests, mutants and fixtures

Mandatory rules for changes to tests and their data. The safety rules for
every test and the rules for mutants are in
[AGENTS.md](../../AGENTS.md#required-verification).
[Verification](../../VERIFICATION.md) describes what each suite covers.

## Processes and replaced answers

Program tests see the real processes of this account. Use apps that are not
running for positive cases, and pass process evidence through the production
checks.

Native tests can provide a layer for `ActivityInfo`, the clock or the file
system instead, as in `tests/native/effects_tests.blood`. Only `LiveActivity`
calls macOS. Never add a switch for tests to the program. See
[Controlled effects](../../VERIFICATION.md#controlled-effects).

A new test of a business rule is a native test. To ask a whole command, run it
in the test process with `drift` from `tests/native/commands_tests.blood`. Use
Python only for what that cannot show: the arguments, a terminal, a signal,
real processes or the release binary itself. Say in the pull request why a new
Python helper is needed. See
[Whole commands in native tests](../../VERIFICATION.md#whole-commands-in-native-tests).

## Generated and hostile input

Give generated tests a fixed seed and an oracle that shares no code with
production. Add every input that ever failed to `tests/fuzz_corpus.json`. See
[Generated cases](../../VERIFICATION.md#generated-cases) and
[Hostile input](../../VERIFICATION.md#hostile-input).

## Faults, order and terminal sessions

To fail, stop or hold the release binary at one step, use the rules of
`tests/edges.py`. Order processes with its pauses, never with a delay, and give
every terminal session a limit. See
[Stopped and overlapping runs](../../VERIFICATION.md#stopped-and-overlapping-runs).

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
