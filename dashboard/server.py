"""HTTP server bound to 127.0.0.1 with a background 15-minute sync."""
import json
import mimetypes
import os
import re
import socket
import sqlite3
import string
import threading
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse

from . import avatars, board, live, metrics, pictures, priority, projects, settings, settings_page, store, sync, visible, wall
from .messages import Problem

HOST = "127.0.0.1"
STATIC_DIR = os.path.realpath(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static"))
SYNC_INTERVAL_S = 15 * 60
BODY_WAIT_S = 10  # for the rest of a request that began
CHANGE_FAILS = {"settings_changed": 409, "settings_request": 403, "settings_not_written": 500}  # any other: 400
CLOSED_FAILS = {"settings_request": (403, "other_site"), "settings_invalid": (404, "not_found"), "settings_syntax": (404, "not_found")}
SECURITY_HEADERS = (
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Referrer-Policy", "no-referrer"),  # an address can hold a project name
    ("Cross-Origin-Resource-Policy", "same-origin"),
    # Only the page's own files. Styles may stand in the HTML, for sizes and colours; pictures are
    # blob: addresses that the page makes itself.
    ("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
     "img-src data: blob:; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"),
)


def _parse_query(qs):
    q = parse_qs(qs)
    kind = (q.get("period") or ["month"])[0]
    if kind not in ("day", "week", "month"):
        kind = "month"
    trend = (q.get("trend") or ["period"])[0]
    if trend not in ("period", "weeks8", "months6"):
        trend = "period"
    anchor = None
    try:
        anchor = date.fromisoformat((q.get("anchor") or [""])[0])
    except ValueError:
        pass
    return kind, anchor, trend


def _parse_wall_query(qs, default):
    q = parse_qs(qs)
    closed = (q.get("closed") or [default])[0]
    if closed not in wall.CLOSED_RANGES:
        closed = default
    return closed, (q.get("bot") or [""])[0]


def _content(seen, number):
    if not (number.isascii() and number.isdigit() and len(number) <= 18):  # what SQLite can hold
        return None
    return seen.content(int(number))


def make_handler(db_path, log, projects_path=projects.DEFAULT_PATH, now_live=None):
    now_live = now_live or live.Live(db_path, log=log)
    avatars_path = os.path.join(os.path.dirname(projects_path), "avatars")
    owner_settings = settings.Settings(projects_path, db_path)
    last_problem = [None]

    def log_problem(problem):
        """Once per kind of trouble, and never a name."""
        code = problem and problem.code
        if code != last_problem[0]:
            last_problem[0] = code
            log("The settings can be read again" if code is None else
                "The settings cannot be used (%s). The pages show nothing until that is repaired on /settings." % code)

    def start_background_sync():
        if sync.is_syncing():
            return "running"
        threading.Thread(target=sync.run_sync, args=(db_path,), kwargs={"log": log}, daemon=True).start()
        return "started"

    class Handler(BaseHTTPRequestHandler):
        server_version = "orca-bot-dashboard"

        def log_message(self, fmt, *args):  # keep request logs out of stdout
            pass

        def _host_ok(self):
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
            return host in ("127.0.0.1", "localhost")

        def _from_other_site(self):
            """Whether the browser says that a page of another site sent this.

            Following a link to the dashboard is fine: the page is the same for
            every address, and it asks for the data itself.
            """
            origin, site = self.headers.get("Origin"), self.headers.get("Sec-Fetch-Site")
            if site in (None, "none", "same-origin"):  # None: an older browser, or a program such as curl
                return origin is not None and origin != "http://" + self.headers.get("Host", "")
            link = (self.command, self.headers.get("Sec-Fetch-Mode"), self.headers.get("Sec-Fetch-Dest")) == \
                ("GET", "navigate", "document")
            return not link or urlparse(self.path).path.startswith("/api/")

        def _refused(self):
            if not self._host_ok():
                self._fail(403, "other_host")
            elif self._from_other_site():
                self._fail(403, "other_site")
            else:
                return False
            return True

        def _fail(self, status, code):
            self._send(status, {"error": Problem(code).data()})

        def _send(self, code, body, ctype="application/json; charset=utf-8", headers=()):
            if isinstance(body, (dict, list)):
                body = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            for name, value in (*SECURITY_HEADERS, *headers):
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def _answer(self, build):
            """Send what build(seen, now) makes of the part of the database that may be seen: (status, body,
            content type), or None when there is nothing to show. All data for the pages leaves through here.

            When the settings or projects.ini change while it is being made, it is made again: an answer
            with what was just hidden never leaves. With settings, X-Page-State tells an open page that
            it may show something that is hidden now.
            """
            for _ in range(3):
                conn = store.connect_readonly(db_path)
                try:
                    state = owner_settings.read(conn)
                    log_problem(state.problem)
                    answer = build(visible.Seen(conn, state, projects_path))
                except visible.CannotShow:
                    break
                finally:
                    conn.close()
                if owner_settings.stamp() == state.stamp:
                    if not answer:
                        return self._fail(404, "not_found")
                    headers = [("X-Page-State", visible.mixed("page", state.shown))] if state.exists else ()
                    return self._send(*answer, headers=headers)
            self._fail(503, "data_not_read")

        # --- one function per address; seen (visible.Seen) is all they know of the database
        def _view(self, query):
            kind, anchor, trend = _parse_query(query)

            def build(seen):
                view = metrics.build_view(seen.data, sync.now_ms(), kind, anchor, trend, seen.project_map)
                view["priority"] = priority.build_priority(view, seen.data, seen.project_map, seen.content)
                view["sync"]["syncing"] = sync.is_syncing()
                view["pictures"] = avatars.available(avatars_path, view["bots"])
                view["zone"] = metrics.local_zone()
                view["project_error"] = seen.project_error and seen.project_error.data()
                view["project_file_missing"] = bool(seen.project_map) and not seen.has_project_file
                return 200, view
            self._answer(build)

        def _wall(self, query):
            def build(seen):
                closed, bot = _parse_wall_query(query, seen.view["closed"])
                if seen.project_error:  # nothing rather than wrong lanes
                    return 200, {"project_error": seen.project_error.data(), "closed": closed, "bot": bot}
                data, now = seen.data, sync.now_ms()
                answer = dict(wall.build_wall(data, now, seen.project_map, closed, bot, seen.view["recent"], seen.place),
                              week=metrics.week_charts(data, now, bot),
                              today=metrics.today_hours(data, now, now_live.items_good_at, bot))
                live.add_to_wall(answer, data, now_live, seen.project_map, seen.chosen)
                answer["live"]["error"] = seen.live_error(answer["live"]["error"])
                return 200, answer
            self._answer(build)

        def _board(self, query):
            def build(seen):
                closed, bot = _parse_wall_query(query, seen.view["closed"])
                if seen.project_error:
                    return 200, {"project_error": seen.project_error.data(), "closed": closed, "bot": bot}
                name = (parse_qs(query).get("name") or [""])[0]
                return 200, board.build_board(seen.data, sync.now_ms(), seen.project_map, name, seen.content, closed, bot,
                                              with_uncategorized=not seen.chosen)
            self._answer(build)

        def _item(self, query, number):
            def build(seen):
                content = _content(seen, number)
                return content and (200, pictures.for_page(content))
            self._answer(build)

        def _picture(self, query):  # the n-th of a comment; which file that is, only the database says
            q = {k: v[0] for k, v in parse_qs(query).items()}

            def build(seen):
                content, n = _content(seen, q.get("item", "")), q.get("n", "")
                image = pictures.find(content, q.get("comment"), int(n)) if content and re.fullmatch("[0-9]{1,4}", n) else None
                picture = image and pictures.load(image, play=q.get("play") == "1")
                return picture and (200, picture[1], picture[0])
            self._answer(build)

        def _avatar(self, query):  # a query, so that any bot name works
            name = (parse_qs(query).get("name") or [""])[0]

            def build(seen):
                picture = avatars.load(avatars_path, name) if seen.has_bot(name) else None
                return picture and (200, picture[1], picture[0])
            self._answer(build)

        def _status(self, query):
            self._send(200, {"syncing": sync.is_syncing()})

        def _look(self, query):  # from a project board that somebody can see
            now_live.look()
            self._answer(lambda seen: (200, seen.live_state(now_live)))

        def _sync(self, query):
            self._send(202, {"state": start_background_sync()})

        def _read_body(self):
            """The body of a request, or None when it is too large or has no proper length. It is read before
            anything is refused: closing a connection with unread data can swallow the answer."""
            length = self.headers.get("Content-Length") or "0"
            if "Transfer-Encoding" in self.headers or not (length.isascii() and length.isdigit() and len(length) < 9) \
                    or int(length) > settings.MAX_BYTES:
                self.close_connection = True
                return None
            self.connection.settimeout(BODY_WAIT_S)
            try:
                data = self.rfile.read(int(length))
            except socket.timeout:
                data = b""
            return data if len(data) == int(length) else None

        def _read_json(self):
            """What a request that changes something says. It has to come from a page of this address and be
            JSON, which another site cannot send without being asked about first."""
            if self._body is None or self.headers.get("Origin") != "http://" + self.headers.get("Host", "") or \
                    self.headers.get("Content-Type", "").partition(";")[0].strip().lower() != "application/json":
                raise settings.SettingsError("settings_request")
            return settings.parse_json(self._body)

        def _change(self, change):
            """Answer a request that writes. What is wrong is told by a code, for the settings page."""
            try:
                self._send(200, change(self._read_json()))
            except (settings.SettingsError, OSError) as e:
                if isinstance(e, ConnectionError):
                    raise
                e = e if isinstance(e, settings.SettingsError) else settings.SettingsError(
                    "settings_not_written", reason=type(e).__name__)
                self._send(CHANGE_FAILS.get(e.code, 400), {"error": e.data()})

        def _settings_data(self):
            conn = store.connect_readonly(db_path)
            try:
                return settings_page.Page(conn, owner_settings.read(conn), projects_path).data()
            finally:
                conn.close()

        # --- only the settings page asks for these two, never the other pages: they name what is hidden
        def _get_settings(self, query):
            self._send(200, self._settings_data())

        def _put_settings(self, query):
            def change(sent):
                return settings_page.save(owner_settings, lambda: store.connect_readonly(db_path), sent) or self._settings_data()
            self._change(change)

        def _closed(self, query):  # the project board remembers its range; no answer speaks of settings
            try:
                sent = self._read_json()
                settings_page.remember_closed(owner_settings, lambda: store.connect_readonly(db_path),
                                              sent.get("closed") if type(sent) is dict else None)
            except (settings.SettingsError, OSError) as e:
                if isinstance(e, ConnectionError):
                    raise
                return self._fail(*CLOSED_FAILS.get(getattr(e, "code", None), (503, "data_not_read")))
            self._send(200, {})

        # Every address that answers with data. tests/test_visible.py asks all of them for what is hidden,
        # and fails when one is new here.
        GET = {"/api/view": _view, "/api/wall": _wall, "/api/board": _board, "/api/item/": _item,
               "/api/picture": _picture, "/api/avatar": _avatar, "/api/status": _status,
               "/api/settings": _get_settings}
        POST = {"/api/sync": _sync, "/api/look": _look, "/api/closed": _closed}
        PUT = {"/api/settings": _put_settings}

        def do_GET(self):
            try:
                self._answer_get()
            except ConnectionError:  # the page does not want the rest any more
                self.close_connection = True
            except sqlite3.Error as e:  # locked, deleted or damaged; the page shows the message
                log("The database cannot be read: %s" % e)
                self._fail(503, "db_not_read")

        def _answer_get(self):
            if self._refused():
                return
            url = urlparse(self.path)
            # /board is the page of all projects. In the code and the API that page is the wall (/api/wall),
            # and a board (/api/board) is one project, whose page is /project.
            if url.path in ("/wall", "/wall/", "/board/"):  # /wall was the address before
                # For now only (302): a browser keeps a 301 for good, also after a return to an older version.
                # The query goes along as it came, but never as anything else than printable ASCII.
                query = quote(url.query, safe=string.punctuation, encoding="latin-1")
                return self._send(302, b"", "text/plain; charset=utf-8", [("Location", "/board" + (query and "?" + query))])
            if url.path.startswith("/api/item/"):  # first, because it is in the table without a number
                return self._item(url.query, url.path[len("/api/item/"):])
            if url.path in self.GET:
                return self.GET[url.path](self, url.query)
            name = "index.html" if url.path in ("/", "/index.html", "/board", "/project") else \
                "settings.html" if url.path == "/settings" else url.path.lstrip("/")
            if name.startswith("static/"):
                name = name[len("static/"):]
            path = os.path.realpath(os.path.join(STATIC_DIR, name))
            if not path.startswith(STATIC_DIR + os.sep) or not os.path.isfile(path):
                return self._fail(404, "not_found")
            with open(path, "rb") as f:
                body = f.read()
            ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype.endswith("javascript"):
                ctype += "; charset=utf-8"
            return self._send(200, body, ctype)

        def do_POST(self):
            self._answer_change(self.POST)

        def do_PUT(self):
            self._answer_change(self.PUT)

        def _answer_change(self, addresses):
            self._body = self._read_body()
            if self._refused():
                return
            url = urlparse(self.path)
            if url.path not in addresses:
                return self._fail(404, "not_found")
            try:
                addresses[url.path](self, url.query)
            except ConnectionError:
                self.close_connection = True
            except sqlite3.Error as e:
                log("The database cannot be read: %s" % e)
                self._fail(503, "db_not_read")

    return Handler


class Server(ThreadingHTTPServer):
    # Connections that may wait to be accepted. With the default of 5, some
    # requests are refused as soon as two tabs load at once.
    request_queue_size = 128


def pick_port(preferred):
    """Use the requested port; with none, try 8770 and fall back to a free one."""
    if preferred:
        return int(preferred)
    for port in (8770, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind((HOST, port))
                return s.getsockname()[1]
            except OSError:
                continue
    raise OSError("no free port")


def periodic_sync(db_path, log, stop):
    while not stop.wait(SYNC_INTERVAL_S):
        ok, err = sync.run_sync(db_path, log=log)
        log("Sync every 15 minutes: %s" % ("done" if ok else "failed: %s" % err))


def serve(db_path, port=None, log=print):
    try:
        no_names, problem = not projects.load().names, None
    except projects.ProjectFileError as e:
        # The message can name projects, and somebody who uses the settings may want to hide some.
        hide = os.path.lexists(os.path.join(os.path.dirname(projects.DEFAULT_PATH), settings.FILE))
        no_names, problem = False, "see the settings page" if hide else e
    if problem:
        log("There is a problem in projects.ini: %s. Fix it and reload the page; no restart is needed." % problem)
    elif no_names:
        log("No projects.ini: projects are named after the repository of the pull request. "
            "To use your own names: cp projects.example.ini projects.ini, then edit it.")
    try:
        store.connect(db_path, log=log).close()  # requests only read, so the tables have to be there
    except sqlite3.Error as e:
        log("The database cannot be opened right now: %s. The dashboard goes on as soon as it can." % e)
    port = pick_port(port)
    httpd = Server((HOST, port), make_handler(db_path, log))
    stop = threading.Event()
    threading.Thread(target=periodic_sync, args=(db_path, log, stop), daemon=True).start()
    log("Dashboard: http://%s:%d/  (pid %d, stop with Ctrl+C)" % (HOST, port, os.getpid()))
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        httpd.server_close()
