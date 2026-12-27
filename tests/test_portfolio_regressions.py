"""Focused repeatable checks for the final portfolio pass."""
import tempfile
import unittest
from http.client import IncompleteRead
from pathlib import Path
from unittest.mock import Mock

from memory_store import (active_memory_digest, get_history, save_baseline_memory,
                          save_reviewed_memory, search_memories, setup_database,
                          validate_memory_input)
from model_validation import MAX_FACT_CHARS, MAX_TOPIC_CHARS
from ollama_client import OllamaClient
from runtime_config import KEYS, load_runtime_config, read_dotenv


class PortfolioRegressionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / "test.sqlite3"
        setup_database(self.db)

    def test_input_limits_reject_oversized_records_without_writes(self):
        for topic, fact in (("x" * (MAX_TOPIC_CHARS + 1), "valid"),
                            ("valid", "x" * (MAX_FACT_CHARS + 1)),
                            ("ß" * MAX_TOPIC_CHARS, "valid")):
            with self.subTest(topic_length=len(topic), fact_length=len(fact)):
                with self.assertRaisesRegex(ValueError, "character limit"):
                    save_reviewed_memory(topic, fact, {}, [], self.db)
                with self.assertRaisesRegex(ValueError, "character limit"):
                    save_baseline_memory(topic, fact, [], db_path=self.db)
        self.assertEqual(get_history(self.db), [])
        self.assertEqual(validate_memory_input("x" * MAX_TOPIC_CHARS, "y" * MAX_FACT_CHARS),
                         ("x" * MAX_TOPIC_CHARS, "y" * MAX_FACT_CHARS))

    def test_full_candidate_digest_detects_new_and_superseded_records(self):
        empty = active_memory_digest([])
        old = save_reviewed_memory("observatory", "A telescope.", {}, [], self.db)
        first = search_memories("", self.db)
        self.assertNotEqual(active_memory_digest(first), empty)
        save_reviewed_memory("observatory", "A projector.", {old: "keep"}, [old], self.db)
        both = search_memories("", self.db)
        self.assertNotEqual(active_memory_digest(first), active_memory_digest(both))
        self.assertEqual(active_memory_digest(both), active_memory_digest(reversed(both)))
        save_reviewed_memory("observatory", "A new telescope.", {old: "supersede", 2: "keep"},
                             [old, 2], self.db)
        self.assertNotEqual(active_memory_digest(both), active_memory_digest(search_memories("", self.db)))

    def test_env_example_matches_user_configurable_keys(self):
        example = Path(__file__).resolve().parents[1] / ".env.example"
        self.assertEqual(set(read_dotenv(example)), KEYS)
        for endpoint in ("http://local\nhost:11434", " http://localhost:11434", "http://localhost:11\t434"):
            with self.subTest(endpoint=endpoint), self.assertRaises(ValueError):
                load_runtime_config({"MEMORYLAB_OLLAMA_URL": endpoint})

    def test_interrupted_http_response_is_recoverable(self):
        client = OllamaClient(opener=Mock(side_effect=IncompleteRead(b"partial")))
        with self.assertRaisesRegex(OSError, "incomplete or invalid HTTP"):
            client.embed(["fictional fact"])
