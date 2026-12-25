#!/usr/bin/env python3
"""Reproduce with python3 tests/differential.py --seed 3300 after blood build.

Two real roots batch 2,048 distinct subtrees. Each subtree gets its own seed,
payload length and usage row. Keep all siblings during replay: aliases, notes,
ranking and percentages depend on them. Only report timestamps are volatile.
The two metadata paths are witnessed via macOS interposition, with worker caps
requested from the real CLI. Worker scheduling itself is not deterministic.

Scope: immutable, same-device synthetic fixtures. Clone membership is known by
construction on APFS. Unsupported clonefile is reported, never emulated. Use
a non-root account so permission failures are real. Preview probes exercise
refusals only; live Git, processes, deletion and races have dedicated suites.
"""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import ctypes
from datetime import datetime, timezone
import errno
import json
import os
from pathlib import Path
import random
import re
import shlex
import stat
import subprocess
import sys
import tempfile

from differential_oracle import MIB, NAMES, contents, gravity, inventory, snapshot, usage

HERE = Path(__file__).resolve().parent
WORKERS = (1, 2, 4, 8)
METADATA = ("bulk", "stat")
COMMANDS = ("scan", "usage", "analyze")
# What Analyze is asked about the whole root: metric, depth and period.
RANKINGS = (("allocated", None, None), ("logical", "all", None), ("logical", 2, "created"), ("allocated", 4, "modified"))
BATCH = 1024


def require(condition, reason):
    if not condition:
        raise AssertionError(reason)


def write(path, length, sparse=False):
    path.parent.mkdir(exist_ok=True, parents=True)
    with path.open("xb") as out:
        if sparse:
            out.truncate(length)
        else:
            out.write(b"x" * length)
    return path


def threshold_file(folder, rng):
    name = rng.choice(["server.log", "archive.sqlite", "image.vmdk"])
    threshold = (10 if name.endswith(".log") else 100) * MIB
    write(folder / name, threshold + rng.choice([-1, 0, 1]), sparse=True)


def subtree(root, seed, index):
    rng = random.Random(f"{seed}/{index}")
    base = root / f"case-{index:04d}"
    # A permutation of 1..2048 independent of the directory names. This
    # distinguishes even two trees with identical marker and wrapper choices.
    length = (index * 997 + seed) % (2 * BATCH) + 1
    # Mix shallow marker and threshold cases with multi-level projects. The
    # shallow cases also put file findings and ignored links beside each other.
    if rng.randrange(3):
        folder = base / rng.choice(["", "", "", ".ssh", "Downloads", "node_modules", ".venv"])
        payload = write(folder / rng.choice(["payload", "payload.ips"]), length)
        extra = rng.choice(["package.json", "pyvenv.cfg", "pyproject.toml", "link", "large", "empty.ips"])
        if extra == "link":
            (folder / "link").symlink_to(payload.name)
        elif extra == "large":
            threshold_file(folder, rng)
        else:
            write(folder / extra, 0)
        return payload

    wrapper = rng.choice(["", "", "", "Downloads", ".mcp", ".ssh", "src/lib", "dist", "my folder"])
    project = base / wrapper
    kind = rng.choice([".venv", "env", "node_modules", "dist", ".next/cache",
                       ".pytest_cache", "Downloads", ".ssh", "plain", "archive/data"])
    target = project / kind
    target.mkdir(parents=True)
    if rng.randrange(2):
        write(project / "package.json", 2)
    if kind in ("env", ".venv"):
        if rng.randrange(4):
            write(target / "pyvenv.cfg", 3)
        for version in rng.sample(["3.11", "3.12", "3.13"], rng.randint(1, 2)):
            site = target / "lib" / version / "site-packages"
            for package in rng.sample(["alpha", "beta", "gamma"], rng.randint(1, 3)):
                (site / f"{package}-1.dist-info").mkdir(parents=True)
            write(site / "file.dist-info", 1)
            (site / "link.dist-info").symlink_to("..")
    elif kind == "node_modules":
        for path in (project / "package-lock.json", target / ".package-lock.json"):
            if rng.randrange(4):
                write(path, 2)
        if rng.randrange(3) == 0:
            write(rng.choice([target / ".modules.yaml", project / "yarn.lock"]), 3)
    elif kind == ".pytest_cache":
        if rng.randrange(4):
            write(target / "CACHEDIR.TAG", 1)
        else:
            (target / "CACHEDIR.TAG").symlink_to("missing")

    branch = target / rng.choice(["", "", "cache", "node_modules", "src/a", ".ssh"])
    payload = write(branch / "payload", length)
    if rng.randrange(4) == 0:
        write(branch / "pyproject.toml", 2)
    if rng.randrange(3) == 0:
        write(branch / 'quote" 雪.ips', rng.randint(0, 8193))
    if rng.randrange(3) == 0:
        threshold_file(target, rng)
    if rng.randrange(5) == 0:
        (base / "cycle").symlink_to(".")
        (base / "alias").symlink_to(payload.relative_to(base))
    if index < BATCH and rng.randrange(5) == 0:
        os.link(payload, base / rng.choice(["!early.ips", "zzz.ips"]))
    if rng.randrange(12) == 0:
        write(target / rng.choice([".Trash", ".Trashes"]) / "hidden.ips", 5)
    if rng.randrange(8) == 0:
        for directory, folders, files in os.walk(base):
            for name in ["."] + folders + files:
                path = Path(directory) / name
                if not path.is_symlink():
                    os.utime(path, (1, 1))
    return payload


