"""Counts per day for the small charts, and which days they may speak about."""
import os
import tempfile
import unittest

from dashboard import metrics, store
from dashboard.board import build_board, question_to_owner
from dashboard.metrics import DAY_MS, build_view, missing_items, week_charts
from dashboard.priority import build_priority
from dashboard.projects import ProjectMap
from dashboard.wall import build_wall
from tests.fixtures import ms, use_zone

NOW = ms(2026, 12, 24, 16)
START = ms(2026, 12, 1)
PM = ProjectMap({"Alpha": [], "Beta": []})


def item(number, status="in_progress", created=START, title="Alpha：t", bot="Nova", closed=None, **kw):
    return dict({"number": number, "bot": bot, "title": title, "status": status, "created_at": created,
                 "updated_at": created, "last_activity_at": created, "closed_at": closed, "pr_refs": [],
                 "events_complete": 1, "content_synced": 1, "first_seen": START}, **kw)


def made(at, to="planned", author="Nova"):
    return {"kind": "made", "at": at, "from_status": None, "to_status": to, "author": author}


def moved(at, frm, to, author="Nova", note=None):
    return {"kind": "status", "at": at, "from_status": frm, "to_status": to, "author": author, "note": note}


def comment(at, author="Nova"):
    return {"kind": "commented", "at": at, "from_status": None, "to_status": None, "author": author}


def data(items, events=None, ok_at=NOW):
    evs = {i["number"]: [made(i["created_at"])] for i in items}
    evs.update(events or {})
    return {"bots": ["Nova", "Atlas"], "items": items, "events": evs, "messages": [],
            "syncs": [{"ok": 1, "finished_at": ok_at, "error": None}] if ok_at else []}


def day(d, h=12, mi=0):
    return ms(2026, 12, d, h, mi)


class EnteredTest(unittest.TestCase):
    def setUp(self):
        use_zone(self, "Asia/Taipei")

    def test_items_are_counted_once_a_day_and_notes_are_not_entries(self):
        d = data([item(1, "waiting"), item(2, "waiting")], {
            1: [made(START), moved(day(20), "planned", "waiting"), moved(day(20, 13), "waiting", "in_progress"),
                moved(day(20, 14), "in_progress", "waiting"),           # the same item again on the same day
                moved(day(22), "waiting", "waiting", note="newer")],    # a new note, not an entry
            2: [made(START), moved(day(20, 0), "planned", "waiting"), moved(day(24), "in_progress", "waiting")]})
        week = week_charts(d, NOW)
        self.assertEqual(week["days"], ["2026-12-%d" % d for d in range(18, 25)])
        self.assertEqual(week["entered"]["waiting"], [0, 0, 2, 0, 0, 0, 1])
        self.assertEqual(week["entered"]["in_progress"], [0, 0, 1, 0, 0, 0, 0])

    def test_creating_an_item_enters_its_first_status(self):
        week = week_charts(data([item(1, "planned", created=day(18, 0)), item(2, created=day(17, 23, 59))]), NOW)
        self.assertEqual(week["entered"]["planned"], [1, 0, 0, 0, 0, 0, 0])

    def test_closed_uses_the_closing_time_and_includes_canceled(self):
        d = data([item(1, "done", closed=day(19)), item(2, "canceled", closed=day(19, 23)),
                  item(3, "done", closed=None)])  # closed at an unknown time: on no day, least of all today
        self.assertEqual(week_charts(d, NOW)["entered"]["closed"], [0, 2, 0, 0, 0, 0, 0])

    def test_days_follow_the_clock_changes(self):
        use_zone(self, "America/New_York")
        late, next_day = 1762145999000, 1762146000000  # 23:59:59 on 11-02, a day of 25 hours, and 00:00 on 11-03
        d = data([item(1, "done", 1760000000000, closed=late), item(2, "done", 1760000000000, closed=next_day)],
                 ok_at=next_day + 3600000)
        week = week_charts(d, next_day + 3600000)
        self.assertEqual((week["days"][-2:], week["entered"]["closed"][-2:]), (["2025-11-02", "2025-11-03"], [1, 1]))

    def test_the_wall_counts_only_the_chosen_bot(self):
        d = data([item(1, "waiting", bot="Nova"), item(2, "waiting", bot="Atlas")], {
            1: [made(START), moved(day(20), "planned", "waiting")], 2: [made(START), moved(day(21), "planned", "waiting")]})
        self.assertEqual(week_charts(d, NOW)["entered"]["waiting"], [0, 0, 1, 1, 0, 0, 0])
        self.assertEqual(week_charts(d, NOW, "Atlas")["entered"]["waiting"], [0, 0, 0, 1, 0, 0, 0])

    def test_item_of_two_projects_counts_once(self):
        d = data([item(1, "done", title="Alpha 和 Beta：共用", closed=day(23))])
        self.assertEqual(week_charts(d, NOW)["entered"]["closed"], [0, 0, 0, 0, 0, 1, 0])


