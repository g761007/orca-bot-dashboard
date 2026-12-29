import unittest
from datetime import date, datetime, timedelta, timezone
from functools import partial
from unittest import mock

from dashboard import metrics
from dashboard.metrics import DAY_MS, is_stalled, period_bounds, status_since
from dashboard.projects import ProjectMap
from tests.fixtures import BOTS, ms, use_zone

HOUR = 3600000
build_view = partial(metrics.build_view, project_map=ProjectMap({"Acorn": [], "Birch": []}))


def item(number, bot, status, created, title="t", closed=None, last=None, complete=1, prs=None):
    return {"number": number, "bot": bot, "title": title, "status": status, "created_at": created,
            "updated_at": last or created, "last_activity_at": last or created, "closed_at": closed,
            "pr_refs": prs or [], "events_complete": complete}


def ev(eid, at, to, frm=None, kind="status"):
    return {"event_id": eid, "kind": kind, "at": at, "from_status": frm, "to_status": to}


class PeriodTest(unittest.TestCase):
    def setUp(self):
        use_zone(self, "Asia/Taipei")

    def test_week_is_monday_to_sunday(self):
        # 2026-12-20 is a Sunday; its week starts Monday 12-14.
        self.assertEqual(period_bounds("week", date(2026, 12, 20)), (date(2026, 12, 14), date(2026, 12, 21)))
        self.assertEqual(period_bounds("week", date(2026, 12, 14)), (date(2026, 12, 14), date(2026, 12, 21)))

    def test_month_rolls_over_year(self):
        self.assertEqual(period_bounds("month", date(2026, 12, 17)), (date(2026, 12, 1), date(2027, 1, 1)))

    def test_day(self):
        self.assertEqual(period_bounds("day", date(2026, 12, 17)), (date(2026, 12, 17), date(2026, 12, 18)))

    def test_boundaries_are_taipei_midnight(self):
        # 2026-12-01 00:00 Taipei == 2026-11-30 16:00 UTC.
        self.assertEqual(metrics.date_start_ms(date(2026, 12, 1)), ms(2026, 12, 1))
        self.assertEqual(metrics.local_date(ms(2026, 12, 1, 0, 30)), date(2026, 12, 1))
        self.assertEqual(metrics.local_date(ms(2026, 11, 30, 23, 59)), date(2026, 11, 30))

    def test_created_counts_use_start_inclusive_end_exclusive(self):
        data = {"bots": BOTS, "events": {}, "messages": [], "syncs": [], "items": [
            item(1, "Nova", "planned", ms(2026, 12, 1, 0, 0)),     # first instant of Dec: in
            item(2, "Nova", "planned", ms(2026, 11, 30, 23, 59)),  # last minute of Nov: out
            item(3, "Nova", "planned", ms(2027, 1, 1, 0, 0) - 1),  # last ms of Dec: in
        ]}
        v = build_view(data, ms(2026, 12, 31, 23), "month", date(2026, 12, 31))
        self.assertEqual(v["counts"]["created"], 2)
        self.assertEqual({r["number"] for r in v["items"] if r["created_in_period"]}, {1, 3})


def utc(*args):
    return int(datetime(*args, tzinfo=timezone.utc).timestamp() * 1000)