def clone_fixture(root, partial):
    # Two full clones of the same stream. Add a resource fork after cloning
    # so the shared data bytes and private residual have distinct owners.
    source = write(root / "clone-a", 32768)
    clonefile = ctypes.CDLL(None, use_errno=True).clonefile
    copies = [root / "clone-b", root / "siblings" / "clone-c"]
    for i, dest in enumerate(copies):
        dest.parent.mkdir(exist_ok=True)
        if clonefile(os.fsencode(source), os.fsencode(dest), 0):
            code = ctypes.get_errno()
            if not i and code in (errno.ENOTSUP, errno.ENOSYS):
                return {}
            raise OSError(code, os.strerror(code), dest)
    data = source.stat().st_blocks * 512
    with open(str(source) + "/..namedfork/rsrc", "wb") as fork:
        fork.write(b"r" * 12288)
    if not partial:
        os.link(source, root / "siblings" / "alias")
    mapping = {file.stat().st_ino: data for file in [source] + copies}
    require(len(mapping) == 3 and source.stat().st_blocks * 512 > data > 0, "invalid clone fixture")
    return mapping


def populate(root, seed, partial, locked):
    root.mkdir()
    start = BATCH if partial else 0
    payloads = [subtree(root, seed, i) for i in range(start, start + BATCH)]
    if not partial:
        # Cross-worker ownership, including a path that sorts earlier as a
        # component but later when compared as a slash-joined string.
        for i in range(0, BATCH, 32):
            os.link(payloads[i], payloads[-1-i].parent / "alias.ips")
        os.link(write(root / "a" / "inner.ips", 137), root / "a!.ips")
    write(root / "witness" / "metadata-witness", 11)
    write(root / "deep" / ("d/" * 95) / "last.ips", 321)
    for i in range(257):
        write(root / "wide" / f"f{i:03}", i)
    for name in ("left", "right"):
        write(root / "collection" / name, 60 * MIB, sparse=True)
    write(root / "blocked" / ".ssh" / "private", 42)
    write(root / "blocked" / "node_modules" / "lib", 19)
    write(root / "blocked" / ".pytest_cache" / "CACHEDIR.TAG", 1)
    (root / "blocked" / ".pytest_cache" / "unsafe").symlink_to("..")
    (root / "outside-link").symlink_to(root.parent / "outside")
    os.mkfifo(root / "pipe")
    if partial:
        write(root / ".venv" / ("d/" * 96) / "excluded", 4)
        for path in (root / "unreadable", root / ".venv" / "unreadable", root / "Downloads" / "restricted"):
            write(path / "excluded", 13)
            locked.append(path)
            path.chmod(0)
    return clone_fixture(root, partial)


