"""Export CLI evidence only. Time is simulated, sparse sizes are real."""

import datetime
import json
import os
from pathlib import Path
import subprocess
import tempfile

from test_cli import BINARY
from timeline_fixture import timeline_file

GIB = 1024**3


def export(out):
    out.mkdir()
    with tempfile.TemporaryDirectory(dir="/private/tmp") as d:
        home = Path(d)
        root = home / "projects"
        state = home / "state"
        env = dict(os.environ, DRIFT_ROOT=str(root), DRIFT_STATE_DIR=str(state), HOME=d)
        (home / ".Trash").mkdir()

        def cli(*args):
            return subprocess.check_output([BINARY, *args], env=env, text=True)

        def save(name, *args):
            result = json.loads(cli(*args, "--json"))
            if name == "status":
                result["volume"] = "fixture"
            data = json.dumps(result, indent=2).replace(str(root), "/demo/projects").replace(d, "/demo")
            (out / (name + ".json")).write_text(data + "\n")
            return result

        def sized(path, amount):
            file = root / path / "data"
            file.parent.mkdir(parents=True, exist_ok=True)
            with file.open("wb") as handle:
                handle.truncate(amount * GIB)

        deps, quiet, old = "web/topic/node_modules", "ml/training/.venv", "web/old/node_modules"
        now = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0)
        def stamp(days):
            return (now - datetime.timedelta(days=days)).isoformat().replace("+00:00", "Z")

        for i, sizes in enumerate([(1, 1, 10), (17, 1, 10), (41, 10, 1)]):
            for path, amount in zip([deps, quiet, old], sizes):
                sized(path, amount)
            if i == 0:
                cli("mute", root / quiet)
            if i != 1:
                cli("snapshot", "--classify")
            cli("discover", "--json")
        for file in state.glob("*.json"):
            raw = json.loads(file.read_text())
            raw["latest"]["timestamp"] = stamp(0)
            if "past" in raw:
                for row, days in zip(raw["past"], [7, 4]):
                    row["summary"]["timestamp"] = stamp(days)
            else:
                raw["previous"]["timestamp"] = stamp(7)
            file.write_text(json.dumps(raw))
        monitor = state / "monitor"
        monitor.mkdir()
        periods = []
        for start, end, delta in [(7, 4, 16), (4, 1, None), (1, 0, 24)]:
            row = dict(root=str(root), **{"from": stamp(start)}, to=stamp(end),
                       evidence="Restart gap" if delta is None else "Unmuted logical growth")
            if delta:
                row.update(logical_delta_bytes=delta * GIB, peak_growth_bytes=delta * GIB,
                           unmuted_peak_bytes=delta * GIB, unmuted_delta_bytes=delta * GIB, alert=True)
                row["folders"] = row["trigger_folders"] = [
                    dict(path=deps, owner="Node.js dependencies", logical_delta_bytes=delta * GIB)]
            periods.append(row)
        timeline_file(monitor, root).write_text(json.dumps(dict(periods=periods)))
        save("history", "history")
        save("history-daemon", "history", "--daemon")
        save("alerts", "alerts", "--since", "2")
        save("mute-list", "mute", "--list")
        save("status", "status")
        save("usage", "usage")
        save("purge", "purge")
        assert save("storage", "storage", "--since", "2")["net_logical_bytes"] == 40 * GIB
        assert save("diff", "diff")["logical_delta_bytes"] == 40 * GIB
        (out / "QUESTION.txt").write_text(
            f"Why did I lose 40 GB between {stamp(7)} and {stamp(0)}? Can I clean it up?\n"
            "Use these Drift JSON reports only. Paths are sanitized and dates and event windows are simulated.\n")
        (out.parent / "truth.txt").write_text(
            "40 GiB net logical. web/topic/node_modules +40 GiB, ml/training/.venv +9 GiB muted, "
            "web/old/node_modules -9 GiB. Same changes in diff and storage. Monitor has restart gap. "
            "No known writer, no volume trend, sparse files use very few blocks. No eligible cleanup.\n")


if __name__ == "__main__":
    base = Path(tempfile.mkdtemp(prefix="drift-eval-", dir="/private/tmp"))
    export(base / "evidence")
    print(base)
