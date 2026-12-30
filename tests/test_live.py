"""What the project board knows between two full syncs, and that nothing else gets out."""
import json
import os
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

from dashboard import live, server, store, sync
from dashboard.orca_cli import OrcaError
from dashboard.projects import ProjectMap
from tests.fixtures import FakeCli, dispatch_link, ms, raw_ask, raw_event, raw_item, raw_worker, raw_workspace

T = ms(2026, 12, 17, 9)
PM = ProjectMap({"Alpha": []})
SECRET = "SECRET-CHAT"


class QuestionCountTest(unittest.TestCase):
    answer = staticmethod(lambda ask, eid="e9": raw_event(eid, "commented", T, {"answers": ask, "text": "a"}, "owner"))

    def test_questions_not_items_are_counted(self):
        self.assertEqual(live.open_questions([raw_ask("e1", T, 3)]), 3)
        self.assertEqual(live.open_questions([raw_event("e1", "commented", T, {"text": "Please look"})]), 0)
        self.assertEqual(live.open_questions([]), 0)

    def test_an_answer_ends_only_its_own_questions(self):
        self.assertEqual(live.open_questions([raw_ask("e1", T, 3), self.answer("e1")]), 0)
        self.assertEqual(live.open_questions([raw_ask("e1", T, 3), self.answer("e1"), raw_ask("e10", T, 2)]), 2)
        self.assertEqual(live.open_questions([raw_ask("e1", T, 3), raw_ask("e2", T, 1), self.answer("e1")]), 1)

    def test_new_questions_replace_the_ones_before(self):
        self.assertEqual(live.open_questions([raw_ask("e1", T, 3), raw_ask("e2", T, 1)]), 1)

    def test_an_item_that_went_on_and_came_back_does_not_bring_old_questions(self):
        went, came = [raw_event(e, "status", T, {"from": a, "to": b}) for e, a, b in (("e3", "needs_you", "in_progress"), ("e4", "in_progress", "needs_you"))]
        noted = raw_event("e2", "status", T, {"from": "needs_you", "to": "needs_you"})
        self.assertEqual(live.open_questions([raw_ask("e1", T, 3), came, noted]), 3)
        self.assertEqual(live.open_questions([raw_ask("e1", T, 3), noted, went, came]), 0)
        self.assertEqual(live.open_questions([raw_ask("e1", T, 3), went, raw_ask("e5", T, 1), came]), 1)

    def test_questions_of_another_shape_are_not_known(self):
        for odd in ("three", {"a": 1}, 3, None):
            ask = raw_event("e1", "commented", T, {"ask": {"questions": odd}})
            self.assertIsNone(live.open_questions([ask]))
            self.assertEqual(live.open_questions([ask, self.answer("e1")]), 0)


class StepTest(unittest.TestCase):
    def steps(self, tool, state="working", activity="working", session="s1"):
        _, _, sessions = live.read_workspaces([raw_workspace("Nova", "working", [("s1", state, tool)])])
        return live.item_steps({7: ["ctx1"]}, [raw_worker("ctx1", session, activity)], sessions)

    def test_only_known_kinds(self):
        for tool, kind in (("Bash", "run"), ("Read", "read"), ("Edit", "edit"), ("WebFetch", "web"), (None, "work"), (SECRET, "work")):
            self.assertEqual(self.steps(tool), {7: kind})

    def test_a_worker_without_a_known_session_just_works(self):
        self.assertEqual(self.steps("Bash", session="other"), {7: "work"})

    def test_no_step_when_the_worker_rests_or_is_gone(self):
        self.assertEqual(self.steps("Bash", activity="done"), {})
        self.assertEqual(live.item_steps({7: ["ctx2"]}, [raw_worker("ctx1", "s1")], {"s1": "run"}), {})
        self.assertEqual(live.item_steps({7: ["ctx1"]}, [{"dispatchId": "ctx1"}], {}), {})  # another shape

    def test_only_items_in_progress_with_a_running_worker(self):
        raw = [raw_item(1, "Nova", "a", "in_progress", T, links=[dispatch_link("c1"), dispatch_link("c2", "completed")]),
               raw_item(2, "Nova", "b", "waiting", T, links=[dispatch_link("c3")]), raw_item(3, "Nova", "c", "in_progress", T)]
        self.assertEqual(live.running_dispatches(raw), {1: ["c1"]})


class LiveCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir, self.db = tmp.name, os.path.join(tmp.name, "t.sqlite3")
        self.items = {"Nova": [raw_item(1, "Nova", "Alpha：封面", "in_progress", T, last_event="e2", links=[dispatch_link("ctx1")])],
                      "Atlas": [raw_item(2, "Atlas", "Alpha：排序", "waiting", T, last_event="e2")]}
        self.events = {n: [raw_event("e1", "made", T, {"status": "planned"}),
                           raw_event("e2", "status", T + 1, {"from": "planned", "to": to})] for n, to in ((1, "in_progress"), (2, "waiting"))}
        self.cli = FakeCli(self.items, self.events, [])
        self.cli.workspace_rows = [raw_workspace("Nova", "working", [("s1", "working", "Bash")]), raw_workspace("Muse")]
        self.cli.worker_rows = [raw_worker("ctx1", "s1")]
        self.sign, self.time, self.logged = ["a"], sync.now_ms(), []
        self.live = live.Live(self.db, self.cli, self.logged.append, lambda: self.sign[0], lambda: self.time)

    def sync(self):
        self.assertEqual(sync.run_sync(self.db, cli=self.cli, log=self.logged.append), (True, None))

    def look(self, later=10000):
        self.time += later
        self.live.look()
        return self.state()

    def state(self):
        conn = store.connect_readonly(self.db)
        try:
            return self.live.state(conn)
        finally:
            conn.close()

    def data(self):
        conn = store.connect_readonly(self.db)
        try:
            return store.load_all(conn)
        finally:
            conn.close()

    def move(self, number, to, event, at=T + 5, ask=0):
        bot = next(b for b, rows in self.items.items() if rows[0]["number"] == number)
        raw = self.items[bot][0]
        if ask:
            self.events[number].append(raw_ask(event + "a", at, ask))
        self.events[number].append(raw_event(event, "status", at, {"from": raw["status"], "to": to}))
        raw.update(status=to, lastEventId=event, updatedAt=at, lastActivityAt=at)
        self.sign[0] = event


