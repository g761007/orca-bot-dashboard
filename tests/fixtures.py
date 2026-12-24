"""Fictional Orca CLI data for tests. Nothing here comes from a real machine."""
import os
import time
from datetime import datetime, timedelta, timezone

TPE = timezone(timedelta(hours=8))


def ms(y, mo, d, h=0, mi=0):
    """Epoch ms of a Taipei wall-clock time."""
    return int(datetime(y, mo, d, h, mi, tzinfo=TPE).timestamp() * 1000)


def use_zone(test, name):
    """Give the test its own time zone, whatever the computer has, and restore it."""
    def switch(tz):
        if tz is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = tz
        time.tzset()
    test.addCleanup(switch, os.environ.get("TZ"))
    switch(name)


BOTS = ["Nova", "Atlas", "Muse", "Scout", "Builder", "Critic", "Sentinel", "Librarian", "Watchdog", "Nexus"]


def raw_item(number, bot, title, status, created, updated=None, closed=None, links=None, last_event="e1",
             description="Fictional description.", done_means="Fictional done-means."):
    return {
        "uid": "00000000-0000-4000-8000-%012d" % number,
        "number": number,
        "owner": {"botId": "11111111-2222-4333-8444-555555555555", "name": bot},
        "assignee": {"kind": "bot", "botId": "11111111-2222-4333-8444-555555555555", "name": bot},
        "title": title,
        "description": description,
        "doneMeans": done_means,
        "status": status,
        "chat": {"id": "chat-1", "kind": "chat", "title": "t"},
        "links": links or [],
        "lastEventId": last_event,
        "lastActivityAt": updated or created,
        "createdAt": created,
        "updatedAt": updated or created,
        "closedAt": closed,
    }


def raw_event(eid, kind, at, data=None, actor="bot"):
    return {"id": eid, "kind": kind, "actor": {"kind": actor, "botId": "b", "chatId": "c"},
            "data": data or {}, "at": at}


def raw_message(mid, from_handle, to_handle, created, delivered, payload="{}", mtype="handoff"):
    return {
        "id": mid, "run_id": "run_x", "delivery_contract": "current_delivery",
        "from_handle": from_handle, "to_handle": to_handle,
        "subject": "SECRET-SUBJECT", "body": "SECRET-BODY /Users/someone/file",
        "type": mtype, "priority": "normal", "thread_id": None, "payload": payload,
        "read": 0 if delivered is None else 1, "sequence": 1,
        "created_at": created, "delivered_at": delivered,
    }


class FakeCli:
    """Stands in for OrcaCli; records calls so tests can check incremental fetches."""

    def __init__(self, items_by_bot, events_by_item, messages, chats=None, fail=None):
        self.items_by_bot = items_by_bot
        self.events_by_item = events_by_item
        self.messages = messages
        self.chats_by_bot = chats or {}
        self.fail = fail or set()
        self.event_calls = []

    def bots(self):
        if "bots" in self.fail:
            from dashboard.orca_cli import OrcaError
            raise OrcaError("orca_failed", command="bot list", exit=1)
        return list(BOTS)

    def chats(self, bot):
        return self.chats_by_bot.get(bot, [])

    def items(self, bot):
        return self.items_by_bot.get(bot, [])

    def events(self, number, after=None):
        self.event_calls.append((number, after))
        evs = self.events_by_item.get(number, [])
        if after:
            ids = [e["id"] for e in evs]
            evs = evs[ids.index(after) + 1:] if after in ids else []
        return evs

    def inbox(self):
        if "inbox" in self.fail:
            from dashboard.orca_cli import OrcaError
            raise OrcaError("orca_failed", command="orchestration inbox", exit=1)
        return self.messages
