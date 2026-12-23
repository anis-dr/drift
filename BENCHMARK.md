# Drift 3.3 on-demand benchmarks

On this Mac the 10-million-entry tree took **29.12 s** to finish in
Storage and **30.69 s** in Explore. The first usable rows arrived in
**0.32 s** and **0.14 s** respectively. The earlier Drift build took
187.08 s and 134.84 s to finish. Mole Analyze took 56.96 s on Explore's
workload. These large-tree results are single observations.

The gains cost memory. Peak resident memory on the large Storage TUI rose
from 9.53 to 44.17 MiB. Explore used 23.06 MiB versus 18.30 MiB before.
Both used more process CPU in these terminal runs. Two workloads also
show slower results with the default settings. The worker and flat-folder
comparisons below isolate those cases.

## Environment and evidence

Measured 23 December 2026 on macOS 27.0.1, arm64, 10 logical cores, APFS,
140 columns × 32 rows, Blood 0.0.19 release builds. One-minute system load
at launch ranged from 6.1 to 56.4. The benchmark commands ran sequentially.
The machine was shared and worker counts adapt to load. Variability is
especially visible between repeat scans. Do not extrapolate ratios across
layouts or treat a single run as a speed guarantee.

| Executable | SHA-256 |
| --- | --- |
| Drift 3.0.0, 5131fa7 | `f582999bd389913843457a4dc04d7bbe1c400cecead8d894da935cc6b7b84685` |
| Drift 3.3.0, production source at 695c4cb | `2acaa1ea09e7180fe65a2ab169f02cdf0ae1cfc581c3fc40879a3841f9f4dec5` |
| Mole 1.74.0, analyze-go | `5cc3b65b30ff41930eb3f6736dad71e427fad424da2713496a93e1e10f7bf042` |

Seven reports cover 310 measured program launches including 20 warmups.
All passed fixture validation with zero failures and timeouts. Rechecking
the trees after each run confirmed the expected layout and sizes. Every
Drift 3.3 launch used current filesystem evidence. No earlier listing
was displayed. Machine-specific reports and raw terminal or JSON captures
are kept separately from source.

## Initial runs

Times are seconds unless marked otherwise. Values in parentheses are
minimum–maximum around the median. CPU and RSS pairs are terminal first,
JSON second. A dash indicates a measurement that does not apply.
`scan` is Storage and `usage` is Explore. Mole has no matching Storage
classification pass. Repeated trials rotate the launch order.

### 210,006 entries · two trials

| Work | Build | First row (s) | Full page (s) | JSON (s) | CPU s, TUI / JSON | Peak MiB, TUI / JSON | Quit ms |
| --- | --- | --- | --- | --- | --- | --- | --- |
| scan | 3.0 | 1.564 (1.473–1.655) | 1.564 (1.473–1.655) | 1.462 (1.446–1.479) | 1.38 / 1.31 | 9.26 / 8.78 | 1.6 |
| scan | 3.3 | 0.310 (0.249–0.371) | 0.732 (0.673–0.791) | 0.664 (0.664–0.664) | 2.78 / 2.74 | 13.34 / 12.62 | 1.0 |
| usage | 3.0 | 0.222 (0.178–0.267) | 0.749 (0.716–0.782) | 0.615 (0.546–0.683) | 3.64 / 3.33 | 26.56 / 11.27 | 6.4 |
| usage | 3.3 | 0.219 (0.206–0.233) | 1.202 (0.885–1.518) | 1.035 (1.017–1.054) | 2.44 / 2.47 | 25.02 / 10.68 | 4.6 |
| usage | Mole | 1.526 (1.408–1.643) | 1.761 (1.662–1.859) | 0.981 (0.896–1.065) | 7.18 / 4.23 | 24.66 / 20.63 | 20.0 |

### 1 million entries · one trial

| Work | Build | First row (s) | Full page (s) | JSON (s) | CPU s, TUI / JSON | Peak MiB, TUI / JSON | Quit ms |
| --- | --- | --- | --- | --- | --- | --- | --- |
| scan | 3.0 | 8.483 | 8.483 | 15.385 | 7.17 / 8.48 | 8.83 / 8.28 | 2.2 |
| scan | 3.3 | 0.083 | 2.548 | 2.273 | 9.75 / 8.62 | 15.59 / 14.61 | 1.1 |
| usage | 3.0 | 0.078 | 16.169 | 8.209 | 9.75 / 7.52 | 11.89 / 10.78 | 1.0 |
| usage | 3.3 | 0.070 | 2.330 | 2.610 | 9.66 / 10.79 | 18.20 / 14.94 | 2.4 |
| usage | Mole | 5.481 | 5.481 | 5.379 | 37.47 / 29.94 | 24.33 / 22.66 | 17.8 |

