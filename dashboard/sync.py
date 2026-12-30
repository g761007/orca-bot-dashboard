"""Copy Orca items, events and message metadata into the local SQLite store."""
import copy
import hashlib
import json
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from . import messages, pictures, store
from .messages import Problem
from .orca_cli import RECENT_ITEMS, OrcaCli, OrcaError
from .privacy import mask_text, pr_ref_parts, pr_url

OWNER_LABEL = "擁有者"  # as stored since the first version; the pages go by actor_kind and translate it
RETRY_ALWAYS_MS = 2 * 3600000
RETRY_EVERY = 8  # rounds, about two hours
# Filling in the pictures of older comments. The page of a first start waits for it, so a slow Orca must not
# keep it long: no more after so many timeouts, or after this time. The next sync goes on.
PICTURES_TIMEOUT_S, PICTURES_TIMEOUTS, PICTURES_FOR_S = 15, 3, 30

_lock = threading.Lock()  # held by a full sync
_writing = threading.Lock()  # held by a full sync or a look at the newest items


def now_ms():
    return int(time.time() * 1000)


def iso_to_ms(s):
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


def _pr_refs(links):
    refs = []
    for link in links or []:
        ref = None
        if link.get("kind") == "pr":
            ref = link.get("ref")
        elif link.get("kind") == "dispatch" and isinstance(link.get("pr"), dict):
            ref = link["pr"].get("ref")
        if ref and pr_ref_parts(ref) and ref not in refs:
            refs.append(ref)
    return refs


def _http_url(s):
    """Keep a plain http(s) URL only if masking leaves it untouched."""
    if isinstance(s, str) and s.lower().startswith(("http://", "https://")) and mask_text(s) == s:
        return s
    return None


def parse_links(links):
    """Links for the detail view, masked: [{kind, label, url, state}]."""
    out = []
    for link in links or []:
        kind = link.get("kind")
        pr = link.get("pr") if isinstance(link.get("pr"), dict) else None
        if kind == "pr":
            ref = link.get("ref") or ""
            title = (pr or {}).get("title")
            label = ref + ("　" + title if title else "")
            url, state = pr_url(ref), (pr or {}).get("state")
        elif kind == "dispatch":
            label = link.get("title") or "dispatch"
            url = pr_url((pr or {}).get("ref"))
            state = link.get("state")
        else:
            label = link.get("ref") or link.get("title") or kind or ""
            url, state = _http_url(link.get("ref")), None
        out.append({"kind": kind, "label": mask_text(label), "url": url,
                    "state": mask_text(state) if state else None})
    return out


def parse_item(raw):
    owner = (raw.get("owner") or {}).get("name") or (raw.get("assignee") or {}).get("name")
    desc, done = raw.get("description"), raw.get("doneMeans")
    return {
        "number": int(raw["number"]),
        "bot": owner,
        "title": mask_text(raw.get("title")),
        "status": raw.get("status"),
        "created_at": raw.get("createdAt"),
        "updated_at": raw.get("updatedAt"),
        "last_activity_at": raw.get("lastActivityAt"),
        "closed_at": raw.get("closedAt"),
        "pr_refs": _pr_refs(raw.get("links")),
        # Orca sends null for a field that was never filled in; "" here means
        # "empty", NULL in the store means "content never synced".
        "description": mask_text(desc),
        "done_means": mask_text(done),
        "links": parse_links(raw.get("links")),
    }


def bot_ids(raw_items):
    """{botId: bot name} from item owners/assignees, to name comment authors."""
    out = {}
    for raw in raw_items:
        for who in (raw.get("owner"), raw.get("assignee")):
            if isinstance(who, dict) and who.get("botId") and who.get("name"):
                out[who["botId"]] = who["name"]
    return out


def _comment_text(data):
    """The text of a comment, then the questions it lacks, then a line that counts its images.

    That line is stored in Chinese; text.py leaves it out and the pages show the pictures instead.
    """
    parts = [data.get("text") or ""]
    ask = data.get("ask") if isinstance(data.get("ask"), dict) else {}
    for q in ask.get("questions") or []:
        if q.get("prompt") and q["prompt"] in parts[0]:
            continue  # the bot already wrote the question into the comment
        prompt, labels = q.get("prompt") or "", [o.get("label", "") for o in q.get("options") or [] if isinstance(o, dict)]
        between, around = (" / ", " (%s)") if "".join([prompt, *labels]).isascii() else ("／", "（%s）")
        opts = between.join(labels)
        parts.append("• %s%s" % (prompt, around % opts if opts else ""))
    if data.get("images"):
        parts.append(pictures.LINE % len(data["images"]))
    return "\n".join(p for p in parts if p) or None


