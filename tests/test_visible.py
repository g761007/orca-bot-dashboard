"""What is hidden gets out nowhere. All data is invented; every text of a hidden project holds MARK."""
import http.client
import json
import os
import re
import sqlite3
import tempfile
import threading
import unittest
from unittest import mock
from urllib.parse import quote

from dashboard import live, pictures, server, settings, store, sync, visible
from dashboard.orca_cli import OrcaError
from tests.fixtures import FakeCli, dispatch_link, raw_ask, raw_event, raw_item, raw_message, raw_worker, raw_workspace

MARK = "ZQ7"
PNG = b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR\0\0\0\1\0\0\0\1" + b"\0" * 40
HOUR = 3600000
INI = """[projects]
Fern = fern-app
Moss = moss-app
%(m)sproject = %(m)salias, %(m)srepo
%(m)smerged = %(m)ssource
""" % {"m": MARK}
SHOWN, HIDDEN = (1, 2, 3, 4, 12), (5, 6, 7, 8, 9, 10, 11, 13, 14, 15, 16, 17, 18, 19, 20, 21)
ALL_ITEMS = len(SHOWN + HIDDEN)

# Every address that answers with data, and what to ask it for. A new one in server.py has to be added here:
# test_every_address_is_asked fails until then.
ASKED = {
    "/api/view": ["", "?period=day", "?period=week&trend=weeks8", "?trend=months6"],
    "/api/wall": ["", "?closed=all", "?closed=30", "?bot=Nova", "?bot=" + MARK.lower()],
    "/api/board": ["", "?name=Fern&closed=all", "?name=Moss&closed=all", "?name=" + quote("未分類"), "?name=nothing"],
    "/api/item/": ["%d" % n for n in range(1, 25)],
    "/api/picture": ["?item=%d&comment=c%d&n=0" % (n, n) for n in range(1, 22)],
    "/api/avatar": ["?name=Nova", "?name=Atlas"],
    "/api/status": [""],
    "/api/look": [""],
    "/api/sync": [""],
}
# These two name what is hidden. Only the settings page may ask for them, see SettingsPageOnlyTest.
OWN = {"/api/settings", "/api/closed"}
PAGES = ("/", "/index.html", "/board", "/project", "/wall", "/wall/", "/board/", "/settings")


def project(ident, name, *names, group=None, into=None):
    return {"id": ident, "name": name, "names": [n.lower() for n in (name, *names)], "group": group, "into": into}


def chosen(**changes):
    """Settings with a view that shows Fern and Moss only."""
    doc = settings.defaults()
    doc.update(active="v1", groups=[{"id": "g1", "name": "Shown"}, {"id": "g2", "name": MARK + "group"}], projects=[
        project("p1", "Fern", "fern-app", group="g1"), project("p2", "Moss", "moss-app", group="g1"),
        project("p3", MARK + "project", MARK + "alias", MARK + "repo", group="g2"),
        project("p4", MARK + "merged", MARK + "source", group="g1")],
        views=[{"id": "v1", "name": MARK + "view", "groups": ["g1"], "hidden": ["p4"], "pictures": True, "recent": True,
                "closed": "30"}])
    doc.update(changes)
    return doc


def items(now):
    """{bot: items}, {number: events}: each status, once in a project that is shown and once hidden."""
    by_bot, events = {}, {}

    def add(n, bot, title, status, repo=None, text="plain words", link=None):
        closed = now - HOUR if status in ("done", "canceled") else None
        links = [dispatch_link("d%d" % n)]
        if repo:
            links.append({"kind": "pr", "ref": "o/%s#%d" % (repo, n), "pr": {"title": text, "state": "open"}})
        if link:
            links.append(link)
        by_bot.setdefault(bot, []).append(raw_item(n, bot, title, status, now - 90 * HOUR, now - n * 60000, closed, links,
                                                   "z%d" % n, description=text, done_means=text))
        evs = [raw_event("m%d" % n, "made", now - 90 * HOUR, {"status": "planned"}),
               raw_event("c%d" % n, "commented", now - 80 * HOUR, {"text": text, "images": [{
                   "path": os.path.join(pictures.HOME, *pictures.FOLDER, "s%d" % n, "a.png"), "name": text + ".png", "bytes": len(PNG)}]})]
        if status == "needs_you":
            evs.append(raw_ask("a%d" % n, now - 2 * HOUR, 2, secret=text))
        evs.append(raw_event("z%d" % n, "status", now - 2 * HOUR, {"from": "planned", "to": status, "note": text}))
        events[n] = evs

    x = MARK + "text"
    add(1, "Nova", "Fern：one", "needs_you", "fern-app")
    add(2, "Nova", "Fern and Moss: two", "waiting")
    add(3, "Atlas", "three", "in_progress", "moss-app")
    add(4, "Atlas", "Moss: four", "done", "moss-app")
    add(5, MARK + "bot", MARK + "project：five", "needs_you", MARK + "repo", x)
    add(6, MARK + "bot", MARK + "alias: six " + x, "waiting", None, x)
    add(7, MARK + "bot", "seven " + x, "in_progress", MARK + "repo", x)
    add(8, MARK + "bot", MARK + "source: eight", "done", None, x)
    add(9, "Nova", "Fern and %sproject: nine" % MARK, "needs_you", None, x)     # shown and hidden
    add(10, "Nova", "ten " + x, "waiting", None, x)                            # no project
    add(11, "Nova", "eleven " + x, "in_progress", MARK + "new", x)             # a new project
    add(12, "Nova", "Fern: twelve", "canceled")
    add(13, "Nova", "Fern: thirteen " + x, "planned", MARK + "repo", x)        # the pull request is in a hidden one
    add(14, "Nova", "Moss: fourteen " + x, "planned", MARK + "new", x)         # and in a new one
    add(15, MARK + "bot", MARK + "merged: fifteen", "canceled", None, x)
    add(16, "Nova", "Fern: sixteen, as in %sproject" % MARK, "in_progress")    # the title goes on about a hidden one
    add(17, "Nova", "Fern: seventeen", "planned", None, link={"kind": "url", "ref": "https://github.com/o/%srepo/issues/5" % MARK})
    add(18, "Nova", "Fern: eighteen", "waiting", None, link=dict(dispatch_link("d99"), title="Ask %sproject for the login" % MARK))
    add(19, "Nova", "Fern: nineteen", "done", None, link={"kind": "file", "ref": "/Users/x/work/%salias/notes.md" % MARK})
    add(20, "Nova", "Fern: twenty", "planned", "unlisted")                     # nobody said whose repository this is
    add(21, "Nova", "Fern: twenty-one", "planned", None, link={"kind": "url", "ref": "https://github.com/o/unlisted/issues/1"})
    return by_bot, events


