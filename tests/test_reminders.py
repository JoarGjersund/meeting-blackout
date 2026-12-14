from datetime import datetime, timedelta

from meeting_blackout import config
from meeting_blackout.config import Config, parse_time
from meeting_blackout.scheduler import Scheduler


def sched(**kw):
    s = Scheduler(Config(**kw), reload_config=False)
    s.got = []
    s.remind.connect(lambda title, msg: s.got.append(title))
    s.take_break.connect(lambda title, msg: s.got.append(title))
    return s


def hhmm(delta_minutes=0):
    return f"{datetime.now() + timedelta(minutes=delta_minutes):%H:%M}"


def test_lunch_fires_once_a_day_even_after_restart(qapp):
    s = sched(lunch_time=hhmm())
    s._check_reminders()
    s._check_reminders()
    assert s.got == ["Lunch time"]
    restarted = sched(lunch_time=hhmm())
    restarted._check_reminders()
    assert restarted.got == []


def test_lunch_not_before_time_nor_long_after_nor_when_off(qapp):
    for kw in ({"lunch_time": hhmm(+30)}, {"lunch_time": hhmm(-30)},
               {"lunch_time": hhmm(), "lunch_reminder": False}):
        s = sched(**kw)
        s._check_reminders()
        assert s.got == [], kw


def test_break_off_by_default_and_repeats_when_on(qapp):
    s = sched(lunch_reminder=False)
    s._check_reminders()
    s._break_due = 0
    s._check_reminders()
    assert s.got == []  # off by default

    s.cfg.break_reminder = True
    s._check_reminders()  # switching it on starts the countdown
    assert s.got == []
    s._break_due = 0
    s._check_reminders()
    s._check_reminders()
    assert s.got == ["Take a break"]
    s._break_due = 0
    s._check_reminders(restart_break=True)  # woke from sleep: countdown starts over
    assert s.got == ["Take a break"]
    s._break_due = 0
    s._check_reminders()
    assert s.got == ["Take a break"] * 2


def test_parse_time():
    assert parse_time("7:05").strftime("%H:%M") == "07:05"
    assert parse_time("12:15:00").strftime("%H:%M") == "12:15"
    assert parse_time("noon").strftime("%H:%M") == "11:30"
    assert parse_time("25:00").strftime("%H:%M") == "11:30"


def test_defaults_and_save_setting_round_trip():
    config.CONFIG_FILE.unlink(missing_ok=True)
    cfg = config.load_config()
    assert (cfg.lunch_reminder, cfg.lunch_time, cfg.break_reminder, cfg.break_minutes) == (True, "11:30", False, 60)
    config.save_setting("break_reminder", True)
    config.save_setting("lunch_reminder", False)
    config.save_ics_url(" https://example.com/a.ics ")
    cfg = config.load_config()
    assert (cfg.lunch_reminder, cfg.break_reminder) == (False, True)
    assert cfg.ics_url == ["https://example.com/a.ics"]
    assert config.CONFIG_FILE.read_text().count("break_reminder =") == 1
    config.CONFIG_FILE.unlink()
