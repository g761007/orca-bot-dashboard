"""Item content (description, done-means, links, status notes, comments).

All data is fictional. Content is masked before it reaches SQLite, kept when
Orca later prunes it, and served as JSON data (never as HTML).
"""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import closing
from http.server import ThreadingHTTPServer
from unittest import mock

from dashboard import server, store, sync
from dashboard.privacy import mask_text
from dashboard.sync import parse_event, parse_item, parse_links
from tests.fixtures import FakeCli, ms, raw_event, raw_item

BOT_ID = "11111111-2222-4333-8444-555555555555"  # the fixture owner of every item

# Raw values that must never be written to the database.
HOME = "/Users/alice"
UUID = "12345678-1234-4abc-8def-1234567890ab"
HASH = "0a1b2c3d4e"
TOKEN = "ghp_abcdefghijklmnop1234"
HANDLE = "orca_session_id:abc-123"
RAW_SECRETS = [HOME, UUID, HASH, TOKEN, HANDLE, "ctx_0123456789ab"]


def bot_event(eid, kind, at, data):
    e = raw_event(eid, kind, at, data)
    e["actor"]["botId"] = BOT_ID
    return e


def owner_comment(eid, at, text, **extra):
    e = raw_event(eid, "commented", at, dict({"text": text}, **extra), actor="owner")
    e["actor"] = {"kind": "owner", "device": UUID}
    return e


class ParseContentTest(unittest.TestCase):
    def test_item_content_is_masked(self):
        raw = raw_item(1, "Builder", "A", "planned", 1,
                       description="Repo %s/repo, chat %s, commit %s" % (HOME, UUID, HASH),
                       done_means="token %s via %s" % (TOKEN, HANDLE))
        row = parse_item(raw)
        self.assertEqual(row["description"], "Repo ~/repo, chat [id], commit [hash]")
        self.assertEqual(row["done_means"], "token [已遮蔽] via [id]")
        self.assertEqual(parse_item(raw_item(1, "Builder", "修 %s/x 的 %s" % (HOME, HASH), "planned", 1))["title"],
                         "修 ~/x 的 [hash]")

    def test_null_content_from_orca_means_not_filled_in(self):
        raw = raw_item(1, "Builder", "A", "planned", 1, description=None, done_means="")
        row = parse_item(raw)
        self.assertEqual((row["description"], row["done_means"]), ("", ""))

    def test_links_keep_safe_urls_only(self):
        links = parse_links([
            {"kind": "pr", "ref": "acme/app#5", "pr": {"ref": "acme/app#5", "state": "merged",
                                                   "title": "Fix login", "url": "javascript:alert(1)"}},
            {"kind": "dispatch", "ref": "ctx_0123456789ab", "title": "T1 in %s/x" % HOME,
             "state": "completed", "pr": {"ref": "acme/app#6"},
             "report": {"body": "long report %s" % HOME}},
            {"kind": "url", "ref": "javascript:alert(1)"},
            {"kind": "url", "ref": "https://example.com/docs"},
            {"kind": "url", "ref": "https://example.com/%s" % UUID},
        ])
        self.assertEqual(links[0], {"kind": "pr", "label": "acme/app#5　Fix login",
                                    "url": "https://github.com/acme/app/pull/5", "state": "merged"})
        self.assertEqual(links[1]["label"], "T1 in ~/x")
        self.assertEqual(links[1]["url"], "https://github.com/acme/app/pull/6")
        self.assertIsNone(links[2]["url"])  # javascript: is never a link
        self.assertEqual(links[3]["url"], "https://example.com/docs")
        self.assertIsNone(links[4]["url"])  # would need masking, so not a link
        dumped = json.dumps(links)
        self.assertNotIn("ctx_", dumped)
        self.assertNotIn("report", dumped)

    def test_comment_author_text_questions_and_images(self):
        bot = parse_event(bot_event("e2", "commented", 5, {
            "text": "Please choose",
            "ask": {"context": "Please choose", "questions": [
                {"prompt": "Which one?", "options": [{"label": "A"}, {"label": "B"}]}]},
            "images": [{"path": HOME + "/shot.png", "name": "shot.png"}],
        }), {BOT_ID: "Builder"})
        self.assertEqual(bot["author"], "Builder")
        self.assertEqual(bot["text"], "Please choose\n• Which one?（A／B）\n（附圖 1 張，未保存）")
        self.assertNotIn("shot.png", bot["text"])
        again = parse_event(bot_event("e6", "commented", 5, {
            "text": "Which one? A or B",
            "ask": {"questions": [{"prompt": "Which one?", "options": [{"label": "A"}]}]}}))
        self.assertEqual(again["text"], "Which one? A or B")  # not repeated
        owner = parse_event(owner_comment("e3", 6, "ok"))
        self.assertEqual(owner["author"], "擁有者")
        unknown = parse_event(raw_event("e4", "commented", 7, {"text": "x"}), {})
        self.assertEqual(unknown["author"], "bot")  # bot id not resolvable: kind only, never the id

    def test_status_note_kept(self):
        e = parse_event(raw_event("e5", "status", 8, {"from": "planned", "to": "waiting",
                                                     "note": "waiting on %s" % HANDLE}))
        self.assertEqual(e["text"], "waiting on [id]")


class ContentSyncTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "t.sqlite3")
        self.t = ms(2026, 12, 10, 9)
        self.log = lambda *_: None

    def tearDown(self):
        self.tmp.cleanup()

    def item(self, **kw):
        kw.setdefault("description", "Desc in %s/proj, chat %s" % (HOME, UUID))
        kw.setdefault("done_means", "Commit %s pushed with %s" % (HASH, TOKEN))
        kw.setdefault("links", [{"kind": "dispatch", "ref": "ctx_0123456789ab", "title": "Run",
                                 "state": "completed", "pr": None}])
        return {"Builder": [raw_item(1, "Builder", "A", "waiting", self.t, **kw)]}

    def events(self):
        t = self.t
        return [
            raw_event("e1", "made", t, {"status": "planned", "description": "copy " + HOME}),
            bot_event("e2", "commented", t + 1, {"text": "Bot note at %s/a, %s" % (HOME, HANDLE)}),
            owner_comment("e3", t + 2, "Owner reply %s" % TOKEN),
            raw_event("e4", "status", t + 3, {"from": "planned", "to": "waiting", "note": "see " + HASH}),
        ]

    def content(self):
        conn = store.connect(self.db)
        try:
            return store.load_item_content(conn, 1)
        finally:
            conn.close()

    def raw_db_bytes(self):
        raw = b""
        for path in (self.db, self.db + "-wal"):
            if os.path.exists(path):
                with open(path, "rb") as f:
                    raw += f.read()
        return raw

    def test_content_is_masked_before_it_is_written(self):
        ok, err = sync.run_sync(self.db, cli=FakeCli(self.item(last_event="e4"), {1: self.events()}, []),
                                log=self.log)
        self.assertTrue(ok, err)
        raw = self.raw_db_bytes()
        for secret in RAW_SECRETS:
            self.assertNotIn(secret.encode(), raw, secret)
        c = self.content()
        self.assertEqual(c["description"], "Desc in ~/proj, chat [id]")
        self.assertEqual(c["done_means"], "Commit [hash] pushed with [已遮蔽]")
        comments = [e for e in c["events"] if e["kind"] == "commented"]
        self.assertEqual([(e["author"], e["text"]) for e in comments],
                         [("Builder", "Bot note at ~/a, [id]"), ("擁有者", "Owner reply [已遮蔽]")])
        self.assertEqual(c["events"][-1]["text"], "see [hash]")
        self.assertEqual(c["content_synced"], 1)

    def titles(self):
        conn = store.connect(self.db)
        try:
            return {r["number"]: r["title"] for r in conn.execute("SELECT number, title FROM items")}
        finally:
            conn.close()

    def test_title_is_masked_before_it_is_written(self):
        title = "Acorn：" + " ".join(RAW_SECRETS)
        items = {"Builder": [raw_item(1, "Builder", title, "planned", self.t)]}
        # The creation event repeats the title; that copy must not be stored either.
        events = {1: [raw_event("e1", "made", self.t, {"status": "planned", "title": title})]}
        ok, err = sync.run_sync(self.db, cli=FakeCli(items, events, []), log=self.log)
        self.assertTrue(ok, err)
        raw = self.raw_db_bytes()
        for secret in RAW_SECRETS:
            self.assertNotIn(secret.encode(), raw, secret)
        self.assertEqual(self.titles(), {1: "Acorn：~ [id] [hash] [已遮蔽] [id] [id]"})

    def test_pruned_comments_and_description_are_kept(self):
        evs = self.events()
        sync.run_sync(self.db, cli=FakeCli(self.item(last_event="e4"), {1: evs}, []), log=self.log)
        # Orca prunes the comments and the description, and a new comment arrives.
        later = [evs[0], evs[3], raw_event("e9", "commented", self.t + 9, {"text": "new"})]
        cli = FakeCli(self.item(last_event="e9", description="", links=[]), {1: later}, [])
        ok, err = sync.run_sync(self.db, cli=cli, log=self.log)
        self.assertTrue(ok, err)
        c = self.content()
        self.assertEqual([e["event_id"] for e in self._ids()], ["e1", "e2", "e3", "e4", "e9"])
        self.assertEqual([e["text"] for e in c["events"] if e["kind"] == "commented"],
                         ["Bot note at ~/a, [id]", "Owner reply [已遮蔽]", "new"])
        self.assertEqual(c["description"], "Desc in ~/proj, chat [id]")
        self.assertEqual(len(c["links"]), 1)

    def _ids(self):
        conn = store.connect(self.db)
        try:
            return [dict(r) for r in conn.execute(
                "SELECT event_id FROM events WHERE item_number=1 ORDER BY at, event_id")]
        finally:
            conn.close()

    def test_v1_database_is_backfilled_once(self):
        # A v1 database: no content columns, events stored without text, one of
        # which Orca has since pruned.
        conn = sqlite3.connect(self.db)
        conn.executescript("""
            CREATE TABLE items (number INTEGER PRIMARY KEY, bot TEXT, title TEXT, status TEXT,
              created_at INTEGER, updated_at INTEGER, last_activity_at INTEGER, closed_at INTEGER,
              pr_refs TEXT NOT NULL DEFAULT '[]', item_last_event_id TEXT, events_cursor TEXT,
              events_complete INTEGER NOT NULL DEFAULT 0, first_seen INTEGER NOT NULL,
              last_seen INTEGER NOT NULL);
            CREATE TABLE events (item_number INTEGER NOT NULL, event_id TEXT NOT NULL, kind TEXT,
              actor_kind TEXT, at INTEGER, from_status TEXT, to_status TEXT,
              PRIMARY KEY (item_number, event_id));
        """)
        conn.execute("INSERT INTO items VALUES(1,'Builder','A','waiting',1,1,1,NULL,'[]','e4','e4',1,1,1)")
        for eid, kind, at in (("e0", "commented", self.t - 1), ("e1", "made", self.t),
                              ("e2", "commented", self.t + 1), ("e4", "status", self.t + 3)):
            conn.execute("INSERT INTO events VALUES(1,?,?,'bot',?,NULL,NULL)", (eid, kind, at))
        conn.commit()
        conn.close()

        evs = self.events()  # e0 is gone from Orca
        cli = FakeCli(self.item(last_event="e4", description="", links=[]), {1: evs}, [])
        ok, err = sync.run_sync(self.db, cli=cli, log=self.log)
        self.assertTrue(ok, err)
        self.assertEqual(cli.event_calls, [(1, None)])  # full re-read despite unchanged lastEventId
        c = self.content()
        by_id = {e["at"]: e for e in c["events"]}
        self.assertIsNone(by_id[self.t - 1]["text"])  # pruned before backfill: stays, no text
        self.assertEqual(by_id[self.t + 1]["text"], "Bot note at ~/a, [id]")
        self.assertEqual(len(c["events"]), 5)
        # Empty in Orca is "not filled in", not "pruned".
        self.assertEqual((c["description"], c["links"]), ("", []))

        cli = FakeCli(self.item(last_event="e4"), {1: evs}, [])
        sync.run_sync(self.db, cli=cli, log=self.log)
        self.assertEqual(cli.event_calls, [])  # backfill happens only once

    def test_item_never_content_synced_reports_it(self):
        conn = store.connect(self.db)
        store.upsert_item(conn, {"number": 3, "bot": "Nova", "title": "t", "status": "planned",
                                 "created_at": 1, "updated_at": 1, "last_activity_at": 1,
                                 "closed_at": None, "pr_refs": []}, 1)
        conn.commit()
        c = store.load_item_content(conn, 3)
        conn.close()
        self.assertEqual(c["content_synced"], 0)
        self.assertIsNone(c["description"])
        self.assertEqual(c["events"], [])


