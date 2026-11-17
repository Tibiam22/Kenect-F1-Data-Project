# Hands-on development roadmap

Use Codex as a tutor/reviewer:
1. Explain a module and propose one small exercise.
2. Let the developer implement it.
3. Review the diff and test evidence.
4. Avoid broad rewrites and unconfirmed rule changes.

Next exercises:
- Verify the real gaming-PC-to-laptop UDP path and three real lap/sector timings.
- Migrate SQLite to PostgreSQL without losing source IDs or integer milliseconds.
- Model explicit sector records with uniqueness and foreign-key constraints.
- Decide the official tie rule before implementing new SQL rankings/gaps.
- Add CSV export and restart/repeat-attempt tests.
- Replace polling with FastAPI SSE and verify two-browser updates.
- Capture comparable car/assist/setup metadata.
- Persist distance-aligned telemetry samples and compute loss zones.
- Add dbt for tested reporting transformations when needed.
- Add Airflow for genuine recurring post-event batch/export/email work.
- Add LLM wording only after calculations produce evidence-backed observations.

Demonstrate:
raw UDP -> validation -> stable lap attribution -> SQL metrics -> driver explanation,
then show duplicates/invalid data being handled and replay reproducing results.

Keep raw evidence and separate excluded, invalid, pending, provisional and final
results. Do not describe decorative terrain as real measured elevation.
