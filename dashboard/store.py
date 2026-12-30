"""Local SQLite copy of Orca data. Rows are inserted or updated, never deleted.

Only what the page needs is stored. Item titles and content (description,
done-means, links, status notes, comments) are kept so they survive Orca
pruning; they are masked with privacy.mask_text before they get here. No message text and no
internal ids (message ids are kept as a one-way hash for upserts). Pictures stay where Orca has
them; pictures.py says what is stored of them.
"""
import json
import os
import shlex
import sqlite3
from urllib.parse import quote

from . import pictures
from .privacy import mask_text

# Raise this when privacy.py gets new rules: every database is then masked again, once.
MASK_VERSION = 1
# How long to try again while another program has locked the database.
WRITE_WAIT_S, READ_WAIT_S = 30, 5

SCHEMA = """
CREATE TABLE IF NOT EXISTS bots (
  name TEXT PRIMARY KEY,
  first_seen INTEGER NOT NULL,
  last_seen INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS items (
  number INTEGER PRIMARY KEY,
  bot TEXT,
  title TEXT,
  status TEXT,
  created_at INTEGER,
  updated_at INTEGER,
  last_activity_at INTEGER,
  closed_at INTEGER,
  pr_refs TEXT NOT NULL DEFAULT '[]',
  item_last_event_id TEXT,      -- item.lastEventId when events were last fetched
  events_cursor TEXT,           -- id of the last event we have stored
  events_complete INTEGER NOT NULL DEFAULT 0,
  description TEXT,             -- masked; NULL = never seen
  done_means TEXT,              -- masked
  links TEXT,                   -- masked JSON list of {kind, label, url, state}
  content_synced INTEGER NOT NULL DEFAULT 0,  -- 1 once all events were re-read with text
  first_seen INTEGER NOT NULL,
  last_seen INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
  item_number INTEGER NOT NULL,
  event_id TEXT NOT NULL,
  kind TEXT,
  actor_kind TEXT,
  at INTEGER,
  from_status TEXT,
  to_status TEXT,
  author TEXT,                  -- bot name, 擁有者, or actor kind
  text TEXT,                    -- masked comment text or status note
  images TEXT,                  -- JSON list of {file, name, bytes}, name masked; NULL = never asked for
  PRIMARY KEY (item_number, event_id)
);
CREATE TABLE IF NOT EXISTS messages (
  key TEXT PRIMARY KEY,
  type TEXT,
  from_bot TEXT,
  to_bot TEXT,
  created_at INTEGER,
  delivered_at INTEGER,
  read INTEGER,
  first_seen INTEGER NOT NULL,
  last_seen INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS syncs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  started_at INTEGER NOT NULL,
  finished_at INTEGER,
  ok INTEGER,
  error TEXT,
  items_seen INTEGER,
  events_added INTEGER,
  messages_seen INTEGER
);
CREATE TABLE IF NOT EXISTS settings_saved (
  saved INTEGER NOT NULL        -- a row: there was a settings.json, so without one something is wrong
);
"""

# Columns added after v1; existing databases get them via ALTER TABLE.
_ADDED_COLUMNS = {
    "items": [("description", "TEXT"), ("done_means", "TEXT"), ("links", "TEXT"),
              ("content_synced", "INTEGER NOT NULL DEFAULT 0")],
    "events": [("author", "TEXT"), ("text", "TEXT"), ("images", "TEXT")],
}


# Every column with text from Orca that is masked when it is written. Names of bots and projects,
# pull requests, statuses and message types are stored as they are.
_MASKED_COLUMNS = {
    "items": ("title", "description", "done_means", "links"),
    "events": ("author", "text", "images"),
    "syncs": ("error",),
}


def connect(path, log=print):
    """For the sync and the start. Creates the tables, or brings an older database up to date."""
    conn = sqlite3.connect(path, timeout=WRITE_WAIT_S)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(SCHEMA)
        for table, cols in _ADDED_COLUMNS.items():
            have = {r["name"] for r in conn.execute("PRAGMA table_info(%s)" % table)}
            for name, decl in cols:
                if name not in have:
                    conn.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, name, decl))
        conn.commit()
        changed = mask_stored_texts(conn)
        if changed is not None:
            _drop_old_bytes(conn, path, changed, log)
    except BaseException:
        conn.close()
        raise
    return conn