class OldTextTest(unittest.TestCase):
    """New masking rules also reach what was stored before them, once and without losing anything."""

    KEY = "password=" + "dummyPass0"  # and what an older version did not mask
    LINKS = json.dumps([{"kind": "url", "label": "見 " + KEY, "url": "https://example.com/?token=" + "Dummy0" * 6, "state": None},
                        {"kind": "pr", "label": "acme/app#5　標題", "url": "https://github.com/acme/app/pull/5", "state": "open"}],
                       ensure_ascii=False)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = os.path.join(tmp.name, "t.sqlite3")
        t = ms(2026, 12, 10, 9)
        items = {"Builder": [raw_item(n, "Builder", "標題 %d" % n, "waiting", t, last_event="e2", links=[{"kind": "pr", "ref": "acme/app#5"}])
                             for n in (1, 2)]}
        events = {n: [raw_event("e1", "made", t, {"status": "planned"}), raw_event("e2", "commented", t + 1, {"text": "x"})] for n in (1, 2)}
        self.cli = lambda: FakeCli({"Builder": items["Builder"][:1]}, events, [])  # Orca no longer has item 2
        self.assertTrue(sync.run_sync(self.db, cli=FakeCli(items, events, []), log=lambda *_: None)[0])
        with closing(sqlite3.connect(self.db)) as conn:  # as an older version left it
            conn.execute("UPDATE items SET title=?, description=?, done_means=?, links=?", ("修 " + HOME + "/x", "a\n" + self.KEY + "\nb",
                                                                                        "看 " + self.KEY, self.LINKS))
            conn.execute("UPDATE events SET text=? WHERE kind='commented'", ("貼上 " + self.KEY + "，謝謝",))
            conn.execute("UPDATE events SET text=NULL, author=? WHERE kind='made'", ("Builder",))
            conn.execute("INSERT INTO syncs(started_at, finished_at, ok, error) VALUES(1, 2, 0, ?)", ("讀不到 " + HOME + "/x",))
            conn.execute("PRAGMA user_version=0")
            conn.commit()
        self.before = self.dump()

    def dump(self):
        with closing(sqlite3.connect(self.db)) as conn:
            return {t: conn.execute("SELECT * FROM %s ORDER BY rowid" % t).fetchall() for t in ("bots", "items", "events", "messages", "syncs")}

    def version(self):
        with closing(sqlite3.connect(self.db)) as conn:
            return conn.execute("PRAGMA user_version").fetchone()[0]

    def check_masked(self):
        after = self.dump()
        self.assertEqual({t: len(r) for t, r in after.items()}, {t: len(r) for t, r in self.before.items()})
        text = json.dumps(after, ensure_ascii=False)
        for secret in ("dummyPass0", "Dummy0Dummy0", HOME):
            self.assertNotIn(secret, text)
        with closing(store.connect(self.db)) as conn:
            for n in (1, 2):
                c = store.load_item_content(conn, n)
                self.assertEqual((c["description"], c["done_means"]), ("a\npassword=[已遮蔽]\nb", "看 password=[已遮蔽]"))
                self.assertEqual(c["links"][0], {"kind": "url", "label": "見 password=[已遮蔽]", "url": None, "state": None})
                self.assertEqual(c["links"][1], json.loads(self.LINKS)[1])
                self.assertEqual([e["text"] for e in c["events"]], [None, "貼上 password=[已遮蔽]，謝謝"])
                self.assertEqual([e["author"] for e in c["events"]][0], "Builder")
            self.assertEqual({r["title"] for r in store.load_all(conn)["items"]}, {"修 ~/x"})
            self.assertIn("讀不到 ~/x", {r[0] for r in conn.execute("SELECT error FROM syncs")})
        return after

    def test_everything_is_masked_at_the_next_start_also_without_orca(self):
        store.connect(self.db).close()
        self.check_masked()

    def test_only_the_masked_parts_change(self):
        store.connect(self.db).close()
        after = self.dump()
        for table in ("bots", "messages"):
            self.assertEqual(after[table], self.before[table])
        kept = lambda dump: [(r[0], r[1]) + tuple(r[3:12]) for r in dump["items"]]  # all but the texts
        self.assertEqual(kept(after), kept(self.before))
        self.assertEqual([r[:7] for r in after["events"]], [r[:7] for r in self.before["events"]])

    def test_a_second_run_changes_nothing(self):
        store.connect(self.db).close()
        first = self.check_masked()
        with closing(sqlite3.connect(self.db)) as conn:
            conn.row_factory = sqlite3.Row
            self.assertEqual(store.mask_stored_texts(conn), 0)      # not even looked at again
            conn.execute("PRAGMA user_version=0")
            self.assertEqual(store.mask_stored_texts(conn), 0)      # and a masked database is as it should be
        self.assertEqual(self.dump(), first)

    def test_an_interrupted_run_leaves_everything_as_it_was_and_is_made_up_for(self):
        for stop in (KeyboardInterrupt, sqlite3.OperationalError):
            calls = []

            def mask(text):
                calls.append(text)
                if len(calls) > 6:
                    raise stop()
                return mask_text(text)

            with mock.patch.object(store, "mask_text", mask), self.assertRaises(stop):
                store.connect(self.db)
            self.assertEqual((self.dump(), self.version()), (self.before, 0))
        store.connect(self.db).close()
        self.check_masked()

    def test_a_killed_process_leaves_everything_as_it_was(self):
        code = ("import os, sys; sys.path.insert(0, %r); from dashboard import store; real = store.mask_text; n = []\n"
                "def mask(t):\n    n.append(1)\n    if len(n) > 8: os._exit(9)\n    return real(t)\n"
                "store.mask_text = mask; store.connect(%r)" % (os.path.dirname(os.path.dirname(os.path.abspath(__file__))), self.db))
        self.assertEqual(subprocess.run([sys.executable, "-B", "-c", code]).returncode, 9)
        self.assertEqual((self.dump(), self.version()), (self.before, 0))
        store.connect(self.db).close()
        self.check_masked()

    def test_the_first_sync_of_the_new_version_loses_nothing(self):
        ok, error = sync.run_sync(self.db, cli=self.cli(), log=lambda *_: None)
        self.assertTrue(ok, error)
        after = self.dump()
        self.assertEqual([len(after[t]) for t in ("items", "events", "messages")], [len(self.before[t]) for t in ("items", "events", "messages")])
        self.assertNotIn("dummyPass0", json.dumps(after))

    def test_odd_stored_values_do_not_stop_it(self):
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("UPDATE items SET links=NULL, description=NULL, title='' WHERE number=1")
            conn.execute("UPDATE items SET links=? WHERE number=2", ("{broken " + self.KEY,))
            conn.commit()
        store.connect(self.db).close()
        self.assertEqual(self.version(), store.MASK_VERSION)
        self.assertNotIn("dummyPass0", json.dumps(self.dump()))


