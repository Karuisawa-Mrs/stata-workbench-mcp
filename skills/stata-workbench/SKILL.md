---
name: stata-workbench
description: "Use when a task runs Stata through the Stata Workbench MCP (serverName stata-workbench): choose isolated session or batch execution, poll jobs, read byte-offset logs, cancel safely, and recover from lost sessions without repeating side effects."
version: 0.1.0
---

# Stata Workbench MCP

Use the running Stata installation through the workbench instead of guessing old MCP names or launching another Stata process. Tools may be exposed as `mcp__stata-workbench__<tool>` (DSH) or under another prefix. Resolve them from the current tool catalog; the bare names below identify the operations. If `server_info` is unavailable, the workbench is not connected: report that and do not silently fall back to a different Stata server. Capability checks do not replace checking the actual execution result.

## 1. Choose execution mode before running

| Need | Operation | State and lifecycle |
|---|---|---|
| Load/clean data, then inspect or estimate in later calls | `session_open(working_dir=...)`, then `run_code(..., session_id=..., mode="session")` | One isolated Stata process per open session. Data, macros, stored estimates and current directory persist between its jobs. |
| Run an existing .do file as a self-contained analysis | `run_file(file=absolute_path, mode="batch", working_dir=project_dir)` | Fresh runtime for this job. Does not inherit an open session's data, estimates, macros or working directory. Runtime is disposed after completion. |
| Reuse prepared session state to execute a .do file | `run_file(file=absolute_path, mode="session", session_id=...)` | Runs in that session and keeps state. The file is not modified in place. |

- `session_open(working_dir=...)` is required for a persistent workspace. Pick a real directory inside the advertised `allowed_roots`; jobs in that session keep this directory. Do not pass a different `working_dir` later. Paths may contain Unicode and spaces; quote Stata paths and prefer forward slashes.
- `run_code` defaults to `mode="session"` but has **no default session**. Supply `session_id` explicitly. Inline code is limited to 2 MiB and rejects NUL; write a real `.do` file and use `run_file` for larger analyses.
- `run_file` defaults to `mode="batch"`: omit `session_id` and optionally set `working_dir`. Batch defaults to the first allowed root only if working dir is omitted. `run_file` accepts local `.do` files inside allowed roots, strict-decoded UTF-8 by default (leading BOM allowed); pass `file_encoding="gb18030"` or another real encoding for legacy files. Encoding applies only to files. A relative file path resolves against the server process, so prefer a full path in the current project.
- Ownership: open one session per independent agent/workstream, reuse it for related calls, and close only sessions you opened. Same-session jobs are serialized; a second agent sharing it can queue behind or interfere with state. Other sessions are isolated. Batch jobs and sessions share the configured worker budget, so a `queued` job may be waiting for global capacity.

## 2. Understand the result before treating work as done

`run_code` and `run_file` return `RunResult`:

```text
job:    job_id, mode, session_id?, status, return_code?, error?, output_available, log_path?
output: initial OutputSlice or null if no completed result was awaited
```

Check `job.status` on every submission and poll. A call that returned is not proof that Stata finished.

| Status | Meaning | Next action |
|---|---|---|
| `succeeded` | Only successful terminal state; normally `return_code == 0` | Trust the recorded result after checking it actually answers the research question. `capture` swallows an expected failure by design; `_rc` and model diagnostics still matter. |
| `stata_error` | Stata ran but returned a nonzero code. `return_code` and native diagnostics identify failure | Read the log, repair code or data, and resubmit as a new job. The session remains usable for ordinary Stata errors. Do not report failed estimates as results. |
| `failed` | Infrastructure/capture failure or fatal fault, not a normal Stata result | Inspect error and runtime diagnostics; do not treat partial coefficients as trustworthy. Open a fresh session if unavailable. |
| `cancelled` | Cancellation won, with no trustworthy completed result | For a batch job it is destroyed. If forced cancellation discarded a session, open a new one and restore state. A concurrently completing job can instead return its real `succeeded` or `stata_error` result. |
| `timed_out` | Execution budget expired; runtime is stopped and a session is discarded | Do not reuse old session. Reduce work, inspect partial diagnostics, then retry deliberately in a fresh job/session only when side effects are understood. |
| `worker_lost` | Runtime died/disappeared or its state became untrustworthy | Never reuse that session ID. Read surviving log, start new session and reload data. |
| `queued`, `running` | Pending; not a result | Poll, do not resubmit the same work. |

`return_code` is the Stata runtime's result, not a scan of echoed words. Native echo may therefore contain error text or `r(...)` in source comments without making a successful run an error, and a captured command can legitimately return zero. `error` supplements status; never substitute a truthy error string for the terminal classification. Missing return codes belong to non-success outcomes, not zero.

## 3. Wait, poll and read logs without duplicates

