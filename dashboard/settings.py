"""What the owner chose on the settings page: views, groups, merged projects and their order.

It is one JSON file, settings.json, beside projects.ini, which stays the owner's own and is only read.
The same rules check the file when it is read and before it is written. A file that is damaged, or gone
although there was one, never counts as "show everything": reading it raises SettingsError. That there
was one is remembered in the database, without any name.

A project has an id here, because its name can change. docs/DESIGN.md says how a project is recognised.
"""
import fcntl
import hashlib
import json
import os
import re
import sqlite3
import stat
import tempfile
from contextlib import contextmanager
from unicodedata import normalize

from .messages import Problem

FILE = "settings.json"
VERSION = 1
MAX_BYTES = 512 * 1024
MAX_NAME, MAX_GROUPS, MAX_VIEWS, MAX_PROJECTS = 40, 50, 20, 2000
CLOSED = ("7", "30", "all")  # as wall.CLOSED_RANGES
ALL = "all"  # the view that hides nothing; it is always there
_ID = re.compile("[a-z0-9]{1,24}")
_WRITING = FILE + ".writing-"  # the new file until it is whole
_SWITCHES = {"pictures": bool, "recent": bool, "closed": str}


class SettingsError(Problem):
    """The settings cannot be used, or not be saved. Its values never hold a name of a view, group or project."""


def defaults():
    """What holds without a file: everything is shown, as before there were settings."""
    return {"version": VERSION, "active": ALL, "all": {"pictures": True, "recent": False, "closed": "7"},
            "views": [], "groups": [], "projects": [], "order": []}


# --- what a file may hold -------------------------------------------------------
def _need(ok, where):
    if not ok:
        raise SettingsError("settings_invalid", where=where)


def _keys(value, keys, where):
    _need(type(value) is dict and set(value) == set(keys), where)


def _list(value, limit, where):
    _need(type(value) is list and len(value) <= limit, where)
    return value


def _ids(values, known, where):
    """A list of ids, each one known and only once."""
    _need(all(type(v) is str for v in _list(values, MAX_PROJECTS, where)), where)
    _need(len(set(values)) == len(values) and set(values) <= known, where)


def _named(rows, keys, limit, where):
    """Groups or views: each has an id and a name of its own. Returns the ids."""
    ids, names = set(), set()
    for row in _list(rows, limit, where):
        _keys(row, ("id", "name", *keys), where)
        ident, name = row["id"], row["name"]
        _need(type(ident) is str and _ID.fullmatch(ident) and ident != ALL and ident not in ids, where)
        # isprintable: no line breaks and no invisible characters that turn the direction of the text
        _need(type(name) is str and 0 < len(name) <= MAX_NAME and name.isprintable()
              and name == normalize("NFC", name).strip(), where)
        _need(name.casefold() not in names, where)
        ids.add(ident)
        names.add(name.casefold())
    return ids


def _switches(row, where):
    _need(all(type(row[k]) is kind for k, kind in _SWITCHES.items()) and row["closed"] in CLOSED, where)


def check(doc, project_keys=("id", "name", "names", "group", "into")):
    """Raise SettingsError unless every part of doc is as this version writes it."""
    _keys(doc, defaults(), "settings")
    _need(type(doc["version"]) is int and doc["version"] == VERSION, "version")
    groups = _named(doc["groups"], (), MAX_GROUPS, "groups")
    projects = {}
    for p in _list(doc["projects"], MAX_PROJECTS, "projects"):
        _keys(p, project_keys, "projects")
        _need(type(p["id"]) is str and _ID.fullmatch(p["id"]) and p["id"] not in projects, "projects")
        _need(p["group"] is None or type(p["group"]) is str and p["group"] in groups, "projects")
        if "names" in project_keys:
            _need(type(p["name"]) is str and type(p["names"]) is list and all(type(n) is str for n in p["names"])
                  and p["name"].lower() in p["names"], "projects")
        projects[p["id"]] = p
    for p in projects.values():  # into a project that is itself in no other one, so there is no circle
        _need(p["into"] is None or type(p["into"]) is str and p["into"] != p["id"] and p["into"] in projects
              and projects[p["into"]]["into"] is None, "merged")
    views = _named(doc["views"], ("groups", "hidden", *_SWITCHES), MAX_VIEWS, "views")
    for view in doc["views"]:
        _ids(view["groups"], groups, "views")
        _ids(view["hidden"], set(projects), "views")
        _switches(view, "views")
    _keys(doc["all"], _SWITCHES, "views")
    _switches(doc["all"], "views")
    _need(type(doc["active"]) is str and doc["active"] in views | {ALL}, "active")
    _ids(doc["order"], set(projects), "order")
    return doc


def _once(pairs):
    out = dict(pairs)
    if len(out) != len(pairs):
        raise ValueError("a key is there twice")
    return out


def _no_constant(name):
    raise ValueError(name)


def parse_json(data):
    """Strict: UTF-8, no key twice, no NaN. Raises SettingsError."""
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=_once, parse_constant=_no_constant)
    except json.JSONDecodeError as e:
        raise SettingsError("settings_syntax", line=e.lineno)
    except (ValueError, RecursionError):  # also UnicodeDecodeError
        raise SettingsError("settings_invalid", where="JSON")


