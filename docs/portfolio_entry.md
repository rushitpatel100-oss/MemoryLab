# MemoryLab — Portfolio description

## Resume bullets

- Built a local-first AI memory QA workspace with Python, Streamlit, SQLite and Ollama, implementing versioned storage and transactional human review to prevent duplicate and stale memory updates while retaining compatible facts.
- Implemented keyword, semantic and hybrid retrieval with model-aware embedding caching; a deterministic 10,000-record synthetic benchmark reduced warm-query embedding inputs from 10,001 to 1, without claiming measured inference speedup.
- Developed a regression evaluation studio with labelled retrieval and abstention cases, citation checks, human evidence review and report exports; added cross-platform automated tests, desktop/mobile browser regression checks and GitHub Actions demo recording.

## Project overview for a portfolio page

**MemoryLab — Adaptive Memory Research Demonstrator**

I designed and implemented a local-first experimental memory system to investigate how AI assistants should preserve, retrieve and revise remembered facts. The application combines a versioned SQLite store, semantic search with `all-minilm` embeddings, and a locally hosted Qwen model for question answering. A Smart Memory Review interface recommends relationships between existing and proposed facts, but the user decides which facts to keep or supersede; storage transactions reject duplicates and stale updates.

The accompanying reproducible experiments document important limitations as well as working features. In a curated factual-support challenge, lightweight lexical screening missed many wrong-but-familiar claims, while a semantic verifier accepted all proposed answers—including those a single reviewer marked unsupported. Those unsuccessful approaches remain research-only rather than being presented as verified safety gates.

**Technologies:** Python, SQLite, Streamlit, Ollama, Qwen 2.5, all-minilm, GitHub, unittest.

**Validation:** Cross-platform unit and integration tests, Streamlit AppTest, real Chromium browser tests and a recorded fictional-data walkthrough. See the current GitHub CI results for counts. These checks do **not** establish independent model accuracy.

## Recruiter demo summary

A three-to-five-minute screen recording can show a fictional venue moving from Maple Room to Cedar Room while an unrelated projector fact stays active, followed by evidence-based question answering and the limits of small-LLM verification.

Watch the [automated short demo](https://github.com/rushitpatel100-oss/MemoryLab/raw/main/assets/demo.webm) or use [the longer storyboard](demo_storyboard.md) for a narrated, model-backed walkthrough.
