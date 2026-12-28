"""Desktop, mobile and dark-mode Chromium checks with fictional data only."""

import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from urllib.request import urlopen

from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
SCREENSHOTS = ROOT / "results" / "raw" / "ui_screenshots"


def assert_page_layout(test, page, heading, *, background, has_tabs=True):
    title = page.get_by_role("heading", name=heading, exact=True)
    expect(title).to_be_visible(timeout=15000)
    expect(page.locator('[data-testid="stException"]')).to_have_count(0)
    # A visible Playwright element may still be covered by a fixed header.
    test.assertTrue(title.evaluate("""el => {
        const header = document.querySelector('[data-testid="stHeader"]');
        return !header || el.getBoundingClientRect().top >= header.getBoundingClientRect().bottom - 1;
    }"""), f"{heading} overlaps the fixed toolbar")
    if not has_tabs:
        return
    test.assertTrue(page.evaluate(r"""background => {
        function lum(rgb) {
            const v = rgb.match(/[\d.]+/g).slice(0,3).map(n => {
                const s = Number(n) / 255;
                return s <= .04045 ? s / 12.92 : ((s + .055) / 1.055) ** 2.4;
            });
            return v[0] * .2126 + v[1] * .7152 + v[2] * .0722;
        }
        const tab = document.querySelector('[data-testid="stTabs"] [role="tab"][aria-selected="true"]');
        if (!tab) return false;
        const text = lum(getComputedStyle(tab.querySelector('p') || tab).color);
        const bg = lum(background);
        return (Math.max(text,bg) + .05) / (Math.min(text,bg) + .05) >= 4.5;
    }""", background), f"{heading} selected tab contrast is below 4.5:1")


def idle(page):
    expect(page.get_by_test_id("stApp")).to_have_attribute("data-test-script-state", "notRunning")
    expect(page.get_by_test_id("stException")).to_have_count(0)


def rerun(page, action):
    """Wait for the actual Streamlit rerun, not just an optimistic DOM update."""
    idle(page)
    page.evaluate("""() => {
        window.__smokeObserver?.disconnect();
        window.__smokeRerun = false;
        window.__smokeObserver = new MutationObserver(records => {
            if (records.some(r => r.oldValue === "running"
                && r.target.getAttribute("data-test-script-state") === "notRunning")) {
                window.__smokeRerun = true;
            }
        });
        window.__smokeObserver.observe(document.body, {
            subtree: true, attributes: true, attributeOldValue: true,
            attributeFilter: ["data-test-script-state"]
        });
    }""")
    try:
        action()
        page.wait_for_function("() => window.__smokeRerun", timeout=15000)
        idle(page)
    finally:
        page.evaluate("() => window.__smokeObserver?.disconnect()")


def open_tab(page, name):
    idle(page)
    tab = page.get_by_role("tab", name=name, exact=True)
    if tab.get_attribute("aria-selected") != "true":
        rerun(page, tab.click)
    expect(tab).to_have_attribute("aria-selected", "true")


def fill_input(page, name, value):
    field = page.get_by_role("textbox", name=name, exact=True)
    if field.input_value() != value:
        def fill():
            field.fill(value)
            field.blur()
        rerun(page, fill)
    expect(field).to_have_value(value)



