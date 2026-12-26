"""Compare Drift Explore and Mole Analyze on one generated macOS tree. See BENCHMARK.md."""

import argparse
import codecs
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import pty
import re
import select
import shutil
import signal
import statistics
import struct
import subprocess
import sys
import tempfile
import termios
import time

GROUPS = ("projects", "documents", "photos", "builds", "packages", "archives")
FILES_PER_BRANCH = 32
DRILL_GROUP = "archives"
RESERVE = 8 * 2**30
ROWS, COLS = 32, 140
WORKERS = {f"drift-{n}": n for n in (1, 2, 4, 8)}
MATRIX = ("baseline", "drift", *WORKERS, "mole")


def space(root, needed=0):
    if shutil.disk_usage(root).free < RESERVE + needed:
        raise ValueError("insufficient space for fixture plus 8 GiB reserve")


def populate(root, batches):
    # 32 files per branch, 4–24 KiB each. Unequal group sizes exercise ranking.
    space(root.parent, batches * len(GROUPS) * FILES_PER_BRANCH * 32768)
    for i in range(batches):
        if i % 10 == 0:
            space(root.parent)
        for j, group in enumerate(GROUPS):
            branch = root / group / f"set-{i:04d}"
            for level in range(1 + j % 3):
                branch /= f"level-{level}"
            branch.mkdir(parents=True)
            for k in range(FILES_PER_BRANCH):
                (branch / f"item-{k:02d}.dat").write_bytes(os.urandom(4096 * (1 + k % (j + 1))))
    space(root.parent)


def inventory(root, batches):
    sizes = {}
    files = folders = logical = 0
    for group in GROUPS:
        if root.is_symlink() or (root / group).is_symlink():
            raise ValueError("unexpected fixture link")
        sizes[group] = 0
        for path in (root / group).rglob("*"):
            if path.is_symlink():
                raise ValueError("unexpected link")
            if path.is_dir():
                folders += 1
                continue
            info = path.stat()
            allocated = info.st_blocks * 512
            if not allocated or allocated != info.st_size:
                raise ValueError("fixture requires fully allocated 4 KiB blocks")
            sizes[group] += allocated
            logical += info.st_size
            files += 1
    if (files != batches * len(GROUPS) * FILES_PER_BRANCH or folders != batches * 18
            or set(p.name for p in root.iterdir()) != set(GROUPS)):
        raise ValueError("fixture count mismatch")
    folders += len(GROUPS)
    return dict(files=files, directories=folders, entries=files + folders,
                logical_bytes=logical, allocated_bytes=sum(sizes.values()), groups=sizes)


def environment(home, root, variant=None):
    env = dict(HOME=str(home), CFFIXED_USER_HOME=str(home), TMPDIR=str(home),
               XDG_CONFIG_HOME=str(home / "config"), XDG_CACHE_HOME=str(home / "cache"),
               XDG_DATA_HOME=str(home / "data"), XDG_STATE_HOME=str(home / "state"),
               DRIFT_ROOT=str(root), DRIFT_STATE_DIR=str(home / "drift"),
               TERM="xterm-256color", LANG="en_US.UTF-8", PATH="/usr/bin:/bin:/usr/sbin:/sbin")
    # Where a profiled Drift writes its calls. Without it the audit cannot see
    # what a test runs, and has to run it for every mistake.
    if "LLVM_PROFILE_FILE" in os.environ:
        env["LLVM_PROFILE_FILE"] = os.environ["LLVM_PROFILE_FILE"]
    if variant in WORKERS:
        env["DRIFT_USAGE_WORKERS"] = str(WORKERS[variant])
    return env


def validate_drift_totals(data, root, command, logical_bytes, allocated_bytes=None):
    # 5131fa7 marks fresh Explore results cached=false. On-demand Drift omits
    # that field. The older Storage report omits root completeness.
    if not (data["root"] == str(root) and data["metric"] == "allocated" and data["skipped"] == []
            and data.get("cached", False) is False and data.get("complete", command == "scan") is True
            and data["logical_bytes"] == logical_bytes
            and (allocated_bytes is None or data["allocated_bytes"] == allocated_bytes)):
        raise ValueError("incorrect, cached or incomplete Drift report")


