"""MemoryLab's benchmark workspace and evidence review interface."""

import json

import streamlit as st

from evaluation_studio import (
    Profile, compare_reports, csv_report, evaluate, html_report, json_report,
    load_dataset, record_review, save_report,
)
from runtime_config import RuntimeConfig, load_runtime_config
from ui.shared import empty_state, error_feedback, page_header


def profile_name(profile):
    settings = profile["settings"]
    return f"{settings['mode'].title()} · {settings['model'] or 'retrieval only'}"


def pct(value):
    return "—" if value is None else f"{value:.1%}"


def render_benchmark(config: RuntimeConfig):
    st.subheader("Configure benchmark")
    st.caption("Use the included fictional dataset or import your own labelled JSON file.")
    upload = st.file_uploader("Optional labelled dataset (JSON, version 1)", type=["json"], key="studio_dataset")
    try:
        with st.spinner("Validating benchmark dataset…"):
            dataset, digest = load_dataset(upload.getvalue() if upload else None)
    except (ValueError, OSError, UnicodeError) as exc:
        error_feedback("Cannot load dataset.", exc, "Upload a valid version-1 JSON file of at most 2 MB, or remove the file to use the example.")
        return
    left, right = st.columns([2, 1])
    with left:
        with st.container(border=True):
            st.markdown("**Dataset**")
            st.text(dataset["title"])
            st.text(dataset["provenance"])
            modes = st.multiselect("Retrieval methods", ["keyword", "hybrid", "semantic"], default=["keyword"])
            use_models = st.checkbox("Generate answers with local Ollama", value=False)
            models = st.text_input("Model tags (comma-separated, up to two)",
                                   value=config.ollama.chat_model, disabled=not use_models)
    with right:
        with st.container(border=True):
            st.metric("Cases", len(dataset["cases"]))
            top_k = st.number_input("Top K", min_value=1, max_value=10, value=config.retrieval.top_k, step=1)
            score = st.slider("Minimum ranking score", 0.0, 1.0, config.retrieval.minimum_score, .05)
            st.caption("Keyword retrieval without answer generation runs offline.")
    if not modes:
        st.info("Choose at least one retrieval method to continue.")
    if st.button("Run evaluation", type="primary", disabled=not modes):
        try:
            tags = [tag.strip() for tag in models.split(",") if tag.strip()] if use_models else [None]
            if not tags or len(tags) > 2 or len(set(tags)) != len(tags):
                raise ValueError("Enter one or two distinct model tags.")
            profiles = [Profile(mode, model, int(top_k), score) for mode in modes for model in tags]
            with st.status("Running benchmark…", expanded=True) as status:
                bar = st.progress(0, text="Preparing benchmark…")
                try:
                    report = evaluate(dataset, digest, profiles, settings=config.ollama,
                                      progress=lambda done, total: bar.progress(done/total, text=f"{done}/{total} profile/case checks"))
                except (ValueError, OSError):
                    status.update(label="Benchmark did not finish", state="error", expanded=False)
                    raise
                finally:
                    bar.empty()
                status.update(label="Benchmark execution complete", state="complete", expanded=False)
            st.session_state["studio_report"] = report
            errors = sum(profile["metrics"]["errors"] for profile in report["profiles"])
            if errors:
                st.warning(f"Evaluation finished with {errors} execution errors. Open Results & review to inspect the cases.")
            else:
                st.success("Evaluation finished. Open Results & review to inspect and export the run.")
        except (ValueError, OSError) as exc:
            error_feedback("Evaluation could not run.", exc, "Check the dataset, profile settings and local model availability. Any previous report is unchanged.")


def render_case_review(report: dict, chosen: dict):
    stats = chosen["metrics"]
    if stats["answer_scored"]:
        matrix = stats["abstention_confusion"]
        st.markdown("**Abstention confusion matrix**")
        st.caption("Behavioural comparison, not semantic correctness.")
        st.dataframe([
            {"Expected": "Abstain", "Predicted abstain": matrix["expected_abstain_pred_abstain"], "Predicted answer": matrix["expected_abstain_pred_answer"]},
            {"Expected": "Answer", "Predicted abstain": matrix["expected_answer_pred_abstain"], "Predicted answer": matrix["expected_answer_pred_answer"]},
        ], hide_index=True, width="stretch")
    st.subheader("Case results")
    rows = [r for r in report["rows"] if r["profile"] == chosen["key"]]
    only_failures = st.checkbox("Show only failures or errors")
    visible = [r for r in rows if not only_failures or r["failures"]]
    if not visible:
        empty_state("No matching cases", "Clear the filter to view the complete run.")
        return
    st.dataframe([{
        "Case": r["case_id"], "Category": r["category"], "Recall": pct(r["recall"]),
        "Outcome": "Execution error" if r["error"] else (", ".join(r["failures"]) or "No proxy failure"),
        "Latency (ms)": round(r["latency_ms"], 1),
    } for r in visible], hide_index=True, width="stretch")
    selected = st.selectbox("Review case", visible, format_func=lambda r: r["case_id"] + " · " + r["category"],
                            key=f"studio_case_{report['run_id']}_{chosen['key']}_{only_failures}")
    with st.container(border=True):
        st.markdown("**Question**")
        st.text(selected["question"])
        st.caption(f"Expected IDs: {selected['expected_ids']} | Retrieved IDs: {selected['retrieved_ids']}")
        if selected.get("fallback_reason"):
            st.warning("Keyword fallback was used for this case.")
            with st.expander("Fallback details"):
                st.text(selected["fallback_reason"])
        if selected["error"]:
            st.error("This case did not execute successfully.")
            st.text(selected["error"])
        if selected["evidence"]:
            st.markdown("**Retrieved evidence**")
            for evidence in selected["evidence"]:
                # Keep case facts as plain text, not Markdown.
                st.text(f"[M{evidence['id']}] {evidence['topic']}: {evidence['fact']}")
        else:
            st.caption("No evidence was retrieved.")
        if selected["answer"] is not None:
            st.markdown("**Model answer**")
            st.text(selected["answer"])
    if selected["answer"] is not None and not selected["error"]:
        key = json.dumps([selected["profile"], selected["case_id"]])
        previous = report["human_reviews"].get(key)
        with st.form(f"human_evidence_review_{report['run_id']}_{selected['case_id']}_{chosen['key']}"):
            st.markdown("**Human evidence review**")
            labels = ("supported", "unsupported", "uncertain")
            label = st.radio("Human evidence judgement", labels,
                             index=labels.index(previous["label"]) if previous else 2)
            rationale = st.text_area("Reason (required)", value=previous["rationale"] if previous else "")
            if st.form_submit_button("Save review decision", type="primary"):
                try:
                    record_review(report, selected["profile"], selected["case_id"], label, rationale)
                    st.success("Human decision recorded separately from automatic metrics.")
                except ValueError as exc:
                    error_feedback("Review not saved.", exc, "Enter a reason and choose a judgement.")


