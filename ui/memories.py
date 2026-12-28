"""Memory library, selective review and complete version history."""

from math import ceil

import streamlit as st

from memory_store import get_history
from memory_text import normalize_topic
from ui.memory_review_ui import render_review
from ui.shared import demo_notice, empty_state, memory_record, open_workspace, page_header, read_storage

PAGE_SIZE = 20


def render_records(records, group, empty_title, empty_description):
    if not records:
        empty_state(empty_title, empty_description)
        return
    st.caption(f"{len(records):,} matching memories")
    pages = ceil(len(records) / PAGE_SIZE)
    page = 1
    if pages > 1:
        page = st.selectbox("Page", list(range(1, pages + 1)), key=f"page_{group}_{len(records)}")
    start = (page - 1) * PAGE_SIZE
    for memory in records[start:start + PAGE_SIZE]:
        memory_record(memory)


def render_memories():
    page_header("Memories", "Save things you want to remember, change details when life changes, and revisit earlier versions.")
    ctx = open_workspace()
    demo_notice(ctx.config)
    flash = st.session_state.pop("memory_saved", None)
    if flash:
        st.success(flash)
    history = read_storage(get_history, db_path=ctx.db_path)
    active = [memory for memory in history if memory["active"]]
    topics = {normalize_topic(memory["topic"]) for memory in active}
    a, b, c = st.columns(3)
    a.metric("Current memories", len(active), border=True)
    b.metric("Topics", len(topics), border=True)
    c.metric("Previous versions", len(history) - len(active), border=True)

    intent = st.session_state.pop("memory_entry_intent", None)
    if intent is not None:
        st.session_state["memories_tab"] = intent
    library, review, timeline = st.tabs(["Library", "Add or update", "History"], key="memories_tab", on_change="rerun")
    with library:
        st.subheader("Memory library")
        query = st.text_input("Search by topic", placeholder="Search active topics", key="library_query")
        matching = [row for row in active if normalize_topic(query) in normalize_topic(row["topic"])]
        render_records(matching, "active",
                       "No matching memories" if query.strip() else "No active memories yet",
                       "Try another topic." if query.strip() else "Open Add or update to save your first fact.")
    with review:
        render_review(ctx)
    with timeline:
        st.subheader("Change history")
        st.caption("Replaced memories stay here for reference, but searches only use current memories.")
        filter_by = st.selectbox("Filter history", ["All records", "Active", "Superseded"])
        filtered = history if filter_by == "All records" else [
            row for row in history if bool(row["active"]) == (filter_by == "Active")]
        render_records(filtered, "history", "No records in this view",
                       "Save a memory or change the history filter.")
