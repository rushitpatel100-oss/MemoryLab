"""Cache-backed semantic and lexical ranking without changing legacy experiments."""
import hashlib
import json
import math
import re
import sqlite3
from collections import Counter
from contextlib import closing
from dataclasses import dataclass
from time import perf_counter

from memory_text import normalize_topic
from memory_store import connect
from model_validation import MAX_TOPIC_CHARS, MAX_FACT_CHARS, MAX_QUESTION_CHARS, validate_text
from runtime_config import RetrievalSettings
from semantic_search import cosine_similarity, validate_embeddings

STOP_WORDS = frozenset("a an and are as at be by can did do does for from had has have how i in is it me my of on or our should that the their this to was were what when where which who why will with you your".split())


def memory_text(record):
    topic = validate_text(record["topic"], "Memory topic", MAX_TOPIC_CHARS)
    fact = validate_text(record["fact"], "Memory fact", MAX_FACT_CHARS)
    return f"{topic}: {fact}"


def text_digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def tokens(text):
    return set(re.findall(r"[^\W_]+", normalize_topic(text))) - STOP_WORDS


def keyword_scores(question, texts):
    query = tokens(question)
    if not query:
        return [0.0] * len(texts)
    features = [tokens(text) & query for text in texts]
    df = Counter(word for document in features for word in document)
    weights = {word: math.log(1 + (len(texts) + 1) / (df[word] + 1)) for word in query}
    total = sum(weights.values())
    return [sum(weights[word] for word in feature) / total for feature in features]


class EmbeddingCache:
    """Private cache tied to the source DB, active ID, exact text and model digest."""
    def __init__(self, db_path):
        self.db_path = db_path

    def load(self, model_key):
        cache = {}
        with closing(connect(self.db_path)) as conn:
            rows = conn.execute(
                "SELECT memory_id,text_hash,vector_json FROM memory_embeddings WHERE model_key=?",
                (model_key,))
            for row in rows:
                try:
                    vector = json.loads(row["vector_json"])
                    validate_embeddings([vector], 1)
                except (ValueError, TypeError, OverflowError):
                    continue
                cache[row["memory_id"]] = (row["text_hash"], vector)
        return cache

    def write(self, model_key, records):
        if not records:
            return
        with closing(connect(self.db_path)) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            # Never cache an obsolete snapshot if a concurrent review changed it.
            ids = [record[0] for record in records]
            placeholders = ",".join("?" for _ in ids)
            current = {row["id"]: text_digest(f"{row['topic']}: {row['fact']}")
                       for row in conn.execute("SELECT id,topic,fact FROM memories WHERE active=1 "
                                               f"AND id IN ({placeholders})", ids)}
            for mid, digest, vector in records:
                if current.get(mid) != digest:
                    continue
                conn.execute("DELETE FROM memory_embeddings WHERE memory_id=? AND model_key<>?",
                             (mid, model_key))
                conn.execute(
                    "INSERT INTO memory_embeddings(memory_id,model_key,text_hash,vector_json) "
                    "VALUES(?,?,?,?) ON CONFLICT(memory_id,model_key) DO UPDATE SET "
                    "text_hash=excluded.text_hash,vector_json=excluded.vector_json",
                    (mid, model_key, digest, json.dumps(vector, allow_nan=False, separators=(",", ":"))))


@dataclass
class RetrievalResult:
    hits: list[dict]
    mode: str
    candidates: int
    cache_hits: int = 0
    embedded_memories: int = 0
    elapsed_ms: float = 0.0
    fallback_reason: str | None = None
    model_key: str | None = None


class RetrievalService:
    def __init__(self, client, *, cache=None, settings=RetrievalSettings()):
        self.client = client
        self.cache = cache
        self.settings = settings

    def search(self, question, memories, *, mode=None, top_k=None,
               minimum_score=None) -> RetrievalResult:
        start = perf_counter()
        mode = self.settings.mode if mode is None else mode
        top_k = self.settings.top_k if top_k is None else top_k
        minimum = self.settings.minimum_score if minimum_score is None else minimum_score
        if (mode not in ("hybrid", "semantic", "keyword") or type(top_k) is not int
                or not 1 <= top_k <= 100 or not 0 <= minimum <= 1):
            raise ValueError("Invalid retrieval settings.")
        if not 1 <= self.settings.batch_size <= 256:
            raise ValueError("Invalid embedding batch size.")
        question = validate_text(question, "Question", MAX_QUESTION_CHARS)
        records = list(memories)
        if not question.strip() or not records:
            return RetrievalResult([], mode, len(records))
        if any(type(r.get("id")) is not int or r["id"] < 1 for r in records):
            raise ValueError("Retrieval requires positive integer memory IDs.")
        if len({r["id"] for r in records}) != len(records):
            raise ValueError("Retrieval requires unique memory IDs.")
        texts = [memory_text(record) for record in records]
        lexical = keyword_scores(question, texts)
        scores = [0.0] * len(records)
        hits = misses = 0
        fallback = None
        model_key = None
        if mode != "keyword":
            try:
                model_key = self.client.embedding_fingerprint()
                query = self._embed([question])[0]
                cache = self.cache.load(model_key) if self.cache else {}
                vectors = [None] * len(records)
                missing = []
                for i, (record, text) in enumerate(zip(records, texts)):
                    digest = text_digest(text)
                    cached = cache.get(record["id"])
                    if cached is not None and cached[0] == digest and len(cached[1]) == len(query):
                        vectors[i] = cached[1]
                        hits += 1
                    else:
                        missing.append(i)
                for begin in range(0, len(missing), self.settings.batch_size):
                    indexes = missing[begin:begin + self.settings.batch_size]
                    batch = self._embed([texts[i] for i in indexes])
                    validate_embeddings([query, *batch], len(batch) + 1)
                    writes = []
                    for i, vector in zip(indexes, batch):
                        vectors[i] = vector
                        writes.append((records[i]["id"], text_digest(texts[i]), vector))
                    misses += len(indexes)
                    if self.cache is not None:
                        self.cache.write(model_key, writes)
                scores = [cosine_similarity(query, vector) for vector in vectors]
            except (ValueError, OSError, sqlite3.Error) as exc:
                if mode != "hybrid":
                    raise
                mode, fallback = "keyword", str(exc)
                scores = [0.0] * len(records)
        ranked = []
        for record, semantic, keyword in zip(records, scores, lexical):
            score = keyword if mode == "keyword" else (
                semantic if mode == "semantic" else 0.70 * max(semantic, 0.0) + 0.30 * keyword)
            if score > 0 and score >= minimum:
                ranked.append({"memory": record, "similarity": score,
                               "semantic_score": semantic if mode != "keyword" else None,
                               "keyword_score": keyword})
        ranked.sort(key=lambda row: (-row["similarity"], -row["memory"]["id"]))
        return RetrievalResult(ranked[:top_k], mode, len(records), hits, misses,
                               (perf_counter() - start) * 1000, fallback, model_key)

    def _embed(self, texts):
        result = self.client.embed(texts)
        if not isinstance(result, dict):
            raise ValueError("Ollama returned an invalid embedding response.")
        return validate_embeddings(result.get("embeddings"), len(texts))
