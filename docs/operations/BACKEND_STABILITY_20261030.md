# Backend stability implementation and validation - 2026-10-30

Scope: one native DSH Agent, original SessionController/Worker/Job Controller/Runner,
three human scientific reviews, original scientific Gates and independent verification.
Shared API: [STABILITY_API_V1](../architecture/STABILITY_API_V1.md).

## Diagnosis

The native client rebuilds a Session snapshot from durable events. Pending submissions
have stable request identities, reconciled with native `user/message.source.rpcId`;
`SessionController.prompt` deduplicates that identity. Native running/idle is distinct
from an HTTP response and from a Fluent Job. The owned host already waits for
`agent.whenIdle()`; that mechanism is retained unchanged.

The custom platform previously cancelled its awaited tool coroutine on HTTP timeout,
although a blocking Python/native action could continue. The tool result became an
UNKNOWN timeout while the real operation could succeed. A restart also marked every
pending message RUNTIME_LOST even when its exact native turn/end had been persisted.
Compiled plans and admission closures lived only in memory. Job submissions were sent
before the local ledger recorded their deterministic Job ID, and transport reconnect
was absent. These gaps can produce a stale or unresolved operation display.

Some apparent failures are actual scientific rejections. The latest 100W Task's reviewed
1200 fixed iterations were rejected by a reference default of 1000, although its finite
reference maximum is 2500. The reference is now a bounded policy; reviewed fixed counts
may override the old default within that bound. Residual/thermal/mass Gates remain
identical. A matching Case with missing or wrong paired Data now fails explicitly,
instead of silently dropping its scientific preset.

## Changes

- Durable tool receipts reserve Task/call ID and exact request hash before action;
  response loss/timeout detaches the response, not the action. Reconnection returns
  the persisted result. Unknown writes are never automatically replayed. A completed
  native operation can reconcile a lost outer receipt after process restart.
- Exact native rpcId + terminal event reconciles a completed message even if its idle
  response was lost. TRANSPORT/TIMEOUT has one bounded continuation in the SAME native
  Session, using existing context/results rather than resending the user prompt.
  Any incomplete tool receipt blocks that automatic continuation.
- Exact compiled plans, registry facts and resource evidence persist. Restoration
  checks payload/hash, source, files, current native snapshot and existing admission.
  Startup refreshes technical evidence of reviewed mappings with original compiler;
  unchanged scientific content preserves human decisions. Reserved campaigns are
  query-only and cannot be submitted again on restart.
- Immutable Job payload and deterministic ID persist before delivery. Reconnect may
  redeliver only that same idempotent Worker request. Domain rejections are not retried.
  Shared campaign deadlines, finite evaluations, Gate and verification are retained.
- Worker records override stale Controller state. Web/browser disconnect does not
  stop Jobs. Graceful Web shutdown refuses an active Job, and teardown does not stop
  its native resource. Uncertain service crashes retain explicit recovery diagnostics.
- Activity is derived from native events, server execution and Worker facts, with
  timestamps, event cursor and last activity; no hidden reasoning text is exposed.
- Monitor samples persist in the same task SQLite store, keyed by actual source sample.
  Residuals come from Worker stdout and temperatures from measured thermal windows,
  including existing historical logs. No per-iteration timestamps are invented.
  Current MCP solve calls expose samples at segment completion, not continuously.
- Task report JSON/PDF contains identities, reviewed scientific contract, actual
  curves/results, Gate, budget, independent verification and diagnoses. Missing data
  remain NOT_RUN/NOT_AVAILABLE. PDF runs in the configured bundled report runtime.
- Existing launcher validates source/process identity, release, Worker health and
  API/build version, then opens `/?fresh=1`. No task or Job is deleted. Desktop
  shortcut creation is explicit and repeatable; no dynamic code patching is used.

## Validation boundaries

Focused suites: native scientific reviews/Runner/Worker/Gate, task resource isolation,
controller deadlines/idempotency, actual loopback TCP response abandonment and owned
process restart, uncertain mutation refusal, concurrent duplicate Job delivery,
TRANSPORT recovery, persistent curve pagination/replay and task ownership denial.
Windows concurrent atomic replacement contention was found by the fault suite and
fixed with unique temporary files, serialized replacement and bounded sharing retries.
Synthetic provider/solver fixtures are explicitly marked OFFLINE, not Fluent evidence.

PDF layout was rendered and inspected with the bundled PDF runtime. True scientific
acceptance still requires the current Task's third HUMAN UI review, then the real
100W computation and report. No approval is generated on the user's behalf.

Release and actual run results are recorded separately after integration. The original
Case/Data, existing database directory, native profile identities and historical Job
evidence remain in place. No upstream DSH Agent Loop or host profile code was changed.
