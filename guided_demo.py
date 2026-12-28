"""A repeatable, fictional memory lifecycle using a disposable SQLite store."""

from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from memory_store import get_history, save_reviewed_memory, search_memories, setup_database
from retrieval_service import RetrievalService

TOPIC = "house keys"
ORIGINAL = "My house keys are on the kitchen counter."
DETAIL = "My house keys have a blue keyring."
UPDATED = "My house keys are in the hallway drawer."
QUESTION = "Where are my house keys?"
LAST_STEP = 3


@dataclass(frozen=True)
class ExampleMemory:
    fact: str
    current: bool


@dataclass(frozen=True)
class DemoSnapshot:
    memories: tuple[ExampleMemory, ...]
    matches: tuple[str, ...]


def build_demo(step: int) -> DemoSnapshot:
    """Rebuild the selected step with real storage and offline retrieval.

    No workspace configuration, personal database, or model is accessed.
    """
    if type(step) is not int or not 0 <= step <= LAST_STEP:
        raise ValueError("Invalid demo step.")
    if step == 0:
        return DemoSnapshot((), ())
    with TemporaryDirectory(prefix="memorylab-example-") as directory:
        db = Path(directory) / "example.db"
        setup_database(db)
        original_id = save_reviewed_memory(TOPIC, ORIGINAL, {}, [], db)
        detail_id = save_reviewed_memory(TOPIC, DETAIL, {original_id: "keep"}, [original_id], db)
        if step >= 2:
            save_reviewed_memory(TOPIC, UPDATED, {original_id: "supersede", detail_id: "keep"},
                                 [original_id, detail_id], db)
        memories = tuple(ExampleMemory(row["fact"], bool(row["active"])) for row in get_history(db))
        matches = ()
        if step == LAST_STEP:
            result = RetrievalService(None).search(
                QUESTION, search_memories("", db), mode="keyword", minimum_score=0)
            matches = tuple(hit["memory"]["fact"] for hit in result.hits)
        return DemoSnapshot(memories, matches)
