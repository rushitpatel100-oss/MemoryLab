"""Focused retrieval and grounded answering with explicit request/result states."""

import re
import sqlite3

import streamlit as st

from answer_generator import NO_MEMORY_ANSWER, generate_answer
from memory_store import search_memories
from ui.shared import (
    Workspace, demo_notice, empty_state, error_feedback, memory_record,
    open_workspace, page_header, read_storage, retrieval_summary,
)


def _search(ctx: Workspace, question: str, mode: str, minimum_score: float):
    active = search_memories("", db_path=ctx.db_path)
    if not active:
        return None
    return ctx.retrieval.search(question, active, mode=mode, minimum_score=minimum_score)


def _snapshot_is_current(ctx: Workspace, result) -> bool:
    current = {row["id"]: row for row in read_storage(search_memories, "", db_path=ctx.db_path)}
    return all(current.get(item["memory"]["id"]) == item["memory"] for item in result.hits)


def _results_state(key: str, request: tuple):
    previous = st.session_state.get(key)
    if previous is not None and previous["request"] != request:
        empty_state("Inputs changed", "Run again to refresh the results for these settings.")
        return None
    return previous


def render_search(ctx: Workspace, mode: str):
    st.subheader("Find related memories")
    st.caption("Search active memories without generating a model answer.")
    question = st.text_area("Ask a question", placeholder="Where is the telescope?", key="search_question", height=100)
    request = (question.strip(), mode)
    if st.button("Find related memories", type="primary"):
        st.session_state.pop("search_result", None)
        if not question.strip():
            st.error("Enter a question before searching.")
        else:
            try:
                with st.spinner("Searching active memories…", show_time=True):
                    result = _search(ctx, question, mode, 0)
                st.session_state["search_result"] = {"request": request, "result": result}
            except (ValueError, OSError, sqlite3.Error) as exc:
                error_feedback("Memory search failed.", exc, "Check Ollama and the embedding model, or choose keyword retrieval.")
    previous = _results_state("search_result", request)
    if previous is None:
        if "search_result" not in st.session_state:
            empty_state("No search results yet", "Enter a question to find related active memories.")
        return
    result = previous["result"]
    if result is None:
        empty_state("No active memories", "Add a fact in Memories → Add or update, then search again.")
        return
    if not _snapshot_is_current(ctx, result):
        st.warning("The matching memories changed. Search again for current evidence.")
        return
    retrieval_summary(result)
    if not result.hits:
        empty_state("No matching evidence", "Try a more specific question or switch retrieval methods.")
    for item in result.hits:
        memory_record(item["memory"], score=item["similarity"])


def render_answer(ctx: Workspace, mode: str):
    st.subheader("Generate an evidence-grounded answer")
    st.caption("The configured local chat model uses retrieved facts. Inspect the evidence; generated claims may still be incorrect.")
    question = st.text_area("Question for the AI", placeholder="What does my stored information say?", key="answer_question", height=100)
    threshold = st.slider(
        "Minimum ranking score", min_value=0.0, max_value=1.0,
        value=ctx.config.retrieval.minimum_score, step=0.05,
        help="A ranking threshold, not a calibrated confidence probability.",
    )
    request = (question.strip(), mode, threshold)
    if st.button("Generate answer from memory", type="primary"):
        st.session_state.pop("answer_result", None)
        if not question.strip():
            st.error("Enter a question before generating an answer.")
        else:
            try:
                with st.spinner("Finding relevant memories…", show_time=True):
                    result = _search(ctx, question, mode, threshold)
                answer = None
                if result is not None and result.hits:
                    if not _snapshot_is_current(ctx, result):
                        st.warning("The selected memories changed. Try again before generating an answer.")
                        return
                    with st.spinner("Generating the answer using local Ollama…", show_time=True):
                        answer = generate_answer(
                            question, [item["memory"] for item in result.hits],
                            model=ctx.config.ollama.chat_model, client=ctx.client)
                st.session_state["answer_result"] = {"request": request, "result": result, "answer": answer}
            except (OSError, ValueError, sqlite3.Error, TypeError, KeyError) as exc:
                error_feedback("Answer generation failed.", exc,
                               f"Start Ollama and verify the installed {ctx.config.ollama.chat_model} and embedding models.")
    previous = _results_state("answer_result", request)
    if previous is None:
        if "answer_result" not in st.session_state:
            empty_state("No answer yet", "Ask a question to retrieve evidence and generate a local answer.")
        return
    result = previous["result"]
    if result is None:
        empty_state("No active memories", "Save a relevant fact in Memories before asking a question.")
        return
    if not _snapshot_is_current(ctx, result):
        st.warning("The selected evidence changed. Generate a new answer using current memories.")
        return
    retrieval_summary(result)
    if not result.hits:
        empty_state("No evidence meets the threshold", "Try a clearer question, add a relevant memory, or lower the ranking threshold.")
        return
    answer = previous["answer"]
    if answer is None:
        return
    with st.container(border=True):
        st.markdown("**Answer**")
        st.text(answer)
        cited_ids = {int(i) for i in re.findall(r"\[M(\d+)\]", answer, re.I)}
        evidence_ids = {item["memory"]["id"] for item in result.hits}
        if answer.strip().casefold() == NO_MEMORY_ANSWER.casefold():
            st.info("The model abstained. Inspect the evidence or add a relevant fact.")
        elif not cited_ids or not cited_ids.issubset(evidence_ids):
            st.warning("Citation check: missing or invalid memory IDs. Verify the answer against the evidence.")
        else:
            st.caption("Cited IDs are present in the retrieved set. This does not verify factual support.")
    st.subheader("Retrieved evidence")
    for item in result.hits:
        memory_record(item["memory"], score=item["similarity"])


def render_ask():
    page_header("Ask", "Retrieve evidence and generate answers using active local memories.")
    ctx = open_workspace()
    demo_notice(ctx.config)
    modes = ("hybrid", "semantic", "keyword")
    mode = st.selectbox("Retrieval method", modes, index=modes.index(ctx.config.retrieval.mode),
                        format_func=str.title, key="retrieval_mode")
    st.caption("Hybrid combines semantic and keyword ranking. Keyword search works without Ollama.")
    evidence, answer = st.tabs(["Find evidence", "Generate answer"])
    with evidence:
        render_search(ctx, mode)
    with answer:
        render_answer(ctx, mode)
