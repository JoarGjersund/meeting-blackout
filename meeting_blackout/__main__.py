"""Command-line entry point."""

from __future__ import annotations

import argparse
import logging
import signal
import sys
from datetime import datetime, timedelta, timezone

from . import __version__
from .config import (
    CONFIG_FILE, LOG_FILE, STATE_DIR, SYSTEM_CONFIG_FILE, load_config, parse_time, save_ics_url, save_setting,
)

URL_HELP = (
    "Paste the ICS link of your calendar.\n\n"
    "Outlook on the web: Settings → Calendar → Shared calendars →\n"
    "Publish a calendar → choose your calendar and 'Can view all details' →\n"
    "Publish → copy the ICS link."
)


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


def _excepthook(exc_type, exc, tb):
    # PyQt6 aborts the process on unhandled exceptions in slots; log instead so
    # one bad calendar entry can't kill the background app.
    logging.getLogger("meeting_blackout").error("Unhandled exception", exc_info=(exc_type, exc, tb))


def _make_app():
    from PyQt6.QtWidgets import QApplication

    sys.excepthook = _excepthook
    app = QApplication(sys.argv)
    app.setApplicationName("meeting-blackout")
    app.setQuitOnLastWindowClosed(False)
    # Let Ctrl+C work in the terminal.
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    return app


def cmd_set_url(args) -> int:
    from .feed import FeedError, fetch_meetings

    try:
        meetings = fetch_meetings([args.url])
    except Exception as e:
        print(f"Error: could not read that calendar: {e}", file=sys.stderr)
        if not args.force:
            print("Not saved. Use --force to save it anyway.", file=sys.stderr)
            return 1
    else:
        print(f"OK: found {len(meetings)} meetings in the next 24 hours.")
    save_ics_url(args.url)
    print(f"Saved to {CONFIG_FILE}. A running meeting-blackout picks it up within {load_config().poll_minutes} minutes.")
    return 0


def cmd_update(args) -> int:
    from . import updater

    try:
        release = updater.latest_release()
    except updater.UpdateError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    if not updater.is_newer(release):
        print(f"Up to date (installed {__version__}, latest {release.version}).")
        return 0
    print(f"Update available: {__version__} -> {release.version}  ({release.page_url})")
    if args.check:
        return 0
    try:
        updater.update(release)
    except updater.UpdateError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    print(f"Installed {release.version}. Restart meeting-blackout (or log out and in) to use it.")
    return 0


def cmd_autostart(args) -> int:
    from . import autostart

    if args.state != "status":
        autostart.set_enabled(args.state == "on")
    print("Start at login:", "on" if autostart.is_enabled() else "off")
    return 0


def cmd_list(args) -> int:
    from .feed import FeedError, fetch_meetings

    try:
        meetings = fetch_meetings(load_config().ics_url, hours_ahead=args.hours)
    except FeedError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    if not meetings:
        print("No upcoming meetings.")
    for m in meetings:
        s, e = m.start.astimezone(), m.end.astimezone()
        extra = f"  @ {m.location}" if m.location else ""
        join = "  [join]" if m.join_url else ""
        print(f"{s:%a %d %b %H:%M}-{e:%H:%M}  {m.subject}{extra}{join}")
    return 0


