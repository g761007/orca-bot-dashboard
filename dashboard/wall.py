"""Project board: one lane per project, open items by status plus closed ones."""
from .metrics import CLOSED_STATUSES, DAY_MS, OPEN_STATUSES, closed_at, days_before_ms, status_since
from .privacy import mask_title, pr_url
from .projects import UNCATEGORIZED

COLUMNS = ("needs_you", "in_progress", "waiting", "planned", "closed")
# Items shown per cell before "N more"; keeps three busy lanes on one screen.
CELL_LIMIT = {"needs_you": 3, "in_progress": 3, "waiting": 4, "planned": 3}
CLOSED_LIMIT, CLOSED_LIMIT_SHORT = 4, 2
IDLE_LIMIT = 12
CLOSED_RANGES = {"7": 7, "30": 30, "all": None}  # days
WAIT_ALERT_MS = DAY_MS


def waiting_note(item, events):
    """What a waiting item waits for: the note of the latest change to waiting.

    "" means that change has no note; None means the history here is incomplete.
    An update while already waiting (waiting -> waiting) carries the newer note.
    """
    if not item.get("events_complete") or not item.get("content_synced"):
        return None
    for e in reversed(events or []):
        if e.get("to_status") == "waiting" and e.get("kind") in ("status", "made"):
            return e.get("note") or ""
    return None


def is_overdue(since, now_ms):
    return since is not None and now_ms - since > WAIT_ALERT_MS


def in_closed_range(closed_ms, now_ms, closed):
    """closed: a CLOSED_RANGES key. The boundary (N days ago at this time) is included."""
    days = CLOSED_RANGES[closed]
    if days is None:
        return True
    return closed_ms is not None and closed_ms >= days_before_ms(now_ms, days)


def _cell(items, limit):
    return {"count": len(items), "more": max(0, len(items) - limit), "items": items}


def _lane_cells(cols):
    cells = {c: _cell(cols[c], CELL_LIMIT[c]) for c in OPEN_STATUSES}
    # Closed items must not make a lane taller than its open ones, so a lane with
    # hardly any open cards shows fewer.
    one_row = all(v["count"] <= (2 if c == "waiting" else 1) for c, v in cells.items())
    cells["closed"] = _cell(cols["closed"], CLOSED_LIMIT_SHORT if one_row else CLOSED_LIMIT)
    return cells


def build_wall(data, now_ms, project_map, closed="7", bot=None, recent=False, place=None):
    """recent: a project without open items has a lane, too, when something was closed in the range.
    place(name): what to sort by instead, see visible.ShownProjects.place; those with open items stay first."""
    totals = dict.fromkeys(COLUMNS, 0)  # each item once, also when it is in two projects
    unknown_open = 0
    by_project = {}
    for it in data["items"]:
        item_bot = it.get("bot") or None  # None: not known
        if bot and item_bot != bot:
            continue
        evs = data["events"].get(it["number"], [])
        status, title = it.get("status"), mask_title(it.get("title"))
        is_closed = status in CLOSED_STATUSES
        if not is_closed and status not in OPEN_STATUSES:
            unknown_open += 1
            continue
        since = closed_at(it, evs) if is_closed else status_since(it, evs)
        column = "closed" if is_closed else status
        shown = not is_closed or in_closed_range(since, now_ms, closed)
        totals[column] += shown
        names = project_map.classify(it.get("title"), it.get("pr_refs"))
        for name in names:
            p = by_project.setdefault(name, {"last_closed_at": None, "columns": {c: [] for c in COLUMNS}})
            if is_closed and since is not None:
                p["last_closed_at"] = max(since, p["last_closed_at"] or 0)
            if not shown:
                continue
            row = {"number": it["number"], "title": project_map.short_title(title, name), "full_title": title,
                   "bot": item_bot, "status": status, "since": since,
                   "also": [n for n in names if n != name],
                   "prs": [{"ref": r, "url": pr_url(r)} for r in it.get("pr_refs") or [] if pr_url(r)]}
            if status == "waiting":
                row["note"] = waiting_note(it, evs)
                row["overdue"] = is_overdue(since, now_ms)
            p["columns"][column].append(row)

    lanes, finished, idle = [], [], []
    for name, p in by_project.items():
        cols = p["columns"]
        for c in OPEN_STATUSES:  # longest in this status first, unknown last
            cols[c].sort(key=lambda r: (r["since"] is None, r["since"] or 0, r["number"]))
        cols["closed"].sort(key=lambda r: (-(r["since"] or 0), -r["number"]))
        open_count = sum(len(cols[c]) for c in OPEN_STATUSES)
        if open_count:
            lanes.append({"name": name, "open": open_count,
                          "overdue": sum(r["overdue"] for r in cols["waiting"]),
                          "cells": _lane_cells(cols)})
            continue
        project = {"name": name, "last_closed_at": p["last_closed_at"], "closed": _cell(cols["closed"], IDLE_LIMIT)}
        (finished if recent and cols["closed"] else idle).append(project)
    # What the owner has to act on first, then what has been stuck, then size.
    lanes.sort(key=lambda l: (l["name"] == UNCATEGORIZED, -l["cells"]["needs_you"]["count"],
                              -l["overdue"], -l["open"], l["name"]))
    for projects in (finished, idle):
        projects.sort(key=lambda p: (p["name"] == UNCATEGORIZED, -(p["last_closed_at"] or 0), p["name"]))
    if place:
        for projects in (lanes, finished, idle):
            projects.sort(key=lambda p: (p["name"] == UNCATEGORIZED, place(p["name"])))
    lanes += [{"name": p["name"], "open": 0, "overdue": 0, "cells": _lane_cells(by_project[p["name"]]["columns"])}
              for p in finished]
    return {"now": now_ms, "closed": closed, "bot": bot or "", "totals": totals,
            "unknown_open": unknown_open, "lanes": lanes, "idle": idle}
