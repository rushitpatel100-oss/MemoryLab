import json
import re
import sqlite3
from functools import partial

import streamlit as st

from memory_store import (
    active_topic_memories, get_history, save_baseline_memory,
    save_reviewed_memory, search_memories, setup_database,
)
from memory_text import normalize_topic, is_same_stored_fact
from memory_review import baseline_review_key, prepare_review_items
from runtime_config import load_runtime_config
from ollama_client import OllamaClient
from retrieval_service import EmbeddingCache, RetrievalService

st.set_page_config(
    page_title="MemoryLab",
    page_icon="🧠",
    layout="wide"
)

try:
    config = load_runtime_config()
    DB_NAME = config.db_path
    setup_database(DB_NAME)
    client = OllamaClient(config.ollama)
    retrieval = RetrievalService(client, cache=EmbeddingCache(DB_NAME), settings=config.retrieval)
except (OSError, ValueError, sqlite3.Error) as error:
    st.error(f"Cannot open the memory database: {error}")
    st.info("Check your database path and permissions. Back up existing data before changing its schema.")
    st.stop()

# Bind every storage operation to the validated database for this session.
search_memories = partial(search_memories, db_path=DB_NAME)
get_history = partial(get_history, db_path=DB_NAME)
active_topic_memories = partial(active_topic_memories, db_path=DB_NAME)


def read_memories(reader, *args):
    """Stop this rerun on a storage error rather than treating failure as empty data."""
    try:
        return reader(*args)
    except (OSError, ValueError, sqlite3.Error) as exc:
        st.error(f"Could not read memories: {exc}")
        st.stop()

st.title("🧠 MemoryLab")
st.caption("Local memory, evidence-grounded answers and human-controlled updates.")
st.sidebar.caption("Memory workspace · Evaluation Studio is available in the page menu.")

if config.demo_mode:
    st.info(
        "ISOLATED DEMO MODE: Your test facts are saved only in a temporary "
        "SQLite database and removed when the demo launcher closes. "
        "Use fictional examples. Your usual memorylab.db is untouched."
    )

st.subheader("1. Add a memory (research baseline)")
st.warning(
    "This research baseline REPLACES ALL active memories with the same topic. "
    "For safer day-to-day updates, use section 7, Smart Memory Review, "
    "where you choose exactly which old facts to keep."
)

topic = st.text_input(
    "Memory topic",
    placeholder="Example: job"
)

fact = st.text_area(
    "Memory information",
    placeholder="Example: I work as a mechanical engineer."
)

# A strong UI confirmation protects against accidentally overwriting ALL
# active facts under the topic. The baseline itself stays available for
# reproducible research and is not the recommended human-review path.
baseline_ids = [
    row["id"] for row in read_memories(active_topic_memories, topic)
] if normalize_topic(topic) else []
baseline_existing = len(baseline_ids)
demo_bulk_overwrite_blocked = config.demo_mode and bool(baseline_existing)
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
            "Use Section 7: Smart Memory Review to update selected facts."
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
        save_baseline_memory(
            topic, fact, baseline_ids, confirmed=baseline_confirmed,
            demo_mode=config.demo_mode, db_path=DB_NAME,
        )
    except (ValueError, OSError, sqlite3.Error) as error:
        st.error(f"Memory was not saved: {error}")
    else:
        st.success("Baseline memory saved. Review the memory history to see updates.")

st.divider()

st.subheader("2. Search active memories")

query = st.text_input(
    "Search by topic",
    placeholder="Example: job"
)

if st.button("Search"):
    results = read_memories(search_memories, query)

    if results:
        for memory in results:
            st.info(f"{memory['topic']}: {memory['fact']}")
    else:
        st.warning("No active memories found.")

st.divider()

st.subheader("3. Memory history")

if st.button("Show all memories"):
    history = read_memories(get_history)

    if not history:
        st.write("No memories saved yet.")

    for memory in history:
        status = "Active" if memory["active"] else "Superseded"
        st.write(f"**{memory['topic']}** — {memory['fact']}")
        st.caption(
            f"Status: {status} | Saved: {memory['created_at']}"
        )

# Semantic search feature

st.divider()

st.subheader("4. Memory search")
st.caption("Hybrid combines semantic similarity and keyword overlap. Scores are ranking heuristics, not probabilities.")
modes = ("hybrid", "semantic", "keyword")
retrieval_mode = st.selectbox("Retrieval method", modes,
                              index=modes.index(config.retrieval.mode), key="retrieval_mode")
question = st.text_input("Ask a question", placeholder="What is my profession?")

