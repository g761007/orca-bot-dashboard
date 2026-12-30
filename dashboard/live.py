"""What the project board knows between two full syncs: who is working, on what kind of step, and how
many questions wait for the owner.

Orca has no event to wait for. So while a project board is open and visible, the page asks every few
seconds, and only then something is read here. Nothing of this is stored: after a restart it is read again.

The answers of Orca read here hold prompts, replies, commands and file names. Only bot names, numbers
and the codes in STEPS leave this module.
"""
import os
import sqlite3
import threading

from . import store, sync
from .messages import Problem
from .metrics import bot_order, status_since
from .orca_cli import OrcaCli, OrcaError
from .privacy import mask_title

LOOK_MS = 8000         # not more often than this, however many pages are open
ITEMS_MS = 60000       # read the newest items at least this often, also without a sign of news
FRESH_MS = 30000       # after this without a good look, the page may not take a change for one that just happened
CLI_TIMEOUT_S = 15     # a page waits for the answer

# Where Orca keeps its items on a Mac. Only the time and size of the files are looked at, as a sign that
# something changed. Orca does not promise these names; without them ITEMS_MS decides alone.
ITEM_FILES = [os.path.expanduser("~/Library/Application Support/orca/bot-items.sqlite" + end) for end in ("", "-wal")]

# The kind of step, by the name of the tool an agent uses right now. Any other name is just "work".
STEPS = {"Bash": "run", "Read": "read", "Grep": "read", "Glob": "read", "Edit": "edit", "Write": "edit",
         "NotebookEdit": "edit", "WebSearch": "web", "WebFetch": "web"}
TEAM_ORDER = ("needs_you", "waiting", "working", "idle", "asleep", "unknown")


def item_files():
    """A value that changes when Orca writes an item, or None when that cannot be seen."""
    out = []
    for path in ITEM_FILES:
        try:
            st = os.stat(path)
            out.append((st.st_mtime_ns, st.st_size))
        except OSError:
            out.append(None)
    return out if any(out) else None


def open_questions(raw_events):
    """How many questions of the newest ask are open, or None when that cannot be seen.

    New questions replace the ones before. An item that went on ends them too,
    also without an answer: it may come back for something else.
    """
    ask, count = None, 0
    for e in raw_events:
        data = e.get("data") or {}
        if isinstance(data.get("ask"), dict):
            questions = data["ask"].get("questions")
            ask, count = e.get("id"), len(questions) if isinstance(questions, list) else None
        elif ask is not None and data.get("answers") == ask or e.get("kind") == "status" and data.get("to") != "needs_you":
            count = 0
    return count


def running_dispatches(raw_items):
    """{item number: [dispatch ids]} of items in progress that have a worker."""
    out = {}
    for raw in raw_items:
        if raw.get("status") == "in_progress":
            refs = [l.get("ref") for l in raw.get("links") or [] if l.get("kind") == "dispatch" and l.get("state") == "working"]
            if refs:
                out[int(raw["number"])] = refs
    return out


def read_workspaces(raw):
    """(bots seen in the last day, bots at work, {session id: step} of the agents at work)."""
    seen, working, steps = set(), set(), {}
    for w in raw:
        if w.get("bot"):
            seen.add(w["bot"])
            if w.get("status") == "working":
                working.add(w["bot"])
        for a in w.get("agents") or []:
            if a.get("state") == "working":
                steps[a.get("orcaSessionId")] = STEPS.get(a.get("toolName"), "work")
    return seen, working, steps


def item_steps(dispatches, raw_workers, session_steps):
    """{item number: step} for the items whose worker is busy right now."""
    workers = {w.get("dispatchId"): w for w in raw_workers}
    out = {}
    for number, refs in dispatches.items():
        for ref in refs:
            w = workers.get(ref)
            stage = ((w or {}).get("projection") or {}).get("stage") or {}
            if stage.get("activity") != "working":
                continue
            session = str((w.get("resource") or {}).get("endpointIncarnation") or "").rpartition(":")[2]
            step = session_steps.get(session, "work")
            if out.get(number, "work") == "work":
                out[number] = step
    return out


