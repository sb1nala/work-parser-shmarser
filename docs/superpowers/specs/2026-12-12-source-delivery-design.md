# Deliver after each source

Send ready cards after each successful source has committed ingestion and health
handling, before fetching the next source. Keep the existing shared collection
lock, quiet-run suppression, persistence-after-send, pacing and RetryAfter policy.

Early batches select accepted/open/unnotified vacancies with an open posting from
that source. Do not send stale pending cards from a later, unrefreshed source.
Keep the final global queue pass, including empty-source cycles, for existing
pending work from disconnected/unselected sources. Already-persisted notification
timestamps prevent repeats across merged sources and the final pass.

If delivery fails, stop further delivery attempts for this cycle but continue
collecting all remaining sources. Preserve queued items for the next cycle.
Add an opt-in notifier error propagation flag without changing its default int
return/failure behavior for existing callers. Record source-batch sent counts in
logs, including empty batches, to verify ordering without synthetic production
vacancies or resetting real notification history.

No schema/dependency, filtering, closure, owner-status, schedule or laptop-startup
changes. Tests must demonstrate delivery and notified_at before a blocked later
source completes, stale-later-source suppression, cross-source deduplication,
quiet runs, failure isolation/retry, and the final/empty-cycle queue fallback.
