"""What the settings page asks for and saves. Only this page may see it: it names what is hidden."""
import collections
import functools
import hashlib
import itertools

from . import metrics, projects, settings, store, sync, visible, wall
from .privacy import MASKED
from .projects import UNCATEGORIZED
from .settings import SettingsError


def _new_id(name, taken):
    for n in range(len(taken) + 1):
        ident = "p" + hashlib.sha256(("%d %s" % (n, name)).encode()).hexdigest()[:12]
        if ident not in taken:
            return ident


class Page:
    """The projects of one moment, matched with the settings."""

    def __init__(self, conn, state, projects_path):
        self.state, self.ini_error = state, None
        try:
            self._map = projects.load(projects_path)
        except projects.ProjectFileError as e:
            self._map, self.ini_error = projects.ProjectMap({}), e
        records = {p["id"]: p for p in state.doc["projects"]}
        self.rows = {p["id"]: dict(p, now=False, unsure=False) for p in state.doc["projects"]}  # {id: record}
        data = store.load_all(conn)
        self._synced = metrics.last_ok_sync(data)
        self.items = [] if self.ini_error else data["items"]
        self._events = data["events"]
        self._links = {} if self.ini_error else store.load_links(conn)
        self._load_content = functools.lru_cache(maxsize=None)(lambda number: store.load_item_content(conn, number))
        listed, self._idents = [], {}  # {name in lower case: id}
        in_items = [n for it in self.items for n in self._map.classify(it.get("title"), it.get("pr_refs"))]
        for name in dict.fromkeys(self._map.names + in_items):
            if name == UNCATEGORIZED or MASKED in name:
                continue
            record, names = visible.recognise(name, self._map, records), self._map.aliases(name)
            if record:
                row = self.rows[record["id"]]
                row.update(name=name, names=sorted(names.union(row["names"])), now=True)
                self._idents[name.lower()] = record["id"]
                continue
            if any(r["name"].lower() == name.lower() for r in listed):  # "App" and "app"
                continue
            # unsure: some of its names belong to a project in the settings
            unsure, ident = any(names.intersection(r["names"]) for r in records.values()), _new_id(name.lower(), self.rows)
            self.rows[ident] = {"id": ident, "name": name, "names": sorted(names), "group": None, "into": None,
                                "now": True, "unsure": unsure}
            listed.append(self.rows[ident])
            self._idents[name.lower()] = ident

    def data(self):
        """The settings for the page. base has to come back with a change."""
        doc, counted = {k: v for k, v in self.state.doc.items() if k not in ("version", "projects")}, self.count(self.state.doc)
        return {
            "base": self.state.stamp, "problem": self.state.problem and self.state.problem.data(),
            "project_error": self.ini_error and self.ini_error.data(),
            "left_out": counted["left_out"], "items": counted["projects"],
            "synced_at": self._synced and self._synced["finished_at"], "zone": metrics.local_zone(),
            "settings": dict(doc, projects=[{k: r[k] for k in ("id", "name", "group", "into", "now", "unsure")}
                                            for r in self._in_order()]),
        }

    def _in_order(self):
        """The rows in the order the owner made, or else in that of the project board where everything is shown.
        A merged project follows the one it is in, unless it has a place of its own. One in doubt is last: it
        has no place before it is decided what it is."""
        order = {ident: (n,) for n, ident in enumerate(self.state.doc["order"])}
        if not order:
            shown = visible.ShownProjects(self._map, dict(self.state.doc, active=settings.ALL))
            board = wall.build_wall({"items": self.items, "events": self._events}, sync.now_ms(), shown, closed="all")
            ids = [shown.id_of(p["name"], self._idents) for p in board["lanes"] + board["idle"]]
            order = {ident: (n,) for n, ident in enumerate(dict.fromkeys(filter(None, ids)))}  # 未分類 has none
            order.update({r["id"]: order[r["into"]] + (0,) for r in self.rows.values() if r["into"] in order})
        return sorted(self.rows.values(), key=lambda r: (r["unsure"], order.get(r["id"], (len(order),))))

    def count(self, doc, seen=None):
        """How many items each view shows and each project has with these settings, by the rules of the pages.
        left_out: how many comments and notes of these items a view does not show."""
        seen = seen or self._seen(doc)
        return {"views": {v: len(items) for v, (items, _) in seen.items()},
                "projects": collections.Counter(itertools.chain(*self._projects_of_items(doc).values())),
                "left_out": {v: sum(map(len, events.values())) for v, (_, events) in seen.items()}}

    def _seen(self, doc):
        """{view: ({numbers of its items}, {number: ids of the comments and notes it leaves out})}"""
        out = {}
        for view in [settings.ALL] + [v["id"] for v in doc["views"]]:
            shown = visible.ShownProjects(self._map, dict(doc, active=view))
            items, events = shown.shown_items(self.items, self._links, self._load_content) if shown.chosen else (self.items, {})
            out[view] = {it["number"] for it in items}, events
        return out

    def _projects_of_items(self, doc):
        """{number: ids of the projects of the item, merged ones as one}"""
        shown = visible.ShownProjects(self._map, doc)
        return {it["number"]: shown.ids(it, self._idents) for it in self.items}

    def compare(self, doc):
        """What the settings page says before a change is saved: count() before and after, and for each view in
        both how many items and how many comments and notes are more or less. shared: of the items that are more,
        those that were in two projects and are in one now."""
        before, after = self._seen(self.state.doc), self._seen(doc)
        was, now = self._projects_of_items(self.state.doc), self._projects_of_items(doc)
        changes = {}
        for view in before.keys() & after.keys():
            (old, old_out), (new, new_out) = before[view], after[view]
            notes = [{(n, e) for n in old & new for e in out.get(n, ())} for out in (old_out, new_out)]
            changes[view] = {"more": len(new - old), "less": len(old - new),
                             "shared": sum(len(now[n]) < len(was[n]) for n in new - old),
                             "notes_more": len(notes[0] - notes[1]), "notes_less": len(notes[1] - notes[0])}
        return {"before": self.count(self.state.doc, before), "after": self.count(doc, after), "changes": changes}

    def changed(self, sent):
        """The new settings from what the page sent: the same, but a project is only {id, group, into}.

        The names of the projects come from here, never from the page. A project the page did not know
        yet stays as it is.
        """
        doc = settings.check(dict(sent, version=settings.VERSION) if type(sent) is dict and "version" not in sent else None,
                             project_keys=("id", "group", "into"))
        given = {p["id"]: p for p in doc["projects"]}
        if set(given) - set(self.rows) or {p["id"] for p in self.state.doc["projects"]} - set(given):
            raise SettingsError("settings_changed")
        used = {p["into"] for p in given.values()} | {i for v in doc["views"] for i in v["hidden"]}
        records, confirmed = {}, []
        for ident, row in self.rows.items():
            p = given.get(ident) or {"group": None, "into": None}
            if row["unsure"]:
                if p["group"] is None and p["into"] is None and ident not in used:
                    continue  # nobody decided about it, so the settings keep what they know
                confirmed.append(ident)
            records[ident] = {"id": ident, "name": row["name"], "names": row["names"], "group": p["group"], "into": p["into"]}
        for ident in confirmed:  # now these names are of this project and of no other one
            mine = set(records[ident]["names"])
            for other in [r for r in records.values() if r["id"] != ident and mine.intersection(r["names"])]:
                other["names"] = [n for n in other["names"] if n not in mine]
                if other["name"].lower() in mine:
                    del records[other["id"]]
        for r in records.values():
            if r["into"] and r["into"] not in records:  # it was in a project that is another one now: ask again
                r["into"] = r["group"] = None
        for view in doc["views"]:
            view["hidden"] = [i for i in view["hidden"] if i in records]
        return dict(doc, projects=list(records.values()), order=[i for i in doc["order"] if i in records])


