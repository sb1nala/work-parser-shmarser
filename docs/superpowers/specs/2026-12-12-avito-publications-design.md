# Avito publications migration

## Evidence

The public /vacancies/ and direction URLs redirect to /publications/. The server
still renders listing cards, section counts and internship flags, but publication
links now contain UUIDs. Finance, UX editing and law slugs changed; a retired
business-process direction redirects to the main page and must be removed.

Publication pages no longer contain JobPosting JSON-LD. The public iframe app on
careers.avito.ru reads GET /service-ats-public-api/aviwork/v1/publications/{uuid}
without a token. Its published frontend bootstrap declares that endpoint. No
authentication, employee session, response-form submission or private API is used.

The API's vacancies[].id contains the original numeric vacancy ID: the legacy
/vacancies/analitika-dannykh/20883/ redirects to publication UUID
14d1fa58-f295-407b-a07e-57e80e89ac45, whose vacancies contains id20883. The live
database has57 Avito postings, so retaining numeric identity is mandatory.

## Design

- Request canonical /publications/ lists directly, without globally following
  redirects. Recognize strictly numeric or canonical UUID link identities.
- Preserve the old HTML JobPosting mapping for numeric cards. UUID cards load
  the fixed public API origin. Validate publicationId, published status, title,
  content attributes and nonempty distinct positive numeric linked vacancy IDs.
- Return one Posting per linked legacy vacancy ID (deduplicate repeated IDs
  across publication cards). URLs use the new UUID publication path. Preserve
  existing source/external_id keys, owner statuses and notification history.
- Build descriptions from public team/tasks/requirements/conditions strings.
  Keep the raw allowlist; never persist response forms or description text in raw.
- No publication date or employment kind is supplied by the new API: retain
  unknowns, except the list's explicit internship flag. Do not label updatedAt
  as published_at. Use explicit work-format labels only.
- Keep section-count, missing-card/link, empty-source, malformed-item and pacing
  guards. Malformed/non-JSON/failed API responses fail the entire fetch.
- Update all shipped direction aliases and section names. Existing root runtime
  settings, other sources and laptop startup behavior stay intact.

## Verification

Synthetic respx fixtures for the new UUID/API shape, multi-ID publications,
legacy identity, wrong/malformed payloads, partial-list count guards and pacing.
Full suite with warnings as errors; complete live fetch and comparison to stored
IDs before deployment; pipeline run proving successful recovery with preserved
owner history and no false mass reopening.
