# Relevance Filter Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Reduce unrelated notifications without dropping data/ML internships with sparse descriptions.

**Architecture:** Optional keyword groups in Criteria feed the existing evaluate function. The ingest path refreshes decisions and safely separates merged postings when their decisions diverge. Telegram renders an uncertainty flag.

**Tech Stack:** Python 3.12, BeautifulSoup (existing dependency), SQLAlchemy async, pytest/testcontainers.

**Spec:** docs/superpowers/specs/2026-12-12-relevance-filter-design.md

## Global Constraints

- Preserve statuses, notification history, first-seen times and cross-source merge rules.
- Keep old configurations valid; no schema or dependency changes.
- Keep hh tokens only in ignored .env; preserve the running deployment's other sources.

## Review Focus

- Sparse descriptions must retain explicit data/risk/ML titles.
- Mentions of excluded roles in descriptions must not reject data analysts.
- HTML tags/entities and Unicode boundaries must not produce misleading skill matches.
- Re-filtering merged postings must not overwrite another source's decision or violate unique keys.
- Quiet-run notification history and user statuses must survive both ordinary and revived re-filtering.

## Task 1: Rules and uncertainty warning

Files: config/config.yaml, src/vacancy_bot/config.py, filtering.py, domain.py,
bot/messages.py; tests/test_filtering.py, test_config.py, test_bot_messages.py.

- [x] Add failing behavior tests for the specified relevance cases and old-config compatibility.
- [x] Run focused tests and confirm missing behavior.
- [x] Implement optional keyword groups, description evidence and warning text.
- [x] Run focused tests; verify old behavior outside relevance remains intact.

## Task 2: Re-filter known postings

Files: src/vacancy_bot/pipeline.py, tests/test_pipeline.py.

- [x] Add failing integration tests for verdict changes, changed flags/raw data, revival and cross-source splits.
- [x] Run the integration tests and confirm failures.
- [x] Refresh single-posting decisions; detach changed-verdict merged postings while copying owner history.
- [x] Run all tests with -W error and review the complete diff. Final result: 504 passed; review findings reproduced and resolved.
- [x] Compare live hh decisions without database writes; deploy only the tested patch and verify the resulting source run. Live:116 fetched,61 accepted,0 notification-history resets,0 owner-status changes; container running without restarts.
