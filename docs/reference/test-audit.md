# Test audit

These are the last results of the audit in
[Which tests notice which mistake](../../VERIFICATION.md#which-tests-notice-which-mistake).
Write them again after a new run.

**These results are provisional.** They come from the first version of the audit,
which stopped after 31 of 149 mistakes on 25 December 2026, on `main` at 2666ddf.
All 31 are [probes](../../tools/audit/src/probes.blood). The other probes and the
96 mutants of the gate did not run, so nothing here speaks for them.

That version had a fault. It ran a program test only for mistakes in functions
that its profile showed, and 68 of 337 tests had no calls in theirs. Some of
these start Drift: they build their own library or end Drift by force. They ran
for no mistake. So a test that is missing in a list below may still notice the
mistake, and "noticed by native tests only" and "no assertion failed" can be too
high. It also gave three mutants of the gate to the wrong functions, but none of those
had run. The detections themselves stand, and the eight gaps below have evidence of
their own.

Many program tests have become native ones since then (#44). The
corrected audit starts from the beginning with those.

## What ran

| | |
| --- | --- |
| Native tests and proofs | 199, all passed without a mistake |
| Program tests | 337 of 338 passed without a mistake |
| Left out | `test_fuzz.Fuzz.test_only_a_return_by_itself_answers_the_question`, which reached its time limit |

| Result | Mistakes |
| --- | ---: |
| Noticed by native tests and program tests | 9 |
| Noticed by native tests only | 3 |
| Noticed by program tests only | 7 |
| No assertion failed | 12 |

## Mistakes that no assertion noticed

Eight were gaps. Each now has a native test that passes on the correct program
and fails at its own assertion with the mistake.

| Mistake | Test that notices it now |
| --- | --- |
| A small load loses its zero | the load keeps both of its decimals |
| A hard link that changed between two workers is accepted | a hard link has to be the same for every worker that met it |
| A file from yesterday is an old download | a download is old after ninety days |
| A synced `OneDrive-` folder is local | catalog metadata distinguishes personal media, cloud uncertainty and cache locations |
| The smallest cache is listed first | findings of one size are listed by path whatever order they came in |
| Build output in the Trash is offered | output of a project in the Trash stays there |
| An npm install of an older format is trusted | an install is known only when npm can bring back the same one |
| An npm package from another server is trusted | an install is known only when npm can bring back the same one |

The other four make no difference that a user can meet:

| Mistake | Why |
| --- | --- |
| A private key in build output is taken along | A second rule for names refuses it |
| A shared file in build output is taken along | The removal itself refuses a file with a second link |
| Tracked files in build output do not matter | Git no longer calls the folder ignored once it tracks a file in it |
| A scan starts nine workers | Only a setting for tests asks for more than eight. The probe is gone |

## Noticed by program tests only

Keep these assertions when a program test moves to a native one. The last three
tests were moved or rewritten in #44. With the same mistakes, their successors
pass on the unchanged source and fail with the mistake.

| Mistake | Tests |
| --- | --- |
| A cancelled scan is saved | `test_history.test_a_cancelled_scan_and_a_narrow_terminal` |
| A size that rounds up to ten tenths loses them | `test_screens.test_every_screen_is_the_reviewed_one` |
| A scan crosses into another volume | `test_bulk.test_apfs_and_per_entry_fallback`, `test_usage_workers.test_partial_oracle_across_lanes` |
| A scan reads files that are only online | the same two |
| An app that was read in part is complete | now native: apps in the cloud, in the state folder and behind links are not listed |
| A worktree without its way back is linked | now native: checkouts are named by real Git metadata and never by their path |
| Open files in build output do not matter | now `test_storage.test_a_file_that_another_program_holds_blocks_its_folder` |

## Tests to remove

None. No test has been shown to repeat another one, and too few mistakes have
run to look for one.

## Limits

- This run still compared the whole message of a failed native test. A message
  with a changing value, such as the free space, then counted as unsteady. The
  audit now compares only the place, so later runs can show more detections.
- The mistakes are chosen. They are no score for the rest of the source.