class LookTest(LiveCase):
    def test_nothing_is_read_before_the_first_sync(self):
        store.connect(self.db).close()
        self.assertFalse(self.look()["fresh"])
        self.assertEqual(self.data()["items"], [])

    def test_a_change_arrives_without_a_full_sync(self):
        self.sync()
        before = self.look()
        self.assertTrue(before["fresh"])
        self.move(2, "done", "e3")
        after = self.look()
        self.assertNotEqual(after["data"], before["data"])
        data = self.data()
        self.assertEqual([i["status"] for i in data["items"]], ["in_progress", "done"])
        self.assertEqual(data["events"][2][-1]["to_status"], "done")
        self.assertEqual(len(data["syncs"]), 1)  # it is no sync: it did not look at everything

    def test_without_a_change_the_page_has_nothing_to_load(self):
        self.sync()
        before, calls = self.look(), len(self.cli.recent_calls)
        self.assertEqual(self.look(), before)
        self.assertEqual(len(self.cli.recent_calls), calls)  # and the items are not even read
        self.assertEqual(self.look(live.ITEMS_MS), before)
        self.assertGreater(len(self.cli.recent_calls), calls)  # but once a minute they are, whatever the files say

    def test_items_are_read_once_a_minute_when_the_files_are_unknown(self):
        self.sync()
        self.sign[0] = None
        self.look()
        calls = len(self.cli.recent_calls)
        self.look()
        self.assertEqual(len(self.cli.recent_calls), calls)
        self.look(live.ITEMS_MS)
        self.assertGreater(len(self.cli.recent_calls), calls)

    def test_many_pages_cause_one_look(self):
        self.sync()
        self.look()
        self.cli.fail.add("workspaces")
        self.assertTrue(self.look(live.LOOK_MS - 1)["fresh"])
        self.assertFalse(self.look(1)["fresh"])

    def test_more_changes_than_one_page(self):
        self.sync()
        self.items["Nova"] = [raw_item(n, "Nova", "Alpha：t", "planned", T, last_event="e1") for n in range(10, 45)]
        self.events.update({n: [raw_event("e1", "made", T, {"status": "planned"})] for n in range(10, 45)})
        self.sign[0] = "b"
        self.look()
        self.assertEqual(len(self.data()["items"]), 37)

    def test_a_full_sync_goes_first_and_is_never_refused(self):
        self.sync()
        self.look()
        with sync._lock:
            self.sign[0] = "b"
            self.assertFalse(self.look()["fresh"])
        with sync._writing:  # a look at the newest items: the sync waits for it
            done = []
            t = threading.Thread(target=lambda: done.append(sync.run_sync(self.db, cli=self.cli, log=lambda *_: None)))
            t.start()
        t.join(10)
        self.assertEqual(done, [(True, None)])

    def test_others_can_write_while_orca_is_asked(self):
        self.sync()
        self.sign[0], wrote = "b", []
        self.move(2, "done", "e3")
        def writes(ask):
            def asked(*args, **more):
                conn = sqlite3.connect(self.db, timeout=0.5)  # four of these run at once
                conn.execute("UPDATE bots SET last_seen=last_seen")
                conn.commit()
                conn.close()
                wrote.append(ask.__name__)
                return ask(*args, **more)
            return asked
        for name in ("bots", "recent_items", "events", "workspaces", "workers"):
            setattr(self.cli, name, writes(getattr(self.cli, name)))
        with mock.patch("dashboard.sync.RECENT_ITEMS", 1):  # so that the rest is asked for as well
            self.cli.items = writes(self.cli.items)
            self.assertTrue(self.look()["fresh"])
        self.assertEqual(set(wrote), {"bots", "recent_items", "items", "events", "workspaces", "workers"})

    def test_trouble_keeps_the_last_state_and_says_so_once(self):
        self.sync()
        self.look()
        known, self.logged[:] = self.live.now, []
        self.cli.fail.add("workspaces")
        first = self.look()
        self.assertFalse(first["fresh"])
        self.assertEqual(self.look(), first)
        self.assertIs(self.live.now, known)
        self.assertEqual(self.live.error.code, "orca_failed")
        self.cli.fail.clear()
        self.assertTrue(self.look()["fresh"])
        self.assertEqual(len(self.logged), 2)

    def test_what_was_stored_before_trouble_is_announced(self):
        self.sync()
        before = self.look()
        self.move(2, "done", "e3")
        self.events[1] = None  # cannot be read
        self.items["Nova"][0]["lastEventId"] = "e9"
        self.assertNotEqual(self.look()["data"], before["data"])
        self.assertEqual(self.data()["items"][1]["status"], "done")

    def test_an_old_look_is_not_fresh(self):
        self.sync()
        self.assertTrue(self.look()["fresh"])
        self.time += live.FRESH_MS
        self.assertFalse(self.state()["fresh"])


