# Telegram operational controls

Add owner-only /health and /run hh. Do not configure Docker/Windows autostart,
keep-awake settings, services or any other laptop startup behavior.

- /health is read-only: enabled sources, latest attempt and error, latest success,
  pending notifications, current collection state and next in-process scheduled
  run. Use Moscow times, escape source/error text and split long replies below
  Telegram's message limit. Show disconnected configured sources explicitly.
- /run accepts exactly one active source name (including hh). Unknown, disabled,
  missing and extra arguments do not start collection. Reuse run_cycle for normal
  ingestion, quiet-run handling, health alerts and notification delivery. Report
  source failure separately from the remaining notification count; never claim
  delivery just because a fetch succeeded.
- One shared coordinator serializes scheduled collections and manual requests.
  Manual requests fail fast when busy; scheduled work waits for a manual run.
  Hold the lock through ingestion and notification delivery, release on all exit
  paths including cancellation and failures. Send a start acknowledgement only
  after reserving the lock. Never start a second Telegram polling process.
- Keep existing interval behavior while Docker is running. The app supplies the
  live APScheduler next-run timestamp to the coordinator. No schema/dependency
  changes; leave the relevance PR and its deployment intact.
- Pipeline crashes must be recorded as failed attempts so /health does not show
  an older success as the latest result.

Verify concurrent manual/scheduled runs, failure/cancellation cleanup, unknown
sources, read-only health, missing/failed/successful history, long HTML errors,
notification backlog and real Dispatcher owner gating. Run the full warning-free
suite, review, deploy the isolated patch and check the operational handlers with
the real hh source and Telegram while the scheduler is idle.
