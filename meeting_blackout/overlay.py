"""Full-screen black overlay shown on every monitor."""

from __future__ import annotations

from datetime import datetime, timezone

from PyQt6.QtCore import QObject, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QGuiApplication, QKeySequence, QShortcut
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .feed import Meeting

BUTTON_STYLE = """
QPushButton {
    color: white; background: #2a2a2a; border: 2px solid #777;
    border-radius: 12px; padding: 18px 48px; font-size: 26px;
}
QPushButton:hover { background: #3a3a3a; border-color: #aaa; }
QPushButton:focus { border-color: #fff; }
QPushButton#join { background: #1f4fbf; border-color: #4f7fff; }
QPushButton#join:hover { background: #2a5fdf; }
"""


def _fmt_delta(seconds: int) -> str:
    seconds = abs(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


class _ScreenWindow(QWidget):
    def __init__(self, screen, primary: bool, overlay: "Overlay"):
        super().__init__(None)
        self.meeting = overlay.meeting
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.BypassWindowManagerHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("Meeting reminder")
        self.setStyleSheet("background-color: black;")
        self.setCursor(Qt.CursorShape.ArrowCursor)

        sc = QShortcut(QKeySequence("Esc"), self)
        sc.setContext(Qt.ShortcutContext.WindowShortcut)
        sc.activated.connect(overlay.dismiss)

        self.winId()  # create native window so we can pin it to a screen
        self.windowHandle().setScreen(screen)
        self.setGeometry(screen.geometry())

        if not primary:
            return

        m = overlay.meeting
        local_start = m.start.astimezone()
        local_end = m.end.astimezone()

        title = QLabel(m.subject)
        title.setWordWrap(True)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet("color: white; font-size: 56px; font-weight: bold;")

        when = QLabel(f"{local_start:%H:%M} – {local_end:%H:%M}")
        when.setAlignment(Qt.AlignmentFlag.AlignCenter)
        when.setStyleSheet("color: #ccc; font-size: 32px;")

        self.countdown = QLabel()
        self.countdown.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.countdown.setStyleSheet("color: #ffcc44; font-size: 40px;")

        layout = QVBoxLayout(self)
        layout.addStretch(2)
        header = QLabel("MEETING REMINDER")
        header.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header.setStyleSheet("color: #888; font-size: 22px; letter-spacing: 6px;")
        layout.addWidget(header)
        layout.addSpacing(20)
        layout.addWidget(title)
        layout.addSpacing(10)
        layout.addWidget(when)
        if m.location:
            loc = QLabel(m.location)
            loc.setWordWrap(True)
            loc.setAlignment(Qt.AlignmentFlag.AlignCenter)
            loc.setStyleSheet("color: #aaa; font-size: 26px;")
            layout.addWidget(loc)
        if overlay.also:
            others = QLabel("Also now: " + " · ".join(o.subject for o in overlay.also))
            others.setWordWrap(True)
            others.setAlignment(Qt.AlignmentFlag.AlignCenter)
            others.setStyleSheet("color: #aaa; font-size: 24px; font-style: italic;")
            layout.addWidget(others)
        layout.addSpacing(20)
        layout.addWidget(self.countdown)
        layout.addSpacing(50)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        if m.join_url:
            join = QPushButton("Join meeting")
            join.setObjectName("join")
            join.setStyleSheet(BUTTON_STYLE)
            join.setCursor(Qt.CursorShape.PointingHandCursor)
            join.clicked.connect(overlay.join)
            buttons.addWidget(join)
            buttons.addSpacing(30)
        discard = QPushButton("Discard  (Esc)")
        discard.setStyleSheet(BUTTON_STYLE)
        discard.setCursor(Qt.CursorShape.PointingHandCursor)
        discard.clicked.connect(overlay.dismiss)
        buttons.addWidget(discard)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        layout.addStretch(3)

        self.update_countdown()

    def update_countdown(self) -> None:
        if not hasattr(self, "countdown"):
            return
        m = self.meeting
        delta = int((m.start - datetime.now(timezone.utc)).total_seconds())
        if delta > 0:
            self.countdown.setText(f"Starts in {_fmt_delta(delta)}")
        elif delta == 0:
            self.countdown.setText("Starting now")
        else:
            self.countdown.setText(f"Started {_fmt_delta(delta)} ago")


class Overlay(QObject):
    """Owns one black window per screen. Emits `closed(dismissed_by_user)`."""

    closed = pyqtSignal(bool)

    def __init__(self, meeting: Meeting, also: list[Meeting] | tuple = ()):
        super().__init__()
        self.meeting = meeting
        self.also = list(also)  # other meetings starting at the same time
        self._windows: list[_ScreenWindow] = []
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)
        self._open = False

    @property
    def is_open(self) -> bool:
        return self._open

    def show(self) -> None:
        if self._open:
            return
        self._open = True
        primary = QGuiApplication.primaryScreen()
        screens = QGuiApplication.screens() or [primary]
        primary_win = None
        for screen in screens:
            is_primary = screen is primary
            w = _ScreenWindow(screen, is_primary, self)
            if is_primary:
                primary_win = w
            self._windows.append(w)
        for w in self._windows:
            w.showFullScreen()
            w.raise_()
        target = primary_win or self._windows[0]
        target.activateWindow()
        target.setFocus(Qt.FocusReason.ActiveWindowFocusReason)
        # BypassWindowManagerHint windows don't get focus from the WM, so grab
        # the keyboard to make sure Esc always reaches us.
        target.grabKeyboard()
        self._timer.start()

    def _tick(self) -> None:
        if datetime.now(timezone.utc) >= self.meeting.end:
            self.close(dismissed=False)
            return
        for w in self._windows:
            w.update_countdown()
            w.raise_()

    def dismiss(self) -> None:
        self.close(dismissed=True)

    def join(self) -> None:
        QDesktopServices.openUrl(QUrl(self.meeting.join_url))
        self.close(dismissed=True)

    def close(self, dismissed: bool) -> None:
        if not self._open:
            return
        self._open = False
        self._timer.stop()
        for w in self._windows:
            w.releaseKeyboard()
            w.close()
        self._windows.clear()
        self.closed.emit(dismissed)
