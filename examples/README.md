# Examples

Small, copyable templates for local use only. Nothing here includes real research data, credentials, or a Stata license. Replace every `D:\path\...` placeholder with actual paths; none of the settings or potential `SWM_*` names inside a configuration file are expanded automatically.

| File | Purpose |
|---|---|
| [dsh.swm.patch.yml](dsh.swm.patch.yml) | Additive DeepSeek Harness `mcp-manager` server row, attaching to an already-running local streamable HTTP server at `http://127.0.0.1:43217/mcp`. This is an overlay fragment, not a complete DSH profile. Do not replace existing MCP servers or touch any port-4000 service. |
| [mcp.stdio.json](mcp.stdio.json) | Generic stdio `mcpServers` template with `command`, `args: ["mcp"]`, and explicit `env`. Adapt or import according to your client's supported configuration format. Paths in JSON strings use doubled backslashes. |
| [toy_session.do](toy_session.do) | Synthetic five-row dataset; prints native Stata row count and mean and saves `swm_session_toy.dta`. In session mode it shares an explicitly opened session's memory. |
| [toy_batch.do](toy_batch.do) | Self-contained synthetic batch job; prints its own row count and mean and saves `swm_batch_toy.dta`. Does not inherit any session state. |

## Try the toys

The server is a long-lived process configured and started from PowerShell, as in the [Chinese tutorial](../docs/guides/tutorial.zh.md) or [English quick start](../README.md). MCP tools are invoked by your MCP client, not by typing `run_code` in PowerShell.

1. Create a demo directory inside your allowed roots, e.g. `D:\swm\demo`, and use that root in configuration.
2. Call `session_open(working_dir="D:\\swm\\demo")`. Remember its returned `session_id` as `sid`.
3. Call `run_code(mode="session", session_id=sid, code="<contents of toy_session.do>", wait_seconds=30)`. In normal completion the toy displays `SWM_TOY_SESSION rows= 5` and `score_mean=   83.70`, saves its `.dta`, and reaches `succeeded` with `return_code: 0`. Save the returned `job_id` as `sid_job`. A pending response is not yet success.
4. Optionally call `job_status(job_id=sid_job)` until terminal, then `job_output(job_id=sid_job, offset=0)` to read the log. It may already be complete for this tiny job.
5. Call `run_file(file="D:\\path\\to\\stata-workbench-mcp\\examples\\toy_batch.do", mode="batch", working_dir="D:\\swm\\demo", wait_seconds=0)` without `session_id`. Store its `job_id` as `bid`. Here `output` is `null` because of the zero wait; the job keeps running independently. Poll `job_status(job_id=bid)` until terminal (`succeeded` with `return_code: 0` for the normal toy).
6. Read with `job_output(job_id=bid, offset=0)`; for paging try a deliberately small `max_bytes` such as 256. Feed a returned `next_offset` into the next call's `offset` for the same `bid`, until terminal and `eof: true`. Use the returned offsets rather than character counts. The toy text normally fits in one default 256 KiB slice.
7. Call `session_close(session_id=sid)` when finished. If a timeout, lost worker, or forced cancellation made that session `lost`, open a fresh session instead of reusing the old ID.

The toy snippets are intended as a short usage lesson with synthetic data; see the [changelog](../CHANGELOG.md) for what was actually tested and the remaining limits. `job_output` is the reliable way to read or page logs, especially large, unfinished, or failed runs. The whole-log resource is `stata-workbench://jobs/{job_id}/log`. Logs and runtime diagnostics can contain sensitive data; keep the demo data directory private and never commit real logs or `.dta` outputs.