- `timeout` is the job's execution budget in seconds, defaulting to the configured limit (normally 600), maximum seven days. It begins at submission and includes time queued waiting for capacity. Choose an explicit longer budget for legitimate heavy computations; it is not a request to retry on timeout.
- `wait_seconds` (0–600, default 10) is only how long this call waits for a terminal result. `wait_seconds=0` returns immediately after submission; it does not cancel or shorten execution. A larger value is convenient for quick work. A nonterminal result includes a `job_id`; poll `job_status(job_id)` at sensible intervals (not a tight loop) while the job continues. A new tool call is not needed to keep the job alive.
- Each terminal snapshot has one immutable `job_id` and job-local log. `job_status` never restarts, executes or cancels work. `session_status` reports `ready` (idle usable), `busy` (work pending/running or still transitioning), or terminal lifecycle states; a busy session is normal, not a reason to open duplicates. Only `ready`/`busy` sessions accept submission. Poll bookkeeping can briefly lag the job's terminal event; a terminal job is authoritative and never needs resubmission.
- A short `output` on `RunResult` is only the initial preview. When absent or truncated, read from byte offset zero with `job_output(job_id, offset=0, max_bytes=262144)`. Append each `text`, then pass its `next_offset` as the next `offset`, not accumulated text length. `max_bytes` is a positive byte budget up to 4 MiB. Offsets are UTF-8 byte positions, never character indices. To respect whole code points, a returned chunk may extend by a few bytes past the requested boundary; always use `next_offset`.
- For a snapshot, `truncated=true` means more bytes exist now; `eof=true` means the job is terminal and this cursor reached the captured end. A pending job never signals final EOF, even after returning its current tail. To reconstruct final text, keep reading until a terminal status and `eof=true`. If appending across polls, de-duplicate by `next_offset`; never blindly concatenate overlapping reads or reset to zero unless restarting reconstruction.
- The MCP resource `stata-workbench://jobs/{job_id}/log` is a whole-log snapshot used on a finished job when the log is within the advertised log-size limit; above it, the server returns an error and directs you to `job_output`. It is not a subscription or live stream. Prefer `job_output` for long, growing, pending or rolling logs. If a client lacks resources, use the tool. `log_path` is the server's captured log for that job, useful for diagnostics or inspection from the same machine, not automatically a deliverable inside the project.
- Capture is native text including command echo. The workbench does not inject seeds, rewrite plots or hijack user `log using` commands. Set an explicit seed in code when reproducibility requires one. Its job capture is separate from any log the user's script opens. For auditable research artifacts, write result tables/logs into the project with your own Stata commands, verify they came from the successful job, and archive the exact script/source and output you intend to report. Typed estimation extraction, graph export and live push are not provided; parse the native result text or export tables explicitly with Stata.

## 4. Cancel and recover deliberately

- `job_cancel(job_id)` marks cancellation and returns a **snapshot**: it waits roughly the configured grace plus one second, not until the job is necessarily finished. A queued job becomes `cancelled` without execution. An active job gets a Stata break request. Poll `job_status` until terminal. If it naturally finishes around cancellation, real success/nonzero result wins; do not overwrite it based on your intent to cancel.
- If an active job ignores cancellation through the grace window, the supervisor kills the runtime, publishes `cancelled` (with no trustworthy result), and marks the session `lost`. A subsequent control-channel failure/timeout can produce a related lost-worker outcome. Never send the next command into a pending cancel "just to see"; wait for its terminal state first. Cancellation and timeouts do not reverse partial side effects such as files already saved or data already changed on disk.
- `session_close(session_id)` cancels queued work and pending work in that session, waits for cleanup, and releases its runtime and log handles. It can return `closing`; observe `session_status` until `closed` (or `lost`). Closed/lost IDs are terminal and cannot be reopened. Open a fresh session and reload state explicitly. `lost` sessions after timeout/forced cancel/crash must not be trusted as a live Stata memory or silently resurrected.
- `session_list` includes history. For a stale result use the current `job_status(job_id)`, not an old `RunResult`; for available capacity/lifecycle inspect server info or session status. Do not kill Stata/server processes by PID as routine recovery; use the tools so shared state and locks are handled. Startup or connection errors should be reported with the tool error/runtime diagnostic path; this skill never authorizes changing Stata installations or licenses.

## 5. Research-safe operating habits

- Allowed roots validate submitted paths/directories only. Stata code is trusted arbitrary code with your OS account's permissions and is not sandboxed. Never run untrusted research code just because a path passed validation; do not send work through public URLs or remote tunnels. Logs, data and diagnostics may contain confidential research data; return only relevant excerpts and do not paste whole logs into reports or commit them.
- Preserve the user's original data and scripts. Prefer derived outputs in a result directory, do not overwrite frozen or adopted results, and keep seeds, data versions and commands recoverable. In the DSH economics research preset, follow its independent User-Only gates: a successful MCP job is execution evidence, not permission to adopt a model or alter protected research truth files.
- If `econ_experiment_log` or another provenance tool is available, register the actual project-relative script and the project log written by that successful run, using observed coefficients only. The workbench's external capture log alone is not a substitute when the provenance tool requires files within its workspace. See `references/economics-research.md` for a safe recipe.
- If a connection is missing or an operation errors before returning a job, read the tool's error and current server/session status before retrying. Opening duplicate sessions cannot fix a service that is not mounted; disabling security checks, moving to old port 4000, or switching to a different server without approval is not an acceptable fallback.

## Reference map

| Need | Read |
|---|---|
| Exact parameters, result fields and recipes for long jobs or recovering state | [references/api-and-recipes.md](references/api-and-recipes.md) |
| Provenance, `econ_experiment_log`, native log files and research deliverables | [references/economics-research.md](references/economics-research.md) |
| Installing or adapting this skill in another Harness | [README.md](README.md) of this skill directory |
