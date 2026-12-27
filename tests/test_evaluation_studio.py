"""Evaluation tests use labelled fictional fixtures, not a live model."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from dataclasses import replace

from answer_generator import NO_MEMORY_ANSWER
from evaluation_studio import (Profile, compare_reports, csv_report, evaluate, html_report,
                               json_report, load_dataset, record_review, save_report, score_answer)
from runtime_config import OllamaSettings


class EvaluationStudioTests(unittest.TestCase):
    def setUp(self):
        self.data, self.digest = load_dataset()
        self.profile = Profile("keyword", None)

    def test_offline_benchmark_and_progress(self):
        progress = []
        report = evaluate(self.data, self.digest, [self.profile], progress=lambda a,b: progress.append((a,b)))
        stats = report["profiles"][0]["metrics"]
        self.assertEqual(stats["cases"], 12)
        self.assertEqual(stats["retrieval_scored"], 9)
        self.assertEqual(stats["errors"], 0)
        self.assertEqual(stats["answer_scored"], 0)
        self.assertIsNone(stats["answer_proxy_rate"])
        self.assertEqual(progress[-1], (12, 12))
        self.assertEqual(json.loads(json_report(report))["dataset_sha256"], self.digest)

    def test_dataset_rejects_duplicate_and_inactive_expected_evidence(self):
        invalid = copy.deepcopy(self.data)
        invalid["cases"].append(copy.deepcopy(invalid["cases"][0]))
        with self.assertRaisesRegex(ValueError, "Duplicate case"):
            load_dataset(json.dumps(invalid).encode())
        invalid = copy.deepcopy(self.data)
        case = next(c for c in invalid["cases"] if c["expected_memory_ids"])
        next(m for m in case["memories"] if m["id"] == case["expected_memory_ids"][0])["active"] = False
        with self.assertRaisesRegex(ValueError, "Invalid expected evidence"):
            load_dataset(json.dumps(invalid).encode())

    def test_supported_answers_require_expected_citations_and_phrase(self):
        case = next(c for c in self.data["cases"] if c["expected_memory_ids"])
        ids = case["expected_memory_ids"]
        answer = " ".join(case["expected_phrases"] + [f"[M{i}]" for i in ids])
        self.assertTrue(score_answer(answer, case, set(ids))["answer_proxy_pass"])
        self.assertFalse(score_answer(answer+" [M999]", case, set(ids))["answer_proxy_pass"])
        self.assertFalse(score_answer("Unrelated [M1]", case, set(ids))["answer_proxy_pass"])

    def test_abstention_disclaimer_is_not_a_pass(self):
        case = next(c for c in self.data["cases"] if c["expect_abstention"])
        self.assertTrue(score_answer(NO_MEMORY_ANSWER, case, set())["answer_proxy_pass"])
        self.assertFalse(score_answer(NO_MEMORY_ANSWER + " Probably yes.", case, set())["answer_proxy_pass"])

    def test_answer_error_is_not_scored(self):
        def fail(*args, **kwargs):
            raise OSError("model offline")
        report = evaluate(self.data, self.digest, [Profile("keyword", "fake:1")], answer_fn=fail)
        self.assertEqual(report["profiles"][0]["metrics"]["errors"], 12)
        self.assertEqual(report["profiles"][0]["metrics"]["answer_scored"], 0)

    def test_regression_requires_same_data_and_embedding_tag(self):
        a = evaluate(self.data, self.digest, [self.profile])
        b = evaluate(self.data, self.digest, [self.profile])
        self.assertTrue(compare_reports(a, b))
        b["dataset_sha256"] = "changed"
        with self.assertRaisesRegex(ValueError, "dataset digest"):
            compare_reports(a, b)
        b["dataset_sha256"] = self.digest
        b["embedding_model"] = "different"
        with self.assertRaisesRegex(ValueError, "embedding model"):
            compare_reports(a, b)

    def test_safe_exports_and_independent_review(self):
        report = evaluate(self.data, self.digest, [Profile("keyword", "mock:1")],
                          answer_fn=lambda *args, **kwargs: "=1+1<script>")
        row = report["rows"][0]
        record_review(report, row["profile"], row["case_id"], "unsupported", "No evidence.")
        self.assertEqual(len(report["human_reviews"]), 1)
        self.assertIn("'=1+1<script>", csv_report(report))
        self.assertIn("&lt;script&gt;", html_report(report))
        self.assertNotIn("<script>", html_report(report))
        with tempfile.TemporaryDirectory() as folder:
            a, b = save_report(report, Path(folder)), save_report(report, Path(folder))
            self.assertNotEqual(a, b)
            self.assertEqual(json.loads(a.read_text())["run_id"], report["run_id"])


if __name__ == "__main__":
    unittest.main()
