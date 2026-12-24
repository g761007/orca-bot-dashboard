"""The server that serve() starts, and what it answers when the database is in use elsewhere."""
import json
import os
import socket
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

from dashboard import server, store, sync
from tests.fixtures import FakeCli, raw_event, raw_item


class ServeTest(unittest.TestCase):
    def test_many_connections_can_wait_at_once(self):
        connected = []

        def burst(httpd):  # nothing is accepted meanwhile, so every connection has to queue
            clients = []
            try:
                for _ in range(60):
                    clients.append(socket.create_connection(httpd.server_address, timeout=2))
            except OSError:
                pass
            connected.append((httpd.server_address[0], len(clients)))
            for c in clients:
                c.close()

        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(server.Server, "serve_forever", burst):
            server.serve(os.path.join(tmp, "t.sqlite3"), port, log=lambda *_: None)
        self.assertEqual(connected, [("127.0.0.1", 60)])


class DatabaseTest(unittest.TestCase):
    PAGES = ("/api/view", "/api/wall", "/api/board?name=%E6%9C%AA%E5%88%86%E9%A1%9E", "/api/item/1", "/api/avatar?name=Nova")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = os.path.join(tmp.name, "a b#c?d%20.sqlite3")  # every character that means something in a URI
        cli = FakeCli({"Nova": [raw_item(1, "Nova", "A", "planned", 1000)]}, {1: [raw_event("e1", "made", 1000, {"status": "planned"})]}, [])
        self.assertEqual(sync.run_sync(self.db, cli=cli, log=lambda *_: None), (True, None))
        self.logged = []
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(
            self.db, self.logged.append, projects_path=os.path.join(tmp.name, "projects.ini")))
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        self.base = "http://127.0.0.1:%d" % httpd.server_address[1]
        for name, seconds in (("READ_WAIT_S", 0.2), ("WRITE_WAIT_S", 0.2)):
            if hasattr(store, name):
                patch = mock.patch.object(store, name, seconds)
                patch.start()
                self.addCleanup(patch.stop)

    def status(self, path):
        try:
            with urllib.request.urlopen(self.base + path, timeout=8) as res:
                return res.status, json.load(res)
        except urllib.error.HTTPError as e:
            with e:
                return e.code, json.load(e)

    def lock(self):
        """Another program that lets nobody else read or write."""
        conn = sqlite3.connect(self.db, isolation_level=None, check_same_thread=False)
        self.addCleanup(conn.close)
        conn.execute("PRAGMA locking_mode=EXCLUSIVE")
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("UPDATE items SET updated_at=updated_at")
        return conn

    def test_reading_does_no_schema_work(self):
        with mock.patch.object(store, "connect", side_effect=AssertionError("schema work")):
            self.assertEqual([self.status(p)[0] for p in self.PAGES], [200, 200, 200, 200, 404])

    def test_reading_cannot_write(self):
        conn = store.connect_readonly(self.db)
        self.addCleanup(conn.close)
        with self.assertRaises(sqlite3.OperationalError):
            conn.execute("DELETE FROM items")

    def test_a_locked_database_gets_a_short_retry(self):
        other = self.lock()
        with mock.patch.object(store, "READ_WAIT_S", 6):
            threading.Timer(0.5, other.close).start()
            self.assertEqual(self.status("/api/view")[0], 200)

    def test_a_database_that_stays_locked_gets_a_message(self):
        other = self.lock()
        for path in self.PAGES:
            code, body = self.status(path)
            self.assertEqual((code, "資料庫" in body["error"]), (503, True), path)
        self.assertTrue(self.logged)
        other.close()
        self.assertEqual(self.status("/api/view")[0], 200)

    def test_a_sync_that_cannot_write_says_so_and_the_next_one_works(self):
        other = self.lock()
        ok, error = sync.run_sync(self.db, cli=FakeCli({}, {}, []), log=self.logged.append)
        self.assertEqual((ok, "資料庫" in error, sync.is_syncing()), (False, True, False))
        other.close()
        self.assertTrue(sync.run_sync(self.db, cli=FakeCli({}, {}, []), log=lambda *_: None)[0])

    def test_a_deleted_database_gets_a_message_and_comes_back_with_the_next_sync(self):
        for name in os.listdir(os.path.dirname(self.db)):
            os.remove(os.path.join(os.path.dirname(self.db), name))
        self.assertEqual(self.status("/api/view")[0], 503)
        self.assertEqual(os.listdir(os.path.dirname(self.db)), [])  # reading does not leave an empty file
        sync.run_sync(self.db, cli=FakeCli({}, {}, []), log=lambda *_: None)
        self.assertEqual(self.status("/api/view")[0], 200)

    def test_the_server_starts_with_a_locked_database(self):
        self.lock()
        started = []
        with mock.patch.object(server.Server, "serve_forever", lambda httpd: started.append(httpd)):
            server.serve(self.db, None, log=self.logged.append)
        self.assertEqual(len(started), 1)


if __name__ == "__main__":
    unittest.main()
