# Local preview security boundary

This is a single-Windows-user experimental source preview, not a multi-user network service. Bind only to 127.0.0.1; do not reverse-proxy or expose it to LAN/Internet. Do not submit secrets in task messages.

The launcher grants a **single-use, 120-second** local access ticket via a URL fragment. The frontend removes the fragment immediately and exchanges the ticket for an HttpOnly SameSite=Strict local cookie. A per-session CSRF value remains in memory. No model API key is returned by bootstrap, saved in browser storage, printed in launch logs, or included in screenshots.

API access requires the current instance's session, expires after eight hours and is invalidated on server restart or reauthorization. A separate signed 30-day device identity cookie cannot authorize an API request: it only preserves the browser's Task ownership when a new local launch ticket is supplied. Clearing browser/device identity requires explicit local recovery; silent transfer of old Task ownership is not implemented.

Runtime keys and local launcher authority are private workspace files. Windows DACL restricts that workspace to the current user and SYSTEM. Same-user native programs and administrators are trusted OS actors; the preview does not claim to defeat malware running as the same Windows user. HTTP cookies use loopback HTTP, so Secure is false; Host/Origin/Fetch-Site, no-store, frame denial, CSP and no CORS are enforced. Do not move this configuration to a network host.

Task, model and SSE access is scoped to the authorized browser identity. SSE rechecks current authority and ends when it is revoked or expired. Native DSH tool callbacks use their separate instance-owned bearer and Task/Session checks. UI CSRF tokens do not authorize native callbacks or solver work.

Import writes a server-generated file beneath the private workspace, with a 512 MiB cap, path resolution and HDF5 magic checks. This is **not** a trusted Fluent parse or load: NO_NATIVE_SCAN / NOT_LOADED remains the state. Markdown skips raw HTML; output is escaped. Evidence downloads do not expose arbitrary paths or internal research records.

All solve/write/initialization/approval release operations remain disabled in the source preview even for an authenticated UI. Frontend review is advisory and cannot replace Plan fingerprint validation. Cookie expiry or UI exit is not a promise that an already submitted independent solver Job stopped; this preview submits no such Jobs.

The intended repository is jdhwjdvsu-web/DSH-Fluent. A private vulnerability-reporting channel must be configured by the maintainer; do not post credentials, sensitive traces or private Cases in public issues. No email address is invented here.

Release-01B additionally authenticates /internal callbacks before JSON parsing, bounds them to 64 KiB, and retains the Task/Session checks. The reviewed dependency overlay has a separate identity. Full upstream development audit still reports 5 high / 7 moderate / 1 low; see the exact risk register. No qualification is claimed for upstream Website dev servers, Desktop packaging, Office features, arbitrary Profiles or HTTP MCP Servers.
