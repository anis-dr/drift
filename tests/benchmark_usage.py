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
RESERVE = 8 * 2**30
ROWS, COLS = 32, 140


def space(root, needed=0):
    if shutil.disk_usage(root).free < RESERVE + needed:
        raise ValueError("insufficient space for fixture plus 8 GiB reserve")


def populate(root, batches):
    # 32 files per branch, 4–24 KiB each. Unequal group sizes exercise ranking.
    space(root.parent, batches * len(GROUPS) * 32 * 32768)
    for i in range(batches):
        if i % 10 == 0:
            space(root.parent)
        for j, group in enumerate(GROUPS):
            branch = root / group / f"set-{i:04d}"
            for level in range(1 + j % 3):
                branch /= f"level-{level}"
            branch.mkdir(parents=True)
            for k in range(32):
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
    if (files != batches * len(GROUPS) * 32 or folders != batches * 18
            or set(p.name for p in root.iterdir()) != set(GROUPS)):
        raise ValueError("fixture count mismatch")
    folders += len(GROUPS)
    return dict(files=files, directories=folders, entries=files + folders,
                logical_bytes=logical, allocated_bytes=sum(sizes.values()), groups=sizes)


def environment(home, root):
    return dict(HOME=str(home), CFFIXED_USER_HOME=str(home), TMPDIR=str(home),
                XDG_CONFIG_HOME=str(home / "config"), XDG_CACHE_HOME=str(home / "cache"),
                XDG_DATA_HOME=str(home / "data"), XDG_STATE_HOME=str(home / "state"),
                DRIFT_ROOT=str(root), DRIFT_STATE_DIR=str(home / "drift"),
                TERM="xterm-256color", LANG="en_US.UTF-8", PATH="/usr/bin:/bin:/usr/sbin:/sbin")


def validate_json(side, data, root, tree):
    entries = data["entries"]
    if len(entries) != len(tree["groups"]) or {e["name"] for e in entries} != set(tree["groups"]):
        raise ValueError("wrong root listing")
    if side == "drift":
        if not (data["root"] == str(root) and data["complete"] is True and data["cached"] is False
                and data["skipped"] == [] and data["metric"] == "allocated"
                and data["logical_bytes"] == tree["logical_bytes"]
                and data["allocated_bytes"] == tree["allocated_bytes"]):
            raise ValueError("incorrect, cached or incomplete Drift report")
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

    def __init__(self):
        self.decoder = codecs.getincrementaldecoder("utf8")("replace")
        self.pending = ""
        self.lines = [""] * ROWS
        self.row = self.col = 0

    def frames(self, chunk, side):
        text = self.pending + self.decoder.decode(chunk)
        self.pending = ""
        i = 0
        while i < len(text):
            ch = text[i]
            if ch == "\x1b":
                match = self.csi.match(text, i)
                if not match:
                    self.pending = text[i:]
                    if len(self.pending) > 64:
                        raise ValueError("unrecognized terminal escape")
                    break
                args, op = match.groups()
                i = match.end()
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
    progress = "Measuring disk usage" in screen if drift else "Scanning:" in screen
    if progress:
        result.setdefault("progress_s", elapsed)
    if (str(root) not in screen or ("Usage" if drift else "Analyze Disk") not in screen
            or ("q quit" if drift else "Q/Ctrl+C Quit") not in screen):
        return
    if re.search(r"partial|unavailable|cached|skipped|error|failed", screen, re.I):
        raise ValueError("partial, cached or failed interactive scan")
    lines = screen.splitlines()
    names = []
    for line in lines:
        for name, size in tree["groups"].items():
            marker = name + "/" if drift else "📁 " + name
            if marker in line and "%" in line and sized(line.split(marker, 1)[1], size, drift):
                names.append(name)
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


def run_child(command, home, root, tree, timeout, result, transcript):
    interactive = result["mode"] == "pty"
    master, slave = pty.openpty() if interactive else os.pipe()
    try:
        if interactive:
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLS, 0, 0))
        screen = Screen()
        env = environment(home, root)
        observer_start = time.process_time()
        start = time.monotonic()
        proc = subprocess.Popen(command, cwd=home, env=env, start_new_session=True,
                                stdin=slave if interactive else subprocess.DEVNULL, stdout=slave, stderr=slave)
        try:
            os.close(slave)
            slave = None
            deadline = start + timeout
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not select.select([master], [], [], remaining)[0]:
                    raise TimeoutError("quit" if "listing_s" in result else "scan")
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
                if interactive and "listing_s" not in result:
                    for frame in screen.frames(chunk, result["side"]):
                        observe(result["side"], frame, root, tree, elapsed, result)
                    if "listing_s" in result:
                        os.write(master, b"q")
                        deadline = time.monotonic() + 5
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
        if proc.returncode:
            raise ValueError(f"exit {proc.returncode}")
        if interactive:
            if "listing_s" not in result:
                raise ValueError("exited before verified listing")
        else:
            validate_json(result["side"], json.loads(transcript), root, tree)
    finally:
        os.close(master)
        if slave is not None:
            os.close(slave)


