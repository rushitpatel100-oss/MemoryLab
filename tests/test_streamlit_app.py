"""Exercise the native page scripts and memory review using temporary data."""

import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from memory_store import get_history, save_reviewed_memory, setup_database

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(importlib.util.find_spec("streamlit"), "Install requirements.txt for Streamlit AppTest")
class StreamlitAppTests(unittest.TestCase):
    def setUp(self):
        from streamlit.testing.v1 import AppTest
        self.AppTest = AppTest
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = Path(temp.name) / "test.db"
        env = patch.dict(os.environ, {"MEMORYLAB_DB_PATH": str(self.db),
                                     "MEMORYLAB_DEMO_MODE": "0", "MEMORYLAB_RETRIEVAL_MODE": "keyword"})
        env.start()
        self.addCleanup(env.stop)

    def app(self, filename):
        app = self.AppTest.from_file(str(ROOT / "pages" / filename), default_timeout=30).run()
        self.assertFalse(app.exception)
        return app

    def seed(self):
        setup_database(self.db)
        save_reviewed_memory("Observatory", "Telescope is on the roof.", {}, [], self.db)

    @staticmethod
    def click(app, label):
        return next(b for b in app.button if b.label == label).click().run()

    def test_memory_save_search_and_duplicate_guard(self):
        app = self.app("00_Memories.py")
        app.text_input(key="smart_topic").set_value("Observatory")
        app.text_area(key="smart_fact").set_value("Telescope is on the roof.")
        self.click(app, "Review possible conflicts")
        self.assertFalse(app.exception)
        self.click(app, "Save reviewed memory")
        self.assertFalse(app.exception)
        self.assertTrue(any("Memory M1 saved." in x.value for x in app.success))
        self.assertEqual(len(get_history(self.db)), 1)
        app.text_input(key="library_query").set_value("observatory").run()
        self.assertTrue(any("Telescope is on the roof." in x.value for x in app.text))
        self.click(app, "Review possible conflicts")
        self.assertFalse(app.exception)
        self.assertTrue(next(b for b in app.button if b.label == "Save reviewed memory").disabled)

    def test_blank_review_and_empty_library(self):
        app = self.app("00_Memories.py")
        self.assertTrue(any("No active memories yet" in x.value for x in app.markdown))
        self.click(app, "Review possible conflicts")
        self.assertTrue(any("Enter both a topic" in x.value for x in app.error))
        self.assertFalse(get_history(self.db))

    def test_search_empty_and_changed_inputs(self):
        self.seed()
        app = self.app("02_Ask.py")
        self.click(app, "Find related memories")
        self.assertTrue(any("Enter a question" in x.value for x in app.error))
        app.text_area(key="search_question").set_value("Where is telescope?")
        self.click(app, "Find related memories")
        self.assertFalse(app.exception)
        self.assertTrue(any("Telescope is on the roof." in x.value for x in app.text))
        app.text_area(key="search_question").set_value("Changed question").run()
        self.assertTrue(any("Inputs changed" in x.value for x in app.markdown))

    def test_search_result_invalidated_even_when_old_hits_unchanged(self):
        self.seed()
        app = self.app("02_Ask.py")
        app.text_area(key="search_question").set_value("Where is telescope?")
        self.click(app, "Find related memories")
        self.assertTrue(any("Telescope is on the roof." in x.value for x in app.text))
        save_reviewed_memory("Equipment", "The telescope has a spare lens.", {}, [], self.db)
        app.run()
        self.assertTrue(any("Active memories changed" in x.value for x in app.warning))
        self.assertFalse(any("Telescope is on the roof." in x.value for x in app.text))
        self.click(app, "Find related memories")
        self.assertTrue(any("spare lens" in x.value for x in app.text))

    def test_empty_result_invalidated_when_first_memory_created(self):
        app = self.app("02_Ask.py")
        app.text_area(key="search_question").set_value("Where is telescope?")
        self.click(app, "Find related memories")
        self.assertTrue(any("No active memories" in x.value for x in app.markdown))
        self.seed()
        app.run()
        self.assertTrue(any("Active memories changed" in x.value for x in app.warning))

    def test_answer_with_malformed_citation_has_feedback(self):
        self.seed()
        app = self.app("02_Ask.py")
        app.text_area(key="answer_question").set_value("Where is telescope?")
        with patch("ui.ask.generate_answer", return_value="On roof [M" + "9" * 5000 + "]"):
            self.click(app, "Generate answer from memory")
        self.assertFalse(app.exception)
        self.assertTrue(any("Citation check" in x.value for x in app.warning))

    def test_answer_connection_failure_has_recovery(self):
        self.seed()
        app = self.app("02_Ask.py")
        app.text_area(key="answer_question").set_value("Where is telescope?")
        with patch("ui.ask.generate_answer", side_effect=OSError("offline")):
            self.click(app, "Generate answer from memory")
        self.assertFalse(app.exception)
        self.assertTrue(any("Answer generation failed" in x.value for x in app.error))
        self.assertTrue(any("Start Ollama" in x.value for x in app.caption))
        app.run()
        self.assertTrue(any("Answer generation failed" in x.value for x in app.error))
        self.assertFalse(any("No answer yet" in x.value for x in app.markdown))

    def test_studio_runs_without_ollama(self):
        app = self.app("01_Evaluation_Studio.py")
        self.assertTrue(any("No evaluation results yet" in x.value for x in app.markdown))
        self.click(app, "Run evaluation")
        self.assertFalse(app.exception)
        self.assertTrue(any("Evaluation finished" in x.value for x in app.success))
        self.assertEqual(len(app.session_state["studio_report"]["rows"]), 12)

    def test_experiment_baseline_existing_topic_requires_confirmation(self):
        self.seed()
        app = self.app("03_Experiments.py")
        next(t for t in app.text_input if t.label == "Memory topic").set_value("Observatory").run()
        button = next(b for b in app.button if b.label == "Save using research baseline")
        self.assertTrue(button.disabled)
        self.assertFalse(app.exception)


if __name__ == "__main__":
    unittest.main()
