# Telegram Controls Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans for inline execution.

**Goal:** Inspect and manually run the parser from Telegram while the laptop is on.

**Architecture:** CollectionControl owns the shared async lock, callback into the existing run_cycle, and read-only health queries. Handlers authenticate via existing OwnerMiddleware. App wiring shares one coordinator with APScheduler and the router.

**Tech Stack:** Python 3.12, aiogram 3, APScheduler 3, SQLAlchemy async, pytest.

**Spec:** docs/superpowers/specs/2026-12-12-telegram-controls-design.md

## Global Constraints

- No Windows/Docker autostart or keep-awake settings.
- Preserve existing source and notification semantics; no schema/dependency changes.
- Both commands owner-only; no parallel collection or second polling process.

## Review Focus

- A scheduled run must wait rather than disappear when a manual run holds the lock.
- Cancellation, failed acknowledgements and runner exceptions must release the lock.
- /health must not fetch sources or expose unescaped/oversized error text.
- Fetch success with a failed Telegram send must not be reported as delivered.
- Failed processing must appear as the latest failed source attempt.

## Task 1: Coordinator and health report

Files: src/vacancy_bot/control.py, tests/test_control.py.

- [x] Add failing concurrency, cancellation, validation and database-report tests.
- [x] Implement the shared lock and bounded read-only health report; run focused tests.

## Task 2: Owner commands and app wiring

Files: src/vacancy_bot/app.py, bot/handlers.py; tests/test_app.py, test_bot_handlers.py.

- [x] Add failing tests for routing, owner gating, argument validation and crash history.
- [x] Return cycle results and record processing failures; wire the shared coordinator.
- [x] Run focused tests, independent review and full pytest -W error. Final:533 passed; review findings reproduced and resolved.
- [x] Deploy only this patch and verify hh/Telegram. Owner handlers delivered replies72–74; hh fetched116 (run102), pending0, container running without restarts. Publish the checked change in a stacked PR.
