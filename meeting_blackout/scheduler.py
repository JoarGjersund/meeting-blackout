"""Polls the calendar and decides when to show / hide the overlay."""

from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime, timedelta, timezone

from PySide6.QtCore import QObject, QTimer, Signal

from .auth import Auth, AuthError
from .config import STATE_DIR, STATE_FILE, Config
from .outlook import Meeting, fetch_meetings
from .overlay import Overlay

log = logging.getLogger(__name__)

TICK_MS = 5_000


class Scheduler(QObject):
    _fetched = Signal(object)  # list[Meeting]
    _fetch_failed = Signal(str, bool)  # message, is_auth_error
    notify = Signal(str, str)  # title, message (shown by the tray icon)

    def __init__(self, cfg: Config, auth: Auth | None):
        super().__init__()
        self.cfg = cfg
        self.auth = auth
        self.meetings: list[Meeting] = []
        self.overlay: Overlay | None = None
        self.overlay_key: str | None = None
        self.dismissed: dict[str, str] = self._load_state()  # key -> end iso
        self._fetching = False
        self._auth_warned = False
        self._last_wall = time.time()

        self._fetched.connect(self._on_fetched)
        self._fetch_failed.connect(self._on_fetch_failed)

        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(TICK_MS)
        self._tick_timer.timeout.connect(self._tick)

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(max(1, cfg.poll_minutes) * 60_000)
        self._poll_timer.timeout.connect(self.refresh)

    # ---- lifecycle -------------------------------------------------------

    def start(self) -> None:
        self._tick_timer.start()
        self._poll_timer.start()
        self.refresh()

    # ---- persistence -----------------------------------------------------

    def _load_state(self) -> dict[str, str]:
        try:
            return dict(json.loads(STATE_FILE.read_text()).get("dismissed", {}))
        except (OSError, ValueError):
            return {}

    def _save_state(self) -> None:
        now = datetime.now(timezone.utc)
        self.dismissed = {
            k: end
            for k, end in self.dismissed.items()
            if datetime.fromisoformat(end) > now - timedelta(days=1)
        }
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        STATE_FILE.write_text(json.dumps({"dismissed": self.dismissed}, indent=2))

    # ---- calendar fetching -----------------------------------------------

    def refresh(self) -> None:
        if self._fetching or self.auth is None:
            return
        self._fetching = True
        threading.Thread(target=self._fetch_worker, daemon=True).start()

    def _fetch_worker(self) -> None:
        try:
            token = self.auth.token_silent()
            meetings = fetch_meetings(token)
        except AuthError as e:
            self._fetch_failed.emit(str(e), True)
        except Exception as e:  # network errors, HTTP errors, ...
            self._fetch_failed.emit(f"{type(e).__name__}: {e}", False)
        else:
            self._fetched.emit(meetings)

    def _on_fetched(self, meetings: list[Meeting]) -> None:
        self._fetching = False
        self._auth_warned = False
        self.meetings = meetings
        log.info("Fetched %d meetings", len(meetings))
        for m in meetings:
            log.debug("  %s  %s", m.start.astimezone().strftime("%a %H:%M"), m.subject)
        # Close the overlay if its meeting was cancelled / removed.
        if self.overlay and self.overlay.is_open:
            if not any(m.key == self.overlay_key for m in meetings):
                log.info("Meeting %s disappeared from calendar; hiding overlay", self.overlay_key)
                self.overlay.close(dismissed=False)
        self._tick()

    def _on_fetch_failed(self, message: str, is_auth: bool) -> None:
        self._fetching = False
        log.warning("Calendar fetch failed: %s", message)
        if is_auth and not self._auth_warned:
            self._auth_warned = True
            self.notify.emit("Meeting Blackout: sign-in needed", message)

    # ---- show / hide logic -----------------------------------------------

    def _tick(self) -> None:
        wall = time.time()
        if wall - self._last_wall > TICK_MS / 1000 * 6:
            log.info("Clock jumped %.0fs (resume from sleep?); refreshing", wall - self._last_wall)
            self.refresh()
        self._last_wall = wall

        if self.overlay and self.overlay.is_open:
            return  # the overlay hides itself at the meeting end

        now = datetime.now(timezone.utc)
        lead = timedelta(seconds=self.cfg.lead_seconds)
        max_late = timedelta(minutes=self.cfg.max_late_minutes)
        for m in self.meetings:  # sorted by start, so earliest wins
            if m.key in self.dismissed:
                continue
            if m.start - lead <= now < m.end and now < m.start + max_late:
                self.show_overlay(m)
                return

    def show_overlay(self, meeting: Meeting) -> None:
        log.info("Showing overlay for %r", meeting.subject)
        self.overlay = Overlay(meeting)
        self.overlay_key = meeting.key
        self.overlay.closed.connect(lambda by_user, m=meeting: self._on_overlay_closed(m, by_user))
        self.overlay.show()

    def _on_overlay_closed(self, meeting: Meeting, by_user: bool) -> None:
        log.info("Overlay closed (%s)", "dismissed" if by_user else "meeting ended")
        # Either way, never show this occurrence again.
        self.dismissed[meeting.key] = meeting.end.isoformat()
        self._save_state()
        self.overlay = None
        self.overlay_key = None
