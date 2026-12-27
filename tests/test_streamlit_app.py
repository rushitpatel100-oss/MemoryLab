"""Run actual Streamlit scripts against a temporary, fictional database."""
import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(importlib.util.find_spec("streamlit"), "Install requirements.txt for Streamlit AppTest")
class StreamlitAppTests(unittest.TestCase):
    def setUp(self):
        from streamlit.testing.v1 import AppTest
        self.AppTest = AppTest
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, {"MEMORYLAB_DB_PATH": str(Path(temp.name) / "test.db"),
                                     "MEMORYLAB_DEMO_MODE": "0", "MEMORYLAB_RETRIEVAL_MODE": "keyword"})
        env.start()
        self.addCleanup(env.stop)

    def test_memory_save_and_search(self):
        app = self.AppTest.from_file(str(ROOT / "app.py")).run()
        self.assertFalse(app.exception)
        app.text_input[0].set_value("Observatory")
        app.text_area[0].set_value("Telescope is on the roof.")
        next(b for b in app.button if b.label == "Save using research baseline").click()
        app.run()
        self.assertFalse(app.exception)
        self.assertTrue(any("Baseline memory saved" in x.value for x in app.success))
        next(t for t in app.text_input if t.label == "Search by topic").set_value("Observatory")
        next(b for b in app.button if b.label == "Search").click()
        app.run()
        self.assertFalse(app.exception)
        self.assertTrue(any("Telescope is on the roof." in x.value for x in app.info))

    def test_studio_runs_without_ollama(self):
        app = self.AppTest.from_file(str(ROOT / "pages/01_Evaluation_Studio.py"), default_timeout=30).run()
        self.assertFalse(app.exception)
        next(b for b in app.button if b.label == "Run evaluation").click().run()
        self.assertFalse(app.exception)
        self.assertTrue(any("Evaluation finished" in x.value for x in app.success))


if __name__ == "__main__":
    unittest.main()
