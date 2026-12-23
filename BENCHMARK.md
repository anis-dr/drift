# Time to a usable disk usage listing

How long after launching each analyzer can someone see a folder with a correct size and start navigating? Compare Drift Explore (`drift usage`) with the Go analyzer that `mo analyze` launches. This measures both interactive programs on one generated local tree, excluding menu navigation and the Mole shell launcher.

## Run on macOS

Use Python 3.10+ and release binaries. Check `uptime`, `sysctl -n hw.logicalcpu` and Activity Monitor first. Wait for builds, tests, indexing and other heavy jobs to finish. Keep the machine on the same power settings throughout. Use new output directories outside the repository.

```bash
python3 tests/test_benchmark_usage.py
python3 tests/benchmark_usage.py --smoke --output /private/tmp/usage-smoke
python3 tests/benchmark_usage.py --output /private/tmp/usage-results
```

The smoke check uses 192 files, one warmup and one trial per side per mode. It exits zero on success and deliberately leaves `valid` false. The ordinary run warms up each side once, then runs five serial Drift/Mole pairs, first in a PTY and then independently in JSON mode. Trial 0 is always excluded from statistics.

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
| `listing_s` | All six expected rows and the total match, with no scan in progress. The harness then sends only `q` and allows five seconds for exit. |
| `exit_s` | Process exit including shutdown. In a separate piped invocation this measures completion of `drift usage --json ROOT` or `analyze-go --json ROOT`. |
| `cpu_s`, `peak_rss_bytes` | User plus system CPU time and macOS peak resident bytes from `wait4` through process exit. These include shutdown and are not samples at the first row. |

Drift shows binary units and Mole shows decimal units. Screen checks allow one-decimal rounding. The reader handles the cursor movements and frame endings observed with Drift 3.0.0 and Mole 1.74.0. A changed UI may require updating the parser. Inspect a raw transcript if detection times out. A visible cursor is a proxy for interactivity. The benchmark does not enter folders or measure keystroke latency.

The harness independently counts files and directories and checks file allocation before and after the runs. JSON must match the root, all directory names, exact per-group bytes and total bytes. Drift must report a fresh complete allocated scan, matching logical sizes and no skips. Mole must report a complete directory scan with complete entries and the exact file count. Drift JSON has no recursive file count. These checks verify results, not the number of filesystem calls made internally. JSON and PTY are different operations. In particular Drift retains children for interactive browsing.

## Interpret the evidence

Keep `report.json` and the adjacent `.raw` transcripts together. Each run records its arguments, load averages, timestamps relative to launch, status and resource usage. The first failure or timeout stops the sequence and suppresses the summary. Inspect raw terminal bytes with a viewer that escapes control characters. Check `valid`, `failures`, `timeouts` and the final inventory comparison before using any results.

Lead with the median and range of `usable_s` for both sides, trial count, scale and versions. Report the full listing and JSON completion separately. Compare CPU seconds to elapsed seconds and logical core count as a utilization check. Check the Python observer’s own `observer_cpu_s` for saturation. Profile a separate, unreported run with Activity Monitor or Instruments. Tie any proposed limiter to measured stacks or I/O evidence. Treat the verdict as inconclusive if work differs, a side is untuned, load interferes or the limiter is unknown. A gap within run-to-run variation shows no measurable difference.

This fixture exercises nested, populated local folders. It excludes permissions failures, cloud placeholders, duplicate links, clones, mounted volumes and repeated application-cache hits. It cannot establish the cause of a wait at 20,454,824 inspected entries or predict home-directory latency. For a code change, repeat the same settings with each release build and keep both sets of evidence.

## Local result on 23 December 2026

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

The [interactive explorer](src/usage/browser.blood) waits for the full tree before drawing results. In all five Drift trials the first correct row arrived with the full listing. Mole showed usable results 0.27–0.40 seconds before its complete listing. In an untimed one-second sample of the same Drift workload, one scan thread handled the [directory walk](src/traversal/walk.blood). Of 621 samples on that thread, 297 were in `openat`, 144 in `fstatat`, 104 in `getattrlistat` for [clone checks](src/platform/clone.c) and 59 in directory enumeration. A separate half-scale Mole sample showed multiple threads opening and inspecting files. The observations point to serial metadata work and waiting for the full tree as constraints on Drift's first result here. They do not establish what caused a particular user's long scan.