class ActivityTest(unittest.TestCase):
    def test_changes_and_comments_belong_to_the_bot_that_made_them(self):
        use_zone(self, "Asia/Taipei")
        d = data([item(1, "waiting", bot="Nova")], {1: [
            made(START), moved(day(23), "planned", "waiting", "Atlas"), comment(day(23, 13), "Atlas"),
            moved(day(23, 14), "waiting", "waiting", "Atlas"),        # only a newer note
            comment(day(24), "Nova"), comment(day(24), "擁有者"), comment(day(24), None),
            {"kind": "linked", "at": day(24), "from_status": None, "to_status": None, "author": "Nova"}]})
        v = build_view(d, NOW, project_map=PM)
        self.assertEqual(v["week"]["activity"], {"Nova": [0, 0, 0, 0, 0, 0, 1], "Atlas": [0, 0, 0, 0, 0, 2, 0]})


class KnownDaysTest(unittest.TestCase):
    """A chart may only say 0 when nothing can be missing."""

    def setUp(self):
        use_zone(self, "Asia/Taipei")

    def test_complete_from_the_first_item_even_before_the_first_sync(self):
        d = data([item(1, "planned", created=day(20, 9), first_seen=day(23)), item(2, created=day(23), first_seen=day(23))])
        week = week_charts(d, NOW)["entered"]
        self.assertEqual(week["planned"], [None, None, 1, 0, 0, 1, 0])
        self.assertEqual(week["closed"], [None, None, 0, 0, 0, 0, 0])

    def test_a_missing_number_is_a_gap_until_the_next_item_was_seen(self):
        items = [item(1, created=day(18)), item(2, created=day(19, 9)), item(4, created=day(20), first_seen=day(21, 9)),
                 item(5, created=day(23), first_seen=day(23))]
        self.assertEqual(missing_items(items), [(day(19, 9), day(21, 9))])
        week = week_charts(data(items), NOW)["entered"]
        self.assertEqual(week["planned"], [1, None, None, None, 0, 1, 0])
        self.assertEqual(week["closed"], [0, None, None, None, 0, 0, 0])
        buckets = build_view(data(items), NOW, "week", project_map=PM)["trend"]["buckets"]  # Mon 12-21 to Sun 12-27
        self.assertEqual([b["covered"] for b in buckets], [False, True, True, True, False, False, False])

    def test_numbers_missing_at_the_start_hide_everything_before_the_first_sync(self):
        items = [item(8, created=day(19), first_seen=day(22, 10)), item(9, created=day(23), first_seen=day(23))]
        self.assertEqual(week_charts(data(items), NOW)["entered"]["closed"], [None, None, None, None, None, 0, 0])

    def test_lost_events_hide_status_changes_but_not_closing_times(self):
        d = data([item(1, "done", created=day(18), closed=day(21)), item(2, "done", created=day(18), closed=day(22))],
                 {1: [moved(day(20), "planned", "in_progress")]})  # what came before was removed
        week = week_charts(d, NOW, roster=["Nova"])
        self.assertEqual(week["entered"]["in_progress"], [None, None, None, 0, 0, 0, 0])
        self.assertEqual(week["activity"]["Nova"], [None, None, None, 0, 0, 0, 0])
        self.assertEqual(week["entered"]["closed"], [0, 0, 0, 1, 1, 0, 0])

    def test_nothing_is_claimed_after_the_last_good_sync(self):
        d = data([item(1, "planned", created=day(16))], ok_at=day(22, 15))
        self.assertEqual(week_charts(d, NOW)["days"][-1], "2026-12-22")
        buckets = build_view(d, NOW, "week", project_map=PM)["trend"]["buckets"]
        self.assertEqual([b["covered"] for b in buckets], [True, True, False, False, False, False, False])

    def test_an_empty_database_claims_nothing(self):
        week = week_charts(data([], ok_at=None), NOW)
        self.assertEqual({n for counts in week["entered"].values() for n in counts}, {None})

    def test_the_last_good_sync_is_found_behind_many_failed_ones(self):
        with tempfile.TemporaryDirectory() as tmp:
            conn = store.connect(os.path.join(tmp, "t.sqlite3"))
            store.finish_sync(conn, store.start_sync(conn, 1000), 2000, True)
            for n in range(60):
                store.finish_sync(conn, store.start_sync(conn, 3000 + n), 4000 + n, False, "Orca 沒開")
            loaded = store.load_all(conn)
            conn.close()
        self.assertEqual(metrics.last_ok_sync(loaded)["finished_at"], 2000)
        self.assertEqual(len(loaded["syncs"]), 51)
        sync = build_view(loaded, NOW, project_map=PM)["sync"]
        # A sentence that an older version stored is still there, marked as such.
        self.assertEqual((sync["last_ok_at"], sync["last_error"]), (2000, [{"code": "old_text", "text": "Orca 沒開"}]))