def compare(expected, actual, where):
    """Strict structural equality with a bounded, path-specific failure."""
    if type(expected) is not type(actual):
        raise AssertionError(f"{where}: expected {type(expected)}, got {type(actual)}")
    if isinstance(expected, dict):
        require(expected.keys() == actual.keys(), f"{where}: differing keys {expected.keys() ^ actual.keys()}")
        for key, value in expected.items():
            compare(value, actual[key], f"{where}.{key}")
    elif isinstance(expected, list):
        for i, (want, got) in enumerate(zip(expected, actual)):
            name = want.get("path", want.get("name", "")) if isinstance(want, dict) else ""
            compare(want, got, f"{where}[{i} {name}]")
        require(len(expected) == len(actual), f"{where}: expected {len(expected)} rows, got {len(actual)}")
    elif expected != actual:
        raise AssertionError(f"{where}: expected {expected!r}, got {actual!r}")


def run_cli(binary, root, env, *args):
    return subprocess.run([binary, *args, "--json"], cwd=root, env=env, stdin=subprocess.DEVNULL,
                          text=True, capture_output=True, timeout=30)


def preview(binary, root, env, scan):
    selected = {
        "blocked/.ssh": "Review only · cannot establish a safe local action",
        "blocked/node_modules": "Missing or conflicting npm install records. Review local changes.",
        "blocked/.pytest_cache": "Changed, shared or sensitive contents. Review manually.",
    }
    findings = {f["path"]: f for f in scan["findings"]}
    for path, reason in selected.items():
        result = run_cli(binary, root, env, "clean", path)
        if scan["skipped"]:
            blocked = json.loads(result.stdout)
            require(result.returncode == 1 and "Partial inventory" in blocked["reason"]
                    and not blocked["eligible"] and blocked["confirmation"] is None
                    and blocked["allocated_bytes"] is None,
                    f"{path}: expected partial preview refusal, got {result.stderr[:256]}")
            continue
        require(result.returncode == 0, f"{path}: {result.stderr[:256]}")
        item = findings[path]
        expected = dict(target=str(root / path), members=[], category="project", keeper="", keeper_id=[],
                        owner=[], logical_bytes=0 if path.endswith(".ssh") else item["logical_bytes"],
                        allocated_bytes=None, eligible=False, unknown=False, reason=reason, confirmation=None,
                        consequence=item["rule"]["impact"] if path.endswith(".pytest_cache") else "",
                        stamp=0, parent_inode=0, content_stamp=0, newest_ns=0)
        compare(expected, json.loads(result.stdout), path)
    return len(selected)


def nanoseconds(text, where):
    match = re.fullmatch(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d{1,9}))?Z", text)
    require(match, f"{where}: invalid timestamp {text!r}")
    seconds = datetime.fromisoformat(match[1]).replace(tzinfo=timezone.utc).timestamp()
    return int(seconds) * 10**9 + int((match[2] or "").ljust(9, "0"))


