"""What the pages may know. Everything a page can ask for is built from what comes out of here.

First the projects are found and merged, then the items are filtered, and only what is left is counted,
sorted and drawn. In a view of the owner's own an item is there only when every project it belongs to
is recognised and shown. In doubt it is hidden.
"""
import hmac
import itertools
import json
import os
import re

from . import messages, metrics, names, pictures, projects, store
from .privacy import MASKED, mask_title
from .settings import ALL

# Trouble with Orca that says nothing about an item, a bot or a project.
_PLAIN = {"orca_missing", "orca_not_run", "orca_timeout", "orca_failed", "orca_not_json", "orca_error", "orca_odd",
          "sync_running", "db_not_written"}
_SECRET = os.urandom(32)
# What a command in such an error may say. The name of a bot can stand after these.
_WORDS = {"bot", "list", "chats", "item", "show", "worktree", "ps", "orchestration", "inbox", "worker-list"}


class CannotShow(Exception):
    """The settings cannot be used, so nobody knows what may be shown. The pages get no reason."""


def recognise(name, project_map, records):
    """The record in the settings for a project as the titles and projects.ini name it now, or None.

    It has to have the name of the record among its own names, and none of them may belong to a record
    of another project. So a new name counts only while the old one is still an alias, and an alias that
    moved from one project to another makes nobody visible.
    """
    if MASKED in name:  # what stood there is not known, so several projects can look like this
        return None
    names = project_map.aliases(name)
    found = [r for r in records.values() if names.intersection(r["names"])]
    # one that was merged into another is named by that one, wherever it stands in the settings
    own = next((r for r in sorted(found, key=lambda r: r["into"] is not None) if r["name"].lower() in names), None)
    return own if own and len({r["into"] or r["id"] for r in found}) == 1 else None


def repository(address):
    """The repository of an address on GitHub, as "owner/name#0" like that of a pull request, or None."""
    m = re.match(r"https?://(?:www\.)?github\.com/([\w.\-]+)/([\w.\-]+)", address or "", re.I)
    return m and "%s/%s#0" % (m.group(1), re.sub(r"\.git\Z", "", m.group(2)))