def parse_event(raw, bots_by_id=None):
    data = raw.get("data") or {}
    kind = raw.get("kind")
    actor = raw.get("actor") or {}
    from_s = to_s = text = None
    if kind == "status":
        from_s, to_s = data.get("from"), data.get("to")
        text = data.get("note")
    elif kind == "made":
        to_s = data.get("status")
    elif kind == "commented":
        text = _comment_text(data)
    if actor.get("kind") == "owner":
        author = OWNER_LABEL
    else:
        author = (bots_by_id or {}).get(actor.get("botId")) or actor.get("kind")
    return {
        "event_id": raw["id"],
        "kind": kind,
        "actor_kind": actor.get("kind"),
        "at": raw.get("at"),
        "from_status": from_s,
        "to_status": to_s,
        "author": mask_text(author) if author else None,
        "text": mask_text(text) if text else None,
        "images": pictures.parse(data.get("images")) if kind == "commented" else None,
    }


def _handle_bot(handle, chat_bots):
    if handle and handle.startswith("orca_session_id:"):
        return chat_bots.get(handle.split(":", 1)[1])
    return None


def parse_message(raw, chat_bots, bot_names):
    """Message metadata only. Body and payload text are never kept."""
    from_bot = _handle_bot(raw.get("from_handle"), chat_bots)
    if not from_bot:
        try:
            payload = json.loads(raw.get("payload") or "{}")
        except ValueError:
            payload = {}
        for key in ("botAnswer", "botRequest"):
            name = (payload.get(key) or {}).get("from") if isinstance(payload.get(key), dict) else None
            if name in bot_names:
                from_bot = name
                break
    to_bot = _handle_bot(raw.get("to_handle"), chat_bots)
    return {
        "key": hashlib.sha256(str(raw["id"]).encode()).hexdigest()[:24],
        "type": raw.get("type"),
        "from_bot": from_bot,
        "to_bot": to_bot,
        "created_at": iso_to_ms(raw.get("created_at")),
        "delivered_at": iso_to_ms(raw.get("delivered_at")),
        "read": 1 if raw.get("read") else 0,
    }


def _fetch_events(cli, number, after, bots_by_id):
    return [parse_event(e, bots_by_id) for e in cli.events(number, after=after)]


def _try_again(state, raw, now, round_number):
    """Whether to read an item again that could not be read completely the last time.

    In every round for two hours after it changed or was first seen, because
    most trouble is short. After that in every eighth round, because some
    items may never work.
    """
    fresh = max(state["first_seen"], raw.get("lastActivityAt") or 0)
    return now - fresh < RETRY_ALWAYS_MS or round_number % RETRY_EVERY == 0


def run_sync(db_path, cli=None, log=print, workers=4):
    """One full sync. Returns (ok, error), the error in English for the terminal.

    Never raises for errors of Orca or the database.
    """
    if not _lock.acquire(blocking=False):
        return False, str(Problem("sync_running"))
    conn = None
    try:
        with _writing:
            conn = store.connect(db_path, log=log)
            return _run(conn, cli, log, workers)
    except sqlite3.Error as e:  # so this round could not be recorded either
        return False, str(Problem("db_not_written", reason=str(e)))
    finally:
        if conn:
            conn.close()
        _lock.release()


def run_recent(db_path, cli, workers=4):
    """Between two full syncs: store what is new among the items that changed last.

    Returns (raw items, number of items with something new, errors of single items), or None while a
    full sync runs and before the first good one. Writes no row into syncs, because
    it does not look at everything. Raises OrcaError and sqlite3.Error.
    """
    if _lock.locked() or not _writing.acquire(blocking=False):
        return None
    conn = None
    try:
        conn = store.connect(db_path)
        if not conn.execute("SELECT 1 FROM syncs WHERE ok=1 LIMIT 1").fetchone():
            return None
        started, errors = now_ms(), []
        bots = cli.bots()
        for b in bots:
            store.upsert_bot(conn, b, started)
        conn.commit()  # nobody else could write while Orca is asked
        with ThreadPoolExecutor(max_workers=workers) as pool:
            pages = list(pool.map(cli.recent_items, bots))
        raw_items = []
        for b, page in zip(bots, pages):
            # A full page with nothing but news: there may be more behind it.
            if len(page) >= RECENT_ITEMS and all(_is_new(conn, raw) for raw in page):
                page = cli.items(b)
            raw_items.extend(page)
        found, _, _ = _store_items(conn, cli, raw_items, started, errors, workers)
        return raw_items, found, errors
    finally:
        if conn:
            conn.close()
        _writing.release()


def is_syncing():
    return _lock.locked()


def _is_new(conn, raw):
    state = store.item_sync_state(conn, int(raw["number"]))
    return not state or state["item_last_event_id"] != raw.get("lastEventId")


