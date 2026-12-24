"""The command itself: who may read the files it leaves behind. Runs with a fake orca, never the real one."""
import os
import stat
import subprocess
import sys
import tempfile
import unittest

from dashboard import store
from dashboard.__main__ import keep_private

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAKE = """#!%s
import json, os, sys
old = os.umask(0)
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "umask.txt"), "w") as f:
    f.write(oct(old))
print(json.dumps({"ok": True, "result": {}}))
""" % sys.executable


def mode(path):
    return stat.S_IMODE(os.lstat(path).st_mode)


class FileRightsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = os.path.realpath(tmp.name)
        self.bin = self.write("orca", FAKE, 0o755)

    def write(self, name, text, rights):
        path = os.path.join(self.dir, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(path, rights)
        return path

    def sync(self, db):
        done = subprocess.run([sys.executable, "-B", "-m", "dashboard", "sync", "--db", db], cwd=ROOT, umask=0o022,
                              env=dict(os.environ, ORCA_BIN=self.bin), capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_new_files_are_only_for_the_owner(self):
        folder = os.path.join(self.dir, "data")
        self.sync(os.path.join(folder, "new.sqlite3"))
        self.assertEqual(mode(folder), 0o700)
        self.assertEqual({mode(os.path.join(folder, n)) for n in os.listdir(folder)}, {0o600})

    def test_the_files_of_an_older_version_are_corrected_and_nothing_else(self):
        folder = os.path.join(self.dir, "old")
        os.mkdir(folder, 0o755)
        os.chmod(folder, 0o755)
        db = os.path.join(folder, "t.sqlite3")
        conn = store.connect(db)  # stays open, so that -wal and -shm are there
        self.addCleanup(conn.close)
        store.upsert_bot(conn, "Nova", 1)
        conn.commit()
        for name in ("t.sqlite3", "t.sqlite3-wal", "t.sqlite3-shm"):
            os.chmod(os.path.join(folder, name), 0o644)
        beside = [self.write(os.path.join("old", n), "x", 0o644) for n in ("t.sqlite3-journal.txt", "t.sqlite3.bak", "notes")]
        self.sync(db)
        self.assertEqual([mode(db + s) for s in ("", "-wal", "-shm")], [0o600] * 3)
        self.assertEqual([mode(p) for p in beside], [0o644] * 3)
        self.assertEqual(mode(folder), 0o755)

    def test_a_database_that_is_a_link(self):
        real, link = os.path.join(self.dir, "real.sqlite3"), os.path.join(self.dir, "link.sqlite3")
        store.connect(real).close()
        os.chmod(real, 0o644)
        os.symlink(real, link)
        self.sync(link)
        self.assertEqual(mode(real), 0o600)

    def test_links_and_folders_in_place_of_the_other_files_are_left_alone(self):
        db, other = self.write("t.sqlite3", "", 0o644), self.write("other", "x", 0o644)
        os.symlink(other, db + "-wal")
        os.mkdir(db + "-shm")
        os.chmod(db + "-shm", 0o755)
        keep_private(db)
        self.assertEqual((mode(db), mode(other), mode(db + "-shm")), (0o600, 0o644, 0o755))

    def test_orca_keeps_the_rights_it_would_have_without_the_dashboard(self):
        # It may start other programs, whose files are not ours to restrict.
        self.sync(os.path.join(self.dir, "t.sqlite3"))
        with open(os.path.join(self.dir, "umask.txt"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "0o22")


if __name__ == "__main__":
    unittest.main()
