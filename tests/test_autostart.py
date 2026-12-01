import pytest

from meeting_blackout import autostart

SYSTEM_ENTRY = "[Desktop Entry]\nType=Application\nName=Meeting Blackout\nExec=/usr/bin/meeting-blackout\n"


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    home_cfg, sys_cfg = tmp_path / "home", tmp_path / "etc"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home_cfg))
    monkeypatch.setenv("XDG_CONFIG_DIRS", str(sys_cfg))
    return home_cfg / "autostart" / autostart.FILENAME, sys_cfg / "autostart" / autostart.FILENAME


def test_deb_install_toggle(dirs):
    user, system = dirs
    system.parent.mkdir(parents=True)
    system.write_text(SYSTEM_ENTRY)
    assert autostart.is_enabled()  # on by default from the package

    autostart.set_enabled(False)
    assert not autostart.is_enabled()
    assert "Hidden=true" in user.read_text()
    assert system.read_text() == SYSTEM_ENTRY  # system file untouched

    autostart.set_enabled(True)
    assert autostart.is_enabled()
    assert not user.exists()  # override removed, package entry applies again


def test_source_install_toggle(dirs):
    user, _system = dirs
    assert not autostart.is_enabled()
    autostart.set_enabled(True)
    assert autostart.is_enabled()
    assert "Exec=" in user.read_text() and "Hidden" not in user.read_text()
    autostart.set_enabled(False)
    assert not autostart.is_enabled()


def test_gnome_disabled_key_respected(dirs):
    user, _system = dirs
    user.parent.mkdir(parents=True)
    user.write_text(SYSTEM_ENTRY + "X-GNOME-Autostart-enabled=false\n")
    assert not autostart.is_enabled()
