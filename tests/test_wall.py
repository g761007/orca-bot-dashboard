import json
import os
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer

from dashboard import metrics, server, store, sync
from dashboard.metrics import DAY_MS
from dashboard.projects import ProjectMap
from dashboard.wall import build_wall, waiting_note
from tests.fixtures import FakeCli, ms, raw_event, raw_item, use_zone

NOW = ms(2026, 12, 17, 12)
HOUR = 3600000
MINUTE = 60000
PM = ProjectMap({"Alpha": [], "Beta": [], "Gamma": []})


def item(number, status, title="Alpha：t", bot="Nova", closed=None, complete=1, synced=1):
    return {"number": number, "bot": bot, "title": title, "status": status, "created_at": 1, "updated_at": 1,
            "last_activity_at": 1, "closed_at": closed, "pr_refs": [], "events_complete": complete,
            "content_synced": synced}


def ev(at, to, frm="planned", note=None, kind="status"):
    return {"kind": kind, "at": at, "from_status": frm, "to_status": to, "note": note}


def build(items, events=None, **kw):
    """Items without explicit events entered their status one hour ago."""
    evs = {i["number"]: [ev(NOW - HOUR, i["status"])] for i in items}
    evs.update(events or {})
    return build_wall({"items": items, "events": evs}, NOW, PM, **kw)


def lane(w, name):
    return next(l for l in w["lanes"] if l["name"] == name)


def numbers(cell):
    return [i["number"] for i in cell["items"]]


class BotNameTest(unittest.TestCase):
    def test_an_empty_bot_name_is_no_bot(self):
        for nobody in (None, ""):
            w = build([item(1, "waiting", bot=nobody), item(2, "waiting")])
            self.assertEqual({i["number"]: i["bot"] for i in lane(w, "Alpha")["cells"]["waiting"]["items"]}, {1: None, 2: "Nova"})
            w = build([item(1, "waiting", bot=nobody), item(2, "waiting")], bot="Nova")  # it belongs to no bot in the filter
            self.assertEqual(numbers(lane(w, "Alpha")["cells"]["waiting"]), [2])


class WaitingNoteTest(unittest.TestCase):
    def test_latest_change_to_waiting_wins(self):
        evs = [ev(1, "waiting", note="old"), ev(2, "in_progress", "waiting", "not a waiting note"),
               ev(3, "waiting", "in_progress", "new")]
        self.assertEqual(waiting_note(item(1, "waiting"), evs), "new")

    def test_update_while_already_waiting_is_newer(self):
        evs = [ev(1, "waiting", note="first reason"), ev(2, "waiting", "waiting", "second reason")]
        self.assertEqual(waiting_note(item(1, "waiting"), evs), "second reason")

    def test_no_note_is_not_replaced_by_an_older_one(self):
        evs = [ev(1, "waiting", note="old"), ev(2, "in_progress", "waiting"), ev(3, "waiting", "in_progress")]
        self.assertEqual(waiting_note(item(1, "waiting"), evs), "")
        self.assertEqual(waiting_note(item(1, "waiting"), [ev(1, "waiting", None, kind="made")]), "")

    def test_unknown_when_history_is_not_here(self):
        evs = [ev(1, "waiting", note="x")]
        self.assertIsNone(waiting_note(item(1, "waiting", complete=0), evs))
        self.assertIsNone(waiting_note(item(1, "waiting", synced=0), evs))
        self.assertIsNone(waiting_note(item(1, "waiting"), []))


