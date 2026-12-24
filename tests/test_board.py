import json
import os
import tempfile
import threading
import unittest
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer

from dashboard import server, sync
from dashboard.board import build_board
from dashboard.metrics import DAY_MS
from dashboard.projects import ProjectMap
from dashboard.wall import build_wall
from tests.fixtures import FakeCli, raw_event, raw_item, use_zone
from tests.test_wall import HOUR, MINUTE, NOW, ev, item

PM = ProjectMap({"Alpha": [], "Beta": [], "Gamma": []})


def comment(at, text, author="Nova"):
    return {"kind": "commented", "at": at, "author": author, "from_status": None, "to_status": None, "text": text}


def build(items, events=None, contents=None, project="Alpha", **kw):
    """Items without explicit events entered their status one hour ago."""
    evs = {i["number"]: [ev(NOW - HOUR, i["status"])] for i in items}
    evs.update(events or {})
    empty = {"description": "", "events": []}
    return build_board({"items": items, "events": evs}, NOW, PM, project,
                       lambda n: dict(empty, **(contents or {}).get(n, {})), **kw)


def cards(b, column):
    return {c["number"]: c for c in b["columns"][column]["items"]}


class ColumnTest(unittest.TestCase):
    def test_five_columns_in_order_also_when_empty(self):
        b = build([item(1, "done", closed=NOW - HOUR)])
        self.assertEqual({c: v["count"] for c, v in b["columns"].items()},
                         {"planned": 0, "in_progress": 0, "waiting": 0, "needs_you": 0, "closed": 1})
        self.assertEqual(list(b["columns"]), ["planned", "in_progress", "waiting", "needs_you", "closed"])

    def test_closed_range_and_how_many_are_folded(self):
        use_zone(self, "Asia/Taipei")
        items = [item(n, "done", closed=NOW - n * HOUR) for n in range(1, 8)] + [
            item(8, "canceled", closed=NOW - 7 * DAY_MS), item(9, "done", closed=NOW - 7 * DAY_MS - MINUTE),
            item(10, "done", closed=NOW - 31 * DAY_MS), item(11, "done", "Beta：x", closed=NOW - HOUR)]
        for closed, count in (("7", 8), ("30", 9), ("all", 10)):
            for open_items in ([], [item(20, "planned")]):  # idle on the wall, and a lane there
                cell = build(items + open_items, closed=closed)["columns"]["closed"]
                self.assertEqual((cell["count"], cell["more"]), (count, count - 5), closed)
                self.assertEqual([c["number"] for c in cell["items"]], list(range(1, count + 1)))  # newest first
        self.assertEqual(cell["items"][7]["status"], "canceled")
        few = build(items[:3])["columns"]["closed"]
        self.assertEqual((few["count"], few["more"]), (3, 0))

    def test_an_empty_bot_name_is_no_bot(self):
        for nobody in (None, ""):
            items = [item(1, "waiting", bot=nobody), item(2, "waiting"), item(3, "paused", bot=nobody)]
            b = build(items)
            self.assertEqual({n: c["bot"] for n, c in cards(b, "waiting").items()}, {1: None, 2: "Nova"})
            self.assertEqual((b["unknown_open"], build(items, bot="Nova")["unknown_open"]), (1, 0))

    def test_open_columns_are_never_folded(self):
        cell = build([item(n, "waiting") for n in range(1, 13)])["columns"]["waiting"]
        self.assertEqual((cell["count"], cell["more"]), (12, 0))

    def test_item_of_two_projects_is_on_both_boards(self):
        items = [item(1, "waiting", "Alpha 和 Beta：共用"), item(2, "waiting", "Alpha：自己的"),
                 item(3, "done", "Alpha 和 Beta：做完", closed=NOW - HOUR)]
        a, b = build(items), build(items, project="Beta")
        self.assertEqual((list(cards(a, "waiting")), list(cards(b, "waiting"))), ([1, 2], [1]))
        self.assertEqual((list(cards(a, "closed")), list(cards(b, "closed"))), ([3], [3]))
        self.assertEqual(cards(b, "waiting")[1]["title"], "共用")

    def test_bot_filter(self):
        items = [item(1, "planned", bot="Nova"), item(2, "planned", bot="Atlas"),
                 item(3, "done", bot="Atlas", closed=NOW - HOUR), item(4, "paused", bot="Atlas")]
        b = build(items, bot="Nova")
        self.assertEqual((list(cards(b, "planned")), b["columns"]["closed"]["count"], b["unknown_open"]), ([1], 0, 0))
        b = build(items, bot="Muse")  # nothing by this bot is an empty board, not a missing project
        self.assertEqual((b["found"], sum(c["count"] for c in b["columns"].values())), (True, 0))
        self.assertEqual(build(items)["unknown_open"], 1)

    def test_same_items_and_titles_as_the_wall(self):
        items = [item(1, "waiting", "Alpha：等（Draft PR，不合併）"), item(2, "waiting", "Alpha：等二"),
                 item(3, "in_progress", "Alpha：做（A-1，新 PR）"), item(4, "done", "Alpha：好（不合併）", closed=NOW)]
        events = {i["number"]: [ev(NOW - i["number"] * HOUR, i["status"])] for i in items}
        lane = build_wall({"items": items, "events": events}, NOW, PM)["lanes"][0]["cells"]
        b = build(items, events)
        for column, cell in b["columns"].items():
            self.assertEqual([(c["number"], c["title"], c["full_title"]) for c in cell["items"]],
                             [(c["number"], c["title"], c["full_title"]) for c in lane[column]["items"]])
        self.assertEqual([c["title"] for c in b["columns"]["waiting"]["items"]], ["等二", "等"])
        self.assertEqual(cards(b, "in_progress")[3]["title"], "做（A-1）")
        self.assertEqual(cards(b, "waiting")[1]["full_title"], "Alpha：等（Draft PR，不合併）")