# --- the file -------------------------------------------------------------------
def _read(path):
    """The bytes of the file, or None when there is none. A link, a folder or a pipe is an error."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
            raise OSError(0, "not a file of settings")
        with open(fd, "rb", closefd=False) as f:
            return f.read(MAX_BYTES + 1)
    finally:
        os.close(fd)


def _hash(*parts):
    """One value for all parts; nobody can read the parts from it."""
    h = hashlib.sha256()
    for part in parts:
        h.update(b"%d:" % len(part) + part)
    return h.hexdigest()[:32]


class State:
    """The settings of one moment. exists: there is a file, or there was one. problem: why it cannot be used.
    stamp: another value for any other content of the two files. shown: only when the pages may show something
    else; the range of closed items hides nothing."""

    def __init__(self, doc, exists, problem, stamp, ini):
        self.doc, self.exists, self.problem, self.stamp = doc, exists, problem, stamp
        rest = [{k: v for k, v in view.items() if k != "closed"} for view in (doc["all"], *doc["views"])]
        self.shown = _hash(json.dumps([rest, {k: v for k, v in doc.items() if k not in ("all", "views")}]).encode(), ini)

    @property
    def view(self):
        """The switches of the active view; only a view of the owner's own has groups and hidden."""
        return next((v for v in self.doc["views"] if v["id"] == self.doc["active"]), self.doc["all"])


class Settings:
    def __init__(self, projects_path, db_path):
        self.projects_path, self._db = projects_path, db_path
        self._folder = os.path.dirname(os.path.abspath(projects_path))
        self.path = os.path.join(self._folder, FILE)
        self._marked = False  # this program has seen a file, or the note in the database that there was one

    def _raw(self):
        """(bytes of the settings, None or OSError; value that changes with either file; projects.ini)"""
        try:
            data = _read(self.path)
        except OSError as e:
            data = e
        try:
            with open(self.projects_path, "rb") as f:
                ini = b"+" + f.read()
        except OSError as e:
            ini = b"-%d" % (e.errno or 0)
        mark = b"-" if data is None else b"!" if isinstance(data, OSError) else b"+" + data
        return data, _hash(mark, ini), ini

    def stamp(self):
        """Another value as soon as settings.json or projects.ini is another one."""
        return self._raw()[1]

    def read(self, conn):
        """The settings now. Never raises for a bad file: State.problem says what is wrong."""
        data, stamp, ini = self._raw()
        if not self._marked:
            self._marked = bool(conn.execute("SELECT 1 FROM settings_saved").fetchone())
            if not self._marked and data is not None:
                self._marked = True
                try:
                    self._mark()
                except sqlite3.Error:
                    pass  # remembered until the program ends; the next one tries again
        doc, problem = defaults(), None
        try:
            if isinstance(data, OSError):
                raise SettingsError("settings_unreadable", reason=data.strerror or "")
            if data is not None:
                doc = check(parse_json(data))
            elif self._marked:
                raise SettingsError("settings_gone")
        except SettingsError as e:
            problem = e
        return State(doc, self._marked, problem, stamp, ini)

    def _mark(self, there=True):
        """Remember that there is a file. False takes it back, when the first one could not be written."""
        conn = sqlite3.connect(self._db, timeout=5)
        try:
            with conn:
                conn.execute("INSERT INTO settings_saved(saved) VALUES(1)" if there else "DELETE FROM settings_saved")
        finally:
            conn.close()

    @contextmanager
    def only_writer(self):
        """One change at a time, also with a second dashboard on the same folder."""
        fd = os.open(self._folder, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)

    def _tidy_up(self):
        """Remove what a program left that was killed while it wrote. Nobody else writes now: this has the lock."""
        for entry in os.scandir(self._folder):
            if entry.name.startswith(_WRITING) and entry.is_file(follow_symlinks=False):
                os.unlink(entry.path)

    def write(self, doc):
        """Replace the whole file, or leave the old one as it is. Only inside only_writer()."""
        data = json.dumps(check(doc), ensure_ascii=False, indent=1).encode() + b"\n"
        _need(len(data) <= MAX_BYTES, "size")
        first, temp = not self._marked, None
        try:
            self._tidy_up()
            fd, temp = tempfile.mkstemp(prefix=_WRITING, dir=self._folder)  # only the owner may read it
            with open(fd, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            if first:  # before the file is there, so that there is no moment in which its loss goes unnoticed
                self._mark()
            try:
                os.replace(temp, self.path)  # a link in its place is replaced, not followed
            except OSError:
                if first:
                    self._mark(False)
                raise
            self._marked, temp = True, None
            folder = os.open(self._folder, os.O_RDONLY)
            try:
                os.fsync(folder)
            finally:
                os.close(folder)
        except (OSError, sqlite3.Error) as e:
            raise SettingsError("settings_not_written", reason=getattr(e, "strerror", None) or type(e).__name__)
        finally:
            if temp:
                os.unlink(temp)
