"""Kiểm tra trình tự đóng Edge mà không đụng tới Edge thật."""

import pytest

from app.services import browser
from app.services.common import UserError


@pytest.fixture
def fake(monkeypatch):
    state = {"counts": [], "kills": []}
    monkeypatch.setattr(browser, "edge_process_count", lambda: state["counts"].pop(0) if state["counts"] else 0)
    monkeypatch.setattr(browser, "_taskkill", lambda force: state["kills"].append(force))
    monkeypatch.setattr(browser.time, "sleep", lambda s: None)
    return state


def test_not_running_does_nothing(fake):
    fake["counts"] = [0]
    browser.close_edge()
    assert fake["kills"] == []


def test_graceful_close_is_enough(fake):
    fake["counts"] = [5, 0]
    browser.close_edge()
    assert fake["kills"] == [False]


def test_background_processes_force_closed(fake, monkeypatch):
    fake["counts"] = [5] + [3] * 1000  # đóng bình thường không hết
    clock = iter(range(0, 10_000))
    monkeypatch.setattr(browser.time, "monotonic", lambda: next(clock))
    with pytest.raises(UserError):
        browser.close_edge(timeout_s=5)
    assert fake["kills"] == [False, True]
