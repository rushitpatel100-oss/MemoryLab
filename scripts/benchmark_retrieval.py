"""Synthetic cache/performance benchmark. No Ollama, personal data or network."""
import argparse
import hashlib
import json
import tempfile
from contextlib import closing
from pathlib import Path

from memory_store import connect, setup_database
from retrieval_service import EmbeddingCache, RetrievalService
from runtime_config import RetrievalSettings


class SyntheticEmbedder:
    """Deterministic 16-dimensional fixture; timings are not live model latency."""
    def __init__(self):
        self.inputs = 0
    def embedding_fingerprint(self):
        return "synthetic-fixture-v1"
    def embed(self, texts):
        self.inputs += len(texts)
        vectors = []
        for text in texts:
            if "telescope" in text:
                vectors.append([1.0] + [0.0] * 15)
            else:
                digest = hashlib.sha256(text.encode()).digest()
                vectors.append([0.0] + [float(byte) / 255 for byte in digest[:15]])
        return {"embeddings": vectors}


def benchmark_size(size):
    if not 1 <= size <= 100_000:
        raise ValueError("Size must be between 1 and 100000.")
    with tempfile.TemporaryDirectory(prefix="memorylab_bench_") as folder:
        db = Path(folder) / "synthetic.db"
        setup_database(db)
        with closing(connect(db)) as conn, conn:
            conn.executemany("INSERT INTO memories(id,topic,fact,created_at) VALUES(?,?,?,?)",
                             [(i,"inventory","Telescope at the observatory." if i==1 else f"Inventory object {i}.","synthetic")
                              for i in range(1,size+1)])
            records = [dict(row) for row in conn.execute("SELECT * FROM memories")]
        provider = SyntheticEmbedder()
        engine = RetrievalService(provider, cache=EmbeddingCache(db), settings=RetrievalSettings(batch_size=128))
        cold = engine.search("Where is the telescope?", records)
        warm = engine.search("Where is the telescope?", records)
        return {"memories":size, "cold_embedded":cold.embedded_memories+1,
                "warm_embedded":warm.embedded_memories+1, "warm_cache_hits":warm.cache_hits,
                "cold_ms":round(cold.elapsed_ms,2), "warm_ms":round(warm.elapsed_ms,2),
                "fixture_recall_at_3":int(any(x["memory"]["id"]==1 for x in warm.hits))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", nargs="+", type=int, default=[100,1000,10000])
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        report = {"method":"synthetic 16-dimensional fixture; not actual Ollama performance",
                  "results":[benchmark_size(n) for n in args.sizes]}
        payload=json.dumps(report, indent=2)+"\n"
        if args.output:
            with args.output.open("x", encoding="utf-8") as out:
                out.write(payload)
        print(payload, end="")
        return 0
    except (OSError, ValueError) as exc:
        print("Benchmark failed:",exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