class TimeBoundaryTest(unittest.TestCase):
    def test_waiting_more_than_24_hours(self):
        def overdue(age):
            w = build([item(1, "waiting")], {1: [ev(NOW - age, "waiting")]})
            return lane(w, "Alpha")["cells"]["waiting"]["items"][0]["overdue"]
        self.assertFalse(overdue(DAY_MS - MINUTE))
        self.assertFalse(overdue(DAY_MS))
        self.assertTrue(overdue(DAY_MS + 1))

    def test_updating_the_note_does_not_restart_the_24_hours(self):
        w = build([item(1, "waiting")], {1: [ev(NOW - 2 * DAY_MS, "waiting", note="a"),
                                             ev(NOW - MINUTE, "waiting", "waiting", "b")]})
        row = lane(w, "Alpha")["cells"]["waiting"]["items"][0]
        self.assertEqual((row["since"], row["overdue"], row["note"]), (NOW - 2 * DAY_MS, True, "b"))

    def test_unknown_waiting_time_is_not_overdue(self):
        row = lane(build([item(1, "waiting", complete=0)]), "Alpha")["cells"]["waiting"]["items"][0]
        self.assertEqual((row["since"], row["overdue"]), (None, False))

    def test_closed_ranges_count_days_not_hours(self):
        use_zone(self, "America/New_York")
        for now, border in ((ms(2025, 3, 12), ms(2025, 3, 5, 1)),     # clocks went forward: 167 hours
                            (ms(2025, 11, 6, 1), ms(2025, 10, 30))):  # clocks went back: 169 hours
            items = [item(1, "done", closed=border), item(2, "done", closed=border - 1)]
            w = build_wall({"items": items, "events": {}}, now, PM)
            self.assertEqual(numbers(w["idle"][0]["closed"]), [1])

    def test_closed_ranges(self):
        use_zone(self, "Asia/Taipei")
        items = [
            item(1, "done", closed=NOW - 7 * DAY_MS + MINUTE), item(2, "done", closed=NOW - 7 * DAY_MS),
            item(3, "done", closed=NOW - 7 * DAY_MS - MINUTE), item(4, "canceled", closed=NOW - 30 * DAY_MS + MINUTE),
            item(5, "done", closed=NOW - 30 * DAY_MS), item(6, "done", closed=NOW - 30 * DAY_MS - MINUTE),
            item(7, "done", closed=None), item(8, "planned"),
        ]
        events = {7: []}  # closed at an unknown time: only "all" may claim it
        for closed, want in (("7", [1, 2]), ("30", [1, 2, 3, 4, 5]), ("all", [1, 2, 3, 4, 5, 6, 7])):
            w = build(items, events, closed=closed)
            self.assertEqual(numbers(lane(w, "Alpha")["cells"]["closed"]), want, closed)  # newest first
            self.assertEqual(w["totals"]["closed"], len(want), closed)
        self.assertEqual(lane(w, "Alpha")["cells"]["closed"]["items"][3]["status"], "canceled")


class CountTest(unittest.TestCase):
    def test_item_of_two_projects_is_in_both_lanes_but_counted_once(self):
        w = build([item(1, "waiting", "Alpha 和 Beta：共用"), item(2, "waiting", "Alpha：自己的"),
                   item(3, "done", "Alpha 和 Beta：做完", closed=NOW - HOUR)])
        self.assertEqual(numbers(lane(w, "Alpha")["cells"]["waiting"]), [1, 2])
        self.assertEqual(numbers(lane(w, "Beta")["cells"]["waiting"]), [1])
        self.assertEqual((w["totals"]["waiting"], w["totals"]["closed"]), (2, 1))
        row = lane(w, "Beta")["cells"]["waiting"]["items"][0]
        self.assertEqual((row["title"], row["also"]), ("共用", ["Alpha"]))

    def test_counts_are_complete_when_a_cell_shows_only_some(self):
        # The collapsed lane shows "count"; the open one shows items minus "more".
        items = [item(n, "waiting") for n in range(1, 8)] + [item(n, "in_progress") for n in range(8, 11)] + \
                [item(11, "planned", "Beta：x")]
        cells = lane(build(items), "Alpha")["cells"]
        self.assertEqual({c: (v["count"], v["more"], len(v["items"])) for c, v in cells.items()},
                         {"needs_you": (0, 0, 0), "in_progress": (3, 0, 3), "waiting": (7, 3, 7),
                          "planned": (0, 0, 0), "closed": (0, 0, 0)})
        self.assertEqual(lane(build(items), "Alpha")["open"], 10)

    def test_closed_shows_fewer_beside_a_single_row_of_open_items(self):
        closed = [item(n, "done", closed=NOW - n * HOUR) for n in range(1, 7)]
        def more(*open_items):
            cell = lane(build(closed + list(open_items)), "Alpha")["cells"]["closed"]
            return cell["count"], cell["more"]
        self.assertEqual(more(item(11, "waiting"), item(12, "waiting"), item(13, "planned")), (6, 4))
        self.assertEqual(more(item(11, "waiting"), item(12, "waiting"), item(13, "waiting")), (6, 2))
        self.assertEqual(more(item(11, "planned"), item(12, "planned")), (6, 2))

    def test_unknown_status_is_reported_not_dropped_silently(self):
        w = build([item(1, "paused"), item(2, "planned")])
        self.assertEqual((w["unknown_open"], w["lanes"][0]["open"]), (1, 1))


