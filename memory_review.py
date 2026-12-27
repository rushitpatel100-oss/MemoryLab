"""Prepare complete human-review proposals, with an offline manual fallback."""

import hashlib
import json
from collections.abc import Callable, Iterable

from memory_text import is_same_stored_fact, normalize_topic


def baseline_review_key(topic: str, fact: str, expected_ids: Iterable[int]) -> str:
    """Bind consent to both the proposed fact and the exact reviewed row set."""
    payload = json.dumps([normalize_topic(topic), fact.strip(), sorted(expected_ids)],
                         ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def prepare_review_items(memories: Iterable[dict], topic: str, fact: str,
                         classifier: Callable | None, *, progress=None) -> tuple[list[dict], bool]:
    """Never skip a record; classifier failures switch remaining work to manual."""
    items = []
    model_failed = False
    for memory in memories:
        if is_same_stored_fact(memory["topic"], memory["fact"], topic, fact):
            proposal = {"relation": "duplicate", "source": "local_rule",
                        "reason": "The same active fact already exists in this topic."}
        else:
            if classifier is not None and not model_failed:
                try:
                    proposal = classifier(memory, topic, fact)
                    if (not isinstance(proposal, dict)
                            or proposal.get("relation") not in ("duplicate", "replaces", "coexists", "uncertain")
                            or not isinstance(proposal.get("reason"), str)):
                        raise ValueError("Invalid review proposal.")
                except (OSError, ValueError):
                    model_failed = True
                    proposal = None
            else:
                proposal = None
            if proposal is None:
                proposal = {"relation": "uncertain", "source": "manual",
                            "reason": "Review both facts manually. No AI recommendation."}
        items.append({"memory": memory, "proposal": proposal})
        if progress is not None:
            progress(len(items))
    return items, model_failed
