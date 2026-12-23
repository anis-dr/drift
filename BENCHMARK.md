# Time to a usable disk usage listing

How long after launching each analyzer can someone see a folder with a correct size and start navigating? Compare Drift Explore (`drift usage`) with the Go analyzer that `mo analyze` launches. This measures both interactive programs on one generated local tree, excluding menu navigation and the Mole shell launcher.

## Run on macOS

Use Python 3.10+ and release binaries. Check `uptime`, `sysctl -n hw.logicalcpu` and Activity Monitor first. Wait for builds, tests, indexing and other heavy jobs to finish. Keep the machine on the same power settings throughout. Use a new output directory outside version control.

```bash
python3 tests/test_benchmark_usage.py
python3 tests/benchmark_usage.py --smoke --output /private/tmp/usage-smoke
python3 tests/benchmark_usage.py --output /private/tmp/usage-results
```

The smoke check uses 192 files, one warmup and one trial per side per mode. It exits zero on success and deliberately leaves `valid` false. The ordinary run warms up each side once, then runs five serial Drift/Mole pairs, first in a PTY and then independently in JSON mode. Trial 0 is always excluded from statistics.

For the release comparison, keep a copy of the old executable before rebuilding. Pass it as `--baseline` to include the old binary, the new default, each of the four explicit worker limits and Mole. Runs are serial. The first variant rotates by one position each round. The matrix defaults to 1,000 batches. The optional `--drilldown` phase adds separate interactive Drift launches after the JSON phase.

```bash
python3 tests/benchmark_usage.py --baseline /private/tmp/drift-before --drift ./drift \
  --batches 1000 --trials 5 --timeout 120 --drilldown --output /private/tmp/usage-matrix
```

- The defaults are `drift` from PATH and `/opt/homebrew/opt/mole/libexec/bin/analyze-go`. Override with `--drift PATH` and `--mole PATH`. Supply `--mole-version VERSION` for a binary outside the Homebrew Cellar. The script reads Drift's version and records SHA-256 digests of both executables.
- `--batches 100` generates 19,200 files in 1,806 directories with 173,670,400 allocated bytes. Each batch adds a branch under each of six top-level groups, with one to three more directory levels and 32 files per branch. Random payloads occupy 4–24 KiB per file. The shape and sizes repeat across invocations. File contents vary.
- Choose 1–4,096 batches, `--trials` of at least 5 and a per-process `--timeout` in seconds (default 120, maximum 3,600). The preflight budgets 32 KiB per file plus an 8 GiB reserve. The script rechecks the reserve during creation. Larger scales can take substantial time and space to create and remove.
- There is no scan path argument. The script passes the absolute generated root under `/private/tmp` to both applications. Each launch gets a new disposable working directory, HOME, temp, XDG and Drift state paths, and a minimal environment. Only the generated tree is shared. This tests fresh application state with warm filesystem caches. It does not flush macOS caches or sandbox arbitrary executables. Use trusted binaries.

## What the clock measures

The monotonic clock starts just before process creation. Fixture generation, inventory, terminal setup and evidence writes are outside the clock. The PTY is 140 columns by 32 rows. Measurements use receipt of output bytes, so scheduling, terminal buffering and the observer's processing of earlier frames can affect them.

| Field | Event |
| --- | --- |
| `progress_s` | First observed measuring or scanning message. Absent if no such frame was observed. |
| `usable_s` | First screen with the requested path, selection cursor, quit control and at least one expected folder showing a percentage and correctly rounded size. A spinner or a list of pending names cannot qualify. |
| `listing_s` | All six expected rows and the total match, with no scan in progress. The ordinary PTY run then sends `q` and allows five seconds for exit. |
| `exit_s` | Process exit including shutdown. In a separate piped invocation this measures completion of `drift usage --json ROOT` or `analyze-go --json ROOT`. |
| `drilldown_s` | In separate Drift runs, elapsed time from sending Enter on `archives/` until its path, total, entry count and first page of correctly sized rows match. |
| `listing_rss_bytes`, `drilldown_rss_bytes` | Resident memory from macOS `ps` immediately before Enter and after validating the child page. Sampling happens outside the Enter interval. |
| `cpu_s`, `peak_rss_bytes` | User plus system CPU time and macOS peak resident bytes from `wait4` through process exit. These include shutdown and are not samples at the first row. |

