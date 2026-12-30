"""Saving on the settings page: who may, what is accepted, and what becomes of the projects. Invented data."""
import json
import os
import socket
import sqlite3
import threading
from unittest import mock
from urllib.parse import quote

from dashboard import settings, sync
from tests.test_visible import ALL_ITEMS, INI, MARK, SHOWN, Site, chosen


class SaveSite(Site):
    def setUp(self):
        super().setUp()
        self.origin = "http://127.0.0.1:%d" % self.port

    def send(self, body, path="/api/settings", method="PUT", **headers):
        """(status, answer)"""
        sent = {"Origin": self.origin, "Content-Type": "application/json"}
        sent.update({k.replace("_", "-"): v for k, v in headers.items()})
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        status, _, answer = self.ask(path, method, data, {k: v for k, v in sent.items() if v is not None})
        return status, json.loads(answer)

    def page(self):
        """What the settings page has: the answer of the server, and the settings as the page sends them."""
        got = self.json("/api/settings")
        got["send"] = dict(got["settings"], projects=[{k: p[k] for k in ("id", "group", "into")} for p in got["settings"]["projects"]])
        return got

    def ids(self, got=None):
        return {p["name"]: p["id"] for p in (got or self.page())["settings"]["projects"]}

    def save(self, change, **more):
        got = self.page()
        change(got["send"], {p["id"]: p for p in got["send"]["projects"]}, self.ids(got))
        return self.send(dict({"base": got["base"], "settings": got["send"]}, **more))

    def numbers(self):
        return [i["number"] for i in self.json("/api/view")["items"]]

    def file(self):
        with open(self.settings.path, encoding="utf-8") as f:
            return json.load(f)

    def group_two(self, doc, rows, ids):
        """A view that shows Fern and Moss."""
        doc["groups"] = [{"id": "g1", "name": "One"}]
        for name in ("Fern", "Moss"):
            rows[ids[name]]["group"] = "g1"
        doc["views"] = [{"id": "v1", "name": "Mine", "groups": ["g1"], "hidden": [], "pictures": False, "recent": True, "closed": "30"}]
        doc["active"] = "v1"


