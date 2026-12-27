"""Additive, transactional schema migrations for MemoryLab's local SQLite DB."""
import sqlite3

CURRENT_SCHEMA_VERSION = 2

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    topic TEXT NOT NULL,
    fact TEXT NOT NULL,
    created_at TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1
)
"""
REQUIRED_COLUMNS = {"id", "topic", "fact", "created_at", "active"}
CACHE_SQL = """
CREATE TABLE IF NOT EXISTS memory_embeddings (
    memory_id INTEGER NOT NULL REFERENCES memories(id) ON DELETE CASCADE,
    model_key TEXT NOT NULL,
    text_hash TEXT NOT NULL,
    vector_json TEXT NOT NULL,
    PRIMARY KEY(memory_id, model_key)
)
"""


def migrate(conn: sqlite3.Connection) -> None:
    """Preserve identifiers, facts, timestamps and historical active flags."""
    conn.execute("BEGIN IMMEDIATE")
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version > CURRENT_SCHEMA_VERSION:
        raise ValueError("Database schema is newer than this MemoryLab version.")
    conn.execute(SCHEMA_SQL)
    columns = {row[1]: row for row in conn.execute("PRAGMA table_info(memories)")}
    if not REQUIRED_COLUMNS.issubset(columns) or columns["id"][5] != 1:
        raise ValueError("Incompatible memory database schema. Back up the database before migration.")
    # Indexes are additive and usable by the existing active/history queries.
    conn.execute("CREATE INDEX IF NOT EXISTS idx_memory_active ON memories(active,id)")
    conn.execute(CACHE_SQL)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_embedding_model ON memory_embeddings(model_key)")
    conn.execute(f"PRAGMA user_version={CURRENT_SCHEMA_VERSION}")