def validate_json(side, data, root, tree):
    entries = data["entries"]
    if len(entries) != len(tree["groups"]) or {e["name"] for e in entries} != set(tree["groups"]):
        raise ValueError("wrong root listing")
    if side == "drift":
        validate_drift_totals(data, root, "usage", tree["logical_bytes"], tree["allocated_bytes"])
        for e in entries:
            if not (e["complete"] is True and e["directory"] is True
                    and e["logical_bytes"] == e["allocated_bytes"] == tree["groups"][e["name"]]):
                raise ValueError("incorrect Drift entry")
    else:
        if not (data["path"] == str(root) and data["overview"] is False
                and data["scan_status"] == "complete" and data["total_files"] == tree["files"]
                and data["total_size"] == tree["allocated_bytes"]):
            raise ValueError("incorrect or incomplete Mole report")
        for e in entries:
            if not (e["scan_status"] == "complete" and e["is_dir"] is True
                    and e["path"] == str(root / e["name"]) and e["size"] == tree["groups"][e["name"]]):
                raise ValueError("incorrect Mole entry")


# The two TUIs update only changed rows. Keep cursor state across split PTY reads
# so a placeholder, an overwritten size and a later footer cannot combine.
class Screen:
    csi = re.compile(r"\x1b\[([?;0-9]*)([a-zA-Z])")
    status = re.compile(r"\x1b\]7501;state=[a-z:=]+:app=drift\x1b\\")

    def __init__(self):
        self.decoder = codecs.getincrementaldecoder("utf8")("replace")
        self.pending = ""
        self.lines = [""] * ROWS
        self.row = self.col = 0
        self.top, self.bottom = 0, ROWS

    def frames(self, chunk, side):
        text = self.pending + self.decoder.decode(chunk)
        self.pending = ""
        i = 0
        while i < len(text):
            ch = text[i]
            if ch == "\x1b":
                # Storage can switch terminal sessions when the scan ends.
                # Consume only the known OSC 8 close, including a split ST.
                close = "\x1b]8;;\x1b\\"
                if text.startswith(close, i):
                    i += len(close)
                    continue
                status = self.status.match(text, i)
                if status:
                    i = status.end()
                    continue
                match = self.csi.match(text, i)
                if not match:
                    self.pending = text[i:]
                    if len(self.pending) > 64:
                        raise ValueError("unrecognized terminal escape")
                    break
                args, op = match.groups()
                i = match.end()
                if args == "?1049" and op == "h":
                    self.lines = [""] * ROWS
                    self.row = self.col = 0
                    self.top, self.bottom = 0, ROWS
                if op in "mhl":
                    continue
                n, _, x = args.partition(";")
                count = int(n or 1)
                if op == "H":
                    self.row, self.col = count - 1, int(x or 1) - 1
                    # Bubble Tea parks the cursor after each paint. A partial
                    # redraw may still show the preceding frame's footer.
                    if side == "mole" and args.endswith(";"):
                        yield "\n".join(self.lines)
                elif op == "d":
                    self.row = count - 1
                elif op == "G":
                    self.col = count - 1
                elif op in "AB":
                    self.row += count if op == "B" else -count
                elif op in "CD":
                    self.col += count if op == "C" else -count
                elif op == "r":
                    # Drift scrolls a region when the number of visible rows changes.
                    self.top, self.bottom = count - 1, int(x or ROWS)
                    if not 0 <= self.top < self.bottom <= ROWS:
                        raise ValueError("unexpected scroll region")
                    self.row = self.col = 0
                elif op in "ST":
                    region = self.lines[self.top:self.bottom]
                    count = min(count or 1, len(region))
                    blanks = [""] * count
                    self.lines[self.top:self.bottom] = (region[count:] + blanks if op == "S"
                                                        else blanks + region[:-count])
                elif op == "K":
                    self.lines[self.row] = self.lines[self.row][:self.col]
                elif op == "J":
                    start = 0 if n == "2" else self.row
                    self.lines[start:] = [""] * (ROWS - start)
                elif op == "X":
                    line = self.lines[self.row]
                    self.lines[self.row] = line[:self.col].ljust(self.col + count) + line[self.col + count:]
                else:
                    raise ValueError(f"unrecognized cursor command {op}")
            else:
                i += 1
                if ch == "\n":
                    self.row += 1
                elif ch == "\b":
                    self.col = max(0, self.col - 1)
                elif ch == "\r":
                    self.col = 0
                else:
                    line = self.lines[self.row]
                    self.lines[self.row] = line[:self.col].ljust(self.col) + ch + line[self.col + 1:]
                    self.col += 1
            if not (0 <= self.row < ROWS and 0 <= self.col <= COLS + 1):
                raise ValueError("unexpected terminal dimensions")
        if side == "drift":
            yield "\n".join(self.lines)


