# MemoryLab engineering upgrade

This upgrade preserves all seven original memory functions, human review and research scripts, and adds a separate Evaluation Studio. The redesigned interface now organizes these workflows into dedicated sidebar pages; see [UI guide](ui_workspace.md). The published V1.0 release is unchanged.

## Configuration and migrations

Copy the root `.env.example` to `.env` to customize database path, local Ollama URL, model tags, request timeout, retrieval mode, threshold, top K or embedding batch size. Process environment values override the file. Values are validated at startup; network endpoints must be HTTP loopback addresses. Model absence does not prevent keyword search or manual review.

For an existing database, close running sessions and execute:

~~~bash
python -m scripts.migrate_database --backup memorylab-before-v2.db
~~~

The backup is created exclusively (no overwrite). SQLite schema version 2 adds an active-row index and derived embedding table without rewriting stored facts. Migration is transactional and idempotent; a newer unknown database version is refused. To recover, stop the app, preserve the current database under a new name, and restore the backup to the configured database path. Do not commit either file.

## Retrieval

The cache uses the exact stored text digest, active memory ID, embedding model tag, model digest and endpoint identity. Changing text or model settings invalidates a cache entry; superseding a memory prunes its cached vector. Every query still embeds the query text; a warm search reuses matching memory vectors. Cached vectors are private derived data and do not change memory history. The hybrid score combines semantic and IDF-weighted keyword scores (70/30); when semantic retrieval fails, hybrid visibly switches to keyword ranking. Semantic-only search surfaces the error. These scores are ranking heuristics, not calibrated confidence or truth.

Run a repeatable synthetic fixture benchmark:

~~~bash
python -m scripts.benchmark_retrieval --sizes 100 1000 10000
~~~

The observed cold/warm embedding-text counts were 101/1, 1001/1 and 10001/1; the expected target was recovered in the top three at each size. The fixture uses deterministic 16-dimensional vectors rather than Ollama, so no inference-speed claims follow.

## Evaluation Studio

Open the Studio in Streamlit's sidebar. Start with the included 12 labelled fictional cases, or upload a version-1 JSON dataset using [the example](../benchmarks/studio_v1.json) as a schema guide. Select keyword, semantic or hybrid ranking, top K and score threshold; answer generation with up to two local chat-model tags is optional. Runs use isolated case data instead of personal storage. View recall, citation and answer proxies, abstention matrix, latency, errors and fallbacks. Inspect individual evidence and record human review separately.

Export JSON for identical-dataset regression comparisons, CSV for analysis and HTML for a standalone report. A saved report has a unique file name in ignored `results/raw/evaluation_studio`. An exported report may contain uploaded case text or model responses: review before sharing. Match dataset hashes, configured embedding model tags and profile settings before interpreting differences. Model weights can change under a tag; verify the recorded embedding fingerprints when comparing semantic results. Local model prompts cannot guarantee factual attribution.

~~~bash
python -m scripts.run_evaluation_studio
python -m scripts.run_evaluation_studio --mode hybrid --model qwen2.5:1.5b --save
~~~

The first command uses no model and scores 9 retrieval cases; answer metrics remain unscored. Its offline baseline was 66.7% Recall@3 with zero execution errors. The second requires installed Ollama models. Author labels and strict phrase/citation checks are proxies, not a semantic truth verifier.

## Verification

- Core and integration tests: `python -m unittest discover -s tests -v`.
- Actual Streamlit script tests run when Streamlit is installed; they are explicitly skipped otherwise.
- Chromium: install `requirements-dev.txt`, run `python -m playwright install chromium`, then `python -m unittest discover -s tests_e2e -v`.
- CI matrix exercises Python 3.11/3.12 and Linux/macOS/Windows, with a separate browser test. Direct requirements are version-pinned and CI captures resolved package lists; they are not a complete transitive lockfile.
- The offline downstream benchmark's reviewed storage path matched all 14 authored expected memory states. Append-only and topic-wide overwrite reached 7 and 4 respectively. This is an authored storage regression, not an independently validated AI result.

At the time of local implementation, 342 tests were discovered (340 passed, two Streamlit tests skipped because the runtime dependency was unavailable). Real browser, clean dependency installation, live-model behavior and cross-platform CI need successful runs before claiming a verified release.