def connect_readonly(path):
    """For answering the pages: no schema work, and nothing can be written."""
    conn = sqlite3.connect("file:%s?mode=ro" % quote(os.path.abspath(path)), uri=True, timeout=READ_WAIT_S)
    conn.row_factory = sqlite3.Row
    return conn


def upsert_bot(conn, name, now):
    conn.execute(
        "INSERT INTO bots(name, first_seen, last_seen) VALUES(?,?,?) "
        "ON CONFLICT(name) DO UPDATE SET last_seen=excluded.last_seen",
        (name, now, now),
    )


def upsert_item(conn, row, now):
    conn.execute(
        """INSERT INTO items(number, bot, title, status, created_at, updated_at,
             last_activity_at, closed_at, pr_refs, description, done_means, links,
             first_seen, last_seen)
           VALUES(:number,:bot,:title,:status,:created_at,:updated_at,
             :last_activity_at,:closed_at,:pr_refs,:description,:done_means,:links,:now,:now)
           ON CONFLICT(number) DO UPDATE SET bot=excluded.bot, title=excluded.title,
             status=excluded.status, created_at=excluded.created_at,
             updated_at=excluded.updated_at, last_activity_at=excluded.last_activity_at,
             closed_at=excluded.closed_at,
             -- an empty value from Orca never replaces stored content (pruning);
             -- the pull requests come from the links, so they stay or change together
             pr_refs=CASE WHEN excluded.links='[]' THEN items.pr_refs ELSE excluded.pr_refs END,
             description=COALESCE(NULLIF(excluded.description, ''), items.description,
                                  excluded.description),
             done_means=COALESCE(NULLIF(excluded.done_means, ''), items.done_means,
                                 excluded.done_means),
             links=COALESCE(NULLIF(excluded.links, '[]'), items.links, excluded.links),
             last_seen=excluded.last_seen""",
        dict(row, pr_refs=json.dumps(row["pr_refs"]),
             description=row.get("description"), done_means=row.get("done_means"),
             links=json.dumps(row.get("links") or [], ensure_ascii=False), now=now),
    )


def _mask_json(stored):
    """The links and the error of a sync are JSON, a list of objects, so their texts are masked one by
    one, and so are the pictures of a comment, whose file has to stay as it is to be found.
    As in sync.parse_links, an address that would have to be masked is no address any more."""
    try:
        rows = json.loads(stored)
    except (ValueError, RecursionError):
        rows = None
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        return mask_text(stored)  # an error that an older version stored as a sentence
    masked = [{key: value if not isinstance(value, str) or key == "file" or mask_text(value) == value
               else None if key == "url" else mask_text(value) for key, value in row.items()} for row in rows]
    return stored if masked == rows else json.dumps(masked, ensure_ascii=False)


def mask_stored_texts(conn):
    """Mask what was stored under older rules, also for items Orca no longer has.

    Done once per MASK_VERSION, which is kept in the file. All in one
    transaction together with that number: an interrupted run leaves everything
    as it was, and the next start begins again. Returns how many texts changed,
    or None when there was nothing to look at: done before, or a new database.
    """
    def done():
        return conn.execute("PRAGMA user_version").fetchone()[0] >= MASK_VERSION

    if done():
        return None
    seen = changed = 0
    conn.execute("BEGIN IMMEDIATE")
    try:
        if not done():  # another process may have been faster
            for table, columns in _MASKED_COLUMNS.items():
                for row in conn.execute("SELECT rowid AS id, %s FROM %s" % (", ".join(columns), table)).fetchall():
                    seen += 1
                    for column in columns:
                        old = row[column]
                        new = old and (_mask_json(old) if column in ("links", "error", "images") else mask_text(old))
                        if new != old:
                            conn.execute("UPDATE %s SET %s=? WHERE rowid=?" % (table, column), (new, row["id"]))
                            changed += 1
            conn.execute("PRAGMA user_version=%d" % MASK_VERSION)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return changed if seen else None