class PageTest(LiveCase):
    def wall(self):
        from dashboard.wall import build_wall
        data = self.data()
        return live.add_to_wall(build_wall(data, self.time, PM), data, self.live, PM)

    def team(self):
        return {r["name"]: (r["state"], r["number"]) for r in self.wall()["team"]}

    def test_questions_of_all_items_together(self):
        self.sync()
        self.assertEqual(self.wall()["asks"], {"questions": 0, "items": 0, "rows": []})
        self.move(1, "needs_you", "e3", ask=3)
        self.move(2, "needs_you", "e4", ask=2)
        self.look()
        wall = self.wall()
        self.assertEqual((wall["asks"]["questions"], wall["asks"]["items"]), (5, 0))
        self.assertEqual([(r["title"], r["questions"]) for r in wall["asks"]["rows"]], [("封面", 3), ("排序", 2)])
        self.assertEqual(wall["lanes"][0]["questions"], 5)
        self.move(1, "in_progress", "e5")  # answered
        self.look()
        self.assertEqual(self.wall()["asks"]["questions"], 2)

    def test_an_item_to_look_at_is_no_question(self):
        self.sync()
        self.move(1, "needs_you", "e3", ask=3)
        self.move(2, "needs_you", "e4")
        self.look()
        self.assertEqual((self.wall()["asks"]["questions"], self.wall()["asks"]["items"]), (3, 1))

    def test_items_when_the_questions_are_not_known(self):
        self.move(1, "needs_you", "e3", ask=3)
        self.sync()  # the service was just started and has not looked yet
        self.assertEqual((self.wall()["asks"]["questions"], self.wall()["asks"]["items"]), (None, 1))
        self.assertIsNone(self.wall()["lanes"][0]["questions"])
        self.look()  # also for an item that did not change since
        self.assertEqual(self.wall()["asks"]["questions"], 3)

    def test_one_item_that_cannot_be_read_does_not_stop_the_rest(self):
        self.move(1, "needs_you", "e3", ask=3)
        self.move(2, "needs_you", "e4", ask=2)
        self.items["Muse"] = [raw_item(3, "Muse", "Alpha：選色", "in_progress", T, links=[dispatch_link("ctx1")])]
        self.events[3] = [raw_event("e1", "made", T, {"status": "in_progress"})]
        self.sync()  # everything is stored; then the service starts again and one item cannot be read
        good, asked = self.cli.events, []
        for trouble in (OrcaError("orca_failed", command="bot item show", exit=1), ValueError(SECRET), None):
            self.live = live.Live(self.db, self.cli, self.logged.append, lambda: self.sign[0], lambda: self.time)
            self.logged[:] = []
            def events(number, after=None):
                asked.append(number)
                if number != 1:
                    return good(number, after)
                if trouble:
                    raise trouble
                return [SECRET]  # another shape
            self.cli.events = events
            states = [self.look(later) for later in (10000, 10000, live.ITEMS_MS, 10000, live.ITEMS_MS)]  # the files stay the same
            self.assertEqual([s["fresh"] for s in states], [True] * 5)
            self.assertEqual({s["live"] for s in states}, {states[0]["live"]})
            wall = self.wall()
            self.assertEqual([r["questions"] for r in wall["asks"]["rows"]], [None, 2])
            self.assertEqual((wall["asks"]["questions"], wall["asks"]["items"], wall["live"]["error"]), (None, 2, None))
            self.assertEqual((self.team()["Nova"], self.team()["Muse"]), (("needs_you", 1), ("working", 3)))
            self.assertEqual(wall["lanes"][0]["cells"]["in_progress"]["items"][0]["step"], "run")
            self.assertEqual(len(self.logged), 1)  # once, not every minute
            self.assertNotIn(SECRET, self.logged[0])
        self.cli.events, asked[:] = good, []
        self.look(live.ITEMS_MS)
        self.assertEqual(self.wall()["asks"]["questions"], 5)

    def test_an_item_whose_news_cannot_be_read_does_not_stop_the_rest(self):
        self.sync()
        self.look()
        self.move(2, "needs_you", "e3", ask=2)
        self.move(1, "in_progress", "e4")
        self.events[1] = None  # cannot be read
        self.cli.worker_rows, self.logged[:] = [], []
        self.assertTrue(self.look()["fresh"])
        self.assertEqual(self.wall()["asks"]["questions"], 2)
        self.assertIsNone(self.wall()["lanes"][0]["cells"]["in_progress"]["items"][0]["step"])
        self.look()
        self.assertEqual(len(self.logged), 1)

    def test_team(self):
        self.items["Scout"] = [raw_item(3, "Scout", "Alpha：選色", "needs_you", T, last_event="e1")]
        self.events[3] = [raw_event("e1", "made", T, {"status": "needs_you"})]
        self.sync()
        self.assertEqual({s for s, _ in self.team().values()}, {"needs_you", "waiting", "unknown"})  # nothing looked at yet
        self.look()
        team = self.team()
        self.assertEqual([team[b] for b in ("Scout", "Atlas", "Nova", "Muse", "Critic")],
                         [("needs_you", 3), ("waiting", 2), ("working", 1), ("idle", None), ("asleep", None)])
        self.assertEqual([r["name"] for r in self.wall()["team"]][:4], ["Scout", "Atlas", "Nova", "Muse"])

    def test_a_bot_that_orca_no_longer_has_is_not_in_the_team(self):
        self.sync()
        with mock.patch("tests.fixtures.BOTS", ["Nova", "Muse"]):
            self.time += 1000
            self.sync()
        self.assertEqual(set(self.team()), {"Nova", "Muse"})

    def test_step_on_the_card(self):
        self.sync()
        self.assertIsNone(self.wall()["lanes"][0]["cells"]["in_progress"]["items"][0]["step"])
        self.look()
        self.assertEqual(self.wall()["lanes"][0]["cells"]["in_progress"]["items"][0]["step"], "run")


