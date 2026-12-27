# Drift

Drift is a native macOS CLI and terminal browser for finding what takes
space and reviewing what you can remove. Run `drift` for current free space,
locations and a menu. Opening the menu leaves your files alone. Each scan
measures the chosen location on demand.

## Install a release

[Releases](https://github.com/anis-dr/drift/releases) hold a program for Apple
silicon and its SHA-256 checksum. Download the newest one into an empty folder,
check it and unpack it:

```bash
gh release download --repo anis-dr/drift
shasum -a 256 -c SHA256SUMS
tar -xzf drift-*-macos-arm64.tar.gz
./drift --version
```

Then copy it to your PATH as described below. To make a release, see
[Cut a release](VERIFICATION.md#cut-a-release).

## Build and install locally

Build with Blood 0.0.24 and the macOS Command Line Tools on Apple silicon.
Selecting Apple Clang keeps the linker and SDK together.

```bash
export BLOOD_CC=/usr/bin/clang
blood pkg fetch
blood build --release
./drift --version
```

Run `./drift` from the project directory or copy the executable to a
directory on your PATH. For a first install with `~/.local/bin` on PATH,
check `command -v drift` for an existing command before copying.

```bash
mkdir -p ~/.local/bin
cp -n ./drift ~/.local/bin/drift
drift --version
```

## Start from the menu

Run `drift`, then press **Enter** to open Clean. Use the arrow keys and
**Enter**, or press a number to open an action immediately.

1. **Clean** checks caches and logs, printing each result as it
   arrives. Nothing is removed until you choose **Clean now**.
2. **Uninstall** searches applications and shows individual cache entries.
   Mark each item explicitly. You can still cancel at final review.
3. **Optimize** checks maintenance tasks, then applies the ones that are
   needed after one confirmation. It explains every task it skips.
4. **Analyze** names the places that hold the most, at whatever depth they
   are, and from the second scan on what grew. Change the depth, look at recent
   files only or browse the whole tree.
5. **Status** shows current volume use, available space, CPU load, memory
   and uptime. **R** refreshes the readings. No background process runs.

**M** opens the command reference and additional tools including Storage,
Projects, file reports, duplicates, receipts and settings. **V** shows the
version and **Q** quits. Each action also has a direct command.

## Find what takes space

These commands only measure. `drift analyze` also saves its sizes on this Mac, so
that the next scan can show what grew.

```bash
drift status --json                                # free space now
drift analyze                                      # largest places at any depth
drift analyze --top 5
drift analyze --created 24h                        # files created in the last day
drift analyze --growth                             # what changed since the last scan
drift usage .                                      # children of one folder
drift scan --root "$HOME/Projects" --json          # grouped by tool and project
drift files --kind video --min-mib 100 --older 90
```

## Preview and remove

Start with a preview. None of these removes anything.

```bash
drift clean --dry-run       # caches and logs
drift optimize --dry-run    # maintenance tasks
drift uninstall --json      # apps and their caches
drift purge --json          # project artifacts
```

In a terminal, run `drift clean`, `drift review`, `drift uninstall`,
`drift purge` or `drift optimize` to choose and confirm. Before you do:

- Local removal is permanent. There is no undo.
- Eligible means that Drift can perform the action under its policy. Only you
  can decide whether you still need the data. Check your backups.
- Exit code 2 means that something was kept, skipped or could not be checked.
  Read `skipped` and `complete` before you use a total.
- No reported size predicts the change in free space.

Keep a folder out of every removal with `drift protect PATH`. Keep a Clean job
or location with `drift clean --exclusions`.

## Reference

| Topic | Read |
| --- | --- |
| Rankings, periods, folder sizes, clones and hard links | [Analyze and usage](docs/reference/analyze.md) |
| Growth between scans, saved scans and what they hold | [Growth between scans](docs/reference/history.md) |
| Installers, downloads, files, media, duplicates, Scan and your own detectors | [Storage reports](docs/reference/reports.md) |
| Caches and logs, exclusions, system files, Docker and exit codes | [Clean](docs/reference/clean.md) |
| Personal files, exact paths, JSON approval, action limits and receipts | [Review and remove items](docs/reference/review.md) |
| Protection, Purge and project safeguards | [Projects and artifacts](docs/reference/projects.md) |
| Uninstall and leftover app folders | [Applications and their data](docs/reference/applications.md) |
| Maintenance tasks and their results | [Optimize](docs/reference/optimize.md) |
| Saved locations, stored files, coverage and terminal status | [Locations and privacy](docs/reference/settings.md) |

For an agent, use the [Drift skill](skills/drift/SKILL.md) and
[install it](docs/reference/review.md#review-and-act-from-the-cli) from a
stable checkout.

## Tasks

[mise](https://mise.jdx.dev) is the way to work on this repository. Install it
with `brew install mise`, or run `brew upgrade mise` if yours is older than
2026.6.10. Blood 0.0.24 and the macOS Command Line Tools come separately. Blood
no longer uses `.blood/store*` in a checkout from before 0.0.23, and warns about it.
Delete `.blood/store*` and `tools/*/.blood/store*` there once, because some tests
fail on the warning. Keep the rest of `.blood/`, which can hold your saved baselines
of `blood bench` and `blood profile`.

```bash
mise trust                        # once, so that mise reads mise.toml
mise run setup                    # fetch packages, turn on the push check
mise tasks                        # list every task
```

Run `setup` in every new clone or worktree. You can repeat it at any time. It leaves
Git hooks of your own alone and says [what to do then](VERIFICATION.md#the-hook).

```bash
mise run dev analyze --top 5      # build for development and start Drift
mise run check                    # does the source compile
mise run test                     # the proofs and native tests that your changes affect
mise run test -k journal          # those with this word in their name
mise run proofs                   # all of them, with nothing reused
mise run integration              # main as it is on GitHub now
mise run integration 1a2b3c4      # that commit, if your clone has it
mise run integration --here       # your files as they are, shown nowhere
mise run budgets                  # time check, test and push of HEAD
mise run audit /tmp/audit         # which tests notice which mistake, takes hours
mise run audit /tmp/audit --quick # program tests only where no native test notices
```

Except for `setup`, whatever follows the name goes to the command, `--help` too.
Tasks use Apple Clang unless you set `BLOOD_CC`.

Everything works without mise too: [mise.toml](mise.toml) has the command of each
task. [What runs when](VERIFICATION.md#what-runs-when) says when each one is due, and
[Workflow budgets](docs/agents/workflow-budgets.md) how long they may take.

## Evidence and development

- [Verification](VERIFICATION.md) has the required checks and their limits.
- [Folder recognition](RECOGNITION.md) has the rules for naming projects and apps.
  Analyze shows these names.
- [Benchmarks](BENCHMARK.md) describes the hardware, fixtures and results.
- [AGENTS.md](AGENTS.md) has the rules for every change.
