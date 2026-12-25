"""Release-critical behavior. All targets are owned by disposable fixtures."""

import json
import shlex
import subprocess
import unittest

from terminal_session import Terminal
from test_cli import BINARY
import test_storage


RETIRED = set("watch monitor daemon history alerts mute snapshot compare diff growth cached".split())


def surfaces(script):
    """The commands and the options of each, from the completions for fish. They
    name both on every line, apart from values and descriptions."""
    commands, options = set(), set()
    for line in script.splitlines():
        words = shlex.split(line, comments=True)
        if not words:
            continue
        rule = words[words.index("-n") + 1].split()
        if rule == ["__fish_use_subcommand"] and "-a" in words and "-l" not in words:
            commands.add(words[words.index("-a") + 1])
        if "-l" in words:
            options.add((rule[-1] if len(rule) > 1 else "", words[words.index("-l") + 1]))
    return commands, options


def keys(report):
    """The names in a JSON report, as options of no command."""
    found, rest = set(), [report]
    while rest:
        item = rest.pop()
        if isinstance(item, dict):
            found |= {("", name.replace("_", "-")) for name in item}
            rest += item.values()
        elif isinstance(item, list):
            rest += item
    return set(), found


def retired(commands, options):
    """What is named after the monitoring that Drift no longer has."""
    return ({(name, None) for name in commands if RETIRED & set(name.split("-"))}
            | {(command, name) for command, name in options if RETIRED & set(name.split("-"))})


class OnDemand(unittest.TestCase):
    setUp = test_storage.Storage.setUp
    cli = test_storage.Storage.cli
    make = test_storage.Storage.make
    inventory = test_storage.Storage.inventory
    project = test_storage.Storage.project

    def test_retired_surfaces_and_side_effects(self):
        verbs = "watch daemon monitor history alerts mute snapshot compare diff".split()
        for args in [[v] for v in verbs] + [
            ["monitor", "start"], ["daemon", "start"], ["status", "--record"],
            ["usage", "--cached"], ["usage", "--refresh"], ["usage", "--invalidate"],
            ["storage", "--since", "1"], ["scan", "--reset"], ["scan", "--processes"],
            ["scan", "--notify"], ["clean", "history", "--json"],
        ]:
            with self.subTest(args=args):
                self.cli(*args, status=1)
        self.assertFalse(self.state.exists())
        self.assertFalse((self.home / "Library").exists())
        self.assertFalse((self.home / ".config").exists())
        script = self.cli("--completions", "fish")
        commands, options = surfaces(script)
        self.assertLessEqual({"analyze", "usage", "clean", "files"}, commands)
        # Only Analyze compares scans, and only when somebody starts it.
        compares = {("analyze", name) for name in ("growth", "compare", "history", "no-history", "clear-history")}
        self.assertEqual(retired(commands, options), compares)
        # An ID is no file, so files are not offered for it.
        line, = [line for line in script.splitlines() if "-l 'compare'" in line]
        self.assertTrue(line.endswith(" -f"), line)
        for command in sorted(commands - {"analyze"}):
            for _, name in sorted(compares):
                with self.subTest(command=command, option=name):
                    run = subprocess.run([BINARY, command, f"--{name}"], env=self.env, capture_output=True, text=True, timeout=12)
                    self.assertEqual((run.returncode, run.stdout), (1, ""), run.stderr)
                    self.assertIn(f"--{name}", run.stderr)
        # The check itself: an option of another command and a command count,
        # a value and the words of a description do not.
        moved = script.replace("from analyze' -l 'history'", "from usage' -l 'history'")
        self.assertEqual(retired(*surfaces(moved)) ^ compares, {("analyze", "history"), ("usage", "history")})
        added = script + "complete -c 'drift' -n '__fish_use_subcommand' -a 'monitor' -f -d 'Status'\n"
        self.assertEqual(retired(*surfaces(added)) - compares, {("monitor", None)})
        self.assertIn("snapshot-backup", script)
        self.assertIn("--history lists them", script)
        self.assertEqual(retired(*keys(json.loads(self.cli("--json")))), set())
        view = Terminal(self, self.env, BINARY, rows=46)
        menu = view(until="Q Quit")
        self.assertIn("1. Clean", menu)
        self.assertNotRegex(menu, r"History|Monitor|Alerts|Activity")
        view(b"q")
        self.assertFalse(self.state.exists())

    def test_the_terminal_shows_the_reason_of_the_project_preview(self):
        file = self.project()
        path = "app/node_modules"
        plan = json.loads(self.cli("clean", path, "--json"))
        self.assertTrue(plan["eligible"], plan)
        view = Terminal(self, self.env, BINARY, "scan", "--logical", cols=145)
        screen = view(until="Recoverable space unknown")
        self.assertIn(path, screen)
        self.assertNotRegex(screen, "CHANGE|History|Alerts")
        self.assertIn(plan["reason"], view(b"p", until="Permanent deletion"))
        view(b"q")
        self.assertTrue(file.exists())
