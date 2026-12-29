# API and execution recipes

This reference expands the workflow in [SKILL.md](../SKILL.md). Tool names below are the bare workbench names. DSH exposes them under its configured serverName prefix (`stata-workbench` in the project example). Discover exact advertised names before calling from another client; do not guess a prefix.

## Server and tool contract

| Operation | Parameters (defaults where shown) | Result / effect |
|---|---|---|
| `server_info` | none | Name, server version, backend, limits, allowed roots, capability flags. May be empty in `stata_version` until a session has started; does not start Stata. |
| `session_open` | `working_dir: str?` | Creates a fresh Stata runtime and returns `SessionInfo` with `session_id`, `state`, `working_dir`, `backends`. Rejects outside allowed roots or unreachable runtimes. Choose a project working directory explicitly rather than relying on the server's cwd. |
| `session_list` | none | All known sessions including lost/closed records and their backend history. |
| `session_status` | `session_id` | Current session lifecycle snapshot, no execution. |
| `session_close` | `session_id` | Initiates cleanup; returns a snapshot that may still say `closing`. Repeated close does not revive terminal sessions. |
| `run_code` | `code`; `session_id=None`; `mode="session"`; `working_dir=None`; `timeout=None`; `wait_seconds=10` | Submits inline code. Session requires explicit ID; batch requires no ID; `working_dir` for batch is independent. Returns a `RunResult`. |
| `run_file` | `file`; `session_id=None`; `mode="batch"`; `working_dir=None`; `timeout=None`; `wait_seconds=10`; `file_encoding="utf-8"` | Submits decoded contents of an existing `.do`, without rewriting the source on disk. Returns a `RunResult`. |
| `job_status` | `job_id` | `JobView` with `status`, return code, error, bytes available, log path. Side-effect free. |
| `job_output` | `job_id`; `offset=0`; `max_bytes=262144` | UTF-8 `OutputSlice` at a byte cursor. Side-effect free. |
| `job_cancel` | `job_id` | Requests cancellation, bounded wait, returns `JobView` snapshot; poll to terminal. |

The tools return structured MCP output where supported. A client may wrap it as `structuredContent.result` or JSON text; handle the wrapper exposed by that client rather than inventing one. Tool-level validation or connection failures are errors, not failed-Stata jobs. Unknown job/session IDs, invalid offsets/encodings and session unavailability may raise an MCP tool error. Read the message; do not treat it as proof that user code failed.

`SessionInfo.state`: `starting`, `ready`, `busy`, `closing`, `closed`, `lost`. `JobView.mode`: `session`, `batch`. `OutputSlice` repeats job status/return code/error/log path so a final read is self-describing. `available` is the current log byte count; `job.output_available` may be a different moment's count. `eof` is true only when the job is terminal and the cursor has consumed all captured bytes. A pending job reports `eof=false` even if its current tail has been read. An empty final log after immediate cancellation can legitimately have `eof=true`.

## Intentional execution

### Stateful analysis

1. Confirm Stata is connected with `server_info` if starting fresh. Use `session_open(working_dir=<absolute project path>)`.
2. `run_code(code=<small exploration>, session_id=<id>, timeout=<adequate budget>)`.
3. If pending, record `job_id`; `job_status` until terminal. On `succeeded`, inspect initial `output` or read complete bytes via `job_output`.
4. Next `run_code` on the **same** ID for stateful steps: data in memory, scalars/macros, stored estimates, working directory. A different session has fresh memory; the same session is serialized.
5. On `stata_error`, read the full native diagnostic, fix, submit a fresh job. Ordinary errors leave persistent state generally usable, but do not assume a failed command changed nothing (file output, earlier lines in the same job, or estimates already stored may persist).
6. Close in a `finally`/cleanup path for your own session once the complete workstream no longer needs it; verify `closed` if physical file locks matter. Other agents' sessions are not yours to close.

### Independent batch or reproducible script

