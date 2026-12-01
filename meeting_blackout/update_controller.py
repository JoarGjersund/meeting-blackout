"""Background update checks and in-app installation for the tray app."""

from __future__ import annotations

import logging
import os
import shutil
import sys
import threading

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from . import __version__, updater

log = logging.getLogger(__name__)

CHECK_INTERVAL_MS = 6 * 60 * 60 * 1000  # every 6 hours
FIRST_CHECK_MS = 60 * 1000  # a minute after login, once the network is up


class UpdateController(QObject):
    available = pyqtSignal(str)  # version
    installing = pyqtSignal()
    failed = pyqtSignal(str)
    notify = pyqtSignal(str, str)  # title, message

    _checked = pyqtSignal(object, bool)  # Release | None, manual
    _check_failed = pyqtSignal(str, bool)  # message, manual
    _installed = pyqtSignal(object)  # Release

    def __init__(self, scheduler, lock):
        super().__init__()
        self._scheduler = scheduler
        self._lock = lock
        self._release: updater.Release | None = None
        self._announced: str | None = None
        self._busy = False

        self._checked.connect(self._on_checked)
        self._check_failed.connect(self._on_check_failed)
        self._installed.connect(self._on_installed)
        self.failed.connect(lambda msg: self.notify.emit("Meeting Blackout: update failed", msg))

        self._timer = QTimer(self)
        self._timer.timeout.connect(lambda: self.check(manual=False))
        self._restart_timer = QTimer(self)
        self._restart_timer.setInterval(30_000)
        self._restart_timer.timeout.connect(self._restart_when_idle)

    def start(self) -> None:
        QTimer.singleShot(FIRST_CHECK_MS, lambda: self.check(manual=False))
        self._timer.start(CHECK_INTERVAL_MS)

    # ---- checking --------------------------------------------------------

    def check(self, manual: bool = False) -> None:
        if self._busy:
            return
        self._busy = True
        threading.Thread(target=self._check_worker, args=(manual,), daemon=True).start()

    def _check_worker(self, manual: bool) -> None:
        try:
            release = updater.latest_release()
        except updater.UpdateError as e:
            self._check_failed.emit(str(e), manual)
        else:
            self._checked.emit(release if updater.is_newer(release) else None, manual)

    def _on_checked(self, release, manual: bool) -> None:
        self._busy = False
        if release is None:
            log.info("No update available (installed %s)", __version__)
            if manual:
                self.notify.emit("Meeting Blackout", f"You have the latest version ({__version__}).")
            return
        self._release = release
        log.info("Update available: %s -> %s", __version__, release.version)
        self.available.emit(release.version)
        if manual or self._announced != release.version:
            self._announced = release.version
            if updater.installed_from_deb():
                msg = f"Version {release.version} is available. Right-click the tray icon → Install update."
            else:
                msg = f"Version {release.version} is available: {release.page_url}"
            self.notify.emit("Meeting Blackout: update available", msg)

    def _on_check_failed(self, message: str, manual: bool) -> None:
        self._busy = False
        log.warning("%s", message)
        if manual:
            self.notify.emit("Meeting Blackout", message)

    # ---- installing ------------------------------------------------------

    def install(self) -> None:
        if self._busy or self._release is None:
            return
        if not updater.installed_from_deb():
            self.failed.emit(
                f"This copy wasn't installed from the .deb. Get {self._release.version} from {self._release.page_url}"
            )
            return
        self._busy = True
        self.installing.emit()
        self.notify.emit("Meeting Blackout", f"Downloading {self._release.version}… you'll be asked for your password.")
        threading.Thread(target=self._install_worker, args=(self._release,), daemon=True).start()

    def _install_worker(self, release) -> None:
        try:
            updater.update(release)
        except updater.UpdateError as e:
            self._busy = False
            self.failed.emit(str(e))
        else:
            self._installed.emit(release)

    def _on_installed(self, release) -> None:
        log.info("Installed %s; restarting", release.version)
        self.notify.emit("Meeting Blackout", f"Updated to {release.version}. Restarting…")
        QTimer.singleShot(3000, self._restart_when_idle)

    def _restart_when_idle(self) -> None:
        overlay = self._scheduler.overlay
        if overlay is not None and overlay.is_open:
            self._restart_timer.start()  # don't yank a reminder off the screen
            return
        self._restart_timer.stop()
        exe = sys.argv[0] if os.path.isabs(sys.argv[0]) else shutil.which("meeting-blackout")
        if not exe:
            log.error("Can't find meeting-blackout to restart; please restart it manually")
            return
        log.info("Re-executing %s", exe)
        logging.shutdown()
        self._lock.unlock()
        os.execv(exe, [exe, *sys.argv[1:]])
