#!/usr/bin/env python3
"""Time the daily commands of a developer against their budgets.

    python3 tests/benchmark_workflow.py                      check, test and push of HEAD
    python3 tests/benchmark_workflow.py test --commit main
    python3 tests/benchmark_workflow.py integration

Each command runs as a developer starts it, in a disposable clone of one commit.
A push goes to an empty repository beside that clone, through the real hook, so
nothing leaves this Mac. The time spent waiting for other runs is reported apart.

A wrong outcome ends with status 1. A missed budget does not: budgets are goals
for this Mac and no condition for a merge or a release."""

import argparse
import contextlib
import ctypes
import fcntl
import json
import os
from pathlib import Path
import platform
import re
import resource
import signal
import statistics
import subprocess
import sys
import tempfile
import time
from typing import NamedTuple


ROOT = Path(__file__).resolve().parents[1]
# The lock of scripts/verify-release. Whoever loads this Mac takes it.
LOCK = Path(tempfile.gettempdir()) / "drift-program-tests.lock"
EVERY = ("cold", "no change", "ordinary edit", "shared edit")
# Seconds. A case without a goal is missing here, so no figure looks like one.
TARGETS = {
    "check": dict.fromkeys(EVERY, 2),
    "test": {"cold": 45, "ordinary edit": 15},
    "push": dict.fromkeys(EVERY, 30),
    "integration": {"cold": 180},
}
# With more work than this by others, in cores, a miss may not be Drift's.
QUIET = 1.0
# For one command. The slowest takes a few minutes on a busy Mac.
LIMIT = 1800
# Every push runs it afresh, because it holds the removal itself to every rule.
REAL_FILES = "PASS (uncached) drift.exhaustive commits on real files obey consent access expiry rules and identity"


class Edit(NamedTuple):
    file: str
    old: str
    new: str


# The first two change compiled code and keep its behavior, so every test still
# passes. All of them leave the text of the registered mutants alone. Otherwise
# the push check stops at that and never reaches a proof.
ORDINARY = Edit("src/gravity/rank.blood",
                "for spot in spots { if spot.depth <= depth { held += amount(spot.size, lens) } }",
                "for spot in spots {\n            if spot.depth > depth { continue }\n            held += amount(spot.size, lens)\n        }")
SHARED = Edit("src/cleanup/decisions.blood",
              "    FileKey { device: meta.dev, inode: meta.inode }",
              "    let key = FileKey { device: meta.dev, inode: meta.inode }\n    key")
# Any reply is then enough to remove something, and this proof has to notice it.
BROKEN = Edit("src/cleanup/decisions.blood", 'reply == "${phrase}\\n"', 'reply == "${phrase}\\n" || (tty && reviewed == current && !reply.is_empty())')
CONSENT = "drift.exhaustive cleanup consent and live eligibility"
# A name that does not exist, for the command that runs no proof.
UNKNOWN = BROKEN._replace(new="no_such_rule(phrase)")


class Case(NamedTuple):
    name: str
    edit: object = None
    # Text that the failure has to show, or None when the command has to pass.
    shows: object = None


class Run(NamedTuple):
    # None when it was stopped at the time limit.
    exit: object
    output: str
    seconds: float
    # Cores that everything else on this Mac kept busy meanwhile.
    others: float


def cases(command):
    if command == "integration":
        return (Case("cold"),)
    broken, shows = (UNKNOWN, "no_such_rule") if command == "check" else (BROKEN, CONSENT)
    return (Case("cold"), Case("no change"), Case("ordinary edit", ORDINARY), Case("shared edit", SHARED),
            # The second time, the earlier failure must not have become a pass.
            Case("broken edit", broken, shows), Case("still broken", None, shows))


def apply(folder, edit):
    path = folder / edit.file
    body = path.read_text()
    if body.count(edit.old) != 1:
        raise ValueError(f"{edit.file} holds the text to edit {body.count(edit.old)} times, not once. Choose another edit in {Path(__file__).name}")
    path.write_text(body.replace(edit.old, edit.new))


def ticks():
    """How long the cores of this Mac worked: for programs, macOS and nice ones."""
    system = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
    counts, size = (ctypes.c_uint32 * 4)(), ctypes.c_uint32(4)
    if system.host_statistics(system.mach_host_self(), 3, counts, ctypes.byref(size)):
        raise OSError("macOS did not say how busy it is")
    return counts[0], counts[1], counts[3]


def busy_since(before, now):
    """Processor seconds. Each count starts again at zero after 32 bits."""
    return sum((b - a) % 2 ** 32 for a, b in zip(before, now)) / os.sysconf("SC_CLK_TCK")