class LocalZoneTest(unittest.TestCase):
    # Clock changes of 2025: rules for later years can still change.
    # (zone, day, its first moment, the first moment of the next day, both in UTC)
    DAYS = (
        ("Asia/Taipei", date(2026, 12, 17), utc(2026, 12, 16, 16), utc(2026, 12, 17, 16)),
        ("UTC", date(2026, 12, 17), utc(2026, 12, 17), utc(2026, 12, 18)),
        ("America/New_York", date(2025, 3, 9), utc(2025, 3, 9, 5), utc(2025, 3, 10, 4)),    # 23 hours
        ("America/New_York", date(2025, 11, 2), utc(2025, 11, 2, 4), utc(2025, 11, 3, 5)),  # 25 hours
        ("America/Havana", date(2025, 3, 9), utc(2025, 3, 9, 5), utc(2025, 3, 10, 4)),      # has no 00:00
        ("America/Havana", date(2025, 11, 2), utc(2025, 11, 2, 4), utc(2025, 11, 3, 5)),    # has 00:00 twice
    )

    def test_items_just_before_and_after_midnight(self):
        for zone, day, start, end in self.DAYS:
            with self.subTest(zone=zone, day=day):
                use_zone(self, zone)
                times = [start - 1, start, end - 1, end]
                data = {"bots": ["Nova"], "events": {}, "messages": [], "syncs": [], "items": [
                    item(n, "Nova", "done", at, closed=at) for n, at in enumerate(times, 1)]}
                v = build_view(data, end + 5 * HOUR, "day", day)
                self.assertEqual((v["period"]["start"], v["period"]["end"]), (start, end))
                self.assertEqual([r["number"] for r in v["items"] if r["created_in_period"]], [2, 3])
                self.assertEqual([r["number"] for r in v["items"] if r["closed_in_period"]], [2, 3])
                # The chart has the item before midnight on the day before.
                self.assertEqual([b["opened"].get("Nova", 0) for b in v["trend"]["buckets"][-2:]], [1, 2])
                self.assertEqual([b["closed"].get("Nova", 0) for b in v["trend"]["buckets"][-2:]], [1, 2])

    def test_every_day_starts_right_after_the_day_before(self):
        for zone in sorted({z for z, *_ in self.DAYS}):
            use_zone(self, zone)
            for n in range(365):
                day = date(2025, 1, 1) + timedelta(days=n)
                start = metrics.date_start_ms(day)
                self.assertEqual((metrics.local_date(start - 1), metrics.local_date(start)),
                                 (day - timedelta(days=1), day), zone)

    def test_week_and_month_with_a_clock_change(self):
        use_zone(self, "America/New_York")
        data = {"bots": [], "events": {}, "messages": [], "syncs": [], "items": []}
        for kind, day, start, end in (
            ("week", date(2025, 3, 9), utc(2025, 3, 3, 5), utc(2025, 3, 10, 4)),
            ("month", date(2025, 3, 20), utc(2025, 3, 1, 5), utc(2025, 4, 1, 4)),
            ("month", date(2025, 11, 20), utc(2025, 11, 1, 4), utc(2025, 12, 1, 5)),
        ):
            p = build_view(data, utc(2026, 12, 17), kind, day)["period"]
            self.assertEqual((p["start"], p["end"]), (start, end), (kind, day))

    def test_the_dates_for_the_page_are_days_of_the_calendar(self):
        use_zone(self, "America/New_York")
        data = {"bots": [], "events": {}, "messages": [], "syncs": [], "items": []}
        for kind, day, trend, first, last, buckets in (
            ("day", date(2025, 11, 2), "period", "2025-11-02", "2025-11-02", ["2025-10-27", "2025-11-02"]),
            ("week", date(2025, 12, 31), "weeks8", "2025-12-29", "2026-01-04", ["2025-11-10", "2025-12-29"]),
            ("month", date(2024, 2, 9), "months6", "2024-02-01", "2024-02-29", ["2023-09-01", "2024-02-01"]),
        ):
            v = build_view(data, utc(2026, 12, 17), kind, day, trend)
            self.assertEqual((v["period"]["first"], v["period"]["last"]), (first, last))
            dates = [b["date"] for b in v["trend"]["buckets"]]
            self.assertEqual([dates[0], dates[-1]], buckets)

    def test_days_before_keeps_the_time_on_the_clock(self):
        use_zone(self, "America/New_York")
        self.assertEqual(metrics.days_before_ms(utc(2025, 3, 11, 16) + 7, 7), utc(2025, 3, 4, 17) + 7)
        self.assertEqual(metrics.days_before_ms(utc(2025, 11, 5, 17), 7), utc(2025, 10, 29, 16))
        use_zone(self, "Asia/Taipei")
        self.assertEqual(metrics.days_before_ms(ms(2026, 12, 17, 12), 30), ms(2026, 12, 17, 12) - 30 * DAY_MS)

    def test_the_page_is_told_the_zone(self):
        for tz, name in (("Europe/Paris", "Europe/Paris"), (":/usr/share/zoneinfo/Asia/Tokyo", "Asia/Tokyo"), ("", "UTC")):
            with mock.patch.dict("os.environ", {"TZ": tz}):
                self.assertEqual(metrics.local_zone(), name)
        with mock.patch.dict("os.environ"), \
                mock.patch("os.path.realpath", return_value="/var/db/timezone/zoneinfo/America/New_York"):
            metrics.os.environ.pop("TZ", None)
            self.assertEqual(metrics.local_zone(), "America/New_York")


