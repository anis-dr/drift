r"""Measure Storage and Explore independently on disposable macOS fixtures.

Prepare a reusable private tree (choose a new directory directly under /private/tmp):
  python3 tests/benchmark_scale.py --prepare /private/tmp/drift-scale-10m --fixture skew --entries 10000000
Run against the same generated tree, with a new output directory for each invocation:
  python3 tests/benchmark_scale.py --reuse /private/tmp/drift-scale-10m --baseline ./before --drift ./drift \
    --mode scan-json --mode scan-pty --trials 1 --repeat --output /private/tmp/storage-results

Only --prepare retains the fixture. Use trusted binaries. Every variant, trial and mode
gets a new HOME. --repeat reuses that state within a series, appends 4 KiB to 1% of
entries in adjacent leaves, then restores lengths (not mtimes). The eight-entry
sharing case has only an unchanged repeat. Mole runs initial Explore trials only.

Inspect report.json and adjacent raw transcripts together. Times are seconds from
launch to receipt of the first verified cached screen, usable fresh row or complete
fresh page, or to exit for JSON. A page without findings has no usable row time.
Frames coalesced by the PTY can hide a brief intermediate screen. CPU and peak RSS
include shutdown. Trial numbers <= 0 are warmups. A single trial checks behavior
but cannot establish timing variation.
"""

import argparse
import contextlib
import ctypes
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
import stat
import statistics
import struct
import subprocess
import sys
import tempfile
import termios
import time

import benchmark_usage as usage

TMP = Path("/private/tmp")
KINDS = ("skew", "direct", "original", "sharing")
MODES = ("scan-json", "scan-pty", "usage-json", "usage-pty")


def batches(kind, entries):
    """Yield leaf, file count and first-file blocks. Direct has no subdirectories."""
    if kind == "direct":
        yield Path("."), entries, 1
        return
    dominant = entries * 95 // 100
    leaves = (dominant - 1 + 1024) // 1025
    for i in range(leaves):
        yield Path("dominant") / f"set-{i:05}", (dominant - 1 + i) // leaves - 1, 1
    for i in range(66):
        name = "Downloads" if i == 0 else f"side-{i:02}"
        yield Path(name), (entries - dominant + i) // 66 - 1, i + 1


def check_dirs(root, expected):
    if root.is_symlink():
        raise ValueError("unexpected fixture symlink")
    children = list(root.iterdir())
    if {p.name for p in children} != expected or any(p.is_symlink() or not p.is_dir() for p in children):
        raise ValueError("wrong fixture directories")


def bulk(root, kind, entries, create):
    layout = list(batches(kind, entries))
    if kind == "skew":
        if create:
            for path, _, _ in layout:
                (root / path).mkdir(parents=True)
        else:
            check_dirs(root, {path.parts[0] for path, _, _ in layout})
            check_dirs(root / "dominant", {p.name for p, _, _ in layout if p.parent == Path("dominant")})
    with tempfile.TemporaryDirectory(dir=TMP) as work:
        binary = Path(work) / "generate"
        subprocess.run(["/usr/bin/xcrun", "--sdk", "macosx", "clang", "-O2", "-Wall", "-Wextra",
                        Path(__file__).with_name("scale_fixture.c"), "-o", binary], check=True, timeout=60)
        lines = "".join(f"{p} {n} {size}\n" for p, n, size in layout)
        proc = subprocess.run([binary, "create" if create else "verify"], cwd=root, check=True,
                              input=lines, text=True, stdout=subprocess.PIPE, timeout=7200)
        if proc.stdout != "ok\n" * len(layout):
            raise ValueError("incomplete fixture")
    groups = {}
    for path, _, blocks in layout:
        group = path.parts[0] if path.parts else "item-000000.dat"
        groups[group] = groups.get(group, 0) + blocks * 4096
    files = sum(n for _, n, _ in layout)
    total = sum(groups.values())
    return dict(files=files, directories=entries - files, entries=entries, logical_bytes=total,
                allocated_bytes=total, groups=groups)


