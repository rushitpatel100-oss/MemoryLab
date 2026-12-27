"""SQLite memory operations; no UI or model dependencies."""

import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from collections.abc import Iterable, Mapping
import hashlib
import json

from memory_text import is_same_stored_fact, normalize_topic
from model_validation import MAX_TOPIC_CHARS, MAX_FACT_CHARS, validate_text

from database_schema import migrate


def connect(db_path):
    conn = sqlite3.connect(db_path, timeout=10)
    conn.execute("PRAGMA foreign_keys=ON")
    conn.row_factory = sqlite3.Row
    # Match historical topic spellings without rewriting existing history.
    conn.create_function("topic_key", 1, normalize_topic, deterministic=True)
    return conn


def setup_database(db_path):
    """Initialize new stores; fail clearly on incompatible existing schemas."""
    with closing(connect(db_path)) as conn, conn:
        migrate(conn)


def validate_memory_input(topic: str, fact: str) -> tuple[str, str]:
    """Apply the same limits used by retrieval before accepting a write."""
    if not isinstance(topic, str) or not isinstance(fact, str):
        raise ValueError("Topic and fact must be text.")
    topic, fact = normalize_topic(topic), fact.strip()
    if not topic or not fact:
        raise ValueError("Topic and fact must not be blank.")
    validate_text(topic, "Memory topic", MAX_TOPIC_CHARS)
    validate_text(fact, "Memory fact", MAX_FACT_CHARS)
    return topic, fact


def _validated_ids(ids: Iterable[int]) -> set[int]:
    try:
        expected = list(ids)
    except TypeError as exc:
        raise ValueError("Expected memory IDs must be iterable.") from exc
    if any(type(mid) is not int or mid < 1 for mid in expected):
        raise ValueError("Memory IDs must be positive integers.")
    if len(set(expected)) != len(expected):
        raise ValueError("Repeated IDs in review.")
    return set(expected)


def _active_topic_rows(conn, topic):
    return conn.execute(
        "SELECT * FROM memories WHERE active=1 AND topic_key(topic)=? ORDER BY id DESC",
        (topic,),
    ).fetchall()


def active_topic_memories(topic: str, db_path="memorylab.db") -> list[dict]:
    if not isinstance(topic, str):
        raise ValueError("Topic must be text.")
    topic = normalize_topic(topic)
    with closing(connect(db_path)) as conn:
        return [dict(row) for row in _active_topic_rows(conn, topic)]


def search_memories(topic: str, db_path="memorylab.db") -> list[dict]:
    """Literal partial topic search; an empty query returns all active rows."""
    if not isinstance(topic, str):
        raise ValueError("Topic must be text.")
    query = normalize_topic(topic)
    with closing(connect(db_path)) as conn:
        rows = conn.execute(
            "SELECT * FROM memories WHERE active=1 "
            "AND (?='' OR instr(topic_key(topic), ?) > 0) ORDER BY id DESC",
            (query, query),
        )
        return [dict(row) for row in rows]


def active_memory_digest(records: Iterable[Mapping]) -> str:
    """Stable fingerprint of the complete candidate set, including empty sets.

    Comparing only returned hits misses new candidates and empty-result changes.
    Sort by ID so display order does not affect the digest.
    """
    payload = sorted((row["id"], row["topic"], row["fact"], row["created_at"])
                     for row in records)
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False,
                                     separators=(",", ":")).encode("utf-8")).hexdigest()


def get_history(db_path="memorylab.db") -> list[dict]:
    with closing(connect(db_path)) as conn:
        return [dict(row) for row in conn.execute("SELECT * FROM memories ORDER BY id DESC")]


def _require_current_review(existing, expected):
    if {row["id"] for row in existing} != expected:
        raise ValueError("Active memories changed; please review again.")


def _prune_inactive_embeddings(conn):
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='memory_embeddings'").fetchone():
        conn.execute("DELETE FROM memory_embeddings WHERE memory_id IN (SELECT id FROM memories WHERE active=0)")


def _insert(conn, topic, fact):
    cursor = conn.execute(
        "INSERT INTO memories (topic, fact, created_at, active) VALUES (?, ?, ?, 1)",
        (topic, fact, datetime.now(timezone.utc).isoformat()),
    )
    return cursor.lastrowid


def save_baseline_memory(topic: str, fact: str, expected_ids: Iterable[int], *,
                         confirmed: bool = False, demo_mode: bool = False,
                         db_path="memorylab.db") -> int:
    """Research baseline: require confirmation of the exact active row set."""
    topic, fact = validate_memory_input(topic, fact)
    expected = _validated_ids(expected_ids)
    with closing(connect(db_path)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = _active_topic_rows(conn, topic)
        _require_current_review(existing, expected)
        if existing and demo_mode:
            raise ValueError("The isolated demo cannot bulk-replace existing facts.")
        if existing and confirmed is not True:
            raise ValueError("Explicit confirmation is required before bulk supersession.")
        conn.executemany("UPDATE memories SET active=0 WHERE id=?",
                         [(row["id"],) for row in existing])
        _prune_inactive_embeddings(conn)
        return _insert(conn, topic, fact)


def save_reviewed_memory(topic: str, fact: str, decisions: Mapping[int, str],
                         expected_ids: Iterable[int], db_path="memorylab.db") -> int:
    """Preserve non-superseded facts and reject reviews made on stale data."""
    topic, fact = validate_memory_input(topic, fact)
    expected = _validated_ids(expected_ids)
    if (not isinstance(decisions, Mapping) or any(type(mid) is not int for mid in decisions)
            or set(decisions) != expected):
        raise ValueError("Every previously reviewed memory needs a decision.")
    if any(x not in ("keep", "supersede") for x in decisions.values()):
        raise ValueError("Invalid save decision.")

    with closing(connect(db_path)) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = _active_topic_rows(conn, topic)
        _require_current_review(existing, expected)
        # Reject duplicates before superseding anything, including historical
        # whitespace and Unicode variants; a failed write rolls back as a unit.
        for row in existing:
            if is_same_stored_fact(row["topic"], row["fact"], topic, fact):
                raise ValueError(f"Duplicate of active memory M{row['id']}; nothing was saved.")
        conn.executemany(
            "UPDATE memories SET active=0 WHERE id=? AND active=1",
            [(mid,) for mid, action in decisions.items() if action == "supersede"],
        )
        _prune_inactive_embeddings(conn)
        return _insert(conn, topic, fact)
