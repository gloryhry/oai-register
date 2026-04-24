from __future__ import annotations

from openai_register.flows.signup import SignupFlow, SignupFlowError


class FakePage:
    pass


class FakeBrowser:
    def __init__(self) -> None:
        self.page = FakePage()
        self.snapshots: list[tuple[str, object]] = []
        self.logs: list[str] = []

    def log(self, message: str) -> None:
        self.logs.append(message)

    def snapshot(self, label: str, *, tab=None):
        self.snapshots.append((label, tab))
        return None


def test_observe_page_progress_raises_when_state_stalls_for_60_seconds() -> None:
    browser = FakeBrowser()
    flow = SignupFlow(browser)
    state = {
        "state": "verification_page",
        "url": "https://chatgpt.com/auth",
        "displayedEmail": "demo@example.com",
        "bodyTextPreview": "check your inbox",
    }

    flow._observe_page_progress(state, now=0.0)

    try:
        flow._observe_page_progress(state, now=60.0)
    except SignupFlowError as exc:
        assert "60 秒无变化" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("expected SignupFlowError")

    assert browser.snapshots == [("signup-stalled-verification_page", browser.page)]


def test_observe_page_progress_resets_timer_when_state_changes() -> None:
    browser = FakeBrowser()
    flow = SignupFlow(browser)

    flow._observe_page_progress(
        {
            "state": "verification_page",
            "url": "https://chatgpt.com/auth",
            "displayedEmail": "demo@example.com",
            "bodyTextPreview": "check your inbox",
        },
        now=0.0,
    )
    flow._observe_page_progress(
        {
            "state": "verification_page",
            "url": "https://chatgpt.com/auth",
            "displayedEmail": "demo@example.com",
            "bodyTextPreview": "waiting for mail",
        },
        now=59.0,
    )
    flow._observe_page_progress(
        {
            "state": "verification_page",
            "url": "https://chatgpt.com/auth",
            "displayedEmail": "demo@example.com",
            "bodyTextPreview": "waiting for mail",
        },
        now=118.0,
    )

    assert browser.snapshots == []