SIZE = re.compile(r"(\d+(?:\.\d+)?)\s*(B|[kKMGT]i?B)\b(?!\+)")


def sized(text, expected, drift):
    values = SIZE.findall(text)
    if not values:
        return False
    amount, unit = values[-1]
    units = ("B", "KiB", "MiB", "GiB", "TiB") if drift else ("B", "kB", "MB", "GB", "TB")
    return unit in units and abs(float(amount) - expected / (1024 if drift else 1000)**units.index(unit)) <= 0.050001


def observe(side, screen, root, tree, elapsed, result):
    drift = side == "drift"
    progress = ("Measuring disk usage" in screen or "Scanning ·" in screen) if drift else "Scanning:" in screen
    if progress:
        result.setdefault("progress_s", elapsed)
    if (str(root) not in screen.split()
            or ("Usage" if drift else "Analyze Disk") not in screen
            or ("q quit" if drift else "Q/Ctrl+C Quit") not in screen):
        return
    if re.search(r"partial|unavailable|cached|last scan|skipped|error|failed", screen, re.I):
        raise ValueError("partial, cached or failed interactive scan")
    lines = screen.splitlines()
    names = []
    for line in lines:
        if not re.search(r"\d+(?:\.\d+)?%", line):
            continue
        if "B+" in line or "? " in line:
            continue
        # Mole replaces the spinner with a separator only when the row is done.
        row = re.match(r"\s*›?\s*([\w-]+)/\s", line) if drift else re.search(r"\|\s+📁 ([\w-]+)\s", line)
        if row and row[1] in tree["groups"] and sized(line[row.end():], tree["groups"][row[1]], drift):
            names.append(row[1])
    # A completed row can be navigable while the cursor rests on another row.
    if names and ("›" if drift else "▶") in screen:
        result.setdefault("usable_s", elapsed)
    if progress or "scanning" in screen.lower() or "usable_s" not in result or "B+" in screen:
        return
    total_marker = " allocated ·" if drift else "Total:"
    if sorted(names) == sorted(tree["groups"]):
        for line in lines:
            if total_marker in line and sized(line.split(total_marker)[0 if drift else 1],
                                              tree["allocated_bytes"], drift):
                result["listing_s"] = elapsed


def resident_bytes(pid):
    # macOS ps reports current RSS in KiB. Only sample in separate drilldown runs.
    kib = int(subprocess.check_output(["/bin/ps", "-p", str(pid), "-o", "rss="], timeout=5))
    if kib <= 0:
        raise ValueError("invalid resident memory sample")
    return kib * 1024