class SaveTest(SaveSite):
    def test_from_nothing_to_a_view(self):
        before = self.page()
        self.assertEqual((before["problem"], before["settings"]["active"], before["settings"]["views"]), (None, "all", []))
        self.assertFalse(os.path.exists(self.settings.path))  # looking saves nothing
        status, answer = self.save(self.group_two)
        self.assertEqual(status, 200, answer)
        self.assertEqual(self.numbers(), list(SHOWN))
        self.assertEqual({p["name"]: p["names"] for p in self.file()["projects"]}["Fern"], ["fern", "fern-app"])
        self.assertIn(MARK + "new", self.ids())  # a project that only a pull request names
        self.assertNotEqual(answer["base"], before["base"])

    def test_two_tabs(self):
        """The second one does not silently undo what the first one saved."""
        first, second = self.page(), self.page()
        self.assertEqual(self.save(self.group_two)[0], 200)
        kept = self.file()
        self.assertEqual(self.send({"base": second["base"], "settings": second["send"]}), (409, {"error": {"code": "settings_changed"}}))
        self.assertEqual(self.file(), kept)
        self.assertEqual(first["base"], second["base"])

    def test_two_at_the_same_moment(self):
        got, results = self.page(), []
        threads = [threading.Thread(target=lambda: results.append(self.send({"base": got["base"], "settings": got["send"]})[0]))
                   for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(results), [200] + [409] * 7)

    def test_projects_ini_changed_while_the_page_was_open(self):
        self.save(self.group_two)
        got = self.page()
        self.put(self.ini, b"[projects]\nBracken = fern-app\nMoss = moss-app\n")
        self.assertEqual(self.send({"base": got["base"], "settings": got["send"]})[0], 409)
        self.assertEqual(self.numbers(), [2, 3, 4])

    def test_a_try_saves_nothing(self):
        got = self.page()
        ids = self.ids(got)
        self.group_two(got["send"], {p["id"]: p for p in got["send"]["projects"]}, ids)
        status, answer = self.send({"base": got["base"], "settings": got["send"], "try": True})
        self.assertEqual((status, answer["after"]["views"]), (200, {"all": ALL_ITEMS, "v1": len(SHOWN)}))
        self.assertEqual(answer["before"]["views"], {"all": ALL_ITEMS})
        self.assertEqual(answer["after"]["projects"][ids["Fern"]], 11)  # 1, 2, 9, 12, 13 and 16 to 21
        self.assertFalse(os.path.exists(self.settings.path))

    def test_all_can_be_chosen_while_projects_ini_is_broken(self):
        self.save(self.group_two)
        self.put(self.ini, b"[projects]\n broken\n")
        self.assertEqual(self.ask("/api/view")[0], 503)
        self.assertEqual(self.save(lambda doc, *_: doc.update(active="all"))[0], 200)
        self.assertEqual(len(self.numbers()), ALL_ITEMS)
        self.put(self.ini, INI.encode())
        self.save(lambda doc, *_: doc.update(active="v1"))
        self.assertEqual(self.numbers(), list(SHOWN))

    def test_a_try_is_true_or_false_and_nothing_else(self):
        """Else a page that means a try would save."""
        for value in (1, 0, "true", "", None, [], {}):
            self.assertEqual(self.save(self.group_two, **{"try": value}), (400, {"error": {"code": "settings_invalid", "where": "request"}}), value)
            self.assertFalse(os.path.exists(self.settings.path))
        self.assertEqual(self.save(self.group_two, **{"try": False})[0], 200)
        self.assertEqual(self.file()["active"], "v1")

    def test_a_damaged_file_is_replaced_only_on_purpose(self):
        self.save(self.group_two)
        self.put(self.settings.path, b'{\n "active": all')
        got = self.page()
        self.assertEqual(got["problem"], {"code": "settings_syntax", "line": 2})
        self.assertEqual(self.send({"base": got["base"], "settings": got["send"]})[0], 409)
        self.assertEqual(self.ask("/api/view")[0], 503)
        self.assertEqual(self.send({"base": got["base"], "settings": got["send"], "start_over": True})[0], 200)
        self.assertEqual(len(self.numbers()), ALL_ITEMS)

    def test_the_range_of_closed_items_belongs_to_the_view(self):
        def send(value):
            return self.send({"closed": value}, "/api/closed", "POST")
        self.assertEqual(send("all"), (200, {}))
        self.assertFalse(os.path.exists(self.settings.path))  # without settings nothing is kept
        self.save(self.group_two)
        self.assertEqual(self.json("/api/wall")["closed"], "30")
        self.assertEqual(send("all"), (200, {}))
        self.assertEqual((self.json("/api/wall")["closed"], self.file()["all"]["closed"]), ("all", "7"))
        self.assertEqual(send("5"), (404, {"error": {"code": "not_found"}}))
        self.assertEqual(self.json("/api/wall?closed=7")["closed"], "7")


    def test_remembering_the_range_never_speaks_of_settings(self):
        """The project board asks for it, and nobody should learn there that there are any."""
        self.save(self.group_two)
        self.assertEqual(self.send({"closed": "7"}, "/api/closed", "POST", Origin="http://other"), (403, {"error": {"code": "other_site"}}))
        self.assertEqual(self.send(b"{", "/api/closed", "POST"), (404, {"error": {"code": "not_found"}}))
        with mock.patch.object(settings.os, "replace", side_effect=OSError(28, "No space left on device")):
            self.assertEqual(self.send({"closed": "7"}, "/api/closed", "POST"), (503, {"error": {"code": "data_not_read"}}))