### 10 million entries · one trial

| Work | Build | First row (s) | Full page (s) | JSON (s) | CPU s, TUI / JSON | Peak MiB, TUI / JSON | Quit ms |
| --- | --- | --- | --- | --- | --- | --- | --- |
| scan | 3.0 | 187.080 | 187.080 | 176.506 | 87.18 / 89.45 | 9.53 / 9.27 | 1.0 |
| scan | 3.3 | 0.323 | 29.120 | 33.932 | 108.79 / 43.11 | 44.17 / 25.69 | 2.7 |
| usage | 3.0 | 1.616 | 134.837 | 146.393 | 94.60 / 97.24 | 18.30 / 15.50 | 2.8 |
| usage | 3.3 | 0.143 | 30.693 | 32.492 | 129.97 / 41.37 | 23.06 / 17.44 | 2.5 |
| usage | Mole | 56.964 | 56.964 | 49.157 | 355.33 / 326.00 | 42.23 / 40.83 | 12.9 |

### 100,000 direct files · one trial

| Work | Build | First row (s) | Full page (s) | JSON (s) | CPU s, TUI / JSON | Peak MiB, TUI / JSON | Quit ms |
| --- | --- | --- | --- | --- | --- | --- | --- |
| scan | 3.0 | — | 0.250 | 0.277 | 0.23 / 0.24 | 13.09 / 11.95 | 2.0 |
| scan | 3.3 | — | 0.309 | 0.251 | 0.61 / 0.56 | 29.27 / 28.34 | 1.0 |
| usage | 3.0 | 0.082 | 0.188 | 0.219 | 0.84 / 0.90 | 29.66 / 80.27 | 1.3 |
| usage | 3.3 | 0.154 | 0.254 | 0.264 | 0.58 / 0.54 | 47.05 / 86.84 | 2.5 |
| usage | Mole | 0.531 | 0.531 | 0.501 | 1.54 / 0.74 | 85.20 / 174.25 | 18.3 |

### Shared allocation · two trials

Storage charged 140 KiB of allocation. Explore charged 76 KiB after
recognizing the full clone. Both counted the linked inode once and the
sparse file at its logical length with no allocated blocks. These eight
entries provide a correctness check. Launch and repaint time dominate
these timings.

| Work | Build | First row (s) | Full page (s) | JSON (s) | CPU s, TUI / JSON | Peak MiB, TUI / JSON | Quit ms |
| --- | --- | --- | --- | --- | --- | --- | --- |
| scan | 3.0 | 0.021 (0.018–0.024) | 0.021 (0.018–0.024) | 0.021 (0.021–0.022) | 0.01 / 0.01 | 8.45 / 7.90 | 1.3 |
| scan | 3.3 | 0.069 (0.067–0.071) | 0.069 (0.067–0.071) | 0.012 (0.010–0.014) | 0.01 / 0.01 | 8.98 / 8.27 | 1.4 |
| usage | 3.0 | 0.033 (0.032–0.034) | 0.033 (0.032–0.034) | 0.010 (0.009–0.011) | 0.01 / 0.01 | 9.78 / 9.05 | 1.4 |
| usage | 3.3 | 0.036 (0.033–0.039) | 0.036 (0.033–0.039) | 0.009 (0.009–0.010) | 0.01 / 0.01 | 8.88 / 8.27 | 1.4 |

## Repeat scans

Times below are to completion. Each series used the trial count above.
The two 1M Drift builds both repeated the scan. Only the new build repeated
the 10M, original and direct layouts. The 10M Storage JSON repeats used
41.14 and 42.06 MiB peak RSS and 43.3 and 45.9 CPU seconds. No work was
reused between scans.

| Fixture | Build | Work | Unchanged TUI (s) | Changed TUI (s) | Unchanged JSON (s) | Changed JSON (s) |
| --- | --- | --- | --- | --- | --- | --- |
| original | 3.3 | scan | 0.706 (0.670–0.743) | 0.610 (0.610–0.610) | 0.599 (0.596–0.602) | 0.590 (0.584–0.595) |
| original | 3.3 | usage | 0.893 (0.734–1.052) | 0.854 (0.781–0.926) | 0.876 (0.839–0.913) | 0.796 (0.701–0.891) |
| 1m | 3.0 | scan | 16.189 | 16.097 | 16.031 | 15.890 |
| 1m | 3.0 | usage | 15.729 | 16.289 | 15.420 | 15.383 |
| 1m | 3.3 | scan | 1.812 | 1.813 | 2.365 | 2.361 |
| 1m | 3.3 | usage | 2.108 | 2.129 | 2.121 | 2.195 |
| 10m | 3.3 | scan | 46.530 | 54.661 | 44.713 | 44.538 |
| 10m | 3.3 | usage | 34.559 | 26.459 | 25.225 | 25.844 |
| direct | 3.3 | scan | 0.254 | 0.249 | 0.237 | 0.246 |
| direct | 3.3 | usage | 0.254 | 0.255 | 0.272 | 0.272 |
| sharing | 3.0 | scan | 0.025 (0.024–0.025) | — | 0.022 (0.020–0.023) | — |
| sharing | 3.0 | usage | 0.032 (0.032–0.032) | — | 0.012 (0.008–0.015) | — |
| sharing | 3.3 | scan | 0.068 (0.068–0.068) | — | 0.011 (0.010–0.012) | — |
| sharing | 3.3 | usage | 0.034 (0.034–0.034) | — | 0.010 (0.009–0.010) | — |