def _drop_old_bytes(conn, path, changed, log):
    """SQLite leaves replaced text in unused parts of its file and in -wal. This writes the file anew.

    The masking is valid without it, so a failure is no reason to stop, only to say what is left to do.
    """
    done = "Texts stored earlier are masked again under the new rules (%d changed)" % changed
    try:
        conn.execute("VACUUM")
        if conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]:
            raise sqlite3.OperationalError("another program has the database open")
        log(done)
    except sqlite3.Error as e:
        log("%s, but the file still holds the old ones (%s). Stop the dashboard, make sure that the disk has room, "
            "and run once: sqlite3 %s %s" % (
            done, e, shlex.quote(os.path.abspath(path)), shlex.quote("VACUUM; PRAGMA wal_checkpoint(TRUNCATE);")))


def item_sync_state(conn, number):
    r = conn.execute(
        "SELECT item_last_event_id, events_cursor, events_complete, content_synced, first_seen "
        "FROM items WHERE number=?",
        (number,),
    ).fetchone()
    return dict(r) if r else None


def insert_events(conn, number, events):
    """Insert new events; for known ones only fill in author, text and pictures (backfill)."""
    added = 0
    for e in events:
        cur = conn.execute(
            """INSERT OR IGNORE INTO events(item_number, event_id, kind, actor_kind, at,
                 from_status, to_status, author, text, images) VALUES(?,?,?,?,?,?,?,?,?,?)""",
            (number, e["event_id"], e["kind"], e["actor_kind"], e["at"],
             e["from_status"], e["to_status"], e.get("author"), e.get("text"), e.get("images")),
        )
        if cur.rowcount:
            added += 1
        else:
            conn.execute(
                "UPDATE events SET author=COALESCE(?, author), text=COALESCE(?, text), "
                "images=COALESCE(NULLIF(?, '[]'), images, ?) WHERE item_number=? AND event_id=?",
                (e.get("author"), e.get("text"), e.get("images"), e.get("images"), number, e["event_id"]),
            )
    return added


def comments_without_pictures(conn):
    """{item number: {comments: {event id: number of pictures}, last_event_id}}

    An older version stored only how many there are, as a line in the text. This also finds the
    comments it adds when it runs again for a while.
    """
    out = {}
    for r in conn.execute(
        "SELECT number, item_last_event_id, event_id, text FROM events JOIN items ON number=item_number "
        "WHERE kind='commented' AND images IS NULL AND text LIKE '%張，未保存）' ORDER BY number"
    ):
        count = pictures.count_line(r["text"])[1]
        if count:
            item = out.setdefault(r["number"], {"comments": {}, "last_event_id": r["item_last_event_id"]})
            item["comments"][r["event_id"]] = count
    return out


def set_pictures(conn, number, images):
    conn.executemany("UPDATE events SET images=? WHERE item_number=? AND event_id=?",
                     [(value, number, event_id) for event_id, value in images.items()])


def mark_events_read(conn, number, last_event_id, cursor):
    """Returns whether the history is complete: the event Orca names as the last one is stored here.

    An answer can be empty or stop early. What it lacks must not pass for a
    history in which nothing happened.
    """
    whole = last_event_id is None or bool(conn.execute(
        "SELECT 1 FROM events WHERE item_number=? AND event_id=?", (number, last_event_id)).fetchone())
    conn.execute(
        "UPDATE items SET item_last_event_id=?, events_cursor=COALESCE(?, events_cursor), "
        "events_complete=?, content_synced=MAX(content_synced, ?) WHERE number=?",
        (last_event_id, cursor, whole, whole, number),
    )
    return whole


def mark_events_unread(conn, number, last_event_id):
    """Orca has something new for this item, but it could not be read. What is stored stays."""
    conn.execute("UPDATE items SET item_last_event_id=?, events_complete=0 WHERE number=?", (last_event_id, number))


