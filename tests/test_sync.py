import json
import math
import os
import tempfile
import unittest
from unittest import mock

from dashboard import metrics, store, sync
from dashboard.orca_cli import OrcaError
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


class IncompleteEventsTest(unittest.TestCase):
    """The history of an item counts as complete only when the event Orca names as the last one is here."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, "t.sqlite3")
        self.t = ms(2026, 12, 10, 9)
        self.now = self.t + 60000
        clock = mock.patch.object(sync, "now_ms", lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.made = raw_event("e1", "made", self.t, {"status": "planned"})
        self.moved = raw_event("e2", "status", self.t + 10, {"from": "planned", "to": "waiting", "note": "why"})
        self.other = {2: [raw_event("e8", "made", self.t, {"status": "planned"})]}

    def round(self, events, last="e2", links=None, activity=None):
        """One sync in which Orca answers `events` for item 1 (an exception is raised). Returns the calls for it."""
        items = {"Builder": [raw_item(1, "Builder", "A", "waiting", self.t, last_event=last, links=links,
                                      updated=activity),
                             raw_item(2, "Builder", "B", "planned", self.t, last_event="e8")]}

        class Cli(FakeCli):
            def events(self, number, after=None):
                if isinstance(self.events_by_item[number], Exception):
                    self.event_calls.append((number, after))
                    raise self.events_by_item[number]
                return super().events(number, after)

        cli = Cli(items, {**self.other, 1: events}, [raw_message("m1", "x", "y", "2026-12-10T01:00:00Z", None)])
        self.result = sync.run_sync(self.db, cli=cli, log=lambda *_: None)
        return [after for number, after in cli.event_calls if number == 1]

    def data(self):
        conn = store.connect(self.db)
        try:
            return store.load_all(conn)
        finally:
            conn.close()

    def item(self, number=1):
        return next(i for i in self.data()["items"] if i["number"] == number)

    def test_an_empty_answer_is_not_a_complete_history(self):
        self.round([])
        self.assertEqual((self.item()["events_complete"], self.item(2)["events_complete"]), (0, 1))
        self.assertEqual(self.round([self.made, self.moved]), [None])  # soon tried again, from the start
        self.assertEqual(self.item()["events_complete"], 1)
        self.assertEqual(self.round([self.made, self.moved]), [])      # and then left alone

    def test_an_answer_that_stops_early_is_not_complete_either(self):
        self.round([self.made])
        self.assertEqual(self.item()["events_complete"], 0)
        self.assertEqual([e["event_id"] for e in self.data()["events"][1]], ["e1"])

    def test_a_known_item_whose_new_events_cannot_be_read(self):
        self.round([self.made], last="e1")
        self.assertEqual(self.item()["events_complete"], 1)
        self.round(OrcaError("orca_failed", command="bot item show", exit=1))
        self.assertEqual(self.result, (False, "orca bot item show failed (exit 1)"))  # for the terminal
        self.assertEqual(json.loads(self.data()["syncs"][0]["error"]),                # for the pages
                         [{"command": "bot item show", "exit": 1, "code": "orca_failed"}])
        self.assertEqual(self.item()["events_complete"], 0)  # its latest change is missing, so nothing is claimed
        self.assertEqual([e["event_id"] for e in self.data()["events"][1]], ["e1"])
        self.round([self.made, self.moved])
        self.assertEqual((self.result, self.item()["events_complete"]), ((True, None), 1))

    def test_it_is_tried_often_at_first_and_then_only_now_and_then(self):
        tries = []
        for n in range(48):  # every 15 minutes for 12 hours
            tries.append(bool(self.round([])))
            self.now += 15 * 60000
        self.assertEqual(tries[:8], [True] * 8)            # two hours: a short trouble is over by then
        self.assertEqual(sum(tries[8:]), 5)                # afterwards every eighth round
        self.assertEqual(self.item()["events_complete"], 0)
        self.assertTrue(self.round([], last="e3", activity=self.now))  # something new happened: at once

    def test_one_unreadable_item_does_not_stop_the_others(self):
        for answer in ([{"kind": "made"}], [None], TypeError("a new format")):
            with self.subTest(answer=answer):
                self.round(answer)
                data = self.data()
                self.assertEqual((len(data["events"].get(2, [])), len(data["messages"])), (1, 1))
                self.assertEqual(self.item()["events_complete"], 0)
                self.assertFalse(self.result[0])
                problem = json.loads(data["syncs"][0]["error"])[0]
                self.assertEqual((problem["code"], problem["number"]), ("item_unreadable", 1))

    def test_an_event_that_arrives_while_reading_is_no_reason_to_try_again(self):
        # Orca named e1 as the last one, then e2 was added before the events were read.
        self.round([self.made, self.moved], last="e1")
        self.assertEqual(self.item()["events_complete"], 1)
        self.round([self.made, self.moved], last="e2")
        self.assertEqual(self.item()["events_complete"], 1)
        self.assertEqual(self.round([self.made, self.moved], last="e2"), [])

    def test_a_known_part_of_the_history_stays_known_in_the_charts(self):
        self.round([self.made], last="e1")
        self.round(OrcaError("orca_timeout", command="x"))
        items = [i for i in self.data()["items"] if i["number"] == 1]
        self.assertEqual(metrics.missing_history(items, self.data()["events"]), [(self.t, math.inf)])
        self.round([self.made, self.moved])
        self.now += 9 * 3600000
        self.round(OrcaError("orca_timeout", command="x"), last="e3")
        items = [i for i in self.data()["items"] if i["number"] == 1]
        self.assertEqual(metrics.missing_history(items, self.data()["events"]), [(self.t + 10, math.inf)])

    def test_an_empty_link_list_keeps_the_pull_requests(self):
        pr, page = {"kind": "pr", "ref": "acme/app#5"}, {"kind": "url", "ref": "https://example.com/x"}
        self.round([self.made, self.moved], links=[pr])
        self.round([self.made, self.moved], links=[])
        self.assertEqual(self.item()["pr_refs"], ["acme/app#5"])
        conn = store.connect(self.db)
        self.assertEqual(len(store.load_item_content(conn, 1)["links"]), 1)
        conn.close()
        self.round([self.made, self.moved], links=[page])  # taken off in Orca: other links are still there
        self.assertEqual(self.item()["pr_refs"], [])


if __name__ == "__main__":
    unittest.main()
