"""Run scripts/release in a small package, with a GitHub that is only a file."""

import fcntl
import gzip
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
# Answers only the calls that a release makes. Every change counts as a step,
# and "stop" ends one of them before or after it took effect.
GITHUB = """#!{python} -IS
import hashlib, json, pathlib, sys
place = pathlib.Path({place!r})
hub, call = json.loads(place.read_text()), sys.argv[1:]
hub["calls"].append(call)

def end(answer=None, error=""):
    place.write_text(json.dumps(hub))
    if error: sys.exit(error)
    if answer is not None: print(json.dumps(answer))
    sys.exit()

def change(work):
    hub["steps"] += 1
    if hub["stop"] == [hub["steps"], "before"]: end(error="HTTP 502")
    answer = work()
    if hub["stop"] == [hub["steps"], "after"]: end(error="connection lost")
    end(answer)

def create():
    hub["releases"].append(dict(id=len(hub["releases"]) + 1, tag_name="v1.2.3", draft=True, html_url="https://example.org/v1.2.3", assets=[]))
    return hub["releases"][-1]

def upload():
    [release] = [release for release in hub["releases"] if release["tag_name"] == "v1.2.3"]
    assert release["draft"], "a published release was changed"
    path = pathlib.Path(call[3])
    digest = "sha256:" + hashlib.sha256(path.read_bytes() + hub["damage"].encode()).hexdigest()
    if path.name in [asset["name"] for asset in release["assets"]]: end(error="asset under the same name already exists")
    release["assets"].append(dict(name=path.name, state=hub["state"], digest=digest))
    hub.update(hub["then"])
    release.update(hub["edit"])

def publish():
    release = hub["releases"][int(call[3].split("/")[-1]) - 1]
    release["draft"] = False
    release.update(hub["late"])
    return release

path = [part for part in call if part.startswith("repos/")]
if call[:3] == ["release", "upload", "v1.2.3"] and len(call) == 4: change(upload)
assert call[0] == "api" and len(path) == 1, call
path = path[0].removeprefix("repos/{{owner}}/{{repo}}/")
if call[1:3] == ["-X", "POST"]:
    assert path == "releases" and call[4:] == ["-f", "tag_name=v1.2.3", "-F", "draft=true", "-F", "generate_release_notes=true"], call
    change(create)
if call[1:3] == ["-X", "PATCH"]:
    assert call[4:] == ["-F", "draft=false", "-f", "make_latest=legacy"], call
    change(publish)
if path.startswith("compare/main..."): end(dict(ahead_by=hub["ahead"]))
if path == "commits/tags/v1.2.3": end(dict(sha=hub["tag"])) if hub["tag"] else end(error="HTTP 422")
if path == "releases/tags/v1.2.3": end([release for release in hub["releases"] if not release["draft"]][0])
if path.startswith("releases/"): end(hub["releases"][int(path.split("/")[1]) - 1])
assert path == "releases?per_page=100" and "--slurp" in call and "--paginate" in call, call
end([hub["releases"][:1], hub["releases"][1:]])
"""
GATE = """#!/bin/sh
echo gate >> "$TMPDIR/gates"
[ ! -e "$TMPDIR/broken" ] || exit 1
[ ! -e "$TMPDIR/edits" ] || echo x >> src/main.blood
printf '#!/bin/sh\\necho drift %s\\n' "$(cat "$TMPDIR/shown")" > drift
# As large as many blocks of an archive, and not only zeros.
{ echo exit; seq 40000; } >> drift
chmod +x drift
"""


def setUpModule():
    """Compile the program once. Blood refuses one of two first runs at the same
    time, and the gates run these cases in several processes."""
    with open(ROOT / "tools/release/package.blood") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        subprocess.run([ROOT / "scripts/release", "check"], stdout=subprocess.DEVNULL, check=True)


