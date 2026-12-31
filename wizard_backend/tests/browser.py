"""Drives the real /play page in a headless browser against the real API."""

from __future__ import annotations

import os
import socket
import threading
import time

import pytest

from changelog import APP_VERSION


@pytest.fixture(scope="session")
def chromium():
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except sync_api.Error as exc:
            if os.environ.get("CI"):
                raise  # a silent skip would look like a passed test
            pytest.skip(f"Chromium is not installed: {exc}")
        yield browser
        browser.close()


@pytest.fixture
def server(db):
    """The FastAPI app on a free local port, with an empty database."""
    import uvicorn

    import main

    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    config = uvicorn.Config(main.app, host="127.0.0.1", port=port, log_level="warning")
    instance = uvicorn.Server(config)
    thread = threading.Thread(target=instance.run, daemon=True)
    thread.start()
    while not instance.started:
        time.sleep(0.02)
    yield f"http://127.0.0.1:{port}"
    instance.should_exit = True
    thread.join(timeout=5)


class PlayPage:
    """The page as a user sees it: everything goes through clicks and typing."""

    def __init__(self, page, base_url: str) -> None:
        self.page = page
        self.base_url = base_url
        self.errors: list[str] = []
        page.on("pageerror", lambda error: self.errors.append(str(error)))

    def open(self, lang: str = "en", returning: bool = True) -> None:
        """Open the page; ``returning`` visitors know the tour and this version."""
        if returning:
            self.page.add_init_script(
                "localStorage.setItem('wizardPlay.tutorialDone', 'true');"
                f"localStorage.setItem('wizardPlay.lastSeenVersion', '\"{APP_VERSION}\"');"
            )
        self.page.goto(f"{self.base_url}/play?lang={lang}")

    def create_group(self, name="Friday", code="1234") -> None:
        self.page.click("text=Create group")
        self.page.fill("#newGroupName", name)
        self.page.fill("#newGroupCode", code)
        self.page.click("#createBtn")
        self.page.wait_for_selector("#createModal", state="hidden")

    def add_players(self, *names: str) -> None:
        for name in names:
            self.page.fill("#nameInput", name)
            self.page.press("#nameInput", "Enter")

    def start(self, *names: str, first_dealer: int = 0) -> None:
        self.add_players(*names)
        self.page.click("#startBtn")
        # The first dealer is random; pin it so tests are repeatable.
        self.page.evaluate(f"game.dealer0 = {first_dealer}; renderGame(); savePaused();")

    def play_round(self) -> None:
        """First player takes all tricks as announced, the rest bid 1 in vain."""
        cards = self.page.evaluate("game.round + 1")
        for seat in range(self.player_count()):
            self.page.fill(f"#bid-{seat}", str(cards if seat == 0 else 1))
            self.page.fill(f"#made-{seat}", str(cards if seat == 0 else 0))
        self.page.click("#completeBtn")

    def player_count(self) -> int:
        return self.page.locator("#cards .pcard").count()

    def names(self) -> list[str]:
        return self.page.locator("#cards .pcard .pname").all_inner_texts()

    def round_label(self) -> str:
        return self.page.inner_text("#roundLabel")

    def confirm(self) -> str:
        text = self.page.inner_text("#confirmText")
        self.page.click("#confirmOkBtn")
        return text

    def stored(self, key: str):
        return self.page.evaluate("key => LS.get(key, null)", key)

    def podium(self) -> list[tuple[str, str]]:
        self.page.wait_for_selector("#podiumView", state="visible")
        rows = self.page.locator("#podiumList .podium-row")
        return [
            (rows.nth(i).locator(".pname").inner_text(), rows.nth(i).locator(".pts").inner_text())
            for i in range(rows.count())
        ]


@pytest.fixture
def play(chromium, server):
    context = chromium.new_context(viewport={"width": 375, "height": 740})
    # Only the utility CSS comes from a CDN; tests must not need the internet.
    context.route(
        "https://cdn.tailwindcss.com/**",
        lambda route: route.fulfill(
            content_type="text/javascript", body="window.tailwind = {};"
        ),
    )
    page = PlayPage(context.new_page(), server)
    yield page
    context.close()
    assert page.errors == []