Drift shows binary units and Mole shows decimal units. Screen checks allow one-decimal rounding. The reader handles the cursor movements and frame endings observed with Drift 3.0.0 and Mole 1.74.0. A changed UI may require updating the parser. Inspect a raw transcript if detection times out. A visible cursor is a proxy for interactivity. Only the separate drilldown phase enters a folder. The [PTY tests](tests/test_usage_workers.py) also exercise actual navigation before the root finishes.

The harness independently counts files and directories and checks file allocation before and after the runs. JSON must match the root, all directory names, exact per-group bytes and total bytes. Drift must report a fresh complete allocated scan, matching logical sizes and no skips. Mole must report a complete directory scan with complete entries and the exact file count. Drift JSON has no recursive file count. These checks verify results, not the number of filesystem calls made internally. JSON and PTY are different operations. Interactive Drift retains directory summaries and sharing evidence for later navigation. JSON can discard nested listings.

## Interpret the evidence

Keep `report.json` and the adjacent `.raw` transcripts together. Each run records its arguments, load averages, timestamps relative to launch, status and resource usage. The first failure or timeout stops the sequence and suppresses the summary. Inspect raw terminal bytes with a viewer that escapes control characters. Check `valid`, `failures`, `timeouts` and the final inventory comparison before using any results.

Lead with the median and range of `usable_s` for both sides, trial count, scale and versions. Report the full listing and JSON completion separately. Compare CPU seconds to elapsed seconds and logical core count as a utilization check. Check the Python observer’s own `observer_cpu_s` for saturation. Profile a separate, unreported run with Activity Monitor or Instruments. Tie any proposed limiter to measured stacks or I/O evidence. Treat the verdict as inconclusive if work differs, a side is untuned, load interferes or the limiter is unknown. A gap within run-to-run variation shows no measurable difference.

This fixture exercises nested, populated local folders. It excludes permissions failures, cloud placeholders, duplicate links, clones, mounted volumes and repeated application-cache hits. It cannot establish the cause of a wait at 20,454,824 inspected entries or predict home-directory latency. For a code change, repeat the same settings with each release build and keep both sets of evidence.

## Explore release comparison on 23 December 2026

Both Drift 3.0.0 release builds and Homebrew Mole 1.74.0 ran on the same 10-core Apple silicon Mac with macOS 27.0.1. The preserved executable came from `f05b58b` and the new build from `9e7d20e`. The two Drift SHA-256 prefixes were `b66f49a1b9df17ef` and `1cb8865ca28a3df4`. Mole’s was `5cc3b65b30ff4193`.

The matrix above ran against 192,000 files in 18,006 directories. Logical and allocated totals both equaled 1,736,704,000 bytes. All 120 launches passed, including 20 warmups, with zero failures or timeouts. The final inventory matched. Each cell gives the median and range of five timed trials.

| Build | First usable row, s | Full listing, s | JSON completion, s |
| --- | ---: | ---: | ---: |
| Drift f05b58b | 2.593 (2.292–2.727) | 2.593 (2.292–2.727) | 1.989 (1.771–2.435) |
| Drift default | 0.226 (0.225–0.257) | 0.709 (0.684–0.780) | 0.536 (0.527–0.581) |
| 1 worker | 0.441 (0.417–0.562) | 2.368 (2.319–2.752) | 1.794 (1.770–2.414) |
| 2 workers | 0.321 (0.297–0.345) | 1.140 (1.068–1.165) | 0.998 (0.985–1.059) |
| 4 workers | 0.201 (0.200–0.227) | 0.707 (0.683–0.755) | 0.685 (0.673–0.755) |
| 8 workers | 0.153 (0.152–0.177) | 0.540 (0.539–0.587) | 0.525 (0.516–0.592) |
| Mole 1.74.0 | 0.797 (0.764–0.897) | 0.933 (0.916–1.099) | 0.911 (0.906–0.955) |

### Interactive resource use

