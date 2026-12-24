"""Item content (description, done-means, links, status notes, comments).

All data is fictional. Content is masked before it reaches SQLite, kept when
Orca later prunes it, and served as JSON data (never as HTML).
"""
import json
import os
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

from dashboard import server, store, sync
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

    def test_old_raw_titles_are_masked_by_the_next_sync_only_once(self):
        t, old = self.t, "修 %s/x 的 %s" % (HOME, HASH)
        def cli(*numbers):
            items = [raw_item(n, "Builder", old, "planned", t) for n in numbers]
            return FakeCli({"Builder": items}, {n: [raw_event("e1", "made", t, {"status": "planned"})] for n in numbers}, [])
        sync.run_sync(self.db, cli=cli(1, 2), log=self.log)
        conn = store.connect(self.db)  # as an older version left it
        conn.execute("UPDATE items SET title=?", (old,))
        conn.commit()
        conn.close()

        # Item 1 is unchanged in Orca; item 2 is no longer listed there.
        first = cli(1)
        ok, err = sync.run_sync(self.db, cli=first, log=self.log)
        self.assertTrue(ok, err)
        self.assertEqual(self.titles(), {1: "修 ~/x 的 [hash]", 2: "修 ~/x 的 [hash]"})
        self.assertEqual(first.event_calls, [])  # a masked title does not look like a change

        second = cli(1)
        sync.run_sync(self.db, cli=second, log=self.log)
        self.assertEqual(self.titles(), {1: "修 ~/x 的 [hash]", 2: "修 ~/x 的 [hash]"})
        self.assertEqual(second.event_calls, [])
        conn = store.connect(self.db)
        self.assertEqual(store.mask_stored_titles(conn), 0)
        conn.close()

    def test_old_titles_are_masked_even_when_orca_cannot_be_read(self):
        conn = store.connect(self.db)
        store.upsert_item(conn, dict(parse_item(raw_item(1, "Builder", "x", "planned", 1)), title="看 " + HOME), 1)
        conn.commit()
        conn.close()
        ok, _ = sync.run_sync(self.db, cli=FakeCli({}, {}, [], fail={"bots"}), log=self.log)
        self.assertFalse(ok)
        self.assertEqual(self.titles(), {1: "看 ~"})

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
