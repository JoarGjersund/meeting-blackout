from datetime import datetime, timedelta, timezone

from PyQt6.QtCore import QEventLoop, QTimer

from meeting_blackout.config import Config
from meeting_blackout.feed import Meeting
from meeting_blackout.scheduler import Scheduler


def now():
    return datetime.now(timezone.utc).replace(microsecond=0)


def mk(id_, start, end):
    return Meeting(id=id_, subject=id_, start=start, end=end)


def scheduler(*meetings):
    s = Scheduler(Config(), reload_config=False)
    s.meetings = sorted(meetings, key=lambda m: m.start)
    return s


def wait(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def test_shows_one_minute_before_not_earlier(qapp):
    n = now()
    s = scheduler(mk("later", n + timedelta(seconds=90), n + timedelta(minutes=30)))
    s._tick()
    assert s.overlay is None
    s.meetings = [mk("soon", n + timedelta(seconds=50), n + timedelta(minutes=30))]
    s._tick()
    assert s.overlay is not None and s.overlay.meeting.subject == "soon"
    s.overlay.close(dismissed=True)


def test_skips_meetings_started_long_ago(qapp):
    n = now()
    s = scheduler(mk("late", n - timedelta(minutes=10), n + timedelta(minutes=30)))
    s._tick()
    assert s.overlay is None


def test_dismiss_persists_and_next_meeting_triggers(qapp):
    n = now()
    s = scheduler(
        mk("first", n + timedelta(seconds=10), n + timedelta(minutes=30)),
        mk("second", n + timedelta(seconds=17), n + timedelta(minutes=30)),
    )
    s.cfg.lead_seconds = 15  # "second" becomes due ~2 s after "first"
    s._tick()
    assert s.overlay.meeting.subject == "first" and s.overlay.also == []
    s.overlay.dismiss()
    assert s.overlay is None
    s._tick()
    assert s.overlay is None  # "second" not due yet
    wait(2500)
    s._tick()
    assert s.overlay.meeting.subject == "second"
    s.overlay.close(dismissed=True)

    restarted = scheduler(*s.meetings)
    restarted._tick()
    assert restarted.overlay is None


def test_overlay_hides_itself_when_meeting_ends(qapp):
    n = now()
    s = scheduler(mk("short", n, n + timedelta(seconds=2)))
    s._tick()
    assert s.overlay is not None
    wait(3500)
    assert s.overlay is None
    assert any(k.startswith("short|") for k in s.dismissed)


def test_overlay_hides_when_meeting_removed_from_calendar(qapp):
    n = now()
    s = scheduler(mk("gone", n, n + timedelta(minutes=30)))
    s._tick()
    assert s.overlay is not None
    s._on_fetched([])
    assert s.overlay is None


def test_simultaneous_meetings_share_one_overlay(qapp):
    n = now()
    s = scheduler(
        mk("standup", n + timedelta(seconds=30), n + timedelta(minutes=30)),
        mk("weekly", n + timedelta(seconds=30), n + timedelta(minutes=30)),
        mk("long", n + timedelta(seconds=30), n + timedelta(hours=7)),
    )
    s._tick()
    assert s.overlay.meeting.subject == "standup"
    assert [m.subject for m in s.overlay.also] == ["weekly", "long"]
    s.overlay.dismiss()
    s._tick()
    assert s.overlay is None  # one Esc dismissed all three


def test_tooltip_names_the_meeting_in_progress_and_the_next_one(qapp):
    t = now()
    s = scheduler(mk("Stand-up", t - timedelta(minutes=5), t + timedelta(minutes=10)),
                  mk("Planning", t + timedelta(minutes=90), t + timedelta(minutes=120)))
    s.cfg.ics_url = ["https://example.com/cal.ics"]
    end = (t + timedelta(minutes=10)).astimezone()
    start = (t + timedelta(minutes=90)).astimezone()
    day = "" if start.date() == t.astimezone().date() else "tomorrow "
    assert s.next_meeting_text(t) == (
        f"Now: Stand-up (until {end:%H:%M})\n"
        f"Next: Planning, {day}{start:%H:%M} (in 1 h 30 min)"
    )
    s.meetings = []
    assert s.next_meeting_text(t) == "No meetings in the next 24 hours"
    s.cfg.ics_url = []
    assert s.next_meeting_text(t) == "No calendar URL set"
