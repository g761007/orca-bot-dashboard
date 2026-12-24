"""Entry point: python3 -m dashboard {sync|serve|start}."""
import argparse
import os
import sys

from . import server, sync

DEFAULT_DB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "dashboard.sqlite3")


def log(msg):
    print(msg, flush=True)


def main(argv=None):
    p = argparse.ArgumentParser(prog="dashboard")
    p.add_argument("command", choices=["sync", "serve", "start"])
    p.add_argument("--db", default=os.environ.get("DASHBOARD_DB", DEFAULT_DB))
    p.add_argument("--port", default=os.environ.get("PORT") or None)
    args = p.parse_args(argv)
    os.makedirs(os.path.dirname(os.path.abspath(args.db)), exist_ok=True)

    if args.command in ("sync", "start"):
        log("同步中（只讀 Orca CLI）…")
        ok, err = sync.run_sync(args.db, log=log)
        log("同步完成" if ok else "同步失敗：%s" % err)
        if args.command == "sync":
            return 0 if ok else 1
    server.serve(args.db, args.port, log=log)
    return 0


if __name__ == "__main__":
    sys.exit(main())