| Build | CPU time, s | Average cores | Peak RSS, MiB |
| --- | ---: | ---: | ---: |
| Drift f05b58b | 2.109 (2.066–2.126) | 0.80 (0.78–0.92) | 44.1 (44.0–45.0) |
| Drift default | 4.748 (4.623–4.963) | 6.68 (6.33–6.90) | 26.6 (25.6–27.0) |
| 1 worker | 1.882 (1.841–2.069) | 0.79 (0.75–0.79) | 24.1 (23.5–24.3) |
| 2 workers | 2.014 (1.822–2.041) | 1.74 (1.70–1.76) | 24.3 (23.9–24.9) |
| 4 workers | 2.477 (2.428–2.711) | 3.54 (3.48–3.57) | 25.4 (25.1–26.6) |
| 8 workers | 3.696 (3.596–3.712) | 6.61 (6.27–6.80) | 26.2 (25.8–26.9) |
| Mole 1.74.0 | 6.505 (6.284–6.676) | 6.83 (5.62–7.02) | 24.3 (23.6–25.2) |

### JSON resource use

| Build | CPU time, s | Average cores | Peak RSS, MiB |
| --- | ---: | ---: | ---: |
| Drift f05b58b | 1.680 (1.579–1.899) | 0.84 (0.78–0.89) | 8.5 (8.4–8.6) |
| Drift default | 3.711 (3.661–3.815) | 6.92 (6.56–6.95) | 11.5 (11.2–11.5) |
| 1 worker | 1.619 (1.605–1.875) | 0.90 (0.73–0.91) | 9.0 (9.0–9.1) |
| 2 workers | 1.809 (1.789–1.958) | 1.82 (1.77–1.85) | 9.7 (9.6–9.9) |
| 4 workers | 2.443 (2.406–2.767) | 3.58 (3.56–3.66) | 10.4 (10.3–10.5) |
| 8 workers | 3.601 (3.566–3.822) | 6.85 (6.45–7.00) | 11.3 (11.2–11.6) |
| Mole 1.74.0 | 4.966 (4.891–5.037) | 5.42 (5.28–5.45) | 19.0 (18.7–19.6) |

### Opening a folder

| Build | Enter to listing, ms | Root RSS, MiB | Child RSS, MiB |
| --- | ---: | ---: | ---: |
| Drift f05b58b | 1.37 (1.35–1.46) | 44.1 (43.9–44.7) | 44.2 (44.0–44.7) |
| Drift default | 2.43 (2.37–2.48) | 26.5 (25.8–27.0) | 26.6 (25.8–27.1) |
| 1 worker | 2.36 (2.30–2.46) | 23.8 (23.7–24.4) | 24.0 (23.8–24.5) |
| 2 workers | 2.48 (2.34–2.55) | 25.3 (24.7–25.5) | 25.3 (24.8–25.6) |
| 4 workers | 2.37 (2.31–2.45) | 26.3 (25.0–26.7) | 26.4 (25.0–26.7) |
| 8 workers | 2.40 (2.32–2.42) | 26.3 (25.6–27.4) | 26.4 (25.7–27.5) |

The six top-level folders each have 1,000 subdirectories and no direct files. The drilldown verifies the first 23 rows, the count and the total for `archives/`. It measures a folder whose directory summaries were already available. A page containing many direct files has to reload their metadata and can take longer. The measurements exclude moving the cursor to the common target.

A separate PTY check exercised the file-loading path. One folder contained
4,096 direct files of 4 KiB each, with fresh random content and no children.
The same two Drift builds alternated launch order for a warmup and five
timed trials each. The observer required the correct path, total, count,
selection and sizes on the first 23 rows before recording completion.
The fixture inventory matched before and after all 12 launches.

| Build | Enter to listing, ms | Root RSS, MiB | Child RSS, MiB |
| --- | ---: | ---: | ---: |
| Drift f05b58b | 0.73 (0.69–0.80) | 9.2 (9.2–9.3) | 9.4 (9.3–9.4) |
| Drift default | 17.91 (16.82–19.05) | 10.0 (9.8–10.0) | 10.5 (10.5–10.7) |

Here the older build already held every file at the root screen. The new
one reread direct file metadata on Enter. That added about 17 ms and the
small tree used more memory with workers. The memory benefit on the
210,006-entry tree came from avoiding retained leaves across many folders.

### Interpretation

