"""Break reminder: a full-screen blackout with a random picture of a cute baby animal and a quote.

Both come from public web services at the moment the reminder is due; nothing
is bundled. Whatever fails to load is simply left out.
"""

from __future__ import annotations

import logging
import random
import re
import threading
import time

import requests
from PyQt6.QtCore import QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QGuiApplication, QKeySequence, QPixmap, QShortcut
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .overlay import BUTTON_STYLE

log = logging.getLogger(__name__)

PICTURE_API = "https://api.openverse.org/v1/images/"
PICTURE_BUDGET = 20  # seconds to keep trying other searches

# Openverse is a search engine, not a curated collection, so results are only
# used when their own tags/title say both "cute" and "baby animal", and nothing
# on the blocklist (sad or gross subjects, toys, drawings, people).
QUERIES = [
    "kitten", "puppy", "duckling", "lamb", "bunny", "piglet", "fawn", "foal", "gosling", "chick",
    "hoglet", "fox cub", "lion cub", "bear cub", "seal pup", "baby goat", "baby otter", "baby animal",
]
CUTE_WORDS = {"cute", "adorable", "cuteness", "cutie", "sweet", "fluffy"}
BABY_WORDS = {
    "kitten", "kittens", "kitty", "puppy", "puppies", "pup", "pups", "duckling", "ducklings", "lamb", "lambs",
    "bunny", "bunnies", "piglet", "piglets", "fawn", "fawns", "foal", "foals", "gosling", "goslings",
    "chick", "chicks", "cygnet", "cygnets", "hoglet", "hoglets", "cub", "cubs", "joey", "calf", "calves",
    "babyanimal", "babyanimals", "babygoat", "babybunny", "babyrabbit", "babyseal", "sealpup", "babyotter",
    "babyhedgehog", "babyelephant", "babyduck", "babybird", "babydeer", "babyfox", "babysheep", "juvenile",
}
BLOCKED_WORDS = {
    "dead", "death", "died", "dying", "rip", "roadkill", "injured", "injury", "hurt", "wound", "wounded", "blood",
    "kill", "killed", "prey", "predator", "hunt", "hunting", "hunter", "taxidermy", "stuffed", "meat", "slaughter",
    "butcher", "market", "sick", "ill", "vet", "surgery", "rescue", "rescued", "abandoned", "stray", "attack",
    "fight", "bite", "cage", "caged", "sad", "scary", "creepy", "spider", "insect", "bug", "snake", "rat",
    "toy", "toys", "plush", "plushie", "crochet", "knitting", "amigurumi", "doll", "drawing", "illustration",
    "art", "painting", "cartoon", "ai", "aiart", "generated", "midjourney", "costume", "cake", "food", "tattoo",
    "sculpture", "statue", "figurine", "bus", "buses", "car", "sign", "logo", "people", "person", "portrait",
    "child", "children", "kid", "kids", "girl", "boy", "woman", "man", "selfie", "human",
}
QUOTE_API = "https://zenquotes.io/api/random"
HEADERS = {"User-Agent": "meeting-blackout"}
TIMEOUT = 8  # seconds per request: a late reminder is worse than a plain one
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_QUOTE_CHARS = 300
QUOTE_ATTEMPTS = 3
QUOTE_TIMEOUT = 4  # it normally answers in about a second
AUTO_CLOSE_MINUTES = 5  # the blackout lifts by itself after this long
MAX_IMAGE_SIZE = (1000, 640)


def _words(item: dict) -> set[str]:
    tags = {str(t.get("name", "")).lower().strip() for t in item.get("tags") or [] if isinstance(t, dict)}
    return tags | set(re.findall(r"[a-z]+", str(item.get("title") or "").lower()))


def is_cute_baby_animal(item: dict) -> bool:
    """Strict on purpose: the photographer must have labelled it both cute and a baby animal."""
    words = _words(item)
    return bool(words & CUTE_WORDS) and bool(words & BABY_WORDS) and not (words & BLOCKED_WORDS)