class ShownProjects:
    """The projects for the pages. Works like projects.ProjectMap, with merged projects as one."""

    def __init__(self, project_map, doc):
        self._map, self._records = project_map, {p["id"]: p for p in doc["projects"]}
        view = next((v for v in doc["views"] if v["id"] == doc["active"]), None)
        self.chosen = view is not None  # only some projects are shown
        self._groups, self._hidden = (set(view["groups"]), set(view["hidden"])) if view else (set(), set())
        self._known = {}
        self._order = {ident: n for n, ident in enumerate(doc["order"])}
        self._came = {ident: n for n, ident in enumerate(self._records)}
        self._listed = {name: n for n, name in enumerate(project_map.names)}

    def _look_up(self, name):
        """(name to show, record or None) of a project as the titles and projects.ini name it."""
        if name not in self._known:
            record, shown = recognise(name, self._map, self._records), name
            if record and record["into"]:
                record = self._records[record["into"]]
                shown = self._map.owner(record["name"])
                if shown is None:  # not in projects.ini
                    shown = record["name"]
                elif recognise(shown, self._map, self._records) is not record:
                    record, shown = None, name
            self._known[name] = shown, record
        return self._known[name]

    def _is_shown(self, name):
        record = self._look_up(name)[1]
        return not self.chosen or bool(record and record["group"] in self._groups and record["id"] not in self._hidden)

    @property
    def names(self):
        return list(dict.fromkeys(self._look_up(n)[0] for n in self._map.names if self._is_shown(n)))

    def classify(self, title, pr_refs=()):
        return list(dict.fromkeys(self._look_up(n)[0] for n in self._map.classify(title, pr_refs)))

    def short_title(self, title, project):
        """As ProjectMap.short_title. A title names a merged project as it was called before."""
        name = next((n for n in self._map.classify(title) if self._look_up(n)[0] == project), project)
        return self._map.short_title(title, name)

    def id_of(self, name, others):
        """The id of a project. others: {name in lower case: id} for those the settings do not recognise."""
        record = self._look_up(name)[1]
        return record["id"] if record else others.get(name.lower())

    def ids(self, item, others):
        """The ids of the projects of an item."""
        return {self.id_of(n, others) for n in self._map.classify(item.get("title"), item.get("pr_refs"))} - {None}

    @property
    def place(self):
        """What to sort the names of projects by when the owner put them in an order, else None. New ones come
        after all others, in the order in which they came."""
        return self._place if self._order else None

    def _place(self, name):
        record = self._look_up(name)[1]
        if not record:
            return 2, self._listed.get(name, len(self._listed))
        return (0, self._order[record["id"]]) if record["id"] in self._order else (1, self._came[record["id"]])

    def shown_items(self, items, links, load_content):
        """(the items that may be seen, {number: ids of their events that name a project that is not shown})

        All projects of such an item are shown, every pull request and address is in the repository of a
        project that is shown, and neither the title nor a link nor what _events_to_hide() says names another
        project. A name that only the settings still know counts, too.

        links: {number: [label or address]}. load_content(number): as store.load_item_content.
        """
        found = {it["number"]: self._map.classify(it.get("title"), it.get("pr_refs")) for it in items}
        known = {n: self._is_shown(p) for p in self._map.names for n in self._map.aliases(p)}
        # A name that is not in projects.ini now goes with the projects in the settings that had it, as these are
        # called now, and with the repository that is called so. It is shown only when all of them are.
        others = {}
        for n, project in itertools.chain(((n, self._map.owner(r["name"]) or r["name"]) for r in self._records.values() for n in r["names"]),
                                          ((n, n) for n in itertools.chain(*found.values()))):
            if n.lower() not in known and n != projects.UNCATEGORIZED:
                others.setdefault(n.lower(), []).append(self._is_shown(project))
        known.update({n: all(yes) for n, yes in others.items()})
        shown, hidden = ([names.Name(n) for n, yes in known.items() if yes is wanted] for wanted in (True, False))
        folders, left_out = names.common_folders(links, found), {}
        clean = names.without_anywhere(folders)

        def names_hidden(texts):
            return names.mentions([clean(t) for t in texts if t], hidden, shown)

        def may_be_seen(it):
            places = links.get(it["number"], [])
            repos = self._map.of_repos([*(it.get("pr_refs") or ()), *filter(None, map(repository, places))])
            if not all(self._is_shown(n) for n in found[it["number"]] + repos) or names.mentions(
                    [mask_title(it.get("title")), *(names.without(folders, p) for p in places)], hidden, shown):
                return False
            events = _events_to_hide(it, load_content(it["number"]), names_hidden)
            if events:
                left_out[it["number"]] = events
            return events is not None

        return [it for it in items if may_be_seen(it)], left_out


def _events_to_hide(item, content, names_hidden):
    """The ids of the comments and notes that name a project that is not shown, with the names of their pictures.
    None when the description, the done-means or the question that waits for the owner does: then the item is hidden."""
    about = [content["description"], content["done_means"]]
    said = {e["id"]: [pictures.names_only(e["text"]), *(i.get("name") for i in e["images"] or ())] for e in content["events"]}
    if not names_hidden(about + [t for texts in said.values() for t in texts]):  # one look, and mostly the only one
        return set()
    found = {ident for ident, texts in said.items() if names_hidden(texts)}
    asked_at = item.get("status") == "needs_you" and next(  # as board.question_to_owner
        (e["at"] for e in reversed(content["events"]) if e["to_status"] == "needs_you"), False)
    asked = {e["id"] for e in content["events"] if e["kind"] == "commented" and e["at"] == asked_at}
    return None if names_hidden(about) or found & asked else found


def _without(events, left_out, ident, text):
    """The events of an item without what left_out names. A change of the status stays and has no note; a comment
    is not there, and neither is a new note on the same status, which is nothing else than its note."""
    return [dict(e, **{text: None}) if e[ident] in left_out else e for e in events
            if e[ident] not in left_out or metrics.entered_status(e)]


def _plain_error(text):
    """The error of a sync without the number of an item or the name of a bot."""
    out = []
    for p in messages.from_text(text) or []:
        if p["code"] in _PLAIN:
            p = {k: v for k, v in p.items() if k in ("code", "exit", "path", "reason", "command")}
            if "command" in p:
                p["command"] = " ".join(itertools.takewhile(_WORDS.__contains__, str(p["command"]).split()))
        else:
            p = {"code": "data_not_read"}
        if p not in out:
            out.append(p)
    return json.dumps(out) if out else None


