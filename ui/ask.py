"""Focused retrieval and grounded answering with explicit request/result states."""

import re
import sqlite3

import streamlit as st

from answer_generator import NO_MEMORY_ANSWER, generate_answer
from memory_store import active_memory_digest, search_memories
from model_validation import MAX_QUESTION_CHARS, validate_text
from ui.shared import (
    Workspace, demo_notice, empty_state, error_feedback, memory_record,
    open_workspace, page_header, read_storage, retrieval_summary,
)


def _request_key(ctx: Workspace, question: str, mode: str, *extra) -> tuple:
    # Include configuration and DB identity so a setting change cannot reuse
    # a previous query's result, even when the visible question is unchanged.
    settings = ctx.config
    return (question.strip(), mode, str(ctx.db_path), settings.retrieval.top_k,
            settings.ollama.base_url, settings.ollama.embedding_model, *extra)


def _search(ctx: Workspace, question: str, mode: str, minimum_score: float):
    question = validate_text(question.strip(), "Question", MAX_QUESTION_CHARS)
    active = search_memories("", db_path=ctx.db_path)
    digest = active_memory_digest(active)
    result = ctx.retrieval.search(question, active, mode=mode, minimum_score=minimum_score) if active else None
    return result, digest


def _snapshot_is_current(ctx: Workspace, digest: str) -> bool:
    current = read_storage(search_memories, "", db_path=ctx.db_path)
    return active_memory_digest(current) == digest


def _results_state(ctx: Workspace, key: str, request: tuple,
                   empty_title: str, empty_description: str, changed_message: str):
    previous = st.session_state.get(key)
    if previous is None:
        empty_state(empty_title, empty_description)
    elif previous.get("request") != request:
        empty_state("Inputs changed", "Run again to refresh the results for these settings.")
    elif "validation" in previous:
        st.error(previous["validation"])
    elif "error" in previous:
        error_feedback(*previous["error"])
    elif not _snapshot_is_current(ctx, previous["digest"]):
        st.warning(changed_message)
    else:
        return previous
    return None


def render_search(ctx: Workspace, mode: str):
    st.subheader("Find related memories")
    st.caption("Ask about something you saved. We show the matching details directly, without making up an answer.")
    question = st.text_area("Ask a question", placeholder="Where are my house keys?",
                            key="search_question", height=100, max_chars=MAX_QUESTION_CHARS)
    request = _request_key(ctx, question, mode)
    if st.button("Find related memories", type="primary"):
        state = {"request": request}
        if not question.strip():
            state["validation"] = "Enter a question before searching."
        else:
            try:
                with st.spinner("Searching active memories…", show_time=True):
                    result, digest = _search(ctx, question, mode, 0)
                state.update(result=result, digest=digest)
            except (ValueError, OSError, sqlite3.Error) as exc:
                state["error"] = ("Memory search failed.", str(exc),
                                  "Check the memory database and local models, or choose keyword retrieval.")
        st.session_state["search_result"] = state
    previous = _results_state(ctx, "search_result", request,
                              "No search results yet", "Enter a question to find related active memories.",
                              "Active memories changed. Search again for current evidence.")
    if previous is None:
        return
    result = previous["result"]
    if result is None:
        empty_state("No active memories", "Add a fact in Memories → Add or update, then search again.")
        return
    retrieval_summary(result)
    if not result.hits:
        empty_state("No matching evidence", "Try a more specific question or switch retrieval methods.")
    for item in result.hits:
        memory_record(item["memory"], score=item["similarity"])


def render_answer(ctx: Workspace, mode: str):
    st.subheader("Ask the local AI")
    st.caption("Requires a running local Ollama model. Check the saved facts alongside the written answer; AI can make mistakes.")
    question = st.text_area("Question for the AI", placeholder="What does my stored information say?",
                            key="answer_question", height=100, max_chars=MAX_QUESTION_CHARS)
    with st.expander("Advanced answer settings"):
        threshold = st.slider(
            "Minimum ranking score", min_value=0.0, max_value=1.0,
            value=ctx.config.retrieval.minimum_score, step=0.05,
            help="A ranking threshold, not a calibrated confidence probability.",
        )
    request = _request_key(ctx, question, mode, threshold, ctx.config.ollama.chat_model)
    if st.button("Generate answer from memory", type="primary"):
        state = {"request": request}
        if not question.strip():
            state["validation"] = "Enter a question before generating an answer."
        else:
            try:
                with st.spinner("Finding relevant memories…", show_time=True):
                    result, digest = _search(ctx, question, mode, threshold)
                answer = None
                if result is not None and result.hits and _snapshot_is_current(ctx, digest):
                    with st.spinner("Generating the answer using local Ollama…", show_time=True):
                        answer = generate_answer(
                            question, [item["memory"] for item in result.hits],
                            model=ctx.config.ollama.chat_model, client=ctx.client)
                state.update(result=result, digest=digest, answer=answer)
            except (OSError, ValueError, sqlite3.Error, TypeError, KeyError) as exc:
                state["error"] = ("Answer generation failed.", str(exc),
                                  f"Start Ollama and verify the installed {ctx.config.ollama.chat_model} and embedding models.")
        st.session_state["answer_result"] = state
    previous = _results_state(ctx, "answer_result", request,
                              "No answer yet", "Ask a question to retrieve evidence and generate a local answer.",
                              "Active memories changed. Generate a new answer using current evidence.")
    if previous is None:
        return
    result = previous["result"]
    if result is None:
        empty_state("No active memories", "Save a relevant fact in Memories before asking a question.")
        return
    retrieval_summary(result)
    if not result.hits:
        empty_state("No evidence meets the threshold", "Try a clearer question, add a relevant memory, or lower the ranking threshold.")
        return
    answer = previous["answer"]
    if answer is None:
        st.warning("Active memories changed during retrieval. Generate again using current evidence.")
        return
    with st.container(border=True):
        st.markdown("**Answer**")
        st.text(answer)
        # String comparison avoids integer-conversion errors on malformed or
        # unreasonably long model-supplied IDs.
        cited_ids = {i.lstrip("0") or "0" for i in re.findall(r"\[M([0-9]+)\]", answer, re.I)}
        evidence_ids = {str(item["memory"]["id"]) for item in result.hits}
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
    page_header("Ask", "Find the latest details you have saved, or ask your local AI to write an answer.")
    ctx = open_workspace()
    demo_notice(ctx.config)
    modes = ("hybrid", "semantic", "keyword")
    with st.expander("Advanced search settings"):
        mode = st.selectbox("Retrieval method", modes, index=modes.index(ctx.config.retrieval.mode),
                            format_func=str.title, key="retrieval_mode")
        st.caption("Hybrid combines semantic and keyword ranking. Keyword search works without Ollama.")
    evidence, answer = st.tabs(["Find memories", "Ask AI"], key="ask_tab", on_change="rerun")
    with evidence:
        render_search(ctx, mode)
    with answer:
        render_answer(ctx, mode)
