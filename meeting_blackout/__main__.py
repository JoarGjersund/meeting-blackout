"""Command-line entry point."""

from __future__ import annotations

import argparse
import logging
import signal
import sys
from datetime import datetime, timedelta, timezone

from . import __version__
from .config import CONFIG_FILE, LOG_FILE, STATE_DIR, load_config


def _setup_logging(verbose: bool) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [logging.FileHandler(LOG_FILE)]
    if sys.stderr and sys.stderr.isatty():
        handlers.append(logging.StreamHandler())
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
    )


def _make_app():
    from PySide6.QtWidgets import QApplication

    app = QApplication(sys.argv)
    app.setApplicationName("meeting-blackout")
    app.setQuitOnLastWindowClosed(False)
    # Let Ctrl+C work in the terminal.
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    return app


def cmd_login(args) -> int:
    from .auth import Auth, AuthError

    try:
        user = Auth(load_config()).login(device_code=args.device_code)
    except AuthError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    print(f"Signed in as {user}.")
    return 0


def cmd_logout(args) -> int:
    from .auth import Auth, AuthError

    try:
        Auth(load_config()).logout()
    except AuthError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    print("Signed out.")
    return 0


def cmd_list(args) -> int:
    from .auth import Auth, AuthError
    from .outlook import fetch_meetings

    try:
        meetings = fetch_meetings(Auth(load_config()).token_silent(), hours_ahead=args.hours)
    except AuthError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    if not meetings:
        print("No upcoming meetings.")
    for m in meetings:
        s, e = m.start.astimezone(), m.end.astimezone()
        extra = f"  @ {m.location}" if m.location else ""
        print(f"{s:%a %d %b %H:%M}-{e:%H:%M}  {m.subject}{extra}")
    return 0


def cmd_test_overlay(args) -> int:
    from .outlook import Meeting
    from .overlay import Overlay

    app = _make_app()
    now = datetime.now(timezone.utc)
    meeting = Meeting(
        id="test",
        subject="Test meeting: press Esc or Discard",
        start=now + timedelta(seconds=min(60, args.seconds // 2)),
        end=now + timedelta(seconds=args.seconds),
        location="Wherever you are",
        join_url="https://teams.microsoft.com/" if args.join else "",
    )
    overlay = Overlay(meeting)
    overlay.closed.connect(
        lambda by_user: (print("dismissed" if by_user else "auto-hidden at meeting end"), app.quit())
    )
    overlay.show()
    return app.exec()


def cmd_run(args) -> int:
    from PySide6.QtCore import QDir, QLockFile, QStandardPaths
    from PySide6.QtGui import QAction, QIcon
    from PySide6.QtWidgets import QMenu, QStyle, QSystemTrayIcon

    from .auth import Auth, AuthError
    from .scheduler import Scheduler

    app = _make_app()
    log = logging.getLogger("meeting_blackout")

    runtime = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.RuntimeLocation)
    lock = QLockFile(QDir(runtime or "/tmp").filePath("meeting-blackout.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        print("meeting-blackout is already running.", file=sys.stderr)
        return 0

    cfg = load_config()
    auth = None
    startup_error = None
    try:
        auth = Auth(cfg)
        if not auth.has_account():
            startup_error = "Not signed in. Run: meeting-blackout login"
    except AuthError as e:
        startup_error = str(e)
    if startup_error:
        log.error(startup_error)

    scheduler = Scheduler(cfg, auth)

    tray = None
    if QSystemTrayIcon.isSystemTrayAvailable():
        icon = QIcon.fromTheme(
            "appointment-soon", app.style().standardIcon(QStyle.StandardPixmap.SP_MessageBoxInformation)
        )
        tray = QSystemTrayIcon(icon)
        tray.setToolTip("Meeting Blackout")
        menu = QMenu()
        act_refresh = QAction("Refresh calendar now", menu)
        act_refresh.triggered.connect(scheduler.refresh)
        act_test = QAction("Test overlay (20 s)", menu)

        def _test():
            from .outlook import Meeting

            now = datetime.now(timezone.utc)
            scheduler.show_overlay(
                Meeting(id=f"test-{now.timestamp()}", subject="Test meeting",
                        start=now + timedelta(seconds=10), end=now + timedelta(seconds=20))
            )

        act_test.triggered.connect(_test)
        act_quit = QAction("Quit", menu)
        act_quit.triggered.connect(app.quit)
        for a in (act_refresh, act_test):
            menu.addAction(a)
        menu.addSeparator()
        menu.addAction(act_quit)
        tray.setContextMenu(menu)
        tray.show()
        scheduler.notify.connect(
            lambda title, msg: tray.showMessage(title, msg, QSystemTrayIcon.MessageIcon.Warning, 15000)
        )
        if startup_error:
            tray.showMessage("Meeting Blackout", startup_error, QSystemTrayIcon.MessageIcon.Warning, 15000)

    log.info("meeting-blackout %s started (config: %s)", __version__, CONFIG_FILE)
    scheduler.start()
    rc = app.exec()
    lock.unlock()
    return rc


def main() -> int:
    p = argparse.ArgumentParser(
        prog="meeting-blackout",
        description="Black out all screens 1 minute before Microsoft 365 meetings.",
    )
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    sub = p.add_subparsers(dest="cmd")

    sub.add_parser("run", help="run the background app (default)")
    lp = sub.add_parser("login", help="sign in to Microsoft 365")
    lp.add_argument("--device-code", action="store_true",
                    help="use device-code sign-in instead of opening a browser")
    sub.add_parser("logout", help="forget the cached sign-in")
    ls = sub.add_parser("list", help="print upcoming meetings")
    ls.add_argument("--hours", type=int, default=24)
    tp = sub.add_parser("test-overlay", help="show the overlay for a fake meeting")
    tp.add_argument("seconds", type=int, nargs="?", default=20, help="fake meeting length")
    tp.add_argument("--join", action="store_true", help="include a Join button")

    args = p.parse_args()
    _setup_logging(args.verbose)
    handlers = {
        None: cmd_run, "run": cmd_run, "login": cmd_login, "logout": cmd_logout,
        "list": cmd_list, "test-overlay": cmd_test_overlay,
    }
    return handlers[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
