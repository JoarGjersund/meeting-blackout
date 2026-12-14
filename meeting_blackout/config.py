"""Configuration and on-disk paths.

Settings are layered (later wins):
  built-in defaults -> /etc/meeting-blackout/config.toml -> ~/.config/meeting-blackout/config.toml
  -> MEETING_BLACKOUT_ICS_URL environment variable.
"""

from __future__ import annotations

import json
import logging
import os
import re
import tomllib
from dataclasses import dataclass, field, fields
from datetime import time as dtime
from pathlib import Path

APP_NAME = "meeting-blackout"

log = logging.getLogger(__name__)


def _xdg(var: str, default: str) -> Path:
    return Path(os.environ.get(var) or Path.home() / default)


SYSTEM_CONFIG_FILE = Path(os.environ.get("MEETING_BLACKOUT_SYSTEM_CONFIG", "/etc/meeting-blackout/config.toml"))
CONFIG_DIR = _xdg("XDG_CONFIG_HOME", ".config") / APP_NAME
STATE_DIR = _xdg("XDG_STATE_HOME", ".local/state") / APP_NAME
CONFIG_FILE = CONFIG_DIR / "config.toml"
STATE_FILE = STATE_DIR / "state.json"
LOG_FILE = STATE_DIR / "meeting-blackout.log"

DEFAULT_CONFIG = """\
# Meeting Blackout user configuration.
# Values here override the system-wide defaults in /etc/meeting-blackout/config.toml.

# Secret link to your calendar in iCalendar format. In Outlook on the web:
# Settings -> Calendar -> Shared calendars -> Publish a calendar -> copy the ICS link.
# Several calendars: ics_url = ["https://...", "https://..."]
ics_url = ""

# Seconds before the meeting start to black out the screens.
# lead_seconds = 60

# How often to re-fetch the calendar, in minutes.
# poll_minutes = 5

# Don't pop up the overlay for a meeting that started more than this many
# minutes ago (e.g. when the laptop wakes up mid-meeting).
# max_late_minutes = 5

# Check GitHub for new versions (the tray icon offers to install them).
# check_updates = true

# Show a notification when it's time for lunch (also a checkbox in the tray menu).
# lunch_reminder = true
# lunch_time = "11:30"

# Show a notification every break_minutes reminding you to take a break
# (also a checkbox in the tray menu).
# break_reminder = false
# break_minutes = 60
"""


@dataclass
class Config:
    ics_url: list[str] = field(default_factory=list)
    lead_seconds: int = 60
    poll_minutes: int = 5
    max_late_minutes: int = 5
    check_updates: bool = True
    lunch_reminder: bool = True
    lunch_time: str = "11:30"
    break_reminder: bool = False
    break_minutes: int = 60


def parse_time(value: str, default: dtime = dtime(11, 30)) -> dtime:
    """Parse "HH:MM" (seconds, if any, are ignored); fall back to `default`."""
    try:
        hour, minute = str(value).strip().split(":")[:2]
        return dtime(int(hour), int(minute))
    except ValueError:
        log.error("Invalid time %r, using %s", value, default.strftime("%H:%M"))
        return default


def ensure_config_file() -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    if not CONFIG_FILE.exists():
        fd = os.open(CONFIG_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(DEFAULT_CONFIG)


def _as_url_list(value) -> list[str]:
    if isinstance(value, str):
        value = [value]
    return [u.strip() for u in value if isinstance(u, str) and u.strip()]


def _apply(cfg: Config, path: Path) -> None:
    try:
        with path.open("rb") as f:
            data = tomllib.load(f)
    except FileNotFoundError:
        return
    except (OSError, tomllib.TOMLDecodeError) as e:
        log.error("Ignoring unreadable config %s: %s", path, e)
        return
    for f in fields(cfg):
        if f.name not in data:
            continue
        if f.name == "ics_url":
            urls = _as_url_list(data["ics_url"])
            if urls:  # an empty value doesn't override a lower layer
                cfg.ics_url = urls
        else:
            setattr(cfg, f.name, type(getattr(cfg, f.name))(data[f.name]))


def load_config() -> Config:
    ensure_config_file()
    cfg = Config()
    _apply(cfg, SYSTEM_CONFIG_FILE)
    _apply(cfg, CONFIG_FILE)
    env = os.environ.get("MEETING_BLACKOUT_ICS_URL")
    if env:
        cfg.ics_url = _as_url_list(env.split())
    return cfg


def save_setting(key: str, value: str | bool | int) -> None:
    """Set one key in the user config file, keeping everything else intact."""
    ensure_config_file()
    text = CONFIG_FILE.read_text()
    line = f"{key} = {json.dumps(value)}"  # JSON strings/bools/ints are valid TOML
    pattern = re.compile(rf"^#?\s*{re.escape(key)}\s*=.*$", re.MULTILINE)
    if pattern.search(text):
        text = pattern.sub(lambda _: line, text, count=1)
    else:
        text = text.rstrip("\n") + "\n" + line + "\n"
    CONFIG_FILE.write_text(text)
    os.chmod(CONFIG_FILE, 0o600)  # the link is a secret


def save_ics_url(url: str) -> None:
    save_setting("ics_url", url.strip())
