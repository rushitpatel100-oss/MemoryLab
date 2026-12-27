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
                        expect(page.get_by_role("heading", name="Memories", exact=True)).to_be_visible(timeout=15000)
                        expect(page.get_by_text("No active memories yet", exact=True)).to_be_visible()
                        page.get_by_role("tab", name="Add or update", exact=True).click()
                        page.get_by_role("textbox", name="New memory topic", exact=True).fill("Observatory")
                        page.get_by_role("textbox", name="New memory fact", exact=True).fill("Telescope is on the roof.")
                        page.get_by_role("button", name="Review possible conflicts").click()
                        page.get_by_role("button", name="Save reviewed memory").click()
                        expect(page.get_by_text("Memory M1 saved.", exact=False)).to_be_visible(timeout=15000)
                        page.get_by_role("tab", name="Library", exact=True).click()
                        expect(page.get_by_text("Telescope is on the roof.", exact=True).filter(visible=True)).to_be_visible(timeout=15000)
                        page.screenshot(path=str(SCREENSHOTS / "desktop-memories.png"))
                        page.get_by_role("link", name=re.compile(r"\bAsk\b")).click()
                        expect(page.get_by_role("heading", name="Ask", exact=True)).to_be_visible(timeout=15000)
                        page.get_by_role("button", name="Find related memories").click()
                        expect(page.get_by_text("Enter a question before searching.", exact=True)).to_be_visible()
                        page.get_by_role("textbox", name="Ask a question", exact=True).fill("Where is telescope?")
                        page.get_by_role("button", name="Find related memories").click()
                        expect(page.get_by_text("Telescope is on the roof.", exact=True).filter(visible=True)).to_be_visible(timeout=15000)
                        page.screenshot(path=str(SCREENSHOTS / "desktop-ask.png"))
                        page.get_by_role("link", name=re.compile("Evaluation Studio")).click()
                        expect(page.get_by_role("heading", name="Evaluation Studio", exact=True)).to_be_visible(timeout=15000)
                        page.get_by_role("button", name="Run evaluation").click()
                        expect(page.get_by_text("Evaluation finished.", exact=False)).to_be_visible(timeout=30000)
                        page.get_by_role("tab", name="Results & review").click()
                        expect(page.get_by_role("button", name="JSON report")).to_be_visible()
                        page.screenshot(path=str(SCREENSHOTS / "desktop-evaluation.png"))
                        expect(page.locator('[data-testid="stException"]')).to_have_count(0)
                        self.assertFalse(errors, errors)

                        mobile = browser.new_page(viewport={"width": 390, "height": 844},
                                                  is_mobile=True, has_touch=True, color_scheme="dark")
                        mobile.on("pageerror", lambda exc: errors.append(str(exc)))
                        for path, heading, screenshot in (
                            ("/", "Memories", "mobile-memories.png"),
                            ("/ask", "Ask", "mobile-ask.png"),
                            ("/Evaluation_Studio", "Evaluation Studio", "mobile-evaluation.png"),
                            ("/experiments", "Experiments", "mobile-experiments.png"),
                        ):
                            mobile.goto(url + path)
                            expect(mobile.get_by_role("heading", name=heading, exact=True)).to_be_visible(timeout=15000)
                            expect(mobile.locator('[data-testid="stException"]')).to_have_count(0)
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
