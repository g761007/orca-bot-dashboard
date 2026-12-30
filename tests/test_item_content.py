"""Item content (description, done-means, links, status notes, comments).

All data is fictional. Content is masked before it reaches SQLite, kept when
Orca later prunes it, and served as JSON data (never as HTML).
"""
import functools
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
        self.assertEqual(bot["text"], "Please choose\n• Which one? (A / B)\n（附圖 1 張，未保存）")
        self.assertNotIn("shot.png", bot["text"])
        again = parse_event(bot_event("e6", "commented", 5, {
            "text": "Which one? A or B",
            "ask": {"questions": [{"prompt": "Which one?", "options": [{"label": "A"}]}]}}))
        self.assertEqual(again["text"], "Which one? A or B")  # not repeated
        for prompt, options, want in (("要用哪個？", "甲乙", "• 要用哪個？（甲／乙）"), ("どちら？", "AB", "• どちら？（A／B）"),
                                      ("Which one?", "甲乙", "• Which one?（甲／乙）")):
            e = parse_event(bot_event("e7", "commented", 5, {"ask": {"questions": [
                {"prompt": prompt, "options": [{"label": o} for o in options]}]}}))
            self.assertEqual(e["text"], want)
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

    def start(self):
        store.connect(self.db, log=lambda *_: None).close()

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
        self.start()
        self.check_masked()

    def test_only_the_masked_parts_change(self):
        self.start()
        after = self.dump()
        for table in ("bots", "messages"):
            self.assertEqual(after[table], self.before[table])
        kept = lambda dump: [(r[0], r[1]) + tuple(r[3:12]) for r in dump["items"]]  # all but the texts
        self.assertEqual(kept(after), kept(self.before))
        self.assertEqual([r[:7] for r in after["events"]], [r[:7] for r in self.before["events"]])

    def test_a_second_run_changes_nothing(self):
        self.start()
        first = self.check_masked()
        with closing(sqlite3.connect(self.db)) as conn:
            conn.row_factory = sqlite3.Row
            self.assertIsNone(store.mask_stored_texts(conn))        # not even looked at again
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
        self.start()
        self.check_masked()

    def test_a_killed_process_leaves_everything_as_it_was(self):
        code = ("import os, sys; sys.path.insert(0, %r); from dashboard import store; real = store.mask_text; n = []\n"
                "def mask(t):\n    n.append(1)\n    if len(n) > 8: os._exit(9)\n    return real(t)\n"
                "store.mask_text = mask; store.connect(%r)" % (os.path.dirname(os.path.dirname(os.path.abspath(__file__))), self.db))
        self.assertEqual(subprocess.run([sys.executable, "-B", "-c", code]).returncode, 9)
        self.assertEqual((self.dump(), self.version()), (self.before, 0))
        self.start()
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
            for error in ("7", "[1]", "null", json.dumps([{"code": "orca_not_run", "path": self.KEY, "reason": None}])):
                conn.execute("INSERT INTO syncs(started_at, finished_at, ok, error) VALUES(1, 2, 0, ?)", (error,))
            conn.commit()
        self.start()
        self.assertEqual(self.version(), store.MASK_VERSION)
        self.assertNotIn("dummyPass0", json.dumps(self.dump()))


class Watched(sqlite3.Connection):
    """A connection that remembers what was done with it. `fails` maps the start of a statement to an error."""
    made, fails = [], {}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.closed, self.statements = False, []
        self.made.append(self)

    def execute(self, sql, *args):
        self.statements.append(sql)
        for start, error in self.fails.items():
            if sql.startswith(start):
                raise error
        return super().execute(sql, *args)

    def close(self):
        self.closed = True
        super().close()


