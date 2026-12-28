# MemoryLab — Local memory and AI evaluation workspace

MemoryLab stores evolving facts, retrieves evidence for local AI answers, and lets you test whether memory updates, retrieval and abstention behave as expected.

[**Watch the actual 30–45 second app walkthrough (WebM)**](https://github.com/rushitpatel100-oss/MemoryLab/raw/main/assets/demo.webm)

The video is recorded from the real app by Playwright on each code push to `main`. It uses the isolated demo launcher and fictional data, and shows reviewed memory updates, active evidence retrieval and an offline evaluation. If your browser downloads the WebM instead of playing it, open it in a browser or compatible video player. [See the recording workflow and artifacts](https://github.com/rushitpatel100-oss/MemoryLab/actions/workflows/auto-demo.yml).

### Resume highlights

- Built a local-first AI memory QA workspace with Python, Streamlit, SQLite and Ollama, implementing versioned storage and transactional human review to prevent duplicate and stale memory updates while retaining compatible facts.
- Implemented keyword, semantic and hybrid retrieval with model-aware embedding caching; a deterministic 10,000-record synthetic benchmark reduced warm-query embedding inputs from 10,001 to 1, without claiming measured inference speedup.
- Developed a regression evaluation studio with labelled retrieval and abstention cases, citation checks, human evidence review and report exports; added cross-platform automated tests, desktop/mobile browser regression checks and GitHub Actions demo recording.

The original public [V1.0 release](https://github.com/rushitpatel100-oss/MemoryLab/releases/tag/v1.0.0) remains available. This development upgrade retains the original research experiments and adds repeatable engineering checks. MemoryLab is a local research and QA tool, not an automatic truth checker or production-grade assistant.

## Core features

- **Versioned memory:** SQLite stores active and superseded facts; transactional human review preserves unrelated facts and rejects duplicate or stale updates.
- **Hybrid retrieval:** keyword, semantic and hybrid ranking with persistent model-aware embedding caching, bounded batches, and an explicit keyword fallback when local inference is unavailable.
- **Evidence-grounded answers:** configurable local Ollama model, visible source memories, citation warnings and abstention instructions. Always inspect evidence.
- **Evaluation Studio:** compare retrieval methods and up to two answer-model tags, inspect case-level errors and evidence, record human judgments, compare earlier runs, and export JSON, CSV or HTML.
- **Repeatable QA:** isolated fictional demos, offline regression tests, Streamlit AppTest and Chromium browser checks, database migration tests, and a synthetic scaling benchmark.

Use **Memories → Add or update** for selective changes. Manual review is the safe offline default; all three original AI-assisted classification methods remain available. **Experiments → Research baseline** is the deliberately destructive baseline with confirmation safeguards; in an isolated demo it cannot overwrite existing topics.

Start on **Home**: try the free, fictional house-keys example, choose **Remember something** to save a detail, or **Ask MemoryLab** to find it later. The guided example runs through real storage and keyword search in a disposable database; it never changes your workspace. **Memories** and **Ask** are everyday tools; **Evaluation Studio** and **Experiments** are under Advanced. The interface supports native light and dark themes, responsive cards, persistent search results, actionable error and empty states, and browser-tested navigation.

## Tech stack and architecture

Python 3.11+ (3.12 recommended) · Streamlit · SQLite · Ollama · all-minilm · Qwen 2.5 1.5B · unittest · Playwright

~~~mermaid
flowchart LR
  U[Memory workspace] --> S[Reviewed storage]
  S --> D[(SQLite history and vector cache)]
  U --> R[Hybrid / semantic / keyword retrieval]
  D --> R
  R --> O[Local Ollama]
  R --> A[Answer and visible evidence]
  O --> A
  E[Evaluation Studio] --> F[Fictional or imported labelled cases]
  F --> R2[Separate retrieval and answer runs]
  R2 --> O
  R2 --> X[Metrics, human review and exports]
~~~

Core application model calls use a validated loopback-only Ollama endpoint. The evaluation workspace uses separate labelled case data, never the personal memory database. Vectors, local databases, model weights, configuration and raw reports are excluded from Git.

## Quick start

Prerequisites: Python 3.11 or later, Git, and [Ollama](https://ollama.com/download) **only if you want model-backed retrieval or answers**. Keyword search, manual review and retrieval-only evaluations work without Ollama.

### macOS / Linux

~~~bash
git clone https://github.com/rushitpatel100-oss/MemoryLab.git
cd MemoryLab
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m scripts.launch_v1_demo
~~~

### Windows (Command Prompt)

~~~bat
git clone https://github.com/rushitpatel100-oss/MemoryLab.git
cd MemoryLab
py -3.12 -m venv .venv
.venv\Scripts\activate.bat
python -m pip install -r requirements.txt
python -m scripts.launch_v1_demo
~~~

Open **Memories** and verify the **ISOLATED DEMO MODE** banner. The launcher creates a disposable SQLite database and cleans it up when the app closes. If port 8501 is occupied, specify an available port with `--port 8505`. Use fictional test data. Use the sidebar to navigate between workspaces. On mobile, open the sidebar using the menu control.

### Enable local AI

~~~bash
ollama pull all-minilm
ollama pull qwen2.5:1.5b
python -m scripts.v1_release_readiness --check-models
~~~

Copy [`.env.example`](.env.example) to `.env` if you want custom settings. The app loads that file; process environment values override it. No API key is required. To run with a persistent database instead of demo mode:

~~~bash
python -m streamlit run app.py --server.address 127.0.0.1
~~~

Before upgrading an existing database, close running app sessions and create a new backup (do not overwrite an earlier backup):

~~~bash
python -m scripts.migrate_database --backup memorylab-before-v2.db
~~~

New databases migrate automatically. See [upgrade and migration notes](docs/upgrade_v2.md) for cache behavior, configuration and recovery.

## Testing

~~~bash
python -m unittest discover -s tests -v
python -m scripts.v1_release_readiness
python -m scripts.evaluate_downstream_memory
python -m scripts.run_evaluation_studio
python -m scripts.benchmark_retrieval --sizes 100 1000 10000
~~~

The core suite and benchmarks work offline with fictional data. The Streamlit tests require the installed runtime. For a real browser smoke test:

~~~bash
python -m pip install -r requirements-dev.txt
python -m playwright install chromium
python -m unittest discover -s tests_e2e -v
~~~

The CI workflow covers Linux, macOS and Windows, Python 3.11/3.12, package checks, compilation, migration and regression tests, plus Chromium on Linux at desktop and mobile viewport sizes. The browser workflow archives fictional UI screenshots for inspection. Direct dependencies are pinned; CI records the resolved installed versions as artifacts. The workflow does not require Ollama or model downloads.

### Re-record the portfolio demo locally

Activate the Python environment from Quick start and install Node.js 22+ and FFmpeg (which includes `ffprobe`). Keep port 8501 free; the recorder refuses to reuse an existing app.

~~~bash
python -m pip install -r requirements.txt
npm ci
npx playwright install chromium
npm run record-demo
~~~

The Playwright configuration starts `python -m scripts.launch_v1_demo --port 8501`, waits for the health endpoint, and forces keyword retrieval. It seeds two fictional facts through the real UI, records the Home screen, a selective update, current-memory search and Evaluation Studio. It validates codec, dimensions, duration (30–45 seconds) and output size before replacing `assets/demo.webm`.

The [auto-demo workflow](.github/workflows/auto-demo.yml) records on pull requests for review and automatically commits only the verified video on main pushes. No access token or API key needs to be configured; the publish job uses GitHub's workflow token and requires permission to push to main. No personal database is accessed. If publication is blocked by branch rules, the successful recording is still available in the workflow's `memorylab-demo` artifact.

## Evaluation and results

The built-in Evaluation Studio suite contains 12 author-labelled development cases (9 scored retrieval cases and 3 expected-abstention cases). By default it runs keyword-only without generating answers. A typical offline result is 66.7% Recall@3 on these nine cases, not a claim of real-world accuracy. Model-based scores and any fallback/error counts must be interpreted together.

The synthetic cache benchmark tracks the number of texts submitted for embedding:

| Fictional active memories | Cold search | Warm search | Cached memory vectors |
|---:|---:|---:|---:|
| 100 | 101 | 1 | 100 |
| 1,000 | 1,001 | 1 | 1,000 |
| 10,000 | 10,001 | 1 | 10,000 |

This is a deterministic synthetic vector fixture, not a measured Ollama speedup. An externally curated holdout, live-model evaluation and multiple blind reviewers remain necessary for accuracy claims.

### Historical research (V1.0)

| Development evaluation | Observation |
|---|---|
| Saved-answer keyword/abstention proxy (28 fictional questions) | Original mode 25/28 proxy matches; strict extraction 5/28, showing severe over-abstention |
| Lexical novelty probe (32 author-crafted answers) | Flagged 10/22 labelled unsupported answers; falsely flagged 3/9 supported answers |
| Semantic support verifier (same 32 crafted answers) | Classified all 32 as supported; missed all 22 labelled unsupported |
| V1.0 readiness | Owner reported 295 offline tests and manual save/retrieval checks passing |

These small, curated examples are not independent model accuracy, and the 32 crafted candidate answers were not generated by Qwen. Read [historical release notes](docs/v1_release_notes.md) and [acceptance history](docs/v1_acceptance_status.md) for evidence and limitations.

## Documentation

| Resource | Purpose |
|---|---|
| [Workspace UI guide](docs/ui_workspace.md) | Navigation, responsive design and browser checks |
| [Upgrade notes](docs/upgrade_v2.md) | Configuration, migration, tests, cache and studio |
| [Reliability improvements](docs/upgrade_phase1.md) | Phase 1 fixes and verification |
| [Portfolio audit](docs/portfolio_audit.md) | Final bug fixes, verification scope and recording safeguards |
| [Windows quickstart](docs/windows_quickstart.md) | Local installation and troubleshooting |
| [Original architecture](docs/architecture_v1.md) | V1 component boundaries |
| [Demo storyboard](docs/demo_storyboard.md) | Fictional walkthrough |
| [Research journal](docs/research_journal_archive.md) | Historical experiments |
| [Research plan](docs/research_plan.md) | Hypotheses and future work |
| [Publication checklist](docs/publication_checklist.md) | Release and privacy safeguards |

**License:** [MIT](LICENSE). Independently distributed packages and Ollama models retain their own licenses.
