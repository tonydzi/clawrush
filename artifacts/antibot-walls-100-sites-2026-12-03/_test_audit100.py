# Machine: MacStudioM4 · Agent: Codex (тест написан чужой моделью по контуру сборки, S87974) · 2026-12-03
import pytest

import summarize100


@pytest.fixture(autouse=True)
def disable_raw(monkeypatch):
    monkeypatch.setattr(summarize100, "RAW", False)


def test_blocked_word_in_long_content():
    """Guard against treating a blocked word in content as a wall."""
    result = summarize100.audit({
        "verdict": "WALL",
        "wall_hits": ["blocked"],
        "site": "t.me",
        "title": "Pavel Durov – Telegram",
        "final_url": "https://t.me/durov",
        "text_len": 5000,
    })
    assert result == ("OK", "false-wall-blocked-word")


def test_unverified_site_stays_wall():
    """Guard against rescuing an unverified site."""
    result = summarize100.audit({
        "verdict": "WALL",
        "wall_hits": ["blocked"],
        "site": "example.com",
        "title": "Pavel Durov – Telegram",
        "final_url": "https://t.me/durov",
        "text_len": 5000,
    })
    assert result == ("WALL", "")


def test_blocked_final_url_stays_wall():
    """Guard against rescuing a blocked URL on a verified site."""
    result = summarize100.audit({
        "verdict": "WALL",
        "wall_hits": ["blocked"],
        "site": "t.me",
        "title": "Pavel Durov – Telegram",
        "final_url": "https://t.me/blocked",
        "text_len": 5000,
    })
    assert result == ("WALL", "")


def test_empty_title_reddit_blocked_url_stays_wall():
    """Guard against rescuing a Reddit wall with an empty title."""
    result = summarize100.audit({
        "verdict": "WALL",
        "wall_hits": ["blocked"],
        "site": "reddit.com",
        "title": "",
        "final_url": "https://www.reddit.com/blocked",
        "text_len": 1200,
    })
    assert result == ("WALL", "")


@pytest.mark.parametrize(
    ("text_len", "expected"),
    [
        (999, ("WALL", "")),
        (1000, ("OK", "false-wall-blocked-word")),
    ],
)
def test_text_length_boundary(text_len, expected):
    """Guard against an off-by-one error at the text length boundary."""
    result = summarize100.audit({
        "verdict": "WALL",
        "wall_hits": ["blocked"],
        "site": "t.me",
        "title": "Pavel Durov – Telegram",
        "final_url": "https://t.me/durov",
        "text_len": text_len,
    })
    assert result == expected


def test_blocked_title_stays_wall():
    """Guard against rescuing a page with block in its title."""
    result = summarize100.audit({
        "verdict": "WALL",
        "wall_hits": ["blocked"],
        "site": "t.me",
        "title": "Blocked - Indeed.com",
        "final_url": "https://t.me/durov",
        "text_len": 5000,
    })
    assert result == ("WALL", "")


def test_short_page_stays_wall():
    """Guard against rescuing a short page."""
    result = summarize100.audit({
        "verdict": "WALL",
        "wall_hits": ["blocked"],
        "site": "t.me",
        "title": "Pavel Durov – Telegram",
        "final_url": "https://t.me/durov",
        "text_len": 300,
    })
    assert result == ("WALL", "")


def test_multiple_hits_stay_wall():
    """Guard against rescuing a wall with multiple hits."""
    result = summarize100.audit({
        "verdict": "WALL",
        "wall_hits": ["blocked", "captcha"],
        "site": "t.me",
        "title": "Pavel Durov – Telegram",
        "final_url": "https://t.me/durov",
        "text_len": 5000,
    })
    assert result == ("WALL", "")


def test_blocked_verdict_stays_blocked():
    """Guard against rescuing a blocked HTTP response."""
    result = summarize100.audit({
        "verdict": "BLOCKED",
        "status": 403,
        "wall_hits": ["blocked"],
        "site": "t.me",
        "title": "Pavel Durov – Telegram",
        "final_url": "https://t.me/durov",
        "text_len": 5000,
    })
    assert result == ("BLOCKED", "")


def test_login_url_is_marked():
    """Guard against missing a login page in the final URL."""
    result = summarize100.audit({
        "verdict": "OK",
        "final_url": "https://x.com/i/flow/login",
    })
    assert result == ("OK", "login")


def test_raw_preserves_wall(monkeypatch):
    """Guard against applying audit rules in raw mode."""
    monkeypatch.setattr(summarize100, "RAW", True)
    result = summarize100.audit({
        "verdict": "WALL",
        "wall_hits": ["blocked"],
        "site": "t.me",
        "title": "Pavel Durov – Telegram",
        "final_url": "https://t.me/durov",
        "text_len": 5000,
    })
    assert result == ("WALL", "")


def test_error_title_200_is_not_a_pass(monkeypatch):
    """Guard against a 200 error page being counted as a pass."""
    monkeypatch.setattr(summarize100, "RAW", False)
    assert summarize100.audit({
        "verdict": "OK",
        "title": "Tut uns Leid!",
        "final_url": "https://www.amazon.de/s?k=x",
        "text_len": 400,
        "wall_hits": [],
    }) == ("EMPTY", "false-ok-error-page")
    assert summarize100.audit({
        "verdict": "OK",
        "title": "Amazon.de : usb c kabel",
        "final_url": "https://www.amazon.de/s?k=x",
        "text_len": 20000,
        "wall_hits": [],
    }) == ("OK", "")


def test_error_url_and_text_markers_are_not_passes(monkeypatch):
    """Guards against a 200 block or error page (DuckDuckGo /home-error/418, Facebook technical error) counted as a pass."""
    monkeypatch.setattr(summarize100, "RAW", False)

    assert summarize100.audit({
        "verdict": "OK",
        "title": "DuckDuckGo",
        "final_url": "https://duckduckgo.com/static-pages/home-error/418.html?bno=1",
        "snip": "x",
        "text_len": 600,
        "wall_hits": [],
    }) == ("EMPTY", "false-ok-error-page")

    assert summarize100.audit({
        "verdict": "OK",
        "title": "Meta | Facebook",
        "final_url": "https://www.facebook.com/Meta/",
        "snip": "This page isn't available at the moment This may be because of a technical error that we're working to fix.",
        "text_len": 900,
        "wall_hits": [],
    }) == ("EMPTY", "false-ok-error-page")

    assert summarize100.audit({
        "verdict": "OK",
        "title": "Meta | Facebook",
        "final_url": "https://www.facebook.com/Meta/",
        "snip": "Meta 106M followers Posts About",
        "text_len": 3000,
        "wall_hits": [],
    }) == ("OK", "")