def drilldown_listing(frame, root, tree):
    # Each archives branch has identical file sizes. Check the entire visible
    # page, plus the count and total for all branches, including off-screen ones.
    batches = tree["files"] // (FILES_PER_BRANCH * len(GROUPS))
    total = tree["groups"][DRILL_GROUP]
    visible = {f"set-{i:04d}": total // batches for i in range(min(batches, ROWS - 9))}
    child = dict(groups=visible, allocated_bytes=total)
    result = {}
    observe("drift", frame, root / DRILL_GROUP, child, 0, result)
    return "listing_s" in result and re.search(rf"\b{batches} entries\b", frame) is not None


def next_key(frame, root, tree, elapsed, result):
    if "listing_s" not in result:
        observe(result["side"], frame, root, tree, elapsed, result)
        if "listing_s" not in result:
            return
        if result["mode"] == "pty":
            return b"q"
        # Progressive sorting may preserve a lower selection. Move to the
        # largest group before timing Enter so every build opens the same folder.
        if f"› {DRILL_GROUP}/" not in frame:
            return b"k" * (len(tree["groups"]) - 1)
    if "enter_s" not in result:
        if f"› {DRILL_GROUP}/" in frame:
            return b"\r"
    elif drilldown_listing(frame, root, tree):
        result["drilldown_s"] = elapsed - result["enter_s"]
        return b"q"


def initial_output(proc, master, deadline):
    # On Darwin, closing the last slave can discard a fast failure's
    # diagnostic before the parent reads it. Retain our slave through the
    # first read. A silent exit must still be reaped with resource usage.
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("scan")
        if select.select([master], [], [], min(remaining, 0.05))[0]:
            return os.read(master, 65536), None
        pid, status, stats = os.wait4(proc.pid, os.WNOHANG)
        if pid:
            proc.returncode = os.waitstatus_to_exitcode(status)
            output = os.read(master, 65536) if select.select([master], [], [], 0)[0] else b""
            return output, stats


def run_child(command, home, root, tree, timeout, result, transcript):
    interactive = result["mode"] != "json"
    drilldown = result["mode"] == "drilldown"
    phase = "scan"
    master, slave = pty.openpty() if interactive else os.pipe()
    try:
        if interactive:
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLS, 0, 0))
        screen = Screen()
        env = environment(home, root, result.get("variant"))
        observer_start = time.process_time()
        start = time.monotonic()
        proc = subprocess.Popen(command, cwd=home, env=env, start_new_session=True,
                                stdin=slave if interactive else subprocess.DEVNULL, stdout=slave, stderr=slave)
        try:
            deadline = start + timeout
            first, usage = initial_output(proc, master, deadline) if interactive else (None, None)
            os.close(slave)
            slave = None
            if usage is not None:
                transcript.extend(first)
            while proc.returncode is None:
                if first is not None:
                    chunk, first = first, None
                else:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not select.select([master], [], [], remaining)[0]:
                        raise TimeoutError(phase)
                    try:
                        chunk = os.read(master, 65536)
                    except OSError as exc:
                        if not interactive or exc.errno != errno.EIO:
                            raise
                        chunk = b""
                elapsed = time.monotonic() - start
                if not chunk:
                    while True:
                        pid, status, usage = os.wait4(proc.pid, os.WNOHANG)
                        if pid:
                            proc.returncode = os.waitstatus_to_exitcode(status)
                            break
                        if time.monotonic() >= deadline:
                            raise TimeoutError("exit")
                        time.sleep(0.001)
                    break
                transcript.extend(chunk)
                if len(transcript) > 16 * 2**20:
                    raise ValueError("output exceeded 16 MiB")
                if interactive and phase != "quit":
                    for frame in screen.frames(chunk, result["side"]):
                        key = next_key(frame, root, tree, elapsed, result)
                        if not key:
                            continue
                        if key == b"\r":
                            phase = "drilldown"
                            result["listing_rss_bytes"] = resident_bytes(proc.pid)
                            result["enter_s"] = time.monotonic() - start
                        elif key == b"q":
                            if drilldown:
                                result["drilldown_rss_bytes"] = resident_bytes(proc.pid)
                            phase = "quit"
                            deadline = time.monotonic() + 5
                        else:
                            phase = "select"
                        os.write(master, key)
                        if phase == "quit":
                            break
        finally:
            if proc.returncode is None:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                _, status, usage = os.wait4(proc.pid, 0)
                proc.returncode = os.waitstatus_to_exitcode(status)
            result.update(exit_s=time.monotonic() - start, status=proc.returncode,
                          cpu_s=usage.ru_utime + usage.ru_stime, peak_rss_bytes=usage.ru_maxrss,
                          observer_cpu_s=time.process_time() - observer_start)
            result["cpu_cores"] = result["cpu_s"] / result["exit_s"]
            result["observer_cores"] = result["observer_cpu_s"] / result["exit_s"]
        if proc.returncode:
            raise ValueError(f"exit {proc.returncode}")
        if interactive:
            if "listing_s" not in result:
                raise ValueError("exited before verified listing")
            if drilldown and "drilldown_s" not in result:
                raise ValueError("exited before verified drilldown")
        else:
            validate_json(result["side"], json.loads(transcript), root, tree)
    finally:
        os.close(master)
        if slave is not None:
            os.close(slave)


