# Portfolio engineering audit

This pass builds on the previously merged reliability, retrieval, Evaluation Studio and responsive UI changes. The underlying research datasets, historical reports and model limitations remain intact.

| Audit finding | Resolution |
|---|---|
| Search or answer results were considered current when only the returned hits matched; new candidates and empty results were missed. | Fingerprint the complete active candidate set before retrieval and verify it before displaying results. Include DB and model settings in result identity. |
| Oversized topic or fact text could be saved, then cause every retrieval request to fail. | Share the retrieval size limits with storage validation and form controls; reject new invalid inputs without modifying data. Legacy records and history are not silently truncated. |
| A malformed model citation with an extremely long numeric ID could fail integer conversion in the answer view. | Compare ID strings and show the citation warning instead. |
| A partial or invalid HTTP response could escape expected model-connection error handling. | Convert HTTP protocol failures to recoverable transport errors. |
| URL parsing can strip whitespace, and missing examples can lead to configuration drift. | Reject whitespace/control characters in Ollama URLs; test the example keys against the loader. The temporary demo directory is internal and set by the launcher. |
| Error notices could disappear on unrelated reruns, leaving misleading empty results. | Persist validation/connection errors in the request state and display only the applicable empty, error, stale or success state. |
| Native tabs could return to the first tab during a Streamlit rerun, interrupting a multi-step review. | Use keyed, state-tracking native tabs; assert selection retention in the real browser and wait for script transitions during recording. |
| Unused research-script imports and an obsolete README recording placeholder. | Remove unused imports while retaining historical patchable HTTP imports; add tested recording, documentation and resume bullets. |

The previously approved platform upgrades are versioned and transactional storage/configuration, model-aware hybrid retrieval with a persistent embedding cache, and an isolated Evaluation Studio with report comparison and human evidence review. The responsive four-workspace redesign is also retained.

## Verification scope

- Parse all tracked Python and JSON sources, check local Markdown links and documented environment keys.
- Unit and integration regression tests; Streamlit AppTest for stale results, empty-set changes, errors and malformed model citations.
- Cross-platform CI with strict Python compilation, dependency checks, database migration and fictional benchmarks; Chromium desktop/mobile regression checks.
- Real 30–45 second Playwright recording from the disposable database, with asserted history, evidence and benchmark outcomes. No data from a user database is shared.
- Live Ollama model correctness is not certified by the offline tests. No independent accuracy or formal full accessibility claim is made.
