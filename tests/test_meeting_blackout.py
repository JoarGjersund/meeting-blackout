from datetime import datetime, timedelta, timezone

from PySide6.QtCore import QEventLoop, QTimer

from meeting_blackout.config import Config
from meeting_blackout.outlook import parse_events
from meeting_blackout.scheduler import Scheduler


def now():
    return datetime.now(timezone.utc)


def ev(id_, start, end, **kw):
    fmt = lambda d: {"dateTime": d.strftime("%Y-%m-%dT%H:%M:%S.0000000"), "timeZone": "UTC"}
    return {"id": id_, "subject": id_, "start": fmt(start), "end": fmt(end), **kw}


def wait(app, ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def test_parse_filters_irrelevant_events():
    n = now()
    meetings = parse_events([
        ev("b", n + timedelta(hours=2), n + timedelta(hours=3)),
        ev("a", n + timedelta(hours=1), n + timedelta(hours=2),
           onlineMeeting={"joinUrl": "https://join"}, location={"displayName": " Room 1 "}),
        ev("allday", n, n + timedelta(days=1), isAllDay=True),
        ev("cancelled", n, n + timedelta(hours=1), isCancelled=True),
        ev("declined", n, n + timedelta(hours=1), responseStatus={"response": "declined"}),
        ev("free", n, n + timedelta(hours=1), showAs="free"),
    ])
    assert [m.subject for m in meetings] == ["a", "b"]
    a = meetings[0]
    assert a.start.tzinfo is timezone.utc
    assert a.join_url == "https://join"
    assert a.location == "Room 1"


def test_parse_handles_seven_digit_fraction():
    m = parse_events([{
        "id": "x", "subject": "x",
        "start": {"dateTime": "2026-12-01T09:00:00.1234567", "timeZone": "UTC"},
        "end": {"dateTime": "2026-12-01T09:30:00.0000000", "timeZone": "UTC"},
    }])[0]
    assert m.start == datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)


def test_shows_one_minute_before_not_earlier(qapp):
    s = Scheduler(Config(), None)
    n = now()
    s.meetings = parse_events([ev("later", n + timedelta(seconds=90), n + timedelta(minutes=30))])
    s._tick()
    assert s.overlay is None
    s.meetings = parse_events([ev("soon", n + timedelta(seconds=50), n + timedelta(minutes=30))])
    s._tick()
    assert s.overlay is not None and s.overlay.meeting.subject == "soon"
    s.overlay.close(dismissed=True)


def test_skips_meetings_started_long_ago(qapp):
    s = Scheduler(Config(), None)
    n = now()
    s.meetings = parse_events([ev("late", n - timedelta(minutes=10), n + timedelta(minutes=30))])
    s._tick()
    assert s.overlay is None


def test_dismiss_persists_and_next_meeting_triggers(qapp):
    s = Scheduler(Config(), None)
    n = now()
    s.meetings = parse_events([
        ev("first", n + timedelta(seconds=10), n + timedelta(minutes=30)),
        ev("second", n + timedelta(seconds=20), n + timedelta(minutes=30)),
    ])
    s._tick()
    assert s.overlay.meeting.subject == "first"
    s.overlay.dismiss()
    assert s.overlay is None
    s._tick()
    assert s.overlay.meeting.subject == "second"
    s.overlay.close(dismissed=True)

    restarted = Scheduler(Config(), None)
    restarted.meetings = s.meetings
    restarted._tick()
    assert restarted.overlay is None


def test_overlay_hides_itself_when_meeting_ends(qapp):
    s = Scheduler(Config(), None)
    n = now()
    s.meetings = parse_events([ev("short", n, n + timedelta(seconds=2))])
    s._tick()
    assert s.overlay is not None
    wait(qapp, 3500)
    assert s.overlay is None
    assert any(k.startswith("short|") for k in s.dismissed)


def test_overlay_hides_when_meeting_removed_from_calendar(qapp):
    s = Scheduler(Config(), None)
    n = now()
    s.meetings = parse_events([ev("gone", n, n + timedelta(minutes=30))])
    s._tick()
    assert s.overlay is not None
    s._on_fetched([])
    assert s.overlay is None