class DecideTest(SaveSite):
    """What saving does to projects that are not recognised."""

    def setUp(self):
        super().setUp()
        self.settings.write(chosen())

    def test_switching_a_view_decides_nothing(self):
        """Fern has an alias of a hidden project now. Saving something else must not make that valid."""
        self.put(self.ini, ("[projects]\nFern = fern-app, %srepo\nMoss = moss-app\n" % MARK).encode())
        self.assertEqual(self.numbers(), [3, 4])
        for active in ("all", "v1"):
            self.assertEqual(self.save(lambda doc, rows, ids: doc.update(active=active))[0], 200)
        self.assertEqual(self.numbers(), [3, 4])
        self.put(self.ini, INI.encode())
        self.assertEqual(self.numbers(), list(SHOWN))  # and what was known is not lost

    def test_putting_it_into_a_group_does(self):
        self.put(self.ini, ("[projects]\nFern = fern-app, %srepo\nMoss = moss-app\n" % MARK).encode())
        row = next(p for p in self.page()["settings"]["projects"] if p["name"] == "Fern" and p["now"])
        self.assertTrue(row["unsure"])
        self.assertEqual(self.save(lambda doc, rows, ids: rows[row["id"]].update(group="g1"))[0], 200)
        self.assertIn(1, self.numbers())
        self.assertNotIn(9, self.numbers())  # still names the hidden project
        owners = [p["name"] for p in self.file()["projects"] if MARK.lower() + "repo" in p["names"]]
        self.assertEqual(owners, ["Fern"])

    def test_a_new_name_is_learned_with_the_next_save(self):
        self.put(self.ini, b"[projects]\nBracken = Fern, fern-app\nMoss = moss-app\n")
        self.save(lambda *_: None)
        self.put(self.ini, b"[projects]\nBracken = fern-app\nMoss = moss-app\n")
        self.assertIn(3, self.numbers())
        self.assertEqual({p["id"]: p["name"] for p in self.file()["projects"]}["p1"], "Bracken")

    def test_no_project_is_forgotten_silently(self):
        got = self.page()
        got["send"]["projects"].pop(0)
        self.assertEqual(self.send({"base": got["base"], "settings": got["send"]})[0], 409)

    def test_saving_works_while_projects_ini_is_broken(self):
        self.put(self.ini, b"broken")
        self.assertEqual(self.page()["project_error"]["code"], "ini_no_section")
        self.assertEqual(self.save(lambda doc, rows, ids: doc.update(active="all"))[0], 200)
        self.assertEqual(self.file()["projects"], chosen()["projects"])


