"""Exercise actual storage, selective replacement and offline demo search."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from guided_demo import DETAIL, ORIGINAL, UPDATED, build_demo
from memory_store import get_history, save_reviewed_memory, setup_database


class GuidedDemoTests(unittest.TestCase):
    def test_example_lifecycle(self):
        self.assertEqual(build_demo(0).memories, ())
        first = build_demo(1)
        self.assertEqual({row.fact for row in first.memories if row.current}, {ORIGINAL, DETAIL})
        updated = build_demo(2)
        self.assertEqual({row.fact for row in updated.memories if row.current}, {UPDATED, DETAIL})
        self.assertEqual({row.fact for row in updated.memories if not row.current}, {ORIGINAL})
        self.assertEqual(updated.matches, ())
        result = build_demo(3)
        self.assertEqual(result.matches, (UPDATED, DETAIL))
        self.assertNotIn(ORIGINAL, result.matches)

    def test_workspace_is_untouched(self):
        with TemporaryDirectory() as folder:
            live = Path(folder) / "live.db"
            setup_database(live)
            save_reviewed_memory("Personal", "Keep this fact.", {}, [], live)
            before = get_history(live)
            with patch.dict(os.environ, {"MEMORYLAB_DB_PATH": str(live)}):
                build_demo(3)
                build_demo(0)
            self.assertEqual(get_history(live), before)

    def test_invalid_step_rejected(self):
        for invalid in (-1, 4, True, "1", None):
            with self.subTest(step=invalid):
                with self.assertRaisesRegex(ValueError, "Invalid demo step"):
                    build_demo(invalid)


if __name__ == "__main__":
    unittest.main()
