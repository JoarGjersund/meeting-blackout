"""Polls the calendar feed and decides when to show / hide the overlay."""

from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime, timedelta, timezone

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from .config import STATE_DIR, STATE_FILE, Config, load_config
from .feed import FeedError, Meeting, fetch_meetings
from .overlay import Overlay

log = logging.getLogger(__name__)

TICK_MS = 5_000


class Scheduler(QObject):
    _fetched = pyqtSignal(object)  # list[Meeting]
    _fetch_failed = pyqtSignal(str, bool)  # message, needs_user_action
    notify = pyqtSignal(str, str)  # title, message (shown by the tray icon)

    def __init__(self, cfg: Config, reload_config: bool = True):
        super().__init__()
        self.cfg = cfg
        self._reload_config = reload_config
        self.meetings: list[Meeting] = []
        self.overlay: Overlay | None = None
        self.overlay_key: str | None = None
        self.dismissed: dict[str, str] = self._load_state()  # key -> end iso
        self._fetching = False
        self._warned = False
        self._last_wall = time.time()

        self._fetched.connect(self._on_fetched)
        self._fetch_failed.connect(self._on_fetch_failed)

        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(TICK_MS)
        self._tick_timer.timeout.connect(self._tick)

        self._poll_timer = QTimer(self)
        self._poll_timer.timeout.connect(self.refresh)

    # ---- lifecycle -------------------------------------------------------

    def start(self) -> None:
        self._tick_timer.start()
        self._poll_timer.start(max(1, self.cfg.poll_minutes) * 60_000)
        self.refresh()

    # ---- persistence -----------------------------------------------------

    def _load_state(self) -> dict[str, str]:
        try:
            return dict(json.loads(STATE_FILE.read_text()).get("dismissed", {}))
        except (OSError, ValueError):
            return {}

    def _save_state(self) -> None:
        cutoff = datetime.now(timezone.utc) - timedelta(days=1)
        self.dismissed = {
            k: end for k, end in self.dismissed.items() if datetime.fromisoformat(end) > cutoff
        }
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        STATE_FILE.write_text(json.dumps({"dismissed": self.dismissed}, indent=2))

    # ---- calendar fetching -----------------------------------------------

    def refresh(self) -> None:
        if self._fetching:
            return
        if self._reload_config:
            self.cfg = load_config()  # pick up a new URL without restarting
        self._fetching = True
        threading.Thread(target=self._fetch_worker, args=(list(self.cfg.ics_url),), daemon=True).start()

    def _fetch_worker(self, urls: list[str]) -> None:
        try:
            meetings = fetch_meetings(urls)
        except FeedError as e:
            self._fetch_failed.emit(str(e), True)
        except Exception as e:  # network errors etc.: transient, retry next poll
            self._fetch_failed.emit(f"{type(e).__name__}: {e}", False)
        else:
            self._fetched.emit(meetings)

    def _on_fetched(self, meetings: list[Meeting]) -> None:
        self._fetching = False
        self._warned = False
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

    def _on_fetch_failed(self, message: str, needs_user_action: bool) -> None:
        self._fetching = False
        log.warning("Calendar fetch failed: %s", message)
        if needs_user_action and not self._warned:
            self._warned = True
            self.notify.emit("Meeting Blackout", message)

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
        due = [
            m for m in self.meetings  # sorted by (start, end): earliest/shortest first
            if m.key not in self.dismissed
            and m.start - lead <= now < m.end
            and now < m.start + max_late
        ]
        if due:
            # Meetings starting together share one overlay and one dismissal.
            self.show_overlay(due[0], due[1:])

    def show_overlay(self, meeting: Meeting, also: list[Meeting] | tuple = ()) -> None:
        log.info("Showing overlay for %r (+%d more)", meeting.subject, len(also))
        self.overlay = Overlay(meeting, also)
        self.overlay_key = meeting.key
        group = [meeting, *also]
        self.overlay.closed.connect(lambda by_user, g=group: self._on_overlay_closed(g, by_user))
        self.overlay.show()

    def _on_overlay_closed(self, group: list[Meeting], by_user: bool) -> None:
        log.info("Overlay closed (%s)", "dismissed" if by_user else "meeting ended")
        # Either way, never show these occurrences again.
        for m in group:
            self.dismissed[m.key] = m.end.isoformat()
        self._save_state()
        self.overlay = None
        self.overlay_key = None