class PreviewTest(SaveSite):
    """What the page says before two projects are merged or separated is what is there afterwards."""

    def setUp(self):
        super().setUp()
        self.settings.write(chosen())

    def seen(self):
        """What the pages show in the view: numbers of the items, and of the comments and notes of each."""
        numbers = self.numbers()
        return set(numbers), {(n, e["id"]) for n in numbers for e in self.json("/api/item/%d" % n)["events"] if e["text"]}

    def assert_as_said(self, change):
        before, answer = self.seen(), self.save(change, **{"try": True})[1]
        self.assertEqual(before, self.seen())  # nothing happened yet
        self.assertEqual(self.save(change)[0], 200)
        after, said = self.seen(), answer["changes"]["v1"]
        both = before[0] & after[0]
        self.assertEqual((said["more"], said["less"]), (len(after[0] - before[0]), len(before[0] - after[0])))
        self.assertEqual(said["notes_more"] - said["notes_less"], sum(n in both for n, _ in after[1]) - sum(n in both for n, _ in before[1]))
        self.assertEqual(answer["after"]["views"]["v1"], len(after[0]))
        self.assertEqual({k: v for k, v in answer["after"]["projects"].items() if v}, self.page()["items"])
        for ident, n in answer["after"]["projects"].items():
            name = next(p["name"] for p in self.page()["settings"]["projects"] if p["id"] == ident)
            self.doc_of_all(name, n)
        return answer

    def doc_of_all(self, name, n):
        """The project has n items on the page of one project, where everything is shown."""
        with open(self.settings.path, "rb") as f:
            kept = f.read()
        self.settings.write(dict(json.loads(kept), active="all"))
        columns = self.json("/api/board?closed=all&name=" + quote(name))["columns"]
        self.settings.write(json.loads(kept))
        self.assertEqual(sum(c["count"] for c in columns.values()), n, name)

    def test_merging_what_is_hidden_into_what_is_shown(self):
        def change(doc, rows, ids):
            rows["p3"]["into"] = "p1"
        conn = sqlite3.connect(self.db)
        with conn:
            conn.execute("UPDATE events SET text=? WHERE event_id='c4'", ("As in %sproject" % MARK,))
        conn.close()
        answer = self.assert_as_said(change)
        self.assertEqual(answer["changes"]["v1"], {"more": 9, "less": 0, "shared": 1, "notes_more": 1, "notes_less": 0})  # 9
        self.assertEqual(answer["changes"]["all"], {"more": 0, "less": 0, "shared": 0, "notes_more": 0, "notes_less": 0})
        count = lambda when, ident: answer[when]["projects"][ident]
        self.assertEqual(count("before", "p1") + count("before", "p3") - count("after", "p1"), 1)  # 9 names both
        self.assertNotIn("p3", answer["after"]["projects"])

    def test_merging_what_is_shown_into_what_is_hidden(self):
        answer = self.assert_as_said(lambda doc, rows, ids: rows["p2"].update(into="p3"))
        self.assertEqual(answer["changes"]["v1"]["less"], 3)  # 2, 3 and 4

    def test_separating_brings_back_the_group_and_what_was_hidden(self):
        before = self.file()
        self.save(lambda doc, rows, ids: rows["p4"].update(into="p1"))
        self.assertIn(8, self.numbers())
        answer = self.assert_as_said(lambda doc, rows, ids: rows["p4"].update(into=None))
        self.assertEqual(answer["changes"]["v1"]["less"], 2)  # 8 and 15
        self.assertEqual((self.numbers(), self.file()["views"]), (list(SHOWN), before["views"]))
        self.assertEqual({p["id"]: p["group"] for p in self.file()["projects"]}["p4"], "g1")

    def test_a_project_that_was_never_saved_is_counted(self):
        """Only pull requests name it, so the settings do not know it yet."""
        ident = self.ids()[MARK + "new"]
        self.assertEqual(self.page()["items"][ident], 1)
        answer = self.assert_as_said(lambda doc, rows, ids: rows[ident].update(into="p1"))
        self.assertEqual((answer["before"]["projects"][ident], answer["changes"]["v1"]["more"]), (1, 2))  # 11, and 14 with a pull request there

    def test_one_in_doubt_is_counted_too(self):
        self.put(self.ini, INI.replace("Moss = moss-app", "Moss = moss-app, fern-app").replace("Fern = fern-app", "Fern =").encode())
        row = next(p for p in self.page()["settings"]["projects"] if p["name"] == "Moss" and p["now"])
        self.assertTrue(self.page()["items"][row["id"]])
        self.assert_as_said(lambda doc, rows, ids: rows["p1"].update(into=row["id"]))

    def test_what_was_merged_goes_along(self):
        self.save(lambda doc, rows, ids: rows["p2"].update(into="p1"))
        def change(doc, rows, ids):
            rows["p2"]["into"] = rows["p1"]["into"] = "p3"
        self.assertEqual(self.save(change)[0], 200)
        self.assertEqual(self.numbers(), [])  # that one is hidden
        self.save(lambda doc, rows, ids: rows["p2"].update(into=None))
        self.assertEqual(self.numbers(), [3, 4])

    def test_a_deleted_group_hides_its_projects(self):
        def change(doc, rows, ids):
            doc["groups"], doc["views"][0]["groups"] = [], []
            for row in rows.values():
                row["group"] = None
        self.assertEqual(self.save(change)[0], 200)
        self.assertEqual(self.numbers(), [])


