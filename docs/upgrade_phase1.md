# Reliability upgrade — Phase 1

This phase hardens the published V1.0 application without changing its research claims, benchmark data or historical result files.

## Changes

- Storage operations live in a UI-independent SQLite module. Research-baseline overwrites validate the acknowledged active ID set inside the write transaction. The isolated demo still prohibits broad replacement of existing topics.
- New topics use canonical Unicode, case and whitespace normalization. Existing topics are matched canonically without rewriting old records or merging/deleting history; their displayed historical labels remain as stored.
- Smart Memory Review no longer refuses topics with more than ten active records. Users can review every record without a model and continue manually when local AI is unavailable. Large AI reviews can still take time.
- The two human-signoff dashboards compare the current file fingerprint against the loaded snapshot inside a cooperating-writer SQLite lock. Original JSON remains compatible; new local lock sidecars contain no review content. Frozen Phase 13 documents cannot be overwritten through the save API.
- Semantic retrieval rejects incomplete batches, malformed numeric vectors and non-finite values rather than dropping memories. Malformed chat responses have explicit error or abstention paths. Request character limits reject excessive inputs without intentionally clipping facts; these are not tokenizer-aware context guarantees.
- Startup validates the database path, basic schema and demo isolation before opening memory storage. The default Streamlit bind address is loopback. The demo launcher, not a manually set flag, is responsible for creating its temporary database. See the environment-variable template.
- Benchmark validation rejects repeated conflict case identifiers and cross-topic replacement targets; the authored datasets have not changed.

## Verification

Run from the repository root:

```bash
python -m unittest discover -s tests -q
python -m compileall -q .
python -m scripts.evaluate_downstream_memory
python -m scripts.v1_release_readiness --check-models
```

The Phase 1 offline suite was exercised on macOS using Python 3.12 and 3.15. The 14 reviewed-state scenarios, 7/14 append-only exact states and 4/14 overwrite exact states retained their previous outcomes. These are authored storage outcomes, not independent answer-accuracy measurements.

Live Streamlit and Ollama checks require an installed compatible Streamlit environment and running local models. The review environment lacked Streamlit and disallowed local endpoint access. Do not treat the offline results as a complete live-release certification.

## Next phases

Configuration and schema migration improvements, a reproducible dependency installation, CI with real UI coverage, scalable retrieval and the evaluation dashboard remain follow-up work. Historical research CLI workflows remain separate; concurrency guarantees added here apply to the two interactive human-signoff files, not every research report writer.
