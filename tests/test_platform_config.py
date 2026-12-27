"""Configuration, migrations, backup and cache regression coverage."""
import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from database_schema import CURRENT_SCHEMA_VERSION
from memory_store import setup_database, get_history, save_reviewed_memory
from ollama_client import OllamaClient, canonical_tag
from runtime_config import load_runtime_config, OllamaSettings
from scripts.migrate_database import backup_database
from retrieval_service import EmbeddingCache, RetrievalService
from runtime_config import RetrievalSettings


class ConfigTests(unittest.TestCase):
    def test_dotenv_and_process_precedence(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / ".env"
            path.write_text("MEMORYLAB_TOP_K=5\nMEMORYLAB_CHAT_MODEL='local:small'\n")
            cfg = load_runtime_config({"MEMORYLAB_TOP_K": "2"}, dotenv_path=path)
            self.assertEqual(cfg.retrieval.top_k, 2)
            self.assertEqual(cfg.ollama.chat_model, "local:small")

    def test_invalid_settings_fail_at_startup(self):
        for env in ({"MEMORYLAB_OLLAMA_URL": "https://example.org"},
                    {"MEMORYLAB_OLLAMA_URL": "http://localhost:11434/path"},
                    {"MEMORYLAB_MIN_SCORE": "nan"}, {"MEMORYLAB_TOP_K": "0"},
                    {"MEMORYLAB_EMBED_BATCH": "300"}, {"MEMORYLAB_CHAT_TIMEOUT": "abc"},
                    {"MEMORYLAB_CHAT_MODEL": "with spaces"}, {"MEMORYLAB_RETRIEVAL_MODE": "other"}):
            with self.subTest(env=env), self.assertRaises(ValueError):
                load_runtime_config(env)

    def test_local_ipv6_and_tag_identity(self):
        self.assertEqual(load_runtime_config({"MEMORYLAB_OLLAMA_URL": "http://[::1]:11434/"}).ollama.base_url,
                         "http://[::1]:11434")
        self.assertEqual(canonical_tag("org/model"), "org/model:latest")

    def test_client_uses_config_and_fingerprint_changes_with_model_digest(self):
        observed = []
        digest = ["digest-a"]
        def opener(req, timeout):
            observed.append((req.full_url, timeout))
            return io.BytesIO(json.dumps({"models":[{"name":"all-minilm:latest","digest":digest[0]}]}).encode())
        client = OllamaClient(OllamaSettings(base_url="http://127.0.0.1:12345"), opener=opener)
        first = client.embedding_fingerprint()
        digest[0] = "digest-b"
        self.assertNotEqual(first, client.embedding_fingerprint())
        self.assertEqual(observed[0], ("http://127.0.0.1:12345/api/tags", 6))


class MigrationTests(unittest.TestCase):
    def test_existing_db_migration_idempotent_and_backup_unchanged(self):
        with tempfile.TemporaryDirectory() as temp:
            db = Path(temp) / "legacy.db"
            backup = Path(temp) / "backup.db"
            with closing(sqlite3.connect(db)) as conn, conn:
                conn.execute("CREATE TABLE memories(id INTEGER PRIMARY KEY AUTOINCREMENT,topic TEXT,fact TEXT,created_at TEXT,active INTEGER)")
                conn.execute("INSERT INTO memories VALUES(7,'Old  Topic','Old fact','old-time',0)")
                conn.execute("INSERT INTO memories VALUES(8,'Old  Topic','Current fact','new-time',1)")
            before = get_history(db)
            backup_database(db, backup)
            setup_database(db)
            setup_database(db)
            self.assertEqual(get_history(db), before)
            self.assertEqual(get_history(backup), before)
            with closing(sqlite3.connect(db)) as conn:
                self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], CURRENT_SCHEMA_VERSION)
                self.assertEqual(conn.execute("SELECT count(*) FROM memory_embeddings").fetchone()[0], 0)
            with self.assertRaises(FileExistsError):
                backup_database(db, backup)

    def test_newer_schema_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            db = Path(temp) / "future.db"
            with closing(sqlite3.connect(db)) as conn, conn:
                conn.execute("PRAGMA user_version=999")
            with self.assertRaisesRegex(ValueError, "newer"):
                setup_database(db)


class FakeClient:
    def __init__(self):
        self.key = "model-a"
        self.inputs = 0
        self.calls = []
    def embedding_fingerprint(self):
        return self.key
    def embed(self, texts):
        self.inputs += len(texts)
        self.calls.append(len(texts))
        return {"embeddings": [[1, 0] if "telescope" in t else [0, 1] for t in texts]}


class CacheTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / "cache.db"
        setup_database(self.db)
        first = save_reviewed_memory("equipment", "A telescope.", {}, [], self.db)
        save_reviewed_memory("equipment", "A microscope.", {first:"keep"}, [first], self.db)
        self.client = FakeClient()
        self.engine = RetrievalService(self.client, cache=EmbeddingCache(self.db),
                                       settings=RetrievalSettings(batch_size=1))
    def active(self):
        return [r for r in get_history(self.db) if r["active"]]

    def test_warm_query_only_reembeds_question_and_uses_correct_id(self):
        cold = self.engine.search("Where is telescope?", self.active())
        warm = self.engine.search("Where is telescope?", self.active())
        self.assertEqual(cold.embedded_memories, 2)
        self.assertEqual(warm.cache_hits, 2)
        self.assertEqual(warm.embedded_memories, 0)
        self.assertEqual(self.client.calls, [1,1,1,1])
        self.assertEqual(cold.hits[0]["memory"]["id"], warm.hits[0]["memory"]["id"])

    def test_model_change_invalidates_cache(self):
        self.engine.search("telescope", self.active())
        self.client.key = "model-b"
        self.assertEqual(self.engine.search("telescope", self.active()).embedded_memories, 2)

    def test_fact_change_and_supersession_invalidate_and_prune(self):
        self.engine.search("telescope", self.active())
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("UPDATE memories SET fact='A different telescope.' WHERE id=1")
        self.assertEqual(self.engine.search("telescope", self.active()).embedded_memories, 1)
        save_reviewed_memory("equipment", "New telescope.", {1:"supersede",2:"keep"}, [1,2], self.db)
        self.assertEqual(self.engine.search("telescope", self.active()).embedded_memories, 1)
        with closing(sqlite3.connect(self.db)) as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM memory_embeddings WHERE memory_id=1").fetchone()[0], 0)

    def test_corrupt_vector_rebuilt(self):
        self.engine.search("telescope", self.active())
        with closing(sqlite3.connect(self.db)) as conn, conn:
            conn.execute("UPDATE memory_embeddings SET vector_json='[]' WHERE memory_id=1")
        self.assertEqual(self.engine.search("telescope", self.active()).embedded_memories, 1)

    def test_keyword_and_explicit_fallback(self):
        self.client.embedding_fingerprint = lambda: (_ for _ in ()).throw(OSError("offline"))
        result = self.engine.search("telescope", self.active(), mode="hybrid")
        self.assertEqual(result.mode, "keyword")
        self.assertIn("offline", result.fallback_reason)
        self.assertEqual(result.hits[0]["memory"]["id"], 1)
        with self.assertRaises(OSError):
            self.engine.search("telescope", self.active(), mode="semantic")
        direct = self.engine.search("telescope", self.active(), mode="keyword")
        self.assertEqual(direct.hits[0]["memory"]["id"], 1)
        self.assertIsNone(direct.fallback_reason)