def cmd_test_overlay(args) -> int:
    from .feed import Meeting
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
    from PyQt6.QtCore import QDir, QLockFile, QStandardPaths, QTimer
    from PyQt6.QtGui import QAction, QIcon
    from PyQt6.QtWidgets import QInputDialog, QLineEdit, QMenu, QStyle, QSystemTrayIcon

    from .scheduler import Scheduler
    from .update_controller import UpdateController

    app = _make_app()
    log = logging.getLogger("meeting_blackout")

    runtime = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.RuntimeLocation)
    lock = QLockFile(QDir(runtime or "/tmp").filePath("meeting-blackout.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        print("meeting-blackout is already running.", file=sys.stderr)
        return 0

    cfg = load_config()
    scheduler = Scheduler(cfg)
    updates = UpdateController(scheduler, lock)
    from .break_card import BreakReminder

    breaks = BreakReminder(is_blocked=lambda: scheduler.overlay is not None and scheduler.overlay.is_open)
    scheduler.take_break.connect(breaks.show)
    scheduler.remind.connect(lambda title, msg: breaks.show(title, msg, "Lunch reminder", "Close"))
    scheduler.overlay_opening.connect(breaks.close)  # a meeting beats a break

    def ask_for_url() -> None:
        current = load_config().ics_url
        url, ok = QInputDialog.getText(
            None, "Meeting Blackout: calendar URL", URL_HELP,
            QLineEdit.EchoMode.Normal, current[0] if current else "",
        )
        if ok and url.strip():
            save_ics_url(url)
            log.info("Calendar URL updated")
            scheduler.refresh()

    if QSystemTrayIcon.isSystemTrayAvailable():
        icon = QIcon.fromTheme(
            "appointment-soon", app.style().standardIcon(QStyle.StandardPixmap.SP_MessageBoxInformation)
        )
        tray = QSystemTrayIcon(icon, app)
        tray.setToolTip("Meeting Blackout")
        menu = QMenu()

        def _test():
            from .feed import Meeting

            now = datetime.now(timezone.utc)
            scheduler.show_overlay(
                Meeting(id=f"test-{now.timestamp()}", subject="Test meeting",
                        start=now + timedelta(seconds=10), end=now + timedelta(seconds=20))
            )

        def _add(text, slot):
            act = QAction(text, menu)
            act.triggered.connect(slot)
            menu.addAction(act)
            return act

        _add("Set calendar URL…", ask_for_url)
        _add("Refresh calendar now", scheduler.refresh)
        _add("Test overlay (20 s)", _test)
        _add("Test break reminder", lambda: breaks.show("Take a break", "This is a test. Stretch your legs!"))
        _add("Test lunch reminder", lambda: breaks.show("Lunch time", "This is a test. Time for lunch!",
                                                        "Lunch reminder", "Close"))
        menu.addSeparator()
        from . import autostart

        act_autostart = QAction("Start automatically at login", menu)
        act_autostart.setCheckable(True)
        act_autostart.setChecked(autostart.is_enabled())

        def _toggle_autostart(on: bool) -> None:
            try:
                autostart.set_enabled(on)
            except OSError as e:
                log.error("Could not change autostart: %s", e)
                tray.showMessage("Meeting Blackout", f"Could not change autostart: {e}",
                                 QSystemTrayIcon.MessageIcon.Warning, 10000)
            act_autostart.setChecked(autostart.is_enabled())
            log.info("Start at login: %s", "on" if act_autostart.isChecked() else "off")

        act_autostart.triggered.connect(_toggle_autostart)
        menu.addAction(act_autostart)

        def _add_toggle(key: str) -> QAction:
            act = QAction(menu)
            act.setCheckable(True)

            def _toggle(on: bool) -> None:
                try:
                    save_setting(key, on)
                except OSError as e:
                    log.error("Could not save %s: %s", key, e)
                setattr(scheduler.cfg, key, on)  # takes effect now, not at the next poll
                log.info("%s: %s", key, "on" if on else "off")

            act.triggered.connect(_toggle)
            menu.addAction(act)
            return act

        act_lunch = _add_toggle("lunch_reminder")
        act_break = _add_toggle("break_reminder")

        def _sync_menu() -> None:
            # Re-read when the menu opens, in case things were changed from the CLI or config file.
            c = scheduler.cfg
            act_autostart.setChecked(autostart.is_enabled())
            act_lunch.setText(f"Lunch reminder at {parse_time(c.lunch_time):%H:%M}")
            act_lunch.setChecked(c.lunch_reminder)
            act_break.setText(f"Break reminder every {c.break_minutes} min")
            act_break.setChecked(c.break_reminder)

        _sync_menu()
        menu.aboutToShow.connect(_sync_menu)
        menu.addSeparator()
        _add("Check for updates", lambda: updates.check(manual=True))
        act_install = _add("Install update", updates.install)
        act_install.setVisible(False)
        version_item = _add(f"Version {__version__}", lambda: None)
        version_item.setEnabled(False)
        menu.addSeparator()
        _add("Quit", app.quit)

        def _on_available(version: str) -> None:
            act_install.setText(f"Install update {version}…")
            act_install.setVisible(True)

        updates.available.connect(_on_available)
        updates.installing.connect(lambda: act_install.setEnabled(False))
        updates.failed.connect(lambda _msg: act_install.setEnabled(True))
        tray.setContextMenu(menu)

        def _update_tooltip() -> None:
            tray.setToolTip(f"Meeting Blackout\n{scheduler.next_meeting_text()}")

        tooltip_timer = QTimer(tray)
        tooltip_timer.timeout.connect(_update_tooltip)
        tooltip_timer.start(10_000)  # keeps the "in N min" countdown current
        scheduler.meetings_updated.connect(_update_tooltip)
        _update_tooltip()
        tray.show()
        scheduler.notify.connect(
            lambda title, msg: tray.showMessage(title, msg, QSystemTrayIcon.MessageIcon.Warning, 15000)
        )
        updates.notify.connect(
            lambda title, msg: tray.showMessage(title, msg, QSystemTrayIcon.MessageIcon.Information, 15000)
        )

    if not cfg.ics_url:
        log.warning("No calendar URL configured yet")
        # First run: ask right away instead of waiting for the user to find the tray icon.
        QTimer.singleShot(1500, ask_for_url)

    log.info("meeting-blackout %s started (config: %s, %s)", __version__, SYSTEM_CONFIG_FILE, CONFIG_FILE)
    scheduler.start()
    if cfg.check_updates:
        updates.start()
    rc = app.exec()
    lock.unlock()
    return rc


def main() -> int:
    p = argparse.ArgumentParser(
        prog="meeting-blackout",
        description="Black out all screens 1 minute before calendar meetings.",
    )
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    sub = p.add_subparsers(dest="cmd")

    sub.add_parser("run", help="run the background app (default)")
    sp = sub.add_parser("set-url", help="set the ICS calendar URL (checked before saving)")
    sp.add_argument("url")
    sp.add_argument("--force", action="store_true", help="save even if the URL can't be read now")
    up = sub.add_parser("update", help="install the latest release (.deb installs only)")
    up.add_argument("--check", action="store_true", help="only report whether an update exists")
    au = sub.add_parser("autostart", help="turn starting at login on or off")
    au.add_argument("state", choices=["on", "off", "status"], nargs="?", default="status")
    ls = sub.add_parser("list", help="print upcoming meetings")
    ls.add_argument("--hours", type=int, default=24)
    tp = sub.add_parser("test-overlay", help="show the overlay for a fake meeting")
    tp.add_argument("seconds", type=int, nargs="?", default=20, help="fake meeting length")
    tp.add_argument("--join", action="store_true", help="include a Join button")

    args = p.parse_args()
    _setup_logging(args.verbose)
    handlers = {
        None: cmd_run, "run": cmd_run, "set-url": cmd_set_url, "update": cmd_update, "autostart": cmd_autostart,
        "list": cmd_list, "test-overlay": cmd_test_overlay,
    }
    return handlers[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
