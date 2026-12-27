"""Research-only tools kept separate from normal memory updates."""
import json
import sqlite3

import streamlit as st

from memory_ablation import run_memory_comparison
from memory_review import baseline_review_key
from memory_store import active_topic_memories, save_baseline_memory, search_memories
from memory_text import normalize_topic
from model_validation import MAX_TOPIC_CHARS, MAX_FACT_CHARS, MAX_QUESTION_CHARS
from ui.shared import Workspace, demo_notice, empty_state, error_feedback, open_workspace, page_header, read_storage


def render_baseline(ctx: Workspace):
    st.subheader("Research baseline")
    flash = st.session_state.pop("baseline_saved", None)
    if flash:
        st.success(flash)
    st.warning(
        "This research baseline REPLACES ALL active memories with the same topic. "
        "For safer day-to-day updates, open Memories → Add or update (Smart Memory Review), "
        "where you choose exactly which old facts to keep."
    )

    topic = st.text_input(
        "Memory topic",
        placeholder="Example: job", max_chars=MAX_TOPIC_CHARS
    )

    fact = st.text_area(
        "Memory information",
        placeholder="Example: I work as a mechanical engineer.", max_chars=MAX_FACT_CHARS
    )

    # A strong UI confirmation protects against accidentally overwriting ALL
    # active facts under the topic. The baseline itself stays available for
    # reproducible research and is not the recommended human-review path.
    baseline_ids = [
        row["id"] for row in read_storage(active_topic_memories, topic, db_path=ctx.db_path)
    ] if normalize_topic(topic) else []
    baseline_existing = len(baseline_ids)
    demo_bulk_overwrite_blocked = ctx.config.demo_mode and bool(baseline_existing)
    baseline_confirmed = True
    if baseline_existing:
        st.error(
            f"WARNING: {baseline_existing} active memories under this topic "
            "will all become inactive if you use the research baseline."
        )
        if demo_bulk_overwrite_blocked:
            st.error(
                "ISOLATED DEMO SAFEGUARD: bulk replacement is disabled for "
                "existing topics in this demo, even after acknowledgement. "
                "Use Memories → Add or update (Smart Memory Review) to update selected facts."
            )
        confirmation_key = baseline_review_key(topic, fact, baseline_ids)
        baseline_confirmed = st.checkbox(
            "I understand this baseline supersedes EVERY active fact in this "
            "topic, rather than only the facts I select.",
            key="baseline_confirm_" + confirmation_key,
        )
    if st.button(
        "Save using research baseline",
        # Python evaluates 'and' before 'or': either check can disable saving.
        disabled=bool(baseline_existing) and not baseline_confirmed or demo_bulk_overwrite_blocked,
    ):
        try:
            with st.spinner("Saving research baseline…"):
                save_baseline_memory(
                    topic, fact, baseline_ids, confirmed=baseline_confirmed,
                    demo_mode=ctx.config.demo_mode, db_path=ctx.db_path,
                )
        except (ValueError, OSError, sqlite3.Error) as error:
            error_feedback("Memory was not saved.", error, "Review the current topic and confirm the intended change.")
        else:
            st.session_state["baseline_saved"] = "Baseline memory saved. Open Memories → History to see updates."
            st.rerun()


def render_impact(ctx: Workspace):
    st.subheader("Memory Impact Lab")
    st.caption(
        "Experimental: ask the local model the same question with and without "
        "one selected memory. Both conditions call the configured model. This is not "
        "yet a learned retention policy or a formal research benchmark."
    )

    pilot_memories = read_storage(search_memories, "", db_path=ctx.db_path)

    if not pilot_memories:
        empty_state("No active memories", "Add a fictional memory in Memories → Add or update before running this experiment.")
    else:
        pilot_memory = st.selectbox(
            "Select one active test memory",
            pilot_memories,
            format_func=lambda m: f"[M{m['id']}] {m['topic']}: {m['fact'][:90]}",
            key="pilot_memory",
        )

        pilot_question = st.text_input(
            "Question to compare",
            placeholder="What hobby do I enjoy?",
            key="pilot_question", max_chars=MAX_QUESTION_CHARS,
        )

        if st.button("Run with/without-memory experiment", type="primary"):
            st.session_state.pop("memory_pilot_result", None)
            if not pilot_question.strip():
                st.warning("Enter a question to compare.")
            else:
                try:
                    with st.spinner("Running two local model calls..."):
                        st.session_state["memory_pilot_result"] = (
                            run_memory_comparison(
                                pilot_question, pilot_memory, model=ctx.config.ollama.chat_model, client=ctx.client
                            )
                        )
                except Exception as error:
                    error_feedback("Experiment failed.", error, f"Confirm Ollama is running and {ctx.config.ollama.chat_model} is installed.")

        pilot_result = st.session_state.get("memory_pilot_result")

        if not pilot_result:
            empty_state("No comparison yet", "Choose one memory, enter a question, then run both conditions.")
        else:
            if (pilot_result["question"] != pilot_question.strip() or
                    pilot_result["memory"] != {key: pilot_memory[key] for key in ("id", "topic", "fact")}):
                st.info("Showing the previous completed comparison. Run again to use the current selections.")
            st.markdown("**Question**")
            st.text(pilot_result["question"])
            st.caption(
                f"Selected memory [M{pilot_result['memory']['id']}]: "
                f"{pilot_result['memory']['fact']}"
            )

            left, right = st.columns(2)
            with left:
                st.markdown("**Without memory**")
                st.text(pilot_result["without_memory"]["answer"])
                st.caption(
                    "Elapsed: "
                    f"{pilot_result['without_memory']['elapsed_seconds']:.2f}s"
                )
            with right:
                st.markdown("**With memory**")
                st.text(pilot_result["with_memory"]["answer"])
                st.caption(
                    "Elapsed: "
                    f"{pilot_result['with_memory']['elapsed_seconds']:.2f}s"
                )

            st.info(
                "Compare both answers with the known fictional fact. "
                "An answer difference is not proof of improved accuracy; "
                "manually check whether each answer is supported."
            )

            st.download_button(
                "Download pilot result (JSON)",
                data=json.dumps(
                    pilot_result, indent=2, ensure_ascii=False
                ),
                file_name="memorylab_pilot_result.json",
                mime="application/json",
            )
            st.caption(
                "The downloaded JSON contains the question, selected memory, "
                "and answers. Do not publish results with personal data."
            )


def render_experiments():
    page_header("Experiments", "Controlled research tools for comparing model behavior and memory update strategies.")
    ctx = open_workspace()
    demo_notice(ctx.config)
    impact, baseline = st.tabs(["Memory Impact Lab", "Research baseline"], key="experiments_tab", on_change="rerun")
    with impact:
        render_impact(ctx)
    with baseline:
        render_baseline(ctx)
