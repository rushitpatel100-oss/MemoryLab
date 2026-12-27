"""Real Chromium regression smoke: use a local server and temporary database."""
import os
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


class BrowserSmoke(unittest.TestCase):
    def test_memory_and_evaluation_studio(self):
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
                        page = browser.new_page(viewport={"width": 1280, "height": 900})
                        page.goto(url)
                        page.get_by_role("textbox", name="Memory topic", exact=True).fill("Observatory")
                        page.get_by_role("textbox", name="Memory information", exact=True).fill("Telescope is on the roof.")
                        page.get_by_role("button", name="Save using research baseline").click()
                        expect(page.get_by_text("Baseline memory saved.", exact=False)).to_be_visible(timeout=15000)
                        page.get_by_role("textbox", name="Search by topic").fill("Observatory")
                        page.get_by_role("button", name="Search", exact=True).click()
                        expect(page.get_by_text("Observatory: Telescope is on the roof.", exact=True)).to_be_visible()
                        page.get_by_role("link", name="Evaluation Studio", exact=True).click()
                        expect(page.get_by_role("heading", name="Evaluation Studio", exact=True)).to_be_visible(timeout=15000)
                        page.get_by_role("button", name="Run evaluation").click()
                        expect(page.get_by_text("Evaluation finished.", exact=False)).to_be_visible(timeout=30000)
                        page.get_by_role("tab", name="Results & review").click()
                        expect(page.get_by_role("button", name="JSON report")).to_be_visible()
                        expect(page.locator('[data-testid="stException"]')).to_have_count(0)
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
