"""Fetch upcoming meetings from Microsoft Graph."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import requests

GRAPH_CALENDAR_VIEW = "https://graph.microsoft.com/v1.0/me/calendarView"
SELECT = (
    "id,subject,start,end,location,onlineMeeting,isAllDay,isCancelled,"
    "showAs,responseStatus"
)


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
        """Unique per occurrence (recurring meetings share ids across edits)."""
        return f"{self.id}|{self.start.isoformat()}"


def _parse_graph_dt(value: dict) -> datetime:
    # With Prefer: outlook.timezone="UTC", dateTime looks like
    # "2026-12-01T09:00:00.0000000" and timeZone == "UTC".
    raw = value["dateTime"].split(".")[0]
    return datetime.fromisoformat(raw).replace(tzinfo=timezone.utc)


def _is_relevant(ev: dict) -> bool:
    if ev.get("isAllDay") or ev.get("isCancelled"):
        return False
    if (ev.get("responseStatus") or {}).get("response") == "declined":
        return False
    if ev.get("showAs") == "free":
        return False
    return True


def parse_events(events: list[dict]) -> list[Meeting]:
    meetings = []
    for ev in events:
        if not _is_relevant(ev):
            continue
        meetings.append(
            Meeting(
                id=ev["id"],
                subject=ev.get("subject") or "(no title)",
                start=_parse_graph_dt(ev["start"]),
                end=_parse_graph_dt(ev["end"]),
                location=((ev.get("location") or {}).get("displayName") or "").strip(),
                join_url=((ev.get("onlineMeeting") or {}).get("joinUrl") or ""),
            )
        )
    meetings.sort(key=lambda m: (m.start, m.end))
    return meetings


def fetch_meetings(access_token: str, hours_ahead: int = 24) -> list[Meeting]:
    now = datetime.now(timezone.utc)
    # Look back a few hours so meetings in progress are included.
    start = now - timedelta(hours=4)
    end = now + timedelta(hours=hours_ahead)
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Prefer": 'outlook.timezone="UTC"',
    }
    params = {
        "startDateTime": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "endDateTime": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "$select": SELECT,
        "$orderby": "start/dateTime",
        "$top": "100",
    }
    url: str | None = GRAPH_CALENDAR_VIEW
    events: list[dict] = []
    while url:
        resp = requests.get(url, headers=headers, params=params, timeout=30)
        resp.raise_for_status()
        body = resp.json()
        events.extend(body.get("value", []))
        url = body.get("@odata.nextLink")
        params = None  # nextLink already carries the query
    return parse_events(events)