class Live:
    def __init__(self, db_path, cli=None, log=print, sign=item_files, clock=sync.now_ms):
        self._db, self._cli, self._log, self._sign, self._clock = db_path, cli, log, sign, clock
        self._lock = threading.Lock()
        self._looked_at = self._items_at = self._last_sign = None
        self._dispatches, self._asks, self._stored = {}, {}, 0  # _asks: {number: (last event, questions)}, known ones only
        self._unread = set()  # items whose questions could not be read
        # Replaced as a whole, so a request never sees half of it.
        self.now = {"known": False, "seen": set(), "working": set(), "steps": {}, "questions": {}}
        self.revision, self.good_at, self.items_good_at, self.error = 0, None, None, None

    def look(self):
        """Read what is new, unless somebody else does or just did."""
        if not self._lock.acquire(blocking=False):
            return
        try:
            now = self._clock()
            if self._looked_at is not None and now - self._looked_at < LOOK_MS:
                return
            self._looked_at = now
            try:
                error = None if self._read(now) else self.error
            except OrcaError as e:
                error = e
            except sqlite3.Error as e:
                error = Problem("db_not_written", reason=str(e))
            except Exception as e:  # an answer of another shape; never its text, only the kind of trouble
                error = Problem("unexpected", detail=type(e).__name__)
            if str(error) != str(self.error):
                self._log("Looking for news in Orca: %s" % (error or "works again"))
                self.revision += 1
            self.error = error
        finally:
            self._lock.release()

    def _read(self, now):
        """False when a full sync is running, so that the items may be older than this look."""
        self._cli = self._cli or OrcaCli(timeout=CLI_TIMEOUT_S)
        sign, whole = self._sign(), True  # before reading, so that a change meanwhile is seen the next time
        if self._items_at is None or sign != self._last_sign or now - self._items_at >= ITEMS_MS:
            recent = sync.run_recent(self._db, self._cli)
            whole = recent is not None
            if whole:
                raw_items, found, errors = recent
                self._stored += bool(found)
                for e in errors:  # of single items; the full sync tries them again and tells the page
                    self._log("Looking for news in Orca: %s" % e)
                self._dispatches = running_dispatches(raw_items)
                self._items_at, self._last_sign, self.items_good_at = now, sign, now
            self._read_questions()
        seen, working, session_steps = read_workspaces(self._cli.workspaces())
        steps = item_steps(self._dispatches, self._cli.workers(), session_steps) if self._dispatches else {}
        news = {"known": True, "seen": seen, "working": working, "steps": steps,
                "questions": {n: count for n, (_, count) in self._asks.items()}}
        if news != self.now:
            self.now = news
            self.revision += 1
        if whole:
            self.good_at = self._clock()
        return whole

    def _read_questions(self):
        conn = store.connect_readonly(self._db)
        try:
            rows = conn.execute("SELECT number, item_last_event_id AS last FROM items WHERE status='needs_you'").fetchall()
        finally:
            conn.close()
        asks, unread = {}, set()
        for number, last in rows:
            if self._asks.get(number, (None,))[0] == last:
                asks[number] = self._asks[number]
                continue
            count, reason = None, "orca_odd"
            try:
                events = self._cli.events(number)
                count = open_questions(events) if events else None  # every item has events
            except Exception as e:  # never its text, which may be from the answer of Orca
                reason = e.code if isinstance(e, OrcaError) else type(e).__name__
            if count is not None:
                asks[number] = (last, count)
                continue
            unread.add(number)  # and not kept, so that it is asked for again the next time
            if number not in self._unread:
                self._log("Looking for news in Orca: the questions of item %d could not be read (%s)" % (number, reason))
        self._asks, self._unread = asks, unread

    def is_fresh(self):
        return self.error is None and self.good_at is not None and self._clock() - self.good_at < FRESH_MS and not sync.is_syncing()

    def state(self, conn):
        """For a page that asks whether it has to load anything."""
        synced = conn.execute("SELECT MAX(id) FROM syncs WHERE finished_at IS NOT NULL").fetchone()[0]
        return {"data": "%s.%d" % (synced, self._stored), "live": self.revision, "fresh": self.is_fresh()}


# --- for the page -------------------------------------------------------------
def _short(item, project_map):
    return project_map.short_title(mask_title(item.get("title")), project_map.classify(item.get("title"), item.get("pr_refs"))[0])


def build_questions(data, now, project_map):
    """What waits for the owner, the longest first. questions is None when they cannot be counted."""
    rows = []
    for it in data["items"]:
        if it.get("status") == "needs_you":
            rows.append({"number": it["number"], "title": _short(it, project_map), "bot": it.get("bot") or None,
                         "since": status_since(it, data["events"].get(it["number"])), "questions": now["questions"].get(it["number"])})
    rows.sort(key=lambda r: (r["since"] is None, r["since"] or 0, r["number"]))
    if any(r["questions"] is None for r in rows):
        return {"questions": None, "items": len(rows), "rows": rows}
    return {"questions": sum(r["questions"] for r in rows), "items": sum(not r["questions"] for r in rows), "rows": rows}


def build_team(data, now, project_map, chosen=False):
    """One row per bot that Orca has today: what it does, and with which item.

    chosen: only some projects are shown. A bot then has no state unless its worker is busy with an
    item that is shown: "at work" or "idle" could speak of another one.
    """
    mine = {}
    for it in sorted(data["items"], key=lambda i: -(i.get("last_activity_at") or 0)):
        mine.setdefault(it.get("bot"), {}).setdefault(it.get("status"), []).append(it)
    team, bots = [], bot_order(data["bots_now"], ())
    for bot in bots:
        items = mine.get(bot, {})
        if chosen:
            item = next((i for i in items.get("in_progress", ()) if i["number"] in now["steps"]), None)
            team.append({"name": bot, "state": "working" if item else None, "number": item and item["number"],
                         "title": item and _short(item, project_map)})
            continue
        busy = [i for i in items.get("in_progress", ()) if i["number"] in now["steps"]] or items.get("in_progress") or []
        if items.get("needs_you"):
            state, item = "needs_you", items["needs_you"][0]
        elif bot in now["working"] or any(i["number"] in now["steps"] for i in busy):
            state, item = "working", busy[0] if busy else None
        elif items.get("waiting"):
            state, item = "waiting", items["waiting"][0]
        else:
            state, item = ("unknown" if not now["known"] else "idle" if bot in now["seen"] else "asleep"), None
        team.append({"name": bot, "state": state, "number": item and item["number"], "title": item and _short(item, project_map)})
    return sorted(team, key=lambda r: (*TEAM_ORDER, None).index(r["state"]))


def add_to_wall(wall, data, live, project_map, chosen=False):
    """Put the above into the answer for the project board."""
    now = live.now
    wall["asks"] = build_questions(data, now, project_map)
    wall["team"] = build_team(data, now, project_map, chosen)
    wall["live"] = {"good_at": live.good_at, "fresh": live.is_fresh(), "error": live.error and live.error.data()}
    for lane in wall["lanes"]:
        for row in lane["cells"]["in_progress"]["items"]:
            row["step"] = now["steps"].get(row["number"])
        asked = [now["questions"].get(r["number"]) for r in lane["cells"]["needs_you"]["items"]]
        lane["questions"] = None if None in asked else sum(asked)
    return wall