class StallTest(unittest.TestCase):
    def test_exactly_three_days_is_stalled(self):
        now = ms(2026, 12, 17, 12)
        self.assertTrue(is_stalled("waiting", now - 3 * DAY_MS, now))
        self.assertFalse(is_stalled("waiting", now - 3 * DAY_MS + 60000, now))

    def test_closed_or_unknown_activity_never_stalled(self):
        now = ms(2026, 12, 17, 12)
        self.assertFalse(is_stalled("done", now - 30 * DAY_MS, now))
        self.assertFalse(is_stalled("canceled", now - 30 * DAY_MS, now))
        self.assertFalse(is_stalled("waiting", None, now))


class StatusSinceTest(unittest.TestCase):
    def test_last_entry_into_current_status_ignoring_self_transitions(self):
        evs = [ev("e1", 1, "planned", kind="made"), ev("e2", 2, "needs_you", "planned"),
               ev("e3", 3, "in_progress", "needs_you"), ev("e4", 4, "needs_you", "in_progress"),
               ev("e5", 5, "needs_you", "needs_you")]
        self.assertEqual(status_since(item(1, "Nova", "needs_you", 0), evs), 4)

    def test_made_event_counts_as_entry(self):
        self.assertEqual(status_since(item(1, "Nova", "planned", 0), [ev("e1", 7, "planned", kind="made")]), 7)

    def test_unknown_when_history_incomplete_or_missing(self):
        evs = [ev("e1", 1, "planned", kind="made")]
        self.assertIsNone(status_since(item(1, "Nova", "planned", 0, complete=0), evs))
        self.assertIsNone(status_since(item(1, "Nova", "waiting", 0), evs))


