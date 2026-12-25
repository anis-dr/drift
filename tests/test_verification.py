"""Exercise the gate's failure paths without compiling a second copy of Drift."""

import ast
import contextlib
import fcntl
import io
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest import mock

import pool


ROOT = Path(__file__).resolve().parents[1]
PROOFS = runpy.run_path(str(ROOT / "scripts/verify-proofs"))
RELEASE = runpy.run_path(str(ROOT / "scripts/verify-release"))
MUTATIONS = runpy.run_path(str(ROOT / "scripts/verify-mutations"))
MISSED = MUTATIONS["Missed"]
# Reads the source of the package it is started in, like the real one. The
# text after "value: " says what the test makes of it.
STAND_IN = """#!{python}
import hashlib, json, pathlib, sys, time
if sys.argv[1] == "--version": print("blood 0.0.22"); sys.exit()
if sys.argv[1] == "pkg": sys.exit()
source = pathlib.Path("src/rule.blood").read_text()
value = source.split("value: ")[1].strip()
if sys.argv[1] == "build":
    if value == "broken": sys.exit(1)
    pathlib.Path("drift").write_text("value: kept\\n" if value == "unnoticed" else source)
    sys.exit()
names = sys.argv[2:sys.argv.index("--engine")]
if value == "slow": time.sleep(20)
if value == "silent": sys.exit(1)
good = value in ("kept", "survives", "crashes")
place = 3 if value == "elsewhere" else 2 if "caught" in value else 1
detail = "" if good else f"blood failure: assert failed in drift:x (tests/rule_tests.blood:{place})"
if value == "trap": detail = "blood trap: ensures_violation in assert kept"
observation = dict(engine="native", stop="TimedOut" if value == "limit" else "Complete" if good else "Failed", ran=1, budget_reached=False, detail=detail)
cases = [dict(name=name, engine="native", cached=False, refusal="", cases=1, observation=observation) for name in names]
if value in ("empty", "broken"): cases = []
count = len(cases)
code = 2 if value == "broken" else int(not good)
digest = hashlib.sha256(b"value: kept\\n" if value == "stale" else source.encode()).hexdigest()
print(json.dumps(dict(choices=cases, picked=count, executed=count, passed=count * good, failed=count * (not good), cached=0, skipped=0,
    refused=int(value == "broken"), omitted=0, exit_code=code, ok=good, listing=value == "caught listing", exclusions=[],
    refusals=["did not compile"] if value == "broken" else [], evaluated="" if value == "broken" else digest,
    requested_engine="interp" if value == "caught interp" else "native")))
sys.exit(dict({"caught quietly": 0, "crashes": 139, "caught twice": 3}).get(value, code))
"""