class Release(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.package, self.files = self.tmp / "package", self.tmp / "files"
        self.hub, tools = self.tmp / "github.json", self.tmp / "tools"
        for folder in (self.package / "scripts", self.package / "src", tools):
            folder.mkdir(parents=True)
        self.env = dict(PATH=f"{tools}:/usr/bin:/bin", HOME=str(self.tmp), TMPDIR=str(self.tmp), GIT_CONFIG_NOSYSTEM="1")
        self.shown, self.arch = self.tmp / "shown", self.tmp / "arch"
        self.shown.write_text("1.2.3")
        self.arch.write_text("arm64")
        for path, text in ((tools / "gh", GITHUB.format(python=sys.executable, place=str(self.hub))),
                           (tools / "blood", f'#!/bin/sh\nexec {shutil.which("blood")} "$@"\n'),
                           (tools / "lipo", f'#!/bin/sh\n[ "$*" = "-archs drift" ] && cat {self.arch}\n'), (self.package / "scripts/verify-release", GATE)):
            path.write_text(text)
            path.chmod(0o755)
        # The real launcher and program, compiled once for all cases.
        shutil.copy(ROOT / "scripts/release", self.package / "scripts/release")
        (self.package / "tools").mkdir()
        (self.package / "tools/release").symlink_to(ROOT / "tools/release")
        # The toolchain of this login, if it is there. Everything else in this home is new.
        if (toolchain := Path.home() / ".blood").is_dir():
            (self.tmp / ".blood").symlink_to(toolchain)
        (self.package / ".gitignore").write_text("/drift\n")
        (self.package / "package.blood").write_text('Package {\n    name: "drift"\n    version: "1.2.3"\n}\n')
        (self.package / "src/main.blood").write_text('priv const VERSION: str = "1.2.3"\nput("Drift $VERSION")\n')
        (self.package / "skills/drift").mkdir(parents=True)
        (self.package / "skills/drift/SKILL.md").write_text("Use help if it differs\nfrom 1.2.3. Work on.\n")
        self.git("init", "-q")
        self.commit = self.save()
        self.github()

    def git(self, *args):
        return subprocess.check_output(["git", "-c", "user.name=Test", "-c", "user.email=t@example.org", *args],
                                       cwd=self.package, env=self.env, text=True).strip()

    def save(self):
        self.git("add", ".")
        self.git("commit", "-qm", "x", "--allow-empty")
        return self.git("rev-parse", "HEAD")

    def github(self, **given):
        self.hub.write_text(json.dumps(dict(dict(ahead=0, tag=self.commit, releases=[], calls=[], steps=0, stop=None,
                                                 state="uploaded", damage="", then={}, edit={}, late={}), **given)))

    def seen(self):
        return json.loads(self.hub.read_text())

    def run_step(self, *args, cwd=None):
        return subprocess.run([self.package / "scripts/release", *map(str, args)], cwd=cwd or self.package, env=self.env, text=True, capture_output=True)

    def passes(self, *args):
        run = self.run_step(*args)
        self.assertEqual((run.returncode, run.stderr), (0, ""), run)
        return run.stdout

    def refuses(self, why, *args):
        run = self.run_step(*args)
        self.assertEqual((run.returncode, run.stdout), (1, ""), run)
        self.assertRegex(run.stderr, f"^No release: (.|\n)*{why}")

    def gates(self):
        path = self.tmp / "gates"
        return len(path.read_text().split()) if path.exists() else 0

    def test_only_a_matching_stable_tag_on_main_is_released(self):
        self.assertIn("version 1.2.3", self.passes("check"))
        self.assertEqual(self.seen()["calls"], [])
        self.assertIn(f"v1.2.3 can be built from {self.commit}", self.passes("check", "v1.2.3"))
        for tag in ("v1.2.4", "1.2.3", "v1.2.3-rc1", "v1.2", "v01.2.3", "", "main"):
            with self.subTest(tag=tag):
                self.refuses("does not belong to version 1.2.3", "check", tag)
                self.refuses("does not belong to version 1.2.3", "publish", tag, self.files)
        self.github(ahead=1)
        self.refuses("main does not contain", "check", "v1.2.3")
        # No answer is not a yes.
        self.github(ahead=None)
        self.refuses("no usable ahead_by", "check", "v1.2.3")
        self.github(releases=[dict(id=1, tag_name="v1.2.3", html_url="x", assets=[])])
        self.refuses("no usable draft", "check", "v1.2.3")
        self.github(releases=[dict(id=1, tag_name="v1.2.3", draft=False, html_url="x", assets=[])])
        self.refuses("already published", "check", "v1.2.3")
        for wrong in ([], ["build"], ["build", ""], ["publish", "v1.2.3"], ["publish", "v1.2.3", ""], ["check", "a", "b"], ["other"]):
            self.assertRegex(self.run_step(*wrong).stderr, "^Usage")
        source = self.package / "src/main.blood"
        skill = self.package / "skills/drift/SKILL.md"
        good = {path: path.read_text() for path in (source, skill)}
        for path, text, why in ((source, "", r"VERSION in src/ is \[\]"), (source, good[source].replace("1.2.3", "1.2.2"), r"VERSION in src/ is \[1.2.2\]"),
                                (source, good[source] * 2, r"VERSION in src/ is \[1.2.3, 1.2.3\]"), (source, good[source] + 'put("Drift 1.2.3")', "src/main.blood writes Drift 1.2.3 itself"),
                                (source, good[source] + 'put("a DRIFT 10.20.30")', "src/main.blood writes DRIFT 10.20.30 itself"),
                                (skill, good[skill].replace("1.2.3", "1.2.2"), r"SKILL.md is for \[1.2.2\]"), (skill, "", r"SKILL.md is for \[\]")):
            with self.subTest(why=why):
                path.write_text(text)
                self.refuses(why, "check")
                path.write_text(good[path])
        # Other words that only look like these.
        source.write_text(good[source] + 'const VERSIONS: str = "9"\nconst VERSION_OF: str = "9"\nput("adrift 1.2.3, Drift 1.2 and VERSION = \\"9\\"")\n')
        skill.write_text(good[skill] + "It differs from 1.2 and indiffers from 9.9.9.\n")
        self.passes("check")
        source.write_text(good[source])
        skill.write_text(good[skill])
        for number in ("1.2", "1.2.3-rc1", "01.2.3"):
            (self.package / "package.blood").write_text(f'Package {{\n    version: "{number}"\n}}\n')
            self.refuses("no single stable version", "check")

    def test_drift_has_one_version(self):
        run = subprocess.run([ROOT / "scripts/release", "check"], text=True, capture_output=True)
        self.assertEqual((run.returncode, run.stderr), (0, ""), run)

    def test_only_a_verified_program_is_packed(self):
        self.passes("build", self.files)
        self.assertEqual(self.gates(), 1)
        first = (self.files / "drift-1.2.3-macos-arm64.tar.gz").read_bytes()
        # What a person does with the download, with the tools of macOS.
        self.assertIn(": OK", subprocess.check_output(["shasum", "-a", "256", "-c", "SHA256SUMS"], cwd=self.files, text=True))
        subprocess.run(["tar", "-xzf", "drift-1.2.3-macos-arm64.tar.gz"], cwd=self.files, check=True)
        self.assertEqual(subprocess.check_output([self.files / "drift"], text=True), "drift 1.2.3\n")
        self.assertEqual(sorted(path.name for path in self.files.iterdir()), ["SHA256SUMS", "drift", "drift-1.2.3-macos-arm64.tar.gz"])
        with tarfile.open(self.files / "drift-1.2.3-macos-arm64.tar.gz") as archive:
            self.assertEqual(archive.pax_headers, {"comment": self.commit})
            self.assertEqual([(one.name, one.mode, one.mtime, one.uid, one.gid, one.uname, one.gname, one.isreg()) for one in archive],
                             [("drift", 0o755, 0, 0, 0, "", "", True)])
            self.assertEqual(archive.extractfile("drift").read(), (self.package / "drift").read_bytes())
        self.refuses("already exists", "build", self.files)
        # A folder is meant from where the command was started.
        run = self.run_step("build", "files", cwd=self.tmp)
        self.assertRegex(run.stderr, f"^No release: {self.files} already exists")
        other = self.tmp / "other"
        self.passes("build", other)
        self.assertEqual((other / "drift-1.2.3-macos-arm64.tar.gz").read_bytes(), first)
        shutil.rmtree(other)
        for place, text, why in ((self.shown, "1.2.2", "calls itself drift 1.2.2"), (self.arch, "x86_64", "is for x86_64"),
                                 (self.tmp / "broken", "", "the gate failed with 1"), (self.tmp / "edits", "", "not committed")):
            with self.subTest(why=why):
                before = place.read_text() if place.exists() else None
                place.write_text(text)
                self.refuses(why, "build", other)
                self.assertFalse(other.exists())
                place.unlink() if before is None else place.write_text(before)
        # The last case left an edit. It stops the next build before its gate.
        gates = self.gates()
        self.refuses(r"not committed:\n.*src/main.blood", "build", other)
        self.assertEqual(self.gates(), gates)
        self.assertEqual(self.seen()["calls"], [])

    def replace_archive(self, data):
        """Another archive whose sum is right, as after a wrong build."""
        archive = self.files / "drift-1.2.3-macos-arm64.tar.gz"
        archive.write_bytes(data)
        (self.files / "SHA256SUMS").write_text(subprocess.check_output(["shasum", "-a", "256", archive.name], cwd=self.files, text=True))

    def python_archive(self, *entries, comment=True):
        """As scripts/release packed it when it was written in Python."""
        data = io.BytesIO()
        with gzip.GzipFile(filename="", fileobj=data, mode="wb", mtime=0) as packed, \
                tarfile.open(fileobj=packed, mode="w", format=tarfile.PAX_FORMAT, pax_headers={"comment": self.commit} if comment else {}) as archive:
            for name, mode, body in entries:
                entry = tarfile.TarInfo(name)
                entry.size, entry.mode = len(body), mode
                archive.addfile(entry, io.BytesIO(body))
        return data.getvalue()

    def check_only_whole_archives_are_published(self):
        """Every sum fits here, so only the archive itself can stop these."""
        archive = self.files / "drift-1.2.3-macos-arm64.tar.gz"
        good, program = archive.read_bytes(), (self.package / "drift").read_bytes()
        plain = gzip.decompress(good)
        end = 1536 + len(program)

        def changed(at, new):
            return plain[:at] + new + plain[at + len(new):]
        drift = ("drift", 0o755, program)
        wrong = dict(
            no_program=plain[:1024] + bytes(9216), only_the_commit=plain[:1024], only_a_header=plain[:1536], half_a_program=plain[:1536 + len(program) // 2],
            no_end=plain[:-(-end // 512) * 512], short_end=plain[:-512], long_end=plain + bytes(512), other_name=changed(1024, b"drifx"), other_kind=changed(1024 + 156, b"2"),
            other_size=changed(1024 + 124, b"%011o" % (len(program) - 1)), huge_size=changed(1024 + 124, b"77777777777"), no_size=changed(1024 + 124, b"x"),
            other_padding=changed(end, b"x"), other_first_kind=changed(156, b"x"), other_first_sum=changed(148, b"000000"), other_note=changed(512, b"53"))
        wrong = {name: gzip.compress(data) for name, data in wrong.items()}
        wrong.update(
            nothing=b"", no_gzip=plain, cut=good[:-9], more=good + b"x", twice=good + good, damaged=good[:len(good) // 2] + b"xxxx" + good[len(good) // 2 + 4:],
            no_commit=self.python_archive(drift, comment=False), empty=self.python_archive(("drift", 0o755, b"")), not_executable=self.python_archive(("drift", 0o644, program)),
            wrong_name=self.python_archive(("other", 0o755, program)), second_file=self.python_archive(drift, ("other", 0o755, program)))
        for name, data in wrong.items():
            with self.subTest(archive=name):
                self.github()
                self.replace_archive(data)
                self.refuses("is not a whole archive", "publish", "v1.2.3", self.files)
                self.assertEqual((self.seen()["steps"], self.seen()["releases"]), (0, []))
        # The same check accepts what was packed before, and the archive of now.
        for data in (self.python_archive(drift), good):
            self.github()
            self.replace_archive(data)
            self.passes("publish", "v1.2.3", self.files)
            self.check_published()

    def digests(self):
        return {path.name: "sha256:" + subprocess.check_output(["shasum", "-a", "256", path], text=True).split()[0] for path in self.files.iterdir()}

    def check_published(self):
        [release] = self.seen()["releases"]
        self.assertFalse(release["draft"])
        self.assertEqual({asset["name"]: asset["digest"] for asset in release["assets"]}, self.digests())

    def test_a_release_appears_whole_and_a_repeated_run_completes_it(self):
        self.passes("build", self.files)
        self.assertIn("Published https://example.org/v1.2.3", self.passes("publish", "v1.2.3", self.files))
        self.check_published()
        done = self.seen()
        self.assertEqual(done["steps"], 4)
        self.assertIn("was already published", self.passes("publish", "v1.2.3", self.files))
        self.assertEqual((self.seen()["steps"], self.seen()["releases"]), (4, done["releases"]))
        for stop in [(step, when) for step in (1, 2, 3, 4) for when in ("before", "after")]:
            with self.subTest(stop=stop):
                self.github(stop=stop)
                self.refuses("HTTP 502|connection lost", "publish", "v1.2.3", self.files)
                if stop != (4, "after"):
                    self.assertNotIn(False, [release["draft"] for release in self.seen()["releases"]])
                self.passes("publish", "v1.2.3", self.files)
                self.check_published()
                # What had arrived is not sent again.
                self.assertEqual(self.seen()["steps"], 5 if stop[1] == "before" else 4)

    def test_a_wrong_tag_file_or_release_is_never_published(self):
        self.passes("build", self.files)
        archive = "drift-1.2.3-macos-arm64.tar.gz"

        def release(draft, **assets):
            return dict(id=1, tag_name="v1.2.3", draft=draft, html_url="x", assets=[dict(name=name, state="uploaded", digest=digest) for name, digest in assets.items()])
        whole = self.digests()
        for why, given in (("is b{40} on GitHub", dict(tag="b" * 40)), ("HTTP 422", dict(tag="")), ("main does not contain", dict(ahead=3)),
                           ("2 releases", dict(releases=[release(True), release(True)])), ("already published with other files", dict(releases=[release(False)])),
                           ("already published with other files", dict(releases=[release(False, **{**whole, archive: "sha256:0"})])),
                           ("another drift-1.2.3-macos-arm64.tar.gz. Nothing was replaced", dict(releases=[release(True, **{archive: "sha256:0"})])),
                           ("another SHA256SUMS. Nothing was replaced", dict(releases=[release(True, SHA256SUMS="")])),
                           ("another notes.txt", dict(releases=[release(True, **{"notes.txt": "sha256:0"})]))):
            with self.subTest(why=why):
                self.github(**given)
                self.refuses(why, "publish", "v1.2.3", self.files)
                self.assertEqual((self.seen()["steps"], self.seen()["releases"]), (0, given.get("releases", [])))
        # Something changes after the first upload, or arrives damaged.
        for why, given, steps in (("does not hold the same files", dict(damage="x"), 3), ("does not hold the same files", dict(state="starter"), 3),
                                  ("the draft changed", dict(edit=dict(tag_name="v1.2.4")), 3), ("is b{40} on GitHub", dict(then=dict(tag="b" * 40)), 2)):
            with self.subTest(why=why, given=given):
                self.github(**given)
                if "edit" in given:
                    self.github(**given, releases=[release(True, **{archive: whole[archive]})])
                    steps = 1
                self.refuses(why, "publish", "v1.2.3", self.files)
                self.assertEqual((self.seen()["steps"], [release["draft"] for release in self.seen()["releases"]]), (steps, [True]))
        # Too late to stop, but never called a success.
        for late in (dict(assets=[]), dict(tag_name="v1.2.4"), dict(id=9)):
            with self.subTest(late=late):
                self.github(late=late)
                self.refuses("is published, but is not what was checked", "publish", "v1.2.3", self.files)
        self.check_only_whole_archives_are_published()
        self.github()
        (self.files / "notes.txt").touch()
        self.refuses("notes.txt", "publish", "v1.2.3", self.files)
        (self.files / "notes.txt").unlink()
        self.commit = self.save()
        self.github()
        self.refuses("was built from", "publish", "v1.2.3", self.files)
        with open(self.files / archive, "ab") as out:
            out.write(b"x")
        self.refuses("does not match SHA256SUMS", "publish", "v1.2.3", self.files)
        self.refuses("missing: No such file", "publish", "v1.2.3", self.tmp / "missing")
        self.assertEqual(self.seen()["steps"], 0)

    def test_a_tag_alone_starts_no_machine_and_a_manual_run_publishes_nothing(self):
        text = (ROOT / ".github/workflows/release.yml").read_text()
        jobs = {part.split(":")[0]: part for part in re.split(r"^  (?=\w+:$)", text.split("\njobs:\n")[1], flags=re.M)[1:]}

        def line(job, key):
            return re.findall(rf"^    {key}: (.*)$", jobs[job], re.M)
        # A job without needs starts at once, so the switch belongs there. A
        # skipped job also skips the ones that need it.
        self.assertEqual({job: line(job, "needs") for job in jobs}, dict(check=[], build=["check"], publish=["build"]))
        self.assertEqual({job: line(job, "if") for job in jobs},
                         dict(check=["github.event_name == 'workflow_dispatch' || vars.HOSTED_RELEASES == 'on'"], build=[], publish=["github.event_name == 'push'"]))
        self.assertEqual({job: line(job, "runs-on") for job in jobs}, dict(check=["ubuntu-latest"], build=["macos-latest"], publish=["ubuntu-latest"]))
        self.assertEqual([job for job in jobs if ": write" in jobs[job]], ["publish"])
        self.assertIn("\npermissions:\n  contents: read\n", text)
        # The release program is written in Blood. Every job installs it first,
        # and on Linux exactly as the check of a pull request does.
        install = "      - name: Install Blood "
        [linux] = re.findall(rf"^{install}.*?(?=^      - )", (ROOT / ".github/workflows/proofs.yml").read_text(), re.M | re.S)
        for job, part in jobs.items():
            with self.subTest(job=job):
                self.assertEqual((part.count("scripts/release "), part.count(install)), (1, 1))
                self.assertLess(part.index(install), part.index("scripts/release "))
                self.assertEqual(linux in part, line(job, "runs-on") == ["ubuntu-latest"])


if __name__ == "__main__":
    unittest.main()