## Explore worker comparison

The separate 210,006-entry run interleaved five timed trials after one
warmup per mode and build. The six Drift configurations also opened the
archives folder in separate terminal launches. The worker suffix gives
the requested upper bound. The pool and available work can reduce it.

The default took 0.987 s for the full page versus 1.050 s before, but
JSON took 1.104 s versus 0.794 s. In the two-trial series above, even
the full page was slower. Worker limits and launch load matter. During
all five default JSON trials the one-minute load exceeded twice the core
count, so the scheduler selected a cap of two. The default spent 1.99
CPU seconds versus 4.94 previously. With `DRIFT_WORKERS=8`, JSON took
0.587 s and used 3.42 CPU seconds. This option favors throughput at the
expense of other work on this machine. These observations do not isolate
other processes or guarantee that eight workers are best elsewhere.

| Build | First row (s) | Full page (s) | JSON (s) | CPU s, TUI / JSON | Peak MiB, TUI / JSON | Drill ms | Drill RSS MiB |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 3.0 | 0.298 (0.250–0.344) | 1.050 (0.854–1.143) | 0.794 (0.735–1.218) | 4.82 / 4.94 | 26.11 / 11.34 | 2.4 (2.3–2.6) | 26.5 |
| 3.3 | 0.295 (0.167–0.455) | 0.987 (0.899–1.442) | 1.104 (0.951–2.120) | 2.80 / 1.99 | 24.86 / 9.95 | 2.4 (2.4–2.5) | 24.9 |
| drift-1 | 0.491 (0.466–0.730) | 2.320 (2.151–3.626) | 1.770 (1.730–2.018) | 2.04 / 1.63 | 23.84 / 9.11 | 2.5 (2.4–2.6) | 23.8 |
| drift-2 | 0.376 (0.370–0.394) | 1.381 (1.284–1.485) | 1.041 (0.911–1.310) | 2.46 / 1.91 | 24.73 / 9.86 | 2.4 (2.3–2.5) | 24.6 |
| drift-4 | 0.260 (0.177–0.276) | 1.024 (1.007–1.261) | 0.830 (0.719–1.104) | 2.94 / 2.45 | 24.75 / 10.73 | 2.4 (2.3–2.5) | 25.0 |
| drift-8 | 0.182 (0.130–0.243) | 0.829 (0.726–1.125) | 0.587 (0.495–0.770) | 3.76 / 3.42 | 26.05 / 11.92 | 2.4 (2.4–2.6) | 25.9 |
| Mole | 1.136 (0.914–1.686) | 1.399 (1.281–1.869) | 1.177 (0.973–1.331) | 7.45 / 5.32 | 25.98 / 19.64 | — | — |

## Why a flat directory can be slower

Five additional interleaved trials used the identical 3.3 executable
with its default metadata reader and with `DRIFT_METADATA=stat`. In this
layout the bulk reader reaches its 65,536-entry bound, discards its
partial enumeration and restarts with a fresh cursor. That protects
coverage when the fast path cannot finish. It costs an extra directory
pass and temporary memory. For this shape, forcing per-entry reads cut
Explore completion from 290 to 214 ms and peak RSS from 52.78 to 44.52 MiB.
The older build still used less memory. Storage has no matching findings
in this tree, so it shows a verified empty page.

| Work | Build | First row (s) | Full page (s) | JSON (s) | Peak MiB, TUI / JSON |
| --- | --- | --- | --- | --- | --- |
| scan | 3.0 | — | 0.252 (0.243–0.264) | 0.261 (0.252–0.279) | 12.38 / 12.70 |
| scan | 3.3 | — | 0.310 (0.253–0.375) | 0.261 (0.241–0.275) | 28.78 / 27.59 |
| scan | 3.3 stat | — | 0.193 (0.190–0.256) | 0.185 (0.151–0.198) | 13.52 / 12.36 |
| usage | 3.0 | 0.085 (0.083–0.086) | 0.216 (0.214–0.248) | 0.257 (0.237–0.273) | 29.64 / 80.33 |
| usage | 3.3 | 0.159 (0.155–0.192) | 0.290 (0.284–0.326) | 0.319 (0.296–0.324) | 52.78 / 87.08 |
| usage | 3.3 stat | 0.085 (0.082–0.116) | 0.214 (0.186–0.234) | 0.236 (0.210–0.250) | 44.52 / 79.77 |