def save(owner_settings, connect, request):
    """Save what the page sent, {base, settings, start_over, try}. Raises SettingsError, and then nothing changed.

    With try it saves nothing and returns what would change, see Page.compare().
    """
    if type(request) is not dict or set(request) - {"start_over", "try"} != {"base", "settings"} \
            or type(request.get("try", False)) is not bool:  # else what was meant as a try would be saved
        raise SettingsError("settings_invalid", where="request")
    with owner_settings.only_writer():
        conn = connect()
        try:
            state = owner_settings.read(conn)
            # A file that cannot be used is only replaced when the owner said so.
            if request["base"] != state.stamp or bool(state.problem) != (request.get("start_over") is True):
                raise SettingsError("settings_changed")
            page = Page(conn, state, owner_settings.projects_path)
            doc = page.changed(request["settings"])
            if request.get("try") is True:
                return page.compare(doc)
            owner_settings.write(doc)
        finally:
            conn.close()


def remember_closed(owner_settings, connect, closed):
    """The active view keeps the range of closed items that was chosen on the project board. Without
    settings there is nothing to remember it in, and it holds until the page is left, as ever."""
    if closed not in settings.CLOSED:
        raise SettingsError("settings_invalid", where="closed")
    with owner_settings.only_writer():
        conn = connect()
        try:
            state = owner_settings.read(conn)
        finally:
            conn.close()
        if state.exists and not state.problem and state.view["closed"] != closed:
            state.view["closed"] = closed
            owner_settings.write(state.doc)