def retained(scans):
    """The last ten, the newest of each day in two weeks and of each week in
    half a year, by definition. The newest scan comes first."""
    day = 86400 * 10**9
    ends = [nanoseconds(scan["finished"], "history") for scan in scans]
    return [scan for i, scan in enumerate(scans) if i < 10 or any(
        ends[0] - ends[i] <= days * day and all(newer // (unit * day) != ends[i] // (unit * day) for newer in ends[:i])
        for unit, days in ((1, 14), (7, 182)))]


def grown(earlier, report, question, gaps):
    """What two scans of a tree that never changes have to say about growth."""
    metric, depth, period = question
    if period:
        return None
    before = earlier[0] if earlier else None
    size = {key: report[key] if before else 0 for key in ("allocated_bytes", "logical_bytes")}
    return dict(reference=before, reason=None if before else "No earlier scan of this folder",
                before=size, now=size, net_bytes=0, increases_bytes=0, decreases_bytes=0,
                depth=depth if before and depth != "all" else None, automatic_depth=bool(before) and depth is None, changes=[],
                other=dict(before=size, now=size, change_bytes=0),
                not_compared=[dict(path=path, read_before=False, read_now=False) for path in gaps] if before else [])


def check_history(actual, past, question, asked, gaps, finished, whole, where):
    """The scan is saved, lists the ones before it and finds no change. A period
    limits the report and never what is saved, which is the whole folder."""
    saved, listed = actual["history"]["saved"], actual["history"]["earlier"]
    stamp = re.sub(r"\D", "", finished[:19])
    require(re.fullmatch(rf"{stamp[:8]}-{stamp[8:]}(-\d+)?", saved or "") and saved not in [scan["id"] for scan in past],
            f"{where}: scan saved as {saved!r}")
    if past:
        # Only the next report names the time at which a scan began.
        require(listed, f"{where}: the scan before is not listed")
        began = past[0]["started"] = listed[0]["started"]
        require(0 <= nanoseconds(past[0]["finished"], where) - nanoseconds(began, where) < 60 * 10**9, f"{where}: began {began}")
    growth = actual.pop("growth")
    if growth:
        growth["not_compared"].sort(key=lambda row: row["path"])
        spent = nanoseconds(finished, where) - nanoseconds(past[0]["finished"], where) if past else None
        require(growth.pop("elapsed_seconds") == (spent // 10**9 if past else None), f"{where}: elapsed time")
    compare(grown(past, whole, question, gaps) if asked else None, growth, f"{where}.growth")
    compare(dict(saved=saved, reason=None, earlier=past), actual.pop("history"), f"{where}.history")
    past[:] = retained([dict(id=saved, started="", finished=finished, unread=len(gaps),
                             **{key: whole[key] for key in ("allocated_bytes", "logical_bytes", "files")}), *past])


def ranking(binary, root, env, tree, clones, question, past, where):
    """One real ranking against the reference, with the times that it names.
    With past, the scans of this root before it, it also asks for growth."""
    metric, depth, period = question
    gaps = sorted(n.path for n in contents(tree) if n.error)
    asked = past is not None and not period
    status = 2 if gaps or asked and not past else 0
    args = ["analyze", "--root", str(root), "--top", "1000", *(["--logical"] if metric == "logical" else []),
            *(["--depth", str(depth)] if depth else []), *([f"--{period}", "7d"] if period else []), *(["--growth"] if asked else [])]
    result = run_cli(binary, root, env, *args)
    require(result.returncode == status, f"{where}: exit {result.returncode}, {result.stderr[:256]}")
    actual = json.loads(result.stdout)
    finished = actual.pop("measured")
    window, chosen = None, actual.pop("filter")
    require((chosen is not None) == (period is not None), f"{where}: wrong filter")
    if chosen:
        window = ("st_birthtime" if period == "created" else "st_mtime",
                  nanoseconds(chosen["from"], where), nanoseconds(chosen["to"], where))
        require(window[2] - window[1] == 7 * 86400 * 10**9 and chosen["undated_files"] == 0
                and (chosen["field"], chosen["period"]) == (period, "7d"), f"{where}: {chosen}")
    actual["skipped"].sort()
    for row in actual["locations"]:
        meta, times = (root / row["path"]).lstat(), (row.pop("created"), row.pop("modified"))
        require((times[0] is None) == (times[1] is None) == (row["kind"] == "folder"), f"{where}: times of {row['path']}")
        if row["kind"] == "file":
            # Python reads the creation time as a float of a quarter microsecond.
            require(nanoseconds(times[1], where) == meta.st_mtime_ns
                    and abs(nanoseconds(times[0], where) - meta.st_birthtime * 10**9) < 1000, f"{where}: times of {row['path']}")
    expected = gravity(root, tree, clones, metric, depth, window)
    whole = gravity(root, tree, clones, metric, depth) if window and past is not None else expected
    check_history(actual, [] if past is None else past, question, asked, gaps, finished, whole, where)
    expected["skipped"] = sorted(f"{n.path} ({n.error})" for n in contents(tree) if n.error)
    compare(expected, actual, where)
    found = [("scanned folder", actual["context"])] + [("row", row["context"]) for row in actual["locations"]]
    named = Counter(kind for place, context in found if context for kind in (
        place, context["name"], context["part"] or "no part", "around" if context["around"] else "alone"))
    named.update(row["format"] for row in actual["locations"] if row["format"])
    return result.stderr.strip(), len(actual["locations"]), named


def verify(binary, root, probe, clones, partial):
    """Every answer about one root, and what was covered. Nothing writes into
    the root, so its reports and its rankings are asked for at the same time.
    Only the rankings follow each other, because each one lists those before."""
    home, counts, names = root.parent, Counter(), Counter()
    tree = snapshot(root)
    lengths = []
    for child in tree.children:
        if child.name.startswith("case-"):
            payload, = [n for n in contents(child) if n.name in ("payload", "payload.ips")]
            lengths.append(payload.meta.st_size)
    expected = {"scan": inventory(root, tree), "usage": usage(root, tree, clones)}
    env = dict(HOME=str(home), DRIFT_ROOT=str(root), DRIFT_STATE_DIR=str(home / f"state-{root.name}"),
               PATH="/usr/bin:/bin", TMPDIR=str(home))

    def reports():
        done = 0
        for command, report in expected.items():
            status = 2 if partial else 0
            require(bool(report["skipped"]) == partial, "unexpected fixture completeness")
            for mode in METADATA:
                for workers in WORKERS:
                    label = f"{root.name}/{command}/{mode}/{workers}"
                    run_env = dict(env, DRIFT_WORKERS=str(workers), DYLD_INSERT_LIBRARIES=str(probe))
                    if mode == "stat":
                        run_env["DRIFT_METADATA"] = mode
                    result = run_cli(binary, root, run_env, command)
                    require(result.returncode == status, f"{label}: exit {result.returncode}, {result.stderr[:256]}")
                    witness = "bulk=1 scalar=0" if mode == "bulk" else "bulk=0 scalar=1"
                    require(result.stderr.strip() == witness, f"{label}: expected {witness}, got {result.stderr[:256]}")
                    actual = json.loads(result.stdout)
                    timestamp = actual.pop("timestamp" if command == "scan" else "measured")
                    require(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,9})?Z", timestamp),
                            f"{label}: invalid timestamp {timestamp!r}")
                    compare(report, actual, label)
                    done += 1
        return done

    def rankings():
        done = 0
        past = []
        for mode in METADATA:
            witness = "bulk=1 scalar=0" if mode == "bulk" else "bulk=0 scalar=1"
            for workers in WORKERS:
                for question in RANKINGS:
                    label = f"{root.name}/analyze/{mode}/{workers}/{question}"
                    run_env = dict(env, DRIFT_USAGE_WORKERS=str(workers), DYLD_INSERT_LIBRARIES=str(probe))
                    if mode == "stat":
                        run_env["DRIFT_METADATA"] = mode
                    seen, _, _ = ranking(binary, root, run_env, tree, clones, question, past, label)
                    require(seen == witness, f"{label}: expected {witness}, got {seen[:256]}")
                    done += 1
        return done

    # Every tree is also a root of its own. Links into its neighbours then
    # count in full, and its own few files make the rows.
    def alone(child):
        index = int(child.name.removeprefix("case-"))
        question = (("allocated", "logical")[index % 2], (None, "all", 1, 3)[index // 2 % 4], (None, None, "created", "modified")[index // 8 % 4])
        run_env = dict(env, DRIFT_USAGE_WORKERS=str(WORKERS[index // 32 % 4]), DRIFT_METADATA=METADATA[index // 128 % 2])
        return ranking(binary, root / child.name, run_env, snapshot(root / child.name), clones, question, None, f"{root.name}/{child.name}/{question}")[1:]

    with ThreadPoolExecutor(4) as pool:
        asked = [pool.submit(reports), pool.submit(rankings)]
        rows = list(pool.map(alone, [child for child in tree.children if child.name.startswith("case-")]))
        counts["runs"] = sum(one.result() for one in asked)
    counts["partial_runs"] = counts["runs"] * partial
    counts["ranked_trees"] += len(rows)
    counts["ranked_rows"] += sum(count for count, _ in rows)
    for _, named in rows:
        names.update(named)
    counts["previews"] += preview(binary, root, env, expected["scan"])
    counts["trees"] += sum(e["name"].startswith("case-") for e in expected["usage"]["entries"])
    counts["findings"] += len(expected["scan"]["findings"])
    counts["fingerprints"] += sum(bool(f["fingerprint"]) for f in expected["scan"]["findings"])
    counts["skipped"] += len(expected["scan"]["skipped"])
    for node in contents(tree):
        counts["symlinks"] += sum(stat.S_ISLNK(n.meta.st_mode) for n in node.children)
        if node.error == "Permission denied":
            counts["unreadable"] += 1
        if not node.directory:
            counts["hard_link_paths"] += int(node.meta.st_nlink > 1)
            counts["sparse"] += int(node.allocated < node.meta.st_size)
    return lengths, counts, names


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=HERE.parent / "drift")
    parser.add_argument("--seed", type=int, default=3300)
    args = parser.parse_args()
    binary = args.binary.resolve(strict=True)
    print(f"Replay: python3 tests/differential.py --seed {args.seed} --binary {shlex.quote(str(binary))}",
          file=sys.stderr, flush=True)
    require(os.geteuid() != 0, "run as a non-root user to exercise directory refusals")
    counts, names = Counter(), Counter()
    with tempfile.TemporaryDirectory(prefix="drift-oracle-") as tmp:
        home = Path(tmp).resolve()
        probe = home / "probe.dylib"
        build = os.environ.copy()
        # Apple's Python can export a Command Line Tools SDK even when
        # xcode-select points at an older Xcode linker.
        tools = "/Library/Developer/CommandLineTools"
        if not build.get("SDKROOT") or build["SDKROOT"].startswith(tools + "/"):
            if Path(tools, "usr/bin/clang").exists():
                build.setdefault("DEVELOPER_DIR", tools)
        subprocess.run(["/usr/bin/clang", "-dynamiclib", HERE / "differential_probe.c", "-o", probe],
                       env=build, check=True, timeout=30)
        write(home / "outside" / "external.ips", 12345)
        locked = []
        lengths = []
        roots = []
        try:
            for partial in (False, True):
                root = home / ("partial" if partial else "complete")
                roots.append((root, populate(root, args.seed, partial, locked), partial))
            with ThreadPoolExecutor(len(roots)) as pool:
                for payloads, covered, named in pool.map(lambda one: verify(binary, one[0], probe, *one[1:]), roots):
                    lengths.extend(payloads)
                    counts.update(covered)
                    names.update(named)
        finally:
            for path in locked:
                path.chmod(0o700)
    support = {bool(clones) for _, clones, _ in roots}
    require(len(support) == 1, "inconsistent clone support")
    require(sorted(lengths) == list(range(1, 2 * BATCH + 1)), "missing or repeated tree payload")
    for key, value in dict(trees=2 * BATCH, ranked_trees=2 * BATCH, runs=96, partial_runs=48, previews=6, skipped=4, unreadable=3).items():
        require(counts[key] == value, f"expected {value} {key}, got {counts[key]}")
    for key in ("ranked_rows", "findings", "fingerprints", "symlinks", "hard_link_paths", "sparse"):
        require(counts[key] > 0, f"missing {key} coverage")
    require(names.keys() == NAMES, f"names that never occurred or are not expected: {sorted(names.keys() ^ NAMES)}")
    print(json.dumps(dict(ok=True, seed=args.seed, clones=support.pop(), commands=COMMANDS, workers=WORKERS,
                          metadata=METADATA, names=names, **counts), sort_keys=True))


if __name__ == "__main__":
    main()
