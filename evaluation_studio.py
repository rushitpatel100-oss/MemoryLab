"""Versioned, author-labelled retrieval and answer regression evaluation."""
import csv
import hashlib
import html
import io
import json
import math
import re
import uuid
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from pathlib import Path
from time import perf_counter

from answer_generator import NO_MEMORY_ANSWER, generate_answer
from ollama_client import OllamaClient
from retrieval_service import RetrievalService
from runtime_config import OllamaSettings, RetrievalSettings, model_tag

ROOT = Path(__file__).resolve().parent
DATASET = ROOT / "benchmarks" / "studio_v1.json"
OUTPUT_DIR = ROOT / "results" / "raw" / "evaluation_studio"
LABELS = ("supported", "unsupported", "uncertain")
MAX_DATASET_BYTES = 2_000_000


def _text(value, limit=12000):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= limit


def load_dataset(raw=None):
    raw = DATASET.read_bytes() if raw is None else raw
    if not isinstance(raw, bytes) or len(raw) > MAX_DATASET_BYTES:
        raise ValueError("Dataset must be JSON of at most 2 MB.")
    data = json.loads(raw)
    if (not isinstance(data, dict) or data.get("version") != 1
            or not _text(data.get("title"), 200) or not _text(data.get("provenance"), 1000)):
        raise ValueError("Dataset requires version 1, title and provenance.")
    cases = data.get("cases")
    if not isinstance(cases, list) or not 1 <= len(cases) <= 200:
        raise ValueError("Dataset must contain 1–200 cases.")
    seen = set()
    for case in cases:
        if not isinstance(case, dict) or not all(_text(case.get(k), limit) for k,limit in
                                                (("id", 80), ("category", 100), ("question", 4000))):
            raise ValueError("Each case needs an ID, category and question.")
        if case["id"] in seen:
            raise ValueError("Duplicate case ID: " + case["id"])
        seen.add(case["id"])
        records = case.get("memories")
        if not isinstance(records, list) or not 1 <= len(records) <= 100:
            raise ValueError("Each case needs 1–100 memory records.")
        ids, active = set(), set()
        for row in records:
            if (not isinstance(row, dict) or type(row.get("id")) is not int or row["id"] < 1
                    or row["id"] in ids or not _text(row.get("topic"), 512)
                    or not _text(row.get("fact")) or type(row.get("active")) is not bool):
                raise ValueError("Invalid or duplicate memory record in " + case["id"])
            ids.add(row["id"])
            if row["active"]:
                active.add(row["id"])
        support, phrases, abstain = (case.get("expected_memory_ids"), case.get("expected_phrases"),
                                     case.get("expect_abstention"))
        if (not isinstance(support, list) or any(type(i) is not int for i in support)
                or len(set(support)) != len(support) or not set(support).issubset(active)
                or not isinstance(phrases, list) or any(not _text(p, 500) for p in phrases)
                or type(abstain) is not bool or (abstain and (support or phrases))
                or (not abstain and (not support or not phrases))):
            raise ValueError("Invalid expected evidence/abstention in " + case["id"])
    digest = hashlib.sha256(raw).hexdigest()
    return data, digest


@dataclass(frozen=True)
class Profile:
    mode: str
    model: str | None
    top_k: int = 3
    minimum_score: float = 0.25

    def __post_init__(self):
        if (self.mode not in ("keyword", "semantic", "hybrid") or type(self.top_k) is not int
                or not 1 <= self.top_k <= 10 or not 0 <= self.minimum_score <= 1):
            raise ValueError("Invalid evaluation profile.")
        if self.model is not None:
            model_tag(self.model)

    @property
    def key(self):
        return json.dumps(asdict(self), sort_keys=True, separators=(",", ":"))


def _contains_phrase(answer, phrase):
    text = " ".join(answer.casefold().split())
    expected = " ".join(phrase.casefold().split())
    return bool(re.search(r"(?<!\w)" + re.escape(expected) + r"(?!\w)", text))


def score_answer(answer, case, retrieved_ids):
    if not isinstance(answer, str) or not answer.strip():
        raise ValueError("Answer generator returned empty or invalid text.")
    # Deliberately strict: a disclaimer followed by a guess is not an abstention.
    abstained = answer.strip().casefold() == NO_MEMORY_ANSWER.casefold()
    cited = sorted({int(value) for value in re.findall(r"\[M(\d+)\]", answer, re.I)})
    citation_valid = None if abstained else bool(cited) and set(cited).issubset(retrieved_ids)
    expected_support = set(case["expected_memory_ids"])
    phrase_match = all(_contains_phrase(answer, phrase) for phrase in case["expected_phrases"])
    if case["expect_abstention"]:
        proxy_pass = abstained
    else:
        proxy_pass = not abstained and phrase_match and citation_valid and expected_support.issubset(cited)
    failures = []
    if case["expect_abstention"] != abstained:
        failures.append("unexpected_abstention" if abstained else "expected_abstention_missed")
    if not abstained and not citation_valid:
        failures.append("missing_or_invalid_citation")
    if not abstained and not case["expect_abstention"]:
        if not phrase_match:
            failures.append("expected_phrase_missing")
        if not expected_support.issubset(cited):
            failures.append("expected_evidence_not_cited")
    return {"abstained": abstained, "cited_ids": cited, "citation_valid": citation_valid,
            "answer_proxy_pass": bool(proxy_pass), "failures": failures}