def render_results(report: dict | None):
    if report is None:
        empty_state("No evaluation results yet", "Open Run benchmark and start an evaluation to see its metrics and review individual cases.")
        return
    st.subheader("Most recent completed run")
    st.text(f"{report['dataset']} · Run {report['run_id'][:10]}")
    st.caption(report["created_at"])
    table = []
    for profile in report["profiles"]:
        stats = profile["metrics"]
        table.append({"Profile": profile_name(profile), "Recall@K": pct(stats["recall_at_k"]),
                      "Answer proxy": pct(stats["answer_proxy_rate"]), "Valid citations": pct(stats["citation_valid_rate"]),
                      "Errors": stats["errors"], "Fallbacks": stats["fallbacks"],
                      "Mean ms": round(stats["mean_latency_ms"], 1)})
    st.dataframe(table, hide_index=True, width="stretch")
    chosen = st.selectbox("Inspect profile", report["profiles"], format_func=profile_name,
                          key=f"studio_profile_{report['run_id']}")
    stats = chosen["metrics"]
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Recall@K", pct(stats["recall_at_k"]), border=True)
    c2.metric("Answer proxy", pct(stats["answer_proxy_rate"]), border=True)
    c3.metric("Execution errors", stats["errors"], border=True)
    c4.metric("Keyword fallbacks", stats["fallbacks"], border=True)
    if not stats["answer_scored"]:
        st.caption("Answer metrics are unscored because no model answers were evaluated.")
    render_case_review(report, chosen)
    st.divider()
    st.subheader("Export results")
    st.caption("Reports contain case text and any model answers. Review before sharing.")
    a, b, c = st.columns(3)
    a.download_button("JSON report", json_report(report), "memorylab_evaluation.json", "application/json", width="stretch")
    b.download_button("CSV case results", csv_report(report), "memorylab_evaluation.csv", "text/csv", width="stretch")
    c.download_button("HTML report", html_report(report), "memorylab_evaluation.html", "text/html", width="stretch")
    if st.button("Save a new local run file"):
        try:
            with st.spinner("Saving a new report…"):
                path = save_report(report)
            st.success("Saved " + path.name + " under results/raw/evaluation_studio.")
        except OSError as exc:
            error_feedback("Unable to save run.", exc, "Check permissions and available storage. Use the download buttons instead.")


def render_comparison(report: dict | None):
    st.subheader("Regression comparison")
    st.caption("Compare identical dataset digests, embedding tags and profile settings. Check recorded embedding fingerprints; higher latency and error counts are not improvements.")
    if report is None:
        empty_state("No current run", "Run a benchmark before importing an earlier report for comparison.")
        return
    baseline = st.file_uploader("Prior JSON report", type=["json"], key="studio_baseline")
    if baseline is None:
        empty_state("No baseline selected", "Upload a previously exported JSON report to see metric deltas.")
        return
    try:
        if baseline.size > 10_000_000:
            raise ValueError("Prior report exceeds 10 MB.")
        with st.spinner("Comparing matching profiles…"):
            comparison = compare_reports(report, json.loads(baseline.getvalue()))
        if comparison:
            st.dataframe(comparison, hide_index=True, width="stretch")
        else:
            empty_state("No identical profiles", "Use an earlier run with matching profile settings and comparable metrics.")
    except (ValueError, TypeError, OverflowError, UnicodeError) as exc:
        error_feedback("Unable to compare reports.", exc, "Choose a valid JSON report from the same dataset and embedding configuration.")


def render_studio():
    page_header("Evaluation Studio", "Run benchmark cases, inspect evidence, and compare regression results.")
    st.caption("Evaluation never reads the personal memory database. Author-labelled proxy metrics do not establish factual accuracy.")
    try:
        config = load_runtime_config()
    except (ValueError, OSError) as exc:
        error_feedback("Configuration error.", exc, "Check the variables documented in .env.example.")
        st.stop()
    benchmark, result_tab, compare_tab = st.tabs(["Run benchmark", "Results & review", "Compare runs"], key="studio_tab", on_change="rerun")
    with benchmark:
        render_benchmark(config)
    report = st.session_state.get("studio_report")
    with result_tab:
        render_results(report)
    with compare_tab:
        render_comparison(report)
