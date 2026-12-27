"""Regression reproductions from the repository audit. Fictional data only."""

import io
import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from answer_generator import generate_answer
from answer_evidence import generate_extractive_answer
from memory_conflicts import classify_pair
from memory_review import prepare_review_items
from memory_staged import call_local_json
from memory_store import (
    active_topic_memories, get_history, save_reviewed_memory, search_memories,
    setup_database,
)
from runtime_config import load_runtime_config
from scripts import phase13_review, review_signoff
from scripts.evaluate_downstream_memory import load_dataset
from scripts.run_conflict_benchmark import load_cases
from scripts.v1_release_readiness import local_ollama_model_check
from semantic_search import find_similar, get_embeddings, cosine_similarity


class StorageRegressionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db = Path(directory.name) / "memory.sqlite3"
        setup_database(self.db)

    def test_legacy_normalized_topic_participates_in_review(self):
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("INSERT INTO memories(topic,fact,created_at) VALUES(?,?,?)",
                         (" Ｍeeting  room ", "The room is blue.", "old"))
        with self.assertRaisesRegex(ValueError, "Active memories changed"):
            save_reviewed_memory("meeting room", "The room is blue.", {}, [], self.db)
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            save_reviewed_memory("meeting room", "The room is blue.",
                                 {1: "keep"}, [1], self.db)
        self.assertEqual(len(get_history(self.db)), 1)
        self.assertEqual(active_topic_memories("MEETING room", self.db)[0]["topic"],
                         " Ｍeeting  room ")
        save_reviewed_memory("meeting room", "The room is red.", {1: "supersede"}, [1], self.db)
        self.assertEqual([r["fact"] for r in active_topic_memories("meeting room", self.db)],
                         ["The room is red."])

    def test_topic_search_treats_wildcards_as_literal(self):
        save_reviewed_memory("rate 100%", "A percentage.", {}, [], self.db)
        save_reviewed_memory("rate 100x", "An identifier.", {}, [], self.db)
        self.assertEqual([x["topic"] for x in search_memories("%", self.db)], ["rate 100%"])
        self.assertEqual(len(search_memories("RATE", self.db)), 2)

    def test_large_topic_can_be_reviewed_and_saved_without_model(self):
        ids = []
        for i in range(12):
            ids.append(save_reviewed_memory("studio", f"Object {i}.",
                       {mid: "keep" for mid in ids}, ids, self.db))
        records = active_topic_memories("studio", self.db)
        items, failed = prepare_review_items(records, "studio", "New object.", None)
        self.assertFalse(failed)
        self.assertEqual(len(items), 12)
        self.assertTrue(all(x["proposal"]["source"] == "manual" for x in items))
        actions = {row["memory"]["id"]: "keep" for row in items}
        actions[ids[0]] = "supersede"
        save_reviewed_memory("studio", "New object.", actions, ids, self.db)
        self.assertEqual(len(active_topic_memories("studio", self.db)), 12)

    def test_model_outage_does_not_omit_remaining_review_items(self):
        records = [{"id": i, "topic": "studio", "fact": f"Object {i}."} for i in range(4)]
        calls = []
        def offline(*args):
            calls.append(args)
            raise OSError("offline")
        items, failed = prepare_review_items(records, "studio", "Object 3.", offline)
        self.assertTrue(failed)
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(items), 4)
        self.assertEqual(items[-1]["proposal"]["relation"], "duplicate")

    def test_incompatible_database_schema_fails_without_mutating_history(self):
        broken = self.db.with_name("broken.sqlite3")
        with closing(sqlite3.connect(broken)) as conn, conn:
            conn.execute("CREATE TABLE memories(id INTEGER PRIMARY KEY, fact TEXT)")
            conn.execute("INSERT INTO memories(fact) VALUES ('old')")
        with self.assertRaisesRegex(ValueError, "Incompatible"):
            setup_database(broken)
        with closing(sqlite3.connect(broken)) as conn, conn:
            self.assertEqual(conn.execute("SELECT fact FROM memories").fetchone(), ("old",))


