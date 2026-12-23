"""Exercise the gate's failure paths without compiling a second copy of Drift."""

import os
from pathlib import Path
import runpy
import subprocess
import tempfile
from types import SimpleNamespace
import unittest


ROOT = Path(__file__).resolve().parents[1]
PROOFS = runpy.run_path(str(ROOT / "scripts/verify-proofs"))
RELEASE = runpy.run_path(str(ROOT / "scripts/verify-release"))


class Verification(unittest.TestCase):
    def test_proof_completion(self):
        names = PROOFS["REQUIRED"]
        self.assertEqual(len(names), 46)
        observed = dict(engine="native", stop="Complete", ran=1, budget_reached=False)
        choices = [dict(name=name, cached=False, refusal=None, cases=1, observation=observed.copy())
                   for name in sorted(names)]
        report = dict(ok=True, listing=False, picked=len(names), executed=len(names), passed=len(names),
                      cached=0, failed=0, skipped=0, refused=0, omitted=0, exit_code=0,
                      exclusions=[], refusals=[], choices=choices)
        check = PROOFS["check_report"]
        check(report)
        for field in ("cached", "skipped", "refused", "omitted", "executed"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                check({**report, field: 1})
        for fault in (dict(name=choices[-1]["name"]), dict(cached=True), dict(cases=0),
                      dict(observation=dict(observed, budget_reached=True)),
                      dict(observation=dict(observed, stop="Incomplete"))):
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                check(dict(report, choices=[dict(choices[0], **fault), *choices[1:]]))

    def test_matrix_completion(self):
        report = dict(ok=True, seed=3300, trees=2048, commands=["scan", "usage"],
                      metadata=["bulk", "stat"], workers=[1, 2, 4, 8], runs=32, partial_runs=16,
                      previews=6, skipped=4, unreadable=3, clones=True, findings=2263,
                      fingerprints=111, symlinks=720, hard_link_paths=208, sparse=467)
        check = RELEASE["check_matrix"]
        check(report)
        for key in report:
            with self.subTest(field=key), self.assertRaises(ValueError):
                check({**report, key: 0})
        for change in (dict(seed=3301), dict(workers=[1, 2, 4]), dict(metadata=["bulk"]),
                       dict(runs=31), dict(clones=False), dict(commands=["usage"])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                check(dict(report, **change))

    def test_case_completion(self):
        names = sorted(RELEASE["REQUIRED"])
        self.assertEqual(len(names), 113)
        result = dict(wasSuccessful=lambda: True, skipped=[], expectedFailures=[],
                      passed=names, testsRun=len(names))
        check = RELEASE["check_cases"]
        check(SimpleNamespace(**result))
        for change in (dict(testsRun=len(names)-1), dict(passed=names[1:]),
                       dict(passed=[names[-1], *names[1:]]), dict(skipped=[names[0]]),
                       dict(expectedFailures=[names[0]]), dict(wasSuccessful=lambda: False)):
            with self.assertRaises(ValueError):
                check(SimpleNamespace(**dict(result, **change)))

    def test_hook_exports_outgoing_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            env = dict(PATH="/usr/bin:/bin", HOME=tmp, TMPDIR=tmp, GIT_CONFIG_NOSYSTEM="1")

            def git(*args):
                return subprocess.check_output(["git", "-c", "user.name=Test", "-c", "user.email=t@example.org",
                                                *args], env=env, cwd=repo, text=True).strip()

            git("init", "-q")
            gate = repo / "scripts" / "verify-release"
            gate.parent.mkdir()
            gate.write_text('#!/bin/sh\nvalue=$(cat "$(dirname "$0")/../marker")\n'
                            'echo "$value"\n[ "$value" != outgoing ] || exit 13\n')
            gate.chmod(0o755)
            marker = repo / "marker"
            marker.write_text("outgoing")
            git("add", ".")
            git("commit", "-qm", "outgoing")
            outgoing = git("rev-parse", "HEAD")
            marker.write_text("head")
            git("commit", "-qam", "other")
            marker.write_text("dirty")
            head = git("rev-parse", "HEAD")
            zero = "0" * 40

            def push(*updates):
                return subprocess.run([ROOT / ".githooks/pre-push"], cwd=repo, env=env, text=True,
                                      input="".join(line + "\n" for line in updates), capture_output=True)

            for branch in ("main", "feature/check"):
                run = push(f"HEAD {outgoing} refs/heads/{branch} {zero}")
                self.assertEqual(run.stdout, "outgoing\n", run)
                self.assertEqual(run.returncode, 13)
            skipped = push(f"(delete) {zero} refs/heads/old {head}",
                           f"refs/tags/test {outgoing} refs/tags/test {zero}")
            self.assertEqual(skipped.returncode, 0, skipped)
            self.assertEqual(skipped.stdout, "")
            combined = push(f"HEAD {head} refs/heads/topic {zero}",
                            f"HEAD {head} refs/heads/second {zero}",
                            f"HEAD {outgoing} refs/heads/other {head}")
            self.assertEqual(combined.stdout, "head\noutgoing\n", combined)
            self.assertEqual(combined.returncode, 13)
            self.assertEqual(marker.read_text(), "dirty")