class MissingTimeTest(unittest.TestCase):
    """Orca may one day leave a time out. That is a gap, not an error page and not today."""

    def test_no_event_without_a_time_breaks_a_page(self):
        use_zone(self, "Asia/Taipei")
        whole = [made(day(19)), moved(day(20), "planned", "needs_you"), comment(day(20)), moved(day(21), "needs_you", "done")]
        for status in metrics.ALL_STATUSES:
            for lost in ([0], [1], [2], [3], [1, 2], [0, 1, 2, 3]):
                with self.subTest(status=status, lost=lost):
                    evs = [dict(e, at=None) if n in lost else e for n, e in enumerate(whole)]
                    evs.sort(key=lambda e: e["at"] or 0)  # SQLite puts a missing time first
                    d = data([item(1, status, created=day(19), last_activity_at=None, updated_at=day(21))], {1: evs})
                    view = build_view(d, NOW, project_map=PM)
                    # Something happened on a day nobody knows, so no day since the item was made can say 0.
                    self.assertEqual(view["week"]["entered"]["waiting"], [None] * 7)
                    self.assertEqual(view["items"][0]["last_activity_at"], max([e["at"] for e in evs if e["at"]], default=day(21)))
                    build_wall(d, NOW, PM, closed="all")
                    content = {"description": None, "events": [dict(e, text="要嗎？") for e in evs]}
                    build_priority(view, d, PM, lambda n: content)
                    build_board(d, NOW, PM, "Alpha", lambda n: content, closed="all")

    def test_items_without_times(self):
        use_zone(self, "Asia/Taipei")
        d = data([item(1, "planned", created=None, updated_at=None, last_activity_at=None), item(2, "done", created=None)],
                 {1: [], 2: []})
        view = build_view(d, NOW, project_map=PM)
        self.assertEqual((view["counts"]["created"], view["counts"]["done"], view["counts"]["planned"]), (0, 0, 1))
        self.assertFalse(any(b["covered"] for b in view["trend"]["buckets"]))
        build_wall(d, NOW, PM)

    def test_a_comment_without_a_time_is_not_taken_for_the_question(self):
        content = {"description": None, "events": [
            dict(comment(None), text="不是問題？"), dict(made(day(19)), text=None)]}
        self.assertEqual(question_to_owner(content), (None, 0))


class PriorityTest(unittest.TestCase):
    def build(self, items, events, project_map=PM):
        d = data(items, events)
        ask = {"description": None, "events": [
            {"kind": "status", "at": 5, "to_status": "needs_you", "text": None},
            {"kind": "commented", "at": 5, "to_status": None, "text": "細節。\n\n1. 要計時嗎？\n   - 要\n\n2. 要存檔嗎？\n   - 要"}]}
        view = build_view(d, NOW, project_map=project_map)
        return build_priority(view, d, project_map, lambda n: ask)

    def test_oldest_first_with_the_question_and_a_limit(self):
        items = [item(n, "needs_you") for n in range(1, 8)]
        events = {n: [made(START), moved(NOW - n * DAY_MS, "planned", "needs_you")] for n in range(1, 8)}
        rows = self.build(items, events)["needs_you"]
        self.assertEqual([r["number"] for r in rows], [7, 6, 5, 4, 3])
        self.assertEqual(rows[0], {"number": 7, "title": "t", "question": "要計時嗎？", "questions": 2})

    def test_three_longest_waits_with_reason_and_warning(self):
        items = [item(n, "waiting") for n in range(1, 6)]
        events = {n: [made(START), moved(NOW - at, "planned", "waiting", note="等 %d" % n)]
                  for n, at in ((1, DAY_MS), (2, DAY_MS + 1), (3, 3 * DAY_MS), (4, 1000))}
        events[5] = [moved(day(23), "waiting", "waiting", note="x")]  # nobody knows since when
        rows = self.build(items, events)["waiting"]
        self.assertEqual([(r["number"], r["note"], r["overdue"]) for r in rows],
                         [(3, "等 3", True), (2, "等 2", True), (1, "等 1", False)])  # exactly 24 hours: no warning yet

    def test_works_with_a_broken_projects_file(self):
        rows = self.build([item(1, "waiting")], {1: [made(START), moved(day(23), "planned", "waiting", note="x")]}, None)
        self.assertEqual(rows["waiting"][0]["title"], "Alpha：t")


if __name__ == "__main__":
    unittest.main()