def show_retrieval_stats(result):
    st.caption(f"{result.mode.title()} · {result.candidates} candidates · "
               f"{result.cache_hits} cached · {result.embedded_memories} embedded · "
               f"{result.elapsed_ms:.0f} ms")
    if result.fallback_reason:
        st.warning("Semantic search unavailable; using keyword search only: " + result.fallback_reason)

if st.button("Find related memories"):
    if not question.strip():
        st.warning("Please enter a question.")
    else:
        active_memories = read_memories(search_memories, "")
        if not active_memories:
            st.info("No active memories found.")
        else:
            try:
                with st.spinner("Searching local memories…"):
                    result = retrieval.search(question, active_memories, mode=retrieval_mode, minimum_score=0)
                show_retrieval_stats(result)
                if not result.hits:
                    st.info("No memories matched your question.")
                for item in result.hits:
                    st.write(item["memory"]["fact"])
                    st.caption(f"[M{item['memory']['id']}] · Ranking score: {item['similarity']:.3f}")
            except (ValueError, OSError, sqlite3.Error) as error:
                st.error(f"Memory search failed: {error}")
                st.info("Check local Ollama and your embedding model, or use keyword search.")

# Grounded answer generation (Version 3)
from answer_generator import NO_MEMORY_ANSWER, generate_answer

st.divider()

st.subheader("5. Ask MemoryLab")
st.caption(
    "Answers use active memories and a local Qwen model. "
    "Similarity is a retrieval score, not a confidence percentage."
)

answer_question = st.text_input(
    "Question for the AI",
    placeholder="What is my profession?",
    key="answer_question",
)

minimum_score = st.slider(
    "Minimum memory similarity (experimental)",
    min_value=0.0,
    max_value=1.0,
    value=config.retrieval.minimum_score,
    step=0.05,
    help=(
        "Higher values exclude more memories. This is a heuristic "
        "threshold, not a calibrated probability."
    ),
)

if st.button("Generate answer from memory"):
    if not answer_question.strip():
        st.warning("Please enter a question.")
    else:
        active_memories = read_memories(search_memories, "")

        if not active_memories:
            st.info(
                "No active memories yet. Add a test memory in section 1."
            )
        else:
            try:
                with st.spinner("Finding relevant memories..."):
                    result = retrieval.search(answer_question, active_memories,
                                              mode=retrieval_mode, minimum_score=minimum_score)
                    selected = result.hits
                show_retrieval_stats(result)

                if not selected:
                    st.info(
                        "No memories met the similarity threshold. "
                        "Try a clearer question, add a relevant memory, "
                        "or lower the threshold."
                    )
                else:
                    current = {m["id"]: m for m in read_memories(search_memories, "")}
                    if any(current.get(item["memory"]["id"]) != item["memory"] for item in selected):
                        st.warning("The selected memories changed. Search again before generating an answer.")
                        st.stop()
                    with st.spinner("Generating with local model..."):
                        answer = generate_answer(
                            answer_question,
                            [item["memory"] for item in selected],
                            model=config.ollama.chat_model, client=client,
                        )

                    st.text(answer)
                    cited_ids = {int(i) for i in re.findall(r"\[M(\d+)\]", answer, re.I)}
                    evidence_ids = {item["memory"]["id"] for item in selected}
                    if answer.strip().casefold() != NO_MEMORY_ANSWER.casefold() and (
                        not cited_ids or not cited_ids.issubset(evidence_ids)
                    ):
                        st.warning("Citation check: missing or invalid memory IDs. Verify the answer against the evidence.")

                    with st.expander("See retrieved memory evidence"):
                        for item in selected:
                            memory = item["memory"]
                            st.write(
                                f"[M{memory['id']}] "
                                f"{memory['topic']}: {memory['fact']}"
                            )
                            st.caption(
                                "Similarity score: "
                                f"{item['similarity']:.3f}"
                            )
            except Exception as error:
                st.error(f"Answer generation failed: {error}")
                st.info(
                    f"Check Ollama and installed models: {config.ollama.embedding_model}, "
                    f"{config.ollama.chat_model} (run ollama list)."
                )

# Controlled memory-impact pilot (Version 4, phase 1)
from memory_ablation import run_memory_comparison

st.divider()

st.subheader("6. Memory Impact Lab")
st.caption(
    "Experimental: ask local Qwen the same question with and without "
    "one selected memory. Both conditions call Qwen. This is not "
    "yet a learned retention policy or a formal research benchmark."
)

pilot_memories = read_memories(search_memories, "")