1. Save the actual `.do` under an allowed root. Let the script be self-contained; do not assume session memory, globals, current directory or an earlier log handle carries over.
2. `run_file(file=<absolute path>, mode="batch", working_dir=<existing directory>, timeout=<estimated wall budget>)`. `session_id` must be absent in batch. `file_encoding` is only needed for a legacy file; it is invalid for inline code.
3. Poll to a terminal status and read to final EOF. Batch always gets its own runtime and that runtime is disposed afterward; a `stata_error` does not leave its memory for the next batch.

`run_file(..., mode="session", session_id=...)` is for executing a script in already prepared memory. It is not independent batch. The MCP does not automatically open, close or rewrite your personal result logs.

### Large or uncertain-duration work

- Inline code cap: 2 MiB UTF-8 bytes after validation; place real programs in `.do`.
- Default execution timeout is set by `SWM_DEFAULT_TIMEOUT` (normally 600 s). Explicit `timeout` must exceed zero and be at most seven days. Budget begins at submit, not at first execution; a job waiting behind other work can expire while queued and will then become `timed_out` without running.
- Use `wait_seconds=0` or a short wait to submit a long computation, then poll `job_status`. Poll at 1–5 seconds or more for long estimates; do not hammer tight loops. A blocking call with a 10-minute wait is also valid. Transport and client timeouts are separate; if a client times out on a long call, reconnect and query with the job ID if known instead of resubmitting.
- Never launch a duplicate of the same script merely because it is still running. Only the server's terminal result establishes completion. Resource notifications are not available; there is no live push subscription.

## Reading with an explicit cursor

```text
offset = 0
parts = []
repeat:
    slice = job_output(job_id, offset=offset, max_bytes=262144)
    parts.append(slice.text)
    offset = slice.next_offset
    if slice.status is terminal and slice.eof:
        break
    if slice.text is empty and not slice.eof:
        poll job_status(slice.job_id) before retrying
final_text = "".join(parts)
```

Do not send `offset = len(final_text)` as an offset (characters vs bytes). Do not reset to zero every poll. `next_offset` already equals old offset plus captured whole-UTF-8 bytes consumed. `truncated` describes remaining data at snapshot; a live log can later grow. To poll only status while waiting, use `job_status`; only read output when needed or to monitor bounded progress. Offset beyond currently available bytes errors; restart at zero to reconstruct. Do not read the same live log from two cursors and concatenate them out of order.

## Terminal and cancellation edge cases

- `cancelled` may have no return code (forced discard) or a native interrupt code when Stata acknowledged cancellation. Do not compute inferential results from a cancelled log even if partial coefficients printed.
- Natural completion during cancellation is not overwritten by intent: `finished` with real zero/nonzero code without cancellation wins. If a mutating job calls cancellation and returns `succeeded`/`stata_error`, treat that native result as what happened; it may have finished all or some commands. Inspect files/results before any retry.
- After a timeout/forced cancellation/worker loss, old session state is invalid. A new session gets a new ID and new backend epoch. Do not assume old datasets, globals, estimates or open logs exist. Re-run from source data and explicit setup. Terminal job history remains observable until retention pruning, but is not a durable checkpoint of Stata memory.
- `worker_lost` can be caused by a crashing native engine, broken channel, malformed runtime event or service interruption. Surviving captured bytes and `log_path` are diagnostic evidence only. If runtime initialization fails, report the error and diagnostic tail; environment repair is outside the workbench.
- `session_close` cancels queue and in-flight work, waits bounded time, destroys or shuts down its runtime. If an operation cannot stop in time the final session result can be `lost`/closed and job outcome `cancelled` or `worker_lost`. Always use returned state rather than assuming close was graceful. `close()` on the server cleanly cancels work before exiting; abrupt server failure is handled by worker cleanup but is not a reason to invoke raw process kills.

## Network and deployment

The server's HTTP mode is loopback-only (`127.0.0.1`, default port 43217), with `/mcp` and unauthenticated local `/health`. `/health` is an operational liveness snapshot, not proof Stata initialized for a given job. Neither loopback nor allowed-root checks are user authentication or a sandbox; stdio is likewise trusted local IPC. Do not expose it remotely. This skill's job protocol does not ask for API keys, licenses or activation data. The separately installed server executable/configuration is maintained outside the skill; do not download arbitrary packages or alter a Stata license to make a tool appear.