class ProjectListTest(unittest.TestCase):
    def test_latest_activity_first_and_uncategorized_last(self):
        items = [item(1, "done", "Alpha：x"), item(2, "planned", "Beta：x"), item(3, "planned", "沒有專案")]
        events = {1: [ev(NOW - 3 * HOUR, "done")], 2: [ev(NOW - 2 * HOUR, "planned")], 3: [ev(NOW, "planned")]}
        self.assertEqual(build(items, events)["projects"], ["Beta", "Alpha", "Gamma", "未分類"])
        # A comment is activity too, and the filters do not change the order.
        events[1].append(comment(NOW - HOUR, "x"))
        self.assertEqual(build(items, events, bot="Nova")["projects"], ["Alpha", "Beta", "Gamma", "未分類"])

    def test_known_unknown_and_uncategorized(self):
        items = [item(1, "planned", "沒有專案")]
        self.assertEqual(list(cards(build(items, project="未分類"), "planned")), [1])
        self.assertTrue(build(items, project="Gamma")["found"])  # in projects.ini, no items yet
        for name in ("Delta", "", "alpha"):
            b = build(items, project=name)
            self.assertEqual((b["found"], "columns" in b), (False, False), name)
            self.assertIn("Alpha", b["projects"])


class CardTest(unittest.TestCase):
    def note(self, status, content, events=None):
        return cards(build([item(1, status)], {1: events} if events else None, {1: content}), status)[1]

    def test_in_progress_and_planned_use_the_newest_comment(self):
        for status in ("in_progress", "planned"):
            content = {"description": "說明第一句。第二句。", "events": [comment(1, "舊的。"), comment(2, "**新的**。後面。")]}
            self.assertEqual(self.note(status, content)["note"], "新的。")
            self.assertEqual(self.note(status, {"description": "說明第一句。第二句。"})["note"], "說明第一句。")
            self.assertEqual(self.note(status, {"description": None})["note"], "")

    def test_a_comment_without_words_falls_back_to_the_description(self):
        for text in (None, "[Image #1]\n（附圖 1 張，未保存）", "```\ncode\n```"):
            self.assertEqual(self.note("planned", {"description": "說明。", "events": [comment(1, text)]})["note"], "說明。")

    def test_waiting_uses_the_reason_and_not_a_comment(self):
        content = {"description": "說明。", "events": [comment(NOW, "留言。")]}
        self.assertEqual(self.note("waiting", content, [ev(NOW - HOUR, "waiting", note="等 A 的結果")])["note"], "等 A 的結果")
        self.assertEqual(self.note("waiting", content, [ev(NOW - HOUR, "waiting")])["note"], "")

    def test_needs_you_shows_the_question_asked_with_the_status_change(self):
        ask = "前言。\n\n1. 要用甲嗎？\n   - 要\n   - 不要\n\n2. 何時？\n   - 今天"
        content = {"description": "說明。", "events": [
            comment(5, "舊問題？\n   - 好"), ev(5, "needs_you"), ev(6, "in_progress", "needs_you"),
            comment(9, ask), ev(9, "needs_you", "in_progress"), comment(12, "後來的留言。")]}
        card = self.note("needs_you", content)
        self.assertEqual((card["note"], card["questions"]), ("要用甲嗎？", 2))

    def test_needs_you_without_a_question_does_not_borrow_an_older_one(self):
        content = {"description": "說明。", "events": [comment(5, "舊問題？\n   - 好"), ev(5, "needs_you"),
                                                     ev(6, "in_progress", "needs_you"), ev(9, "needs_you", "in_progress")]}
        self.assertIsNone(self.note("needs_you", content)["note"])
        self.assertIsNone(self.note("needs_you", {"description": "說明。"})["note"])

    def test_closed_cards_have_no_note(self):
        b = build([item(1, "done", closed=NOW)], contents={1: {"description": "說明。", "events": [comment(1, "留言。")]}})
        self.assertNotIn("note", cards(b, "closed")[1])

    def test_times_and_pull_requests(self):
        it = dict(item(1, "in_progress"), pr_refs=["acme/app#16", "javascript:alert(1)", "acme/x y#1"])
        card = cards(build([it], {1: [ev(NOW - 14 * HOUR, "in_progress"), comment(NOW - HOUR, "x")]}), "in_progress")[1]
        self.assertEqual((card["since"], card["updated_at"]), (NOW - 14 * HOUR, NOW - HOUR))
        self.assertEqual(card["prs"], [{"ref": "acme/app#16", "url": "https://github.com/acme/app/pull/16"}])