def _download(url: str) -> bytes | None:
    if not str(url).startswith("https://"):
        return None
    with requests.get(url, headers=HEADERS, timeout=TIMEOUT, stream=True) as img:
        img.raise_for_status()
        data = img.raw.read(MAX_IMAGE_BYTES + 1, decode_content=True)
    return data if 0 < len(data) <= MAX_IMAGE_BYTES else None


def _credit(item: dict) -> str:
    parts = []
    if item.get("creator"):
        parts.append(f"Photo: {str(item['creator'])[:60]}")
    if item.get("license"):
        parts.append(f"CC {item['license']} {item.get('license_version') or ''}".strip().upper())
    return " · ".join(parts + ["via Openverse"])


def fetch_picture() -> tuple[bytes, str] | None:
    """(image bytes, credit line) of a random cute baby animal, or None."""
    deadline = time.monotonic() + PICTURE_BUDGET
    for query in random.sample(QUERIES, 3):
        if time.monotonic() > deadline:
            break
        try:
            resp = requests.get(
                PICTURE_API, headers=HEADERS, timeout=TIMEOUT,
                params={"q": f"cute {query}", "category": "photograph", "page_size": 20,
                        "page": random.randint(1, 2)},
            )
            resp.raise_for_status()
            items = [it for it in resp.json()["results"] if isinstance(it, dict) and is_cute_baby_animal(it)]
            random.shuffle(items)
            for item in items[:2]:
                for url in (item.get("url"), item.get("thumbnail")):  # the original may be gone
                    try:
                        data = _download(url)
                    except requests.RequestException:
                        data = None
                    if data:
                        return data, _credit(item)
        except Exception as e:  # anything at all: just no picture
            log.info("No picture for %r: %s: %s", query, type(e).__name__, e)
    return None


def fetch_quote() -> tuple[str, str] | None:
    """(quote, author), or None."""
    for attempt in range(QUOTE_ATTEMPTS):
        try:
            resp = requests.get(QUOTE_API, headers=HEADERS, timeout=QUOTE_TIMEOUT)
            resp.raise_for_status()
            item = resp.json()[0]
            quote, author = str(item["q"]).strip(), str(item.get("a") or "").strip()
            # When rate-limited the service answers with a notice "by" itself.
            if not quote or len(quote) > MAX_QUOTE_CHARS or author.lower() == "zenquotes.io":
                return None
            return quote, author
        except (requests.Timeout, requests.ConnectionError) as e:
            # The service regularly hangs on a request and answers the next one at once.
            log.info("No quote (attempt %d): %s: %s", attempt + 1, type(e).__name__, e)
        except Exception as e:
            log.info("No quote: %s: %s", type(e).__name__, e)
            return None
    return None


