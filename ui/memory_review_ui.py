"""Human-controlled review; never bypass the transactional save safeguards."""
import sqlite3
from functools import partial

import streamlit as st

from memory_conflicts import classify_pair
from memory_staged import classify_pair_staged, call_local_json
from replacement_gate import classify_pair_guarded
from memory_review_safety import duplicate_risk_signals, replacement_risk_signals
from memory_review import prepare_review_items
from memory_store import active_topic_memories, save_reviewed_memory, validate_memory_input
from model_validation import MAX_TOPIC_CHARS, MAX_FACT_CHARS
from memory_text import normalize_topic, is_same_stored_fact
from ui.shared import Workspace, empty_state, error_feedback, read_storage


def render_review(ctx: Workspace):
    st.subheader("Save something to remember")
    st.caption("Give your memory a topic and a detail. If something changed, you choose what to keep or replace.")
    with st.expander("Advanced: AI comparison settings"):
        smart_classifier = st.radio(
            "Classification method",
            ("Single-pass baseline", "Safety-gated experimental",
             "Two-stage experimental", "Manual review (no model)"),
            index=3,
            key="smart_classifier",
        )
        st.caption("Manual review works offline. AI-classified suggestions are not truth checks; every supersession requires your confirmation.")

    smart_topic = st.text_input(
        "New memory topic", placeholder="House keys", key="smart_topic", max_chars=MAX_TOPIC_CHARS
    )
    smart_fact = st.text_area(
        "New memory fact",
        placeholder="My house keys are in the hallway drawer.",
        key="smart_fact", max_chars=MAX_FACT_CHARS,
    )

    if st.button("Review before saving", type="primary"):
        # New ID ensures prior review acknowledgements cannot carry forward.
        st.session_state["smart_review_count"] = (
            st.session_state.get("smart_review_count", 0) + 1
        )
        st.session_state["smart_review"] = None
        nt, nf = normalize_topic(smart_topic), smart_fact.strip()
        if not nt or not nf:
            st.error("Enter both a topic and a fact before reviewing.")
        else:
            try:
                nt, nf = validate_memory_input(smart_topic, smart_fact)
            except ValueError as exc:
                st.error(str(exc))
                return
            matches = read_storage(active_topic_memories, nt, db_path=ctx.db_path)
            if len(matches) > 10 and smart_classifier != "Manual review (no model)":
                st.info("This topic contains many active memories. AI comparison may take time; manual review is faster.")
            if smart_classifier == "Safety-gated experimental":
                compare = partial(classify_pair_guarded, classifier=partial(classify_pair, client=ctx.client))
            elif smart_classifier == "Two-stage experimental":
                compare = partial(classify_pair_staged, caller=partial(call_local_json, client=ctx.client))
            elif smart_classifier == "Manual review (no model)":
                compare = None
            else:
                compare = partial(classify_pair, client=ctx.client)
            progress_bar = st.progress(0, text="Preparing all active memories for review.") if matches else None
            try:
                items, model_failed = prepare_review_items(
                    matches, nt, nf, compare,
                    progress=(lambda completed: progress_bar.progress(
                        completed / len(matches), text=f"Reviewed {completed} of {len(matches)} memories."
                    )) if progress_bar is not None else None,
                )
                st.session_state["smart_review"] = {
                    "topic": nt, "fact": nf, "items": items,
                    "classifier": smart_classifier,
                    "model_failed": model_failed,
                    "review_count": st.session_state["smart_review_count"],
                    "expected_ids": [m["id"] for m in matches],
                }
            except Exception as exc:
                error_feedback("Could not prepare the review.", exc, "Nothing was changed. Try Manual review (no model).")
            finally:
                if progress_bar is not None:
                    progress_bar.empty()

    review = st.session_state.get("smart_review")
    if review is None:
        empty_state("Ready to review", "Enter a topic and fact, then review for possible conflicts before saving.")
    else:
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
            if review.get("model_failed"):
                st.warning("Local AI comparison failed. Remaining facts are available for manual review.")
            st.markdown("**Proposed fact**")
            st.text(review["fact"])
            if not review["items"]:
                st.info("No active memories have this topic. Save as a new fact.")
            else:
                st.caption(
                    "The safe default is Keep both. Choose Replace "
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
                st.divider()
                st.markdown(f"**Memory M{old['id']}**")
                st.text(old["fact"])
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
                    ("Keep both", "Replace old memory"),
                    key=f"smart_action_{old['id']}_{review.get('review_count', 0)}",
                )
                actions[old["id"]] = (
                    "keep" if choice == "Keep both" else "supersede"
                )
                if choice == "Replace old memory":
                    st.warning(
                        "Replacing moves the old fact into history. Qwen and the "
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
                "Save memory",
                type="primary",
                disabled=(
                    bool(duplicate_matches)
                    or not confirm_potential_duplicate
                    or not all(confirmations.values())
                ),
            ):
                try:
                    with st.spinner("Saving reviewed memory…"):
                        new_id = save_reviewed_memory(
                            review["topic"], review["fact"], actions,
                            review["expected_ids"],
                            db_path=ctx.db_path,
                        )
                    st.session_state["smart_review"] = None
                    st.session_state["memory_saved"] = (
                        f"Memory M{new_id} saved. Only the older memories you explicitly selected were superseded."
                    )
                    st.rerun()
                except (ValueError, OSError, sqlite3.Error) as exc:
                    error_feedback("Could not save this memory.", exc, "No partial changes were saved. If memories changed, start a new review.")