if not pilot_memories:
    st.info("Add a fictional test memory in section 1 to run this pilot.")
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
        key="pilot_question",
    )

    if st.button("Run with/without-memory experiment"):
        st.session_state.pop("memory_pilot_result", None)
        if not pilot_question.strip():
            st.warning("Enter a question to compare.")
        else:
            try:
                with st.spinner("Running two local Qwen calls..."):
                    st.session_state["memory_pilot_result"] = (
                        run_memory_comparison(
                            pilot_question, pilot_memory, model=config.ollama.chat_model, client=client
                        )
                    )
            except Exception as error:
                st.error(f"Experiment failed: {error}")
                st.info(
                    "Confirm that Ollama is running and "
                    f"{config.ollama.chat_model} is installed."
                )

    pilot_result = st.session_state.get("memory_pilot_result")

    if pilot_result:
        st.write(f"**Question:** {pilot_result['question']}")
        st.caption(
            f"Selected memory [M{pilot_result['memory']['id']}]: "
            f"{pilot_result['memory']['fact']}"
        )

        left, right = st.columns(2)
        with left:
            st.markdown("**Without memory**")
            st.write(pilot_result["without_memory"]["answer"])
            st.caption(
                "Elapsed: "
                f"{pilot_result['without_memory']['elapsed_seconds']:.2f}s"
            )
        with right:
            st.markdown("**With memory**")
            st.write(pilot_result["with_memory"]["answer"])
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

# V4 Phase 2: human-reviewed memory conflict handling
from memory_conflicts import classify_pair
from memory_staged import classify_pair_staged, call_local_json
from replacement_gate import classify_pair_guarded
from memory_review_safety import (
    duplicate_risk_signals, replacement_risk_signals,
)

st.divider()
st.subheader("7. Smart Memory Review")
st.caption(
    "MemoryLab detects repeat facts and Qwen suggests duplicate / "
    "replaces / coexists / uncertain. "
    "You decide before anything is changed. This pilot checks "
    "only memories with the same normalized topic."
)

smart_classifier = st.radio(
    "Classification method",
    ("Single-pass baseline", "Safety-gated experimental",
     "Two-stage experimental", "Manual review (no model)"),
    horizontal=True,
    key="smart_classifier",
)
st.caption(
    "Safety-gated uses one Qwen call and a conservative text rule. "
    "Two-stage may use two Qwen calls. Neither checks truth. "
    "Every supersession requires your explicit review."
)

smart_topic = st.text_input(
    "New memory topic", placeholder="location", key="smart_topic"
)
smart_fact = st.text_area(
    "New memory fact",
    placeholder="I have moved from Bristol to York.",
    key="smart_fact",
)

if st.button("Review possible conflicts"):
    # New ID ensures prior review acknowledgements cannot carry forward.
    st.session_state["smart_review_count"] = (
        st.session_state.get("smart_review_count", 0) + 1
    )
    st.session_state["smart_review"] = None
    nt, nf = normalize_topic(smart_topic), smart_fact.strip()
    if not nt or not nf:
        st.warning("Enter both a topic and a fact.")
    else:
        matches = read_memories(active_topic_memories, nt)
        if len(matches) > 10 and smart_classifier != "Manual review (no model)":
            st.info("This topic contains many active memories. AI comparison may take time; manual review is faster.")
        if smart_classifier == "Safety-gated experimental":
            compare = partial(classify_pair_guarded, classifier=partial(classify_pair, client=client))
        elif smart_classifier == "Two-stage experimental":
            compare = partial(classify_pair_staged, caller=partial(call_local_json, client=client))
        elif smart_classifier == "Manual review (no model)":
            compare = None
        else:
            compare = partial(classify_pair, client=client)
        progress_bar = st.progress(0, text="Preparing all active memories for review.") if matches else None
        try:
            items, model_failed = prepare_review_items(
                matches, nt, nf, compare,
                progress=(lambda completed: progress_bar.progress(
                    completed / len(matches), text=f"Reviewed {completed} of {len(matches)} memories."
                )) if progress_bar is not None else None,
            )
            if model_failed:
                st.warning("Local AI comparison failed. Remaining facts are available for manual review.")
            st.session_state["smart_review"] = {
                "topic": nt, "fact": nf, "items": items,
                "classifier": smart_classifier,
                "review_count": st.session_state["smart_review_count"],
                "expected_ids": [m["id"] for m in matches],
            }
        except Exception as exc:
            st.error(f"Could not prepare review: {exc}")
            st.info("Nothing was changed. Try manual review.")
        finally:
            if progress_bar is not None:
                progress_bar.empty()

