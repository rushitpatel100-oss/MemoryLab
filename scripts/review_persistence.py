"""Compare-and-swap persistence for local human review documents.

The JSON format remains unchanged. A separate SQLite file serializes writers
across processes on a local filesystem and releases its lock on process exit.
"""

import hashlib
import json
import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path


class ReviewDocument(dict):
    """A review payload carrying its last-read fingerprint outside the JSON."""

    def __init__(self, data, fingerprint=None):
        super().__init__(data)
        self.fingerprint = fingerprint


def read_review_document(path):
    raw = Path(path).read_bytes()
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("Review file must contain a JSON object.")
    return ReviewDocument(data, hashlib.sha256(raw).hexdigest())


def save_review_document(document, path, *, locked_field=None):
    """Reject stale writes and never overwrite an already frozen document."""
    if not isinstance(document, ReviewDocument):
        raise ValueError("Load the review before saving changes.")
    path = Path(path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = path.with_name(path.name + ".lock.sqlite3")
    try:
        with closing(sqlite3.connect(lock_path, timeout=5)) as lock, lock:
            lock.execute("BEGIN IMMEDIATE")
            try:
                current = read_review_document(path)
            except FileNotFoundError:
                current = None
            actual = current.fingerprint if current is not None else None
            if actual != document.fingerprint:
                raise ValueError("Review changed in another session. Reload before saving.")
            if current is not None and locked_field and current.get(locked_field):
                raise ValueError("Reviews are locked; original signoff preserved.")

            payload = (json.dumps(document, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="wb", dir=path.parent, prefix=".review_", suffix=".tmp", delete=False
                ) as out:
                    temporary = Path(out.name)
                    out.write(payload)
                    out.flush()
                    os.fsync(out.fileno())
                os.replace(temporary, path)
                document.fingerprint = hashlib.sha256(payload).hexdigest()
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
    except sqlite3.Error as exc:
        raise OSError("Could not lock the review for saving; try again.") from exc