def summary(runs):
    stats = {}
    for mode in ("pty", "json"):
        for side in ("drift", "mole"):
            trials = [r for r in runs if r["mode"] == mode and r["side"] == side
                      and r["trial"] and "error" not in r]
            metrics = {}
            for key in ("progress_s", "usable_s", "listing_s", "exit_s", "cpu_s", "peak_rss_bytes"):
                values = [r[key] for r in trials if key in r]
                if values:
                    metrics[key] = dict(n=len(values), median=statistics.median(values),
                                        min=min(values), max=max(values))
            stats[f"{mode}_{side}"] = metrics
    return stats


def plan(trials):
    for mode in ("pty", "json"):
        for trial in range(trials + 1):
            for side in ("drift", "mole"):
                yield mode, trial, side


def save(output, report):
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--drift", type=Path, default=shutil.which("drift"))
    parser.add_argument("--mole", type=Path, default="/opt/homebrew/opt/mole/libexec/bin/analyze-go")
    parser.add_argument("--mole-version", help="version label for a non-Homebrew analyzer")
    parser.add_argument("--output", type=Path, required=True, help="new directory for report and raw transcripts")
    parser.add_argument("--batches", type=int, default=100, help="192 files per batch (1–4096)")
    parser.add_argument("--trials", type=int, default=5, help="per side per mode, minimum 5")
    parser.add_argument("--timeout", type=float, default=120, help="seconds per scan")
    parser.add_argument("--smoke", action="store_true", help="one batch and one trial, no benchmark verdict")
    args = parser.parse_args()
    if sys.platform != "darwin":
        parser.error("macOS required for block and RSS accounting")
    if not 1 <= args.batches <= 4096 or args.trials < 5 or not 0 < args.timeout <= 3600:
        parser.error("require 1–4096 batches, >=5 trials and 0 < timeout <= 3600")
    if args.smoke:
        args.batches = args.trials = 1
    if not args.drift or not all(p.is_file() and os.access(p, os.X_OK) for p in (args.drift, args.mole)):
        parser.error("provide executable --drift and --mole paths")
    drift, mole = args.drift.resolve(), args.mole.resolve()
    version = re.search(r"/Cellar/mole/([^/]+)/", str(mole))
    if mole.name != "analyze-go" or not (version or args.mole_version):
        parser.error("use analyze-go directly and supply --mole-version outside Homebrew")
    args.output.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory(dir="/private/tmp") as tmp:
        base = Path(tmp)
        root = base / "sample"
        home = base / "version"
        home.mkdir()
        drift_version = subprocess.check_output([drift, "--version"], env=environment(home, root),
                                                cwd=home, timeout=10, text=True).strip()
        runs = []
        report = dict(smoke=args.smoke, macos=platform.mac_ver()[0], arch=platform.machine(),
                      cores=os.cpu_count(), load=os.getloadavg(), batches=args.batches, trials=args.trials,
                      timeout_s=args.timeout, terminal=[ROWS, COLS], drift=drift_version,
                      mole=version[1] if version else args.mole_version,
                      version_source="Homebrew path" if version else "user supplied",
                      sha256={k: hashlib.sha256(p.read_bytes()).hexdigest()
                              for k, p in (("drift", drift), ("mole", mole))},
                      runs=runs, valid=False)
        save(args.output, report)
        populate(root, args.batches)
        tree = report["tree"] = inventory(root, args.batches)
        print(drift_version, "Mole", report["mole"], tree, flush=True)
        for mode, trial, side in plan(args.trials):
            name = f"{mode}-{trial}-{side}"
            flags = (["usage"] if side == "drift" else []) + (["--json"] if mode == "json" else [])
            command = [drift if side == "drift" else mole, *flags, str(root)]
            result = dict(mode=mode, trial=trial, side=side, argv=[command[0].name, *command[1:]],
                          load=os.getloadavg(), transcript=name + ".raw")
            transcript = bytearray()
            with tempfile.TemporaryDirectory(dir=base) as home:
                try:
                    run_child(command, Path(home), root, tree, args.timeout, result, transcript)
                except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
                    result["error"] = f"{type(exc).__name__}: {exc}"
            (args.output / result["transcript"]).write_bytes(transcript)
            runs.append(result)
            save(args.output, report)
            print(name, result.get("error", f"{result.get('usable_s', result.get('exit_s', 0)):.4f}s"), flush=True)
            if "error" in result:
                break
        report["failures"] = sum("error" in run for run in runs)
        report["timeouts"] = sum(run.get("error", "").startswith("TimeoutError") for run in runs)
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