class BuildViewTest(unittest.TestCase):
    def setUp(self):
        use_zone(self, "Asia/Taipei")
        self.now = ms(2026, 12, 17, 12)
        d = DAY_MS
        self.data = {
            "bots": BOTS,
            "items": [
                item(1, "Builder", "needs_you", self.now - 5 * d, "Acorn：A"),
                item(2, "Builder", "waiting", self.now - 4 * d, "Acorn：B"),
                item(3, "Muse", "in_progress", self.now - 1 * d, "沒有前綴"),
                item(4, "Nexus", "done", ms(2026, 12, 2), "Birch：C", closed=ms(2026, 12, 3)),
                item(5, "Nexus", "canceled", ms(2026, 11, 20), "Birch：D", closed=ms(2026, 12, 5)),
                item(6, "Nexus", "done", ms(2026, 11, 2), "Birch：E", closed=ms(2026, 11, 3)),
            ],
            "events": {
                1: [ev("e1", self.now - 5 * d, "planned", kind="made"),
                    ev("e2", self.now - 2 * d, "needs_you", "planned")],
                2: [ev("e3", self.now - 4 * d, "waiting", kind="made")],
                3: [ev("e4", self.now - 1 * d, "in_progress", kind="made")],
            },
            "messages": [
                {"key": "a", "type": "handoff", "from_bot": "Nexus", "to_bot": None, "created_at": self.now - HOUR,
                 "delivered_at": None, "read": 0, "first_seen": 2, "last_seen": 2},
                {"key": "b", "type": "status", "from_bot": None, "to_bot": None, "created_at": self.now - 9 * HOUR,
                 "delivered_at": None, "read": 0, "first_seen": 1, "last_seen": 1},  # pruned since
                {"key": "c", "type": "status", "from_bot": "Muse", "to_bot": None, "created_at": self.now - HOUR,
                 "delivered_at": self.now - HOUR, "read": 1, "first_seen": 2, "last_seen": 2},
            ],
            "syncs": [{"ok": 1, "finished_at": self.now - 60000, "error": None}],
        }

    def test_counts_and_matrices(self):
        v = build_view(self.data, self.now, "month", date(2026, 12, 17))
        c = v["counts"]
        self.assertEqual((c["open_total"], c["needs_you"], c["waiting"], c["in_progress"], c["planned"]), (3, 1, 1, 1, 0))
        self.assertEqual((c["created"], c["done"], c["canceled"]), (4, 1, 1))
        self.assertEqual([m["name"] for m in v["bot_matrix"]], list(metrics.DESIGN_BOT_ORDER))
        atlas = next(m for m in v["bot_matrix"] if m["name"] == "Atlas")
        self.assertEqual(sum(atlas["cells"].values()), 0)
        nexus = next(m for m in v["bot_matrix"] if m["name"] == "Nexus")
        self.assertEqual((nexus["cells"]["done"], nexus["cells"]["canceled"]), (1, 1))
        projects = {m["name"]: m["cells"] for m in v["project_matrix"]}
        self.assertEqual(projects["Acorn"]["needs_you"], 1)
        self.assertEqual(projects["未分類"]["in_progress"], 1)
        self.assertEqual(v["project_matrix"][-1]["name"], "未分類")

    def test_other_bot_names_follow_the_known_ones_by_name(self):
        order = ["Nexus", "Builder", "Ada", "Zed", "小幫手"]
        for names in (["小幫手", "Zed", "Builder", "Ada"], ["Ada", "Builder", "小幫手", "Zed"]):
            self.assertEqual(metrics.bot_order(names, ["Nexus", "Ada", None]), order)
        self.assertEqual(metrics.bot_order(["Zed", "Ada"], []), ["Ada", "Zed"])  # a team without any known name
        self.data["items"][2]["bot"] = "Zed"
        v = build_view(self.data, self.now, "month", date(2026, 12, 17))
        self.assertEqual(v["bot_matrix"][-1], {"name": "Zed", "cells": dict(
            dict.fromkeys(metrics.ALL_STATUSES, 0), in_progress=1)})

    def test_item_of_two_projects_is_in_both_rows_but_counted_once(self):
        self.data["items"][0]["title"] = "Acorn 和 Birch：A"
        v = build_view(self.data, self.now, "month", date(2026, 12, 17))
        projects = {m["name"]: m["cells"] for m in v["project_matrix"]}
        self.assertEqual((projects["Acorn"]["needs_you"], projects["Birch"]["needs_you"]), (1, 1))
        self.assertEqual((v["counts"]["needs_you"], v["counts"]["open_total"]), (1, 3))
        self.assertEqual(len(v["items"]), 6)
        self.assertEqual(v["items"][0]["projects"], ["Acorn", "Birch"])

    def test_without_a_usable_mapping_only_projects_change(self):
        v = build_view(self.data, self.now, "month", date(2026, 12, 17))
        broken = build_view(self.data, self.now, "month", date(2026, 12, 17), project_map=None)
        self.assertEqual({r["project"] for r in broken["items"]}, {"未分類"})
        for key in ("counts", "bot_matrix", "attention", "trend"):
            self.assertEqual(broken[key], v[key], key)

    def test_previous_month_moves_only_period_counts(self):
        v = build_view(self.data, self.now, "month", date(2026, 11, 10))
        self.assertEqual(v["counts"]["open_total"], 3)
        self.assertEqual((v["counts"]["created"], v["counts"]["done"], v["counts"]["canceled"]), (2, 1, 0))
        self.assertFalse(v["period"]["is_current"])
        self.assertEqual(v["period"]["next"], "2026-12-01")

    def test_attention(self):
        a = build_view(self.data, self.now, "month")["attention"]
        # Item 2's last event is 4 days old; item 1 moved 2 days ago; item 3 one day ago.
        self.assertEqual(a["stalled"]["count"], 1)
        self.assertEqual(a["stalled"]["max_age"], 4 * DAY_MS)
        self.assertEqual(a["undelivered"]["count"], 1)  # the pruned one is not current
        self.assertEqual(a["undelivered"]["rows"][0]["bot"], "Nexus")

    def test_an_empty_bot_name_is_no_bot(self):
        """The page has a word for a bot that is not known, and goes by None."""
        for nobody in (None, ""):
            data = dict(self.data, items=[dict(i, bot=nobody) for i in self.data["items"]],
                        messages=[dict(m, from_bot=nobody) for m in self.data["messages"]])
            v = build_view(data, self.now)
            self.assertEqual({r["bot"] for r in v["items"]}, {None}, repr(nobody))
            self.assertEqual([r["bot"] for r in v["attention"]["undelivered"]["rows"]], [None], repr(nobody))
            self.assertEqual(v["bots"], list(metrics.DESIGN_BOT_ORDER))  # no bot without a name joins the team

    def test_future_anchor_clamped_and_trend_shapes(self):
        v = build_view(self.data, self.now, "month", date(2027, 3, 1))
        self.assertEqual(v["period"]["anchor"], "2026-12-17")
        self.assertIsNone(v["period"]["next"])
        b = v["trend"]["buckets"]
        self.assertEqual(len(b), 31)
        self.assertTrue(all(x["future"] for x in b[17:]))
        day1 = b[1]  # Dec 2: item 4 created
        self.assertEqual(day1["opened"], {"Nexus": 1})
        self.assertEqual(b[2]["closed"], {"Nexus": 1})  # Dec 3: item 4 closed
        w = build_view(self.data, self.now, "week", date(2026, 12, 17), "weeks8")["trend"]["buckets"]
        self.assertEqual(len(w), 8)
        self.assertFalse(w[0]["covered"])  # before the oldest item: gap, not zero