def _ratio(values):
    return sum(values) / len(values) if values else None


def metrics(rows):
    retrieval = [r["recall"] for r in rows if r.get("recall") is not None]
    answers = [r for r in rows if r.get("answer_proxy_pass") is not None]
    citations = [r["citation_valid"] for r in answers if r["citation_valid"] is not None]
    confusion = {"expected_abstain_pred_abstain": 0, "expected_abstain_pred_answer": 0,
                 "expected_answer_pred_abstain": 0, "expected_answer_pred_answer": 0}
    for r in answers:
        key = ("expected_abstain" if r["expect_abstention"] else "expected_answer") + (
            "_pred_abstain" if r["abstained"] else "_pred_answer")
        confusion[key] += 1
    return {"cases": len(rows), "retrieval_scored": len(retrieval),
            "recall_at_k": _ratio(retrieval),
            "answer_scored": len(answers), "answer_proxy_rate": _ratio([r["answer_proxy_pass"] for r in answers]),
            "citation_valid_rate": _ratio(citations), "errors": sum(bool(r.get("error")) for r in rows),
            "fallbacks": sum(bool(r.get("fallback_reason")) for r in rows),
            "mean_latency_ms": _ratio([r["latency_ms"] for r in rows]), "abstention_confusion": confusion}


def evaluate(data, digest, profiles, *, settings=OllamaSettings(), client_factory=OllamaClient,
             answer_fn=generate_answer, progress=None):
    profiles = list(profiles)
    if not 1 <= len(profiles) <= 8 or len({p.key for p in profiles}) != len(profiles):
        raise ValueError("Choose 1–8 distinct evaluation profiles.")
    report = {"format_version": 1, "run_id": uuid.uuid4().hex, "created_at": datetime.now(timezone.utc).isoformat(),
              "dataset": data["title"], "dataset_sha256": digest, "provenance": data["provenance"],
              "embedding_model": settings.embedding_model,
              "scope": "Author-labelled development proxies; not independently verified model accuracy.",
              "profiles": [], "rows": [], "human_reviews": {}}
    total = len(data["cases"]) * len(profiles)
    for profile in profiles:
        client = client_factory(replace(settings, chat_model=profile.model or settings.chat_model))
        engine = RetrievalService(client, settings=RetrievalSettings(mode=profile.mode, top_k=profile.top_k,
                                                                    minimum_score=profile.minimum_score))
        rows = []
        for case in data["cases"]:
            started = perf_counter()
            row = {"profile": profile.key, "case_id": case["id"], "category": case["category"],
                   "question": case["question"], "expect_abstention": case["expect_abstention"],
                   "expected_ids": case["expected_memory_ids"], "retrieved_ids": [], "evidence": [],
                   "recall": None, "answer": None, "answer_proxy_pass": None, "error": None,
                   "failures": [], "fallback_reason": None}
            try:
                result = engine.search(case["question"], [m for m in case["memories"] if m["active"]])
                retrieved = [item["memory"] for item in result.hits]
                row.update(retrieved_ids=[m["id"] for m in retrieved], evidence=retrieved,
                           actual_mode=result.mode, fallback_reason=result.fallback_reason,
                           embedding_fingerprint=result.model_key)
                expected = set(case["expected_memory_ids"])
                if expected:
                    row["recall"] = len(expected & set(row["retrieved_ids"])) / len(expected)
                    if row["recall"] < 1:
                        row["failures"].append("retrieval_support_missing")
                if profile.model is not None:
                    answer = answer_fn(case["question"], retrieved, model=profile.model, client=client)
                    row["answer"] = answer
                    scored = score_answer(answer, case, set(row["retrieved_ids"]))
                    scored["failures"] = row["failures"] + scored["failures"]
                    row.update(scored)
            except (OSError, ValueError, TypeError, KeyError) as exc:
                row["error"] = str(exc)
                row["failures"].append("execution_error")
            row["latency_ms"] = (perf_counter() - started) * 1000
            rows.append(row)
            report["rows"].append(row)
            if progress is not None:
                progress(len(report["rows"]), total)
        report["profiles"].append({"key": profile.key, "settings": asdict(profile),
                                   "metrics": metrics(rows)})
    return report


