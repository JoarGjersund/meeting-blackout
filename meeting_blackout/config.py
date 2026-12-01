"""Configuration and on-disk paths."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

APP_NAME = "meeting-blackout"


def _xdg(var: str, default: str) -> Path:
    return Path(os.environ.get(var) or Path.home() / default)


CONFIG_DIR = _xdg("XDG_CONFIG_HOME", ".config") / APP_NAME
STATE_DIR = _xdg("XDG_STATE_HOME", ".local/state") / APP_NAME
CONFIG_FILE = CONFIG_DIR / "config.toml"
TOKEN_CACHE_FILE = CONFIG_DIR / "token_cache.bin"
STATE_FILE = STATE_DIR / "state.json"
LOG_FILE = STATE_DIR / "meeting-blackout.log"

DEFAULT_CONFIG = """\
# Meeting Blackout configuration.
#
# client_id: the "Application (client) ID" of your Entra ID (Azure AD) app
#            registration. See README.md for the 2-minute setup.
# tenant:    "organizations" works for any work/school account. You can also
#            use your tenant ID or domain (e.g. "contoso.onmicrosoft.com").
client_id = ""
tenant = "organizations"

# Seconds before the meeting start to black out the screens.
lead_seconds = 60

# How often to re-fetch the calendar, in minutes.
poll_minutes = 5

# Don't pop up the overlay for a meeting that started more than this many
# minutes ago (e.g. when the laptop wakes up mid-meeting).
max_late_minutes = 5
"""


@dataclass
class Config:
    client_id: str = ""
    tenant: str = "organizations"
    lead_seconds: int = 60
    poll_minutes: int = 5
    max_late_minutes: int = 5


def ensure_config_file() -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    if not CONFIG_FILE.exists():
        CONFIG_FILE.write_text(DEFAULT_CONFIG)


def load_config() -> Config:
    ensure_config_file()
    with CONFIG_FILE.open("rb") as f:
        data = tomllib.load(f)
    cfg = Config()
    for key in cfg.__dataclass_fields__:
        if key in data:
            setattr(cfg, key, type(getattr(cfg, key))(data[key]))
    # Environment overrides (handy for testing).
    cfg.client_id = os.environ.get("MEETING_BLACKOUT_CLIENT_ID", cfg.client_id)
    cfg.tenant = os.environ.get("MEETING_BLACKOUT_TENANT", cfg.tenant)
    return cfg
