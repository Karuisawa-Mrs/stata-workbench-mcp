# Changelog

All notable changes to **Stata Workbench MCP** are recorded here. The project is an independent MIT implementation initially authored by [Karuisawa-Mrs](https://github.com/Karuisawa-Mrs). Date: 2026-12-29.

## Unreleased

- Added the portable Stata Workbench agent skill under [`skills/stata-workbench/`](skills/stata-workbench/README.md): explicit session/batch choice, result classification, polling and cancellation recovery, UTF-8 log cursor recipes, and native project logs/provenance guidance for economics research. The skill is a repository resource, not bundled into the server wheel; installation in a Harness is a separate copy to its local skills directory. The server code and v0.1.0 release artifacts are unchanged.

## v0.1.0 — public preview

First independently implemented local release. Install from source or a locally built wheel; this release is **not published to PyPI**. See the [English README](README.md) and [简体中文说明](README.zh-CN.md) for install and client configuration.

### Added

- Local MCP server using the user's own licensed Stata/PyStata. No Stata binaries, licenses, activation bypasses, or substitute engines are included.
- Explicit isolated sessions (`session_open`, `session_list`, `session_status`, `session_close`) with per-session worker processes. No implicit default session or silent reuse of closed/lost IDs.
- `run_code` and unmodified `.do` submission with `run_file`; independent batch runtimes; explicit working directories and strict decoding via `file_encoding` for legacy local files.
- Ten MCP tools: `server_info`, `session_open`, `session_list`, `session_status`, `session_close`, `run_code`, `run_file`, `job_status`, `job_output`, `job_cancel`.
- Explicit job states: pending `queued`/`running`; terminal `succeeded`, `stata_error`, `cancelled`, `timed_out`, `worker_lost`, `failed`. Return codes come from the Stata runtime call, not from scanning echoed text. Native error diagnostics are retained in the job log.
- Cooperative cancellation and bounded grace period, forced cleanup of unresponsive runtimes, timeout and lost-worker handling, and refusal to reuse a discarded session.
- Job-local captured UTF-8 output; native command echo; no injected seed, rewritten plotting lines, or takeover of user-owned logs. `job_output` advances by byte offsets without splitting UTF-8 characters; a trailing incomplete sequence does not stall polling.
- MCP log resource `stata-workbench://jobs/{job_id}/log`, internally aggregating bounded slices; `job_output` remains the interface for paged, growing, or large logs.
- Foreground `serve` on loopback `127.0.0.1:43217/mcp`, `/health`, Host/Origin DNS-rebinding rejection, and stdio `mcp`. `doctor` reports path/config checks without initializing Stata. The optional self-hosted licensed Stata CI job is separate from GitHub-hosted unlicensed tests.
- Environment-only configuration; non-editable wheel build; English and Chinese READMEs, focused Chinese guides, synthetic toy scripts, additive DSH overlay and generic stdio templates.

### Verification

- **Protocol/state machine:** 32 tests pass on Windows with a fake worker, including terminal exclusivity, natural completion versus cancellation, cancel before start, unacknowledged cancellation, queued work at timeout, expired queued jobs never being dispatched, dead/disconnected workers, malformed events, queued/session isolation, close cleanup, persistence across supervisor restart, and UTF-8 slicing.
- **Real Stata:** 10 integration tests pass on Windows with Stata 19.5 MP and Python 3.11.15. They cover retained data/macros/estimates/state, actual `r(9)`/`r(199)` errors with full diagnostics, `capture` allowing continuation, multi-line blocks, Unicode and spaced paths, byte-wise CJK output reassembly including emoji, unmodified do-files and explicit random seeds, user log append, batch isolation, parallel sessions and same-session serialization, cooperative cancel on a running loop, timeout losing the old session and spawning a usable fresh one, busy/idle close reaping processes and releasing file handles, and the MCP adapter.
- **Packaged MCP walkthrough:** built the wheel, installed it into a clean venv under the Windows project path containing Chinese characters, and exercised the installed HTTP and stdio entry points with an MCP client. Verified real Stata session operations, success/error status, cancellation, byte-offset reads, the terminal log resource matching the job log, a quick loopback health check, and rejection (HTTP 421) of a hostile Host header. `--version` reports 0.1.0.
- **Abrupt supervisor loss:** separately killed the exact interpreter supervising an active infinite Stata loop inside an isolated test process; its worker was gone within the retry interval and no Stata worker from that probe remained alive.
- **Static checks:** Ruff and Mypy pass on the final source. Python metadata allows `>=3.11,<3.14`; only Python 3.11.15 is locally tested with real Stata. GitHub-hosted workflows are configured for unlicensed checks on Python 3.11–3.13 on Windows and Linux; results are visible in Actions rather than assumed here.

### Limitations and environment notes

- Real-Stata verification is limited to the local Windows Stata 19.5 MP/Python 3.11.15 environment. `se`/`be`, other Stata/Python versions, macOS/Linux, and other MCP clients are not verified. Real Stata CI requires a licensed self-hosted runner and is not run by default.
- Forced cancellation after grace expiry and batch timeout/cancel are covered by protocol/state-machine tests; real Stata answered cooperative cancellation quickly. Real timeout exercised forced disposal. Batch timeout/cancel were not separately run under real Stata. Tests of the optional self-hosted workflow require a configured runner.
- Under this Windows project path containing Chinese characters, editable install produced a mojibake `.pth`; use a **non-editable** local install. See the README. The clean-wheel smoke check used dependencies from the original environment (`--no-deps`); do not copy that flag for normal installs.
- No remote authentication, TLS, multi-tenancy, arbitrary-Stata-code sandbox, live push notifications, structured `e()`/`r()` objects, automatic graph export, durable Stata memory recovery, automatic job retry, or takeover of existing MCP servers/port 4000. `allowed_roots` constrains submitted paths only.
- Logs and state may contain research data or local paths; they are not redacted or application-level encrypted. No API keys, Stata licenses, research data, or logs are bundled.