class RetrievalRegressionTests(unittest.TestCase):
    def setUp(self):
        self.memories = [{"id": i, "topic": "studio", "fact": str(i)} for i in (1, 2)]

    def test_wrong_embedding_counts_never_drop_evidence(self):
        for response in ([], [[1, 0], [1, 0]], [[1, 0]] * 4):
            with self.subTest(response=response), patch("semantic_search.get_embeddings", return_value=response):
                with self.assertRaisesRegex(ValueError, "wrong number"):
                    find_similar("Question?", self.memories)

    def test_invalid_numeric_vectors_rejected(self):
        for vector in ([], [float("nan"), 0], [float("inf"), 0], ["1", 0], [True, 0], [1]):
            with self.subTest(vector=vector), patch("semantic_search.get_embeddings",
                                                   return_value=[[1, 0], vector, [0, 1]]):
                with self.assertRaises(ValueError):
                    find_similar("Question?", self.memories)

    def test_large_vectors_do_not_overflow(self):
        self.assertAlmostEqual(cosine_similarity([1e308, 1e308], [1e308, 1e308]), 1)

    def test_invalid_embedding_json_root_surfaces_value_error(self):
        with patch("semantic_search.urllib.request.urlopen", return_value=io.BytesIO(b"[]")):
            with self.assertRaisesRegex(ValueError, "invalid embedding response"):
                get_embeddings(["hello"])

    def test_malformed_chat_response_fails_predictably(self):
        for response in (b"[]", b'{"message":null}', b'{"message":{"content":7}}', b"invalid"):
            with self.subTest(response=response), patch("answer_generator.urllib.request.urlopen",
                                                        return_value=io.BytesIO(response)):
                with self.assertRaises(ValueError):
                    generate_answer("Question?", self.memories)

    def test_other_model_paths_handle_null_message(self):
        with patch("memory_conflicts.urllib.request.urlopen", return_value=io.BytesIO(b'{"message":null}')):
            self.assertEqual(classify_pair(self.memories[0], "studio", "new")["relation"], "uncertain")
        with patch("memory_staged.urllib.request.urlopen", return_value=io.BytesIO(b'{"message":null}')):
            with self.assertRaises(ValueError):
                call_local_json("question", {})
        with patch("answer_evidence.urllib.request.urlopen", return_value=io.BytesIO(b'{"message":null}')):
            from answer_generator import NO_MEMORY_ANSWER
            self.assertEqual(generate_extractive_answer("Question?", self.memories), NO_MEMORY_ANSWER)

    def test_excessive_question_is_rejected_without_network(self):
        with patch("answer_generator.urllib.request.urlopen") as request:
            with self.assertRaisesRegex(ValueError, "character limit"):
                generate_answer("q" * 4001, self.memories)
            request.assert_not_called()


class ReviewPersistenceRegressionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "signoff.json"

    def test_stale_phase13_writer_cannot_unlock_frozen_review(self):
        a = phase13_review.load_signoff(self.path, "digest", {"A", "B"})
        b = phase13_review.load_signoff(self.path, "digest", {"A", "B"})
        for cid in ("A", "B"):
            phase13_review.record_decision(a, cid, "supported", "", {"A", "B"})
        phase13_review.lock_signoff(a, {"A", "B"})
        phase13_review.save_signoff(a, self.path)
        original = self.path.read_bytes()
        phase13_review.record_decision(b, "A", "unsupported", "", {"A", "B"})
        with self.assertRaisesRegex(ValueError, "another session"):
            phase13_review.save_signoff(b, self.path)
        self.assertEqual(self.path.read_bytes(), original)
        with self.assertRaisesRegex(ValueError, "locked"):
            phase13_review.save_signoff(a, self.path)

    def test_parallel_first_writers_cannot_both_commit(self):
        barrier = Barrier(2)
        def write(cid):
            doc = phase13_review.load_signoff(self.path, "digest", {"A", "B"})
            phase13_review.record_decision(doc, cid, "supported", "", {"A", "B"})
            barrier.wait(timeout=5)
            try:
                phase13_review.save_signoff(doc, self.path)
                return True
            except ValueError:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(pool.map(write, ("A", "B"))), 1)
        self.assertEqual(len(phase13_review.load_signoff(self.path, "digest", {"A", "B"})["decisions"]), 1)

    def test_legacy_json_and_repeated_save_keep_format(self):
        original = phase13_review.new_signoff("digest")
        self.path.write_text(json.dumps(original), encoding="utf-8")
        loaded = phase13_review.load_signoff(self.path, "digest", {"A", "B"})
        phase13_review.record_decision(loaded, "A", "supported", "", {"A", "B"})
        phase13_review.save_signoff(loaded, self.path)
        phase13_review.record_decision(loaded, "B", "unsupported", "", {"A", "B"})
        phase13_review.save_signoff(loaded, self.path)
        self.assertEqual(len(json.loads(self.path.read_text())["decisions"]), 2)
        self.assertNotIn("fingerprint", self.path.read_text())

    def test_invalid_root_rejected_in_both_review_dashboards(self):
        self.path.write_text("[]")
        with self.assertRaisesRegex(ValueError, "JSON object"):
            phase13_review.load_signoff(self.path, "digest", {"A"})
        with self.assertRaisesRegex(ValueError, "JSON object"):
            review_signoff.load_signoff(self.path, "digest", "sha", "model", {"A"})

    def test_holdout_review_save_rejects_external_change(self):
        state = review_signoff.load_signoff(self.path, "digest", "sha", "model", {"A"})
        review_signoff.save_signoff(state, self.path)
        changed = json.loads(self.path.read_text())
        changed["audit"].append({"case_id": "A", "action": "external edit"})
        self.path.write_text(json.dumps(changed))
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "another session"):
            review_signoff.save_signoff(state, self.path)
        self.assertEqual(self.path.read_bytes(), before)


