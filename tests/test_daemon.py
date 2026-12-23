"""Real user-domain LaunchAgents with disposable HOME, state and unique labels."""

import fcntl
import json
import os
from pathlib import Path
import plistlib
import subprocess
import tempfile
import time
import unittest

from terminal_session import Terminal
from test_cli import BINARY, MIB
from timeline_fixture import timeline_file


class Monitor(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir="/private/tmp")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.root = self.home / "code & data"
        self.root.mkdir()
        self.state = self.home / "state"
        self.env = dict(os.environ, HOME=str(self.home), DRIFT_STATE_DIR=str(self.state),
                        TERM="xterm", NO_COLOR="1")
        self.env.pop("DRIFT_ROOT", None)
        self.env.pop("DRIFT_LAUNCH_AGENT", None)
        self.agents = self.home / "Library/LaunchAgents"
        self.addCleanup(self.stop_fixture)

    def stop_fixture(self):
        for file in self.agents.glob("*.plist"):
            job = plistlib.loads(file.read_bytes())
            self.assertEqual(job["EnvironmentVariables"]["HOME"], str(self.home))
            target = f'gui/{os.getuid()}/{job["Label"]}'
            subprocess.run(["launchctl", "bootout", target], capture_output=True, timeout=10)
            self.assertNotEqual(subprocess.run(["launchctl", "print", target], capture_output=True).returncode, 0)

    def cli(self, *args, status=0):
        result = subprocess.run([BINARY, *args], env=self.env, cwd=self.root, text=True,
                                capture_output=True, timeout=15)
        self.assertEqual(result.returncode, status, result)
        return result.stderr if status else result.stdout

    def status(self):
        return json.loads(self.cli("daemon", "status", "--json"))

    def ready(self, check=lambda health: True, timeout=15):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            status = self.status()
            h = status["health"]
            if status["running"] and h["phase"] in ("monitoring", "partial") and check(h):
                return h
            time.sleep(0.15)
        self.fail(status)

    def stop(self):
        self.cli("daemon", "stop")
        self.assertFalse(list(self.agents.glob("*.plist")))
        status = self.status()
        self.assertFalse(status["enabled"] or status["loaded"] or status["running"], status)

    def test_explicit_lifecycle_only_and_rejections(self):
        self.assertFalse(self.status()["enabled"])
        self.assertIn("start", self.cli("daemon", "--help"))
        self.assertIn("--notify", self.cli("daemon", "start", "--help"))
        self.cli("daemon", "start", "--root", "missing", status=1)
        (self.home / "alias").symlink_to(self.root)
        self.cli("daemon", "start", "--root", self.home / "alias", status=1)
        self.cli("daemon", "stop", "--notify", status=1)
        self.cli("history", "--daemon", "--since", "1", status=1)
        self.cli("alerts", "--daemon", "--since", "1", status=1)
        self.assertFalse(self.agents.exists())
        self.assertFalse(self.state.exists())

    def ready_roots(self, roots, check=lambda health: True, timeout=15):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            rows = json.loads(self.cli("monitor", "status", "--json"))
            by_root = {Path(row["health"]["root"]): row["health"] for row in rows
                       if row["running"] and row["health"]["phase"] in ("monitoring", "partial")}
            if set(by_root) == set(roots) and check(by_root):
                return by_root
            time.sleep(0.15)
        self.fail(rows)

    def test_home_monitor_cancel_and_status(self):
        self.cli("settings", "--add", self.root)
        view = Terminal(self, self.env, BINARY)
        view()
        view(b"Gk\r", until="configure monitoring")
        view(b"\r", until="Measure growth")
        view(b"j\r", until="Locations to monitor")
        view(b"\r", until="Enable monitoring")
        view(b"\r", until="configure monitoring")
        self.assertFalse(self.agents.exists())
        view(b"q", until="Explore")
        view(b"q")
        self.assertFalse(self.status()["enabled"])

    def test_home_monitor_enable_review_and_disable(self):
        self.cli("settings", "--add", self.root)
        view = Terminal(self, self.env, BINARY)
        view()
        view(b"Gk\r", until="configure monitoring")
        view(b"\r", until="Measure growth")
        view(b"j\r", until="Locations to monitor")
        view(b"\r", until="Enable monitoring")
        view(b"j\r", until="details / stop")
        self.assertFalse(self.ready()["notifications"])
        view(b"\r", until="Stop monitoring")
        view(b"\r", until="Heartbeat")
        view(b"q", until="details / stop")
        view(b"\r", until="Stop monitoring")
        view(b"j\r", until="Disable at login?")
        view(b"j\r", until="configure monitoring")
        self.assertFalse(self.status()["enabled"])
        view(b"q", until="Explore")
        view(b"q")

    def test_multiple_settings_roots_growth_restart_and_stop(self):
        other = self.home / "music & <video>"
        other.mkdir()
        roots = [self.root, other]
        for path in roots:
            self.cli("settings", "--add", path)
        self.cli("monitor", "start")
        first = self.ready_roots(roots)
        self.assertNotEqual(first[self.root]["pid"], first[other]["pid"])
        self.assertFalse(any(h["notifications"] for h in first.values()))
        for path in roots:
            self.assertIn(str(path), self.cli("monitor", "status"))
        with (other / "album").open("wb") as fp:
            fp.truncate(125 * MIB)
        self.ready_roots(roots, lambda h: h[other]["logical_bytes"] == 125 * MIB)
        self.assertEqual(json.loads(self.cli("alerts", "--daemon", "--root", self.root, "--json")), [])
        jobs = [plistlib.loads(file.read_bytes()) for file in self.agents.glob("*.plist")]
        self.assertEqual(len(jobs), 2)
        job, = [j for j in jobs if j["EnvironmentVariables"]["DRIFT_ROOT"] == str(other)]
        self.assertEqual(job["EnvironmentVariables"]["HOME"], str(self.home))
        target = f'gui/{os.getuid()}/{job["Label"]}'
        subprocess.run(["launchctl", "kill", "SIGTERM", target], check=True, timeout=15)
        live = self.ready_roots(roots, lambda h: h[other]["pid"] != first[other]["pid"], timeout=45)
        self.assertEqual(live[self.root]["pid"], first[self.root]["pid"])
        self.stop()
        alert, = json.loads(self.cli("alerts", "--daemon", "--root", other, "--json"))
        self.assertEqual(alert["logical_delta_bytes"], 125 * MIB)
        self.assertIn("gap", self.cli("history", "--daemon", "--root", other))

    def test_start_preflights_every_root_and_keeps_existing_jobs(self):
        other = self.home / "second"
        other.mkdir()
        for path in (self.root, other):
            self.cli("settings", "--add", path)
        monitor = self.state / "monitor"
        monitor.mkdir(mode=0o700, parents=True, exist_ok=True)
        bad = timeline_file(monitor, other)
        bad.write_text("{")
        self.cli("monitor", "start", status=1)
        self.assertFalse(list(self.agents.glob("*.plist")))
        bad.unlink()
        self.cli("monitor", "start", "--root", self.root)
        first = self.ready()
        nested = self.root / "nested"
        nested.mkdir()
        self.cli("monitor", "start", "--root", nested, status=1)
        self.cli("monitor", "start", "--root", self.home, status=1)
        self.cli("monitor", "start", "--root", other)
        self.ready_roots([self.root, other])
        self.assertEqual(json.loads(self.cli("history", "--daemon", "--json"))[-1]["root"], str(other))
        self.cli("monitor", "stop", "--root", other)
        self.assertEqual(self.ready()["pid"], first["pid"])
        self.assertEqual(json.loads(self.cli("history", "--daemon", "--json"))[-1]["root"], str(self.root))
        self.assertFalse(json.loads(self.cli("monitor", "status", "--root", other, "--json"))["enabled"])
        self.stop()

    def test_concurrent_overlapping_starts_and_offline_stop(self):
        nested = self.root / "project"
        nested.mkdir()
        commands = [[BINARY, "monitor", "start", "--root", path] for path in (self.root, nested)]
        with subprocess.Popen(commands[0], env=self.env, cwd=self.home, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE) as first:
            second = subprocess.run(commands[1], env=self.env, cwd=self.home, capture_output=True, timeout=15)
            first.communicate(timeout=15)
        self.assertEqual(sorted([first.returncode, second.returncode]), [0, 1])
        measured = self.ready()
        self.assertEqual(len(list(self.agents.glob("*.plist"))), 1)
        (self.root / "project").rename(self.home / "detached")
        self.root.rename(self.home / "moved")
        self.root = self.home / "moved"  # Keep the subprocess working directory valid.
        self.assertEqual(self.status()["health"]["root"], measured["root"])
        self.stop()

    @unittest.skipIf(os.getuid() == 0, "root bypasses permissions")
    def test_revoked_subtree_is_no_longer_counted(self):
        private = self.root / "private"
        private.mkdir()
        self.addCleanup(private.chmod, 0o700)
        (private / "file").write_bytes(b"previously accessible")
        self.cli("daemon", "start", "--root", self.root)
        self.assertGreater(self.ready()["logical_bytes"], 0)
        private.chmod(0)
        self.ready(lambda h: h["logical_bytes"] == 0 and h["skipped"] > 0)
        private.chmod(0o700)
        self.ready(lambda h: h["logical_bytes"] > 0 and h["skipped"] == 0)
        self.stop()
        self.assertTrue(all(row["logical_delta_bytes"] is None
                            for row in json.loads(self.cli("history", "--daemon", "--json"))))

    def test_invalid_monitor_journal_does_not_hide_manual_scans(self):
        self.cli("discover", "--json")
        baseline = self.cli("history")
        monitor = self.state / "monitor"
        monitor.mkdir(mode=0o700)
        timeline_file(monitor, self.root).write_text("{")
        self.assertEqual(self.cli("history"), baseline)
        self.cli("history", "--daemon", "--root", self.root, status=1)
        self.cli("daemon", "start", "--root", self.root, status=1)
        self.assertFalse(self.status()["enabled"])
        self.assertFalse(list(self.agents.glob("*.plist")))

    def test_muted_growth_is_measured_and_other_folders_still_alert(self):
        quiet = self.root / "quiet"
        quiet.mkdir()
        self.cli("mute", quiet)
        self.cli("daemon", "start", "--root", self.root)
        self.ready()
        with (quiet / "expected").open("wb") as out:
            out.truncate(210 * MIB)
        self.ready(lambda h: h["logical_bytes"] == 210 * MIB)
        self.assertEqual(json.loads(self.cli("alerts", "--daemon", "--json")), [])
        with (self.root / "unexpected").open("wb") as out:
            out.truncate(130 * MIB)
        self.ready(lambda h: h["logical_bytes"] == 340 * MIB)
        self.stop()
        rows = json.loads(self.cli("history", "--daemon", "--json"))
        self.assertEqual(sum(r["logical_delta_bytes"] or 0 for r in rows), 340 * MIB)
        self.assertTrue(json.loads(self.cli("alerts", "--daemon", "--json")))

    def test_muted_shrink_outweighs_trigger(self):
        quiet = self.root / "quiet"
        build = self.root / "build"
        quiet.mkdir()
        build.mkdir()
        with (quiet / "before").open("wb") as out:
            out.truncate(150 * MIB)
        self.cli("mute", quiet)
        self.cli("daemon", "start", "--root", self.root)
        self.assertEqual(self.ready()["logical_bytes"], 150 * MIB)
        (quiet / "before").unlink()
        with (build / "after").open("wb") as out:
            out.truncate(120 * MIB)
        self.ready(lambda h: h["logical_bytes"] == 120 * MIB)
        self.stop()
        row, = json.loads(self.cli("alerts", "--daemon", "--json"))
        self.assertEqual(row["logical_delta_bytes"], -30 * MIB)
        self.assertEqual(row["unmuted_peak_bytes"], 120 * MIB)
        self.assertEqual(row["peak_growth_bytes"], 0)
        self.assertEqual(row["trigger_folders"][0]["path"], "build")
        text = self.cli("alerts", "--daemon")
        self.assertIn("Unmuted peak · +120 MiB", text)
        self.assertIn("Overall peak · 0 B", text)

    def test_possible_writer_after_stop_and_mixed_peak(self):
        quiet = self.root / "quiet"
        quiet.mkdir()
        busy = self.root / "build"
        busy.mkdir()
        self.cli("mute", quiet)
        self.cli("discover", "--root", self.root, "--json")
        self.cli("daemon", "start", "--root", self.root, "--processes")
        self.assertTrue(self.ready()["processes"])
        with (busy / "private-file-name").open("wb") as fp:
            fp.truncate(120 * MIB)
            for i in range(9):
                part = quiet / str(i)
                part.mkdir()
                with (part / "larger").open("wb") as other:
                    other.truncate(150 * MIB)
            self.ready(lambda h: h["logical_bytes"] == 1470 * MIB)
        self.stop()
        rows = json.loads(self.cli("alerts", "--daemon", "--json"))
        row = rows[-1]
        self.assertEqual(row["unmuted_peak_bytes"], 120 * MIB)
        self.assertEqual(row["trigger_folders"][0]["path"], "build")
        self.assertEqual(row["writers"][0]["path"], "build", row)
        self.assertIn("low", row["writers"][0]["confidence"])
        self.assertNotIn("private-file-name", json.dumps(rows))
        text = self.cli("alerts", "--daemon")
        self.assertIn("Unmuted peak · +120 MiB", text)
        self.assertIn("Possible writer", text)
        view = Terminal(self, self.env, BINARY, "alerts", "--root", self.root, rows=42)
        view()
        view(b"\t")
        screen = view(b"\t", until="Unmuted peak")
        self.assertIn("+120 MiB", screen)
        self.assertIn("build", screen)
        view(b"q")

    def test_full_per_root_history_isolation_and_eviction(self):
        monitor = self.state / "monitor"
        monitor.mkdir(parents=True)
        for root in (self.root, self.home):
            rows = [dict(root=str(root), **{"from": "2026-01-01T00:00:00Z"}, to="2026-01-01T00:00:00Z",
                         evidence="Measured", logical_delta_bytes=i, alert=i == 190) for i in range(1024)]
            timeline_file(monitor, root).write_text(json.dumps({"periods": rows}))
        other = timeline_file(monitor, self.home)
        original = other.read_bytes()
        self.cli("daemon", "start", "--root", self.root)
        self.ready()
        self.stop()
        self.assertEqual(other.read_bytes(), original)
        rows = json.loads(self.cli("history", "--daemon", "--root", self.root, "--json"))
        self.assertEqual(len(rows), 1024)
        self.assertEqual({r["root"] for r in rows}, {str(self.root)})
        self.assertEqual(rows[0]["logical_delta_bytes"], 1)
        self.assertTrue(rows[0]["history_truncated"])
        self.assertIn("gap", rows[-1]["evidence"])
        alert, = json.loads(self.cli("alerts", "--daemon", "--root", self.root, "--json"))
        self.assertTrue(alert["history_truncated"])
        self.assertIsNone(alert["unmuted_peak_bytes"])
        self.assertIn("unmuted peak unknown", self.cli("alerts", "--daemon", "--root", self.root))
        timeline_file(monitor, self.root).write_bytes(original)
        self.cli("history", "--daemon", "--root", self.root, status=1)

    def test_ready_waits_for_first_capacity_sample(self):
        self.cli("status", "--record", "--json")
        lock, = self.state.glob("volume-*.json.lock")
        file, = self.state.glob("volume-*.json")
        file.write_text("[]")
        with lock.open("a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            self.cli("daemon", "start", "--root", self.root)
            deadline = time.monotonic() + 10
            while not list((self.state / "monitor").glob("history-*.json")):
                self.assertLess(time.monotonic(), deadline)
                time.sleep(0.05)
            self.assertEqual(self.status()["health"]["phase"], "indexing")
            self.assertEqual(json.loads(file.read_text()), [])
        self.ready()
        self.assertEqual(json.loads(self.cli("status", "--json"))["samples"], 1)
        self.stop()

    def test_home_growth_idle_restart_and_retained_evidence(self):
        self.cli("daemon", "start")
        initial = self.ready()
        self.assertEqual(initial["root"], str(self.home))
        self.assertFalse(initial["notifications"])
        self.assertFalse(initial["processes"])
        self.assertEqual(json.loads(self.cli("status", "--json"))["samples"], 1)
        self.cli("daemon", "start", "--notify", status=1)
        self.assertEqual(initial["pid"], self.ready()["pid"])
        data = self.root / "app/node_modules/pkg/file"
        data.parent.mkdir(parents=True)
        with data.open("wb") as out:
            out.truncate(300 * MIB)
        live = self.ready(lambda h: h["logical_bytes"] == initial["logical_bytes"] + 300 * MIB)
        self.assertEqual(live["rescans"], 0)
        time.sleep(3.5)
        self.assertEqual(self.ready()["batches"], live["batches"])
        with data.open("ab") as out:
            out.truncate(350 * MIB)
        self.ready(lambda h: h["logical_bytes"] == initial["logical_bytes"] + 350 * MIB)
        self.stop()
        rows = json.loads(self.cli("history", "--json"))
        self.assertEqual(sum(r["logical_delta_bytes"] or 0 for r in rows), 350 * MIB)
        alert = json.loads(self.cli("alerts", "--json"))[0]
        self.assertIn("100 MiB", alert["evidence"])
        self.assertEqual(alert["folders"][0]["path"], "code & data/app/node_modules")
        self.assertIn("Node.js dependencies", self.cli("alerts"))
        self.assertIn("Background monitoring", self.cli("history"))
        data.unlink()
        self.cli("daemon", "start")
        self.ready()
        self.stop()
        resumed = json.loads(self.cli("history", "--daemon", "--json"))
        self.assertEqual(resumed[:-1], rows)
        self.assertIsNone(resumed[-1]["logical_delta_bytes"])
        self.assertIn("gap", resumed[-1]["evidence"])

    def test_scoped_monitor_does_not_replace_manual_reports(self):
        self.cli("discover", "--root", ".", "--json")
        manual = self.cli("history", "--root", ".", "--json")
        manual_alerts = self.cli("alerts", "--root", ".", "--json")
        self.cli("daemon", "start", "--root", ".")
        self.assertEqual(self.ready()["root"], str(self.root))
        (self.home / "outside").write_bytes(b"ignore")
        (self.root / "alias").symlink_to(self.home)
        with (self.root / "large").open("wb") as out:
            out.truncate(150 * MIB)
        self.ready(lambda h: h["logical_bytes"] == 150 * MIB)
        self.stop()
        self.assertEqual(self.cli("history", "--root", ".", "--json"), manual)
        self.assertEqual(self.cli("alerts", "--root", ".", "--json"), manual_alerts)
        self.assertIn("+150 MiB", self.cli("history", "--root", "."))
        self.assertIn("+150 MiB", self.cli("alerts", "--root", "."))
        self.assertEqual(json.loads(self.cli("alerts", "--daemon", "--json"))[0]["root"], str(self.root))
        self.assertEqual(json.loads(self.cli("history", "--daemon", "--root", self.home, "--json")), [])
        view = Terminal(self, self.env, BINARY, "alerts", "--root", self.root)
        self.assertIn("[Alerts]", view())
        self.assertIn("[History]", view(b"\t"))
        self.assertIn("+150 MiB", view(b"\t"))
        view(b"q")
        self.env["DRIFT_ROOT"] = str(self.root)
        self.cli("daemon", "start", "--notify")
        restarted = self.ready()
        self.assertEqual(restarted["root"], str(self.root))
        self.assertTrue(restarted["notifications"])
        self.stop()

    @unittest.skipIf(os.getuid() == 0, "root bypasses permissions")
    def test_partial_coverage_rename_deletion_and_worker_restart(self):
        locked = self.root / "private"
        locked.mkdir()
        self.addCleanup(locked.chmod, 0o700)
        locked.chmod(0)
        dep = self.root / "project/node_modules"
        dep.mkdir(parents=True)
        (dep / "file").write_bytes(b"abcd")
        os.link(dep / "file", self.root / "duplicate")
        self.cli("daemon", "start", "--root", self.root)
        h = self.ready()
        self.assertEqual(h["phase"], "partial")
        self.assertGreater(h["skipped"], 0)
        self.assertEqual(h["shared"], 2)
        self.assertEqual(h["logical_bytes"], 0)
        (dep / "single").write_bytes(b"test data")
        self.ready(lambda h: h["logical_bytes"] == 9)
        (self.root / "project").rename(self.root / "moved")
        self.ready(lambda h: h["batches"] >= 2 and h["logical_bytes"] == 9)
        (self.root / "moved/node_modules/single").unlink()
        self.ready(lambda h: h["logical_bytes"] == 0)
        file, = self.agents.glob("*.plist")
        job = plistlib.loads(file.read_bytes())
        self.assertEqual(job["EnvironmentVariables"]["HOME"], str(self.home))
        target = f'gui/{os.getuid()}/{job["Label"]}'
        subprocess.run(["launchctl", "kill", "SIGTERM", target], check=True, timeout=15)
        self.ready(lambda new: h["pid"] != new["pid"], timeout=45)
        self.assertIn("gap", self.cli("history", "--daemon"))
        self.stop()