class _BreakWindow(QWidget):
    """One black window per screen; the content is on the primary one."""

    def __init__(self, screen, primary: bool, reminder: "BreakReminder",
                 title: str, message: str, pixmap: QPixmap | None, credit: str,
                 quote: tuple[str, str] | None, heading: str, button: str):
        super().__init__(None)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.BypassWindowManagerHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(heading.capitalize())
        self.setStyleSheet("background-color: black;")
        self.setCursor(Qt.CursorShape.ArrowCursor)

        sc = QShortcut(QKeySequence("Esc"), self)
        sc.setContext(Qt.ShortcutContext.WindowShortcut)
        sc.activated.connect(reminder.close)

        self.winId()  # create native window so we can pin it to a screen
        self.windowHandle().setScreen(screen)
        geo = screen.geometry()
        self.setGeometry(geo)

        if not primary:
            return

        layout = QVBoxLayout(self)
        layout.addStretch(2)

        def label(text: str, style: str) -> QLabel:
            lb = QLabel(text)
            lb.setTextFormat(Qt.TextFormat.PlainText)  # text from the web is never markup
            lb.setWordWrap(True)
            lb.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lb.setStyleSheet(style)
            layout.addWidget(lb)
            return lb

        label(heading.upper(), "color: #888; font-size: 22px; letter-spacing: 6px;")
        layout.addSpacing(20)
        label(title, "color: white; font-size: 56px; font-weight: bold;")
        layout.addSpacing(10)
        label(message, "color: #ccc; font-size: 28px;")
        if pixmap is not None:
            box_w = min(MAX_IMAGE_SIZE[0], int(geo.width() * 0.6))
            box_h = min(MAX_IMAGE_SIZE[1], int(geo.height() * 0.42))
            pic = QLabel()
            pic.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pic.setPixmap(pixmap.scaled(
                box_w, box_h, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            ))
            layout.addSpacing(30)
            layout.addWidget(pic)
            if credit:
                label(credit, "color: #555; font-size: 13px;")
        if quote is not None:
            text, author = quote
            layout.addSpacing(30)
            label(f"“{text}”", "color: #ffcc44; font-size: 32px; font-style: italic; padding: 0 12%;")
            if author:
                label(f"— {author}", "color: #999; font-size: 24px;")
        layout.addSpacing(40)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        done = QPushButton(f"{button}  (Esc)")
        done.setStyleSheet(BUTTON_STYLE)
        done.setCursor(Qt.CursorShape.PointingHandCursor)
        done.clicked.connect(reminder.close)
        buttons.addWidget(done)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        layout.addStretch(3)


class BreakReminder(QObject):
    """Loads the picture and quote off the GUI thread, then blacks out every screen."""

    _loaded = pyqtSignal(str, str, object, object, str, str)

    def __init__(self, is_blocked=None):
        super().__init__()
        self.windows: list[_BreakWindow] = []
        self._is_blocked = is_blocked  # callable: True while a meeting blackout is up
        self._auto_close = QTimer(self)
        self._auto_close.setSingleShot(True)
        self._auto_close.setInterval(AUTO_CLOSE_MINUTES * 60_000)
        self._auto_close.timeout.connect(self.close)
        self._loaded.connect(self._on_loaded)

    @property
    def is_open(self) -> bool:
        return bool(self.windows)

    def show(self, title: str, message: str, heading: str = "Break reminder",
             button: str = "Back to work") -> None:
        threading.Thread(target=self._worker, args=(title, message, heading, button), daemon=True).start()

    def _worker(self, title: str, message: str, heading: str, button: str) -> None:
        self._loaded.emit(title, message, fetch_picture(), fetch_quote(), heading, button)

    def _on_loaded(self, title: str, message: str, picture: tuple[bytes, str] | None, quote,
                   heading: str, button: str) -> None:
        if self._is_blocked is not None and self._is_blocked():
            log.info("Skipping %s: a meeting reminder is on screen", heading.lower())
            return
        pixmap, credit = None, ""
        if picture:
            pixmap = QPixmap()
            if pixmap.loadFromData(picture[0]):
                credit = picture[1]
            else:
                pixmap = None
        self.close()
        primary = QGuiApplication.primaryScreen()
        target = None
        for screen in QGuiApplication.screens() or [primary]:
            w = _BreakWindow(screen, screen is primary, self, title, message, pixmap, credit, quote,
                             heading, button)
            if screen is primary:
                target = w
            self.windows.append(w)
        for w in self.windows:
            w.showFullScreen()
            w.raise_()
        target = target or self.windows[0]
        target.activateWindow()
        target.setFocus(Qt.FocusReason.ActiveWindowFocusReason)
        # BypassWindowManagerHint windows don't get focus from the WM, so grab
        # the keyboard to make sure Esc always reaches us.
        target.grabKeyboard()
        self._auto_close.start()

    def close(self) -> None:
        self._auto_close.stop()
        windows, self.windows = self.windows, []
        for w in windows:
            w.releaseKeyboard()
            w.close()
