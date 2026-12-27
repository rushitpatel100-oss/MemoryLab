"""Exercise actual storage transactions; no AST extraction or Streamlit required."""
import tempfile
import unittest
from pathlib import Path

from memory_store import (
    active_topic_memories, get_history, save_baseline_memory,
    save_reviewed_memory, setup_database,
)
from memory_review import baseline_review_key

ROOT = Path(__file__).resolve().parents[1]


class DemoBaselineProtectionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="memorylab_demo_guard_test_")
        self.addCleanup(temporary.cleanup)
        self.db = Path(temporary.name) / "fictional.sqlite3"
        setup_database(self.db)

    def save(self, topic, fact, *, demo=True, confirmed=False, expected=None):
        ids = [row["id"] for row in active_topic_memories(topic, self.db)] if expected is None else expected
        return save_baseline_memory(topic, fact, ids, demo_mode=demo,
                                    confirmed=confirmed, db_path=self.db)

    def rows(self):
        return [(r["topic"], r["fact"], r["active"])
                for r in reversed(get_history(self.db))]

    def test_first_demo_memory_is_allowed(self):
        self.assertEqual(self.save("orchid-demo", "Maple Room."), 1)
        self.assertEqual(self.rows(), [("orchid-demo", "Maple Room.", 1)])

    def test_existing_demo_topic_cannot_be_bulk_superseded(self):
        self.save("orchid-demo", "Maple Room.")
        with self.assertRaisesRegex(ValueError, "demo cannot bulk-replace"):
            self.save("orchid-demo", "Front desk.", confirmed=True)
        self.assertEqual(self.rows(), [("orchid-demo", "Maple Room.", 1)])

    def test_demo_guard_normalizes_topic_before_checking(self):
        self.save("Orchid  Demo", "Maple Room.")
        with self.assertRaisesRegex(ValueError, "demo cannot bulk-replace"):
            self.save(" orchid DEMO ", "Front desk.", confirmed=True)
        self.assertEqual(self.rows(), [("orchid demo", "Maple Room.", 1)])

    def test_new_topic_still_works_in_demo(self):
        self.save("orchid-demo", "Maple Room.")
        self.save("other-demo", "A different fact.")
        self.assertEqual(len(self.rows()), 2)
        self.assertTrue(all(row[2] == 1 for row in self.rows()))

    def test_normal_research_baseline_behavior_remains_available(self):
        self.save("orchid-demo", "Maple Room.", demo=False)
        self.save("orchid-demo", "Front desk.", demo=False, confirmed=True)
        self.assertEqual(self.rows(), [
            ("orchid-demo", "Maple Room.", 0), ("orchid-demo", "Front desk.", 1)
        ])

    def test_normal_baseline_requires_confirmation(self):
        self.save("orchid-demo", "Maple Room.", demo=False)
        with self.assertRaisesRegex(ValueError, "confirmation"):
            self.save("orchid-demo", "Front desk.", demo=False)
        self.assertEqual(self.rows(), [("orchid-demo", "Maple Room.", 1)])

    def test_stale_confirmation_never_supersedes_unreviewed_fact(self):
        first = self.save("orchid-demo", "Maple Room.", demo=False)
        save_reviewed_memory("orchid-demo", "Drying rack.", {first: "keep"},
                             [first], self.db)
        with self.assertRaisesRegex(ValueError, "Active memories changed"):
            self.save("orchid-demo", "Front desk.", demo=False,
                      confirmed=True, expected=[first])
        self.assertEqual(len(self.rows()), 2)
        self.assertTrue(all(row[2] == 1 for row in self.rows()))

    def test_stale_empty_topic_does_not_overwrite_first_fact(self):
        self.save("orchid-demo", "Maple Room.", demo=False)
        with self.assertRaisesRegex(ValueError, "Active memories changed"):
            self.save("orchid-demo", "Front desk.", demo=False, expected=[])
        self.assertEqual(self.rows(), [("orchid-demo", "Maple Room.", 1)])

    def test_confirmation_key_binds_to_exact_record_set(self):
        self.assertEqual(baseline_review_key("Topic", "fact", [2, 1]),
                         baseline_review_key("topic", "fact", [1, 2]))
        self.assertNotEqual(baseline_review_key("topic", "fact", [1]),
                            baseline_review_key("topic", "fact", [1, 2]))

    def test_demo_button_is_disabled_despite_acknowledgement(self):
        source = (ROOT / "ui/experiments.py").read_text(encoding="utf-8")
        self.assertIn("demo_bulk_overwrite_blocked =", source)
        self.assertIn("or demo_bulk_overwrite_blocked,", source)
        self.assertIn("ISOLATED DEMO SAFEGUARD", source)


if __name__ == "__main__":
    unittest.main()
