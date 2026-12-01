import hashlib
import subprocess
from pathlib import Path

import pytest

from meeting_blackout import updater

DEB = b"!<arch>\nfake deb contents"
DEB_NAME = "meeting-blackout_9.9.9_all.deb"


class FakeResponse:
    def __init__(self, *, json=None, text="", content=b"", status=200):
        self._json, self.text, self.content, self.status_code = json, text, content, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise updater.requests.HTTPError(f"HTTP {self.status_code}")

    def json(self):
        return self._json


RELEASE_JSON = {
    "tag_name": "v9.9.9",
    "html_url": "https://github.com/x/y/releases/tag/v9.9.9",
    "assets": [
        {"name": DEB_NAME, "browser_download_url": "https://dl/deb"},
        {"name": "meeting_blackout-9.9.9-py3-none-any.whl", "browser_download_url": "https://dl/whl"},
        {"name": "SHA256SUMS", "browser_download_url": "https://dl/sums"},
    ],
}


def fake_get(sums_hash):
    def get(url, **kw):
        if url == updater.LATEST_API:
            return FakeResponse(json=RELEASE_JSON)
        if url == "https://dl/sums":
            return FakeResponse(text=f"{sums_hash}  {DEB_NAME}\nabc  other.whl\n")
        if url == "https://dl/deb":
            return FakeResponse(content=DEB)
        raise AssertionError(url)
    return get


@pytest.mark.parametrize("a,b,newer", [
    ("0.1.1", "0.1.0", True), ("v0.2.0", "0.1.9", True), ("0.10.0", "0.9.0", True),
    ("0.1.0", "0.1.0", False), ("0.1.0", "0.1.1", False),
])
def test_version_compare(a, b, newer):
    rel = updater.Release(a, "", "", "", "")
    assert updater.is_newer(rel, current=b) is newer


def test_latest_release_picks_deb_and_sums(monkeypatch):
    monkeypatch.setattr(updater.requests, "get", fake_get("x"))
    rel = updater.latest_release()
    assert (rel.version, rel.deb_name, rel.deb_url, rel.sums_url) == ("9.9.9", DEB_NAME, "https://dl/deb", "https://dl/sums")


def test_download_verifies_checksum(monkeypatch):
    monkeypatch.setattr(updater.requests, "get", fake_get(hashlib.sha256(DEB).hexdigest()))
    path = updater.download_deb(updater.latest_release())
    try:
        assert path.read_bytes() == DEB
        assert path.stat().st_mode & 0o777 == 0o644
    finally:
        path.unlink()
        path.parent.rmdir()


def test_download_rejects_bad_checksum(monkeypatch):
    monkeypatch.setattr(updater.requests, "get", fake_get("0" * 64))
    with pytest.raises(updater.UpdateError, match="Checksum mismatch"):
        updater.download_deb(updater.latest_release())


def test_install_uses_pkexec_apt_without_prompts(monkeypatch, tmp_path):
    deb = tmp_path / "pkg" / DEB_NAME
    deb.parent.mkdir()
    deb.write_bytes(DEB)
    calls = []
    monkeypatch.setattr(updater.os, "geteuid", lambda: 1000)
    monkeypatch.setattr(updater.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(
        updater.subprocess, "run",
        lambda cmd, **kw: calls.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", ""),
    )
    updater.install_deb(deb)
    assert calls == [[
        "pkexec", "apt-get", "install", "-y",
        "-o", "Dpkg::Options::=--force-confdef", "-o", "Dpkg::Options::=--force-confold",
        str(deb),
    ]]
    assert not deb.parent.exists()  # temp dir cleaned up


def test_install_cancelled_password_prompt(monkeypatch, tmp_path):
    deb = tmp_path / "pkg" / DEB_NAME
    deb.parent.mkdir()
    deb.write_bytes(DEB)
    monkeypatch.setattr(updater.os, "geteuid", lambda: 1000)
    monkeypatch.setattr(updater.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(updater.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 126, "", ""))
    with pytest.raises(updater.UpdateError, match="cancelled"):
        updater.install_deb(deb)


def test_source_install_refuses_self_update():
    # The test suite runs from a checkout / venv, not /usr/lib/python3/dist-packages.
    if Path(updater.__file__).resolve().is_relative_to(updater.DEB_PREFIX):
        pytest.skip("running against the installed .deb")
    assert not updater.installed_from_deb()
    with pytest.raises(updater.UpdateError, match="wasn't installed from the .deb"):
        updater.update(updater.Release("9.9.9", "", "", "", ""))
