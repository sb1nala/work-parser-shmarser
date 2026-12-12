# Per-source Delivery Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans for inline execution.

**Goal:** Deliver hh and other ready cards before slow later sources finish.

**Architecture:** Optional source membership filter on repo.unnotified and send_unnotified. run_cycle sends each source batch and retains the global fallback; one failure pauses delivery attempts until the next cycle while collection continues.

**Tech Stack:** Python3.12, aiogram, SQLAlchemy async, pytest/PostgreSQL.

**Spec:** docs/superpowers/specs/2026-12-12-source-delivery-design.md

## Global Constraints

- Preserve quiet runs, saved owner choices/history, global collection lock and Telegram pacing/retry behavior.
- No schema/dependency, source-fetch, schedule or laptop-startup changes.

## Review Focus

- A later source may close an old pending card: do not send it early.
- Cross-source merges and the final fallback must not resend a persisted notification.
- A delivery error must not retry on every following source or stop collection.
- Disconnected-source pending work and empty-source cycles retain the old final queue behavior.

## Task

Files: src/vacancy_bot/app.py, bot/notifier.py, db/repo.py; tests/test_app.py, test_notifier.py.

- [x] Add failing ordering, source-scoping, dedup, quiet/failure/fallback regression tests.
- [x] Implement source-scoped early batches and compatible error propagation; run focused tests.
- [x] Review and run complete pytest -W error.
- [x] Deploy the isolated patch; verify batch logs precede later fetches, preserve queue/history, commit and publish a stacked PR.

Final verification:567 tests passed with -W error. Live hh batch completed at12:49:36.807 UTC before T-Bank HTTP response at12:49:37.115 UTC; sent0 (no synthetic production vacancies/history resets). Container running without restarts. Positive sent/notified-before-slow-fetch behavior covered by PostgreSQL integration test.