review = st.session_state.get("smart_review")
if review is not None:
    if (
        normalize_topic(smart_topic) != review["topic"]
        or smart_fact.strip() != review["fact"]
        or smart_classifier != review.get("classifier")
    ):
        st.warning(
            "You changed the proposed fact. Review conflicts again "
            "before saving."
        )
    else:
        st.write("**New fact:**", review["fact"])
        if not review["items"]:
            st.info("No active memories have this topic. Save as a new fact.")
        else:
            st.caption(
                "The safe default is Keep both. Choose Supersede "
                "only when the old fact truly needs updating."
            )
        duplicate_matches = [
            entry for entry in review["items"]
            if is_same_stored_fact(
                entry["memory"]["topic"], entry["memory"]["fact"],
                review["topic"], review["fact"]
            )
        ]
        possible_duplicates = [
            entry for entry in review["items"]
            if entry["proposal"]["relation"] == "duplicate"
            and entry not in duplicate_matches
        ]
        if duplicate_matches:
            ids = ", ".join(
                f"M{entry['memory']['id']}" for entry in duplicate_matches
            )
            st.warning(
                f"This exact fact is already active as {ids}. "
                "Duplicate saving is disabled; no data will be changed."
            )
        elif possible_duplicates:
            st.warning(
                "Qwen thinks this may repeat an existing fact. "
                "Please review before choosing to save."
            )
            confirm_potential_duplicate = st.checkbox(
                "I reviewed the possible duplicate and still want to save it.",
                key=f"confirm_duplicate_{review['review_count']}",
            )
        else:
            confirm_potential_duplicate = True

        actions = {}
        confirmations = {}
        for entry in review["items"]:
            old = entry["memory"]
            assessment = entry["proposal"]
            st.write(f"**M{old['id']} — {old['fact']}**")
            st.caption(
                f"Suggestion ({assessment.get('source', 'qwen')}): "
                f"{assessment['relation']} — {assessment['reason']}"
            )
            # A Qwen 'duplicate' recommendation can be dangerously wrong:
            # a separate visible cue helps people catch false skips.
            if assessment["relation"] == "duplicate":
                alerts = duplicate_risk_signals(old["fact"], review["fact"])
                if alerts:
                    st.error(
                        "Potential FALSE DUPLICATE: "
                        + " ".join(alerts)
                        + " Check both original statements. The proposed "
                          "new fact is not automatically skipped."
                    )
                elif not is_same_stored_fact(
                    old["topic"], old["fact"],
                    review["topic"], review["fact"],
                ):
                    st.info(
                        "AI-suggested paraphrase: verify that both statements "
                        "really repeat the same assertion before deciding to "
                        "leave the new fact unsaved."
                    )
            if assessment["relation"] == "replaces":
                caution = replacement_risk_signals(old["fact"], review["fact"])
                if caution:
                    st.warning(
                        "Replacement requires closer review: "
                        + " ".join(caution)
                    )
            if assessment.get("raw_relation") == "replaces":
                audit = assessment["gate"]
                st.info(
                    "Qwen originally suggested Replaces. "
                    f"Evidence signal: {audit['status']}. "
                    f"{audit['reason']}"
                )
            if assessment.get("stages"):
                with st.expander(f"See decision steps for M{old['id']}"):
                    for step in assessment["stages"]:
                        st.write(step)
            choice = st.radio(
                f"What should happen to M{old['id']}?",
                ("Keep both", "Supersede old memory"),
                key=f"smart_action_{old['id']}_{review.get('review_count', 0)}",
            )
            actions[old["id"]] = (
                "keep" if choice == "Keep both" else "supersede"
            )
            if choice == "Supersede old memory":
                st.warning(
                    "Superseding deactivates this old fact. Qwen and the "
                    "text rule cannot verify that it is outdated. "
                    "Confirm each condition from the actual facts."
                )
                checks = [
                    st.checkbox(
                        "Both statements refer to the same person or object.",
                        key=f"verify_subject_{old['id']}_{review.get('review_count', 0)}",
                    ),
                    st.checkbox(
                        "Both describe the same specific attribute.",
                        key=f"verify_attribute_{old['id']}_{review.get('review_count', 0)}",
                    ),
                    st.checkbox(
                        "The new fact makes this exact older fact outdated.",
                        key=f"verify_outdated_{old['id']}_{review.get('review_count', 0)}",
                    ),
                ]
                confirmations[old["id"]] = all(checks)
            else:
                confirmations[old["id"]] = True

        if st.button(
            "Save reviewed memory",
            disabled=(
                bool(duplicate_matches)
                or not confirm_potential_duplicate
                or not all(confirmations.values())
            ),
        ):
            try:
                new_id = save_reviewed_memory(
                    review["topic"], review["fact"], actions,
                    review["expected_ids"],
                    db_path=DB_NAME,
                )
                st.session_state["smart_review"] = None
                st.success(
                    f"Memory M{new_id} saved. Only the older "
                    "memories you explicitly selected were superseded."
                )
            except (ValueError, sqlite3.Error) as exc:
                st.error(f"Could not save: {exc}")
                st.info(
                    "No partial changes were saved. "
                    "If other memories changed, start a new review."
                )