def identity(root):
    info = root.lstat()
    if root.is_symlink() or not root.is_dir() or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("expected a private, owned fixture directory")
    return [info.st_dev, info.st_ino]


def prepare(base, kind, entries):
    usage.space(base)
    root = base / "sample"
    root.mkdir(mode=0o700)
    if kind in ("skew", "direct"):
        usage.space(base, entries * 1024 + 128 * 2**20)
        bulk(root, kind, entries, True)
    elif kind == "original":
        usage.populate(root, entries // 210)
    else:
        make_sharing(root)
    manifest = dict(format=1, kind=kind, entries=entries, base=identity(base), sample=identity(root))
    with (base / "scale.json").open("x") as out:
        json.dump(manifest, out)
    print(f"Prepared {base} ({kind}, {entries} entries)", flush=True)


def options():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--prepare", type=Path, help="create and retain a new fixture directory")
    action.add_argument("--reuse", type=Path, help="reuse an existing prepared fixture")
    parser.add_argument("--fixture", choices=KINDS, help="default skew with 95%% under dominant/ and 66 siblings")
    parser.add_argument("--entries", type=int, help="defaults to skew 1M, direct 100k, original 210006, sharing 8")
    parser.add_argument("--mode", choices=MODES, action="append", help="repeatable, defaults to all four")
    parser.add_argument("--baseline", type=Path, help="preserved 5131fa7 executable")
    parser.add_argument("--drift", type=Path, default=shutil.which("drift"))
    parser.add_argument("--mole", type=Path, help="optional analyze-go executable for comparable Explore runs")
    parser.add_argument("--trials", type=int, default=1)
    parser.add_argument("--warmups", type=int, default=0)
    parser.add_argument("--timeout", type=float, default=600)
    parser.add_argument("--output", type=Path, help="new directory for JSON report and raw transcripts")
    parser.add_argument("--repeat", action="store_true", help="also measure unchanged and 1%% changed scans")
    parser.add_argument("--repeat-candidate", action="store_true", help="only repeat the new binary, retaining independent clean JSON controls")
    args = parser.parse_args()
    if sys.platform != "darwin":
        parser.error("requires macOS")
    base = args.prepare or args.reuse
    if base and (base.parent != TMP or not re.fullmatch(r"drift-scale-[\w-]+", base.name)):
        parser.error("use /private/tmp/drift-scale-NAME")
    if args.reuse and (args.fixture or args.entries is not None):
        parser.error("--reuse reads fixture and entry count from its manifest")
    if not args.reuse:
        args.fixture = args.fixture or "skew"
        if args.entries is None:
            args.entries = dict(skew=1000000, direct=100000, original=210006, sharing=8)[args.fixture]
        validate_scale(args.fixture, args.entries)
    if not args.prepare:
        if not args.output or not args.output.parent.is_dir() or os.path.lexists(args.output):
            parser.error("provide a new --output directory under an existing parent")
        for name in ("drift", "baseline", "mole"):
            path = getattr(args, name)
            if path is None and name != "drift":
                continue
            if not path or not path.is_file() or not os.access(path, os.X_OK):
                parser.error(f"provide an executable --{name}")
    if not 0 < args.timeout <= 7200 or args.trials < 1 or args.warmups < 0:
        parser.error("require positive trials, nonnegative warmups and timeout in (0, 7200]")
    return args


def validate_scale(kind, entries):
    if not (kind == "skew" and 3000 <= entries <= 10000000
            or kind == "direct" and 100 <= entries <= 100000
            or kind == "original" and 216 <= entries <= 210006 and entries % 210 == 6
            or kind == "sharing" and entries == 8):
        raise ValueError("expected skew 3000–10M, direct 100–100k, original 210 × batches + 6 or sharing 8")


def main():
    args = options()
    if args.prepare:
        args.prepare.mkdir(mode=0o700)
        prepare(args.prepare, args.fixture, args.entries)
        return 0
    with tempfile.TemporaryDirectory(dir=TMP) as work:
        base = args.reuse or Path(work)
        if not args.reuse:
            prepare(base, args.fixture, args.entries)
        return benchmark(args, base)


def make_sharing(root):
    a, b = root / "Downloads", root / "archives"
    a.mkdir()
    b.mkdir()
    (a / "source").write_bytes(os.urandom(65536))
    (b / "unique").write_bytes(os.urandom(8192))
    (a / "other").write_bytes(os.urandom(4096))
    with (b / "sparse").open("xb") as stream:
        stream.truncate(256 * 2**20)
    os.link(a / "other", b / "link")
    if ctypes.CDLL(None, use_errno=True).clonefile(os.fsencode(a / "source"), os.fsencode(b / "clone"), 0):
        raise OSError(ctypes.get_errno(), "clonefile failed (requires APFS)")


def sharing_inventory(root):
    check_dirs(root, {"Downloads", "archives"})
    a, b = root / "Downloads", root / "archives"
    sparse = 256 * 2**20
    sizes = {a / "source": 65536, a / "other": 4096, b / "link": 4096,
             b / "clone": 65536, b / "unique": 8192, b / "sparse": sparse}
    if set(a.iterdir()) | set(b.iterdir()) != set(sizes):
        raise ValueError("wrong sharing fixture")
    for path, size in sizes.items():
        st = path.lstat()
        if path.is_symlink() or not path.is_file() or st.st_size != size or st.st_blocks * 512 != (0 if size == sparse else size):
            raise ValueError("wrong sharing allocation")
    if not (a / "other").samefile(b / "link") or (a / "source").samefile(b / "clone"):
        raise ValueError("wrong link identity")
    # Both commands charge the hard link once. Only Explore coalesces full clones.
    return dict(entries=8, files=6, directories=2, logical_bytes=sparse + 140 * 1024,
                allocated_bytes=76 * 1024, storage_bytes=140 * 1024,
                groups={"Downloads": 68 * 1024, "archives": 8192},
                logical_groups={"Downloads": 68 * 1024, "archives": sparse + 72 * 1024})


def inventory(root, kind, entries):
    usage.space(root)
    if kind == "original":
        tree = usage.inventory(root, entries // 210)
    elif kind == "sharing":
        tree = sharing_inventory(root)
    else:
        tree = bulk(root, kind, entries, False)
    return dict(tree, kind=kind)


def findings(tree):
    if tree["kind"] == "sharing":
        return {"Downloads": 68 * 1024, "archives/sparse": 0}
    return {k: v for k, v in tree["groups"].items() if k == "Downloads" or v >= 100 * 2**20}


def charge(tree, command):
    if command == "scan" and "storage_bytes" in tree:
        return tree["storage_bytes"]
    return tree["allocated_bytes"]


def change_paths(tree):
    # Concentrate changes in adjacent leaves. Touch exactly floor(entries / 100)
    # existing files, keeping file and directory counts constant.
    left = tree["entries"] // 100
    if tree["kind"] == "original":
        for i in range(tree["entries"] // 210):
            for k in range(min(left, 32)):
                yield Path(f"archives/set-{i:04}/level-0/level-1/level-2/item-{k:02}.dat"), 4096 * (1 + k % 6)
                left -= 1
            if not left:
                return
    for path, n, _ in batches(tree["kind"], tree["entries"]):
        for i in range(1, min(left + 1, n)):
            yield path / f"item-{i:06}.dat", 0
            left -= 1
        if not left:
            return
    raise ValueError("too few files to change")


def edit(root, path, size, restore=None):
    # Never follow links in a reused fixture, including intermediate components.
    directory = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for part in path.parts[:-1]:
            child = os.open(part, os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            os.close(directory)
            directory = child
        fd = os.open(path.name, os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    finally:
        os.close(directory)
    with os.fdopen(fd, "r+b", buffering=0) as stream:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_uid != os.getuid() or st.st_size != size:
            raise ValueError("unexpected mutation target")
        if restore is None:
            stream.seek(size)
            if stream.write(os.urandom(4096)) != 4096:
                stream.truncate(size)
                raise OSError("short mutation write")
            return st.st_ino
        if st.st_ino != restore:
            raise ValueError("mutation target replaced")
        stream.truncate(size - 4096)


@contextlib.contextmanager
def changed(root, tree):
    usage.space(root, tree["entries"] // 100 * 8192)
    groups = tree["groups"].copy()
    edits = []
    try:
        for path, size in change_paths(tree):
            if len(edits) % 2048 == 0:
                usage.space(root)
            edits.append((path, size, edit(root, path, size)))
            name = path.parts[0]
            groups[name] = groups.get(name, 0) + 4096
        total = sum(groups.values())
        yield dict(tree, groups=groups, allocated_bytes=total, logical_bytes=total, changed_files=len(edits))
    finally:
        for path, size, inode in edits:
            edit(root, path, size + 4096, inode)


def entry_size(tree, name):
    if tree["kind"] == "direct":
        if not re.fullmatch(r"item-\d{6}\.dat", name) or int(name[5:11]) >= tree["files"]:
            return None
        return tree["groups"].get(name, 0)
    return tree["groups"].get(name)


def validate_json(data, root, tree, command, mole):
    direct = tree["kind"] == "direct"
    if mole and not direct:
        usage.validate_json("mole", data, root, tree)
        return
    if mole:
        if not (data["path"] == str(root) and data["scan_status"] == "complete" and not data["overview"]
                and data["total_files"] == tree["files"] and data["total_size"] == tree["allocated_bytes"]):
            raise ValueError("incorrect Mole totals")
    elif not (data["root"] == str(root) and data["metric"] == "allocated" and data["skipped"] == []
              and data.get("cached", False) is False and data.get("complete", True) is True
              and data["logical_bytes"] == tree["logical_bytes"]
              and data["allocated_bytes"] == charge(tree, command)):
        raise ValueError("wrong root, totals, cached or incomplete Drift result")
    if command == "scan":
        expected = findings(tree)
        if len(data["findings"]) != len(expected) or {f["path"] for f in data["findings"]} != set(expected):
            raise ValueError("incorrect Storage findings")
        for item in data["findings"]:
            size = expected[item["path"]]
            logical = 256 * 2**20 if item["path"] == "archives/sparse" else size
            if not item["complete"] or item["allocated_bytes"] != size or item["logical_bytes"] != logical:
                raise ValueError("wrong Storage finding")
        return
    if not mole and (data["cached"] is not False or data["complete"] is not True):
        raise ValueError("expected fresh Explore")
    count = tree["files"] if direct else len(tree["groups"])
    if len(data["entries"]) != count or len({e["name"] for e in data["entries"]}) != count:
        raise ValueError("wrong Explore count")
    for row in data["entries"]:
        name = row["name"]
        size = entry_size(tree, name)
        logical = tree.get("logical_groups", {}).get(name, size)
        if mole:
            valid = (row["scan_status"] == "complete" and row["size"] == size and row["is_dir"] is False
                     and row["path"] == str(root / name))
        else:
            valid = (row["complete"] and row["directory"] == (not direct)
                     and row["allocated_bytes"] == size and row["logical_bytes"] == logical)
        if size is None or not valid:
            raise ValueError(f"wrong Explore entry {name}")


def comparable(data, command):
    # Reference scans have the identical prior Storage journal, but no index.
    # Drop only the new wall-clock reading, including its history copy.
    if command == "scan":
        data["timestamp"] = ""
        data["history"][-1]["timestamp"] = ""
    else:
        data["measured"] = ""
    return data


def observe(frame, root, tree, elapsed, run):
    command = run["mode"].split("-")[0]
    mole = run["variant"] == "mole"
    scanning = "Scanning" in frame or "Measuring disk usage" in frame
    if scanning:
        run.setdefault("progress_s", elapsed)
    if str(root) not in frame.split():
        return False
    if ("Q/Ctrl+C Quit" if mole else "q quit") not in frame:
        return False
    cached = "Last scan" in frame
    if re.search(r"\b(partial|failed|skipped|unavailable)\b", frame, re.I) or ("Cached" in frame and not cached):
        return False
    expected = tree
    if cached:
        expected = run.get("_prior")
        if not expected:
            return False
    lines = frame.splitlines()
    if command == "scan":
        if "Storage" not in frame:
            return False
        rows = findings(expected)
        matches = {name for name, size in rows.items() for line in lines
                   if name in line.split() and "? " not in line and usage.sized(line, size, True)}
        usable = bool(matches) and "›" in frame
        full = (matches == set(rows) and (usable if rows else "No matching findings" in frame)
                and " allocated" in lines[0] and usage.sized(lines[0].split(" allocated")[0],
                                                             charge(expected, command), True)
                and "Recoverable space unknown" in frame)
    else:
        if ("Analyze Disk" if mole else "Usage") not in frame:
            return False
        direct = expected["kind"] == "direct"
        count = expected["files"] if direct else len(expected["groups"])
        matches = set()
        for line in lines:
            if "%" not in line or "B+" in line or "? " in line:
                continue
            row = (re.search(r"\|\s+[📄📁] ([\w.-]+)\s", line) if mole
                   else re.match(r"\s*›?\s*([\w.-]+)(/?)\s", line))
            if not row or (not mole and bool(row[2]) == direct):
                continue
            size = entry_size(expected, row[1])
            values = line[row.end():]
            if not mole and len(usage.SIZE.findall(values)) != 2:
                continue
            if size is not None and usage.sized(values, size, not mole):
                matches.add(row[1])
        usable = bool(matches) and ("▶" if mole else "›") in frame
        marker = "Total:" if mole else " allocated ·"
        visible = min(count, 26 if mole else 23)
        if mole and direct:  # Mole hides zero-sized files.
            visible = min(visible, len(expected["groups"]))
        full = (usable and len(matches) == visible and (mole or f" {count} entries" in frame)
                and any(marker in line and usage.sized(line.split(marker)[int(mole)],
                                                       expected["allocated_bytes"], not mole) for line in lines))
    if cached:
        if usable or full:
            run.setdefault("cached_s", elapsed)
        return False
    if usable:
        run.setdefault("usable_s", elapsed)
    if full and not scanning and "B+" not in frame:
        run["fresh_s"] = elapsed
        return True
    return False


def measure(argv, home, root, tree, timeout, run, raw):
    interactive = run["mode"].endswith("-pty")
    side = "mole" if run["variant"] == "mole" else "drift"
    master, slave = pty.openpty() if interactive else os.pipe()
    try:
        if interactive:
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", usage.ROWS, usage.COLS, 0, 0))
        screen = usage.Screen()
        env = usage.environment(home, root)
        observer = time.process_time()
        start = time.monotonic()
        proc = subprocess.Popen(argv, cwd=home, env=env, start_new_session=True,
                                stdin=slave if interactive else subprocess.DEVNULL, stdout=slave, stderr=slave)
        try:
            os.close(slave)
            slave = None
            deadline = start + timeout
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not select.select([master], [], [], remaining)[0]:
                    raise TimeoutError("quit" if "fresh_s" in run else "scan")
                try:
                    chunk = os.read(master, 65536)
                except OSError as exc:
                    if not interactive or exc.errno != errno.EIO:
                        raise
                    chunk = b""
                elapsed = time.monotonic() - start
                if not chunk:
                    while True:
                        pid, status, stats = os.wait4(proc.pid, os.WNOHANG)
                        if pid:
                            proc.returncode = os.waitstatus_to_exitcode(status)
                            break
                        if time.monotonic() >= deadline:
                            raise TimeoutError("exit")
                        time.sleep(0.001)
                    break
                raw.extend(chunk)
                if len(raw) > 128 * 2**20:
                    raise ValueError("exceeded 128 MiB output limit")
                if interactive and "fresh_s" not in run:
                    for frame in screen.frames(chunk, side):
                        if observe(frame, root, tree, elapsed, run):
                            quit_at = time.monotonic()
                            os.write(master, b"q")
                            deadline = quit_at + 5
                            break
        finally:
            if proc.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(proc.pid, signal.SIGKILL)
                _, status, stats = os.wait4(proc.pid, 0)
                proc.returncode = os.waitstatus_to_exitcode(status)
            wall = time.monotonic() - start
            cpu = stats.ru_utime + stats.ru_stime
            run.update(exit_s=wall, status=proc.returncode, cpu_s=cpu, cpu_cores=cpu / wall,
                       peak_rss_bytes=stats.ru_maxrss, observer_cpu_s=time.process_time() - observer)
        if proc.returncode:
            raise ValueError(f"exit {proc.returncode}")
        if interactive:
            if "fresh_s" not in run:
                raise ValueError("exit without verified fresh listing")
            run["quit_s"] = wall - (quit_at - start)
        else:
            data = json.loads(raw)
            validate_json(data, root, tree, run["mode"].split("-")[0], side == "mole")
            run["fresh_s"] = wall
            return data
    finally:
        os.close(master)
        if slave is not None:
            os.close(slave)


def summary(runs):
    values = {}
    for run in runs:
        if run["trial"] <= 0 or "error" in run:
            continue
        key = "/".join(run[k] for k in ("mode", "variant", "phase"))
        group = values.setdefault(key, {})
        for metric in ("progress_s", "cached_s", "usable_s", "fresh_s", "exit_s", "quit_s", "cpu_s",
                       "cpu_cores", "peak_rss_bytes", "observer_cpu_s", "load_1m"):
            if metric in run:
                group.setdefault(metric, []).append(run[metric])
    return {key: {m: dict(n=len(v), min=min(v), median=statistics.median(v), max=max(v))
                  for m, v in group.items()} for key, group in values.items()}


def schedule(args, kind):
    for mode in dict.fromkeys(args.mode or MODES):
        variants = (["baseline"] if args.baseline else []) + ["drift"]
        if args.mole and kind != "sharing" and mode.startswith("usage"):
            variants.append("mole")
        for trial in range(1 - args.warmups, args.trials + 1):
            offset = (trial + args.warmups - 1) % len(variants)
            for variant in variants[offset:] + variants[:offset]:
                yield mode, trial, variant


def save(output, report):
    tmp = output / "report.tmp"
    tmp.write_text(json.dumps(report, indent=2) + "\n")
    tmp.replace(output / "report.json")


def series(args, report, binary, root, mode, trial, variant):
    command, channel = mode.split("-")
    flags = [] if variant == "mole" else [command]
    if channel == "json":
        flags.append("--json")
    if command == "usage":
        flags.append(str(root))
    tree = report["tree"]

    def launch(phase, home, expected, prior=None):
        name = f"{mode}-{trial}-{variant}-{phase}"
        load = os.getloadavg()
        run = dict(mode=mode, phase=phase, trial=trial, variant=variant, argv=[binary.name, *flags],
                   load=load, load_1m=load[0], transcript=name + ".raw", changed_files=expected.get("changed_files", 0))
        report["runs"].append(run)
        raw = bytearray()
        print(name, flush=True, end=" ")
        try:
            run["_prior"] = prior
            result = measure([binary, *flags], home, root, expected, args.timeout, run, raw)
            print(f"{run['fresh_s']:.4f}s", flush=True)
            return result
        except Exception as exc:
            run["error"] = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            run.pop("_prior", None)
            (args.output / run["transcript"]).write_bytes(raw)
            save(args.output, report)

    def repeat(phase, home, expected):
        if channel == "pty":
            launch(phase, home, expected, tree)
            return
        with tempfile.TemporaryDirectory(dir=TMP) as temp:
            clean = Path(temp)
            if command == "scan":
                journal, = (home / "drift").glob("storage-*.json")
                (clean / "drift").mkdir()
                shutil.copyfile(journal, clean / "drift" / journal.name)
            actual = launch(phase, home, expected)
            reference = launch(phase + "-reconciled", clean, expected)
            same = comparable(actual, command) == comparable(reference, command)
            report["runs"][-2]["matches_reconciled"] = same
            if not same:
                raise ValueError(f"{command} {phase} differs from clean reconciliation")

    with tempfile.TemporaryDirectory(dir=TMP) as temp:
        home = Path(temp)
        launch("initial", home, tree)
        if (args.repeat and variant != "mole") or (args.repeat_candidate and variant == "drift"):
            repeat("unchanged", home, tree)
            if tree["kind"] != "sharing":
                with changed(root, tree) as expected:
                    repeat("changed", home, expected)


def benchmark(args, base):
    root = base / "sample"
    base_id = identity(base)
    sample_id = identity(root)
    if args.output.resolve().is_relative_to(base.resolve()):
        raise ValueError("report must be outside the fixture")
    manifest = base / "scale.json"
    if manifest.is_symlink() or not manifest.is_file():
        raise ValueError("missing prepared fixture")
    with manifest.open() as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        info = json.load(stream)
        if info["format"] != 1 or info["base"] != base_id or info["sample"] != sample_id:
            raise ValueError("fixture identity mismatch")
        kind, entries = info["kind"], info["entries"]
        validate_scale(kind, entries)
        args.output.mkdir(mode=0o700)
        report = dict(valid=False, macos=platform.mac_ver()[0], arch=platform.machine(), cores=os.cpu_count(),
                      load=os.getloadavg(), free_bytes=shutil.disk_usage(base).free, fixture=info,
                      trials=args.trials, warmups=args.warmups, timeout_s=args.timeout, repeat=args.repeat, repeat_candidate=args.repeat_candidate,
                      terminal=[usage.ROWS, usage.COLS], binaries={}, runs=[], failures=0, timeouts=0)
        save(args.output, report)
        try:
            plan = list(schedule(args, kind))
            binaries = {v: getattr(args, v).resolve() for _, _, v in plan}
            for variant, binary in binaries.items():
                if variant == "mole":
                    if binary.name != "analyze-go":
                        raise ValueError("use analyze-go directly")
                    match = re.search(r"/Cellar/mole/([^/]+)/", str(binary))
                    version = match[1] if match else "unknown"
                else:
                    with tempfile.TemporaryDirectory(dir=TMP) as home:
                        version = subprocess.check_output([binary, "--version"], env=usage.environment(Path(home), root),
                                                          cwd=home, timeout=10, text=True).strip()
                report["binaries"][variant] = dict(version=version, sha256=hashlib.sha256(binary.read_bytes()).hexdigest())
            report["tree"] = inventory(root, kind, entries)
            save(args.output, report)
            try:
                for mode, trial, variant in plan:
                    usage.space(base)
                    series(args, report, binaries[variant], root, mode, trial, variant)
            finally:
                report["unchanged"] = False
                report["unchanged"] = report["tree"] == inventory(root, kind, entries)
            if not report["unchanged"]:
                raise ValueError("fixture changed during benchmark")
            report["summary"] = summary(report["runs"])
            report["valid"] = True
        except Exception as exc:
            report["failures"] = 1
            report["timeouts"] = int(isinstance(exc, (TimeoutError, subprocess.TimeoutExpired)))
            report["error"] = f"{type(exc).__name__}: {exc}"
            print(report["error"], file=sys.stderr)
        finally:
            save(args.output, report)
            print(args.output / "report.json", flush=True)
        return report["failures"]


if __name__ == "__main__":
    sys.exit(main())
