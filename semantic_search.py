"""Local semantic memory retrieval using Ollama's all-minilm embedding model."""
import json
import math
import urllib.request

from model_validation import validate_text


def validate_embeddings(embeddings, expected_count):
    """Reject incomplete, malformed, mixed-dimension or non-finite batches."""
    if not isinstance(embeddings, list) or len(embeddings) != expected_count:
        raise ValueError("Ollama returned the wrong number of embeddings.")
    dimension = None
    for vector in embeddings:
        if not isinstance(vector, (list, tuple)) or not vector:
            raise ValueError("Ollama returned an empty or invalid embedding.")
        if dimension is None:
            dimension = len(vector)
        if len(vector) != dimension:
            raise ValueError("Embedding dimensions must match.")
        try:
            finite = all(type(value) in (int, float) and math.isfinite(value) for value in vector)
        except OverflowError:
            finite = False
        if not finite:
            raise ValueError("Embedding values must be finite numbers.")
    return embeddings


def get_embeddings(sentences):
    """Request and validate embedding vectors from the local Ollama API."""
    data = {"model": "all-minilm", "input": sentences}
    request = urllib.request.Request(
        "http://localhost:11434/api/embed",
        data=json.dumps(data).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST"
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        result = json.load(response)
    if not isinstance(result, dict):
        raise ValueError("Ollama returned an invalid embedding response.")
    return validate_embeddings(result.get("embeddings"), len(sentences))


def cosine_similarity(vector_a, vector_b):
    """Compute a finite cosine score, including zero or very large vectors."""
    validate_embeddings([vector_a, vector_b], 2)
    # Scale first to avoid overflow from squaring or multiplying large values.
    def unit(vector):
        scale = max(abs(value) for value in vector)
        if scale == 0:
            return None
        scaled = [value / scale for value in vector]
        length = math.hypot(*scaled)
        return [value / length for value in scaled]
    a, b = unit(vector_a), unit(vector_b)
    if a is None or b is None:
        return 0.0
    return max(-1.0, min(1.0, math.fsum(x * y for x, y in zip(a, b))))


def find_similar(question, memories):
    """Rank every candidate or fail explicitly; never drop incomplete results."""
    question = validate_text(question, "Question", 4000)
    if not question.strip() or not memories:
        return []
    sentences = [question]
    for memory in memories:
        topic = validate_text(memory["topic"], "Memory topic", 512)
        fact = validate_text(memory["fact"], "Memory fact", 12000)
        sentences.append(f"{topic}: {fact}")
    embeddings = validate_embeddings(get_embeddings(sentences), len(sentences))

    question_vector = embeddings[0]
    results = [
        {"memory": memory, "similarity": cosine_similarity(question_vector, vector)}
        for memory, vector in zip(memories, embeddings[1:])
    ]
    return sorted(results, key=lambda item: item["similarity"], reverse=True)