class LaneTest(unittest.TestCase):
    def test_lane_order(self):
        items = [item(n, "planned", "Gamma：x") for n in (1, 2, 3)] + [
            item(4, "waiting", "Beta：x"), item(5, "needs_you", "Alpha：x"), item(6, "needs_you", "沒有專案"),
            item(7, "needs_you", "沒有專案")]
        w = build(items, {4: [ev(NOW - 2 * DAY_MS, "waiting")]})
        # needs_you first, then overdue waiting, then size; 未分類 always last.
        self.assertEqual([l["name"] for l in w["lanes"]], ["Alpha", "Beta", "Gamma", "未分類"])

    def test_longest_in_status_first_and_unknown_last(self):
        items = [item(1, "in_progress"), item(2, "in_progress", complete=0), item(3, "in_progress")]
        w = build(items, {1: [ev(NOW - HOUR, "in_progress")], 3: [ev(NOW - 5 * HOUR, "in_progress")]})
        self.assertEqual(numbers(lane(w, "Alpha")["cells"]["in_progress"]), [3, 1, 2])

    def test_projects_without_open_items_are_idle(self):
        w = build([item(1, "planned"), item(2, "done", "Beta：x", closed=NOW - HOUR),
                   item(3, "done", "Gamma：x", closed=NOW - 20 * DAY_MS)])
        self.assertEqual([l["name"] for l in w["lanes"]], ["Alpha"])
        self.assertEqual([(p["name"], p["closed"]["count"], p["last_closed_at"]) for p in w["idle"]],
                         [("Beta", 1, NOW - HOUR), ("Gamma", 0, NOW - 20 * DAY_MS)])

    def test_projects_that_only_finished_something_can_have_a_lane(self):
        items = [item(1, "done", "Alpha：x", closed=NOW - 9 * DAY_MS), item(2, "done", "Beta：x", closed=NOW - 2 * DAY_MS),
                 item(3, "canceled", "Gamma：x", closed=NOW - DAY_MS), item(4, "done", "沒有專案", closed=NOW)]
        plain, recent = build(items), build(items, recent=True)
        self.assertEqual((plain["lanes"], [p["name"] for p in plain["idle"]]), ([], ["Gamma", "Beta", "Alpha", "未分類"]))
        # the latest result first; Alpha finished nothing in these days
        self.assertEqual([(l["name"], l["open"], numbers(l["cells"]["closed"])) for l in recent["lanes"]],
                         [("Gamma", 0, [3]), ("Beta", 0, [2]), ("未分類", 0, [4])])
        self.assertEqual(([p["name"] for p in recent["idle"]], recent["totals"]), (["Alpha"], plain["totals"]))
        recent = build(items + [item(5, "planned", "Alpha：x")], recent=True)
        self.assertEqual([l["name"] for l in recent["lanes"]], ["Alpha", "Gamma", "Beta", "未分類"])  # open ones first

    def test_bot_filter_applies_to_lanes_and_totals(self):
        items = [item(1, "waiting", bot="Nova"), item(2, "waiting", bot="Atlas"), item(3, "planned", "Beta：x", bot="Atlas"),
                 item(4, "done", "Beta：y", bot="Nova", closed=NOW - HOUR)]
        w = build(items, bot="Nova")
        self.assertEqual((w["totals"]["waiting"], w["totals"]["planned"]), (1, 0))
        self.assertEqual([l["name"] for l in w["lanes"]], ["Alpha"])
        self.assertEqual([p["name"] for p in w["idle"]], ["Beta"])


class WallApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db = os.path.join(cls.tmp.name, "t.sqlite3")
        cls.ini = os.path.join(cls.tmp.name, "projects.ini")
        t = sync.now_ms() - 2 * HOUR
        items = {"Builder": [raw_item(1, "Builder", "Alpha：等一下", "waiting", t, last_event="e3"),
                             raw_item(2, "Builder", "Alpha：下一件", "planned", t, last_event="e1",
                                      links=[{"kind": "pr", "ref": "acme/widget#3"}])]}
        events = {1: [raw_event("e1", "made", t, {"status": "planned"}),
                      raw_event("e2", "commented", t + 1, {"text": "PRIVATE-COMMENT"}),
                      raw_event("e3", "status", t + 2, {"from": "planned", "to": "waiting",
                                                       "note": "等 /Users/alice/x 的結果 <b>"})],
                  2: [raw_event("e1", "made", t, {"status": "planned"})]}
        sync.run_sync(cls.db, cli=FakeCli(items, events, []), log=lambda *_: None)
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0),
                                        server.make_handler(cls.db, lambda *_: None, projects_path=cls.ini))
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:%d" % cls.httpd.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.tmp.cleanup()

    def setUp(self):
        self.write("[專案]\nAlpha =\n")

    def write(self, text):
        with open(self.ini, "w", encoding="utf-8") as f:
            f.write(text)

    def get(self, path):
        return urllib.request.urlopen(self.base + path, timeout=5).read()

    def test_note_is_masked_plain_data_and_comments_stay_out(self):
        raw = self.get("/api/wall").decode()
        row = json.loads(raw)["lanes"][0]["cells"]["waiting"]["items"][0]
        self.assertEqual(row["note"], "等 ~/x 的結果 <b>")  # data; the page escapes it
        self.assertNotIn("PRIVATE-COMMENT", raw)
        view = self.get("/api/view").decode()  # shows the same reason under 等待最久
        self.assertEqual(json.loads(view)["priority"]["waiting"][0]["note"], row["note"])
        self.assertNotIn("PRIVATE-COMMENT", view)

    def test_the_charts_follow_the_bot_filter(self):
        for bot, waiting in (("", 1), ("Builder", 1), ("Nova", 0)):
            week = json.loads(self.get("/api/wall?bot=" + bot))["week"]
            self.assertEqual(sum(n or 0 for n in week["entered"]["waiting"]), waiting, bot)

    def test_board_url_serves_the_page(self):
        self.assertEqual(self.get("/board"), self.get("/"))
        self.assertEqual(self.get("/wall?closed=30"), self.get("/"))  # its address before leads there

    def test_bad_query_falls_back_to_7_days(self):
        self.assertEqual(json.loads(self.get("/api/wall?closed=999"))["closed"], "7")
        self.assertEqual(json.loads(self.get("/api/wall?closed=all"))["closed"], "all")

    def test_editing_the_file_reclassifies_stored_items_without_restart(self):
        self.assertEqual(json.loads(self.get("/api/view"))["items"][0]["projects"], ["Alpha"])
        self.write("[專案]\nBeta = Alpha\n")
        self.assertEqual(json.loads(self.get("/api/view"))["items"][0]["projects"], ["Beta"])
        self.assertEqual(json.loads(self.get("/api/wall"))["lanes"][0]["name"], "Beta")

    def test_broken_file_is_reported_and_shows_no_lanes(self):
        self.write("[專案]\nAlpha\n")
        w, v = json.loads(self.get("/api/wall")), json.loads(self.get("/api/view"))
        self.assertEqual(w["project_error"], {"code": "ini_syntax", "line": 2, "text": "Alpha"})
        self.assertNotIn("lanes", w)
        self.assertEqual(v["project_error"], w["project_error"])
        self.assertEqual(v["counts"]["waiting"], 1)  # the rest of the overview still works
        self.assertFalse(v["project_file_missing"])

    def test_without_a_file_nothing_is_reported_as_broken(self):
        self.assertFalse(json.loads(self.get("/api/view"))["project_file_missing"])
        os.remove(self.ini)
        v, w = json.loads(self.get("/api/view")), json.loads(self.get("/api/wall"))
        self.assertEqual((v["project_error"], v["project_file_missing"]), (None, True))
        self.assertEqual(v["zone"], metrics.local_zone())
        self.assertEqual({i["number"]: i["projects"] for i in v["items"]}, {1: ["未分類"], 2: ["widget"]})
        self.assertEqual([l["name"] for l in w["lanes"]], ["widget", "未分類"])
        b = json.loads(self.get("/api/board?name=widget"))
        self.assertEqual((b["found"], b["columns"]["planned"]["count"]), (True, 1))


if __name__ == "__main__":
    unittest.main()