class ConfigurationRegressionTests(unittest.TestCase):
    def test_demo_toggle_without_isolation_rejected(self):
        with self.assertRaisesRegex(ValueError, "isolated demo"):
            load_runtime_config({"MEMORYLAB_DEMO_MODE": "1"})

    def test_bad_path_and_flag_rejected(self):
        for env in ({"MEMORYLAB_DB_PATH": ""}, {"MEMORYLAB_DB_PATH": ":memory:"},
                    {"MEMORYLAB_DEMO_MODE": "yes"}):
            with self.subTest(env=env), self.assertRaises(ValueError):
                load_runtime_config(env)

    def test_wrong_demo_path_rejected_even_with_temp_dir(self):
        with tempfile.TemporaryDirectory(prefix="memorylab_v1_demo_") as temp:
            with self.assertRaisesRegex(ValueError, "isolated temporary database"):
                load_runtime_config({"MEMORYLAB_DEMO_MODE": "1",
                                     "MEMORYLAB_DEMO_DIR": temp,
                                     "MEMORYLAB_DB_PATH": str(Path(temp) / "live.db")})

    def test_local_model_check_rejects_misleading_tag(self):
        response = {"models": [{"name": "all-minilm-other"}, {"name": "qwen2.5:1.5b"}]}
        with patch("urllib.request.urlopen", return_value=io.BytesIO(json.dumps(response).encode())):
            self.assertFalse(local_ollama_model_check()[0])
        with patch("urllib.request.urlopen", return_value=io.BytesIO(b"[]")):
            self.assertFalse(local_ollama_model_check()[0])


class BenchmarkRegressionTests(unittest.TestCase):
    def test_cross_topic_supersession_rejected_at_validation(self):
        data = {"version": 1, "scenarios": [{
            "id": "S1", "title": "Fictional", "steps": [
                {"id": "old", "topic": "home", "fact": "A", "relation": "initial"},
                {"id": "new", "topic": "work", "fact": "B", "relation": "replaces", "supersede": ["old"]},
            ], "expected_active": ["new"], "checks": [
                {"id": "Q", "question": "What?", "support_steps": ["new"], "expected_phrases": ["B"]}
            ],
        }]}
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "benchmark.json"
            path.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, "normalized topic"):
                load_dataset(path)

    def test_duplicate_conflict_case_ids_rejected(self):
        case = {"id": "X", "expected": "coexists", "topic": "job",
                "old_fact": "A", "new_fact": "B"}
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "benchmark.json"
            path.write_text(json.dumps({"cases": [case, case]}))
            with self.assertRaisesRegex(ValueError, "Repeated benchmark case ID"):
                load_cases(path)


if __name__ == "__main__":
    unittest.main()