class ItemApiTest(unittest.TestCase):
    """The page gets item text as JSON strings; the browser inserts it with textContent."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db = os.path.join(cls.tmp.name, "t.sqlite3")
        t = ms(2026, 12, 10, 9)
        evil = '<script>alert(1)</script><img src=x onerror=alert(2)> [x](javascript:alert(3))'
        items = {"Builder": [raw_item(1, "Builder", "A", "waiting", t, last_event="e2",
                                      description=evil, links=[{"kind": "url", "ref": "javascript:alert(4)"}])]}
        events = {1: [raw_event("e1", "made", t, {"status": "planned"}),
                      raw_event("e2", "commented", t + 1, {"text": evil})]}
        sync.run_sync(cls.db, cli=FakeCli(items, events, []), log=lambda *_: None)
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(cls.db, lambda *_: None))
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:%d" % cls.httpd.server_address[1]
        cls.evil = evil

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.tmp.cleanup()

    def get(self, path):
        return urllib.request.urlopen(self.base + path, timeout=5)

    def test_item_text_is_json_data_and_links_are_not_javascript(self):
        res = self.get("/api/item/1")
        self.assertTrue(res.headers["Content-Type"].startswith("application/json"))
        c = json.loads(res.read())
        self.assertEqual(c["description"], self.evil)  # unchanged data, not HTML
        self.assertEqual([e["text"] for e in c["events"] if e["kind"] == "commented"], [self.evil])
        self.assertIsNone(c["links"][0]["url"])

    def test_unknown_or_malformed_item_is_404(self):
        for path in ("/api/item/999", "/api/item/abc", "/api/item/-1", "/api/item/%D9%A1"):
            with self.assertRaises(urllib.error.HTTPError) as cm:
                self.get(path)
            self.assertEqual(cm.exception.code, 404, path)

    def test_view_does_not_carry_item_content(self):
        view = json.loads(self.get("/api/view").read())
        self.assertNotIn("alert", json.dumps(view))


if __name__ == "__main__":
    unittest.main()