def own_seconds():
    used = resource.getrusage(resource.RUSAGE_CHILDREN)
    return used.ru_utime + used.ru_stime


def run(command, folder, env, limit=LIMIT):
    """One command with everything that it started. All of it ends with it."""
    before, own, started = ticks(), own_seconds(), time.monotonic()
    with tempfile.TemporaryFile() as log:
        process = subprocess.Popen(command, cwd=folder, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
        try:
            code = process.wait(limit)
        except subprocess.TimeoutExpired:
            code = None
        finally:
            if process.returncode is None:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()
        seconds = time.monotonic() - started
        others = busy_since(before, ticks()) - (own_seconds() - own)
        log.seek(0)
        return Run(code, log.read().decode("utf8", "replace"), seconds, max(0.0, others / seconds))


@contextlib.contextmanager
def turn(path=LOCK):
    """Seconds spent waiting until no other run loads this Mac."""
    started = time.monotonic()
    with open(path, "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("Waiting for another run on this Mac", file=sys.stderr, flush=True)
            fcntl.flock(lock, fcntl.LOCK_EX)
        yield time.monotonic() - started


def waited(output):
    """What an integration run says about its own wait for that lock."""
    told = re.findall(r"(?m)^waited: ([\d.]+) s", output)
    if told:
        return float(told[-1])
    # Older commits only say that they wait, not for how long.
    return None if "Waiting for another run of the program tests" in output else 0.0


def judge(case, result):
    """What is wrong with the outcome, or nothing."""
    if result.exit is None:
        return "stopped at the time limit"
    if case.shows is None:
        return f"failed with status {result.exit}" if result.exit else ""
    if not result.exit:
        return "passed with a broken edit"
    return "" if case.shows in result.output else f"failed without naming {case.shows!r}"


def judge_push(case, result, arrived):
    """Only a commit that passed may arrive, and only with the proof of removals."""
    wrong = judge(case, result)
    if wrong:
        return wrong
    if arrived != (case.shows is None):
        return "a broken commit arrived" if arrived else "the commit did not arrive"
    return "" if case.shows or REAL_FILES in result.output else "the proof of commits on real files did not run"


def environment(base):
    """The settings of this login, without what would change the measured run."""
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(("GIT_", "DRIFT_", "BLOOD_TEST_")) and key not in ("BLOOD_DB", "BLOOD_NO_VERDICT_CACHE", "PYTHONOPTIMIZE")}
    for role in ("AUTHOR", "COMMITTER"):
        env |= {f"GIT_{role}_NAME": "Benchmark", f"GIT_{role}_EMAIL": "benchmark@example.invalid"}
    # No signing, no hooks of the login and no question about trust.
    return env | {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0",
                  "MISE_TRUSTED_CONFIG_PATHS": str(base)}


def prepare(base, name, commit, env):
    """A new clone after its setup, whose only remote is an empty one beside it."""
    folder, remote = base / name, base / f"{name}.git"

    def do(*command, where=folder):
        done = subprocess.run(command, cwd=where, env=env, text=True, capture_output=True)
        if done.returncode:
            raise RuntimeError(f"{' '.join(command)} failed\n{done.stdout}{done.stderr}")
        return done.stdout.strip()

    do("git", "init", "--quiet", "--bare", str(remote), where=base)
    do("git", "clone", "--quiet", "--no-checkout", str(ROOT), str(folder), where=base)
    do("git", "remote", "set-url", "origin", str(remote))
    do("git", "checkout", "--quiet", "-B", "measured", commit)
    do("mise", "run", "setup")
    return folder, remote, do


def measure(command, copy, env):
    """Every case of one command, in the order in which a developer meets them."""
    folder, remote, do = copy
    for number, case in enumerate(cases(command)):
        if case.edit:
            apply(folder, case.edit)
        if command != "push":
            words = ("mise", "run", command, *(["--here"] if command == "integration" else []))
            result = run(words, folder, env)
            yield case, result, judge(case, result)
            continue
        if case.edit:
            do("git", "commit", "--quiet", "--all", "--message", case.name)
        # Without its hook a push would show nothing, and it may only go here.
        if do("git", "config", "--get", "core.hooksPath") != ".githooks" or do("git", "remote", "get-url", "--push", "origin") != str(remote):
            raise RuntimeError("the clone does not push to its own repository through the hook")
        # Git asks the hook about a branch only when the remote has another commit.
        branch = f"refs/heads/case-{number}"
        result = run(("git", "push", "origin", f"HEAD:{branch}"), folder, env)
        head = do("git", "rev-parse", "HEAD")
        yield case, result, judge_push(case, result, f"{head}\t{branch}" in do("git", "ls-remote", str(remote)).splitlines())


def trial(commands, commit, keep):
    with tempfile.TemporaryDirectory(prefix="drift-workflow-") as name:
        base = Path(name).resolve()
        env = environment(base)
        for command in commands:
            copy = prepare(base, command, commit, env)
            # An integration run takes the lock itself and would wait for this one.
            with contextlib.nullcontext() if command == "integration" else turn() as queue:
                for case, result, wrong in measure(command, copy, env):
                    wait = waited(result.output) if queue is None else queue
                    seconds = result.seconds - (wait or 0 if queue is None else 0)
                    wrong = wrong or ("waited for an unknown time" if wait is None else "")
                    print(f"{command}, {case.name}: {seconds:.1f} s, {wrong or 'right'}", file=sys.stderr, flush=True)
                    if keep:
                        (keep / f"{command}-{case.name.replace(' ', '-')}-{time.time_ns()}.log").write_text(result.output)
                    yield dict(command=command, case=case.name, seconds=seconds, queue=wait, others=result.others, exit=result.exit, wrong=wrong)
                    # What follows builds on this case, so it would mean nothing.
                    if wrong and case.shows is None:
                        break


def standing(seconds, target, others):
    """How a time compares with its budget, and whether to measure it again."""
    if target is None:
        return "no target"
    if seconds < target:
        return "met"
    return f"{seconds - target:.1f} s over" + (", busy Mac: repeat" if others > QUIET else "")


def summary(rows):
    """The median of each case, with the other work during its runs."""
    found = []
    for command, case in dict.fromkeys((row["command"], row["case"]) for row in rows):
        group = [row for row in rows if (row["command"], row["case"]) == (command, case)]
        seconds, others = (statistics.median(row[name] for row in group) for name in ("seconds", "others"))
        queues = [row["queue"] for row in group]
        target = TARGETS[command].get(case)
        found.append(dict(command=command, case=case, runs=len(group), seconds=seconds, target=target, standing=standing(seconds, target, others),
                          others=others, queue=None if None in queues else max(queues), wrong=[row["wrong"] for row in group if row["wrong"]]))
    return found


def table(found):
    yield "| Command | Case | Time | Target | Result | Outcome | Waited before | Other work |"
    yield "| --- | --- | ---: | ---: | --- | --- | ---: | ---: |"
    for row in found:
        target = "none" if row["target"] is None else f"{row['target']} s"
        queue = "unknown" if row["queue"] is None else f"{row['queue']:.0f} s"
        outcome = f"WRONG: {row['wrong'][0]}" if row["wrong"] else "right"
        yield f"| {row['command']} | {row['case']} | {row['seconds']:.1f} s | {target} | {row['standing']} | {outcome} | {queue} | {row['others']:.1f} cores |"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("commands", nargs="*", metavar="COMMAND", help="check, test, push or integration. The first three by default")
    parser.add_argument("--commit", default="HEAD", help="the commit to measure, never the files beside it")
    parser.add_argument("--trials", type=int, default=1, help="repeat everything in new clones and report medians")
    parser.add_argument("--save", type=Path, metavar="DIR", help="keep every figure and the output of every run")
    options = parser.parse_args()
    commands = options.commands or ["check", "test", "push"]
    if set(commands) - set(TARGETS) or options.trials < 1:
        parser.error(f"choose from {', '.join(TARGETS)} and at least one trial")
    if sys.platform != "darwin":
        sys.exit("The budgets are for a Mac")
    commit = subprocess.check_output(["git", "rev-parse", "--verify", "--end-of-options", f"{options.commit}^{{commit}}"], cwd=ROOT, text=True).strip()
    if options.save:
        options.save.mkdir(parents=True, exist_ok=True)
    blood = subprocess.check_output(["blood", "--version"], text=True).split()[1]
    print(f"Commit {commit[:12]}, {time.strftime('%Y-%m-%d %H:%M')}, {os.cpu_count()} cores, macOS {platform.mac_ver()[0]}, Blood {blood}, {options.trials} trial(s)\n", flush=True)
    rows = [row for _ in range(options.trials) for row in trial(commands, commit, options.save)]
    found = summary(rows)
    print("\n".join(table(found)))
    if options.save:
        (options.save / "result.json").write_text(json.dumps(dict(commit=commit, blood=blood, summary=found, runs=rows), indent=2) + "\n")
    return 1 if any(row["wrong"] for row in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
