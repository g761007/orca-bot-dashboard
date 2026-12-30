"""Functions that turn stored rows into the page's view model.

Days, weeks and months are those of the computer's own time zone. A naive
datetime means exactly that, and also knows days of 23 or 25 hours.
"""
import math
import os
from bisect import bisect_right
from datetime import date, datetime, timedelta

from . import messages
from .privacy import mask_title, pr_url
from .projects import UNCATEGORIZED

OPEN_STATUSES = ("planned", "in_progress", "waiting", "needs_you")
CLOSED_STATUSES = ("done", "canceled")
ALL_STATUSES = OPEN_STATUSES + CLOSED_STATUSES
DESIGN_BOT_ORDER = ("Nexus", "Nova", "Atlas", "Muse", "Scout", "Builder",
                    "Critic", "Sentinel", "Watchdog", "Librarian")
STALL_DAYS = 3
HOUR_MS = 3600000
DAY_MS = 86400000  # for time that has passed; a calendar day can be shorter or longer


# --- time helpers -----------------------------------------------------------
def local_zone():
    """Name of the zone the functions below use, such as "Europe/Paris".

    The page shows its times in this zone, so both agree on the day. A name the
    browser does not know makes the page use the browser's own zone.
    """
    tz = os.environ.get("TZ")
    path = os.path.realpath("/etc/localtime") if tz is None else tz.lstrip(":") or "UTC"
    return path.rpartition("zoneinfo/")[2]


def local_date(ms):
    return datetime.fromtimestamp(ms / 1000).date()


def date_start_ms(d):
    return int(datetime(d.year, d.month, d.day).timestamp() * 1000)


def days_before_ms(ms, days):
    """The same time on the clock, `days` calendar days earlier."""
    seconds, rest = divmod(ms, 1000)
    return int((datetime.fromtimestamp(seconds) - timedelta(days=days)).timestamp()) * 1000 + rest