class BoardApiTest(unittest.TestCase):
    NAMES = ("紙飛機 小隊", "a/b#c?d%e&f+g", "50% 折扣", "C++ 工具")

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db = os.path.join(cls.tmp.name, "t.sqlite3")
        cls.ini = os.path.join(cls.tmp.name, "projects.ini")
        t = sync.now_ms() - 2 * HOUR
        items = [raw_item(n, "Builder", "%s：第 %d 件" % (name, n), "in_progress", t, last_event="e3",
                          description="SECRET-DESCRIPTION") for n, name in enumerate(cls.NAMES, 1)]
        events = {n: [raw_event("e1", "made", t, {"status": "planned"}),
                      raw_event("e2", "status", t + 1, {"from": "planned", "to": "in_progress"}),
                      raw_event("e3", "commented", t + 2, {
                          "text": "改 /Users/alice/x 的 <b>字</b>，**快好了**。SECRET-REST"})]
                  for n in range(1, len(cls.NAMES) + 1)}
        sync.run_sync(cls.db, cli=FakeCli({"Builder": items}, events, []), log=lambda *_: None)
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
        self.write("[專案]\n" + "".join("%s =\n" % n for n in self.NAMES))

    def write(self, text):
        with open(self.ini, "w", encoding="utf-8") as f:
            f.write(text)

    def get(self, path, **query):
        # urlencode quotes the way URLSearchParams does in the page (space as "+").
        path += "?" + urllib.parse.urlencode(query) if query else ""
        return urllib.request.urlopen(self.base + path, timeout=5).read().decode()

    def test_any_project_name_works_in_the_address(self):
        for n, name in enumerate(self.NAMES, 1):
            b = json.loads(self.get("/api/board", name=name))
            self.assertEqual((b["project"], b["found"]), (name, True))
            self.assertEqual([c["title"] for c in b["columns"]["in_progress"]["items"]], ["第 %d 件" % n])
            self.assertEqual(self.get("/project", name=name), self.get("/"))  # reload and bookmarks

    def test_only_one_masked_sentence_leaves_the_server(self):
        raw = self.get("/api/board", name=self.NAMES[0])
        card = json.loads(raw)["columns"]["in_progress"]["items"][0]
        self.assertEqual(card["note"], "改 ~/x 的 <b>字</b>，快好了。")  # data; the page escapes it
        self.assertNotIn("SECRET", raw)

    def test_unknown_project_is_told_apart_from_an_old_server(self):
        b = json.loads(self.get("/api/board", name="沒有這個"))  # 200; an old server answers 404
        self.assertEqual((b["found"], b["project"]), (False, "沒有這個"))
        self.assertFalse(json.loads(self.get("/api/board"))["found"])

    def test_bad_filter_falls_back_to_7_days(self):
        self.assertEqual(json.loads(self.get("/api/board", name="未分類", closed="999"))["closed"], "7")

    def test_broken_projects_file(self):
        self.write("[專案]\nAlpha\n")
        b = json.loads(self.get("/api/board", name="Alpha"))
        self.assertEqual(b["project_error"], {"code": "ini_syntax", "line": 2, "text": "Alpha"})
        self.assertNotIn("columns", b)


if __name__ == "__main__":
    unittest.main()