## Reproduce the runs

Use an unmodified 5131fa7 release executable for `before` and the 3.3.0
release for `after`. Use absolute paths. Use the Homebrew `analyze-go`
executable directly for Mole. The harness supplies a private home and
state directory for every variant and trial, checks available storage and
validates the fixture before and after measurement. Use a non-root user
on local APFS. Each output directory must be new.

```bash
export BLOOD_CC=/usr/bin/clang
blood pkg fetch
blood build --release
before=/absolute/path/to/drift-5131fa7
after="$PWD/drift"
mole=/opt/homebrew/opt/mole/libexec/bin/analyze-go
out="$(mktemp -d /private/tmp/drift-results-XXXXXXXX)"
measure_drift_fixture() {
    label="$1"
    shift
    python3 tests/benchmark_scale.py --baseline "$before" --drift "$after" \
      --mole "$mole" --output "$out/$label" "$@"
}
measure_drift_fixture original --fixture original --trials 2 --repeat-candidate --timeout 180
measure_drift_fixture direct --fixture direct --repeat-candidate --timeout 180
measure_drift_fixture sharing --fixture sharing --trials 2 --repeat --timeout 60
measure_drift_fixture 1m --fixture skew --entries 1000000 --repeat --timeout 300
measure_drift_fixture 10m --fixture skew --entries 10000000 --repeat-candidate --timeout 900
python3 tests/benchmark_usage.py --baseline "$before" --drift "$after" --mole "$mole" \
  --batches 1000 --trials 5 --drilldown --timeout 120 --output "$out/workers"
python3 tests/benchmark_scale.py --baseline "$before" --drift "$after" \
  --fixture direct --trials 5 --compare-stat --timeout 180 --output "$out/direct-metadata"
```

The commands above create and remove temporary fixtures automatically.
For the two large runs here we prepared the same layouts separately with
`--prepare /private/tmp/drift-scale-NAME` and reused each with `--reuse`.
That mode retains the tree. Reuse only a private fixture created by this
harness. Ten million directory entries can take substantial time and
metadata space even when most files are empty. The harness keeps an
8 GiB reserve. The large run started with about 121 GiB available.

### Reading the measurements

- The initial launch of each series gets an empty home. Repeat launches
  use the same home. All current Drift results come from full walks.
  The timed terminal starts at process launch and ends at receipt of the
  first matching frame. A usable row needs a correct displayed size,
  a cursor, a matching root and interactive controls. A completed page
  needs the expected total and visible entries, with no scan in progress.
  An empty Storage result has no first row. A PTY can coalesce frames.
  The time from sending **q** after completion to exit is a separate metric.
- JSON time ends at process exit. The harness parses the output and checks
  paths, flags, sizes, counts and entries against independent fixture
  measurements. It rejects incomplete or reused results. PTY comparisons
  use displayed precision. Mole handles only equivalent Explore work.
- CPU is process user plus system seconds from `wait4`. Values can exceed
  wall time. Peak RSS is process peak resident memory in MiB including
  shutdown. Observer CPU and launch load are in the reports. The worker
  matrix measures Enter into `archives` in separate runs. RSS there is
  sampled with `ps`, distinct from process peak RSS.
- The original layout has 192,000 populated files and 18,006 directories
  under six branches with unequal sizes and depths. The 1M and 10M layouts
  put 95% of entries under one directory with 66 siblings. Files are empty
  apart from a sentinel in each leaf. The flat layout has 100,000 direct
  files. The sharing layout includes two directories, one sparse file,
  a hard link, a full APFS clone and independent data.
- The changed case appends 4 KiB to floor(entries / 100) existing files in
  adjacent leaves. This changes lengths, allocation and modification times.
  The harness restores lengths and checks the fixture again. The sharing
  layout has only an unchanged repeat. No run flushes the OS filesystem
  cache. Results describe this Mac under varying load, with no guarantee
  for a cold disk, another machine or a different directory shape.

Raw evidence consists of one `report.json` and a `.raw` transcript for
each launch in its output directory. Require `valid`, `unchanged`, zero
failures and zero timeouts before using a run. Inspect individual values
and load alongside medians. Reports and disposable trees stay out of Git.