def _add_months(d, n):
    m = d.month - 1 + n
    return date(d.year + m // 12, m % 12 + 1, 1)


def period_bounds(kind, anchor):
    """[start, end) dates of the calendar day / Mon–Sun week / month holding anchor."""
    if kind == "day":
        return anchor, anchor + timedelta(days=1)
    if kind == "week":
        start = anchor - timedelta(days=anchor.weekday())
        return start, start + timedelta(days=7)
    if kind == "month":
        start = anchor.replace(day=1)
        return start, _add_months(start, 1)
    raise ValueError("unknown period kind: %r" % kind)


def shift_anchor(kind, anchor, step):
    if kind == "day":
        return anchor + timedelta(days=step)
    if kind == "week":
        return anchor + timedelta(days=7 * step)
    return _add_months(anchor.replace(day=1), step)


def in_range(ms, start_ms, end_ms):
    return ms is not None and start_ms <= ms < end_ms


# --- per-item derived values ----------------------------------------------
def status_since(item, events):
    """When the item last entered its current status, or None if unknown."""
    if not item.get("events_complete"):
        return None
    status = item.get("status")
    for e in reversed(events or []):
        if e.get("to_status") == status and (e.get("kind") == "made" or e.get("from_status") != status):
            return e.get("at")
    return None


def closed_at(item, events):
    if item.get("status") not in CLOSED_STATUSES:
        return None
    if item.get("closed_at"):
        return item["closed_at"]
    for e in reversed(events or []):
        if e.get("kind") == "status" and e.get("to_status") in CLOSED_STATUSES:
            return e.get("at")
    return None


def last_activity(item, events):
    """Latest event time; falls back to Orca's lastActivityAt, then updatedAt."""
    times = [e["at"] for e in events or [] if e.get("at") is not None]
    if item.get("events_complete") and times:
        return max(times)
    return item.get("last_activity_at") or item.get("updated_at")


def is_stalled(status, last_activity_ms, now_ms, days=STALL_DAYS):
    """Open item with no event for `days` days (boundary inclusive)."""
    if status in CLOSED_STATUSES or last_activity_ms is None:
        return False
    return now_ms - last_activity_ms >= days * DAY_MS


def last_ok_sync(data):
    return next((s for s in data.get("syncs", ()) if s["ok"] == 1), None)


# --- what the stored history can tell -----------------------------------------
def entered_status(event):
    """The status this event puts its item into, or None. A new note on the same status is no entry."""
    if event.get("kind") == "made" or (event.get("kind") == "status"
                                       and event.get("from_status") != event.get("to_status")):
        return event.get("to_status")
    return None


def missing_items(items):
    """Spans of time, [(start, end)] in ms, with work of items that are not stored here.

    Orca numbers items one after the other, so a missing number is an item that
    was gone before a sync could see it: made after the item before it, and
    gone when the item after it was first seen.
    """
    spans, number, created = [], 0, 0
    for it in sorted(items, key=lambda i: i["number"]):
        if it["number"] > number + 1:
            spans.append((created, it.get("first_seen") or math.inf))
        number, created = it["number"], it.get("created_at") or created
    return spans


def gone_items(data):
    """missing_items() of everything that is stored. visible.py leaves out items that are stored but not
    shown, and puts the answer for all of them into "gone": what is hidden is not missing."""
    return data["gone"] if "gone" in data else missing_items(data["items"])


def missing_history(items, events):
    """The same for stored items of which some events are not here, or have no time."""
    spans = []
    for it in items:
        evs, created = events.get(it["number"]) or [], it.get("created_at") or 0
        if not evs or any(e.get("at") is None for e in evs):
            spans.append((created, math.inf))
            continue
        if evs[0].get("kind") != "made":  # Orca had removed the earlier ones
            spans.append((created, evs[0]["at"]))
        if not it.get("events_complete"):  # the later ones could not be read yet
            spans.append((evs[-1]["at"], math.inf))
    return spans


def first_known_ms(items):
    return min((i["created_at"] for i in items if i.get("created_at")), default=None)


def is_known(start_ms, end_ms, first_ms, last_ms, missing):
    """Whether a count of 0 in [start, end) really means 0; if not, a chart shows a gap."""
    return (first_ms is not None and end_ms > first_ms and start_ms <= last_ms
            and all(end < start_ms or start >= end_ms for start, end in missing))


def week_charts(data, now_ms, bot=None, roster=()):
    """Counts per local date for the seven dates that end with the last successful sync.

    entered: distinct items that entered a status ("closed" by closing time).
    activity: status changes and comments by the bots in roster. None is a gap.
    """
    last = last_ok_sync(data)
    last_ms = last["finished_at"] if last else now_ms
    end = local_date(last_ms) + timedelta(days=1)
    days = [end - timedelta(days=n) for n in range(7, 0, -1)]
    borders = [date_start_ms(d) for d in days + [end]]

    def day_of(ms):
        return bisect_right(borders, ms) - 1 if ms is not None and borders[0] <= ms < borders[-1] else None

    items = [i for i in data["items"] if not bot or (i.get("bot") or None) == bot]
    entered = {s: [set() for _ in days] for s in OPEN_STATUSES + ("closed",)}
    activity = {name: [0] * len(days) for name in roster}
    for it in items:
        evs = data["events"].get(it["number"], [])
        day = day_of(closed_at(it, evs))
        if day is not None:
            entered["closed"][day].add(it["number"])
        for e in evs:
            day = day_of(e.get("at"))
            if day is None:
                continue
            status = entered_status(e)
            if status in OPEN_STATUSES:
                entered[status][day].add(it["number"])
            if (status or e.get("kind") == "commented") and e.get("author") in activity:
                activity[e["author"]][day] += 1

    gone, first_ms = gone_items(data), first_known_ms(data["items"])
    gone_or_partial = gone + missing_history(items, data["events"])

    def known(missing):
        return [is_known(a, b, first_ms, last_ms, missing) for a, b in zip(borders, borders[1:])]

    items_known, events_known = known(gone), known(gone_or_partial)
    return {
        "days": [d.isoformat() for d in days],
        "entered": {s: [len(n) if ok else None for n, ok in zip(sets, items_known if s == "closed" else events_known)]
                    for s, sets in entered.items()},
        "activity": {name: [n if ok else None for n, ok in zip(counts, events_known)]
                     for name, counts in activity.items()},
    }


def today_hours(data, now_ms, seen_ms=None, bot=None):
    """Items that moved on per hour of today, by bots and by the owner; each item once per hour and side.

    Moved on: made, put into another status, or commented on. seen_ms is when the items were last looked
    at after the last sync. The hour that holds "until" still counts; None is a gap. Returns None when
    nothing is known about today.
    """
    last = last_ok_sync(data)
    until = max(last["finished_at"] if last else 0, seen_ms or 0)
    first = date_start_ms(local_date(now_ms))
    starts = list(range(first, now_ms + 1, HOUR_MS))
    moved = {side: [set() for _ in starts] for side in ("bot", "owner")}
    items = [i for i in data["items"] if not bot or (i.get("bot") or None) == bot]
    for it in items:
        for e in data["events"].get(it["number"], []):
            at = e.get("at")
            if at is not None and first <= at <= now_ms and e.get("actor_kind") in moved \
                    and (entered_status(e) or e.get("kind") == "commented"):
                moved[e["actor_kind"]][(at - first) // HOUR_MS].add(it["number"])
    missing = gone_items(data) + missing_history(items, data["events"])
    first_ms = first_known_ms(data["items"])
    hours = []
    for n, start in enumerate(starts):
        known = is_known(start, start + HOUR_MS, first_ms, until, missing)
        hours.append({"at": start, **{side: len(sets[n]) if known else None for side, sets in moved.items()}})
    return {"until": until, "hours": hours} if any(h["bot"] is not None for h in hours) else None


def bot_order(bots, item_bots):
    names = set(bots) | {b for b in item_bots if b}
    ordered = [b for b in DESIGN_BOT_ORDER if b in names]
    return ordered + sorted(names - set(ordered))


# --- trend ------------------------------------------------------------------
def trend_buckets(kind, anchor, mode):
    """List of (start_date, end_date) for the chart."""
    if mode == "weeks8":
        last_start, _ = period_bounds("week", anchor)
        starts = [last_start - timedelta(days=7 * i) for i in range(7, -1, -1)]
        return [(s, s + timedelta(days=7)) for s in starts]
    if mode == "months6":
        first = _add_months(anchor.replace(day=1), -5)
        return [(_add_months(first, i), _add_months(first, i + 1)) for i in range(6)]
    if kind == "day":
        days = [anchor - timedelta(days=i) for i in range(6, -1, -1)]
    else:
        start, end = period_bounds(kind, anchor)
        days = [start + timedelta(days=i) for i in range((end - start).days)]
    return [(d, d + timedelta(days=1)) for d in days]


# --- view -------------------------------------------------------------------
def build_view(data, now_ms, kind="month", anchor=None, trend="period", project_map=None):
    """project_map=None means projects.ini is unusable: everything is 未分類."""
    today = local_date(now_ms)
    anchor = anchor or today
    if anchor > today:
        anchor = today
    start, end = period_bounds(kind, anchor)
    start_ms, end_ms = date_start_ms(start), date_start_ms(end)

    items_raw = data["items"]
    events = data["events"]
    bots = bot_order(data["bots"], [i.get("bot") for i in items_raw])

    rows = []
    for it in items_raw:
        evs = events.get(it["number"], [])
        status = it.get("status")
        known = status in ALL_STATUSES
        is_open = status not in CLOSED_STATUSES
        la = last_activity(it, evs)
        since = closed_at(it, evs) if not is_open else status_since(it, evs)
        c_at = closed_at(it, evs)
        projects = project_map.classify(it.get("title"), it.get("pr_refs")) if project_map else [UNCATEGORIZED]
        rows.append({
            "number": it["number"],
            "title": mask_title(it.get("title")),
            "bot": it.get("bot") or None,  # None: not known
            "project": "、".join(projects),  # for sorting
            "projects": projects,
            "status": status if known else "unknown",
            "open": is_open,
            "created_at": it.get("created_at"),
            "last_activity_at": la,
            "status_since": since,
            "closed_at": c_at,
            "prs": [{"ref": r, "url": pr_url(r)} for r in it.get("pr_refs") or [] if pr_url(r)],
            "created_in_period": in_range(it.get("created_at"), start_ms, end_ms),
            "closed_in_period": in_range(c_at, start_ms, end_ms),
            "stalled": is_stalled(status, la, now_ms),
        })

    open_rows = [r for r in rows if r["open"]]
    counts = {s: sum(1 for r in open_rows if r["status"] == s) for s in OPEN_STATUSES}
    counts["unknown_open"] = sum(1 for r in open_rows if r["status"] == "unknown")
    counts["open_total"] = len(open_rows)
    counts["created"] = sum(1 for r in rows if r["created_in_period"])
    counts["done"] = sum(1 for r in rows if r["closed_in_period"] and r["status"] == "done")
    counts["canceled"] = sum(1 for r in rows if r["closed_in_period"] and r["status"] == "canceled")

    def matrix(belongs, names):
        out = []
        for name in names:
            mine = [r for r in rows if belongs(r, name)]
            cells = {s: sum(1 for r in mine if r["open"] and r["status"] == s) for s in OPEN_STATUSES}
            for s in CLOSED_STATUSES:
                cells[s] = sum(1 for r in mine if r["closed_in_period"] and r["status"] == s)
            out.append({"name": name, "cells": cells})
        return out

    bot_matrix = matrix(lambda r, name: r["bot"] == name, bots)
    # An item of two projects counts in both rows, so rows do not add up to the totals.
    proj_names = sorted({p for r in rows for p in r["projects"]})
    proj_matrix = [m for m in matrix(lambda r, name: name in r["projects"], proj_names) if any(m["cells"].values())]
    proj_matrix.sort(key=lambda m: (m["name"] == UNCATEGORIZED,
                                    -sum(m["cells"][s] for s in OPEN_STATUSES),
                                    -sum(m["cells"].values()), m["name"]))

    # needs attention
    stalled = [r for r in open_rows if r["stalled"]]
    stall_ages = [now_ms - r["last_activity_at"] for r in stalled]
    msgs = data["messages"]
    latest_seen = max((m["last_seen"] for m in msgs), default=None)
    undelivered = sorted(
        (m for m in msgs if m["delivered_at"] is None and m["last_seen"] == latest_seen),
        key=lambda m: m["created_at"] or 0,
    )
    attention = {
        "stalled": {"count": len(stalled), "max_age": max(stall_ages) if stall_ages else None,
                    "days": STALL_DAYS},
        "undelivered": {
            "count": len(undelivered),
            "rows": [{"bot": m["from_bot"] or None, "created_at": m["created_at"],
                      "type": m["type"]} for m in undelivered],
        },
    }

    # trend
    last_ok = last_ok_sync(data)
    known_until = last_ok["finished_at"] if last_ok else now_ms
    coverage_start, missing = first_known_ms(items_raw), gone_items(data)
    buckets = []
    for b_start, b_end in trend_buckets(kind, anchor, trend):
        bs, be = date_start_ms(b_start), date_start_ms(b_end)
        future = b_start > today
        covered = not future and is_known(bs, be, coverage_start, known_until, missing)
        opened, closed = {}, {}
        if covered:
            for r in rows:
                if in_range(r["created_at"], bs, be):
                    opened[r["bot"] or ""] = opened.get(r["bot"] or "", 0) + 1
                if r["status"] in CLOSED_STATUSES and in_range(r["closed_at"], bs, be):
                    closed[r["bot"] or ""] = closed.get(r["bot"] or "", 0) + 1
        buckets.append({"date": b_start.isoformat(), "start": bs, "end": be, "future": future,
                        "covered": covered, "opened": opened, "closed": closed})

    syncs = data["syncs"]
    last_done = next((s for s in syncs if s["finished_at"] is not None), None)
    sync_info = {
        "last_ok_at": last_ok["finished_at"] if last_ok else None,
        "last_attempt_at": last_done["finished_at"] if last_done else None,
        "last_error": messages.from_text(last_done["error"]) if last_done and not last_done["ok"] else None,
    }

    next_anchor = shift_anchor(kind, anchor, 1)
    return {
        "now": now_ms,
        "period": {
            "kind": kind, "anchor": anchor.isoformat(),
            "first": start.isoformat(), "last": (end - timedelta(days=1)).isoformat(),
            "start": start_ms, "end": end_ms,
            "prev": shift_anchor(kind, anchor, -1).isoformat(),
            "next": next_anchor.isoformat() if period_bounds(kind, next_anchor)[0] <= today else None,
            "is_current": start <= today < end,
            "trend": trend,
        },
        "bots": bots,
        "counts": counts,
        "items": rows,
        "bot_matrix": bot_matrix,
        "project_matrix": proj_matrix,
        "attention": attention,
        "trend": {"buckets": buckets, "coverage_start": coverage_start},
        "week": week_charts(data, now_ms, roster=bots),
        "sync": sync_info,
    }
