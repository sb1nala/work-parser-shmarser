# Avito Publications Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans for inline execution.

**Goal:** Recover Avito after the public listing/description migration without false closures or duplicate notifications.

**Architecture:** Retain server-rendered listing guards; use UUID card URLs to fetch validated public JSON, keeping legacy numeric IDs as posting identity. Preserve numeric HTML mapping for compatibility. Refresh shipped direction configuration.

**Tech Stack:** Python3.12, httpx, BeautifulSoup, respx, PostgreSQL/testcontainers.

**Spec:** docs/superpowers/specs/2026-12-12-avito-publications-design.md

## Global Constraints

- No authentication or response-form submission; public GET endpoints only.
- Preserve numeric identities and existing partial-result guards.
- Keep date/employment unknown when not supplied; no schema/dependency changes.
- Preserve other deployed features/settings and do not configure laptop autostart.

## Review Focus

- UUID migration must not turn existing numeric IDs into new postings.
- Multiple linked IDs and repeated publication references must not lose identities.
- Wrong publication/status/JSON/types or a later failed detail must fail the full fetch.
- Section counts and link/card guards must still catch truncated listings.
- API updatedAt must not become a fabricated publication date; raw must omit response-form data.

## Task: Source, config and regression coverage

Files: src/vacancy_bot/sources/avito.py, config/config.yaml, tests/test_source_avito.py.

- [x] Add failing tests for canonical requests and UUID/public JSON mapping.
- [x] Implement validated mapping and update direction aliases; retain legacy fixture coverage.
- [x] Run focused tests and a complete read-only live fetch, comparing stored identities.
- [x] Review and run the complete pytest -W error suite.
- [x] Deploy the isolated patch; verify Avito recovery/history, commit and publish a stacked PR.

Final verification:559 tests passed with -W error. Live source run110 fetched80;42 old IDs remain open,15 verified archived/retired IDs closed;0 owner-status changes and0 notification-history resets. Recovery alert acknowledged, container running without restarts.
