"""Per-user "start at login" switch using XDG autostart.

The .deb installs a system-wide entry in /etc/xdg/autostart. A user turns it
off by placing an entry with the same name and `Hidden=true` in
~/.config/autostart (XDG Autostart spec); turning it back on removes that
override. Without a system entry (source installs), "on" writes a real
per-user entry instead.
"""

from __future__ import annotations

import configparser
import os
import shutil
import sys
from pathlib import Path

FILENAME = "meeting-blackout.desktop"


def user_file() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "autostart" / FILENAME


def system_files() -> list[Path]:
    dirs = os.environ.get("XDG_CONFIG_DIRS") or "/etc/xdg"
    return [Path(d) / "autostart" / FILENAME for d in dirs.split(":") if d]


def _system_file() -> Path | None:
    return next((p for p in system_files() if p.exists()), None)


def _entry_enabled(path: Path) -> bool:
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    parser.optionxform = str  # keys are case-sensitive
    try:
        parser.read(path)
        entry = parser["Desktop Entry"]
    except (configparser.Error, KeyError):
        return False
    if entry.get("Hidden", "false").strip().lower() == "true":
        return False
    if entry.get("X-GNOME-Autostart-enabled", "true").strip().lower() == "false":
        return False
    return True


def is_enabled() -> bool:
    user = user_file()
    if user.exists():
        return _entry_enabled(user)  # the user's entry overrides the system one
    system = _system_file()
    return system is not None and _entry_enabled(system)


def _executable() -> str:
    if os.path.isabs(sys.argv[0]) and os.path.basename(sys.argv[0]) == "meeting-blackout":
        return sys.argv[0]
    return shutil.which("meeting-blackout") or "meeting-blackout"


def set_enabled(enabled: bool) -> None:
    user = user_file()
    system = _system_file()
    if enabled and system is not None and _entry_enabled(system):
        user.unlink(missing_ok=True)  # drop the override; the system entry applies
        return
    user.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "[Desktop Entry]",
        "Type=Application",
        "Name=Meeting Blackout",
        "Comment=Black out all screens 1 minute before calendar meetings",
        f"Exec={_executable()}",
        "Icon=appointment-soon",
        "Terminal=false",
        "X-KDE-autostart-after=panel",
    ]
    if enabled:
        lines.append("X-GNOME-Autostart-enabled=true")
    else:
        lines += ["Hidden=true", "X-GNOME-Autostart-enabled=false"]
    user.write_text("\n".join(lines) + "\n")