def upsert_message(conn, m, now):
    conn.execute(
        """INSERT INTO messages(key, type, from_bot, to_bot, created_at, delivered_at,
             read, first_seen, last_seen) VALUES(?,?,?,?,?,?,?,?,?)
           ON CONFLICT(key) DO UPDATE SET type=excluded.type,
             from_bot=COALESCE(excluded.from_bot, messages.from_bot),
             to_bot=COALESCE(excluded.to_bot, messages.to_bot),
             delivered_at=COALESCE(excluded.delivered_at, messages.delivered_at),
             read=excluded.read, last_seen=excluded.last_seen""",
        (m["key"], m["type"], m["from_bot"], m["to_bot"], m["created_at"],
         m["delivered_at"], m["read"], now, now),
    )


def start_sync(conn, now):
    cur = conn.execute("INSERT INTO syncs(started_at) VALUES(?)", (now,))
    conn.commit()
    return cur.lastrowid


def finish_sync(conn, sync_id, now, ok, error=None, items_seen=0, events_added=0, messages_seen=0):
    conn.execute(
        "UPDATE syncs SET finished_at=?, ok=?, error=?, items_seen=?, events_added=?, "
        "messages_seen=? WHERE id=?",
        (now, 1 if ok else 0, error, items_seen, events_added, messages_seen, sync_id),
    )
    conn.commit()


def load_all(conn):
    """Everything the view needs, as plain dicts."""
    bots = [r["name"] for r in conn.execute("SELECT name FROM bots ORDER BY first_seen, name")]
    # The ones that Orca had when it was asked last.
    bots_now = [r["name"] for r in conn.execute(
        "SELECT name FROM bots WHERE last_seen=(SELECT MAX(last_seen) FROM bots) ORDER BY first_seen, name")]
    items = []
    for r in conn.execute("SELECT * FROM items ORDER BY number"):
        d = dict(r)
        for k in ("description", "done_means", "links"):  # content is served by /api/item only
            d.pop(k, None)
        d["pr_refs"] = json.loads(d["pr_refs"] or "[]")
        items.append(d)
    events = {}
    for r in conn.execute(
        # The only event text loaded here: why an item was set to waiting (project board).
        "SELECT item_number, event_id, kind, actor_kind, at, from_status, to_status, author, "
        "CASE WHEN kind='status' AND to_status='waiting' THEN text END AS note "
        "FROM events ORDER BY item_number, at, event_id"
    ):
        events.setdefault(r["item_number"], []).append(dict(r))
    messages = [dict(r) for r in conn.execute("SELECT * FROM messages")]
    # The last good sync can be older than the last 50 when Orca was closed for a while.
    syncs = [dict(r) for r in conn.execute(
        "SELECT * FROM syncs WHERE id > (SELECT MAX(id) FROM syncs) - 50 "
        "OR id = (SELECT MAX(id) FROM syncs WHERE ok=1) ORDER BY id DESC")]
    return {"bots": bots, "bots_now": bots_now, "items": items, "events": events, "messages": messages, "syncs": syncs}


def load_links(conn):
    """{number: [label or address of a link]}, which only decide what may be shown."""
    out = {}
    for r in conn.execute("SELECT number, links FROM items WHERE links IS NOT NULL"):
        out[r["number"]] = [link[k] for link in json.loads(r["links"]) for k in ("label", "url")
                            if link.get(k) and link[k] != link.get("kind")]  # "dispatch" stands for no label
    return out


def is_bot(conn, name):
    return bool(conn.execute("SELECT EXISTS(SELECT 1 FROM bots WHERE name=?) OR EXISTS(SELECT 1 FROM items WHERE bot=?)",
                             (name, name)).fetchone()[0])


def load_item_content(conn, number):
    """Stored content of one item for the detail view, or None if unknown.

    The images are for pictures.py: they name files, which no page may see. The texts are as they are stored;
    visible.Seen makes of them what the pages may show.
    """
    r = conn.execute(
        "SELECT number, description, done_means, links, content_synced FROM items WHERE number=?",
        (number,),
    ).fetchone()
    if not r:
        return None
    d = dict(r)
    d["links"] = json.loads(d["links"]) if d["links"] else None
    d["events"] = [dict(e, images=pictures.stored(e["images"])) for e in conn.execute(
        "SELECT event_id AS id, kind, actor_kind, at, author, from_status, to_status, text, images FROM events "
        "WHERE item_number=? ORDER BY at, event_id", (number,),
    )]
    return d
