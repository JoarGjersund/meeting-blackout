"""Read meetings from an iCalendar (.ics) feed, e.g. a published Outlook calendar."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import icalendar
import recurring_ical_events
import requests

# Online-meeting links commonly found in Outlook invites.
JOIN_URL_RE = re.compile(
    r"https://(?:"
    r"teams\.microsoft\.com/l/meetup-join/[^\s<>\"']+"
    r"|teams\.live\.com/meet/[^\s<>\"']+"
    r"|[\w.-]*zoom\.us/[jw]/[^\s<>\"']+"
    r"|meet\.google\.com/[a-z0-9-]+"
    r"|[\w.-]+\.webex\.com/[^\s<>\"']+"
    r")",
    re.IGNORECASE,
)
CANCELLED_PREFIXES = ("canceled:", "cancelled:", "avlyst:")
# Outlook "Show as" values that mark a time block rather than a meeting.
# (TENTATIVE is kept: that's usually an invite you haven't answered yet.)
NOT_A_MEETING_STATUSES = {"FREE", "WORKINGELSEWHERE", "OOF"}


@dataclass(frozen=True)
class Meeting:
    id: str
    subject: str
    start: datetime  # aware, UTC
    end: datetime  # aware, UTC
    location: str = ""
    join_url: str = ""

    @property
    def key(self) -> str:
        """Unique per occurrence (recurring meetings share a UID)."""
        return f"{self.id}|{self.start.isoformat()}"


class FeedError(RuntimeError):
    pass


def _to_utc(value) -> datetime:
    if isinstance(value, datetime):
        if value.tzinfo is None:  # floating time: interpret as local time
            value = value.astimezone()
        return value.astimezone(timezone.utc)
    raise TypeError(value)


def _text(component, name: str) -> str:
    value = component.get(name)
    return str(value).strip() if value is not None else ""


def _is_relevant(ev) -> bool:
    start = ev.get("DTSTART")
    if start is None or not isinstance(start.dt, datetime):
        return False  # all-day (DATE values) or broken
    if _text(ev, "X-MICROSOFT-CDO-ALLDAYEVENT").upper() == "TRUE":
        return False
    if _text(ev, "STATUS").upper() == "CANCELLED":
        return False
    if _text(ev, "SUMMARY").lower().startswith(CANCELLED_PREFIXES):
        return False
    busy = _text(ev, "X-MICROSOFT-CDO-BUSYSTATUS").upper()
    if busy in NOT_A_MEETING_STATUSES or (not busy and _text(ev, "TRANSP").upper() == "TRANSPARENT"):
        return False
    return True


def _join_url(ev) -> str:
    for name in ("X-MICROSOFT-SKYPETEAMSMEETINGURL", "X-MICROSOFT-ONLINEMEETINGEXTERNALLINK", "URL"):
        value = _text(ev, name)
        if JOIN_URL_RE.match(value):
            return value
    for name in ("LOCATION", "DESCRIPTION", "X-ALT-DESC"):
        m = JOIN_URL_RE.search(_text(ev, name))
        if m:
            return m.group(0).rstrip(".,;)>")
    return ""


def parse_ics(data: bytes | str, start: datetime, end: datetime) -> list[Meeting]:
    """Expand recurrences and return meetings overlapping [start, end), sorted."""
    try:
        cal = icalendar.Calendar.from_ical(data)
    except ValueError as e:
        raise FeedError(f"Not a valid iCalendar feed: {e}") from e
    meetings = []
    for ev in recurring_ical_events.of(cal).between(start, end):
        if not _is_relevant(ev):
            continue
        ev_start = _to_utc(ev["DTSTART"].dt)
        if ev.get("DTEND") is not None:
            ev_end = _to_utc(ev["DTEND"].dt)
        elif ev.get("DURATION") is not None:
            ev_end = ev_start + ev["DURATION"].dt
        else:
            ev_end = ev_start
        meetings.append(
            Meeting(
                id=_text(ev, "UID") or f"{_text(ev, 'SUMMARY')}@{ev_start.isoformat()}",
                subject=_text(ev, "SUMMARY") or "(no title)",
                start=ev_start,
                end=ev_end,
                location=_text(ev, "LOCATION"),
                join_url=_join_url(ev),
            )
        )
    meetings.sort(key=lambda m: (m.start, m.end))
    return meetings


def download(url: str) -> bytes:
    url = url.strip()
    if url.startswith("webcal://"):
        url = "https://" + url[len("webcal://"):]
    if url.startswith("file://"):
        url = url[len("file://"):]
    if not url.startswith(("http://", "https://")):
        try:
            return Path(url).expanduser().read_bytes()
        except OSError as e:
            raise FeedError(f"Cannot read calendar file: {e}") from e
    resp = requests.get(url, timeout=30, headers={"User-Agent": "meeting-blackout"})
    if resp.status_code in (401, 403, 404):
        raise FeedError(
            f"Calendar URL returned HTTP {resp.status_code}. The link may have been "
            "unpublished or reset; publish it again and update the URL."
        )
    resp.raise_for_status()
    return resp.content


def fetch_meetings(urls: list[str], hours_ahead: int = 24) -> list[Meeting]:
    if not urls:
        raise FeedError("No calendar URL configured. Right-click the tray icon → 'Set calendar URL…'.")
    now = datetime.now(timezone.utc)
    start = now - timedelta(hours=4)  # include meetings in progress
    end = now + timedelta(hours=hours_ahead)
    meetings: list[Meeting] = []
    for url in urls:
        meetings.extend(parse_ics(download(url), start, end))
    meetings.sort(key=lambda m: (m.start, m.end))
    return meetings