class LeakTest(LiveCase):
    def serve(self):
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(
            self.db, self.logged.append, os.path.join(self.dir, "projects.ini"), self.live))
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        self.base = "http://127.0.0.1:%d" % httpd.server_address[1]

    def ask(self, path, method="GET", **headers):
        with urllib.request.urlopen(urllib.request.Request(self.base + path, method=method, headers=headers), timeout=8) as res:
            return res.read().decode()

    def test_texts_of_chats_go_nowhere(self):
        """Prompts, replies, commands and file names are in the answers of Orca, and must stay there."""
        self.assertIn(SECRET, json.dumps([self.cli.workspace_rows, self.cli.worker_rows, self.items]))
        self.sync()
        self.serve()
        for broken in (False, True):
            if broken:  # an answer of another shape, whose text could end up in an error
                self.cli.workspace_rows = [SECRET]
            self.time += 10000
            answers = [self.ask("/api/look", "POST")] + [self.ask(p) for p in (
                "/api/wall", "/api/view", "/api/item/1", "/api/board?name=%E6%9C%AA%E5%88%86%E9%A1%9E")]
            self.assertIn('"code": "unexpected"' if broken else '"step": "run"', answers[1])
            for text in answers + self.logged:
                self.assertNotIn(SECRET, text)
        found = 0
        for name in os.listdir(self.dir):
            with open(os.path.join(self.dir, name), "rb") as f:
                found += 1
                self.assertNotIn(SECRET.encode(), f.read(), name)
        self.assertGreater(found, 0)

    def test_names_with_html_stay_text(self):
        evil = '<img src=x onerror="alert(1)">'
        self.items["Atlas"][0].update(title="Alpha：" + evil, status="needs_you")
        self.sync()
        self.serve()
        self.look()
        row = json.loads(self.ask("/api/wall"))["asks"]["rows"][0]
        self.assertIn(evil, row["title"])  # as data; tests/pages.test.html looks at what the page makes of it

    def test_titles_are_masked(self):
        self.items["Nova"][0]["title"] = "Alpha：mail someone@example.com"
        self.sync()
        self.serve()
        self.look()
        self.assertNotIn("someone@example.com", self.ask("/api/wall"))

    def test_other_sites_cannot_ask(self):
        self.sync()
        self.serve()
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.ask("/api/look", "POST", Origin="http://example.com")
        with caught.exception as e:
            self.assertEqual(e.code, 403)
        self.assertEqual(self.cli.recent_calls, [])


class DatabaseTest(LiveCase):
    def test_the_tables_are_the_same_as_before(self):
        """Looking for news stores nothing of its own. The pictures of comments added one column to each of two
        tables, which may stay empty, so older versions of the program can go on with the file. The settings added
        a table that says only whether there was a settings.json."""
        self.sync()
        self.look()
        conn = sqlite3.connect(self.db)
        self.addCleanup(conn.close)
        columns = {t: [r[1] for r in conn.execute("PRAGMA table_info(%s)" % t)] for (t,) in
                   conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        self.assertEqual({t: len(c) for t, c in columns.items()}, {"bots": 3, "items": 19, "events": 10, "messages": 9, "syncs": 8,
                                                                  "settings_saved": 1})
        for table, column in (("items", "pictures_tried_at"), ("events", "images")):
            required = {r[1]: r[3] for r in conn.execute("PRAGMA table_info(%s)" % table)}
            self.assertEqual(required[column], 0, column)


if __name__ == "__main__":
    unittest.main()
