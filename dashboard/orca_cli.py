"""Thin wrapper over the read-only Orca CLI commands used by the sync."""
import json
import os
import shutil
import subprocess

from .messages import Problem

_CANDIDATES = (
    "/Applications/Orca.app/Contents/Resources/bin/orca",
    os.path.expanduser("~/Applications/Orca.app/Contents/Resources/bin/orca"),
)
RECENT_ITEMS = 20  # per bot, when only the newest changes are of interest
CHILD_UMASK = -1  # -1 leaves it as it is


class OrcaError(Problem):
    pass


def find_orca():
    explicit = os.environ.get("ORCA_BIN")
    if explicit:
        return explicit
    found = shutil.which("orca")
    if found:
        return found
    for path in _CANDIDATES:
        if os.path.exists(path):
            return path
    raise OrcaError("orca_missing")


def _plain_env():
    # Drop Orca session variables so the CLI behaves the same as in a plain
    # terminal (no bot identity, no remote pairing), whoever starts the service.
    return {k: v for k, v in os.environ.items() if not k.startswith("ORCA_")}


class OrcaCli:
    def __init__(self, binary=None, timeout=90):
        self.binary = binary or find_orca()
        self.timeout = timeout

    def run(self, *args):
        cmd = [self.binary, *args, "--json"]
        try:
            proc = subprocess.run(
                cmd, capture_output=True, text=True, timeout=self.timeout,
                env=_plain_env(), stdin=subprocess.DEVNULL, umask=CHILD_UMASK,
            )
        except subprocess.TimeoutExpired:
            raise OrcaError("orca_timeout", command=args[0])
        except OSError as e:  # the path is wrong, or not a program
            raise OrcaError("orca_not_run", path=self.binary, reason=e.strerror)
        command = " ".join(args[:3])
        if proc.returncode != 0:
            raise OrcaError("orca_failed", command=command, exit=proc.returncode)
        try:
            data = json.loads(proc.stdout)
        except ValueError:
            raise OrcaError("orca_not_json", command=command)
        if not data.get("ok", False):
            raise OrcaError("orca_error", command=command)
        return data.get("result") or {}

    def _rows(self, key, *args):
        """The list under key. Without it the answer is of another shape, which is not the same as nothing."""
        result = self.run(*args)
        rows = result.get(key) if isinstance(result, dict) else None
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise OrcaError("orca_odd", command=" ".join(args[:3]))
        return rows

    # --- read-only commands -------------------------------------------------
    # "--bot=" + name: a name that begins with "--" must not become an option.
    def bots(self):
        return [b["name"] for b in self.run("bot", "list").get("bots", [])]

    def chats(self, bot):
        return self.run("bot", "chats", "--bot=" + bot, "--all").get("chats", [])

    def items(self, bot):
        out, cursor = [], None
        for _ in range(1000):
            args = ["bot", "item", "list", "--bot=" + bot, "--all", "--limit", "100"]
            if cursor:
                args.append("--cursor=" + cursor)
            page = self.run(*args)
            out.extend(page.get("items", []))
            cursor = page.get("nextCursor")
            if not cursor or not page.get("items"):
                break
        return out

    def recent_items(self, bot):
        """The items that changed last, newest change first."""
        return self._rows("items", "bot", "item", "list", "--bot=" + bot, "--all", "--limit", str(RECENT_ITEMS))

    def workspaces(self):
        """Workspaces with activity in the last day. Holds texts of chats: see live.py for what is taken from it."""
        return self._rows("worktrees", "worktree", "ps", "--since", "1d", "--limit", "500")

    def workers(self):
        """Workers that are running. Holds texts, too."""
        return self._rows("workers", "orchestration", "worker-list", "--terminal-state", "active", "--full")

    def events(self, number, after=None):
        """All events of an item after `after` (or from the start)."""
        out, cursor = [], after
        for _ in range(1000):
            args = ["bot", "item", "show", str(number)]
            if cursor:
                args.append("--after=" + cursor)
            page = self.run(*args)
            evs = page.get("events", [])
            out.extend(evs)
            cursor = page.get("nextCursor")
            if not cursor or not evs:
                break
        return out

    def inbox(self):
        return self.run("orchestration", "inbox", "--full", "--limit", "1000000").get("messages", [])