class OldBytesTest(unittest.TestCase):
    """SQLite leaves replaced text in unused parts of its file, so the file is written anew after the masking."""

    KEY = "dummyPass0" * 3

    def setUp(self):
        Watched.made, Watched.fails = [], {}
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = os.path.join(tmp.name, "it's old.sqlite3")
        with closing(store.connect(self.db)) as conn:  # as an older version left it, with a key in many texts
            for n in range(1, 61):
                store.upsert_item(conn, parse_item(raw_item(n, "Builder", "標題", "planned", 1, description="x" * 300)), 1)
                store.insert_events(conn, n, [{"event_id": "e1", "kind": "commented", "actor_kind": "bot", "at": 1, "from_status": None,
                                               "to_status": None, "author": "Builder", "text": "x"}])
            conn.execute("UPDATE items SET description=? || description", ("password=%s " % self.KEY,))
            conn.execute("UPDATE events SET text=?", ("y" * 200 + " password=" + self.KEY,))
            conn.execute("PRAGMA user_version=0")
            conn.commit()
        self.assertGreater(self.keys(), 0)
        self.logged = []
        Watched.made.clear()
        patch = mock.patch.object(store.sqlite3, "connect", functools.partial(sqlite3.connect, factory=Watched))
        patch.start()
        self.addCleanup(patch.stop)
        wait = mock.patch.object(store, "WRITE_WAIT_S", 0.2)
        wait.start()
        self.addCleanup(wait.stop)

    def keys(self):
        """How often the key stands in the bytes of the three files."""
        found = 0
        for end in ("", "-wal", "-shm"):
            if os.path.exists(self.db + end):
                with open(self.db + end, "rb") as f:
                    found += f.read().count(self.KEY.encode())
        return found

    def start(self):
        conn = store.connect(self.db, log=self.logged.append)
        self.addCleanup(conn.close)
        return conn

    def rewrites(self):
        return [s for c in Watched.made for s in c.statements if s == "VACUUM"]

    def check_masked(self, conn):
        self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], store.MASK_VERSION)
        self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0], "wal")
        texts = [r[0] for r in conn.execute("SELECT description FROM items UNION ALL SELECT text FROM events")]
        self.assertEqual((len(texts), [t for t in texts if self.KEY in t]), (120, []))

    def test_nothing_masked_stays_in_the_files(self):
        conn = self.start()
        self.assertEqual(self.keys(), 0)
        self.check_masked(conn)
        self.assertEqual(len(self.logged), 1)
        self.assertIn("120", self.logged[0])

    def test_only_in_that_step(self):
        self.start()
        self.assertEqual(len(self.rewrites()), 1)
        self.start()
        self.assertEqual(len(self.rewrites()), 1)
        store.connect(self.db + ".new", log=self.logged.append).close()  # a new database has nothing to drop
        self.assertEqual((len(self.rewrites()), len(self.logged)), (1, 1))

    def test_a_failure_leaves_the_masking_valid_and_says_what_to_do(self):
        for error in ("database or disk is full", "database is locked"):
            with self.subTest(error):
                Watched.fails = {"VACUUM": sqlite3.OperationalError(error)}
                conn = self.start()
                self.check_masked(conn)
                self.assertGreater(self.keys(), 0)
                line, = self.logged
                self.assertNotIn("\n", line)
                self.assertIn(error, line)
                command = line[line.index("sqlite3 "):]
                conn.close()
                Watched.fails = {}
                self.assertEqual(subprocess.run(command, shell=True, capture_output=True, text=True).stderr, "")
                self.assertEqual(self.keys(), 0)  # and what it says works
                self.logged.clear()
                self.setUp()

    def test_another_program_that_has_the_database_open(self):
        with closing(sqlite3.connect(self.db, isolation_level=None)) as other:
            other.execute("BEGIN")
            other.execute("SELECT count(*) FROM items").fetchone()  # it is reading, so -wal cannot be emptied
            conn = self.start()
            self.check_masked(conn)
            self.assertEqual(len(self.logged), 1)
            self.assertIn("sqlite3 ", self.logged[0])

    def test_the_service_and_the_sync_say_it_in_their_log(self):
        for start in (lambda: server.serve(self.db, None, log=self.logged.append),
                      lambda: sync.run_sync(self.db, cli=FakeCli({}, {}, []), log=self.logged.append)):
            Watched.fails = {"VACUUM": sqlite3.OperationalError("database or disk is full")}
            with mock.patch.object(server.Server, "serve_forever", lambda httpd: self.logged.append("running")):
                start()
            self.assertEqual(len([line for line in self.logged if "database or disk is full" in line]), 1)
            self.setUp()

    def test_a_connection_that_cannot_be_used_is_closed(self):
        for step in ("PRAGMA journal_mode", "PRAGMA table_info", "BEGIN IMMEDIATE", "UPDATE", "VACUUM"):
            for error in (sqlite3.DatabaseError("damaged"), KeyboardInterrupt()):
                if step == "VACUUM" and isinstance(error, sqlite3.Error):
                    continue  # that one is no reason to give up
                with self.subTest(step, error=error):
                    Watched.made, Watched.fails = [], {step: error}
                    with self.assertRaises(type(error)):
                        store.connect(self.db, log=self.logged.append)
                    self.assertEqual([c.closed for c in Watched.made], [True])
        Watched.fails = {}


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
        for path in ("/api/item/", "/api/item/999", "/api/item/abc", "/api/item/-1", "/api/item/%D9%A1"):
            with self.assertRaises(urllib.error.HTTPError) as cm:
                self.get(path)
            self.assertEqual(cm.exception.code, 404, path)

    def test_view_does_not_carry_item_content(self):
        view = json.loads(self.get("/api/view").read())
        self.assertNotIn("alert", json.dumps(view))


if __name__ == "__main__":
    unittest.main()
