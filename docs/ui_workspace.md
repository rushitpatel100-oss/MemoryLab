# Workspace interface

The frontend uses native Streamlit navigation and controls, with a shared local stylesheet and light/dark themes. It introduces no new runtime dependency, network font or backend model.

## Navigation

| Workspace | Task |
|---|---|
| Memories → Library | Browse and filter active facts; view record IDs, status and dates |
| Memories → Add or update | Review a proposed fact, keep compatible facts, and explicitly confirm selective supersession. Manual review is the offline default. |
| Memories → History | Inspect active/superseded facts; filter and paginate |
| Ask → Find evidence | Retrieve related facts with keyword, semantic or hybrid retrieval |
| Ask → Generate answer | Generate a local model answer, inspect citations and visible evidence |
| Evaluation Studio | Run labelled cases, inspect metrics and human reviews, compare reports, export |
| Experiments | Run the with/without-memory pilot and guarded bulk-replacement research baseline |

The two standalone review dashboards retain their original start commands and share styling. Evaluation Studio does not open the memory database. All memory writes still go through the existing transaction functions. The isolated demo's bulk-replace safeguard remains enforced.

## Design system

The theme uses local Source Sans, slate text, teal primary actions, and visible widget borders. Primary actions are at least 44px tall in the main content; long text wraps and multi-column content stacks below 640px. Desktop content is width-limited for readability. Native sidebar navigation, tabs, labelled widgets, error/status messages and focus behavior remain intact. Tables scroll within their native widgets. Native Streamlit preferences choose the light or dark palette.

Search/answer results are kept in session state, not in SQLite. Changed inputs, relevant runtime settings or any change to the active candidate set require a new search, even if the original result was empty. Failed actions retain recovery feedback until inputs change or the user retries. The evaluation results tab identifies the latest completed report. Error messages explain recovery; technical details are available separately. No raw model or stored memory content is inserted as HTML.

## Verify

```bash
python -m pip install -r requirements-dev.txt
python -W error -m compileall -q .
python -m unittest discover -s tests -v
python -m playwright install chromium
python -m unittest discover -s tests_e2e -v
```

Tests exercise the configured palette's WCAG AA contrast ratios for body text and primary actions, the manual review and duplicate safeguards, blank/changed inputs, model outage feedback and offline evaluation. Browser regression checks exercise the real app at 1280px desktop and 390px mobile viewports, navigation, page errors, fixed-toolbar overlap, selected-tab text contrast and horizontal overflow. The fictional screenshots are saved to Git-ignored `results/raw/ui_screenshots` and uploaded by CI. These are targeted checks, not a formal accessibility audit or independent model accuracy certification.
