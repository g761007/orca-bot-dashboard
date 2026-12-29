"""Finding and calling the Orca CLI. Only a fake script runs, never the real one."""
import os
import stat
import sys
import tempfile
import unittest
from unittest import mock

from dashboard import orca_cli
from dashboard.orca_cli import OrcaCli, OrcaError, find_orca

FAKE = """#!%s
import json, os, sys
print(json.dumps({"ok": True, "result": {"args": sys.argv[1:],
                  "orca_vars": sorted(k for k in os.environ if k.startswith("ORCA_"))}}))
""" % sys.executable


class OrcaCliTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="fake orca ")  # a space in the path must not matter
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.fake = self.script("orca")

    def script(self, name):
        path = os.path.join(self.dir, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(FAKE)
        os.chmod(path, stat.S_IRWXU)
        return path

    def find(self, env, candidates=()):
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(orca_cli, "_CANDIDATES", candidates):
            return find_orca()

    def test_orca_bin_then_path_then_the_app_folders(self):
        other = self.script("other")
        self.assertEqual(self.find({"ORCA_BIN": other, "PATH": self.dir}, (self.fake,)), other)
        self.assertEqual(self.find({"PATH": self.dir}, (other,)), self.fake)
        self.assertEqual(self.find({"PATH": "/nonexistent"}, ("/nonexistent/orca", other)), other)

    def test_not_found_says_what_to_set(self):
        with self.assertRaisesRegex(OrcaError, "ORCA_BIN"):
            self.find({"PATH": "/nonexistent"})

    def test_a_wrong_orca_bin_says_what_to_set(self):
        text = os.path.join(self.dir, "notes.txt")
        with open(text, "w", encoding="utf-8") as f:
            f.write("not a program")
        for path in (os.path.join(self.dir, "missing"), text, self.dir):
            with mock.patch.dict(os.environ, {"ORCA_BIN": path}), self.assertRaisesRegex(OrcaError, "ORCA_BIN"):
                OrcaCli().run("bot", "list")

    def test_the_app_folders_belong_to_no_particular_user(self):
        self.assertEqual({p.replace(os.path.expanduser("~"), "~") for p in orca_cli._CANDIDATES},
                         {"/Applications/Orca.app/Contents/Resources/bin/orca",
                          "~/Applications/Orca.app/Contents/Resources/bin/orca"})

    def test_the_cli_runs_without_the_session_of_the_caller(self):
        with mock.patch.dict(os.environ, {"ORCA_SESSION": "x", "ORCA_BIN": self.fake}):
            result = OrcaCli().run("bot", "list")
        self.assertEqual(result, {"args": ["bot", "list", "--json"], "orca_vars": []})

    def test_no_name_or_position_can_become_an_option(self):
        calls = []
        cli = OrcaCli(self.fake)
        cli.run = lambda *args: calls.append(args) or {
            "items": [1], "events": [1], "nextCursor": "--cursor-x" if len(calls) % 2 else None}
        cli.chats("--environment=x")
        calls.clear()
        cli.items("--environment=x")
        cli.events(7, after="--e1")
        self.assertEqual([[a for a in args if a.startswith("--") and "x" in a or "e1" in a] for args in calls],
                         [["--bot=--environment=x"], ["--bot=--environment=x", "--cursor=--cursor-x"],
                          ["--after=--e1"], ["--after=--cursor-x"]])

    def test_an_answer_without_its_list_is_an_error_and_an_empty_list_is_not(self):
        cli = OrcaCli(self.fake)
        asks = {"items": lambda: cli.recent_items("Nova"), "worktrees": cli.workspaces, "workers": cli.workers}
        for key, ask in asks.items():
            cli.run = lambda *args: {key: []}
            self.assertEqual(ask(), [])
            for odd in ({}, {"other": "SECRET"}, {key: None}, {key: {"SECRET": 1}}, {key: ["SECRET"]}, ["SECRET"], "SECRET"):
                cli.run = lambda *args: odd
                with self.assertRaises(OrcaError) as caught:
                    ask()
                self.assertEqual(caught.exception.code, "orca_odd")
                self.assertNotIn("SECRET", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
