"""HTTP server bound to 127.0.0.1 with a background 15-minute sync."""
import json
import mimetypes
import os
import socket
import sqlite3
import threading
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import avatars, board, metrics, priority, projects, store, sync, wall

HOST = "127.0.0.1"
STATIC_DIR = os.path.realpath(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static"))
SYNC_INTERVAL_S = 15 * 60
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
DB_UNREADABLE = "資料庫暫時讀不到，可能正被別的程式使用。頁面每分鐘會自動再試一次。"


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


def _parse_wall_query(qs):
    q = parse_qs(qs)
    closed = (q.get("closed") or ["7"])[0]
    if closed not in wall.CLOSED_RANGES:
        closed = "7"
    return closed, (q.get("bot") or [""])[0]


def _load_project_map(path):
    """(map, None), or (None, message) when projects.ini cannot be used."""
    try:
        return projects.load(path), None
    except projects.ProjectFileError as e:
        return None, str(e)


def make_handler(db_path, log, projects_path=projects.DEFAULT_PATH):
    avatars_path = os.path.join(os.path.dirname(projects_path), "avatars")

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
                self._send(403, {"error": "forbidden host"})
            elif self._from_other_site():
                self._send(403, {"error": "forbidden origin"})
            else:
                return False
            return True

        def _send(self, code, body, ctype="application/json; charset=utf-8"):
            if isinstance(body, (dict, list)):
                body = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            for name, value in SECURITY_HEADERS:
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            try:
                self._answer_get()
            except sqlite3.Error as e:  # locked, deleted or damaged; the page shows the message
                log("讀不到資料庫：%s" % e)
                self._send(503, {"error": DB_UNREADABLE})

        def _answer_get(self):
            if self._refused():
                return
            url = urlparse(self.path)
            if url.path == "/api/view":
                kind, anchor, trend = _parse_query(url.query)
                project_map, project_error = _load_project_map(projects_path)
                conn = store.connect_readonly(db_path)
                try:
                    data = store.load_all(conn)
                    view = metrics.build_view(data, sync.now_ms(), kind, anchor, trend, project_map)
                    view["priority"] = priority.build_priority(
                        view, data, project_map, lambda n: store.load_item_content(conn, n))
                finally:
                    conn.close()
                view["sync"]["syncing"] = sync.is_syncing()
                view["pictures"] = avatars.available(avatars_path, view["bots"])
                view["zone"] = metrics.local_zone()
                view["project_error"] = project_error
                view["project_file_missing"] = bool(project_map) and not project_map.names
                return self._send(200, view)
            if url.path in ("/api/wall", "/api/board"):
                closed, bot = _parse_wall_query(url.query)
                project_map, project_error = _load_project_map(projects_path)
                if project_error:  # nothing rather than wrong lanes
                    return self._send(200, {"project_error": project_error, "closed": closed, "bot": bot})
                conn = store.connect_readonly(db_path)
                try:
                    data, now = store.load_all(conn), sync.now_ms()
                    if url.path == "/api/wall":
                        return self._send(200, dict(wall.build_wall(data, now, project_map, closed, bot),
                                                    week=metrics.week_charts(data, now, bot)))
                    name = (parse_qs(url.query).get("name") or [""])[0]
                    return self._send(200, board.build_board(
                        data, now, project_map, name, lambda n: store.load_item_content(conn, n), closed, bot))
                finally:
                    conn.close()
            if url.path.startswith("/api/item/"):
                num = url.path[len("/api/item/"):]
                if not (num.isascii() and num.isdigit() and len(num) <= 18):  # what SQLite can hold
                    return self._send(404, {"error": "not found"})
                conn = store.connect_readonly(db_path)
                try:
                    content = store.load_item_content(conn, int(num))
                finally:
                    conn.close()
                if content is None:
                    return self._send(404, {"error": "not found"})
                return self._send(200, content)
            if url.path == "/api/avatar":  # a query, so that any bot name works
                name = (parse_qs(url.query).get("name") or [""])[0]
                conn = store.connect_readonly(db_path)
                try:
                    picture = avatars.load(avatars_path, name) if store.is_bot(conn, name) else None
                finally:
                    conn.close()
                if picture is None:
                    return self._send(404, {"error": "not found"})
                return self._send(200, picture[1], picture[0])
            if url.path == "/api/status":
                return self._send(200, {"syncing": sync.is_syncing()})
            name = "index.html" if url.path in ("/", "/index.html", "/wall", "/project") else url.path.lstrip("/")
            if name.startswith("static/"):
                name = name[len("static/"):]
            path = os.path.realpath(os.path.join(STATIC_DIR, name))
            if not path.startswith(STATIC_DIR + os.sep) or not os.path.isfile(path):
                return self._send(404, {"error": "not found"})
            with open(path, "rb") as f:
                body = f.read()
            ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype.endswith("javascript"):
                ctype += "; charset=utf-8"
            return self._send(200, body, ctype)

        def do_POST(self):
            if self._refused():
                return
            if urlparse(self.path).path == "/api/sync":
                return self._send(202, {"state": start_background_sync()})
            return self._send(404, {"error": "not found"})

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
        log("定時同步：%s" % ("成功" if ok else "失敗：%s" % err))


def serve(db_path, port=None, log=print):
    project_map, project_error = _load_project_map(projects.DEFAULT_PATH)
    if project_error:
        log("專案對照檔 projects.ini 有問題：%s（修好存檔後重新整理頁面即可，不用重啟）" % project_error)
    elif not project_map.names:
        log("沒有專案對照檔，專案先依 PR 的 repo 名稱判斷。要自訂名稱：cp projects.example.ini projects.ini 再修改")
    try:
        store.connect(db_path, log=log).close()  # requests only read, so the tables have to be there
    except sqlite3.Error as e:
        log("資料庫暫時打不開：%s。能用的時候會自動繼續" % e)
    port = pick_port(port)
    httpd = Server((HOST, port), make_handler(db_path, log))
    stop = threading.Event()
    threading.Thread(target=periodic_sync, args=(db_path, log, stop), daemon=True).start()
    log("Dashboard: http://%s:%d/  （pid %d，Ctrl+C 停止）" % (HOST, port, os.getpid()))
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        httpd.server_close()