def summary(runs):
    groups = {}
    for run in runs:
        if run["trial"] and "error" not in run:
            name = run.get("variant", run["side"])
            groups.setdefault(f"{run['mode']}_{name}", []).append(run)
    stats = {}
    for group, trials in groups.items():
        metrics = stats[group] = {}
        for key in ("progress_s", "usable_s", "listing_s", "exit_s", "cpu_s", "cpu_cores",
                    "observer_cpu_s", "observer_cores", "peak_rss_bytes", "load_1m",
                    "drilldown_s", "listing_rss_bytes", "drilldown_rss_bytes"):
            values = [r[key] for r in trials if key in r]
            if values:
                metrics[key] = dict(n=len(values), median=statistics.median(values),
                                    min=min(values), max=max(values))
    return stats


def plan(trials, matrix=False, drilldown=False):
    variants = MATRIX if matrix else ("drift", "mole")
    modes = ("pty", "json", "drilldown") if drilldown else ("pty", "json")
    for mode in modes:
        sides = tuple(v for v in variants if mode != "drilldown" or v != "mole")
        for trial in range(trials + 1):
            # Rotate the starting slot across matrix rounds, including warmup.
            offset = trial % len(sides) if matrix else 0
            for variant in sides[offset:] + sides[:offset]:
                yield mode, trial, variant


