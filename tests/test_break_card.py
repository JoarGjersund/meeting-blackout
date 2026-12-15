import pytest
import requests
from PyQt6.QtCore import QBuffer, QEventLoop, QTimer
from PyQt6.QtGui import QColor, QPixmap
from PyQt6.QtWidgets import QLabel, QPushButton

from meeting_blackout import break_card
from meeting_blackout.break_card import BreakReminder


class Resp:
    def __init__(self, payload):
        self.payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self.payload


def png_bytes():
    pm = QPixmap(40, 30)
    pm.fill(QColor("orange"))
    buf = QBuffer()
    buf.open(QBuffer.OpenModeFlag.WriteOnly)
    pm.save(buf, "PNG")
    return bytes(buf.data())


def run(reminder, monkeypatch, cat, quote, *show_args):
    monkeypatch.setattr(break_card, "fetch_picture", lambda: cat and (cat, "Photo: X"))
    monkeypatch.setattr(break_card, "fetch_quote", lambda: quote)
    reminder.show(*(show_args or ("Take a break", "msg")))
    loop = QEventLoop()
    QTimer.singleShot(300, loop.quit)
    loop.exec()


def texts(reminder):
    return [lb.text() for w in reminder.windows for lb in w.findChildren(QLabel) if lb.text()]


def has_picture(reminder):
    return any(lb.pixmap() and not lb.pixmap().isNull() for w in reminder.windows for lb in w.findChildren(QLabel))


def test_fetchers_return_none_on_any_failure(monkeypatch):
    def boom(*a, **kw):
        raise requests.ConnectionError("offline")

    monkeypatch.setattr(break_card.requests, "get", boom)
    assert break_card.fetch_picture() is None
    assert break_card.fetch_quote() is None


@pytest.mark.parametrize("payload, expected", [
    ([{"q": " Keep going. ", "a": "Someone"}], ("Keep going.", "Someone")),
    ([{"q": "Too many requests. Obtain an auth key for unlimited access.", "a": "zenquotes.io"}], None),
    ([{"q": "", "a": "Nobody"}], None),
    ({"error": "nope"}, None),
])
def test_fetch_quote(monkeypatch, payload, expected):
    monkeypatch.setattr(break_card.requests, "get", lambda *a, **kw: Resp(payload))
    assert break_card.fetch_quote() == expected


def test_fetch_quote_retries_after_a_timeout(monkeypatch):
    calls = []

    def get(*a, **kw):
        calls.append(1)
        if len(calls) == 1:
            raise requests.ReadTimeout("slow")
        return Resp([{"q": "Second time lucky.", "a": "A"}])

    monkeypatch.setattr(break_card.requests, "get", get)
    assert break_card.fetch_quote() == ("Second time lucky.", "A")
    assert len(calls) == 2


def item(title, *tags, **kw):
    return {"title": title, "tags": [{"name": n} for n in tags], **kw}


@pytest.mark.parametrize("it, ok", [
    (item("Cute Kittens", "cat"), True),
    (item("IMG_1234", "duckling", "adorable", "pond"), True),
    (item("Sam", "dog", "cute"), False),  # not a baby animal
    (item("Lamb in a field", "lamb", "farm"), False),  # nobody called it cute
    (item("Cute kitten attacked by a bug", "kitten"), False),
    (item("Cute bunny I crocheted", "bunny", "amigurumi"), False),
    (item("Cute fox cub", "aiart"), False),
    (item("So cute", "baby", "child", "puppy"), False),
    (item(None), False),
])
def test_only_cute_baby_animals_pass(it, ok):
    assert break_card.is_cute_baby_animal(it) is ok


def test_fetch_picture_skips_unsuitable_and_refuses_non_https(monkeypatch):
    results = [
        item("Sad stray kitten", "kitten", "cute", url="https://example.com/sad.jpg"),
        item("Cute puppy", "puppy", url="file:///etc/passwd", thumbnail="http://example.com/t.jpg"),
    ]
    asked = []

    def get(url, **kw):
        asked.append(url)
        return Resp({"results": results})

    monkeypatch.setattr(break_card.requests, "get", get)
    assert break_card.fetch_picture() is None
    assert set(asked) == {break_card.PICTURE_API}  # nothing was downloaded


def test_fetch_picture_returns_image_and_credit(monkeypatch):
    class Img:
        raw = type("Raw", (), {"read": staticmethod(lambda n, decode_content: b"JPEGDATA")})

        def raise_for_status(self):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            pass

    good = item("Cute puppy", "puppy", url="https://example.com/p.jpg", creator="Ann", license="by", license_version="2.0")
    monkeypatch.setattr(break_card.requests, "get",
                        lambda url, **kw: Resp({"results": [good]}) if url == break_card.PICTURE_API else Img())
    assert break_card.fetch_picture() == (b"JPEGDATA", "Photo: Ann · CC BY 2.0 · via Openverse")


def test_screen_shows_picture_and_quote(qapp, monkeypatch):
    r = BreakReminder()
    run(r, monkeypatch, png_bytes(), ("Keep <b>going</b>.", "Someone"))
    assert r.is_open and has_picture(r)
    assert texts(r) == ["BREAK REMINDER", "Take a break", "msg", "Photo: X", "“Keep <b>going</b>.”", "— Someone"]
    r.close()
    assert not r.is_open


def test_screen_leaves_out_what_failed_without_saying_so(qapp, monkeypatch):
    r = BreakReminder()
    run(r, monkeypatch, b"not an image", ("Only a quote.", ""))
    assert texts(r) == ["BREAK REMINDER", "Take a break", "msg", "“Only a quote.”"] and not has_picture(r)

    run(r, monkeypatch, png_bytes(), None)  # a new reminder replaces the old screen
    assert texts(r) == ["BREAK REMINDER", "Take a break", "msg", "Photo: X"] and has_picture(r)

    run(r, monkeypatch, None, None)
    assert texts(r) == ["BREAK REMINDER", "Take a break", "msg"] and not has_picture(r)
    r.close()


def test_lunch_uses_the_same_card_with_its_own_heading_and_button(qapp, monkeypatch):
    r = BreakReminder()
    run(r, monkeypatch, None, None, "Lunch time", "msg", "Lunch reminder", "Close")
    assert texts(r) == ["LUNCH REMINDER", "Lunch time", "msg"]
    assert [b.text() for w in r.windows for b in w.findChildren(QPushButton)] == ["Close  (Esc)"]
    r.close()


def test_never_covers_a_meeting_reminder(qapp, monkeypatch):
    r = BreakReminder(is_blocked=lambda: True)
    run(r, monkeypatch, png_bytes(), ("Quote.", "A"))
    assert not r.is_open