class Verification(unittest.TestCase):
    def test_proof_completion(self):
        for names in PROOFS["SUITES"].values():
            self.check_completion(names)

    def check_completion(self, names):
        observed = dict(engine="native", stop="Complete", ran=1, budget_reached=False)
        choices = [dict(name=name, engine="native", cached=False, refusal=None, cases=1, observation=observed.copy())
                   for name in sorted(names)]
        report = dict(ok=True, listing=False, requested_engine="native", picked=len(names), executed=len(names), passed=len(names),
                      cached=0, failed=0, skipped=0, refused=0, omitted=0, exit_code=0,
                      exclusions=[], refusals=[], choices=choices)
        def check(report):
            PROOFS["check_report"](report, names)
        check(report)
        for field in ("cached", "skipped", "refused", "omitted", "executed"):
            with self.subTest(field=field), self.assertRaises(ValueError):
                check({**report, field: 1})
        for fault in (dict(ok=False), dict(listing=True), dict(requested_engine="interp"), dict(exit_code=1), dict(refusals=["x"])):
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                check({**report, **fault})
        for fault in (dict(engine="interp"), dict(refusal="no"), dict(observation=dict(observed, engine="interp")), dict(name=choices[-1]["name"]), dict(cached=True), dict(cases=0),
                      dict(observation=dict(observed, budget_reached=True)),
                      dict(observation=dict(observed, stop="Incomplete"))):
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                check(dict(report, choices=[dict(choices[0], **fault), *choices[1:]]))

    def test_only_a_push_may_reuse_a_verdict(self):
        seen = dict(engine="native", stop="Complete", ran=1, budget_reached=False)
        case = lambda name, cached: dict(name=name, engine="native", cached=cached, refusal=None, cases=1, observation=dict(seen))
        report = dict(ok=True, listing=False, requested_engine="auto", picked=2, executed=1, passed=2, cached=1, failed=0, skipped=0,
                      refused=0, omitted=0, exit_code=0, exclusions=[], refusals=[], choices=[case("a", True), case("b", False)])
        check = PROOFS["check_report"]
        self.assertEqual(check(report, ["a", "b"], True), 1)
        self.assertEqual(check(dict(report, cached=0, executed=2, choices=[case("a", False), case("b", False)]), ["a", "b"], True), 0)
        for engine in ("auto", "native"):
            with self.subTest(engine=engine), self.assertRaises(ValueError):
                check(dict(report, requested_engine=engine), ["a", "b"])
        for fault in (dict(cached=0), dict(cached=2), dict(executed=2), dict(executed=0), dict(passed=1), dict(failed=1), dict(exit_code=1), dict(requested_engine="native"),
                      dict(choices=[case("a", 1), case("b", False)]), dict(choices=[case("a", "yes"), case("b", False)]), dict(choices=[case("a", True)]),
                      *(dict(choices=[dict(case("a", True), **wrong), case("b", False)]) for wrong in
                        (dict(engine="vm"), dict(refusal="no"), dict(cases=0), dict(observation=dict(seen, engine="vm")), dict(observation=dict(seen, stop="Failed"))))):
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                check(dict(report, **fault), ["a", "b"], True)
        # What the runners ask of Blood, and with which settings.
        mac_only = runpy.run_path(str(ROOT / "scripts/verify-linux"))["MAC_ONLY"]
        with tempfile.TemporaryDirectory() as tmp:
            tool = Path(tmp) / "blood"
            tool.write_text(f"#!{sys.executable}\nimport os, sys\nif sys.argv[1] == '--version': print('blood 0.0.22')\n"
                            "if sys.argv[1] == 'test': print(os.environ.get('BLOOD_NO_VERDICT_CACHE'), *sys.argv[1:], file=sys.stderr); sys.exit(3)\n")
            tool.chmod(0o755)
            env = {key: value for key, value in os.environ.items() if key != "BLOOD_NO_VERDICT_CACHE"}
            for given, asked in (([], "1 test --engine native --timeout 180 --json proofs/"), (["--push"], "None test --timeout 180 --json " + " ".join(sorted(PROOFS["REQUIRED"] - PROOFS["SLOW"])) + " tests/native/"),
                                 (["--mac"], "1 test --engine native --timeout 180 --json " + " ".join(sorted(PROOFS["REQUIRED"] & mac_only)))):
                run = subprocess.run([sys.executable, "-B", ROOT / "scripts/verify-proofs", *given], text=True, capture_output=True,
                                     env={**env, "PATH": f"{tmp}:{env['PATH']}"})
                self.assertEqual((run.returncode, run.stderr.strip()), (3, asked), run)
        # With --mac, both suites together run exactly what Linux leaves out.
        asked = []

        def blood(command, **_):
            asked.extend(command[command.index("--json") + 1:])
            names = command[command.index("--json") + 1:]
            return SimpleNamespace(returncode=0, stdout=json.dumps(dict(report, requested_engine="native", picked=len(names), executed=len(names), passed=len(names), cached=0,
                                                                        choices=[case(name, False) for name in names])))
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        with mock.patch.dict(PROOFS["main"].__globals__, prepare=lambda reuse: self.assertFalse(reuse)), mock.patch.object(subprocess, "run", blood), \
                mock.patch.object(sys, "argv", ["verify-proofs", "--mac"]), contextlib.redirect_stdout(io.StringIO()):
            PROOFS["main"]()
        self.assertEqual(sorted(asked), sorted(mac_only))
        # The user wants the proof of real removals before every push.
        self.assertEqual(PROOFS["SLOW"], {"drift.exhaustive catalog changes never open a personal place"})
        self.assertLess(PROOFS["SLOW"], PROOFS["REQUIRED"])
        self.assertIn("drift.exhaustive commits on real files obey consent access expiry rules and identity", PROOFS["REQUIRED"] - PROOFS["SLOW"])
        self.check_push()
        self.check_misplaced_tests()

    def check_misplaced_tests(self):
        """Declarations in a copy of the two folders, moved like in a refactoring."""
        native, proofs = "tests/native/", "proofs/"

        def declared(root, name):
            space, title = name.split(".", 1) if not name.startswith("drift.dev.") else ("drift.dev", name[10:])
            files = [path for folder in (native, proofs) for path in (root / folder).rglob("*.blood")
                     if f"namespace {space}\n" in path.read_text() and f'\ntest "{title}"' in path.read_text()]
            self.assertEqual(len(files), 1, name)
            return files[0], space, f'\ntest "{title}"'
        slow, dev = min(PROOFS["SLOW"]), "drift.dev.an answer of Git is used whole or not at all"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for folder in (native, proofs):
                shutil.copytree(ROOT / folder, root / folder)
            PROOFS["check_places"](root)
            for name, other in ((min(PROOFS["FRESH"]), native), (slow, native), (min(PROOFS["NATIVE"]), proofs), (dev, proofs)):
                path, space, line = declared(root, name)
                text, moved = path.read_text(), root / other / "moved_tests.blood"
                gone = text.replace(line, "\n// " + line[1:])
                for source, extra, why in (
                        (gone, f"namespace {space}\n{line} {{}}\n", "lacks|declares unregistered"),
                        (gone, "", "lacks .*" + re.escape(name)),
                        (text, f"namespace {space}\n{line} {{}}\n", "declares unregistered .*" + re.escape(name)),
                        # The same title in another namespace is another test.
                        (text.replace(f"namespace {space}\n", "namespace drift.other\n"), "", "lacks .*" + re.escape(name)),
                        (text + line + " {}\n", "", "in all")):
                    path.write_text(source)
                    moved.write_text(extra)
                    with self.subTest(name=name, why=why), self.assertRaisesRegex(ValueError, why):
                        PROOFS["check_places"](root)
                path.write_text(text)
                moved.unlink()
            PROOFS["check_places"](root)
        # Both checks before a merge stop there, before Blood starts any test.
        def misplaced(root):
            self.assertEqual(root, ROOT)
            raise ValueError("misplaced")
        linux = runpy.run_path(str(ROOT / "scripts/verify-linux"))
        asked = mock.Mock()
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        for main, values, argv in ((PROOFS["main"], dict(check_places=misplaced), ["verify-proofs", "--push"]),
                                   (linux["main"], dict(PROOFS=dict(PROOFS, check_places=misplaced, prepare=lambda: None), ask=asked,
                                                        runpy=SimpleNamespace(run_path=lambda path: dict(run_cases=lambda names: None))), ["verify-linux"])):
            with self.subTest(argv=argv), mock.patch.dict(main.__globals__, values), mock.patch.object(sys, "argv", argv), \
                    mock.patch.object(subprocess, "run") as run, self.assertRaisesRegex(SystemExit, "misplaced"):
                main()
            self.assertNotIn("test", [word for call in run.call_args_list for word in call.args[0]])
        asked.assert_not_called()

    def check_push(self):
        """One run of Blood for both suites, each still told on its own."""
        native, real = PROOFS["NATIVE"], "drift.exhaustive commits on real files obey consent access expiry rules and identity"
        proofs = PROOFS["REQUIRED"] - PROOFS["SLOW"]
        self.assertEqual(PROOFS["FRESH"], {real})

        def push(names, reused=(), runs=1):
            calls, said = [], io.StringIO()
            choices = [dict(name=name, engine="native", cached=name in reused, refusal=None, cases=1,
                            observation=dict(engine="native", stop="Complete", ran=1, budget_reached=False)) for name in names]
            report = dict(ok=True, listing=False, requested_engine="auto", picked=len(names), executed=len(names) - len(reused), passed=len(names),
                          cached=len(reused), failed=0, skipped=0, refused=0, omitted=0, exit_code=0, exclusions=[], refusals=[], choices=choices)

            def blood(command, **_):
                calls.append(command)
                return SimpleNamespace(returncode=0, stdout=json.dumps(report))
            with mock.patch.dict(PROOFS["main"].__globals__, prepare=lambda reuse: self.assertTrue(reuse)), mock.patch.object(subprocess, "run", blood), \
                    mock.patch.object(sys, "argv", ["verify-proofs", "--push"]), contextlib.redirect_stdout(said):
                try:
                    PROOFS["main"]()
                finally:
                    self.assertEqual(len(calls), runs)
            return said.getvalue().splitlines()
        names = sorted(proofs | native)
        proof, test = min(proofs - {real}), min(native)
        told = push(names, {proof, test})
        self.assertEqual(sorted(line for line in told if line.startswith("PASS")),
                         sorted(f"PASS ({'reused' if name in (proof, test) else 'uncached'}) {name}" for name in names))
        # The benchmark of the workflow budgets reads these two lines.
        self.assertEqual([line for line in told if not line.startswith("PASS")],
                         [f"proofs/ {len(proofs) - 1} ran, 1 reused", f"tests/native/ {len(native) - 1} ran, 1 reused"])
        with self.assertRaisesRegex(SystemExit, "commits on real files .* has to run every time"):
            push(names, {real})
        for gone in (real, proof, test):
            with self.subTest(gone=gone), self.assertRaisesRegex(SystemExit, "missing .*" + re.escape(gone)):
                push([name for name in names if name != gone])
        for more, why in (("drift.nobody registered this", "not registered .*nobody"), (min(PROOFS["SLOW"]), "not registered .*catalog"), (test, f"{len(names) + 1} in all")):
            with self.subTest(more=more), self.assertRaisesRegex(SystemExit, why):
                push([*names, more])
        # A name of both suites would run once and pass twice. That stops before
        # Blood starts, also for a proof that a push leaves out.
        for name, folder in ((real, "tests/native/"), (min(PROOFS["SLOW"]), "tests/native/"), (test, "proofs/")):
            with self.subTest(name=name), mock.patch.dict(PROOFS["SUITES"], {folder: PROOFS["SUITES"][folder] | {name}}), \
                    self.assertRaisesRegex(SystemExit, "both suites: .*" + re.escape(name)):
                push(names, runs=0)

    def test_matrix_completion(self):
        report = dict(ok=True, seed=3300, trees=2048, ranked_trees=2048, ranked_rows=1706, commands=["scan", "usage", "analyze"],
                      metadata=["bulk", "stat"], workers=[1, 2, 4, 8], runs=96, partial_runs=48,
                      previews=6, skipped=4, unreadable=3, clones=True, findings=2263,
                      fingerprints=111, symlinks=720, hard_link_paths=208, sparse=467)
        check = RELEASE["check_matrix"]
        check(report)
        for key in report:
            with self.subTest(field=key), self.assertRaises(ValueError):
                check({**report, key: 0})
        for change in (dict(seed=3301), dict(workers=[1, 2, 4]), dict(metadata=["bulk"]),
                       dict(runs=95), dict(ranked_trees=2047), dict(clones=False), dict(commands=["scan", "usage"])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                check(dict(report, **change))

    def test_case_completion(self):
        names = sorted(RELEASE["REQUIRED"])
        result = dict(wasSuccessful=lambda: True, skipped=[], expectedFailures=[],
                      passed=names, testsRun=len(names))
        check = RELEASE["check_cases"]
        check(SimpleNamespace(**result))
        for change in (dict(testsRun=len(names)-1), dict(passed=names[1:]),
                       dict(passed=[names[-1], *names[1:]]), dict(skipped=[names[0]]),
                       dict(expectedFailures=[names[0]]), dict(wasSuccessful=lambda: False)):
            with self.assertRaises(ValueError):
                check(SimpleNamespace(**dict(result, **change)))
        # The names of a push are held to the same rule.
        part = dict(result, passed=names[:2], testsRun=2)
        check(SimpleNamespace(**part), set(names[:2]))
        for wanted in (names[:1], names[1:3], names[:3]):
            with self.subTest(wanted=wanted), self.assertRaises(ValueError):
                check(SimpleNamespace(**part), set(wanted))

    def test_cases_in_several_processes_each_count_once(self):
        """The real processes, on small cases beside a copy of tests/pool.py."""
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name).resolve()
            for part in ("pool.py", "libraries.py"):
                (folder / part).write_text((ROOT / "tests" / part).read_text())
            made = folder / "made"
            made.mkdir()
            self.enterContext(mock.patch.dict(os.environ, TMPDIR=str(made)))
            (folder / "test_small.py").write_text(f"""import contextlib, os, select, sys, threading, time, unittest
from pathlib import Path
from unittest import mock
from libraries import library
from pool import Share, mine
LOG = Path({str(folder / "log")!r})
def note(text):
    with LOG.open("a") as log: log.write(text + "\\n")
def keep_a_library():
    # A real folder for the whole process, without a compiler.
    with mock.patch("subprocess.run"): folder = library("").parent
    assert folder.is_dir() and folder.parent == Path({str(made)!r})
    note(f"library {{folder.name}}")
def prepare():
    if "UNPREPARED" in os.environ: sys.exit(5)
    keep_a_library()
class Small(unittest.TestCase):
    def test_a(self): note("a"); print("printed by a")
    def test_b(self): note("b")
    def test_program(self):
        # What every real case starts, and whether it takes it for the simulated one.
        sys.path.append({str(ROOT / "tests")!r})
        import test_cli
        note(f"{{test_cli.BINARY}} {{test_cli.SIMULATED}}")
    def test_shared(self):
        for number in mine(range(7)): note(f"shared {{number}} {{os.getpid()}}")
        for letter in mine("xyz"): note(f"shared {{letter}} {{os.getpid()}}")
    def test_uneven(self):
        for number in mine(range(3 + Share.part)): pass
    def test_library(self): keep_a_library()
    def test_one_part_fails(self):
        for number in mine(range(4)):
            with self.subTest(number): self.assertNotEqual(number, 2, "two is wrong")
    def test_copies(self):
        # A child closes its copies of all open files while it still waits for
        # them, as when Drift looks at a program that has only just started.
        child = os.fork()
        if not child:
            ends = [int(number) for number in os.listdir("/dev/fd") if int(number) > 2]
            def wait(end):
                with contextlib.suppress(OSError, ValueError): select.select([end], [], [])
            for end in ends: threading.Thread(target=wait, args=(end,), daemon=True).start()
            time.sleep(.1)
            for end in ends:
                with contextlib.suppress(OSError): os.close(end)
            os._exit(0)
        os.waitpid(child, 0)
    def test_copies_then_another(self): pass
    def test_fails(self): self.fail("on purpose")
    def test_skips(self): self.skipTest("on purpose")
    @unittest.expectedFailure
    def test_expected(self): self.fail("on purpose")
    def test_ends_the_process(self): os._exit(3)
    def test_alone(self): note("alone begins"); time.sleep(.1); note("alone ends")
    def test_waits(self):
        self.addCleanup(note, "cleaned up")
        keep_a_library()
        for number in range(3):
            with self.subTest(number): note(f"waits {{os.getpid()}}"); time.sleep(60)
""")
            # Stands in for the scanner matrix, which starts programs too.
            (folder / "beside.py").write_text(f"""import os, subprocess, sys, tempfile, time
from pathlib import Path
def note(text):
    with Path({str(folder / "log")!r}).open("a") as log: log.write(text + "\\n")
if sys.argv[1] == "child": note(f"child {{os.getpid()}}"); time.sleep(60)
if sys.argv[1] == "ends": time.sleep(.5); note("beside ends"); print("printed beside")
if sys.argv[1] == "fails": sys.exit(4)
if sys.argv[1] == "leaves": subprocess.Popen([sys.executable, __file__, "child"], stdout=subprocess.DEVNULL); time.sleep(.5)
if sys.argv[1] == "waits":
    Path(tempfile.mkdtemp(), "locked").mkdir(0)
    note(f"beside {{os.getpid()}}")
    subprocess.check_output([sys.executable, __file__, "child"])
""")

            def beside(how, check=str, seconds=30):
                return [([sys.executable, folder / "beside.py", how], check, seconds)]

            def gone(pid):
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    return True
                return False
            pool, log = runpy.run_path(str(folder / "pool.py"), run_name="pool"), folder / "log"

            def run(*cases, **options):
                log.write_text("")
                names = {f"test_small.Small.test_{case}" for case in cases}
                said = io.StringIO()
                with contextlib.redirect_stdout(said):
                    outcome = pool["run"](names, **{"alone": set(), "parts": {}, **options})
                return outcome, names, said.getvalue(), log.read_text().splitlines()
            parts = {"test_small.Small.test_shared": 3}
            outcome, names, said, notes = run("a", "b", "shared", "alone", alone={"test_small.Small.test_alone"}, parts=parts)
            RELEASE["check_cases"](outcome, names)
            self.assertEqual(notes[-2:], ["alone begins", "alone ends"])
            shared = [note.split()[1] for note in notes if note.startswith("shared")]
            self.assertEqual(sorted(shared), sorted("0123456xyz"))
            self.assertRegex(said, r"(?m)^printed by a\ntest_small\.Small\.test_a \.\.\. ok \(\d+\.\d s, 0 starts of Drift\)$")
            self.assertRegex(said, r"(?m)^test_small\.Small\.test_shared \.\.\. ok \(\d+\.\d s in 3 parts, 0 starts of Drift\)$")
            # A process still hears its next case after that, five times.
            for _ in range(5):
                outcome, names, _, _ = run("copies", "copies_then_another", workers=1)
                RELEASE["check_cases"](outcome, names)
            # The release binary, unless the run names another program.
            # What this process inherited never names one, for no kind of worker.
            shipped, other = f"{ROOT / 'drift'} False", folder / "other"
            for inherited in ({}, dict(TEST_PROGRAM="/usr/bin/false")):
                for options in ({}, dict(alone={"test_small.Small.test_program"})):
                    with self.subTest(inherited=inherited, options=options), mock.patch.dict(os.environ, inherited):
                        self.assertEqual(run("program", **options)[3], [shipped])
                        self.assertEqual(run("program", program=other, **options)[3], [f"{other} True"])
            by_hand = subprocess.check_output([sys.executable, "-B", "-c", "import test_cli; print(test_cli.BINARY, test_cli.SIMULATED)"],
                                              cwd=ROOT / "tests", env=dict(os.environ, TEST_PROGRAM="/usr/bin/false"), text=True)
            self.assertEqual(by_hand.strip(), shipped)
            # Whole, when nobody splits it.
            self.assertEqual(len([note for note in run("shared")[3]]), 10)
            for case, why, options in (("fails", "on purpose", {}), ("skips", "", {}), ("expected", "", {}), ("missing", "has no attribute", {}),
                                       # Without inputs every part would run all of it, and with other inputs in each part some are lost.
                                       ("b", "did not run each input once", dict(parts={"test_small.Small.test_b": 2})),
                                       ("uneven", "did not run each input once", dict(parts={"test_small.Small.test_uneven": 2})),
                                       ("one_part_fails", "two is wrong", dict(parts={"test_small.Small.test_one_part_fails": 2}))):
                with self.subTest(case=case):
                    outcome, names, said, _ = run("a", case, **options)
                    self.assertIn(why, said)
                    self.assertEqual(outcome.testsRun, 2)
                    with self.assertRaisesRegex(ValueError, "critical cases missing or unsuccessful"):
                        RELEASE["check_cases"](outcome, names)
            # Another command has ended before the first case that needs the Mac alone, and its failure counts.
            said = []
            notes = run("a", "alone", alone={"test_small.Small.test_alone"}, beside=beside("ends", said.append))[3]
            self.assertEqual((sorted(notes[:-2]), notes[-2:], said), (["a", "beside ends"], ["alone begins", "alone ends"], ["printed beside\n"]))
            # What it needs is made beside the others, by its own process.
            options = dict(alone={"test_small.Small.test_library"}, prepared={"test_small"})
            outcome, _, _, notes = run("a", "library", beside=beside("ends"), **options)
            made_first, last = [row for row in notes if row.startswith("library")]
            self.assertEqual((len(outcome.passed), made_first, notes[-1]), (2, last, last))
            self.assertIn("beside ends", notes[:-1])
            self.assertEqual(list(made.iterdir()), [])
            with self.assertRaisesRegex(RuntimeError, "test_small ended with 5"), mock.patch.dict(os.environ, UNPREPARED="1"), open(os.devnull, "w") as quiet, contextlib.redirect_stderr(quiet):
                run("a", "library", **options)
            with self.assertRaisesRegex(ValueError, "invalid literal"):
                run("a", beside=beside("ends", int))
            with self.assertRaisesRegex(RuntimeError, "ended with 4"):
                run("a", beside=beside("fails"))
            with self.assertRaisesRegex(RuntimeError, "ended with 1"), mock.patch.dict(os.environ, PYTHONUNBUFFERED="1"):
                run("a", beside=beside("waits", seconds=1.5))
            for row in log.read_text().splitlines():
                self.assertTrue(row == "a" or gone(int(row.split()[1])), row)
            # Nothing that it started is left, even when it ended well.
            child = [row for row in run("a", beside=beside("leaves"))[3] if row.startswith("child")]
            self.assertTrue(child and gone(int(child[0].split()[1])), child)
            self.assertEqual(list(made.iterdir()), [])
            with self.assertRaisesRegex(RuntimeError, r"test_ends_the_process ended with 3\. Before that it ran (no case|test_small\.Small\.test_a)"):
                run("a", "ends_the_process")
            # What a process made for all its cases goes with it, after success and failure.
            for options in ({}, dict(alone={"test_small.Small.test_library"})):
                outcome, names, _, notes = run("library", "fails", **options)
                self.assertEqual((outcome.passed, len(notes)), (["test_small.Small.test_library"], 1))
                self.assertEqual(list(made.iterdir()), [])
            with self.assertRaisesRegex(RuntimeError, "ended with 3"):
                run("library", "ends_the_process", workers=2)
            self.assertEqual(list(made.iterdir()), [])
            # Nothing goes on after a run that was interrupted or killed, and
            # nothing stays. The next run gets the lock when all have ended.
            (folder / "gate.py").write_text(f"""import fcntl, pool, signal, sys
signal.signal(signal.SIGINT, signal.default_int_handler)
lock = open({str(folder / "lock")!r}, "w")
fcntl.flock(lock, fcntl.LOCK_EX)
pool.run(set(sys.argv[1:]), beside=[([sys.executable, {str(folder / "beside.py")!r}, "waits"], print, 60)], held=(lock.fileno(),))
""")
            for number in (signal.SIGINT, signal.SIGTERM, signal.SIGKILL):
                for cases in (("test_small.Small.test_waits",), ()):
                    with self.subTest(signal=number, cases=cases):
                        log.write_text("")
                        gate = subprocess.Popen([sys.executable, "-B", folder / "gate.py", *cases], cwd=folder, stderr=subprocess.DEVNULL)
                        self.addCleanup(gate.wait)
                        self.addCleanup(gate.kill)
                        end, wanted = time.monotonic() + 20, {"beside", "child", *(["library", "waits"] if cases else [])}
                        while {row.split()[0] for row in log.read_text().splitlines()} != wanted or not log.read_text().endswith("\n"):
                            self.assertLess(time.monotonic(), end)
                            time.sleep(.02)
                        started = [int(row.split()[1]) for row in log.read_text().splitlines() if not row.startswith("library")]
                        with (folder / "lock").open("w") as lock:
                            with self.assertRaises(BlockingIOError):
                                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                            # To this process alone, as from another one and not from a terminal.
                            gate.send_signal(number)
                            while True:
                                try:
                                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                                    break
                                except BlockingIOError:
                                    self.assertLess(time.monotonic(), end)
                                    time.sleep(.005)
                            notes = sorted(row.split()[0] for row in log.read_text().splitlines())
                            left = list(made.iterdir())
                            # A process gives up the lock a moment before it is gone itself.
                            time.sleep(.2)
                            self.assertEqual([pid for pid in started if not gone(pid)], [])
                        self.assertEqual((notes, left), (sorted([*wanted, *(["cleaned"] if cases else [])]), []))

    def test_the_cases_that_run_alone_or_in_parts_are_registered(self):
        pool = runpy.run_path(str(ROOT / "tests/pool.py"))
        self.assertLessEqual(pool["ALONE"] | set(pool["PARTS"]), RELEASE["REQUIRED"])
        self.assertFalse(pool["ALONE"] & set(pool["PARTS"]))
        self.assertLessEqual({name for name in RELEASE["REQUIRED"] if name.startswith("test_performance.")}, pool["ALONE"])
        # Only a case that is named gets simulated answers. A new one is live.
        simulated = pool["simulated"](RELEASE["REQUIRED"] | {"test_sweep.Sweep.test_new"})
        self.assertEqual(simulated, pool["SIMULATED"])
        self.assertLessEqual(pool["NEIGHBOR"], simulated)
        self.assertFalse(simulated & pool["ALONE"])
        # These are about what macOS says of other programs and their open files.
        self.assertFalse({name.split(".")[0] for name in simulated} & {"test_guards", "test_busy", "test_performance", "test_clean", "test_bulk", "test_clones", "test_allocation", "test_verification"})
        self.assertFalse(simulated & {
            "test_other.Other.test_an_app_that_could_be_running_is_left_alone",
            "test_other.Other.test_changes_after_the_review_are_seen",
            "test_overlap.Overlap.test_what_changes_before_the_removal_stays_whole",
            "test_overlap.Overlap.test_what_changes_during_the_removal_is_never_taken",
            "test_sweep.Sweep.test_a_file_opened_after_removal_began_is_kept",
            "test_sweep.Sweep.test_a_process_without_descriptors_does_not_block_the_check",
            "test_sweep.Sweep.test_change_after_review_and_open_files_are_kept",
            "test_sweep.Sweep.test_system_files_are_bound_to_their_reviewed_identity"})

    def test_a_simulated_case_that_needs_a_real_answer_fails(self):
        """The simulated program sees no open file and no other program, so a
        case that has one would pass without its check."""
        with tempfile.TemporaryDirectory() as name:
            tests, drift = Path(name).resolve() / "copy/tests", Path(name).resolve() / "drift"
            tests.mkdir(parents=True)
            (tests / "pool.py").write_text((ROOT / "tests/pool.py").read_text())
            shutil.copyfile("/bin/sleep", drift)
            drift.chmod(0o755)
            # macOS ends a copy of its own programs that still has their signature.
            subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", drift], check=True, capture_output=True)
            (tests / "test_small.py").write_text(f"""import contextlib, os, pty, signal, subprocess, sys, tempfile, time, unittest
from pool import Watch
DRIFT, OTHER = {str(drift)!r}, ["/bin/sleep", "60"]
class Small(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = os.path.join(folder.name, "file")
        with open(self.file, "w"): pass
    def start(self, *command):
        child = subprocess.Popen(command, stdin=subprocess.DEVNULL)
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        return child
    def test_plain(self):
        # A write between two steps and a program that has ended are fine.
        subprocess.run(["/usr/bin/true"], check=True)
        self.start(DRIFT, "60")
        with open(self.file, "a"): pass
        sys.audit("drift.session")
    def test_harness(self):
        # So are a file of the harness, one without a name and a copy of this
        # process that has started nothing yet.
        with open(self.file, "ab") as clock, tempfile.TemporaryFile():
            Watch.ours.add(os.path.realpath(clock.name))
            copy = os.fork()
            if not copy: time.sleep(60)
            self.addCleanup(os.waitpid, copy, 0)
            self.addCleanup(os.kill, copy, signal.SIGKILL)
            self.start(DRIFT, "60")
            sys.audit("drift.session")
    def test_held_before(self):
        with open(self.file): self.start(DRIFT, "60")
    def test_held_append(self):
        with open(self.file, "ab"): self.start(DRIFT, "60")
    def test_held_update(self):
        with open(self.file, "r+b"): self.start(DRIFT, "60")
    def test_held_folder(self):
        folder = os.open(os.path.dirname(self.file), os.O_RDONLY)
        self.addCleanup(os.close, folder)
        self.start(DRIFT, "60")
    def test_held_inside(self):
        with contextlib.chdir(os.path.dirname(self.file)): self.start(DRIFT, "60")
    def test_held_later(self):
        self.start(DRIFT, "60")
        with open(self.file, "ab"): sys.audit("drift.session")
    def test_held_beside(self):
        self.start(DRIFT, "60")
        with open(self.file), open(os.devnull): pass
    def test_python(self):
        self.start(sys.executable, "-c", "import time; time.sleep(60)")
        self.start(DRIFT, "60")
    def test_program(self):
        self.start(*OTHER)
        self.start(DRIFT, "60")
    def test_program_later(self):
        self.start(DRIFT, "60")
        self.start(*OTHER)
        sys.audit("drift.session")
    def test_terminal(self):
        self.start(*OTHER)
        pid, fd = pty.fork()
        if not pid: os.execv(DRIFT, ["drift", "0"])
        os.waitpid(pid, 0)
        os.close(fd)
""")
            pool = runpy.run_path(str(tests / "pool.py"), run_name="pool")
            wrong = {**{f"held_{how}": "held .* open" for how in ("before", "append", "update", "folder", "inside", "later", "beside")},
                     **dict.fromkeys(("program", "program_later", "terminal"), "ran /bin/sleep"), "python": "ran .*[Pp]ython.*"}
            fine = {f"test_small.Small.test_{case}" for case in ("plain", "harness")}
            names = fine | {f"test_small.Small.test_{case}" for case in wrong}
            # Every process keeps the lock of the run, which is no file of a case.
            lock = self.enterContext(tempfile.NamedTemporaryFile())
            for program, passed in ((None, names), (drift, fine)):
                with self.subTest(program=program), contextlib.redirect_stdout(io.StringIO()) as said:
                    outcome = pool["run"](names, alone=set(), parts={}, program=program, held=(lock.fileno(),))
                self.assertEqual(set(outcome.passed), passed, said.getvalue())
            for case, why in wrong.items():
                self.assertRegex(said.getvalue(), rf"test_{case} {why} beside a program that cannot see it")

    def test_nothing_for_tests_can_be_in_the_program_that_ships(self):
        source = (ROOT / "tests/native/simulated.blood").read_text()
        self.assertIn('Env.var("TEST_CLOCK")', source)
        with tempfile.TemporaryDirectory() as name, contextlib.chdir(name):
            calls = [f"drift_activity_{name} ".encode() for name in ("refresh", "path", "file", "program", "related")]
            every, clock, simulated = b"".join(calls), b"a TEST_CLOCK b ", ("drift.simulated.main", "other")
            for given, inside, wrong in (
                    ((), every, None),
                    ((), every + clock, "reads the clock"),
                    # Only the other layer: no answer about any program, and one that is missing.
                    ((), b"drift", r"only with \[\]"),
                    *(((), every.replace(call, b""), "only with") for call in calls),
                    (simulated, clock, None),
                    (simulated, b"drift", "does not read the clock"),
                    *((simulated, clock + call, "only with") for call in calls)):
                def blood(command, **_):
                    self.assertEqual(command, ["blood", "build", "--release", *([given[0], "-o", given[1]] if given else [])])
                    Path(given[1] if given else "drift").write_bytes(inside)
                with self.subTest(given=given, inside=inside), mock.patch.object(subprocess, "run", blood), \
                        self.assertRaisesRegex(ValueError, wrong) if wrong else contextlib.nullcontext():
                    RELEASE["build"](*given)

    def test_the_documented_counts_are_the_registered_ones(self):
        """The table is written by hand, so a check cannot disappear unnoticed."""
        proofs, native = (PROOFS["SUITES"][folder] for folder in ("proofs/", "tests/native/"))
        positive = [name for name in proofs if name.startswith("drift.exhaustive ")]
        mutants, program = MUTATIONS["MUTANTS"], list(filter(MUTATIONS["is_program"], MUTATIONS["MUTANTS"]))
        counts = [
            f"| Named proofs | {len(proofs)}: {len(positive)} positive graphs and {len(proofs) - len(positive)} required counterexamples |",
            f"| Native tests | {len(native)} |",
            f"| Critical cases | {len(RELEASE['REQUIRED'])} |",
            f"| Mutants | {len(mutants)}: {len(mutants) - len(program)} for proofs and native tests, {len(program)} for the program |"]
        table = (ROOT / "VERIFICATION.md").read_text().split("### Current counts\n")[1].split("\n### ")[0]
        rows = [row.rsplit(" [", 1)[0] for row in table.splitlines() if "](scripts/" in row]
        self.assertEqual(rows, counts, "VERIFICATION.md, Current counts")
        # A critical case that was renamed or removed must not wait for a release.
        defined = {f"{path.stem}.{group.name}.{case.name}" for path in (ROOT / "tests").glob("test_*.py")
                   for group in ast.parse(path.read_text()).body if isinstance(group, ast.ClassDef)
                   for case in group.body if isinstance(case, ast.FunctionDef)}
        self.assertEqual(sorted(RELEASE["REQUIRED"] - defined), [])

    def test_the_routine_check_runs_all_that_linux_can(self):
        linux = runpy.run_path(str(ROOT / "scripts/verify-linux"))
        scope, mac_only = linux["main"].__globals__, linux["MAC_ONLY"]
        registered = set().union(*PROOFS["SUITES"].values())
        self.assertLess(mac_only, registered)
        self.assertLess(linux["GATE"], RELEASE["REQUIRED"])
        names = registered - mac_only
        seen = dict(engine="native", stop="Complete", ran=1, budget_reached=False, detail="")
        report = dict(ok=True, listing=False, requested_engine="native", picked=len(names), executed=len(names), passed=len(names), cached=0,
                      failed=0, skipped=0, refused=0, omitted=0, exit_code=0, exclusions=[], refusals=[],
                      choices=[dict(name=name, engine="native", cached=False, refusal="", cases=1, observation=seen) for name in sorted(names)])

        def run(report=report, listed=registered, gate=lambda names: None, check=0):
            done = []

            def ask(*command):
                done.append(command)
                return dict(choices=[dict(name=name) for name in listed]) if command[0] == "--list" else report

            def blood(command, **_):
                done.append(tuple(command))
                if check:
                    raise subprocess.CalledProcessError(check, command)
            err = io.StringIO()
            with mock.patch.dict(scope, ask=ask, PROOFS={**PROOFS, "prepare": lambda: done.append("uncached")}), mock.patch.object(subprocess, "run", blood), \
                    mock.patch.object(runpy, "run_path", lambda path: {"run_cases": lambda names: done.append(names) or gate(names)}), \
                    mock.patch.object(sys, "argv", ["verify-linux"]), contextlib.redirect_stdout(io.StringIO()) as said, contextlib.redirect_stderr(err):
                linux["main"]()
            self.assertIn(f"PASS {len(names)} proofs and native tests on Linux. {len(mac_only)} need a Mac", said.getvalue())
            return done
        here = os.getcwd()
        self.addCleanup(os.chdir, here)
        self.assertEqual(run(), ["uncached", linux["GATE"], ("blood", "check"), ("--list", "proofs/", "tests/native/"),
                                 (*sorted(names), "--engine", "native", "--timeout", "180")])
        first, *rest = report["choices"]
        failed = dict(first, observation=dict(seen, stop="Failed", detail="assert"))
        for fault, given, why in (
                ("new test", dict(listed=registered | {"drift.new"}), "not registered .*drift.new"), ("lost test", dict(listed=names), "missing"),
                ("failed", dict(report=dict(report, choices=[failed, *rest], passed=len(rest), failed=1, ok=False, exit_code=1)), "expected passed"),
                ("needs a Mac", dict(report=dict(report, refused=1, refusals=[dict(name=first["name"], why="link")])), "MAC_ONLY"),
                ("cached", dict(report=dict(report, cached=1)), "expected cached=0"), ("one less", dict(report=dict(report, choices=rest)), "missing")):
            with self.subTest(fault=fault), self.assertRaisesRegex(SystemExit, why):
                run(**given)
        with self.assertRaises(subprocess.CalledProcessError):
            run(check=1)
        with self.assertRaises(ValueError):
            run(gate=lambda names: RELEASE["check_cases"](SimpleNamespace(wasSuccessful=lambda: False, passed=[]), names))
        # The one job of the workflow is the result that a merge asks for.
        text = (ROOT / ".github/workflows/proofs.yml").read_text()
        for line in ("  pull_request:\n", "    branches: [main]\n", "    name: Required checks\n", "        run: scripts/verify-linux\n"):
            self.assertIn(line, text)
        for word in ("macos", "continue-on-error", "paths", " if:"):
            self.assertNotIn(word, text)

    def test_the_release_and_push_checks_run_their_whole_work(self):
        order = ["prepare", "run_proofs", "build", "run_cases", "matrix", "run_mutants"]
        done = []
        fakes = {name: lambda *given, name=name: done.append((name, *given)) for name in order}

        def cases(names, beside=(), **options):
            done.append(("run_cases", names, *options.items()))
            for work in beside:
                done.append(work)
        fakes.update(run_cases=cases, matrix=lambda: ("matrix",), mac_only=lambda: ("mac_only",))
        # One lock for the whole gate, so that program tests never overlap. This
        # test runs before a push and inside such a run, so it takes no real one.
        fakes["alone"] = lambda: contextlib.nullcontext(done.append(("alone",)))
        with mock.patch.dict(RELEASE["main"].__globals__, fakes), mock.patch.object(sys, "argv", ["verify-release"]):
            RELEASE["main"]()
        self.assertEqual(done, [("prepare",), ("alone",), *((name, RELEASE["REQUIRED"]) if name == "run_cases" else (name,) for name in order[1:])])
        run_path = runpy.run_path
        beside = []

        @contextlib.contextmanager
        def popen(command):
            beside[:] = command
            answer = SimpleNamespace(returncode=0)
            yield answer
            try:
                fakes["run_cases"](set(command[5:]))
            except ValueError:
                answer.returncode = 1

        def start(script, *given):
            done.clear()
            program = run_path(str(ROOT / "scripts" / script))
            with mock.patch.object(runpy, "run_path", lambda path: {**RELEASE, **fakes} if path.endswith("verify-release") else run_path(path)), \
                    mock.patch.object(subprocess, "Popen", popen), \
                    mock.patch.object(sys, "argv", [script, *given]), contextlib.redirect_stdout(io.StringIO()):
                return program["main"]()
        # A push never starts the program. The separate run leaves out no case
        # and reuses nothing.
        start("verify-push")
        linux = run_path(str(ROOT / "scripts/verify-linux"))
        self.assertEqual(done, [("prepare", True), ("build",), ("run_proofs", "--push"), ("run_cases", linux["GATE"])])
        # The process beside the proofs fails when one case is missing.
        for case, code in (("test_drift_has_one_version", 0), ("test_that_is_missing", 1)):
            run = subprocess.run([*beside[:5], f"test_release.Release.{case}"], capture_output=True)
            self.assertEqual(run.returncode, code, run)
        self.assertEqual({name.split(".")[0] for name in linux["GATE"]}, {"test_release", "test_verification"})
        start("verify-integration", "--here")
        fast = pool.simulated(RELEASE["REQUIRED"])
        self.assertEqual(done, [("prepare",), ("alone",), ("build",), ("build", "drift.simulated.main", mock.ANY), ("run_cases", fast, ("program", mock.ANY), ("workers", pool.MORE)), ("mac_only",),
                                ("run_cases", RELEASE["REQUIRED"] - fast), ("matrix",)])
        for step in ("run_cases", "build", "run_proofs", "mac_only", "matrix"):
            def fail(*_, **__):
                raise ValueError(step)
            for script, given in (("verify-push", ()), ("verify-integration", ("--here",))):
                if (script, step) not in (("verify-push", "matrix"), ("verify-push", "mac_only"), ("verify-integration", "run_proofs")):
                    with self.subTest(script=script, step=step), mock.patch.dict(fakes, {step: fail}), \
                            self.assertRaisesRegex((ValueError, SystemExit), "tests of the gate" if (script, step) == ("verify-push", "run_cases") else step):
                        start(script, *given)
        for script, given in (("verify-push", ("x",)), ("verify-integration", ("--all",)), ("verify-integration", ("HEAD", "x"))):
            with self.assertRaisesRegex(SystemExit, "Usage"):
                start(script, *given)
        self.check_integration_of_a_commit()

    def check_integration_of_a_commit(self):
        """The commit is tested, not the files beside it, and its result is
        shown for exactly that commit."""
        with tempfile.TemporaryDirectory() as tmp:
            repo, seen = Path(tmp) / "repo", Path(tmp) / "seen"
            (repo / "scripts").mkdir(parents=True)
            (Path(tmp) / "bin").mkdir()
            env = dict(PATH=f"{tmp}/bin:/usr/bin:/bin", HOME=tmp, TMPDIR=tmp, GIT_CONFIG_NOSYSTEM="1")
            hub = Path(tmp) / "bin/gh"
            hub.write_text(f'#!/bin/sh\necho "$@" >> "{seen}"\n[ ! -e "{tmp}/offline" ] || {{ echo "HTTP 422" >&2; exit 1; }}\n')
            hub.chmod(0o755)

            def git(*args):
                return subprocess.check_output(["git", "-c", "user.name=Test", "-c", "user.email=t@example.org", *args], env=env, cwd=repo, text=True).strip()
            git("init", "-q")
            git("commit", "-q", "--allow-empty", "-m", "before")
            script = repo / "scripts/verify-integration"
            # The copy in the commit only says what it was given.
            script.write_text('#!/bin/sh\ncd "$(dirname "$0")/.."\n[ "$1" = --here ] && [ ! -e .git ] || exit 9\nexit "$(cat code)"\n')
            script.chmod(0o755)
            commits = {}
            for code in "03":
                (repo / "code").write_text(code)
                git("add", ".")
                git("commit", "-qm", code)
                commits[code] = git("rev-parse", "HEAD")
            # On GitHub, main moves without this clone.
            hosted = Path(tmp) / "hosted.git"
            git("init", "-q", "--bare", str(hosted))
            git("remote", "add", "origin", str(hosted))
            git("push", "-q", "origin", "HEAD~2:refs/heads/main", "HEAD:refs/heads/topic")
            git("--git-dir", str(hosted), "update-ref", "refs/heads/main", commits["0"])
            (repo / "code").write_text("5")
            script.write_text((ROOT / "scripts/verify-integration").read_text())

            def run(*given):
                seen.write_text("")
                run = subprocess.run([sys.executable, "-B", script, *given], env=env, cwd=repo, text=True, capture_output=True)
                return run, re.findall(r"statuses/(\w+) -f state=(\w+) -f context=Integration tests \(Mac\)", seen.read_text())
            for given, code, state in (((), "0", "success"), (("HEAD",), "3", "failure")):
                result, shown = run(*given)
                self.assertEqual((result.returncode, shown), (int(code), [(commits[code], "pending"), (commits[code], state)]), result)
            (Path(tmp) / "offline").touch()
            result, _ = run("HEAD")
            self.assertEqual((result.returncode, result.stderr.count("Not shown on GitHub: HTTP 422")), (3, 2), result)
            result, shown = run("HEAD~2")
            self.assertIn("has no scripts/verify-integration", result.stderr)
            self.assertEqual((result.returncode, shown), (1, []))
            # An old copy of main never stands in for the one that is out of reach.
            hosted.rename(hosted.with_name("gone.git"))
            result, shown = run()
            self.assertIn("Cannot get main from GitHub", result.stderr)
            self.assertEqual((result.returncode, shown), (1, []))

    def test_only_a_fresh_failure_at_the_named_place_counts(self):
        mutant = MUTATIONS["Mutant"]("m", "src/a.blood", "a", "b", "drift.t", ("assert kept", '"2" != "1"'))
        seen = dict(engine="native", stop="Failed", ran=1, budget_reached=False,
                    detail='blood failure: assert failed in drift:drift.t#1 (tests/native/a_tests.blood:7)\n"2" != "1"')
        case = dict(name="drift.t", engine="native", cached=False, refusal="", cases=1, observation=seen)
        report = dict(choices=[case], picked=1, executed=1, passed=0, failed=1, cached=0, skipped=0, refused=0, omitted=0,
                      exclusions=[], refusals=[], evaluated="new", ok=False, exit_code=1, listing=False, requested_engine="native")

        def judge(exit, report, line="assert kept == 1"):
            asked = []
            evidence = MUTATIONS["judge_blood"](mutant, MUTATIONS["Run"](exit, report), "old", lambda *place: asked.append(place) or "\n" + line)
            self.assertEqual(asked, [("tests/native/a_tests.blood", 7)])
            self.assertIn(line, evidence)
        judge(1, report)

        def cases(**fault):
            return dict(report, choices=[dict(case, **fault)])

        def observed(**fault):
            return cases(observation=dict(seen, **fault))
        passed = dict(observed(stop="Complete", detail=""), passed=1, failed=0, ok=True, exit_code=0)
        for name, exit, fault, why in (
                ("stopped", None, None, "time limit"), ("stopped after its report", None, report, "time limit"), ("no report", 1, None, "no report"), ("not a report", 1, [report], "no report"),
                ("compile error", 2, dict(report, choices=[], picked=0, executed=0, failed=0, refused=1, refusals=["syntax"], evaluated="", exit_code=2), "exit 2: .*syntax"),
                ("crash after the report", 139, report, "exit 139"), ("killed after the report", -9, report, "exit -9"),
                ("done with a failure", 0, report, "does not fit"), ("failed with a pass", 1, passed, "does not fit"),
                ("another code in the report", 1, dict(report, exit_code=0), "does not fit"), ("ok beside a failure", 1, dict(report, ok=True), "does not fit"),
                ("no test", 1, dict(report, choices=[], picked=0, executed=0, failed=0), "instead of its test"), ("another test", 1, cases(name="drift.other"), "instead of its test"),
                ("two tests", 1, dict(report, choices=[case, case], picked=2), "instead of its test"),
                ("listing", 1, dict(report, listing=True), "listed, refused"), ("refusals", 1, dict(report, refusals=["x"]), "listed, refused"),
                ("refused", 1, dict(report, refused=1), "listed, refused"), ("refused case", 1, cases(refusal="no"), "listed, refused"),
                ("another engine asked for", 1, dict(report, requested_engine="interp"), "another engine"), ("another engine chosen", 1, cases(engine="interp"), "another engine"),
                ("another engine seen", 1, observed(engine="interp"), "another engine"), ("nothing seen", 1, cases(observation=None), "another engine"),
                ("unchanged source", 1, dict(report, evaluated="old"), "old result"), ("unnamed source", 1, dict(report, evaluated=""), "old result"),
                ("cached", 1, dict(report, cached=1), "old result"), ("cached case", 1, cases(cached=True), "old result"),
                ("skipped", 1, dict(report, skipped=1), "completely"), ("omitted", 1, dict(report, omitted=1), "completely"), ("excluded", 1, dict(report, exclusions=["x"]), "completely"),
                ("not executed", 1, dict(report, executed=0), "completely"), ("no case", 1, cases(cases=0), "completely"), ("not run", 1, observed(ran=0), "completely"),
                ("survived", 0, passed, "survived"), ("test limit", 1, observed(stop="TimedOut"), "no verdict"), ("search budget", 1, observed(budget_reached=True), "no verdict"),
                ("nothing failed", 1, dict(report, failed=0), "no verdict"),
                ("trap", 1, observed(detail='blood trap: assert kept "2" != "1"'), "before its assertion"),
                ("other values", 1, observed(detail=seen["detail"].replace('"2"', '"3"')), "somewhere else")):
            with self.subTest(fault=name), self.assertRaisesRegex(MISSED, why):
                judge(exit, fault)
        with self.assertRaisesRegex(MISSED, "somewhere else"):
            judge(1, report, "assert other")

    def test_only_a_changed_program_and_the_named_assertion_count(self):
        mutant = MUTATIONS["Mutant"]("m", "src/a.blood", "a", "b", "test_a.A.test_b", ("self.assertIn(kept", "'x' not found"))
        failure = ["self.assertIn(kept, text)\n'x' not found in ''", True]
        report = dict(ran=1, errors=0, skipped=0, expected=0, failed=[failure])

        def judge(exit, report, built="new"):
            return MUTATIONS["judge_program"](mutant, MUTATIONS["Run"](exit, report), built, "old")
        self.assertEqual(judge(0, report), failure[0])
        for built in ("", "old"):
            with self.subTest(built=built), self.assertRaisesRegex(MISSED, "did not compile"):
                judge(0, report, built)
        other, later = ["self.assertTrue(other)\n'x' not found", True], ["self.assertIn(kept, text)\n'y' not found in ''", True]
        for name, exit, fault, why in (
                ("stopped", None, None, "time limit"), ("no report", 0, None, "no report"), ("failed after its report", 1, report, "exit 1"), ("killed after its report", -9, report, "exit -9"),
                ("no test", 0, dict(report, ran=0), "completely"), ("two tests", 0, dict(report, ran=2), "completely"), ("error", 0, dict(report, errors=1), "completely"),
                ("skipped", 0, dict(report, skipped=1), "completely"), ("expected", 0, dict(report, expected=1), "completely"), ("survived", 0, dict(report, failed=[]), "survived"),
                ("not an assertion", 0, dict(report, failed=[[failure[0], False]]), "somewhere else"), ("another line", 0, dict(report, failed=[other]), "somewhere else"),
                ("other values", 0, dict(report, failed=[later]), "somewhere else"), ("another one too", 0, dict(report, failed=[failure, other]), "somewhere else")):
            with self.subTest(fault=name), self.assertRaisesRegex(MISSED, why):
                judge(exit, fault)

    def test_every_mutant_is_one_change_of_the_current_source(self):
        mutants = MUTATIONS["MUTANTS"]
        check = MUTATIONS["check_mutants"]
        check(mutants)
        first = mutants[0]
        for fault in ((), (first, first), (first, first._replace(name="again")), (first._replace(file="tests/machine.py"),),
                      (first._replace(new=first.old),), (first._replace(at=()),), (first._replace(at=("", "x")),)):
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                check(fault)
        blood = set().union(*PROOFS["SUITES"].values())
        for mutant in mutants:
            with self.subTest(mutant=mutant.name):
                self.assertEqual((ROOT / mutant.file).read_text().count(mutant.old), 1)
                self.assertIn(mutant.test, RELEASE["REQUIRED"] if MUTATIONS["is_program"](mutant) else blood)

    def test_the_mutation_gate_accepts_nothing_but_a_caught_change(self):
        """The whole runner on a small package with a stand-in for Blood."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            package, tools = root / "package", root / "tools"
            for folder in (package / "src", package / "tests", package / "proofs", package / ".blood", tools):
                folder.mkdir(parents=True)
            source = package / "src/rule.blood"
            source.write_text("value: kept\n")
            for name in ("package.blood", "package.lock"):
                (package / name).write_text("")
            (package / "tests/rule_tests.blood").write_text("assert setup\nassert kept\nassert other\n")
            (package / "tests/test_rule.py").write_text(
                "import atexit, os, pathlib, unittest\nTEXT = pathlib.Path('../drift').read_text()\nclass Rule(unittest.TestCase):\n"
                "    def test_kept(self):\n        if 'skips' in TEXT: self.skipTest('x')\n        if 'raises' in TEXT: raise OSError\n"
                "        if 'vanishes' in TEXT: os._exit(0)\n        if 'late' in TEXT: atexit.register(os._exit, 7)\n"
                "        self.assertNotIn('elsewhere', TEXT)\n        self.assertNotIn('caught', TEXT)\n")
            (tools / "blood").write_text(STAND_IN.replace("{python}", sys.executable))
            (tools / "blood").chmod(0o755)
            scope = MUTATIONS["main"].__globals__

            def gate(value, program=False, limit=60):
                """One change beside two that are caught, and what the runner says."""
                blood = lambda name, new: MUTATIONS["Mutant"](name, "src/rule.blood", "kept", new, "drift.rule", ("assert kept",))
                case = lambda name, new: MUTATIONS["Mutant"](name, "src/rule.blood", "value: kept", f"value: {new}", "test_rule.Rule.test_kept", ("self.assertNotIn('caught'", "'caught' unexpectedly found"))
                mutants = (blood("first", "caught"), (case if program else blood)("one", value), case("last", "caught by the program"))
                before, text, out = sorted(path.name for path in root.iterdir()), source.read_text(), io.StringIO()
                with mock.patch.dict(os.environ, PATH=f"{tools}:{os.environ['PATH']}", TMPDIR=str(root)), \
                        mock.patch.dict(scope, ROOT=package, MUTANTS=mutants, LIMIT=limit), mock.patch.object(sys, "argv", ["verify-mutations"]), \
                        mock.patch.object(tempfile, "tempdir", None), contextlib.redirect_stdout(out):
                    try:
                        scope["main"]()
                        code = None
                    except SystemExit as end:
                        code = end.code
                # The package is as it was, and no copy of it is left.
                self.assertEqual(source.read_text(), text)
                self.assertFalse((package / "drift").exists())
                self.assertEqual(sorted(path.name for path in root.iterdir()), before)
                return code, out.getvalue()

            for program, evidence in ((False, "blood failure: .*assert kept"), (True, r"self\.assertNotIn\('caught', TEXT\)")):
                code, text = gate("caught here", program)
                self.assertIsNone(code, text)
                self.assertRegex(text, f"CAUGHT one: {evidence}")
                self.assertIn("PASS 3 mutants caught", text)
            for program, value, why in ((False, "survives", "survived"), (False, "elsewhere", "failed somewhere else"), (False, "broken", "exit 2: .*did not compile"),
                                        (False, "silent", "no report, exit 1"), (False, "slow", "time limit"), (False, "stale", "an old result"),
                                        (False, "empty", "instead of its test"), (False, "limit", "no verdict: TimedOut"), (False, "trap", "before its assertion"),
                                        (False, "crashes", "exit 139"), (False, "caught twice", "exit 3"), (False, "caught quietly", "does not fit"),
                                        (False, "caught listing", "listed, refused"), (False, "caught interp", "another engine"),
                                        (True, "survives", "survived"), (True, "elsewhere", "failed somewhere else"), (True, "broken", "did not compile"),
                                        (True, "unnoticed", "without the change"), (True, "raises", "did not run completely"), (True, "skips", "did not run completely"),
                                        (True, "vanishes", "no report, exit 0"), (True, "caught late", "exit 7")):
                with self.subTest(program=program, value=value):
                    code, text = gate(value, program, 3 if value == "slow" else 60)
                    self.assertEqual(code, "1 of 3 mutants were not caught", text)
                    self.assertRegex(text, f"MISSED one: .*{why}")
            for body in ("value: gone\n", "value: kept kept\n"):
                source.write_text(body)
                with self.subTest(body=body), self.assertRaisesRegex(MISSED, "not once"):
                    scope["change"](package, MUTATIONS["Mutant"]("one", "src/rule.blood", "kept", "x", "drift.rule", ("x",)))
                self.assertEqual(source.read_text(), body)
            # Nothing counts when the unchanged copy already fails.
            source.write_text("value: caught kept\n")
            code, text = gate("caught here")
            self.assertRegex(code, "^Mutation control failed: ")
            self.assertNotIn("CAUGHT", text)
            with mock.patch.object(sys, "argv", ["verify-mutations", "one"]), self.assertRaises(SystemExit) as end:
                scope["main"]()
            self.assertIn("no filters", end.exception.code)

    def test_setup_keeps_every_hook_that_may_exist(self):
        """An unreadable answer about hooks is not the answer that there are none."""
        def own(hooks):
            (hooks / "pre-commit").write_text("#!/bin/sh\necho ran >> hook-ran\n")
            (hooks / "pre-commit").chmod(0o755)

        def closed(hooks):
            own(hooks)
            hooks.chmod(0o111)
            # Root reads every folder, so the case would show nothing there.
            with self.assertRaises(PermissionError):
                os.listdir(hooks)

        def missing(hooks):
            shutil.rmtree(hooks)

        def dangling(hooks):
            shutil.rmtree(hooks)
            hooks.symlink_to("gone")

        def samples(hooks):
            (hooks / "pre-commit.sample").write_text("")

        cases = [(None, samples, True, False), (None, missing, True, False), (None, own, False, True), (None, closed, False, True),
                 (None, dangling, False, False), (".own", samples, False, False), ("", samples, False, False), (".githooks", samples, True, False)]
        for path, prepare, turned_on, runs in cases:
            with self.subTest(path=path, folder=prepare.__name__), tempfile.TemporaryDirectory() as tmp:
                repo, tools = Path(tmp) / "repo", Path(tmp) / "tools"
                tools.mkdir()
                (tools / "blood").write_text("#!/bin/sh\necho \"$@\"\n")
                (tools / "blood").chmod(0o755)
                env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
                env.update(HOME=tmp, XDG_CONFIG_HOME=tmp, GIT_CONFIG_NOSYSTEM="1", PATH=f"{tools}:{env['PATH']}")

                def git(*args, check=True):
                    return subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.com", *args],
                                          cwd=repo, env=env, check=check, text=True, capture_output=True).stdout
                subprocess.run(["git", "init", "-q", repo], env=env, check=True)
                for name in ("scripts/setup", ".githooks/pre-push"):
                    (repo / name).parent.mkdir()
                    shutil.copy2(ROOT / name, repo / name)
                hooks = repo / ".git/hooks"
                hooks.mkdir(exist_ok=True)
                prepare(hooks)
                self.addCleanup(lambda hooks=hooks: hooks.is_dir() and hooks.chmod(0o755))
                if path is not None:
                    git("config", "core.hooksPath", path)
                before = git("config", "--list", "--local")
                for _ in range(2):
                    done = subprocess.run([repo / "scripts/setup"], cwd=tmp, env=env, text=True, capture_output=True)
                    self.assertEqual(done.returncode, 0, done)
                    self.assertIn("pkg fetch\n", done.stdout)
                    self.assertEqual("Left your Git hooks" in done.stdout, not turned_on, done)
                    if turned_on:
                        self.assertEqual(git("config", "core.hooksPath"), ".githooks\n")
                    else:
                        self.assertEqual(git("config", "--list", "--local"), before)
                git("commit", "-q", "--allow-empty", "-m", "one")
                self.assertEqual((repo / "hook-ran").exists(), runs)
                if hooks.is_dir():
                    hooks.chmod(0o755)

    def test_hook_exports_outgoing_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            env = dict(PATH="/usr/bin:/bin", HOME=tmp, TMPDIR=tmp, GIT_CONFIG_NOSYSTEM="1")

            def git(*args):
                return subprocess.check_output(["git", "-c", "user.name=Test", "-c", "user.email=t@example.org",
                                                *args], env=env, cwd=repo, text=True).strip()

            git("init", "-q")
            gate = repo / "scripts" / "verify-push"
            gate.parent.mkdir()
            # Only the store of Blood is left from the push before.
            gate.write_text('#!/bin/sh\ncd "$(dirname "$0")/.."\ncase "$PWD" in */.git/drift-push) ;; *) exit 9 ;; esac\n'
                            '[ ! -e left ] || exit 8\nmkdir -p .blood\necho run >> .blood/runs\ntouch left\n'
                            'value=$(cat marker)\necho "$value"\n[ "$value" != outgoing ] || exit 13\n')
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
            marker.write_text("outgoing")
            git("commit", "-qam", "again")
            push(f"HEAD {git('rev-parse', 'HEAD')} refs/heads/old {zero}")
            self.assertEqual((repo / ".git/drift-push/.blood/runs").read_text(), "run\n" * 5)
            # A commit from before the push check is refused. It gets no other check.
            git("mv", "scripts/verify-push", "scripts/verify-release")
            git("commit", "-qm", "old")
            old = push(f"HEAD {git('rev-parse', 'HEAD')} refs/heads/old {zero}")
            self.assertEqual((old.stdout, old.returncode), ("", 1), old)
            self.assertIn("has no scripts/verify-push", old.stderr)
            self.assertEqual((repo / ".git/drift-push/.blood/runs").read_text(), "run\n" * 5)
            git("reset", "-q", "--hard", "HEAD~1")
            # A file keeps its time as long as its content is the same, whatever
            # its commit says, because Blood reuses nothing for a newer file.
            copy = repo / ".git/drift-push/marker"
            os.utime(copy, (1, 1))
            git("commit", "-q", "--allow-empty", "-m", "same")
            push(f"HEAD {git('rev-parse', 'HEAD')} refs/heads/old {zero}")
            self.assertEqual((copy.read_text(), copy.stat().st_mtime), ("outgoing", 1))
            # Other content of the same size and time is still replaced.
            copy.write_text("OUTGOING")
            os.utime(copy, (1, 1))
            push(f"HEAD {git('rev-parse', 'HEAD')} refs/heads/old {zero}")
            self.assertEqual(copy.read_text(), "outgoing")
            self.assertGreater(copy.stat().st_mtime, 1)
            # The check of another push is waited for.
            with (repo / ".git/drift-push.lock").open("w") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                waiting = subprocess.Popen([ROOT / ".githooks/pre-push"], cwd=repo, env=env, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                self.addCleanup(waiting.kill)
                waiting.stdin.write(f"HEAD {head} refs/heads/topic {zero}\n")
                waiting.stdin.close()
                said = waiting.stderr.readline() + waiting.stderr.readline()
                self.assertIn("Waiting for the check of another push", said)
                self.assertIsNone(waiting.poll())
            self.assertEqual((waiting.stdout.read(), waiting.wait(20)), ("head\n", 0))
            waiting.stdout.close()
            waiting.stderr.close()
