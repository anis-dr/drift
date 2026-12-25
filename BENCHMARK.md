# Benchmarks

On this Mac the 10-million-entry tree took **26.53 s** to finish in
Storage and **25.61 s** in Explore. The first usable rows arrived in
**0.26 s** and **0.12 s** respectively. The earlier Drift build took
130.62 s and 126.80 s to finish. Mole Analyze took 52.46 s on Explore's
workload. These large-tree results are single observations.

This page records the measurements for Drift 3.3, and what ranking and scan
history added to Analyze in 3.4 and 3.5. Drift chose up to eight workers by itself
in all of them. It now [chooses at most four](#number-of-workers). The budgets that every
release must meet are in
[Work and memory of a scan](VERIFICATION.md#work-and-memory-of-a-scan).

- [Environment and evidence](#environment-and-evidence)
- Results: [initial runs](#initial-runs), [repeat scans](#repeat-scans),
  [Explore workers](#explore-worker-comparison),
  [flat directories](#flat-directory-reader-choice),
  [ranking and scan history](#ranking-and-scan-history) and the
  [number of workers](#number-of-workers), with the current choice
- [Reproduce the runs](#reproduce-the-runs) and
  [read the measurements](#reading-the-measurements)

The gains cost memory. Peak resident memory on the large Storage TUI rose
from 9.41 to 39.16 MiB. Explore used 23.23 MiB versus 17.53 MiB before.
Both used more process CPU in these terminal runs. On the smaller
mixed tree the defaults traded some throughput for less CPU. The tiny
sharing fixture also shows the cost of the Storage repaint interval.

## Environment and evidence

Measured 23 December 2026 on macOS 27.0.1, arm64, 10 logical cores, APFS,
140 columns × 32 rows, Blood 0.0.19 release builds. One-minute system load
at launch ranged from 4.3 to 26.9. The benchmark commands ran sequentially.
The machine was shared and worker counts adapt to load. Variability is
especially visible between repeat scans. Do not extrapolate ratios across
layouts or treat a single run as a speed guarantee.

| Executable | SHA-256 |
| --- | --- |
| Drift 3.0.0, 5131fa7 | `f582999bd389913843457a4dc04d7bbe1c400cecead8d894da935cc6b7b84685` |
| Drift 3.3.0, production source at b525bf6 | `b27c7405871b74521ac5c3cba238b0be6c75bfcabfb61147dd661c595a5dd370` |
| Mole 1.74.0, analyze-go | `5cc3b65b30ff41930eb3f6736dad71e427fad424da2713496a93e1e10f7bf042` |

Seven reports cover 310 measured program launches including 20 warmups.
All passed fixture validation with zero failures and timeouts. Rechecking
the trees after each run confirmed the expected layout and sizes. Every
Drift 3.3 launch used current filesystem evidence. No earlier listing
was displayed. Machine-specific reports and raw terminal or JSON captures
are kept separately from source.

These timings predate the subsequent Explore focus fix for metric changes
and parent navigation. The fix was checked with terminal regressions.
The large fixtures were not timed again.

## Initial runs

Times are seconds unless marked otherwise. Values in parentheses are
minimum–maximum around the median. CPU and RSS pairs are terminal first,
JSON second. A dash indicates a measurement that does not apply.
`scan` is Storage and `usage` is Explore. Mole has no matching Storage
classification pass. Repeated trials rotate the launch order.

### 210,006 entries · two trials

| Work | Build | First row (s) | Full page (s) | JSON (s) | CPU s, TUI / JSON | Peak MiB, TUI / JSON | Quit ms |
| --- | --- | --- | --- | --- | --- | --- | --- |
| scan | 3.0 | 1.681 (1.540–1.823) | 1.681 (1.540–1.823) | 1.649 (1.545–1.754) | 1.49 / 1.46 | 9.21 / 8.81 | 2.3 |
| scan | 3.3 | 0.369 (0.369–0.369) | 0.700 (0.670–0.730) | 0.772 (0.695–0.850) | 2.31 / 2.53 | 11.71 / 11.34 | 2.4 |
| usage | 3.0 | 0.221 (0.153–0.290) | 0.754 (0.564–0.944) | 0.619 (0.528–0.711) | 3.87 / 3.75 | 26.26 / 11.43 | 3.6 |
| usage | 3.3 | 0.166 (0.153–0.180) | 0.638 (0.564–0.712) | 0.673 (0.663–0.683) | 3.46 / 2.33 | 26.76 / 10.85 | 3.2 |
| usage | Mole | 1.114 (0.864–1.365) | 1.374 (1.048–1.700) | 0.951 (0.888–1.015) | 7.10 / 4.96 | 26.48 / 19.13 | 19.6 |

### 1 million entries · one trial

| Work | Build | First row (s) | Full page (s) | JSON (s) | CPU s, TUI / JSON | Peak MiB, TUI / JSON | Quit ms |
| --- | --- | --- | --- | --- | --- | --- | --- |
| scan | 3.0 | 7.192 | 7.192 | 6.712 | 6.97 / 6.52 | 8.78 / 8.31 | 0.8 |
| scan | 3.3 | 0.079 | 1.703 | 1.676 | 3.70 / 3.47 | 14.91 / 14.17 | 2.6 |
| usage | 3.0 | 0.071 | 6.710 | 6.363 | 7.91 / 6.54 | 11.69 / 10.52 | 2.6 |
| usage | 3.3 | 0.044 | 1.946 | 1.936 | 13.35 / 13.19 | 16.73 / 16.03 | 2.7 |
| usage | Mole | 5.448 | 5.448 | 4.682 | 37.93 / 31.32 | 24.88 / 22.83 | 20.0 |

### 10 million entries · one trial

| Work | Build | First row (s) | Full page (s) | JSON (s) | CPU s, TUI / JSON | Peak MiB, TUI / JSON | Quit ms |
| --- | --- | --- | --- | --- | --- | --- | --- |
| scan | 3.0 | 130.620 | 130.620 | 130.206 | 81.67 / 81.21 | 9.41 / 9.00 | 2.3 |
| scan | 3.3 | 0.261 | 26.533 | 26.610 | 113.26 / 113.52 | 39.16 / 37.80 | 2.8 |
| usage | 3.0 | 1.530 | 126.795 | 128.164 | 89.66 / 93.41 | 17.53 / 13.89 | 2.7 |
| usage | 3.3 | 0.120 | 25.613 | 25.719 | 110.52 / 111.02 | 23.23 / 20.36 | 3.1 |
| usage | Mole | 52.465 | 52.465 | 48.843 | 360.11 / 321.77 | 42.22 / 40.44 | 15.0 |

### 100,000 direct files · one trial

| Work | Build | First row (s) | Full page (s) | JSON (s) | CPU s, TUI / JSON | Peak MiB, TUI / JSON | Quit ms |
| --- | --- | --- | --- | --- | --- | --- | --- |
| scan | 3.0 | — | 0.260 | 0.260 | 0.24 / 0.23 | 13.12 / 11.98 | 0.7 |
| scan | 3.3 | — | 0.195 | 0.170 | 0.85 / 0.89 | 13.86 / 12.66 | 2.5 |
| usage | 3.0 | 0.083 | 0.187 | 0.223 | 0.84 / 0.88 | 29.70 / 79.98 | 2.7 |
| usage | 3.3 | 0.084 | 0.192 | 0.200 | 0.92 / 0.93 | 46.14 / 79.58 | 3.4 |
| usage | Mole | 0.597 | 0.597 | 0.514 | 1.57 / 0.72 | 86.06 / 158.94 | 19.7 |

### Shared allocation · two trials

Storage charged 140 KiB of allocation. Explore charged 76 KiB after
recognizing the full clone. Both counted the linked inode once and the
sparse file at its logical length with no allocated blocks. These eight
entries provide a correctness check. Launch and repaint time dominate
these timings.

| Work | Build | First row (s) | Full page (s) | JSON (s) | CPU s, TUI / JSON | Peak MiB, TUI / JSON | Quit ms |
| --- | --- | --- | --- | --- | --- | --- | --- |
| scan | 3.0 | 0.020 (0.019–0.021) | 0.020 (0.019–0.021) | 0.026 (0.021–0.030) | 0.01 / 0.01 | 8.48 / 7.92 | 0.7 |
| scan | 3.3 | 0.069 (0.069–0.070) | 0.069 (0.069–0.070) | 0.011 (0.011–0.011) | 0.01 / 0.01 | 8.96 / 8.29 | 2.4 |
| usage | 3.0 | 0.035 (0.033–0.037) | 0.035 (0.033–0.037) | 0.010 (0.009–0.011) | 0.01 / 0.01 | 9.73 / 9.04 | 2.5 |
| usage | 3.3 | 0.033 (0.033–0.033) | 0.033 (0.033–0.033) | 0.011 (0.009–0.012) | 0.01 / 0.01 | 8.80 / 8.20 | 2.7 |

## Repeat scans

Times below are to completion. Each series used the trial count above.
The two 1M Drift builds both repeated the scan. Only the new build repeated
the 10M, original and direct layouts. The 10M Storage JSON repeats used
40.0 and 42.5 MiB peak RSS and 45.5 and 47.7 CPU seconds. No work was
reused between scans.

| Fixture | Build | Work | Unchanged TUI (s) | Changed TUI (s) | Unchanged JSON (s) | Changed JSON (s) |
| --- | --- | --- | --- | --- | --- | --- |
| original | 3.3 | scan | 0.669 (0.669–0.670) | 0.700 (0.669–0.731) | 0.674 (0.639–0.710) | 0.739 (0.729–0.750) |
| original | 3.3 | usage | 0.613 (0.540–0.686) | 0.613 (0.491–0.734) | 0.637 (0.608–0.667) | 0.624 (0.622–0.627) |
| 1m | 3.0 | scan | 7.209 | 7.070 | 7.133 | 7.221 |
| 1m | 3.0 | usage | 6.696 | 7.136 | 6.595 | 6.908 |
| 1m | 3.3 | scan | 1.692 | 1.631 | 1.622 | 1.602 |
| 1m | 3.3 | usage | 2.074 | 1.912 | 2.036 | 1.473 |
| 10m | 3.3 | scan | 43.393 | 43.518 | 43.346 | 44.068 |
| 10m | 3.3 | usage | 24.908 | 24.415 | 25.004 | 24.652 |
| direct | 3.3 | scan | 0.188 | 0.196 | 0.182 | 0.175 |
| direct | 3.3 | usage | 0.199 | 0.220 | 0.206 | 0.214 |
| sharing | 3.0 | scan | 0.020 (0.018–0.021) | — | 0.025 (0.021–0.030) | — |
| sharing | 3.0 | usage | 0.035 (0.034–0.035) | — | 0.011 (0.011–0.011) | — |
| sharing | 3.3 | scan | 0.069 (0.068–0.069) | — | 0.010 (0.009–0.012) | — |
| sharing | 3.3 | usage | 0.036 (0.033–0.039) | — | 0.010 (0.010–0.010) | — |

## Explore worker comparison

The separate 210,006-entry run interleaved five timed trials after one
warmup per mode and build. The six Drift configurations also opened the
archives folder in separate terminal launches. The worker suffix gives
the requested upper bound. The pool and available work can reduce it.

The default took 1.109 s for the full page versus 0.872 s before and
0.741 s for JSON versus 0.593 s. The two-trial series above had a faster
page but also slower JSON. Load exceeded twice the core count for four
of five default terminal trials, which limits the scheduler to two workers.
The terminal used 2.09 CPU seconds versus 4.70 before. With
`DRIFT_WORKERS=8`, the page took 0.636 s and used 3.43 CPU seconds.
The explicit override favors throughput at the expense of other work on
this machine. These results do not guarantee that eight workers are best
elsewhere.

| Build | First row (s) | Full page (s) | JSON (s) | CPU s, TUI / JSON | Peak MiB, TUI / JSON | Drill ms | Drill RSS MiB |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 3.0 | 0.254 (0.224–0.268) | 0.872 (0.781–0.907) | 0.593 (0.572–0.674) | 4.70 / 3.85 | 26.19 / 11.28 | 2.4 (2.4–2.5) | 26.2 |
| 3.3 | 0.297 (0.242–0.315) | 1.109 (0.796–1.249) | 0.741 (0.718–1.014) | 2.09 / 2.55 | 24.66 / 10.52 | 2.5 (2.4–2.6) | 25.4 |
| drift-1 | 0.394 (0.392–0.426) | 1.788 (1.741–1.917) | 1.748 (1.720–1.962) | 1.68 / 1.63 | 23.58 / 9.16 | 2.5 (2.4–2.5) | 23.6 |
| drift-2 | 0.273 (0.252–0.321) | 1.019 (0.999–1.116) | 1.039 (0.996–1.101) | 1.87 / 1.90 | 24.83 / 10.00 | 2.4 (2.4–2.5) | 25.1 |
| drift-4 | 0.225 (0.224–0.228) | 0.735 (0.731–0.780) | 0.721 (0.703–0.774) | 2.55 / 2.53 | 25.23 / 10.75 | 2.4 (2.4–2.5) | 25.6 |
| drift-8 | 0.153 (0.105–0.179) | 0.636 (0.515–0.689) | 0.577 (0.504–0.690) | 3.43 / 3.41 | 26.81 / 11.94 | 2.4 (2.4–2.6) | 26.5 |
| Mole | 1.064 (0.964–1.330) | 1.348 (1.249–1.498) | 0.949 (0.940–1.077) | 8.08 / 4.93 | 24.58 / 19.17 | — | — |

## Flat directory reader choice

An earlier candidate discarded a partial bulk read of a 100,000-file
directory and started over. It took 290 ms to finish Explore versus
214 ms forcing per-entry reads on that build. The corrected reader uses
directory length as an APFS hint to choose per-entry reads up front on
very wide folders. A low estimate caps retained observations at 65,536
and keeps reading names. Later files use no-follow lookups. Only a failed
bulk read or invalid response requires restarting on a fresh cursor.

Five interleaved trials on the corrected build measured 183 ms by default
and 184 ms forcing `DRIFT_METADATA=stat`. Peak terminal memory still
exceeded 3.0 by 14.55 MiB. Storage has no matching findings in this tree,
so it shows a verified empty page.

| Work | Build | First row (s) | Full page (s) | JSON (s) | Peak MiB, TUI / JSON |
| --- | --- | --- | --- | --- | --- |
| scan | 3.0 | — | 0.249 (0.243–0.253) | 0.252 (0.242–0.267) | 12.33 / 11.95 |
| scan | 3.3 | — | 0.193 (0.189–0.195) | 0.165 (0.157–0.184) | 12.89 / 12.27 |
| scan | 3.3 stat | — | 0.190 (0.189–0.193) | 0.172 (0.166–0.186) | 12.80 / 12.25 |
| usage | 3.0 | 0.083 (0.082–0.084) | 0.187 (0.187–0.188) | 0.212 (0.207–0.218) | 28.59 / 79.58 |
| usage | 3.3 | 0.081 (0.081–0.084) | 0.183 (0.183–0.186) | 0.195 (0.195–0.208) | 43.14 / 78.97 |
| usage | 3.3 stat | 0.082 (0.081–0.094) | 0.184 (0.182–0.195) | 0.194 (0.181–0.207) | 40.81 / 78.92 |

## Ranking and scan history

Neither ranking (3.4) nor scan history (3.5) made a scan measurably slower.
Both cost memory. A saved scan took 405 kB for 210,006 entries and 42 kB for
1 million, because most files in the large tree are empty.

Measured 25 December 2026 on the same Mac with Analyze, 12 trials per variant
on the small tree and 10 on the large one, after one warmup. The variants
took turns. The tables show scans with four workers. For the small tree these
are the 9 or 10 trials that started at a load of 10 or more, where Drift
chooses four. For the large tree `DRIFT_USAGE_WORKERS=4` was set. Values are
medians with minimum–maximum. Every variant found the same total.

### 210,006 entries

| Analyze | First row (s) | Full page (s) | JSON (s) | CPU s, TUI / JSON | Peak MiB, TUI / JSON |
| --- | --- | --- | --- | --- | --- |
| 3.3 | 0.201 (0.152–0.226) | 0.755 (0.731–0.877) | 0.741 (0.725–0.796) | 2.59 / 2.59 | 25.5 / 11.0 |
| 3.4 | 0.225 (0.153–0.273) | 0.755 (0.731–0.876) | 0.749 (0.729–0.860) | 2.62 / 2.66 | 41.2 / 23.1 |
| 3.5, `--no-history` | 0.225 (0.225–0.250) | 0.757 (0.733–0.878) | 0.749 (0.740–0.870) | 2.64 / 2.59 | 41.9 / 23.6 |
| 3.5, first scan | 0.225 (0.153–0.225) | 0.772 (0.768–0.821) | 0.766 (0.741–0.893) | 2.64 / 2.62 | 42.5 / 25.3 |
| 3.5, compared with an earlier scan | 0.224 (0.153–0.225) | 0.773 (0.746–0.897) | 0.753 (0.734–0.881) | 2.63 / 2.59 | 48.9 / 29.2 |

### 1 million entries

| Analyze | First row (s) | Full page (s) | JSON (s) | CPU s, TUI / JSON | Peak MiB, TUI / JSON |
| --- | --- | --- | --- | --- | --- |
| 3.3 | 0.033 (0.032–0.034) | 1.524 (1.499–1.764) | 1.507 (1.466–1.668) | 4.67 / 4.65 | 13.4 / 12.4 |
| 3.4 | 0.129 (0.129–0.130) | 1.524 (1.500–1.669) | 1.527 (1.486–1.724) | 4.73 / 4.70 | 13.9 / 13.3 |
| 3.5, `--no-history` | 0.129 (0.129–0.130) | 1.525 (1.501–1.669) | 1.503 (1.466–2.148) | 4.74 / 4.63 | 14.3 / 13.3 |
| 3.5, first scan | 0.129 (0.129–0.129) | 1.535 (1.511–1.656) | 1.531 (1.516–1.690) | 4.70 / 4.69 | 14.5 / 13.8 |
| 3.5, compared with an earlier scan | 0.129 (0.129–0.129) | 1.548 (1.512–1.878) | 1.515 (1.496–1.654) | 4.76 / 4.65 | 15.0 / 13.4 |

- The earlier scan was of the same unchanged tree. Comparing trees that differ
  was not timed.
- The first row of 3.3 is a row of the file tree. Since 3.4 it is a row of the
  ranking.
- The disk cache was warm in every run.

### Number of workers

Drift chooses the number of workers once, from the load at launch: four, or two
from twice the number of cores, here 10. `DRIFT_WORKERS` sets 1 to 8 instead.

Until the cap of 25 December 2026, Drift chose eight below the number of cores and four
from there up to twice that number.

#### Before and after the cap

A tree of 1 million files is scanned 22 to 24% sooner than before on an idle Mac. A
tree like a home folder takes 0.09 to 0.14 s longer, for 36 to 40% less CPU time.
Every variant gave the same JSON for each command, apart from the time of the scan.

These are medians of 8 trials after one warmup, with the disk cache warm, on
25 December 2026. Each cell has the time and the CPU time in seconds. The variants
took turns. The programs were told a load of 0, or of 40 for the last column, so the
real load of 8 to 13 did not decide. The home tree has a `package.json` in each of
its 12 projects.

| Tree and command | Before, idle | Now, idle | Now, `DRIFT_WORKERS=8` | Now, very busy |
| --- | --- | --- | --- | --- |
| Home, Analyze | 1.03 / 6.8 | 1.14 / 4.1 | 1.04 / 6.7 | 1.60 / 2.9 |
| Home, Purge | 0.97 / 6.2 | 1.11 / 3.9 | 0.99 / 6.0 | 1.58 / 2.9 |
| Home, Clean of one project path | 0.98 / 6.2 | 1.10 / 3.9 | 0.94 / 6.1 | 1.55 / 2.8 |
| Home, Storage | 1.02 / 6.2 | 1.11 / 3.9 | 0.97 / 6.2 | 1.56 / 2.9 |
| Home, Review | 1.03 / 6.3 | 1.13 / 3.9 | 0.96 / 6.2 | 1.67 / 3.0 |
| 1 million files, Analyze | 2.08 / 13.6 | 1.59 / 4.7 | 2.09 / 13.5 | 1.89 / 3.6 |
| 1 million files, Purge | 1.96 / 4.1 | 1.52 / 5.8 | 1.95 / 4.0 | 1.94 / 3.7 |
| 1 million files, Storage | 1.98 / 4.1 | 1.53 / 5.7 | 1.94 / 4.0 | 1.96 / 3.7 |

- Purge found 12 artifacts in the home tree and none in the large one, where its
  time is that of the scan alone.
- Purge and Storage of the large tree now need about 40% more CPU time while they
  end sooner.
- Clean of one project path is `drift clean PATH --kind project --dry-run`. Clean's
  own jobs do not use this scan.
- The terminal views were not timed.
- Before is 0b91c47, SHA-256 `b0838b5cf1d99296db9a34a6f889be1ab336c07d8eeca379a6e3a39b136beceb`,
  and now `2c0ada957c3bfb233448c269948fd1a38ccd51c2aa7ab78cf2207675d899335a`.

#### Measurements that led to the cap

The default in this and the next two sections is the earlier choice of up to eight.
On large trees eight are slower than four. With a warm disk cache Analyze also
needs about three times the CPU time.

These are medians of 8 trials per count after one warmup, for Analyze with JSON
and `--no-history` on `main` at 28a5584. Each cell has the time and the CPU time
in seconds. The counts took turns, and `DRIFT_WORKERS` set them.

| Tree | Default | 2 | 4 | 6 | 8 |
| --- | --- | --- | --- | --- | --- |
| 1 million files, about 1,000 in a folder | 2.30 / 15.7 | 1.86 / 3.5 | 1.54 / 4.7 | 2.06 / 10.3 | 2.30 / 15.7 |
| 986,200 files, 100 in a folder | 1.81 / 9.5 | 2.06 / 3.6 | 1.60 / 4.5 | 1.75 / 8.0 | 1.81 / 12.1 |
| 330,322 files, shaped like a home folder | 0.94 / 5.6 | 1.55 / 2.8 | 1.04 / 3.7 | 0.91 / 4.5 | 0.88 / 5.4 |
| 192,000 files, 32 in a folder | 0.62 / 4.3 | 1.04 / 1.9 | 0.78 / 2.7 | 0.70 / 3.5 | 0.67 / 4.3 |
| 100,000 files in one folder | 0.18 / 0.9 | 0.20 / 0.3 | 0.17 / 0.5 | 0.16 / 0.7 | 0.18 / 0.9 |

- The default chose eight workers in all of these trials.
- Splitting a wide folder of files between workers is not the main cause. Drift
  splits a folder without subfolders only from 128 entries, so the second tree
  avoids those splits. Folders with subfolders are still split there.
- Nearly all of the time is system time. In profiles of both large trees with
  eight workers, the busy threads were reading folder listings
  (`getattrlistbulk`).
- Every tree was scanned once before the trials, so the disk cache was warm.

#### Cold disk cache

Reading from the disk does not make eight workers worthwhile. On the home tree
four to eight take the same time, and on the large tree four are still faster
than eight.

The trees were copies on a disposable APFS disk image. The image was detached
and attached again before every run, and macOS was told to drop the image file
from its cache in between. These are medians of 5 trials per count, laid out as
above, for the JSON output of each command.

| Tree and command | Default | 2 | 4 | 6 | 8 |
| --- | --- | --- | --- | --- | --- |
| Home, Analyze | 2.05 / 3.4 | 2.66 / 2.8 | 2.03 / 3.4 | 2.02 / 3.9 | 2.08 / 4.1 |
| Home, Storage | 2.17 / 3.4 | 2.72 / 2.8 | 2.15 / 3.5 | 2.13 / 3.9 | 2.11 / 4.2 |
| Home, Review | 2.03 / 3.9 | 2.70 / 2.8 | 2.11 / 3.4 | 2.05 / 3.7 | 1.99 / 4.0 |
| 1 million files, Analyze | 3.83 / 3.6 | 4.07 / 3.2 | 3.88 / 3.6 | 4.07 / 3.9 | 4.38 / 3.7 |
| 1 million files, Storage | 4.31 / 3.8 | 4.09 / 3.2 | 3.87 / 3.8 | 4.19 / 3.8 | 4.35 / 3.7 |

- The disk counters support a cache that was close to cold. In every run the
  internal disk delivered at least as many bytes as were read from the image:
  103 MB for the home tree and 315 MB for the large one. The counters include
  other activity on the Mac, so they do not prove that every byte came from the
  disk. Single trials that only attached the image again gave similar amounts.
- Other work ran on the Mac. The load at launch was 5 to 19, so the default was
  sometimes four workers and sometimes eight.
- A disk image adds work to every read. A cold scan directly on the internal
  disk was not measured, because emptying its cache needs administrator rights.

#### Other commands

The same choice sets the workers for Analyze, Usage, Storage, Review, Purge and
Clean of one project path. Clean's own jobs do not use this scan. With a warm cache, four
workers are also the fastest for Storage on the large tree. On the home tree
eight save less than 0.1 s in Storage and Review. These are medians of 5 trials
after one warmup, on the internal disk, where the median run read 1 MB or less.

| Tree and command | Default | 2 | 4 | 6 | 8 |
| --- | --- | --- | --- | --- | --- |
| Home, Storage | 0.92 / 5.7 | 1.37 / 2.5 | 0.99 / 3.5 | 0.91 / 4.6 | 0.93 / 5.7 |
| Home, Review | 0.88 / 5.7 | 1.44 / 2.6 | 1.00 / 3.5 | 0.95 / 4.6 | 0.91 / 5.6 |
| 1 million files, Analyze | 2.31 / 15.7 | 1.78 / 3.3 | 1.49 / 4.6 | 2.04 / 10.2 | 2.33 / 15.7 |
| 1 million files, Storage | 1.84 / 4.5 | 1.76 / 3.3 | 1.47 / 5.6 | 2.14 / 11.9 | 1.88 / 4.6 |

- Purge was timed later, [before and after the cap](#before-and-after-the-cap). The
  terminal views were not timed with different counts.

| Executable | SHA-256 |
| --- | --- |
| Drift 3.3.0 | `7b77315b450b003d12722fb22a7e4f6750af0b820c7d78567907e678f1f677e2` |
| Drift 3.4.0 | `045a10ea616729370f582f86f1fd8056b696e53a0bfbbf6c2e9da42e0fe4df2f` |
| Drift 3.5.0, production source at 8470091 | `db717b5aeeeb1557c29c5606b824f8f3e126ec236d59ff715bf27321aefa51e0` |

## Reproduce the runs

The commands in this section repeat the 3.3 runs. The trees for ranking and
history came from the same generator, with `--fixture original` and
`--fixture skew`. The script that timed them is not in the repository.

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
8 GiB reserve. The large run started with about 119 GiB available.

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
