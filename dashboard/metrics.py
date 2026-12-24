"""Functions that turn stored rows into the page's view model.

Days, weeks and months are those of the computer's own time zone. A naive
datetime means exactly that, and also knows days of 23 or 25 hours.
"""
import os
from datetime import date, datetime, timedelta

from .privacy import mask_text, pr_url
from .projects import UNCATEGORIZED

OPEN_STATUSES = ("planned", "in_progress", "waiting", "needs_you")
CLOSED_STATUSES = ("done", "canceled")
ALL_STATUSES = OPEN_STATUSES + CLOSED_STATUSES
DESIGN_BOT_ORDER = ("Nexus", "Nova", "Atlas", "Muse", "Scout", "Builder",
                    "Critic", "Sentinel", "Watchdog", "Librarian")
STALL_DAYS = 3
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


def period_label(kind, start, end):
    if kind == "day":
        return "%d 年 %d 月 %d 日" % (start.year, start.month, start.day)
    if kind == "week":
        last = end - timedelta(days=1)
        return "%d/%d/%d – %d/%d" % (start.year, start.month, start.day, last.month, last.day)
    return "%d 年 %d 月" % (start.year, start.month)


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
    if item.get("events_complete") and events:
        return max(e["at"] for e in events if e.get("at") is not None)
    return item.get("last_activity_at") or item.get("updated_at")


def is_stalled(status, last_activity_ms, now_ms, days=STALL_DAYS):
    """Open item with no event for `days` days (boundary inclusive)."""
    if status in CLOSED_STATUSES or last_activity_ms is None:
        return False
    return now_ms - last_activity_ms >= days * DAY_MS


def bot_order(bots, item_bots):
    names = set(bots) | {b for b in item_bots if b}
    ordered = [b for b in DESIGN_BOT_ORDER if b in names]
    return ordered + sorted(names - set(ordered))


# --- trend ------------------------------------------------------------------
def trend_buckets(kind, anchor, mode):
    """List of (start_date, end_date, label) for the chart."""
    if mode == "weeks8":
        last_start, _ = period_bounds("week", anchor)
        starts = [last_start - timedelta(days=7 * i) for i in range(7, -1, -1)]
        return [(s, s + timedelta(days=7), "%d/%d" % (s.month, s.day)) for s in starts]
    if mode == "months6":
        first = _add_months(anchor.replace(day=1), -5)
        out = []
        for i in range(6):
            s = _add_months(first, i)
            out.append((s, _add_months(s, 1), "%d/%d" % (s.year, s.month)))
        return out
    if kind == "day":
        days = [anchor - timedelta(days=i) for i in range(6, -1, -1)]
    else:
        start, end = period_bounds(kind, anchor)
        days = [start + timedelta(days=i) for i in range((end - start).days)]
    return [(d, d + timedelta(days=1), "%d/%d" % (d.month, d.day)) for d in days]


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
            "title": mask_text(it.get("title")),
            "bot": it.get("bot") or "未知",
            "project": "、".join(projects),  # for display and sorting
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
    needs = [r for r in open_rows if r["status"] == "needs_you"]
    needs_waits = [now_ms - r["status_since"] for r in needs if r["status_since"]]
    stalled = [r for r in open_rows if r["stalled"]]
    stall_ages = [now_ms - r["last_activity_at"] for r in stalled]
    msgs = data["messages"]
    latest_seen = max((m["last_seen"] for m in msgs), default=None)
    undelivered = sorted(
        (m for m in msgs if m["delivered_at"] is None and m["last_seen"] == latest_seen),
        key=lambda m: m["created_at"] or 0,
    )
    attention = {
        "needs_you": {"count": len(needs), "max_wait": max(needs_waits) if needs_waits else None,
                      "unknown_waits": len(needs) - len(needs_waits)},
        "stalled": {"count": len(stalled), "max_age": max(stall_ages) if stall_ages else None,
                    "days": STALL_DAYS},
        "undelivered": {
            "count": len(undelivered),
            "max_age": max((now_ms - m["created_at"] for m in undelivered if m["created_at"]), default=None),
            "rows": [{"bot": m["from_bot"] or "未知", "created_at": m["created_at"],
                      "type": m["type"]} for m in undelivered],
        },
    }

    # trend
    coverage_start = min((r["created_at"] for r in rows if r["created_at"]), default=None)
    buckets = []
    for b_start, b_end, label in trend_buckets(kind, anchor, trend):
        bs, be = date_start_ms(b_start), date_start_ms(b_end)
        future = b_start > today
        covered = coverage_start is not None and be > coverage_start and not future
        opened, closed = {}, {}
        if covered:
            for r in rows:
                if in_range(r["created_at"], bs, be):
                    opened[r["bot"]] = opened.get(r["bot"], 0) + 1
                if r["status"] in CLOSED_STATUSES and in_range(r["closed_at"], bs, be):
                    closed[r["bot"]] = closed.get(r["bot"], 0) + 1
        buckets.append({"label": label, "start": bs, "end": be, "future": future,
                        "covered": covered, "opened": opened, "closed": closed})

    syncs = data["syncs"]
    last_ok = next((s for s in syncs if s["ok"] == 1), None)
    last_done = next((s for s in syncs if s["finished_at"] is not None), None)
    sync_info = {
        "last_ok_at": last_ok["finished_at"] if last_ok else None,
        "last_attempt_at": last_done["finished_at"] if last_done else None,
        "last_error": last_done["error"] if last_done and not last_done["ok"] else None,
        "never_synced": last_done is None,
    }

    next_anchor = shift_anchor(kind, anchor, 1)
    return {
        "now": now_ms,
        "period": {
            "kind": kind, "anchor": anchor.isoformat(), "label": period_label(kind, start, end),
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
        "sync": sync_info,
    }
