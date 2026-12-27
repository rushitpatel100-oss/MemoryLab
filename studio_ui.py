"""MemoryLab's benchmark workspace and evidence review interface."""
import json

import streamlit as st

from evaluation_studio import (
    Profile, compare_reports, csv_report, evaluate, html_report, json_report,
    load_dataset, record_review, save_report,
)
from runtime_config import load_runtime_config


def profile_name(profile):
    settings = profile["settings"]
    return f"{settings['mode'].title()} · {settings['model'] or 'retrieval only'}"


def pct(value):
    return "—" if value is None else f"{value:.1%}"


def render_studio():
    st.set_page_config(page_title="MemoryLab | Evaluation Studio", layout="wide")
    st.title("Evaluation Studio")
    st.caption("Retrieval, evidence, abstention and regression checks on fictional or imported labelled cases.")
    st.info("Author-labelled proxy metrics are not independently verified factual accuracy. Evaluation never reads your personal memory database.")

    try:
        config = load_runtime_config()
    except (ValueError, OSError) as exc:
        st.error(f"Configuration error: {exc}")
        st.stop()

    benchmark, result_tab, compare_tab = st.tabs(["Run benchmark", "Results & review", "Compare runs"])
    with benchmark:
        upload = st.file_uploader("Optional labelled dataset (JSON, version 1)", type=["json"], key="studio_dataset")
        try:
            dataset, digest = load_dataset(upload.getvalue() if upload else None)
        except (ValueError, OSError, UnicodeError) as exc:
            st.error(f"Cannot load dataset: {exc}")
            dataset = None
        if dataset is not None:
            left, right = st.columns([2, 1])
            with left:
                st.subheader(dataset["title"])
                st.caption(dataset["provenance"])
                modes = st.multiselect("Retrieval methods", ["keyword", "hybrid", "semantic"], default=["keyword"])
                use_models = st.checkbox("Generate answers with local Ollama", value=False)
                models = st.text_input("Model tags (comma-separated, up to two)",
                                       value=config.ollama.chat_model, disabled=not use_models)
            with right:
                st.metric("Cases", len(dataset["cases"]))
                top_k = st.number_input("Top K", min_value=1, max_value=10, value=config.retrieval.top_k, step=1)
                score = st.slider("Minimum ranking score", 0.0, 1.0, config.retrieval.minimum_score, .05)
                st.caption("Keyword-only retrieval with answer generation off runs without Ollama.")
            if st.button("Run evaluation", type="primary", disabled=not modes):
                try:
                    tags = [tag.strip() for tag in models.split(",") if tag.strip()] if use_models else [None]
                    if not tags or len(tags) > 2 or len(set(tags)) != len(tags):
                        raise ValueError("Enter one or two distinct model tags.")
                    profiles = [Profile(mode, model, int(top_k), score) for mode in modes for model in tags]
                    bar = st.progress(0, text="Evaluating cases…")
                    try:
                        report = evaluate(dataset, digest, profiles, settings=config.ollama,
                                          progress=lambda done,total: bar.progress(done/total, text=f"{done}/{total} profile/case checks"))
                    finally:
                        bar.empty()
                    st.session_state["studio_report"] = report
                    st.success("Evaluation finished. Open Results & review to inspect and export the run.")
                except (ValueError, OSError) as exc:
                    st.error(f"Evaluation could not run: {exc}")

    report = st.session_state.get("studio_report")
    with result_tab:
        if report is None:
            st.info("Run a benchmark to see results.")
        else:
            st.caption(f"{report['dataset']} · Run {report['run_id'][:10]} · {report['created_at']}")
            st.subheader("Profile comparison")
            table = []
            for profile in report["profiles"]:
                stats = profile["metrics"]
                table.append({"Profile": profile_name(profile), "Recall@K": pct(stats["recall_at_k"]),
                              "Answer proxy": pct(stats["answer_proxy_rate"]), "Valid citations": pct(stats["citation_valid_rate"]),
                              "Errors": stats["errors"], "Fallbacks": stats["fallbacks"],
                              "Mean ms": round(stats["mean_latency_ms"], 1)})
            st.dataframe(table, hide_index=True, width="stretch")
            chosen = st.selectbox("Inspect profile", report["profiles"], format_func=profile_name)
            stats = chosen["metrics"]
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Recall@K", pct(stats["recall_at_k"]))
            c2.metric("Answer proxy", pct(stats["answer_proxy_rate"]))
            c3.metric("Execution errors", stats["errors"])
            c4.metric("Keyword fallbacks", stats["fallbacks"])
            if stats["answer_scored"]:
                matrix = stats["abstention_confusion"]
                st.caption("Abstention confusion matrix — behavioural, not semantic correctness")
                st.dataframe([
                    {"Expected": "Abstain", "Predicted abstain": matrix["expected_abstain_pred_abstain"], "Predicted answer": matrix["expected_abstain_pred_answer"]},
                    {"Expected": "Answer", "Predicted abstain": matrix["expected_answer_pred_abstain"], "Predicted answer": matrix["expected_answer_pred_answer"]},
                ], hide_index=True, width="stretch")
            rows = [r for r in report["rows"] if r["profile"] == chosen["key"]]
            only_failures = st.checkbox("Show only failures or errors")
            visible = [r for r in rows if not only_failures or r["failures"]]
            if not visible:
                st.info("No matching cases for this filter.")
            else:
                st.dataframe([{"Case": r["case_id"], "Category": r["category"], "Recall": pct(r["recall"]),
                               "Outcome": "Execution error" if r["error"] else (", ".join(r["failures"]) or "No proxy failure"),
                               "Latency (ms)": round(r["latency_ms"], 1)} for r in visible],
                             hide_index=True, width="stretch")
                selected = st.selectbox("Review case", visible, format_func=lambda r: r["case_id"] + " · " + r["category"])
                st.text(selected["question"])
                st.caption(f"Expected IDs: {selected['expected_ids']} | Retrieved IDs: {selected['retrieved_ids']}")
                if selected.get("fallback_reason"):
                    st.warning("Keyword fallback: " + selected["fallback_reason"])
                if selected["error"]:
                    st.error(selected["error"])
                for evidence in selected["evidence"]:
                    st.text(f"[M{evidence['id']}] {evidence['topic']}: {evidence['fact']}")
                if selected["answer"] is not None:
                    st.subheader("Model answer")
                    st.text(selected["answer"])
                    key = json.dumps([selected["profile"], selected["case_id"]])
                    previous = report["human_reviews"].get(key)
                    with st.form("human_evidence_review_" + selected["case_id"] + chosen["key"]):
                        label = st.radio("Human evidence judgement", ("supported", "unsupported", "uncertain"),
                                         index=("supported", "unsupported", "uncertain").index(previous["label"]) if previous else 2)
                        rationale = st.text_area("Reason (required)", value=previous["rationale"] if previous else "")
                        if st.form_submit_button("Save review decision"):
                            try:
                                record_review(report, selected["profile"], selected["case_id"], label, rationale)
                                st.success("Human decision recorded separately from automatic metrics.")
                            except ValueError as exc:
                                st.error(str(exc))
            st.divider()
            st.subheader("Export results")
            a,b,c = st.columns(3)
            a.download_button("JSON report", json_report(report), "memorylab_evaluation.json", "application/json")
            b.download_button("CSV case results", csv_report(report), "memorylab_evaluation.csv", "text/csv")
            c.download_button("HTML report", html_report(report), "memorylab_evaluation.html", "text/html")
            if st.button("Save a new local run file"):
                try:
                    path = save_report(report)
                    st.success("Saved " + path.name + " under results/raw/evaluation_studio.")
                except OSError as exc:
                    st.error(f"Unable to save run: {exc}")

    with compare_tab:
        st.subheader("Regression comparison")
        st.caption("Only matching dataset digests, embedding model tags and profile settings are compared. Model weights may change under the same tag; check recorded embedding fingerprints. Positive latency/error deltas are not improvements.")
        baseline = st.file_uploader("Prior JSON report", type=["json"], key="studio_baseline")
        if report is None:
            st.info("Run the current benchmark before comparing.")
        elif baseline:
            try:
                if baseline.size > 10_000_000:
                    raise ValueError("Prior report exceeds 10 MB.")
                comparison = compare_reports(report, json.loads(baseline.getvalue()))
                if comparison:
                    st.dataframe(comparison, hide_index=True, width="stretch")
                else:
                    st.info("No identical profiles with comparable metrics.")
            except (ValueError, TypeError, OverflowError, UnicodeError) as exc:
                st.error(f"Unable to compare: {exc}")