def mixed(*parts):
    """A sign of change that tells nothing about parts: only this run of the program can make it again."""
    return hmac.new(_SECRET, " ".join(map(str, parts)).encode(), "sha256").hexdigest()[:16]


class Seen:
    """The part of the database that the active view shows. chosen: only some projects are shown."""

    def __init__(self, conn, state, projects_path):
        if state.problem:
            raise CannotShow
        self._conn, self.view, self.project_error = conn, state.view, None
        try:
            self.project_map = projects.load(projects_path)
        except projects.ProjectFileError as e:
            if state.doc["active"] != ALL:  # no project can be recognised, and the message names some
                raise CannotShow
            self.project_map, self.project_error = None, e
        self._mixed = state.stamp if state.exists else None
        # whether projects.ini names any project, shown or not
        self.has_project_file = bool(self.project_map and self.project_map.names)
        if self.project_map and state.exists:
            self.project_map = ShownProjects(self.project_map, state.doc)
        self.chosen = state.doc["active"] != ALL
        self._data, self._left_out = None, {}

    @property
    def place(self):
        """ShownProjects.place, or None without settings."""
        return getattr(self.project_map, "place", None)

    @property
    def data(self):
        """store.load_all() without anything of what is hidden, so nobody can count it."""
        if self._data is None:
            data = store.load_all(self._conn)
            if self.chosen:
                data["gone"] = metrics.missing_items(data["items"])
                data["items"], self._left_out = self.project_map.shown_items(
                    data["items"], store.load_links(self._conn), lambda n: store.load_item_content(self._conn, n))
                numbers, bots = {it["number"] for it in data["items"]}, {it.get("bot") for it in data["items"]}
                data["events"] = {n: e for n, e in data["events"].items() if n in numbers}
                for it in data["items"]:
                    if it["number"] in self._left_out:
                        self._leave_out_events(it, data["events"])
                data["bots"] = [b for b in data["bots"] if b in bots]
                data["bots_now"] = [b for b in data["bots_now"] if b in bots]
                data["messages"] = []  # nothing says which project a message is about
                data["syncs"] = [dict(s, error=_plain_error(s["error"])) for s in data["syncs"]]
            # a path becomes a name, and without pictures nothing
            clean = pictures.names_only if self.view["pictures"] else pictures.none_in
            for e in itertools.chain(*data["events"].values()):
                e["note"] = clean(e["note"])
            if not self.view["pictures"]:
                for it in data["items"]:
                    it["title"] = clean(it["title"])
            self._data = data
        return self._data

    def _leave_out_events(self, item, events):
        """Also from the times that Orca gives for the item, which may be those of an event that is not there now."""
        n, before = item["number"], events[item["number"]]
        events[n] = _without(before, self._left_out[n], "event_id", "note")
        if len(events[n]) < len(before):
            item["last_activity_at"] = item["updated_at"] = max(
                (e["at"] for e in events[n] if e["at"] is not None), default=item["created_at"])

    def content(self, number):
        """What is stored about an item, or None when there is nothing to show. The texts of an item and its
        pictures both come through here."""
        if self.chosen and not any(it["number"] == number for it in self.data["items"]):
            return None
        content = store.load_item_content(self._conn, number)
        if content and number in self._left_out:
            content["events"] = _without(content["events"], self._left_out[number], "id", "text")
        if content and not self.view["pictures"]:  # first, while the name of a file still stands in its folder
            content = pictures.leave_out(content)
        for e in content["events"] if content else ():
            e["text"] = pictures.names_only(e["text"])
        return content

    def has_bot(self, name):
        return any(it.get("bot") == name for it in self.data["items"]) if self.chosen else store.is_bot(self._conn, name)

    def live_state(self, live):
        """live.Live.state(). With settings its two signs of news also change with these, and say nothing about
        how much there is or happens: they are mixed with a value that only this run of the program knows."""
        state = live.state(self._conn)
        if self._mixed:
            for k in ("data", "live"):
                state[k] = mixed(k, state[k], self._mixed)
        return state

    def live_error(self, data):
        """As _plain_error, for what live.Live met."""
        return messages.from_text(_plain_error(json.dumps([data])))[0] if data and self.chosen else data
