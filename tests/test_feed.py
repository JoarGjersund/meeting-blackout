from datetime import datetime, timezone
from pathlib import Path

import pytest

from meeting_blackout.config import load_config, save_ics_url
from meeting_blackout.feed import FeedError, download, fetch_meetings, parse_ics

SAMPLE = Path(__file__).with_name("outlook_sample.ics")
UTC = timezone.utc


def window(day_from, day_to):
    return datetime(2026, 12, day_from, tzinfo=UTC), datetime(2026, 12, day_to, tzinfo=UTC)


def test_outlook_feed_filters_and_converts_timezones():
    meetings = parse_ics(SAMPLE.read_bytes(), *window(1, 2))
    # Standup excluded on Dec 1 (EXDATE); cancelled, free, working-elsewhere,
    # out-of-office and all-day skipped; tentative kept.
    assert [(m.subject, m.start.strftime("%H:%M")) for m in meetings] == [
        ("Design review", "12:00"),  # 13:00 W. Europe (UTC+1 in winter)
        ("UTC meeting", "15:00"),
        ("Maybe sync", "16:00"),
    ]
    review = meetings[0]
    assert review.start.tzinfo is not None
    assert review.end == datetime(2026, 12, 1, 13, 0, tzinfo=UTC)
    assert review.location == "Room 4"
    assert review.join_url.startswith("https://teams.microsoft.com/l/meetup-join/")


def test_recurrence_expansion_and_moved_occurrence():
    meetings = parse_ics(SAMPLE.read_bytes(), *window(2, 5))
    standups = [m for m in meetings if m.id == "standup-uid"]
    assert [(m.subject, m.start.isoformat()) for m in standups] == [
        ("Daily standup (moved)", "2026-12-03T10:00:00+00:00"),
    ]
    # Occurrences of a recurring meeting must have distinct keys.
    all_standups = [m for m in parse_ics(SAMPLE.read_bytes(), *window(1, 12)) if m.id == "standup-uid"]
    assert len(all_standups) == 3  # Dec 3 (moved), Dec 8, Dec 10
    assert len({m.key for m in all_standups}) == 3
    assert all_standups[1].join_url.startswith("https://teams.microsoft.com/l/meetup-join/")


def test_summer_time_offset():
    ics = SAMPLE.read_text().replace("20261201T130000", "20260701T130000").replace(
        "20261201T140000", "20260701T140000"
    )
    review = [m for m in parse_ics(ics, datetime(2026, 7, 1, tzinfo=UTC), datetime(2026, 7, 2, tzinfo=UTC))
              if m.id == "review-uid"][0]
    assert review.start == datetime(2026, 7, 1, 11, 0, tzinfo=UTC)  # UTC+2 in summer


def test_invalid_feed_raises():
    with pytest.raises(FeedError):
        parse_ics(b"<html>Sign in</html>", *window(1, 2))


def test_download_local_file_and_webcal_scheme(tmp_path):
    assert download(str(SAMPLE)).startswith(b"BEGIN:VCALENDAR")
    assert download(f"file://{SAMPLE}").startswith(b"BEGIN:VCALENDAR")
    with pytest.raises(FeedError):
        download(str(tmp_path / "missing.ics"))


def test_fetch_without_url_raises():
    with pytest.raises(FeedError):
        fetch_meetings([])


def test_save_ics_url_round_trip():
    url = 'https://outlook.office365.com/owa/calendar/abc@x.com/def/calendar.ics?a="1"'
    save_ics_url(url)
    assert load_config().ics_url == [url]
    save_ics_url("https://example.com/other.ics")
    assert load_config().ics_url == ["https://example.com/other.ics"]
