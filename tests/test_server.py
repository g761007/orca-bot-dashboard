"""The server that serve() starts, and what it answers when the database is in use elsewhere."""
import http.client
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

    def test_errors_are_codes(self):
        for path in ("/api/item/99", "/api/item/x", "/api/avatar?name=x", "/api/nothing", "/static/nothing.js"):
            self.assertEqual(self.status(path), (404, {"error": {"code": "not_found"}}), path)

    def test_a_very_large_item_number_is_just_not_found(self):
        for digits in (19, 30, 5000):
            self.assertEqual(self.status("/api/item/" + "9" * digits)[0], 404, digits)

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
            self.assertEqual((code, body["error"]), (503, {"code": "db_not_read"}), path)
        self.assertTrue(self.logged)
        other.close()
        self.assertEqual(self.status("/api/view")[0], 200)

    def test_a_sync_that_cannot_write_says_so_and_the_next_one_works(self):
        other = self.lock()
        ok, error = sync.run_sync(self.db, cli=FakeCli({}, {}, []), log=self.logged.append)
        self.assertEqual((ok, "database" in error, sync.is_syncing()), (False, True, False))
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


class OtherSiteTest(unittest.TestCase):
    """Any page in the browser can send requests to 127.0.0.1. Only the dashboard's own may do something."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        db = os.path.join(cls.tmp.name, "t.sqlite3")
        sync.run_sync(db, cli=FakeCli({}, {}, []), log=lambda *_: None)
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(
            db, lambda *_: None, projects_path=os.path.join(cls.tmp.name, "projects.ini")))
        threading.Thread(target=cls.httpd.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        cls.port = cls.httpd.server_address[1]
        cls.own = "http://127.0.0.1:%d" % cls.port

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.tmp.cleanup()

    def ask(self, method, path, site=None, mode=None, dest=None, origin=None, host=None):
        headers = {"Sec-Fetch-Site": site, "Sec-Fetch-Mode": mode, "Sec-Fetch-Dest": dest, "Origin": origin, "Host": host}
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            with mock.patch.object(sync, "run_sync", lambda *a, **k: self.synced.append(1)):
                conn.request(method, path, headers={k: v for k, v in headers.items() if v})
                res = conn.getresponse()
                res.read()
            return res.status, res.headers
        finally:
            conn.close()

    def setUp(self):
        self.synced = []

    def test_what_the_owner_does_keeps_working(self):
        for name, args in {
            "typed address or bookmark": ("GET", "/project?name=x", "none", "navigate", "document"),
            "link on another site or in another program": ("GET", "/wall", "cross-site", "navigate", "document"),
            "link on another local page": ("GET", "/", "same-site", "navigate", "document"),
            "link on the page itself": ("GET", "/wall", "same-origin", "navigate", "document"),
            "script of the page": ("GET", "/static/app.js", "same-origin", "no-cors", "script"),
            "data for the page": ("GET", "/api/view", "same-origin", "cors", "empty"),
            "data typed as an address": ("GET", "/api/view", "none", "navigate", "document"),
            "curl": ("GET", "/api/view"),
        }.items():
            with self.subTest(name):
                self.assertEqual(self.ask(*args)[0], 200)
        self.assertEqual(self.ask("POST", "/api/sync", "same-origin", "cors", "empty", self.own)[0], 202)
        self.assertEqual(self.ask("POST", "/api/sync")[0], 202)  # curl, or a browser that sends neither header
        self.assertEqual(len(self.synced), 2)

    def test_other_sites_get_nothing_and_start_nothing(self):
        evil = "http://evil.example"
        for name, args in {
            "form that fills the window": ("POST", "/api/sync", "cross-site", "navigate", "document", evil),
            "form in a frame": ("POST", "/api/sync", "cross-site", "navigate", "iframe", evil),
            "fetch": ("POST", "/api/sync", "cross-site", "no-cors", "empty", evil),
            "fetch from another local server": ("POST", "/api/sync", "same-site", "no-cors", "empty", "http://127.0.0.1:1"),
            "older browser, only Origin": ("POST", "/api/sync", None, None, None, evil),
            "Origin of a file or a sandbox": ("POST", "/api/sync", None, None, None, "null"),
            "timing a project name": ("GET", "/api/board?name=x", "cross-site", "no-cors", "empty"),
            "data in a new window": ("GET", "/api/board?name=x", "cross-site", "navigate", "document"),
            "image": ("GET", "/api/avatar?name=Nova", "cross-site", "no-cors", "image"),
            "script": ("GET", "/static/app.js", "cross-site", "no-cors", "script"),
            "frame": ("GET", "/wall", "cross-site", "navigate", "iframe"),
            "object": ("GET", "/wall", "cross-site", "navigate", "object"),
            "other name for this computer": ("GET", "/", "none", "navigate", "document", None, "evil.example"),
        }.items():
            with self.subTest(name):
                self.assertEqual(self.ask(*args)[0], 403)
        self.assertEqual(self.synced, [])
        # Newer versions of Python already drop the second slash; the address means nothing then.
        self.assertIn(self.ask("GET", "//x/api/board?name=x", "cross-site", "navigate", "document")[0], (403, 404))

    def test_every_answer_carries_the_security_headers(self):
        for path in ("/", "/static/app.js", "/api/view", "/api/item/1", "/nothing"):
            headers = self.ask("GET", path)[1]
            self.assertEqual({n: headers[n] for n in ("X-Content-Type-Options", "X-Frame-Options", "Referrer-Policy",
                                                      "Cross-Origin-Resource-Policy")},
                             {"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer",
                              "Cross-Origin-Resource-Policy": "same-origin"}, path)
            csp = dict(p.split(" ", 1) for p in headers["Content-Security-Policy"].split("; "))
            self.assertEqual((csp["default-src"], csp["script-src"], csp["connect-src"], csp["frame-ancestors"], csp["form-action"]),
                             ("'none'", "'self'", "'self'", "'none'", "'none'"), path)


if __name__ == "__main__":
    unittest.main()
