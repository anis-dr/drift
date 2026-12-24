"""Relations between runs of the real program on one disposable Mac. Changing
the saved rules in a known way must change what Clean offers in a known way,
and no preview may change a file."""
import json
import random
import subprocess
import tempfile
import unicodedata
import unittest

from machine import Machine, Session
from test_cli import BINARY

SEED = 2583
CACHES, LOGS, SUPPORT = "Library/Caches", "Library/Logs", "Library/Application Support"
MARIGOLD, MARIGOLD_2, MARIGOLD_EXTRA = f"{CACHES}/Marigold", f"{CACHES}/Marigold-2", f"{CACHES}/MarigoldExtra"
CUBETIC = f"{CACHES}/Cub\u00e9tic"
LIMA = f"{CACHES}/lima/download/by-url-sha256/aaaa"
LANTERN = f"{LOGS}/Lantern.log"
SCRIPTS, REPORT = f"{SUPPORT}/Parasol/Code Cache/js", f"{SUPPORT}/Parasol/Crashpad/completed/d.dmp"
# What Clean offers without a rule, and a file that makes each one of them.
ITEMS = {MARIGOLD: "leaf/data", MARIGOLD_2: "a", MARIGOLD_EXTRA: "b", CUBETIC: "part.cache", LIMA: "data",
         LANTERN: "", SCRIPTS: "index", REPORT: ""}
# Never offered, whatever the rules say.
PRIVATE = ("Documents/notes.txt", f"{CACHES}/Safe/Report.docx", f"{SUPPORT}/Parasol/Cookies")
# What each rule keeps, written down by hand and not asked from Drift.
OTHERS = {MARIGOLD, MARIGOLD_2, MARIGOLD_EXTRA, CUBETIC}
RULES = {
    f"path:{MARIGOLD}": {MARIGOLD},
    f"path:{MARIGOLD}/leaf/data": {MARIGOLD},
    f"path:{MARIGOLD}-2/a": {MARIGOLD_2},
    f"path:{CUBETIC}": {CUBETIC},
    f"path:{LANTERN}": {LANTERN},
    f"path:{LOGS}": {LANTERN},
    f"path:{SUPPORT}/Parasol": {SCRIPTS, REPORT},
    f"path:{CACHES}": OTHERS | {LIMA},
    "path:Projects": set(),
    "job:lima-download-cache": {LIMA},
    "job:other-app-caches": OTHERS,
    "job:other-app-logs": {LANTERN},
    "job:other-app-web-caches": {SCRIPTS},
    "job:other-app-crash-reports": {REPORT},
    "job:vlc-cache": set(),
    "task:databases": set(),
}


class Metamorphic(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.mac = Machine(temporary.name)
        self.home = self.mac.home
        self.env = self.mac.environment()
        self.settings = self.home / ".config/drift/rules.json"
        self.settings.parent.mkdir(parents=True)
        for item, inside in ITEMS.items():
            self.mac.file(f"{item}/{inside}" if inside else item)
        for path in PRIVATE:
            self.mac.file(path)
        (self.home / "shelf").symlink_to(MARIGOLD)
        self.before = self.mac.everything()

    def offered(self, rules):
        """The items of one preview, after checking that it changed nothing."""
        saved = json.dumps({"excluded": rules}, ensure_ascii=False)
        self.settings.write_text(saved)
        run = subprocess.run([BINARY, "clean", "--json"], cwd=self.home, env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(run.returncode, 0, (rules, run))
        self.assertEqual(self.settings.read_text(), saved)
        self.assertEqual(self.mac.everything(), self.before, rules)
        return {unicodedata.normalize("NFC", row["relative"]) for row in json.loads(run.stdout)["entries"] if row["eligible"]}

    def test_every_rule_keeps_exactly_its_own_places(self):
        self.assertEqual(self.offered([]), set(ITEMS))
        for rule, kept in RULES.items():
            with self.subTest(rule=rule):
                self.assertEqual(self.offered([rule]), set(ITEMS) - kept)

    def test_rules_combine_in_any_order_and_only_ever_keep_more(self):
        pick = random.Random(SEED)
        for number in range(20):
            rules = pick.sample(sorted(RULES), pick.randrange(1, 6))
            more = pick.choice(sorted(RULES))
            again = rules + pick.choices(rules, k=2)
            pick.shuffle(again)
            with self.subTest(seed=SEED, number=number, rules=rules, again=again, more=more):
                first = self.offered(rules)
                self.assertEqual(first, set(ITEMS) - set().union(*(RULES[rule] for rule in rules)))
                self.assertEqual(self.offered(again), first)
                self.assertEqual(self.offered([*rules, more]), first - RULES[more])

    def test_every_name_of_one_place_is_the_same_rule(self):
        decomposed = unicodedata.normalize("NFD", CUBETIC)
        self.assertNotEqual(decomposed, CUBETIC)
        for item, names in {
            MARIGOLD: (MARIGOLD, MARIGOLD.upper(), "library/caches/marigold", f"{self.home}/{MARIGOLD}", f"{MARIGOLD}/leaf", f"{MARIGOLD}/later", "shelf", "SHELF/leaf"),
            CUBETIC: (CUBETIC, decomposed, CUBETIC.upper(), decomposed.lower(), f"{self.home}/{decomposed}"),
        }.items():
            for name in names:
                with self.subTest(name=name):
                    self.assertEqual(self.offered([f"path:{name}"]), set(ITEMS) - {item})

    def test_a_confirmed_run_takes_what_the_preview_offered(self):
        rules = [f"path:{CUBETIC.upper()}", "path:shelf", "job:other-app-logs"]
        offered = self.offered(rules)
        self.assertEqual(offered, set(ITEMS) - {CUBETIC, MARIGOLD, LANTERN})
        saved = self.settings.read_text()
        view = Session(self, self.env, BINARY, "clean")
        view.expect("to cancel: ", b"yes\r")
        self.assertEqual(view.finish(), 0, view.text)
        after = self.mac.everything()
        gone = {unicodedata.normalize("NFC", name) for name in set(self.before) - set(after)}
        self.assertEqual({name for name in gone if name in offered}, offered)
        for name in gone:
            self.assertTrue(any(name == item or name.startswith(f"{item}/") for item in offered), name)
        for name, facts in after.items():
            self.assertEqual(facts, self.before[name], name)
        self.assertEqual(self.settings.read_text(), saved)


if __name__ == "__main__":
    unittest.main()