class OrderTest(SaveSite):
    def setUp(self):
        super().setUp()
        self.settings.write(chosen(active="all"))

    def listed(self):
        """The names on the settings page that the project board can have, too."""
        return [p["name"] for p in self.page()["settings"]["projects"] if p["into"] is None and p["now"]]

    def board(self):
        wall = self.json("/api/wall?closed=all")
        self.assertEqual([l["open"] > 0 for l in wall["lanes"]], sorted((l["open"] > 0 for l in wall["lanes"]), reverse=True))
        return [l["name"] for l in wall["lanes"]], [p["name"] for p in wall["idle"]]

    def put_first(self, *names):
        """As the page does it: the whole order, with some projects taken to the front."""
        def change(doc, rows, ids):
            first = [ids[n] for n in names]
            doc["order"] = first + [i for i in rows if i not in first]
        self.assertEqual(self.save(change)[0], 200)

    def test_the_list_begins_with_the_order_of_the_board(self):
        lanes, idle = self.board()
        self.assertEqual(self.listed(), [n for n in lanes + idle if n != "未分類"])
        self.assertNotEqual(self.listed(), sorted(self.listed()))
        self.assertEqual(self.page()["settings"]["order"], [])

    def test_what_the_page_shows_is_what_the_board_shows(self):
        self.put_first(MARK + "merged", "Moss", MARK + "new")
        listed, (lanes, idle) = self.listed(), self.board()
        self.assertEqual(listed[:3], [MARK + "merged", "Moss", MARK + "new"])
        for part in (lanes, idle):  # those with open items first, and each part in the order of the list
            self.assertEqual([n for n in part if n != "未分類"], [n for n in listed if n in part])
        self.assertEqual((lanes[0], lanes[-1], idle), ("Moss", "未分類", [MARK + "merged"]))

    def test_the_view_decides_who_is_there_and_not_in_which_order(self):
        self.put_first(MARK + "project", "Moss", "Fern")
        self.save(lambda doc, rows, ids: doc.update(active="v1"))
        self.assertEqual(self.board(), (["Moss", "Fern"], []))
        self.put_first("Fern", "Moss")
        self.assertEqual(self.board()[0], ["Fern", "Moss"])

    def test_a_project_that_comes_later_is_last(self):
        self.put_first("Moss")
        self.put(self.ini, (INI + "Aaa = ten\n").encode())
        self.assertEqual(self.listed()[-1], "Aaa")
        self.assertEqual([n for n in self.board()[0] if n != "未分類"][-1], "Aaa")
        self.save(lambda doc, *_: doc.update(active="all"))  # and stays there when it is stored
        self.assertEqual(self.listed()[-1], "Aaa")

    def test_a_merged_project_keeps_its_place(self):
        self.put_first("Moss", MARK + "project", "Fern")
        before = self.listed()
        self.save(lambda doc, rows, ids: rows["p2"].update(into="p1"))
        self.assertEqual(self.listed(), before[1:])
        self.assertEqual([n for n in self.board()[0] if n in before], [n for n in before[1:] if n in self.board()[0]])
        self.save(lambda doc, rows, ids: rows["p2"].update(into=None))
        self.assertEqual(self.listed(), before)

    def test_back_to_the_automatic_order_changes_nothing_else(self):
        def other_things(doc, rows, ids):
            rows["p2"].update(into="p1")
            doc.update(active="v1")
            doc["views"][0].update(hidden=["p3", "p4"], pictures=False, closed="all")
        now = sync.now_ms()
        with mock.patch.object(sync, "now_ms", lambda: now):
            self.save(other_things)
            seen = lambda: (self.file(), self.listed(), [self.ask(p)[2] for p in ("/api/view", "/api/wall", "/api/board?name=Fern", "/api/item/1")])
            before = seen()
            self.put_first(MARK + "merged", MARK + "new")
            self.assertEqual((self.file()["order"][0], dict(self.file(), order=[])), ("p4", before[0]))
            self.assertNotEqual(self.listed(), before[1])
            self.assertEqual(self.save(lambda doc, *_: doc.update(order=[]))[0], 200)
            self.assertEqual(seen(), before)

    def test_merged_before_there_was_an_order(self):
        self.save(lambda doc, rows, ids: rows["p2"].update(into="p1"))
        ids = [p["id"] for p in self.page()["settings"]["projects"]]
        self.assertEqual(ids.index("p2"), ids.index("p1") + 1)

    def test_one_in_doubt_is_last(self):
        self.put(self.ini, INI.replace("fern-app", "fern-app, moss").replace("Moss = moss-app\n", "").encode())
        for change in (lambda: None, lambda: self.put_first(MARK + "merged")):
            change()
            flags = [p["unsure"] for p in self.page()["settings"]["projects"]]
            self.assertEqual((flags, any(flags), all(flags)), (sorted(flags), True, False))

    def test_no_other_page_tells_the_place_of_a_hidden_project(self):
        """The answers do not change when only hidden projects move, come or go."""
        now = sync.now_ms()
        with mock.patch.object(sync, "now_ms", lambda: now):
            found = []
            for order in (["p1", "p2", "p3", "p4"], ["p3", "p1", "p4", "p2"], ["p4", "p3", "p1", "p2"], ["p1", "p2"]):
                self.settings.write(chosen(order=order))
                found.append([self.ask(p)[2] for p in ("/api/view", "/api/wall", "/api/wall?closed=all", "/api/board?name=Fern", "/api/item/1", "/api/item/5")])
        for other in found[1:]:
            self.assertEqual(found[0], other)


