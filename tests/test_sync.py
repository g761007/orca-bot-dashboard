import json
import os
import tempfile
import unittest

from dashboard import store, sync
from dashboard.sync import iso_to_ms, parse_event, parse_item, parse_message
from tests.fixtures import FakeCli, ms, raw_event, raw_item, raw_message


class ParseTest(unittest.TestCase):
    def test_parse_item_keeps_title_and_safe_pr_refs_only(self):
        raw = raw_item(7, "Builder", "Acorn：修正", "in_progress", ms(2026, 12, 1), links=[
            {"kind": "pr", "ref": "acme/app#5"},
            {"kind": "dispatch", "pr": {"ref": "acme/app#6"}},
            {"kind": "dispatch", "pr": None},
            {"kind": "pr", "ref": "not a ref"},
            {"kind": "url", "ref": "https://example.com"},
        ])
        row = parse_item(raw)
        self.assertEqual(row["bot"], "Builder")
        self.assertEqual(row["pr_refs"], ["acme/app#5", "acme/app#6"])
        self.assertEqual(row["description"], "Fictional description.")
        self.assertNotIn("uid", row)

    def test_parse_event_status_and_made(self):
        e = parse_event(raw_event("e5", "status", 10, {"from": "planned", "to": "needs_you", "note": "x"}))
        self.assertEqual((e["from_status"], e["to_status"]), ("planned", "needs_you"))
        m = parse_event(raw_event("e1", "made", 5, {"status": "planned", "title": "t"}))
        self.assertEqual((m["from_status"], m["to_status"]), (None, "planned"))
        c = parse_event(raw_event("e6", "commented", 11, {"text": "see /Users/alice/x"}))
        self.assertEqual(c["text"], "see ~/x")  # comment text is kept, masked

    def test_parse_message_drops_text_and_resolves_sender(self):
        raw = raw_message("m1", "orca_session_id:chat-a", "run:run_1", "2026-12-17T08:00:00Z", None)
        m = parse_message(raw, {"chat-a": "Nexus"}, {"Nexus"})
        self.assertEqual(m["from_bot"], "Nexus")
        self.assertIsNone(m["to_bot"])  # run mailbox cannot be named
        self.assertIsNone(m["delivered_at"])
        self.assertNotIn("SECRET", json.dumps(m))
        self.assertNotIn("m1", json.dumps(m))  # message id kept only as a hash

    def test_parse_message_sender_from_payload_or_unknown(self):
        raw = raw_message("m2", "structworker_1", "orca_session_id:zzz", "2026-12-17T08:00:00Z",
                          "2026-12-17T08:00:01Z", payload=json.dumps({"botAnswer": {"from": "Builder"}}))
        self.assertEqual(parse_message(raw, {}, {"Builder"})["from_bot"], "Builder")
        raw = raw_message("m3", "term_1", "term_2", "2026-12-17T08:00:00Z", None)
        self.assertIsNone(parse_message(raw, {}, {"Builder"})["from_bot"])

    def test_iso_to_ms(self):
        self.assertEqual(iso_to_ms("2026-12-16T16:00:00Z"), ms(2026, 12, 17, 0, 0))
        self.assertIsNone(iso_to_ms(None))
        self.assertIsNone(iso_to_ms("garbage"))


class RunSyncTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "t.sqlite3")
        t = ms(2026, 12, 10, 9)
        self.items = {
            "Builder": [raw_item(1, "Builder", "A", "waiting", t, last_event="e2")],
            "Nexus": [raw_item(2, "Nexus", "B", "done", t, closed=t + 1000, last_event="e4")],
        }
        self.events = {
            1: [raw_event("e1", "made", t, {"status": "planned"}),
                raw_event("e2", "status", t + 10, {"from": "planned", "to": "waiting"})],
            2: [raw_event("e3", "made", t, {"status": "planned"}),
                raw_event("e4", "status", t + 1000, {"from": "planned", "to": "done"})],
        }
        self.msgs = [raw_message("m1", "orca_session_id:c1", "run:r", "2026-12-17T08:00:00Z", None)]
        self.log = lambda *_: None

    def tearDown(self):
        self.tmp.cleanup()

    def load(self):
        conn = store.connect(self.db)
        try:
            return store.load_all(conn)
        finally:
            conn.close()

    def test_first_sync_stores_items_events_messages_without_message_text(self):
        cli = FakeCli(self.items, self.events, self.msgs, chats={"Nexus": [{"id": "c1"}]})
        ok, err = sync.run_sync(self.db, cli=cli, log=self.log)
        self.assertTrue(ok, err)
        data = self.load()
        self.assertEqual(len(data["bots"]), 10)
        self.assertEqual([i["number"] for i in data["items"]], [1, 2])
        self.assertEqual(len(data["events"][1]), 2)
        self.assertEqual(data["messages"][0]["from_bot"], "Nexus")
        raw = b""
        for path in (self.db, self.db + "-wal"):
            if os.path.exists(path):
                with open(path, "rb") as f:
                    raw += f.read()
        self.assertNotIn(b"SECRET", raw)

    def test_second_sync_is_incremental_and_never_deletes(self):
        sync.run_sync(self.db, cli=FakeCli(self.items, self.events, self.msgs), log=self.log)
        # Item 1 gets a new event; item 2 vanishes from Orca; message m1 pruned.
        t = self.events[1][-1]["at"]
        self.events[1].append(raw_event("e9", "status", t + 99, {"from": "waiting", "to": "needs_you"}))
        items = {"Builder": [raw_item(1, "Builder", "A", "needs_you", t, last_event="e9")]}
        cli = FakeCli(items, self.events, [])
        ok, _ = sync.run_sync(self.db, cli=cli, log=self.log)
        self.assertTrue(ok)
        self.assertEqual(cli.event_calls, [(1, "e2")])  # only the changed item, after its cursor
        data = self.load()
        self.assertEqual([i["number"] for i in data["items"]], [1, 2])
        self.assertEqual([e["event_id"] for e in data["events"][1]], ["e1", "e2", "e9"])
        self.assertEqual(len(data["messages"]), 1)

    def test_failed_sync_is_recorded_and_keeps_previous_data(self):
        sync.run_sync(self.db, cli=FakeCli(self.items, self.events, self.msgs), log=self.log)
        ok, err = sync.run_sync(self.db, cli=FakeCli(self.items, self.events, self.msgs, fail={"bots"}), log=self.log)
        self.assertFalse(ok)
        self.assertIn("bot list", err)
        data = self.load()
        self.assertEqual(len(data["items"]), 2)
        self.assertEqual(data["syncs"][0]["ok"], 0)
        self.assertEqual(data["syncs"][1]["ok"], 1)


if __name__ == "__main__":
    unittest.main()
