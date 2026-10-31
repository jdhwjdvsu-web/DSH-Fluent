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

### Execution revisions and reauthorization (2026-10-31)

The same Task retains prior/mapping approvals when their model identities and mapping
contract are unchanged. POST `/api/ui/tasks/{id}/execution-versions` accepts
`{request_id,base_execution_sha,plan_object}` through the existing human-control/owner
boundary. It compiles against pinned persisted native evidence without connecting
Fluent. A new scientific version always requires a new execution-stage review, even
if its plan is identical to a previous version. The original third-stage review is
the sole execution trigger; no fourth approval, new Agent or new Runner is introduced.
Old campaign, draft and review records remain history. Native connection/scanning and
fresh admission run only after the new execution approval, within its hard budget.

GET `/execution-versions` and Task projection expose `execution_versions` (GET also
aliases `versions`) and `current_execution_version` (object/null). Version fields:
`{version_id,number,request_id,execution_sha,plan_id,base_execution_sha,created_at,
status,review_id,campaign_id}`. Legacy cards use `legacy:<plan_id>`. POST returns
`{version,projection,created}` with201/200 for creation/exact idempotent replay.
Historical approval-request replay returns only its historical receipt and never
approves/submits the current version. Different payload with the same key is409.

Monitor accepts optional `execution_version` (default `all`); report/PDF default to
`current`. Canonical version IDs, `current`, and `all` are accepted. JSON responds
with its canonical `execution_version`. Filtering applies to Jobs AND persistent
sample IDs; an unrun new version has no old curves, temperatures or Gate conclusion.

PlanObject optionally accepts `temperature_history_scope: full`. With a thermal
guard the existing Runner computes real reports every5 iterations before the last
window, then every iteration for the last201. Explicit measured iteration offsets
preserve actual indices across unequal chunks; no missing points are invented.
The last201 samples alone still feed the unchanged Gate; full histories
are descriptive observations, never interpolated or a different convergence rule.
Samples currently become available when the MCP solve response is returned.

LOCAL_AUTH_REQUIRED403 means8-hour credential expiry or a new service epoch. It
does not imply a scientific operation failed. UI retains unknown request IDs, blocks
POST actions, and explicitly directs the user to the original desktop launcher.
Launcher `--resume-task <owned_task_id>` or `--reauthorize` safely reissues the same
owner's short-lived ticket without widening permissions. A recorded browser reauth
intent can resume that Task after launcher authorization; ordinary launches without
such intent still open blank. Restored clients refresh bootstrap/CSRF then reconcile
receipts and replay events using GET only. TTL, HttpOnly, same-origin and owner
checks remain unchanged.

Additional409 codes: EXECUTION_VERSION_BASE_CHANGED, EXECUTION_VERSION_MAPPING_CHANGED,
EXECUTION_VERSION_BUSY, EXECUTION_VERSION_UNCERTAIN, EXECUTION_VERSION_EVIDENCE_INVALID,
EXECUTION_VERSION_NOT_FOUND, EXECUTION_VERSION_REQUIRES_APPROVED_PREFLIGHT,
EXECUTION_VERSION_COMPILED_CONTRACT_CHANGED, EXECUTION_VERSION_REQUIRED.

Error codes use existing `{code}` or FastAPI `{detail:code}` envelopes:
403 LOCAL_AUTH_REQUIRED / HUMAN_CONTROL_REQUIRED; 404 TASK_NOT_FOUND_OR_NOT_OWNED;
409 IDEMPOTENCY_CONFLICT / OPERATION_UNCERTAIN_NO_REPLAY / EXECUTION_EVIDENCE_OR_MODEL_CHANGED /
EXECUTION_CODE_OR_PAYLOAD_CHANGED / NATIVE_SNAPSHOT_STALE_RESCAN /
APPROVED_EXECUTION_PLAN_REQUIRED / UNCONFIRMED_ORPHAN_BLOCKS_NEW_JOB;
422 INVALID_CURSOR. TRANSPORT is a native provider failure, not a Fluent failure;
recover native session without replaying completed tools or submitting a duplicate Job.