def save(output, report):
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--drift", type=Path, default=shutil.which("drift"))
    parser.add_argument("--baseline", type=Path,
                        help="compare this Drift release with --drift (default and 1/2/4/8 workers) and Mole")
    parser.add_argument("--drilldown", action="store_true",
                        help="add separate Drift PTY runs measuring Enter into archives and resident memory")
    parser.add_argument("--mole", type=Path, default="/opt/homebrew/opt/mole/libexec/bin/analyze-go")
    parser.add_argument("--mole-version", help="version label for a non-Homebrew analyzer")
    parser.add_argument("--output", type=Path, required=True, help="new directory for report and raw transcripts")
    parser.add_argument("--batches", type=int, help="192 files per batch (1–4096, default 100 or 1000 with --baseline)")
    parser.add_argument("--trials", type=int, default=5, help="per side per mode, minimum 5")
    parser.add_argument("--timeout", type=float, default=120, help="seconds per scan")
    parser.add_argument("--smoke", action="store_true", help="one batch and one trial, no benchmark verdict")
    args = parser.parse_args()
    if sys.platform != "darwin":
        parser.error("macOS required for block and RSS accounting")
    matrix = args.baseline is not None
    if args.batches is None:
        args.batches = 1000 if matrix else 100
    if not 1 <= args.batches <= 4096 or args.trials < 5 or not 0 < args.timeout <= 3600:
        parser.error("require 1–4096 batches, >=5 trials and 0 < timeout <= 3600")
    if args.smoke:
        args.batches = args.trials = 1
    binaries = {"drift": args.drift, "mole": args.mole}
    if matrix:
        binaries["baseline"] = args.baseline
    for key, path in binaries.items():
        if not path or not path.is_file() or not os.access(path, os.X_OK):
            parser.error(f"provide an executable --{key} path")
        binaries[key] = path.resolve()
    mole = binaries["mole"]
    version = re.search(r"/Cellar/mole/([^/]+)/", str(mole))
    if mole.name != "analyze-go" or not (version or args.mole_version):
        parser.error("use analyze-go directly and supply --mole-version outside Homebrew")
    args.output.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory(dir="/private/tmp") as tmp:
        base = Path(tmp)
        root = base / "sample"
        versions = {}
        for key, binary in binaries.items():
            if key != "mole":
                home = base / f"version-{key}"
                home.mkdir()
                versions[key] = subprocess.check_output([binary, "--version"], env=environment(home, root),
                                                        cwd=home, timeout=10, text=True).strip()
        runs = []
        report = dict(smoke=args.smoke, macos=platform.mac_ver()[0], arch=platform.machine(),
                      cores=os.cpu_count(), load=os.getloadavg(), batches=args.batches, trials=args.trials,
                      timeout_s=args.timeout, terminal=[ROWS, COLS], drilldown=args.drilldown, **versions,
                      mole=version[1] if version else args.mole_version,
                      version_source="Homebrew path" if version else "user supplied",
                      sha256={k: hashlib.sha256(p.read_bytes()).hexdigest() for k, p in binaries.items()},
                      runs=runs, valid=False)
        save(args.output, report)
        populate(root, args.batches)
        tree = report["tree"] = inventory(root, args.batches)
        print(versions, "Mole", report["mole"], tree, flush=True)
        for mode, trial, variant in plan(args.trials, matrix, args.drilldown):
            name = f"{mode}-{trial}-{variant}"
            side = "mole" if variant == "mole" else "drift"
            flags = (["usage"] if side == "drift" else []) + (["--json"] if mode == "json" else [])
            binary = "drift" if variant in WORKERS else variant
            command = [binaries[binary], *flags, str(root)]
            load = os.getloadavg()
            result = dict(mode=mode, trial=trial, side=side, variant=variant, binary=binary,
                          workers=WORKERS.get(variant), argv=[command[0].name, *command[1:]],
                          load=load, load_1m=load[0], transcript=name + ".raw")
            transcript = bytearray()
            with tempfile.TemporaryDirectory(dir=base) as home:
                try:
                    run_child(command, Path(home), root, tree, args.timeout, result, transcript)
                except (OSError, ValueError, KeyError, TypeError, IndexError, subprocess.SubprocessError) as exc:
                    result["error"] = f"{type(exc).__name__}: {exc}"
            (args.output / result["transcript"]).write_bytes(transcript)
            runs.append(result)
            save(args.output, report)
            metric = {"pty": "usable_s", "drilldown": "drilldown_s", "json": "exit_s"}[mode]
            print(name, result.get("error", f"{result.get(metric, 0):.4f}s"), flush=True)
            if "error" in result:
                break
        report["failures"] = sum("error" in run for run in runs)
        report["timeouts"] = sum(run.get("error", "").startswith(("TimeoutError", "TimeoutExpired"))
                                 for run in runs)
        try:
            report["unchanged"] = tree == inventory(root, args.batches)
        except (OSError, ValueError) as exc:
            report["unchanged"] = False
            report["inventory_error"] = str(exc)
        if not report["unchanged"]:
            report["failures"] += 1
            print("fixture changed during run", file=sys.stderr)
        report["valid"] = not report["failures"] and report["unchanged"] and not args.smoke
        if report["valid"]:
            report["summary"] = summary(runs)
            print(json.dumps(report["summary"], indent=2))
        save(args.output, report)
        print(args.output / "report.json")
        return int(bool(report["failures"]))


if __name__ == "__main__":
    sys.exit(main())