class RefusedTest(SaveSite):
    def assert_refused(self, status, body, **headers):
        self.assertEqual(self.send(body, **headers)[0], status, headers or body)
        self.assertFalse(os.path.exists(self.settings.path))

    def test_only_a_page_of_this_address(self):
        got = self.page()
        body = {"base": got["base"], "settings": got["send"]}
        for headers in ({"Origin": None}, {"Origin": "http://evil.example"}, {"Origin": "null"},
                        {"Origin": "http://localhost:%d" % self.port}, {"Host": "evil.example"},
                        {"Sec_Fetch_Site": "cross-site"}, {"Sec_Fetch_Site": "same-site"},
                        {"Content_Type": "text/plain"}, {"Content_Type": "application/x-www-form-urlencoded"}, {"Content_Type": None}):
            self.assert_refused(403, body, **headers)
        self.assertEqual(self.ask("/api/settings", "POST", b"{}", {"Origin": self.origin})[0], 404)
        self.assertEqual(self.send(body)[0], 200)

    def test_the_size(self):
        for length in ("-1", "x", str(settings.MAX_BYTES + 1), "9" * 30, "٣"):  # only announced, never read
            with socket.create_connection(("127.0.0.1", self.port), timeout=5) as s:
                s.sendall(("PUT /api/settings HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nOrigin: %s\r\nContent-Type: application/json\r\n"
                           "Content-Length: %s\r\n\r\n" % (self.port, self.origin, length)).encode())
                self.assertIn(b" 403 ", s.recv(100), length)

    def test_every_value_is_checked(self):
        def view(**k):
            return dict({"id": "v1", "name": "V", "groups": [], "hidden": [], "pictures": True, "recent": True, "closed": "7"}, **k)
        long, group = "x" * (settings.MAX_NAME + 1), {"id": "g1", "name": "G"}
        for change in ({"active": "v1"}, {"active": None}, {"version": 1}, {"more": 1}, {"groups": {}}, {"views": [view(id="all")]},
                       {"groups": [group, dict(group, id="g2", name="g")]}, {"groups": [group, group]}, {"groups": [dict(group, id="../x")]},
                       *({"groups": [dict(group, name=n)]} for n in ("", " a", long, "a\nb", "a\u202eb", "\ud800", 5, None, "e\u0301")),
                       *({"views": [view(**k)]} for k in ({"groups": ["g9"]}, {"hidden": ["p9"]}, {"hidden": [[]]}, {"pictures": 1},
                                                          {"closed": "8"}, {"closed": []}, {"name": "x", "path": "/tmp/x"})),
                       {"views": [view(id="v%d" % n, name=str(n)) for n in range(settings.MAX_VIEWS + 1)]},
                       {"order": ["p9"]}, {"order": "x"}, {"all": {"pictures": True}}, {"projects": None}):
            got = self.page()
            self.assert_refused(400, {"base": got["base"], "settings": dict(got["send"], **change)})
        got = self.page()
        for n, (key, value) in enumerate((("group", "g9"), ("into", "p9"), ("into", got["send"]["projects"][0]["id"]), ("name", "x"))):
            rows = [dict(p) for p in got["send"]["projects"]]
            rows[0][key] = value
            self.assert_refused(400, {"base": got["base"], "settings": dict(got["send"], projects=rows)})
        for body in (b"", b"[]", b"{", b"\xff", b'{"base": NaN}', b"[" * 100000, b'{"base": "a", "base": "b", "settings": {}}'):
            self.assert_refused(400, body)

    def test_no_circle_of_merged_projects(self):
        got = self.page()
        a, b, c = [p["id"] for p in got["send"]["projects"]][:3]
        for into in ({a: b, b: a}, {a: b, b: c}):
            rows = [dict(p, into=into.get(p["id"])) for p in got["send"]["projects"]]
            self.assert_refused(400, {"base": got["base"], "settings": dict(got["send"], projects=rows)})

    def test_the_log_names_nothing(self):
        self.save(self.group_two)
        self.put(self.settings.path, b"broken " + MARK.encode())
        self.ask("/api/view"), self.ask("/api/settings"), self.send(b"{")
        self.assertIn("settings_syntax", repr(self.logged))
        for word in (MARK, "Mine", "One", "Fern"):
            self.assertNotIn(word, repr(self.logged))
