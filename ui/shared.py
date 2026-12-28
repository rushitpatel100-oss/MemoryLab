"""Shared native Streamlit layout and application context."""

from dataclasses import dataclass
from pathlib import Path
import sqlite3
from typing import Callable, TypeVar

import streamlit as st

from memory_store import setup_database
from ollama_client import OllamaClient
from retrieval_service import EmbeddingCache, RetrievalService
from runtime_config import RuntimeConfig, load_runtime_config

STYLE = Path(__file__).with_name("styles.css")
T = TypeVar("T")


@dataclass(frozen=True)
class Workspace:
    config: RuntimeConfig
    client: OllamaClient
    retrieval: RetrievalService

    @property
    def db_path(self):
        return self.config.db_path


def apply_style():
    """Load local, static CSS; no remote fonts, scripts, or assets."""
    st.html(STYLE)


def configure_page(title="MemoryLab"):
    st.set_page_config(page_title=title, layout="wide")
    apply_style()


def page_header(title: str, description: str):
    st.title(title)
    st.caption(description)


def empty_state(title: str, next_step: str):
    with st.container(border=True):
        st.markdown(f"**{title}**")
        st.caption(next_step)


def error_feedback(message: str, error: Exception | str, recovery: str):
    st.error(message)
    st.caption(recovery)
    with st.expander("Technical details"):
        st.text(str(error))


def read_storage(reader: Callable[..., T], *args, **kwargs) -> T:
    """A database failure is not an empty result."""
    try:
        return reader(*args, **kwargs)
    except (OSError, ValueError, sqlite3.Error) as exc:
        error_feedback("Unable to read the memory database.", exc,
                       "Check the database permissions and configuration, then retry.")
        st.stop()


def open_workspace() -> Workspace:
    try:
        config = load_runtime_config()
        setup_database(config.db_path)
        client = OllamaClient(config.ollama)
        return Workspace(config, client, RetrievalService(
            client, cache=EmbeddingCache(config.db_path), settings=config.retrieval))
    except (OSError, ValueError, sqlite3.Error) as exc:
        error_feedback("Memory workspace could not start.", exc,
                       "Check .env and the database path. Preserve a backup before migrating.")
        st.stop()


def demo_notice(config: RuntimeConfig):
    if config.demo_mode:
        st.info("ISOLATED DEMO MODE · Use fictional examples. Changes are saved only in the temporary demo database.")


def memory_record(memory: dict, *, score: float | None = None):
    """Display stored/model-supplied text without rendering it as Markdown or HTML."""
    with st.container(border=True):
        topic = str(memory["topic"])
        fact = str(memory["fact"])
        status = "Active" if memory.get("active", True) else "Superseded"
        st.text(f"{topic} · M{memory['id']}")
        st.text(fact)
        details = [status]
        if score is not None:
            details.append(f"Match score {score:.3f}")
        if memory.get("created_at"):
            details.append(str(memory["created_at"])[:10])
        st.caption(" · ".join(details))


def retrieval_summary(result):
    count = len(result.hits)
    st.caption(f"Found {count} matching memor" + ("y" if count == 1 else "ies"))
    with st.expander("Search details"):
        st.caption(f"{result.mode.title()} · {result.candidates} candidates · "
                   f"{result.cache_hits} cached · {result.embedded_memories} embedded · "
                   f"{result.elapsed_ms:.0f} ms")
    if result.fallback_reason:
        st.warning("AI-assisted search is unavailable. Showing keyword matches instead.")
        with st.expander("Fallback details"):
            st.text(result.fallback_reason)
