"""The workflow benchmark on a stand-in repository, whose commands take no time."""

import contextlib
import fcntl
import io
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

import benchmark_workflow as bench


ROOT = Path(__file__).resolve().parents[1]
MISE = """[tasks.setup]
run = "git config --local core.hooksPath .githooks"
[tasks.check]
run = "sh judge"
[tasks.test]
run = "sh judge"
[tasks.integration]
run = "scripts/verify-integration"
raw_args = true
"""
# Fails as Blood does on a broken edit, and passes every other source.
JUDGE = """grep -q 'reply.is_empty\\|no_such_rule' src/cleanup/decisions.blood || exit 0
echo 'FAIL CONSENT: no_such_rule'
exit 1
"""
HOOK = """#!/bin/sh
while read -r source oid rest; do
    git show "$oid:src/cleanup/decisions.blood" | grep -q reply.is_empty && { echo 'FAIL CONSENT'; exit 1; }
    echo "REAL_FILES"
done
"""


class Workflow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()

    def repository(self, **files):
        root = self.base / "repository"
        files = {"mise.toml": MISE, "judge": JUDGE, ".githooks/pre-push": HOOK,
                 bench.ORDINARY.file: bench.ORDINARY.old, bench.SHARED.file: f"{bench.SHARED.old}\n{bench.BROKEN.old}\n", **files}
        for name, body in files.items():
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text(body.replace("CONSENT", bench.CONSENT).replace("REAL_FILES", bench.REAL_FILES))
            (root / name).chmod(0o755 if body.startswith("#!") else 0o644)
        env = bench.environment(self.base) | dict(PATH=os.environ["PATH"])
        for words in (("init", "--quiet"), ("add", "."), ("commit", "--quiet", "--message", "all")):
            subprocess.run(["git", *words], cwd=root, env=env, check=True)
        return root

    def measure(self, *commands, **files):
        root = self.repository(**files)
        with patch.object(bench, "ROOT", root), patch.object(bench, "turn", lambda: contextlib.nullcontext(3.0)), contextlib.redirect_stderr(io.StringIO()):
            return list(bench.trial(commands, "HEAD", None)), root

    def test_every_case_runs_and_a_broken_edit_never_arrives(self):
        rows, root = self.measure("check", "test", "push")
        names = ["cold", "no change", "ordinary edit", "shared edit", "broken edit", "still broken"]
        self.assertEqual([(row["command"], row["case"]) for row in rows], [(command, name) for command in ("check", "test", "push") for name in names])
        self.assertEqual([row["wrong"] for row in rows], [""] * 18)
        self.assertEqual([bool(row["exit"]) for row in rows], [False] * 4 + [True] * 2 + [False] * 4 + [True] * 2 + [False] * 4 + [True] * 2)
        self.assertEqual({row["queue"] for row in rows}, {3.0})
        # The measured repository has the same branch and files as before.
        status = subprocess.check_output(["git", "status", "--porcelain", "--branch"], cwd=root, text=True)
        self.assertEqual(len(status.splitlines()), 1)

    def test_a_command_that_misses_a_broken_edit_is_wrong(self):
        rows, _ = self.measure("test", judge="exit 0\n")
        self.assertEqual([row["wrong"] for row in rows], [""] * 4 + ["passed with a broken edit"] * 2)

    def test_a_push_without_the_real_file_proof_is_wrong_and_ends_the_cases(self):
        rows, _ = self.measure("push", **{".githooks/pre-push": "#!/bin/sh\nexit 0\n"})
        self.assertEqual([(row["case"], row["wrong"]) for row in rows], [("cold", "the proof of commits on real files did not run")])

    def test_a_clone_without_the_hook_is_refused(self):
        with self.assertRaisesRegex(RuntimeError, "through the hook"):
            self.measure("push", **{"mise.toml": MISE.replace(".githooks", "elsewhere")})

    def test_an_outcome_needs_the_right_reason(self):
        passing, broken = bench.Case("cold"), bench.Case("broken edit", None, "the proof")
        result = bench.Run(1, "no compiler", 1.0, 0.0)
        self.assertEqual(bench.judge(passing, result), "failed with status 1")
        self.assertIn("without naming", bench.judge(broken, result))
        self.assertEqual(bench.judge(broken, result._replace(output="FAIL the proof")), "")
        self.assertEqual(bench.judge(broken, result._replace(exit=None)), "stopped at the time limit")
        self.assertEqual(bench.judge_push(broken, result._replace(output="FAIL the proof"), True), "a broken commit arrived")
        self.assertEqual(bench.judge_push(passing, result._replace(exit=0, output=bench.REAL_FILES), False), "the commit did not arrive")

    def test_the_wait_of_an_integration_run_is_no_run_time(self):
        self.assertEqual(bench.waited("build: 9 s\n"), 0)
        self.assertEqual(bench.waited("Waiting for another run of the program tests\nwaited: 41.5 s\n"), 41.5)
        self.assertIsNone(bench.waited("Waiting for another run of the program tests\n"))
        script = "#!/bin/sh\n[ $1 = --here ] || exit 1\nsleep .3\necho 'waited: 0.2 s'\n"
        (row,), _ = self.measure("integration", **{"scripts/verify-integration": script})
        self.assertEqual((row["case"], row["wrong"], row["queue"]), ("cold", "", 0.2))
        self.assertGreater(row["seconds"], .1)
        (row,), _ = self.measure("integration", **{"scripts/verify-integration": "#!/bin/sh\necho 'Waiting for another run of the program tests'\n"})
        self.assertEqual((row["wrong"], row["queue"]), ("waited for an unknown time", None))

    def test_waiting_for_another_run_is_measured_apart(self):
        path = self.base / "lock"
        with open(path, "w") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            timer = threading.Timer(.2, fcntl.flock, (held, fcntl.LOCK_UN))
            timer.start()
            with contextlib.redirect_stderr(io.StringIO()), bench.turn(path) as queue:
                self.assertGreater(queue, .1)
            timer.join()

    def test_a_command_that_never_ends_is_stopped_with_its_children(self):
        result = bench.run(("sh", "-c", "echo $$; sleep 60 & wait"), self.base, None, limit=.3)
        self.assertIsNone(result.exit)
        self.assertLess(result.seconds, 30)
        with self.assertRaises(ProcessLookupError):
            for _ in range(200):
                os.killpg(int(result.output), 0)
                threading.Event().wait(.02)

    def test_medians_keep_every_wrong_outcome_and_unknown_wait(self):
        row = dict(command="test", case="ordinary edit", queue=0.0, others=0.2, exit=0, wrong="")
        found, = bench.summary([row | dict(seconds=14.0), row | dict(seconds=40.0, wrong="late", queue=None), row | dict(seconds=16.5)])
        self.assertEqual((found["seconds"], found["runs"], found["standing"], found["wrong"], found["queue"]), (16.5, 3, "1.5 s over", ["late"], None))
        self.assertIn("WRONG: late", "\n".join(bench.table([found])))

    def test_only_a_miss_on_a_busy_mac_has_to_be_repeated(self):
        self.assertEqual(bench.standing(14.9, 15, 9), "met")
        self.assertEqual(bench.standing(15, 15, 0), "0.0 s over")
        self.assertIn("repeat", bench.standing(20, 15, 9))
        self.assertEqual(bench.standing(20, None, 9), "no target")
        self.assertEqual(bench.busy_since((2 ** 32 - 100, 0, 0), (100, 0, 0)), 200 / os.sysconf("SC_CLK_TCK"))

    def test_the_edits_fit_the_source_and_leave_every_mutant_applicable(self):
        mutants = runpy.run_path(str(ROOT / "scripts/verify-mutations"))["MUTANTS"]
        for case in (*bench.cases("check"), *bench.cases("push")):
            if not case.edit:
                continue
            path = self.base / case.edit.file
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text((ROOT / case.edit.file).read_text())
            bench.apply(self.base, case.edit)
            if case.edit != bench.UNKNOWN:
                for mutant in mutants:
                    if mutant.file == case.edit.file:
                        self.assertEqual(path.read_text().count(mutant.old), 1, (case.name, mutant.name))


if __name__ == "__main__":
    unittest.main()