One-minute load across measured launches ranged from 11.1 to 17.0 with a median of 14.2. No builds or other project tests overlapped timed trials. The PTY observer used at most 1.1% of one core. CPU seconds divided by wall seconds estimate average occupied cores across the whole process. They do not count worker threads.

The [scheduler](src/usage/parallel.blood) shares a fixed budget across levels. On this shape the default gives two top-level folders four lanes each, so all eight can work despite there being only six root entries. Completed folders become navigable independently. The default and explicit eight-worker runs use the same limit in separate trial slots. Their variation is a useful check on timing noise. One dominant branch, a narrower tree or slow directory reads can leave lanes idle.

The eight-worker default favors latency. It had a shorter JSON time than four workers, and the explicit eight-worker run completed the full listing sooner. The default’s full listing overlapped the four-worker range. Rotation changes the starting position but often leaves the same predecessor, so load and ordering may explain part of the gap between identical settings. Four workers are a reasonable choice when CPU time matters.

Compared with the preserved binary, the default cut median time to the first row from 2.593 s to 0.226 s, and interactive peak RSS from 44.1 to 26.6 MiB. Even one worker exposed a completed folder well before the full listing. The default used more CPU time, and JSON peak RSS rose from 8.5 to 11.5 MiB. Opening the measured folder took about 1 ms longer. Mole used slightly less interactive peak memory than the new default. These results describe this fixture under warm filesystem caches. They do not predict latency on a particular home directory.

## Earlier serial measurement on 23 December 2026

Mole displayed the first usable row sooner on this generated tree. Drift displayed its progress message sooner and used less CPU time. The test ran on a 10-core Apple silicon Mac with macOS 27.0.1. The release build of Drift 3.0.0 ran `usage ROOT` and Homebrew Mole 1.74.0 ran `analyze-go ROOT`. JSON runs added `--json` before the root.

```bash
python3 tests/benchmark_usage.py --drift ./drift --batches 1000 --trials 5 --timeout 120 --output /private/tmp/usage-210006
```

The fixture held 192,000 files and 18,006 directories. File lengths and allocated blocks both summed to 1,736,704,000 bytes. All 24 runs passed, including four warmups. There were no timeouts. The final inventory matched the initial inventory. Each cell gives the median and range of five measured runs.

| Measurement | Drift | Mole |
| --- | ---: | ---: |
| First progress, ms | 8.2 (7.6–8.5) | 48.2 (46.9–49.1) |
| First usable listing, s | 2.653 (2.593–2.901) | 0.900 (0.897–1.013) |
| Full listing, s | 2.653 (2.593–2.901) | 1.215 (1.165–1.365) |
| Interactive CPU, s | 2.148 (2.098–2.484) | 8.122 (7.885–8.366) |
| Interactive peak RSS, MiB | 44.0 (44.0–44.2) | 24.2 (23.3–25.0) |
| JSON completion, s | 2.300 (2.147–2.720) | 0.915 (0.910–1.096) |
| JSON CPU, s | 1.680 (1.674–2.115) | 4.894 (4.865–5.913) |
| JSON peak RSS, MiB | 8.4 (8.4–8.5) | 19.0 (19.0–19.4) |

One-minute load averages fell from about 27 to 17 during the trials after earlier builds. No project tests or builds ran during measurement. The observer used at most 1.2% of one core per measured interactive run. Drift averaged 0.81 cores and Mole 6.59 cores at the median of the per-run CPU-to-wall ratios. Both fit within the 10 available cores. The byte count describes the fixture. It cannot be used to calculate read bandwidth.

The earlier [interactive explorer](src/usage/browser.blood) waited for the full tree before drawing results. In all five Drift trials the first correct row arrived with the full listing. Mole showed usable results 0.27–0.40 seconds before its complete listing. In an untimed one-second sample of the same Drift workload, one scan thread handled the [directory walk](src/traversal/walk.blood). Of 621 samples on that thread, 297 were in `openat`, 144 in `fstatat`, 104 in `getattrlistat` for [clone checks](src/platform/clone.c) and 59 in directory enumeration. A separate half-scale Mole sample showed multiple threads opening and inspecting files. The observations point to serial metadata work and waiting for the full tree as constraints on Drift's first result here. They do not establish what caused a particular user's long scan.