class TodayTest(unittest.TestCase):
    """The chart of today: items per hour, bots and owner apart."""

    def hours(self, events, now, until=None, items=None, **kw):
        numbers = sorted(events)
        items = items or [{"number": n, "bot": "Nova", "created_at": ms(2025, 1, 1), "events_complete": 1, "first_seen": 1} for n in numbers]
        events = {n: [{"kind": "made", "at": ms(2025, 1, 1), "to_status": "planned", "actor_kind": "bot"}] + evs for n, evs in events.items()}
        data = {"items": items, "events": events, "syncs": [{"ok": 1, "finished_at": until or now}]}
        return metrics.today_hours(data, now, **kw)

    def ev(self, at, actor="bot", kind="commented", **more):
        return {"kind": kind, "at": at, "actor_kind": actor, **more}

    def test_items_are_counted_once_per_hour_and_side(self):
        use_zone(self, "Asia/Taipei")
        d = lambda h, m=0: ms(2026, 12, 17, h, m)
        t = self.hours({1: [self.ev(d(0)), self.ev(d(0, 59)), self.ev(d(1)), self.ev(d(1, 5), "owner"), self.ev(d(1, 6), "orca")],
                        2: [self.ev(d(1, 7)), self.ev(d(1, 8), kind="linked"),
                            self.ev(d(2), kind="status", from_status="waiting", to_status="waiting")]}, d(2, 30))
        self.assertEqual([(h["bot"], h["owner"]) for h in t["hours"]], [(1, 0), (2, 1), (0, 0)])
        self.assertEqual([h["at"] for h in t["hours"]], [d(0), d(1), d(2)])

    def test_midnight_belongs_to_the_new_day_of_this_computer(self):
        use_zone(self, "Asia/Taipei")
        events = {1: [self.ev(ms(2026, 12, 16, 23, 59)), self.ev(ms(2026, 12, 17, 0, 0))]}
        now = ms(2026, 12, 17, 0, 10)
        self.assertEqual(self.hours(events, now)["hours"], [{"at": ms(2026, 12, 17), "bot": 1, "owner": 0}])
        use_zone(self, "UTC")  # there it is still the day before, at 16:10
        t = self.hours(events, now)
        self.assertEqual((len(t["hours"]), t["hours"][-2]["bot"], t["hours"][-1]["bot"]), (17, 1, 1))

    def test_days_with_a_clock_change(self):
        use_zone(self, "America/New_York")
        for day, hours in ((ms(2025, 3, 10, 11, 30), 23), (ms(2025, 11, 3, 12, 30), 25)):  # 23:30 there
            t = self.hours({1: [self.ev(day)]}, day)
            self.assertEqual((len(t["hours"]), t["hours"][-1]["bot"]), (hours, 1))

    def test_an_hour_after_the_last_look_is_a_gap(self):
        use_zone(self, "Asia/Taipei")
        d = lambda h, m=0: ms(2026, 12, 17, h, m)
        events = {1: [self.ev(d(0, 5))]}
        self.assertEqual([h["bot"] for h in self.hours(events, d(3, 1), until=d(1, 30))["hours"]], [1, 0, None, None])
        t = self.hours(events, d(3, 1), until=d(1, 30), seen_ms=d(3))
        self.assertEqual(([h["bot"] for h in t["hours"]], t["until"]), ([1, 0, 0, 0], d(3)))

    def test_nothing_known_about_today_is_no_chart(self):
        use_zone(self, "Asia/Taipei")
        self.assertIsNone(self.hours({1: []}, ms(2026, 12, 17, 9), until=ms(2026, 12, 16, 20)))
        self.assertIsNone(metrics.today_hours({"items": [], "events": {}, "syncs": []}, ms(2026, 12, 17, 9)))

    def test_one_bot(self):
        use_zone(self, "Asia/Taipei")
        at = ms(2026, 12, 17, 0, 5)
        items = [{"number": n, "bot": b, "created_at": ms(2025, 1, 1), "events_complete": 1, "first_seen": 1} for n, b in ((1, "Nova"), (2, "Atlas"))]
        events = {1: [self.ev(at)], 2: [self.ev(at)]}
        self.assertEqual(self.hours(events, at, items=items)["hours"][0]["bot"], 2)
        self.assertEqual(self.hours(events, at, items=items, bot="Nova")["hours"][0]["bot"], 1)


if __name__ == "__main__":
    unittest.main()
