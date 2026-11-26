import argparse
import errno
import logging
import sys
import threading
import webbrowser
from logging.handlers import RotatingFileHandler

from . import __version__, config, db, paths, pipeline, scheduler, telegram
from .web.server import make_server


def _logging():
    log_file = paths.file("logs", "offerbound.log")
    log_file.parent.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    for h in (RotatingFileHandler(log_file, maxBytes=1_000_000, backupCount=3), logging.StreamHandler(sys.stderr)):
        h.setFormatter(fmt)
        root.addHandler(h)


def _fetch():
    cfg = config.load()
    if config.first_incomplete_step(cfg) is not None:
        print("Onboarding incomplete. Run `offerbound` and finish setup in the browser first.")
        return 1
    conn = db.connect()
    try:
        r = pipeline.run_daily(conn, cfg)
    except pipeline.FetchRunning as exc:
        print(str(exc))
        return 1
    finally:
        conn.close()
    print(f"fetched {r.fetched}, {r.inserted} new, {r.updated} updated, {r.screened_out} screened out, ranked {r.ranked}")
    for e in r.errors:
        print("error:", e)
    return 0


def _serve(port, no_browser):
    try:
        srv = make_server(port)
    except OSError as exc:
        if exc.errno != errno.EADDRINUSE:
            raise
        print(f"Port {port} in use. Try: offerbound --port {port + 1}")
        return 1
    _logging()
    stop = threading.Event()
    scheduler.start(srv.conn, port, stop, server=srv)
    if config.load()["telegram"].get("enabled"):
        threading.Thread(target=telegram.poll_forever, args=(srv.conn, config.load, stop, srv), daemon=True).start()
    url = f"http://127.0.0.1:{port}/"
    print(url)
    if not no_browser:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        srv.shutdown()
        srv.server_close()
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="offerbound")
    p.add_argument("--port", type=int, default=8787)
    p.add_argument("--no-browser", action="store_true")
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("fetch")
    sub.add_parser("version")
    a = p.parse_args(argv)
    if a.cmd == "version":
        print(__version__)
        return 0
    if a.cmd == "fetch":
        return _fetch()
    return _serve(a.port, a.no_browser)


if __name__ == "__main__":
    sys.exit(main())