def _store_items(conn, cli, raw_items, started, errors, workers, round_number=None):
    """Store the items and the events they are missing. Returns (items with something to read, new events, incomplete).

    round_number is for a full sync, which also tries again what could not be read completely before.
    """
    bots_by_id = bot_ids(raw_items)
    need_events = []
    for raw in raw_items:
        row = parse_item(raw)
        new, state = _is_new(conn, raw), store.item_sync_state(conn, row["number"])
        store.upsert_item(conn, row, started)
        last_id = raw.get("lastEventId")
        if state and state["events_complete"] and state["content_synced"]:
            if new:
                need_events.append((row["number"], state["events_cursor"], last_id))
        # Not everything is here, so read all events. events_complete without
        # content_synced is a v1 database: comments and notes are filled in once.
        elif new or round_number is not None and (state["events_complete"] or _try_again(state, raw, started, round_number)):
            need_events.append((row["number"], None, last_id))
    conn.commit()

    events_added = incomplete = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_fetch_events, cli, n, after, bots_by_id) for n, after, _ in need_events]
        for (number, _, last_id), fut in zip(need_events, futures):
            try:
                evs = fut.result()
            except Exception as e:  # one unreadable item must not stop the others
                errors.append(e if isinstance(e, OrcaError)
                              else Problem("item_unreadable", number=number, type=type(e).__name__))
                store.mark_events_unread(conn, number, last_id)
                incomplete += 1
            else:
                events_added += store.insert_events(conn, number, evs)
                cursor = evs[-1]["event_id"] if evs else None
                incomplete += not store.mark_events_read(conn, number, last_id, cursor)
            conn.commit()
    return len(need_events), events_added, incomplete


def _fill_in_pictures(conn, cli, listed, round_number, log, workers):
    """Ask Orca once for the pictures of comments that an older version stored without them.

    listed: the numbers of all items that Orca has now. Each item is finished on its own, and what was
    found stands in its comments, so the next sync asks only for the rest. An item that cannot be read
    is no failure of the sync: nothing new is missing.
    """
    wanted = store.comments_without_pictures(conn)
    if not wanted:
        return
    cli = copy.copy(cli)
    cli.timeout = PICTURES_TIMEOUT_S
    first = round_number % len(wanted)  # another one each time, so that a few slow items cannot block the others
    numbers = [*wanted][first:] + [*wanted][:first]
    end, timeouts, filled, refused = time.monotonic() + PICTURES_FOR_S, 0, 0, []

    def fill_in(number, read, whole):
        images = {}
        for event_id, count in wanted[number]["comments"].items():
            if event_id in read or whole:  # not in the whole history: it is gone from Orca
                known = read.get(event_id)
                images[event_id] = known if known and known != "[]" else pictures.unknown(count)
        store.set_pictures(conn, number, images)
        conn.commit()
        return len(images)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        while numbers and timeouts < PICTURES_TIMEOUTS and time.monotonic() < end:
            some, numbers = numbers[:workers], numbers[workers:]
            for number, future in [(n, pool.submit(_fetch_events, cli, n, None, None)) for n in some]:
                try:
                    read = {e["event_id"]: e["images"] for e in future.result()}
                except Exception as e:  # OrcaError, or an answer of another shape
                    code = getattr(e, "code", None)
                    timeouts += code == "orca_timeout"
                    if number not in listed and code in ("orca_failed", "orca_error"):
                        refused.append(number)
                else:
                    filled += fill_in(number, read, number not in listed or wanted[number]["last_event_id"] in read)
    if refused:  # Orca removed these items, unless it is just closing and refuses everything
        try:
            cli.bots()
        except OrcaError:
            refused = []
        filled += sum(fill_in(number, {}, True) for number in refused)
    log("pictures: looked up for %d of %d older comments" % (filled, sum(len(i["comments"]) for i in wanted.values())))


def _run(conn, cli, log, workers):
    started = now_ms()
    sync_id = store.start_sync(conn, started)
    items_seen = events_added = messages_seen = 0
    errors = []
    try:
        cli = cli or OrcaCli()
        bots = cli.bots()
        for b in bots:
            store.upsert_bot(conn, b, started)
        conn.commit()

        chat_bots = {}
        for b in bots:
            try:
                for c in cli.chats(b):
                    chat_bots[c["id"]] = b
            except OrcaError as e:
                errors.append(e)

        raw_items = []
        for b in bots:
            raw_items.extend(cli.items(b))
        items_seen = len(raw_items)
        found, events_added, incomplete = _store_items(conn, cli, raw_items, started, errors, workers, sync_id)
        log("items: %d (%d with something new)" % (items_seen, found))
        log("events: %d new" % events_added + (" (%d items could not be read completely; they will be read again)" % incomplete if incomplete else ""))

        for raw in cli.inbox():
            store.upsert_message(conn, parse_message(raw, chat_bots, set(bots)), started)
            messages_seen += 1
        conn.commit()
        log("messages: %d" % messages_seen)
        _fill_in_pictures(conn, cli, {int(raw["number"]) for raw in raw_items}, sync_id, log, workers)
    except OrcaError as e:
        errors.append(e)
    except Exception as e:  # keep the service alive; record the failure
        errors.append(Problem("unexpected", detail="%s: %s" % (type(e).__name__, e)))
    store.finish_sync(conn, sync_id, now_ms(), not errors, messages.to_text(errors[:3]) if errors else None,
                      items_seen, events_added, messages_seen)
    return not errors, mask_text("; ".join(map(str, errors[:3]))) if errors else None