class Site(unittest.TestCase):
    """The program with the data above, and settings when a test writes some."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder, self.logged = tmp.name, []
        patch = mock.patch.object(pictures, "HOME", os.path.join(tmp.name, "home"))
        patch.start()
        self.addCleanup(patch.stop)
        now = sync.now_ms()
        by_bot, events = items(now)
        for n in events:
            folder = os.path.join(pictures.HOME, *pictures.FOLDER, "s%d" % n)
            os.makedirs(folder)
            self.put(os.path.join(folder, "a.png"), PNG)
        os.mkdir(os.path.join(tmp.name, "avatars"))
        for bot in ("Nova", MARK + "bot"):
            self.put(os.path.join(tmp.name, "avatars", bot + ".png"), PNG)
        self.ini = os.path.join(tmp.name, "projects.ini")
        self.put(self.ini, INI.encode())
        self.db = os.path.join(tmp.name, "t.sqlite3")
        self.cli = FakeCli(by_bot, events, [raw_message("m1", "orca_session_id:c9", "run:r", "2026-12-17T08:00:00Z", None, mtype=MARK)],
                           {MARK + "bot": [{"id": "c9"}]})
        self.cli.bots = lambda: ["Nova", "Atlas", MARK + "bot", "Muse"]
        self.cli.workspace_rows = [raw_workspace(b, "working", [("s%d" % n, "working", "Bash")], MARK)
                                   for b, n in (("Nova", 11), ("Atlas", 3), (MARK + "bot", 7))]
        self.cli.worker_rows = [raw_worker("d%d" % n, "s%d" % n, secret=MARK) for n in (3, 7, 11)]
        self.assertEqual(sync.run_sync(self.db, cli=self.cli, log=self.logged.append), (True, None))
        self.live = live.Live(self.db, cli=self.cli, log=self.logged.append, sign=lambda: None)
        self.handler = server.make_handler(self.db, self.logged.append, self.ini, self.live)
        self.settings = settings.Settings(self.ini, self.db)
        httpd = server.Server(("127.0.0.1", 0), self.handler)  # as many may wait to be accepted as in the program
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
        self.port = httpd.server_address[1]

    def put(self, path, data):
        with open(path, "wb") as f:
            f.write(data)

    def ask(self, path, method="GET", body=None, headers=None):
        """(status, headers without the date, body)"""
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request(method, path, body, headers or {})
            res = conn.getresponse()
            return res.status, sorted((k, v) for k, v in res.getheaders() if k != "Date"), res.read()
        finally:
            conn.close()

    def json(self, path, method="GET"):
        status, _, body = self.ask(path, method)
        self.assertEqual(status, 200, (path, body))
        return json.loads(body)

    def answers(self):
        """[(address, whole answer as text)] of everything that can be asked for."""
        out = []
        with mock.patch.object(sync, "run_sync", lambda *a, **k: (True, None)):
            for path, queries in ASKED.items():
                for q in queries:
                    out.append((path + q, repr(self.ask(path + q, "POST" if path in self.handler.POST else "GET"))))
        return out


class HiddenTest(Site):
    def leaks(self):
        return [path for path, text in self.answers() if MARK.lower() in text.replace("bot=" + MARK.lower(), "").replace(
            '"bot": "%s"' % MARK.lower(), "").lower()]

    def test_every_address_is_asked(self):
        self.assertEqual(set(self.handler.GET) | set(self.handler.POST) | set(self.handler.PUT), set(ASKED) | OWN)

    def test_every_address_in_the_program_is_in_a_table(self):
        """Also one that an "if" answers, beside the tables."""
        with open(server.__file__, encoding="utf-8") as f:
            self.assertEqual(set(re.findall(r"""["'](/api/[^"']+)["']""", f.read())), set(ASKED) | OWN)

    def test_nobody_else_reads_the_database(self):
        """What reads it past visible.Seen can send what is hidden. Look at a new place with care before it is added here."""
        found = {}
        folder = os.path.dirname(server.__file__)
        for name in sorted(os.listdir(folder)):
            if name.endswith(".py"):
                with open(os.path.join(folder, name), encoding="utf-8") as f:
                    calls, at = re.compile(r"\b(?:def|class) (\w+)|(\bconnect_readonly\b|\b(?:store|sqlite3)\.connect\b)"), None
                    for line in f:
                        for m in calls.finditer(line):
                            at = m.group(1) or at
                            if m.group(2):
                                found.setdefault(name, []).append(at)
        self.assertEqual(found, {
            "live.py": ["_read_questions"], "settings.py": ["_mark"], "store.py": ["connect", "connect_readonly"],
            "server.py": ["_answer", "_settings_data", "change", "_closed", "serve"], "sync.py": ["run_sync", "run_recent"]})

    def test_only_the_settings_page_asks_for_the_settings(self):
        for name in os.listdir(server.STATIC_DIR):
            if name.endswith((".js", ".html")) and not name.startswith("settings"):
                with open(os.path.join(server.STATIC_DIR, name), encoding="utf-8") as f:
                    self.assertNotIn("/api/settings", f.read(), name)

    def test_nothing_hidden_is_in_any_answer(self):
        without = self.leaks()
        for path in ("/api/view", "/api/wall", "/api/board", "/api/item/5", "/api/item/10"):  # the marks do arrive
            self.assertIn(path, without)
        self.settings.write(chosen())
        self.logged.clear()
        self.assertEqual(self.leaks(), [])
        self.assertEqual([i["number"] for i in self.json("/api/view")["items"]], list(SHOWN))
        self.assertNotIn(MARK, repr(self.logged))

    def test_nothing_hidden_is_in_a_page(self):
        self.settings.write(chosen())
        names = [os.path.relpath(os.path.join(d, f), server.STATIC_DIR) for d, _, fs in os.walk(server.STATIC_DIR) for f in fs]
        for path in PAGES + tuple("/static/" + n for n in names):
            self.assertNotIn(MARK, repr(self.ask(path)), path)

    def test_hidden_answers_as_if_it_did_not_exist(self):
        self.settings.write(chosen())
        for n in HIDDEN:
            self.assertEqual(self.ask("/api/item/%d" % n), self.ask("/api/item/999"))
            self.assertEqual(self.ask("/api/picture?item=%d&comment=c%d&n=0" % (n, n)),
                             self.ask("/api/picture?item=999&comment=c999&n=0"))
        for bot in (MARK + "bot", "Muse"):
            self.assertEqual(self.ask("/api/avatar?name=" + bot), self.ask("/api/avatar?name=nobody"))
        for name in (MARK + "project", MARK + "merged", MARK + "new", "未分類"):
            a, b = self.json("/api/board?name=" + quote(name)), self.json("/api/board?name=nothing")
            self.assertEqual(a.pop("project"), name)
            for answer in (a, b):
                answer.pop("project", None), answer.pop("now")
            self.assertEqual(a, b)
            self.assertFalse(a["found"])
        a, b = self.json("/api/wall?bot=" + MARK + "bot"), self.json("/api/wall?bot=nobody")
        self.assertEqual((a["totals"], a["lanes"], a["idle"], a["week"]), (b["totals"], b["lanes"], b["idle"], b["week"]))

    def test_an_error_of_a_sync_names_nobody(self):
        self.settings.write(chosen())
        for code, values in (("orca_failed", {"command": "bot chats --bot=" + MARK + " bot", "exit": 1}),
                             ("item_unreadable", {"number": 5, "type": "KeyError"}), ("unexpected", {"detail": MARK})):
            with mock.patch.object(self.cli, "inbox", side_effect=OrcaError(code, **values)):
                self.assertFalse(sync.run_sync(self.db, cli=self.cli, log=lambda *_: None)[0])
            self.live.error = OrcaError(code, **values)
            self.assertEqual(self.leaks(), [], code)
            self.assertNotIn("number", repr(self.json("/api/view")["sync"]["last_error"]))
        self.assertTrue(self.json("/api/view")["sync"]["last_error"])  # that there was one stays visible

    def test_what_is_counted_is_only_what_is_shown(self):
        self.settings.write(chosen())
        view, wall = self.json("/api/view"), self.json("/api/wall")
        self.assertEqual(view["bots"], ["Nova", "Atlas"])
        self.assertEqual((view["counts"]["open_total"], view["counts"]["needs_you"]), (3, 1))
        self.assertEqual(view["attention"]["undelivered"]["count"], 0)
        self.assertEqual(wall["totals"], {"needs_you": 1, "in_progress": 1, "waiting": 1, "planned": 0, "closed": 2})
        self.assertEqual(wall["closed"], "30")  # the range of this view
        self.assertEqual([r["number"] for r in wall["asks"]["rows"]], [1])
        self.assertEqual(self.json("/api/board?name=Fern")["projects"], ["Fern", "Moss"])

    def test_projects_with_recent_results_only_have_a_lane(self):
        doc = chosen()
        self.settings.write(doc)
        wall = self.json("/api/wall?bot=Atlas")  # Moss: 3 is open, 4 is done
        self.assertEqual([(l["name"], l["open"]) for l in wall["lanes"]], [("Moss", 1)])
        doc["projects"][1]["group"] = None
        self.settings.write(doc)
        wall = self.json("/api/wall?bot=Nova")
        self.assertEqual([(l["name"], l["open"], l["cells"]["closed"]["count"]) for l in wall["lanes"]], [("Fern", 1, 1)])

    def test_hidden_items_are_no_gap_in_the_charts(self):
        self.settings.write(chosen())
        self.assertNotIn(None, self.json("/api/wall")["week"]["entered"]["closed"][-3:])

    def test_the_team_says_only_what_is_done_for_shown_items(self):
        self.settings.write(chosen())
        self.ask("/api/look", "POST")
        self.assertEqual([(t["name"], t["state"], t["number"]) for t in self.json("/api/wall")["team"]],
                         [("Atlas", "working", 3), ("Nova", None, None)])

    def test_a_view_without_pictures(self):
        doc = chosen()
        self.settings.write(doc)
        self.assertEqual(self.ask("/api/picture?item=1&comment=c1&n=0")[0], 200)
        doc["views"][0]["pictures"] = False
        self.settings.write(doc)
        self.assertEqual(self.ask("/api/picture?item=1&comment=c1&n=0"), self.ask("/api/picture?item=999&comment=c1&n=0"))
        comment = next(e for e in self.json("/api/item/1")["events"] if e["id"] == "c1")
        self.assertEqual((comment["text"], comment["images"], comment["images_unread"]), ("plain words", [], 0))

    def test_a_path_in_a_text_becomes_a_name_and_without_pictures_nothing(self):
        path = "~/Library/Application Support/orca/agent-session-attachments/chat-1/shot.png"
        conn = sqlite3.connect(self.db)
        with conn:
            conn.execute("UPDATE events SET text=? WHERE event_id='c1'", ("see %s now" % path,))
        conn.close()
        doc = chosen()
        for view, pictures_, want in ((doc["views"][0], True, "see shot.png now"), (doc["views"][0], False, "see  now"),
                                      (doc["all"], True, "see shot.png now"), (doc["all"], False, "see  now")):
            view["pictures"], doc["active"] = pictures_, view.get("id", "all")
            self.settings.write(doc)
            comment = next(e for e in self.json("/api/item/1")["events"] if e["id"] == "c1")
            self.assertEqual(comment["text"], want, (doc["active"], pictures_))

    def test_no_note_tells_the_place_or_the_name_of_a_picture(self):
        """What an item waits for stands on the cards of the overview and of both boards."""
        conn = sqlite3.connect(self.db)
        with conn:
            conn.execute("UPDATE events SET text=? WHERE event_id='z2'", ("for ~/Library/Application Support/orca/agent-session-attachments/c/a shot.png",))
        conn.close()
        doc = chosen()
        for view, pictures_, want in ((doc["views"][0], True, "for a shot.png"), (doc["views"][0], False, "for "), (doc["all"], False, "for ")):
            view["pictures"], doc["active"] = pictures_, view.get("id", "all")
            self.settings.write(doc)
            answers = [self.ask(p)[2].decode() for p in ("/api/view", "/api/wall", "/api/board?name=Fern", "/api/item/2")]
            for answer in answers:
                self.assertEqual(set(re.findall("agent-session|a shot|shot.png", answer)), {"a shot"} if pictures_ else set())
            self.assertIn('"note": "%s"' % want, answers[1])

    def test_no_word_of_a_picture_is_left(self):
        content = {"description": "a ![shot](x.png) b", "done_means": None, "links": [{"label": "![s][1]", "url": None}], "events": [
            {"text": "see ~/Library/Application Support/orca/agent-session-attachments/s/shot.png now\n（附圖 2 張，未保存）", "images": None},
            {"text": "（附圖 1 張，未保存）", "images": [{"name": "shot"}]}, {"text": None, "images": None}]}
        left = visible.pictures.leave_out(content)
        self.assertEqual([e["text"] for e in left["events"]], ["see  now", "", None])
        self.assertEqual((left["description"], left["links"][0]["label"]), ("a  b", ""))


class SaidTest(Site):
    """A comment or a note that names a hidden project is not there, and nothing shows that one is missing."""

    def setUp(self):
        super().setUp()
        self.now = sync.now_ms()
        for patch in (mock.patch.object(sync, "now_ms", lambda: self.now), mock.patch.object(self.live, "look", lambda: None)):
            patch.start()
            self.addCleanup(patch.stop)

    def sql(self, *statements):
        conn = sqlite3.connect(self.db)
        with conn:
            for statement in statements:
                conn.execute(*statement)
        conn.close()

    def say(self, ident, number, at, text, kind="commented", status=None, images=None):
        self.sql(("DELETE FROM events WHERE event_id=?", (ident,)),
                 ("INSERT INTO events VALUES(?,?,?,'bot',?,?,?,'Atlas',?,?)", (number, ident, kind, at, status, status, text, images)),
                 ("UPDATE items SET last_activity_at=?, updated_at=? WHERE number=?", (at, at, number)))

    def picture(self, name):
        return json.dumps([{"file": "s3/a.png", "name": name, "bytes": len(PNG)}])

    def say_all(self, at, name):
        self.say("x1", 1, at, "As in %s, please" % name)
        self.say("x2", 2, at, "for " + name, "status", "waiting")  # a new note on the same status
        self.say("x3", 3, at, "look", images=self.picture(name + ".png"))
        self.say("x4", 4, at, "[%s](https://x.org) is\nnext" % name)

    def test_no_answer_tells_that_there_was_something(self):
        self.settings.write(chosen())
        for whole in (1, 0):
            self.sql(("UPDATE items SET events_complete=?", (whole,)))
            found = []
            for at, name in ((self.now - 1000, MARK + "project"), (self.now - 100 * HOUR, MARK + "alias"), (self.now - 5 * HOUR, MARK + "repo")):
                self.say_all(at, name)
                found.append(self.answers())
            self.assertEqual(found[0], found[1])
            self.assertEqual(found[0], found[2])
            self.assertNotIn(MARK, repr(self.logged))
            if whole:  # and as if nobody had said it
                self.sql(("DELETE FROM events WHERE event_id LIKE 'x%'",),
                         *(("UPDATE items SET last_activity_at=(SELECT MAX(at) FROM events WHERE item_number=number) WHERE number=?", (n,))
                           for n in range(1, 5)))
                self.assertEqual(found[0], self.answers())

    def test_it_is_still_there_where_all_is_shown(self):
        self.say_all(self.now - 1000, MARK + "project")
        for doc in (None, chosen(active="all")):
            if doc:
                self.settings.write(doc)
            self.assertEqual([e["id"] for n in range(1, 5) for e in self.json("/api/item/%d" % n)["events"] if e["id"][0] == "x"],
                             ["x1", "x2", "x3", "x4"])
        self.assertEqual(self.json("/api/settings")["left_out"], {"all": 0, "v1": 4})

    def test_a_picture_goes_with_its_comment(self):
        self.say("x3", 3, self.now, "look", images=self.picture(MARK + "project.png"))
        self.say("y3", 3, self.now, "look", images=self.picture("plain.png"))
        ask = lambda ident: self.ask("/api/picture?item=3&n=0&comment=" + ident)
        self.assertEqual((ask("x3")[0], ask("y3")[0]), (200, 200))
        self.settings.write(chosen())
        self.assertEqual((ask("x3"), ask("y3")[0]), (ask("nothing"), 200))

    def test_the_change_of_a_status_stays_without_its_note(self):
        self.settings.write(chosen())
        self.sql(("UPDATE events SET text=NULL WHERE event_id='z2'",))
        plain = self.answers()
        self.sql(("UPDATE events SET text=? WHERE event_id='z2'", ("for %sproject" % MARK,)))
        self.assertEqual(self.answers(), plain)
        self.assertEqual([(e["id"], e["text"]) for e in self.json("/api/item/2")["events"]][-1], ("z2", None))
        self.assertEqual(self.json("/api/settings")["left_out"]["v1"], 1)

    def test_the_newest_words_that_are_shown_count(self):
        self.settings.write(chosen())
        self.say("y3", 3, self.now - 2000, "Halfway there.")
        self.say("y2", 2, self.now - 2000, "for the plan", "status", "waiting")
        self.say_all(self.now - 1000, MARK + "project")
        cards = {c["number"]: c for name in ("Fern", "Moss") for col in self.json("/api/board?name=" + name)["columns"].values() for c in col["items"]}
        self.assertEqual((cards[3]["note"], cards[3]["updated_at"]), ("Halfway there.", self.now - 2000))
        self.assertEqual(cards[2]["note"], "for the plan")

    def test_a_question_from_before_is_a_comment(self):
        self.settings.write(chosen())
        self.sql(("UPDATE events SET text='Like %sproject?' WHERE event_id='a1'" % MARK,), ("UPDATE items SET status='in_progress' WHERE number=1",))
        self.assertEqual([e["id"] for e in self.json("/api/item/1")["events"]], ["m1", "c1", "z1"])

    def test_an_item_is_hidden_when_its_own_words_name_a_hidden_project(self):
        self.settings.write(chosen())
        for change, back in (("UPDATE items SET description=? WHERE number=1", "plain words"), ("UPDATE items SET done_means=? WHERE number=1", "plain words"),
                             ("UPDATE events SET text=? WHERE event_id='a1'", "Please decide")):
            self.sql((change, ("Like %sproject?" % MARK,)))
            self.assertEqual(self.ask("/api/item/1"), self.ask("/api/item/999"), change)
            self.assertEqual([i["number"] for i in self.json("/api/view")["items"]], [n for n in SHOWN if n != 1])
            self.assertEqual(self.json("/api/wall")["asks"]["rows"], [])
            self.sql((change, (back,)))
            self.assertEqual(self.ask("/api/item/1")[0], 200)


class UnsureTest(Site):
    """Whatever is wrong, the pages never go back to everything."""

    def assert_nothing(self, why):
        for path, queries in ASKED.items():
            if path not in ("/api/status", "/api/sync"):
                for q in queries:
                    status, _, body = self.ask(path + q, "POST" if path in self.handler.POST else "GET")
                    self.assertEqual((status, json.loads(body)), (503, {"error": {"code": "data_not_read"}}), (why, path + q))
        self.assertNotIn(MARK, repr(self.logged))

    def test_a_file_that_cannot_be_used(self):
        good = json.dumps(chosen()).encode()
        self.settings.write(chosen())
        path = self.settings.path
        for why, data in (("empty", b""), ("cut off", good[:-20]), ("not UTF-8", b"\xff" + good), ("no object", b"[]"),
                          ("unknown view", good.replace(b'"active": "v1"', b'"active": "v9"')),
                          ("newer version", good.replace(b'"version": 1', b'"version": 2')),
                          ("a key twice", good.replace(b"{", b'{"active": "all", ', 1)),
                          ("unknown group", good.replace(b'"groups": ["g1"]', b'"groups": ["g9"]')),
                          ("deep", b"[" * 200000), ("too large", good + b" " * settings.MAX_BYTES)):
            self.assertNotEqual(data, good, why)
            self.put(path, data)
            self.assert_nothing(why)
        self.put(path, good)
        self.assertEqual(len(self.json("/api/view")["items"]), len(SHOWN))

    def test_a_file_that_is_gone(self):
        self.assertEqual(len(self.json("/api/view")["items"]), ALL_ITEMS)  # there never was one
        self.settings.write(settings.defaults())
        self.assertEqual(len(self.json("/api/view")["items"]), ALL_ITEMS)
        os.unlink(self.settings.path)
        self.assert_nothing("gone")
        self.handler = server.make_handler(self.db, self.logged.append, self.ini, self.live)  # and after a restart
        conn = store.connect_readonly(self.db)
        self.addCleanup(conn.close)
        self.assertEqual(settings.Settings(self.ini, self.db).read(conn).problem.code, "settings_gone")

    def test_a_file_put_there_by_hand_is_remembered(self):
        self.put(self.settings.path, json.dumps(chosen()).encode())
        self.json("/api/view")
        conn = store.connect_readonly(self.db)
        self.addCleanup(conn.close)
        self.assertEqual([tuple(r) for r in conn.execute("SELECT * FROM settings_saved")], [(1,)])  # and no name

    def test_no_link_and_no_pipe(self):
        elsewhere = os.path.join(self.folder, "elsewhere.json")
        self.put(elsewhere, json.dumps(settings.defaults()).encode())
        os.symlink(elsewhere, self.settings.path)
        self.assert_nothing("link")
        os.unlink(self.settings.path)
        os.mkfifo(self.settings.path)
        self.assert_nothing("pipe")

    def test_projects_ini_that_cannot_be_used(self):
        self.settings.write(chosen())
        self.put(self.ini, b"[projects]\n %s = broken\n" % MARK.encode())
        self.assert_nothing("projects.ini")
        self.settings.write(chosen(active="all"))
        self.assertEqual(self.json("/api/view")["project_error"]["code"], "ini_indent")  # as ever, where all is shown

    def test_a_change_while_an_answer_is_made(self):
        self.settings.write(settings.defaults())
        real, calls = server.metrics.build_view, []

        def slow(data, *args):
            calls.append(len(data["items"]))
            if len(calls) == 1:  # the owner switches just now
                self.settings.write(chosen())
            return real(data, *args)
        with mock.patch.object(server.metrics, "build_view", slow):
            self.assertNotIn(MARK, self.ask("/api/view")[2].decode())
        self.assertEqual(calls, [ALL_ITEMS, len(SHOWN)])

    def test_the_state_of_a_page_changes_with_what_may_be_shown_and_says_nothing(self):
        def states():
            """The value of X-Page-State of every answer with data."""
            return {dict(self.ask(p, m)[1]).get("X-Page-State") for p, m in (
                ("/api/view", "GET"), ("/api/wall", "GET"), ("/api/board?name=Fern", "GET"), ("/api/item/1", "GET"), ("/api/look", "POST"))}
        self.assertEqual(states(), {None})  # as before there were settings
        self.settings.write(chosen())
        found = states()
        self.assertRegex("".join(found), "^[0-9a-f]{16}$")  # all have the same
        doc = chosen()
        doc["views"][0]["closed"] = "7"
        self.settings.write(doc)
        self.assertEqual(states(), found)  # hides nothing, so no open page has to start over
        for change in ({"active": "all"}, {"order": ["p2"]}, {}):
            self.settings.write(chosen(**change))
            found |= states()
        self.put(self.ini, INI.encode() + b"Oak =\n")
        self.assertEqual(len(found | states()), 4)
        self.put(self.settings.path, b"x")
        self.assertEqual(states(), {None})  # that nobody knows what may be shown is said by the code

    def test_signs_of_news_say_nothing(self):
        plain = self.json("/api/look", "POST")
        self.assertRegex(plain["data"], r"^\d+\.\d+$")  # as before there were settings
        seen = [plain]
        for doc in (settings.defaults(), chosen()):
            self.settings.write(doc)
            seen.append(self.json("/api/look", "POST"))
            self.assertRegex(seen[-1]["data"] + seen[-1]["live"], "^[0-9a-f]{32}$")
        self.assertEqual(len({s["data"] for s in seen}), 3)  # so an open page loads again


class RecognisedTest(Site):
    """A project keeps its place by its old name. In doubt it is a new one, and new ones are hidden."""

    def shown(self, ini, doc=None):
        self.settings.write(doc or chosen())
        self.put(self.ini, ("[projects]\n" + ini).encode())
        view = self.json("/api/view")
        return [i["number"] for i in view["items"]], {m["name"] for m in view["project_matrix"]}

    def test_a_new_name_with_the_old_one_as_alias(self):
        numbers, names = self.shown("Bracken = Fern, fern-app\nMoss = moss-app\n%sother = %sproject, %salias, %srepo\n" % ((MARK,) * 4))
        self.assertEqual((numbers, names), (list(SHOWN), {"Bracken", "Moss"}))

    def test_a_new_name_alone_is_a_new_project(self):
        self.assertEqual(self.shown("Bracken = fern-app\nMoss = moss-app\n")[0], [2, 3, 4])  # 1 and 12 are Bracken's

    def test_a_hidden_project_that_leaves_the_file(self):
        """Item 9 names it beside Fern, item 13 has a pull request in its repository."""
        self.assertEqual(self.shown("Fern = fern-app\nMoss = moss-app\n")[0], list(SHOWN))

    def test_an_alias_that_moves_makes_nobody_visible(self):
        numbers, _ = self.shown("Fern = fern-app, %srepo\nMoss = moss-app\n%sproject = %salias\n" % ((MARK,) * 3))
        self.assertEqual(numbers, [3, 4])  # Fern holds a name of another project now

    def test_two_projects_that_became_one(self):
        self.assertEqual(self.shown("Fern = fern-app, Moss, moss-app\n")[0], [])
        doc = chosen()
        doc["projects"][1]["into"] = "p1"  # merged on the settings page as well, so there is no doubt
        self.assertEqual(self.shown("Fern = fern-app, Moss, moss-app\n", doc)[0], list(SHOWN))

    def says(self, word, doc, ini="Fern = fern-app\nMoss = moss-app\n"):
        """Whether item 12 is still there when its description has this word."""
        conn = sqlite3.connect(self.db)
        with conn:
            conn.execute("UPDATE items SET description=? WHERE number=12", ("as in %s, please" % word,))
        conn.close()
        return 12 in self.shown(ini, doc)[0]

    def test_an_earlier_name_is_as_visible_as_its_project(self):
        doc = chosen()
        for n, name in ((0, "bracken"), (2, "thistle"), (3, "nettle")):
            doc["projects"][n]["names"].append(name)
        self.assertEqual([self.says(w, doc) for w in ("Bracken", "Thistle", "Nettle", MARK + "alias")], [True, False, False, False])
        doc["views"][0]["hidden"].append("p2")  # Moss
        self.assertFalse(self.says("moss-app", doc, "Fern = fern-app\nMoss =\n"))

    def test_an_earlier_name_of_two_projects_needs_both(self):
        for other, visible_ in ((1, True), (2, False)):
            for first, second in ((0, other), (other, 0)):  # whichever comes first in the file
                doc = chosen()
                for n in (first, second):
                    doc["projects"][n]["names"].append("bracken")
                doc["projects"] = [doc["projects"][n] for n in (first, second, *({0, 1, 2, 3} - {first, second}))]
                self.assertEqual(self.says("Bracken", doc), visible_, (first, second))

    def test_an_earlier_name_goes_with_the_project_it_was_merged_into(self):
        for source, target, visible_ in ((1, "p3", False), (2, "p2", True), (3, "p2", True)):
            doc = chosen()
            doc["projects"][source]["names"].append("bracken")
            doc["projects"][source]["into"] = target
            self.assertEqual(self.says("Bracken", doc), visible_, (source, target))

    def test_an_alias_that_moved_belongs_to_where_it_is_now(self):
        doc = chosen()
        doc["projects"][0]["names"].append("bracken")
        ini = "Fern = fern-app%s\nMoss = moss-app\n%sproject = %salias%s\n"
        self.assertTrue(self.says("Bracken", doc, ini % (", Bracken", MARK, MARK, "")))
        self.assertFalse(self.says("Bracken", doc, ini % ("", MARK, MARK, ", Bracken")))
        doc["projects"][2]["names"].append("bracken")  # and it left both later
        self.assertFalse(self.says("Bracken", doc, ini % ("", MARK, MARK, "")))

    def test_an_earlier_name_of_a_project_in_doubt_is_hidden(self):
        doc = chosen()
        doc["projects"][1]["names"].append("bracken")
        self.assertTrue(self.says("Bracken", doc))
        self.assertFalse(self.says("Bracken", doc, "Fern = fern-app\nMoss = moss-app, %srepo\n" % MARK))
        self.assertTrue(self.says("Bracken", doc, "Fern = fern-app\nOak = Moss\n"))
        self.assertFalse(self.says("Bracken", doc, "Fern = fern-app\nOak = Moss, %srepo\n" % MARK))

    def test_an_earlier_name_that_is_a_repository_is_a_new_project(self):
        """Item 3 belongs only to moss-app, by its pull request, so that is a project of its own now. Nothing does to fern-app."""
        self.assertEqual([self.says(w, chosen(), "Fern =\nMoss =\n") for w in ("moss-app", "fern-app")], [False, True])

    def test_a_source_that_is_an_alias_as_well_and_comes_first_in_the_file(self):
        """Merged on the settings page, and then written into projects.ini, too."""
        doc = chosen()
        doc["projects"][0]["into"] = "p2"  # Fern, which comes first, into Moss
        self.assertEqual(self.shown("Moss = moss-app, Fern, fern-app\n", doc), (list(SHOWN), {"Moss"}))
        rows = {p["id"]: p for p in self.json("/api/settings")["settings"]["projects"]}
        self.assertEqual([(rows[i]["name"], rows[i]["now"]) for i in ("p1", "p2")], [("Fern", False), ("Moss", True)])

    def test_an_alias_that_becomes_a_project(self):
        self.assertEqual(self.shown("Fern =\nMoss =\n")[0], [2, 12])  # the others have pull requests there

    def test_a_merged_project_goes_with_the_one_it_is_in(self):
        doc = chosen()
        doc["projects"][2]["into"] = "p1"
        numbers, names = self.shown(INI.partition("\n")[2], doc)
        self.assertEqual((numbers, names), ([1, 2, 3, 4, 5, 6, 7, 9, 12, 13, 16, 17, 18, 19], {"Fern", "Moss"}))
        doc = chosen()
        doc["projects"][0]["into"] = "p3"
        self.assertEqual(self.shown(INI.partition("\n")[2], doc)[0], [3, 4])

    def test_all_shows_merged_projects_as_one(self):
        doc = chosen(active="all")
        doc["projects"][1]["into"] = "p1"
        numbers, names = self.shown(INI.partition("\n")[2], doc)
        self.assertEqual(len(numbers), ALL_ITEMS)
        self.assertNotIn("Moss", names)
        board = self.json("/api/board?name=Fern&closed=all")
        self.assertEqual({r["number"] for c in board["columns"].values() for r in c["items"]}, {1, 2, 3, 4, 9, 12, 13, 14, *range(16, 22)})

    def test_a_masked_name_is_never_recognised(self):
        doc = chosen()
        doc["projects"].append(project("p9", "[已遮蔽]", group="g1"))
        project_map = visible.ShownProjects(server.projects.ProjectMap({}), doc)
        with mock.patch.object(server.projects, "mask_text", lambda t: "[已遮蔽]"):
            self.assertEqual(project_map.shown_items([{"number": 1, "title": "x", "pr_refs": ["o/r#1"]}], {}, None), ([], {}))


class MergedTest(Site):
    def setUp(self):
        super().setUp()
        now = sync.now_ms()
        for patch in (mock.patch.object(sync, "now_ms", lambda: now), mock.patch.object(self.live, "look", lambda: None)):
            patch.start()
            self.addCleanup(patch.stop)

    def bodies(self):
        """All answers without the signs of news, which are others for any other settings."""
        with mock.patch.object(self.handler, "protocol_version", "HTTP/1.0"):
            return {p + q: self.ask(p + q)[2] for p, queries in ASKED.items() if p not in self.handler.POST for q in queries}

    def test_no_page_knows_that_projects_were_merged(self):
        """The answers are the same as when the other name was always an alias."""
        for active in ("v1", "all"):
            doc = chosen(active=active)
            doc["projects"][1]["into"] = "p1"
            self.settings.write(doc)
            self.put(self.ini, INI.encode())
            merged = self.bodies()
            doc["projects"][0]["names"] += doc["projects"].pop(1)["names"]
            self.settings.write(doc)
            self.put(self.ini, INI.replace("Moss = moss-app\n", "").replace("fern-app", "fern-app, Moss, moss-app").encode())
            self.assertEqual(merged, self.bodies(), active)
            self.assertFalse(json.loads(merged["/api/board?name=Moss&closed=all"])["found"])

    def test_the_old_name_is_no_part_of_a_short_title(self):
        """Fern is the beginning of the other name."""
        doc = chosen()
        doc["projects"].append(project("p5", "Fern Gully", group=None, into="p1"))
        self.settings.write(doc)
        self.put(self.ini, INI.encode() + b"Fern Gully =\n")
        conn = sqlite3.connect(self.db)
        with conn:
            conn.execute("UPDATE items SET title='Fern Gully - mend the gate' WHERE number=1")
        conn.close()
        wall = self.json("/api/wall")
        self.assertEqual([r["title"] for l in wall["lanes"] if l["name"] == "Fern" for r in l["cells"]["needs_you"]["items"]], ["mend the gate"])


class WriteTest(Site):
    def test_only_the_owner_can_read_the_file(self):
        self.put(self.settings.path, b"x")
        os.chmod(self.settings.path, 0o644)
        self.settings.write(chosen())
        self.assertEqual(os.stat(self.settings.path).st_mode & 0o777, 0o600)

    def test_a_link_is_replaced_and_never_followed(self):
        other = os.path.join(self.folder, "other")
        self.put(other, b"keep")
        os.symlink(other, self.settings.path)
        self.settings.write(chosen())
        with open(other, "rb") as f:
            self.assertEqual(f.read(), b"keep")
        self.assertFalse(os.path.islink(self.settings.path))

    def test_a_failure_leaves_the_old_file(self):
        self.settings.write(chosen())
        for name in ("fsync", "replace"):
            with mock.patch.object(settings.os, name, side_effect=OSError(28, "No space left on device")):
                with self.assertRaises(settings.SettingsError) as e:
                    self.settings.write(settings.defaults())
            self.assertEqual(e.exception.code, "settings_not_written")
            self.assertEqual(len(self.json("/api/view")["items"]), len(SHOWN))
        self.assertEqual([n for n in os.listdir(self.folder) if n.startswith("settings")], ["settings.json"])

    def test_what_a_killed_program_left_goes_with_the_next_save(self):
        other = os.path.join(self.folder, "other")
        for name in ("settings.json.writing-abc", "settings.json.backup", "settings.json.20261230", "other"):
            self.put(os.path.join(self.folder, name), b"keep")
        os.symlink(other, os.path.join(self.folder, "settings.json.writing-link"))
        self.settings.write(chosen())
        self.assertEqual(sorted(n for n in os.listdir(self.folder) if n.startswith("settings")),
                         ["settings.json", "settings.json.20261230", "settings.json.backup", "settings.json.writing-link"])
        with open(other, "rb") as f:
            self.assertEqual(f.read(), b"keep")

    def test_a_first_save_that_fails_is_as_if_there_was_none(self):
        with mock.patch.object(settings.os, "replace", side_effect=OSError(28, "No space left on device")):
            self.assertRaises(settings.SettingsError, self.settings.write, chosen())
        self.assertEqual(len(self.json("/api/view")["items"]), ALL_ITEMS)

    def test_an_older_version_can_go_on(self):
        """It knows neither the file nor the table."""
        self.settings.write(chosen())
        conn = sqlite3.connect(self.db)
        self.addCleanup(conn.close)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM items").fetchone()[0], ALL_ITEMS)


if __name__ == "__main__":
    unittest.main()
