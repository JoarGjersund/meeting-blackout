"""Self-update from GitHub releases.

Finds the latest release, downloads its .deb, verifies it against the
release's SHA256SUMS and installs it with `pkexec apt-get` (graphical
password prompt via polkit).
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import requests

from . import __version__

REPO = "JoarGjersund/meeting-blackout"
LATEST_API = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases/latest"
DEB_PREFIX = Path("/usr/lib/python3/dist-packages")
HEADERS = {"Accept": "application/vnd.github+json", "User-Agent": "meeting-blackout"}


class UpdateError(RuntimeError):
    pass


@dataclass(frozen=True)
class Release:
    version: str
    page_url: str
    deb_name: str
    deb_url: str
    sums_url: str


def parse_version(text: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", text.lstrip("vV").split("-")[0].split("+")[0])
    return tuple(int(n) for n in nums[:3]) or (0,)


def is_newer(release: Release, current: str = __version__) -> bool:
    return parse_version(release.version) > parse_version(current)


def installed_from_deb() -> bool:
    try:
        Path(__file__).resolve().relative_to(DEB_PREFIX)
    except ValueError:
        return False
    return shutil.which("dpkg") is not None


def latest_release() -> Release:
    try:
        resp = requests.get(LATEST_API, headers=HEADERS, timeout=20)
        resp.raise_for_status()
        data = resp.json()
    except (requests.RequestException, ValueError) as e:
        raise UpdateError(f"Could not check for updates: {e}") from e
    assets = {a["name"]: a["browser_download_url"] for a in data.get("assets", [])}
    debs = [n for n in assets if n.endswith("_all.deb")]
    if not debs or "SHA256SUMS" not in assets:
        raise UpdateError(f"Release {data.get('tag_name')} has no .deb or SHA256SUMS")
    return Release(
        version=str(data["tag_name"]).lstrip("v"),
        page_url=data.get("html_url", RELEASES_PAGE),
        deb_name=debs[0],
        deb_url=assets[debs[0]],
        sums_url=assets["SHA256SUMS"],
    )


def download_deb(release: Release) -> Path:
    """Download the .deb into a fresh world-readable temp dir and verify its checksum."""
    try:
        sums = requests.get(release.sums_url, headers=HEADERS, timeout=30)
        sums.raise_for_status()
        expected = next(
            (line.split()[0] for line in sums.text.splitlines()
             if line.split() and line.split()[-1].lstrip("*") == release.deb_name),
            None,
        )
        if not expected:
            raise UpdateError(f"{release.deb_name} is not listed in SHA256SUMS")
        deb = requests.get(release.deb_url, headers=HEADERS, timeout=120)
        deb.raise_for_status()
    except requests.RequestException as e:
        raise UpdateError(f"Download failed: {e}") from e
    actual = hashlib.sha256(deb.content).hexdigest()
    if actual != expected:
        raise UpdateError(f"Checksum mismatch for {release.deb_name}; not installing")
    # apt reads local .debs as the unprivileged _apt user, so the file must be readable.
    workdir = Path(tempfile.mkdtemp(prefix="meeting-blackout-update-"))
    workdir.chmod(0o755)
    path = workdir / release.deb_name
    path.write_bytes(deb.content)
    path.chmod(0o644)
    return path


def install_deb(path: Path) -> None:
    """Install with apt as root. Blocks until the user answers the password prompt."""
    cmd = [
        "apt-get", "install", "-y",
        "-o", "Dpkg::Options::=--force-confdef",
        "-o", "Dpkg::Options::=--force-confold",
        str(path),
    ]
    if os.geteuid() != 0:
        if not shutil.which("pkexec"):
            raise UpdateError("pkexec not found; install manually: sudo apt install " + str(path))
        cmd = ["pkexec", *cmd]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
    finally:
        shutil.rmtree(path.parent, ignore_errors=True)
    if proc.returncode in (126, 127) and cmd[0] == "pkexec":
        raise UpdateError("Update cancelled (authentication was not given).")
    if proc.returncode != 0:
        tail = "\n".join((proc.stderr or proc.stdout).strip().splitlines()[-5:])
        raise UpdateError(f"apt-get failed (exit {proc.returncode}):\n{tail}")


def update(release: Release | None = None) -> Release:
    """Check, download, verify and install. Returns the installed release."""
    if not installed_from_deb():
        raise UpdateError(
            "This copy wasn't installed from the .deb, so it can't update itself. "
            f"Get the new version from {RELEASES_PAGE}"
        )
    release = release or latest_release()
    install_deb(download_deb(release))
    return release
