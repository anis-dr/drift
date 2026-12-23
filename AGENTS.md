This is a Blood package (`package.blood` + `.blood` files).
Run `blood guide` for syntax/laws, `blood guide std` for typed stdlib signatures, and `blood guide list` for all topics.
Run `blood check` and `blood test` after edits (both auto-sync disk).

## Required verification

- Keep production code under `src/`, native tests and their fixtures in
  `tests/native/`, finite models and conformance adapters in `proofs/`,
  and Python CLI tests and helpers in `tests/`. Use `*_tests.blood` in
  `namespace drift` so private functions stay private and builds skip tests.
- For every change to cleanup, purge, Trash, undo or recovery rules, trace
  the affected checks from preview through confirmation, locked revalidation,
  journaling and the final rename. Keep the production decision shared by
  the CLI and proof adapter. Extend the independent specification and
  conformance coverage in the same change for every new or changed safety
  decision. Cover concrete filesystem and terminal behavior with disposable
  integration fixtures. Document changes to assumptions and graph sizes.
- Keep native `requires` for actual caller obligations. Express guarantees
  with `ensures` and keep expected refusals on ordinary control paths.
  Run `python3 tests/contracts.py` when changing contract enforcement.
- Run `scripts/verify-proofs` before pushing. All nine suites covering
  cleanup, recovery, protection, accounting, selection, alerts, retention,
  daemon lifecycle and forecasts must pass uncached exact exploration and conformance with
  `.Proved`. Preserve the cleanup negative control and its counterexample.
  Never substitute a filtered test run, cached verdict, sampling, a bounded
  search or an unknown result. Update the required names deliberately when
  adding or renaming proofs. See [VERIFICATION.md](VERIFICATION.md).
