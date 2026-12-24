"""Entry point: python3 -m dashboard {sync|serve|start}."""
import argparse
import os
import stat
import sys

from . import orca_cli, server, sync

DEFAULT_DB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "dashboard.sqlite3")


def log(msg):
    print(msg, flush=True)


def keep_private(db):
    """Take the rights of others off a database that an older version made, and nothing else.

    The umask only helps for new files. SQLite gives -wal and -shm the rights of the database.
    """
    path = os.path.realpath(db)
    for p in (path, path + "-wal", path + "-shm"):
        try:
            mode = os.lstat(p).st_mode
            if stat.S_ISREG(mode) and mode & 0o077:
                os.chmod(p, stat.S_IMODE(mode) & 0o700)
        except FileNotFoundError:
            pass
        except OSError as e:
            log("The rights of %s could not be changed (%s); other accounts may be able to read it" % (
                os.path.basename(p), e.strerror))


def main(argv=None):
    p = argparse.ArgumentParser(prog="dashboard")
    p.add_argument("command", choices=["sync", "serve", "start"])
    p.add_argument("--db", default=os.environ.get("DASHBOARD_DB", DEFAULT_DB))
    p.add_argument("--port", default=os.environ.get("PORT") or None)
    args = p.parse_args(argv)
    # The database holds the texts of all items. orca itself keeps the usual rights.
    orca_cli.CHILD_UMASK = os.umask(0o077)
    os.makedirs(os.path.dirname(os.path.abspath(args.db)), exist_ok=True)
    keep_private(args.db)

    if args.command in ("sync", "start"):
        log("Syncing (only reads from the Orca CLI)…")
        ok, err = sync.run_sync(args.db, log=log)
        log("Sync done" if ok else "Sync failed: %s" % err)
        if args.command == "sync":
            return 0 if ok else 1
    server.serve(args.db, args.port, log=log)
    return 0


if __name__ == "__main__":
    sys.exit(main())