def record_review(report, profile, case_id, label, rationale):
    if (label not in LABELS or not _text(rationale, 4000)
            or not any(r["profile"] == profile and r["case_id"] == case_id and
                       r.get("answer") is not None and not r.get("error") for r in report["rows"])):
        raise ValueError("Review requires a generated answer, valid label and explanation.")
    key = json.dumps([profile, case_id])
    report["human_reviews"][key] = {"label": label, "rationale": rationale.strip(),
                                     "at": datetime.now(timezone.utc).isoformat()}


def compare_reports(current, previous):
    if not isinstance(previous, dict) or previous.get("format_version") != 1:
        raise ValueError("Invalid prior evaluation report.")
    if current["dataset_sha256"] != previous.get("dataset_sha256"):
        raise ValueError("Compare only runs with the identical dataset digest.")
    if current["embedding_model"] != previous.get("embedding_model"):
        raise ValueError("Compare only runs using the same configured embedding model.")
    old_profiles = previous.get("profiles")
    if not isinstance(old_profiles, list) or any(not isinstance(p, dict) or not isinstance(p.get("key"), str)
                                                or not isinstance(p.get("metrics"), dict) for p in old_profiles):
        raise ValueError("Previous report is missing profile metrics.")
    old = {p["key"]: p["metrics"] for p in old_profiles}
    if len(old) != len(old_profiles):
        raise ValueError("Previous report contains duplicate profiles.")
    rows = []
    for profile in current["profiles"]:
        if profile["key"] not in old:
            continue
        for key in ("recall_at_k", "answer_proxy_rate", "citation_valid_rate", "errors", "fallbacks", "mean_latency_ms"):
            a, b = old[profile["key"]].get(key), profile["metrics"].get(key)
            if (type(a) in (int, float) and type(b) in (int, float)
                    and math.isfinite(a) and math.isfinite(b)):
                rows.append({"profile": profile["key"], "metric": key, "previous": a,
                             "current": b, "delta": b-a})
    return rows


def json_report(report):
    return json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n"


def csv_report(report):
    output = io.StringIO()
    fields = ["profile","case_id","category","question","expected_ids","retrieved_ids","recall",
              "answer","answer_proxy_pass","citation_valid","failures","error","actual_mode","fallback_reason","embedding_fingerprint","latency_ms"]
    writer = csv.DictWriter(output, fieldnames=fields, extrasaction="ignore")
    writer.writeheader()
    for row in report["rows"]:
        # Escape Excel formula prefixes for model- or user-supplied cells.
        safe = {}
        for key in fields:
            value = row.get(key)
            if isinstance(value, list):
                value = json.dumps(value, ensure_ascii=False)
            if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
                value = "'" + value
            safe[key] = value
        writer.writerow(safe)
    return output.getvalue()


def html_report(report):
    esc = lambda value: html.escape(str(value if value is not None else "—"))
    rows = "".join("<tr>" + "".join(f"<td>{esc(row.get(k))}</td>" for k in
                      ("case_id","category","profile","recall","answer_proxy_pass","failures","error","answer"))
                   + "</tr>" for row in report["rows"])
    summary = "".join(f"<li>{esc(p['key'])}: {esc(p['metrics'])}</li>" for p in report["profiles"])
    reviews = "".join(f"<li>{esc(key)}: {esc(value)}</li>" for key,value in report["human_reviews"].items())
    return ("<!doctype html><html lang='en'><meta charset='utf-8'><title>MemoryLab evaluation</title>"
            "<style>body{font:16px system-ui;margin:2rem;color:#182936}table{border-collapse:collapse;width:100%;}"
            "td,th{border:1px solid #ccd4d8;padding:.6rem;vertical-align:top}th{background:#e8eef1}"
            "td{overflow-wrap:anywhere}</style><h1>MemoryLab evaluation</h1>"
            f"<p>{esc(report['dataset'])} · {esc(report['created_at'])}</p><p>{esc(report['scope'])}</p>"
            f"<h2>Profile metrics</h2><ul>{summary}</ul><h2>Case results</h2><table><thead><tr>"
            "<th>Case</th><th>Category</th><th>Profile</th><th>Recall</th><th>Answer proxy</th>"
            "<th>Failures</th><th>Error</th><th>Answer</th></tr></thead>"
            f"<tbody>{rows}</tbody></table><h2>Human reviews</h2><ul>{reviews}</ul></html>")


def save_report(report, folder=OUTPUT_DIR):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    # IDs in the filename are generated here, never supplied by an uploaded report.
    path = folder / ("evaluation_" + uuid.uuid4().hex + ".json")
    with path.open("x", encoding="utf-8") as out:
        out.write(json_report(report))
    return path