class BrowserSmoke(unittest.TestCase):
    def test_memory_ask_studio_and_responsive_layout(self):
        SCREENSHOTS.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as folder:
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
            env = dict(os.environ, MEMORYLAB_DB_PATH=str(Path(folder) / "smoke.db"),
                       MEMORYLAB_DEMO_MODE="0", MEMORYLAB_RETRIEVAL_MODE="keyword")
            url = f"http://127.0.0.1:{port}"
            with (Path(folder) / "server.log").open("w+") as log:
                process = subprocess.Popen([sys.executable, "-m", "streamlit", "run", "app.py",
                    "--server.headless", "true", "--server.address", "127.0.0.1", "--server.port", str(port)],
                    cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
                try:
                    for _ in range(60):
                        try:
                            with urlopen(url + "/_stcore/health", timeout=1) as response:
                                if response.status == 200:
                                    break
                        except OSError:
                            time.sleep(1)
                    else:
                        self.fail("Streamlit did not become healthy.")
                    with sync_playwright() as playwright:
                        browser = playwright.chromium.launch(headless=True)
                        errors = []
                        page = browser.new_page(viewport={"width": 1280, "height": 900}, color_scheme="light")
                        page.on("pageerror", lambda exc: errors.append(str(exc)))
                        page.goto(url)
                        assert_page_layout(self, page, "Remember what matters", background="rgb(251,248,242)", has_tabs=False)
                        expect(page.get_by_role("button", name="Remember something")).to_be_visible()
                        page.screenshot(path=str(SCREENSHOTS / "desktop-home.png"))
                        rerun(page, page.get_by_role("button", name="Save two example memories", exact=True).click)
                        expect(page.get_by_text("My house keys are on the kitchen counter.", exact=True)).to_be_visible()
                        rerun(page, page.get_by_role("button", name="Move the keys to the drawer", exact=True).click)
                        expect(page.get_by_text("Previous version", exact=True)).to_be_visible()
                        rerun(page, page.get_by_role("button", name="Ask where my keys are", exact=True).click)
                        expect(page.get_by_text("My house keys are in the hallway drawer.", exact=True)).to_be_visible()
                        expect(page.get_by_text("My house keys are on the kitchen counter.", exact=True)).to_have_count(0)
                        page.screenshot(path=str(SCREENSHOTS / "desktop-guided-demo.png"))
                        rerun(page, page.get_by_role("button", name="Start again", exact=True).click)
                        expect(page.get_by_role("button", name="Save two example memories")).to_be_visible()
                        self.assertFalse((Path(folder) / "smoke.db").exists(), "Guided demo wrote into the workspace")
                        page.get_by_role("button", name="Ask MemoryLab").click()
                        expect(page.get_by_role("heading", name="Ask", exact=True)).to_be_visible(timeout=15000)
                        page.get_by_role("link", name=re.compile(r"\bHome\b")).click()
                        expect(page.get_by_role("button", name="Remember something")).to_be_visible(timeout=15000)
                        page.get_by_role("button", name="Remember something").click()
                        expect(page.get_by_role("heading", name="Memories", exact=True)).to_be_visible(timeout=15000)
                        idle(page)
                        expect(page.get_by_role("tab", name="Add or update", exact=True)).to_have_attribute("aria-selected", "true")
                        open_tab(page, "Library")
                        expect(page.get_by_text("No active memories yet", exact=True)).to_be_visible()
                        open_tab(page, "Add or update")
                        fill_input(page, "New memory topic", "Observatory")
                        fill_input(page, "New memory fact", "Telescope is on the roof.")
                        rerun(page, page.get_by_role("button", name="Review before saving", exact=True).click)
                        expect(page.get_by_role("button", name="Save memory")).to_be_enabled()
                        expect(page.get_by_role("tab", name="Add or update", exact=True)).to_have_attribute("aria-selected", "true")
                        rerun(page, page.get_by_role("button", name="Save memory", exact=True).click)
                        expect(page.get_by_text("Memory M1 saved.", exact=False)).to_be_visible(timeout=15000)
                        idle(page)
                        expect(page.get_by_role("tab", name="Add or update", exact=True)).to_have_attribute("aria-selected", "true")
                        open_tab(page, "Library")
                        expect(page.get_by_text("Telescope is on the roof.", exact=True).filter(visible=True)).to_be_visible(timeout=15000)
                        assert_page_layout(self, page, "Memories", background="rgb(251,248,242)")
                        page.screenshot(path=str(SCREENSHOTS / "desktop-memories.png"))
                        page.get_by_role("link", name=re.compile(r"\bAsk\b")).click()
                        expect(page.get_by_role("heading", name="Ask", exact=True)).to_be_visible(timeout=15000)
                        rerun(page, page.get_by_role("button", name="Find related memories", exact=True).click)
                        expect(page.get_by_text("Enter a question before searching.", exact=True)).to_be_visible()
                        fill_input(page, "Ask a question", "Where is telescope?")
                        rerun(page, page.get_by_role("button", name="Find related memories", exact=True).click)
                        expect(page.get_by_text("Telescope is on the roof.", exact=True).filter(visible=True)).to_be_visible(timeout=15000)
                        page.screenshot(path=str(SCREENSHOTS / "desktop-ask.png"))
                        page.get_by_role("link", name=re.compile("Evaluation Studio")).click()
                        expect(page.get_by_role("heading", name="Evaluation Studio", exact=True)).to_be_visible(timeout=15000)
                        rerun(page, page.get_by_role("button", name="Run evaluation", exact=True).click)
                        expect(page.get_by_text("Evaluation finished.", exact=False)).to_be_visible(timeout=30000)
                        open_tab(page, "Results & review")
                        expect(page.get_by_role("button", name="JSON report")).to_be_visible()
                        page.screenshot(path=str(SCREENSHOTS / "desktop-evaluation.png"))
                        expect(page.locator('[data-testid="stException"]')).to_have_count(0)
                        self.assertFalse(errors, errors)

                        mobile = browser.new_page(viewport={"width": 390, "height": 844},
                                                  is_mobile=True, has_touch=True, color_scheme="dark")
                        mobile.on("pageerror", lambda exc: errors.append(str(exc)))
                        for path, heading, control, screenshot in (
                            ("/", "Remember what matters", "Remember something", "mobile-home.png"),
                            ("/memories", "Memories", "Search by topic", "mobile-memories.png"),
                            ("/ask", "Ask", "Ask a question", "mobile-ask.png"),
                            ("/Evaluation_Studio", "Evaluation Studio", "Run evaluation", "mobile-evaluation.png"),
                            ("/experiments", "Experiments", "Run with/without-memory experiment", "mobile-experiments.png"),
                        ):
                            mobile.goto(url + path)
                            # Wait for the interactive widget, not just the heading; loading
                            # skeletons can be visible during the first render.
                            role = "textbox" if heading in ("Memories", "Ask") else "button"
                            expect(mobile.get_by_role(role, name=control, exact=True)).to_be_visible(timeout=15000)
                            expect(mobile.locator('[data-testid="stSkeleton"]')).to_have_count(0)
                            assert_page_layout(self, mobile, heading, background="rgb(25,23,36)", has_tabs=path != "/")
                            self.assertTrue(mobile.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 2"),
                                            f"Document overflows at {path}")
                            self.assertTrue(mobile.evaluate("""() => {
                               const main = document.querySelector('[data-testid="stMain"]');
                               return !main || main.scrollWidth <= main.clientWidth + 2;
                            }"""), f"Main content overflows at {path}")
                            mobile.screenshot(path=str(SCREENSHOTS / screenshot))
                        self.assertFalse(errors, errors)
                        browser.close()
                finally:
                    process.terminate()
                    try:
                        process.wait(timeout=15)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()


if __name__ == "__main__":
    unittest.main()
