# DSH-Fluent stability API v1 (2026-10-30)

Shared frontend/backend contract. Existing five pages, three HUMAN scientific reviews,
native DSH SessionController, Worker, Job Controller, Runner and Gate remain authoritative.
All task routes retain existing local authentication and task ownership checks.

## Identity and delivery

POST messages retains `message_id`; POST reviews retains `request_id` and `draft_sha`.
A lost HTTP response is UNKNOWN delivery, never proof of failure. Query task projection
and message receipt before resending the IDENTICAL key/payload. A changed payload with
the same key returns 409 `IDEMPOTENCY_CONFLICT`. Never create a new key to retry a solve.
GET task projection includes `activity`. GET `/api/ui/tasks/{id}/operations` returns
`{operations:[{call_id,name,state,result,created_at,updated_at}],server_time}`.
States: RUNNING, COMPLETED, UNKNOWN. UNKNOWN mutations are never automatically replayed.
Pending tool response: `ok:true,pending:true,operation_state:RUNNING,error:null`,
`code:OPERATION_PENDING`; its final result is persisted and emitted as `tool.result`.

## Activity

GET `/api/ui/tasks/{id}/activity` (also `projection.activity`):
`{schema_version:1,task_id,session_id,state,since,last_activity_at,server_time,
elapsed_seconds,last_event_id,tool_name,connection,recovery,error,job_state}`.
`state`: idle, thinking, tool_running, waiting, disconnected, recovering, completed, failed.
`connection`: connected, disconnected, not_started (native DSH transport, NOT browser).
`recovery`: null or stable reason code. `error`: null or `{code,retryable}`.
Times are UTC ISO8601, nullable when not observed. Thinking follows real native turn
events/live server message execution; no hidden reasoning text is transmitted.
Frontend separately displays browser SSE disconnected/reconnecting and may animate
only a server-confirmed activity. Completion of DSH does not imply completion of Jobs.

Existing SSE `/api/agent-v1/tasks/{id}/stream?after={id}` supports Last-Event-ID;
events retain `{id,task_id,kind,payload,created_at}`. Deduplicate by id and page until
caught up (GET events limit 500). On reconnect fetch projection and monitor as well.
New event `ui.activity` carries the same activity schema when emitted. Periodic GET
activity is authoritative even when no events arrive. Cursor IDs are monotonically
increasing per database, scoped to the requested task; never reuse another task cursor.

## Real Fluent monitor and historical curves

GET `/api/ui/tasks/{id}/monitor?after=0&limit=2000`:
`{schema_version:1,task_id,server_time,points,next_cursor,has_more,jobs,runs,availability}`.
Each point: `{id,job_id,trial_id,iteration,residuals,temperatures,gate,
observed_at,elapsed_seconds,source}`. Missing values are null/empty, never interpolated.
Temperatures use `{report:{value,unit}}`; units only from actual report evidence.
Gate is null until evaluated. Source identifies persisted Worker/Runner evidence.
`availability`: available, pending, not_started. `jobs` includes actual worker state,
start/update/end times and available final result. Reconnect with after=0 for full
history; use next_cursor for subsequent pages. This is task-scoped, not demo history.
Some current Worker calls return a whole solve segment: samples then become available
at segment completion; never fabricate live samples or per-iteration wall-clock times.

## Experiment report

GET `/api/ui/tasks/{id}/report` returns `{schema_version:1,task_id,generated_at,
identity,scientific_configuration,calculation_parameters,monitor,gate,budget,
verification,diagnostics,completeness,pdf_url}` from current task records.
GET `/api/ui/tasks/{id}/report.pdf` generates/downloads PDF (`application/pdf`).
Both are read-only snapshots; no Job submission, approval or model inference.
Unavailable sections explicitly say NOT_AVAILABLE/NOT_RUN/IN_PROGRESS, never success.
Curves and temperature results reference actual persisted evidence only.

## Startup / errors

Desktop launch uses `/?fresh=1#access=...` without task ID. Frontend must show an empty
new session and must NOT call reset/delete or restore localStorage's previous task.
History and running Jobs stay intact. Existing owner identity is retained for history.

Error codes use existing `{code}` or FastAPI `{detail:code}` envelopes:
403 LOCAL_AUTH_REQUIRED / HUMAN_CONTROL_REQUIRED; 404 TASK_NOT_FOUND_OR_NOT_OWNED;
409 IDEMPOTENCY_CONFLICT / OPERATION_UNCERTAIN_NO_REPLAY / EXECUTION_EVIDENCE_OR_MODEL_CHANGED /
EXECUTION_CODE_OR_PAYLOAD_CHANGED / NATIVE_SNAPSHOT_STALE_RESCAN /
APPROVED_EXECUTION_PLAN_REQUIRED / UNCONFIRMED_ORPHAN_BLOCKS_NEW_JOB;
422 INVALID_CURSOR. TRANSPORT is a native provider failure, not a Fluent failure;
recover native session without replaying completed tools or submitting a duplicate Job.
