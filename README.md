# Stata Workbench MCP

Local, supervised, observable Stata execution over the [Model Context Protocol](https://modelcontextprotocol.io/). Open an explicit Stata session for stateful work, or run a self-contained do-file in an isolated batch runtime. Every submitted unit of work is a job with an explicit lifecycle, a real Stata return-code result, and a UTF-8 log that can be read in byte-offset slices.

This is an **independent MIT-licensed implementation**, initially authored by [Karuisawa-Mrs](https://github.com/Karuisawa-Mrs). It is not an official StataCorp product and is not affiliated with or endorsed by StataCorp. The repository is at [Karuisawa-Mrs/stata-workbench-mcp](https://github.com/Karuisawa-Mrs/stata-workbench-mcp).

**English** · [简体中文（详细使用说明）](README.zh-CN.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md) · [Changelog](CHANGELOG.md) · [MIT License](LICENSE)

> **v0.1.0 public preview (2026-12-29).** Install locally from source or a locally built wheel; this version is not published to PyPI. On Windows with Stata 19.5 MP and Python 3.11.15, the 32 protocol/state-machine tests and 10 real-Stata integration tests pass, and the packaged server was exercised through HTTP and stdio MCP clients. Other Stata versions, editions, Python versions and operating systems are not verified. See the [changelog](CHANGELOG.md) for the test evidence and remaining limitations.

## What you need

- **Your own licensed Stata installation with PyStata.** Neither Stata, PyStata, a license, nor any activation or license-circumvention mechanism is bundled or supplied by this project. Install and authorize Stata yourself and follow its terms and its Python/PyStata compatibility requirements.
- **Python `>=3.11,<3.14`** according to project metadata. Only Windows + Stata 19.5 MP + Python 3.11 is supported by probe evidence in this snapshot. The configuration accepts `mp`, `se`, and `be`; that is an input option, not a claim that every edition, Stata release, or operating system works. No Stata version is universally supported.
- A local checkout of this repository. Runtime dependencies are declared in [pyproject.toml](pyproject.toml); the core dependencies are `mcp`, `pydantic`, and `psutil`.

## Install locally (Windows)

The intended route for v0.1.0 is a **non-editable local install** with `uv`. It builds and installs the project from the checkout; it does not publish or fetch a PyPI release.

> **Verification status:** the maintainer has built and installed the non-editable package locally on Windows, including in a clean virtual environment under the project's non-ASCII path. The clean-venv wheel check used `--no-deps` because the dependencies had already been tested in the original environment; normal installation resolves dependencies and was exercised when building from the checkout. This verifies local packaging and entry points, not a PyPI release or full Stata acceptance. Editable installs are not recommended on this project on Windows, especially under non-ASCII paths. See [Installation notes](#installation-notes) for details.

From the repository root in PowerShell:

```powershell
Set-Location 'D:\path\to\stata-workbench-mcp'
uv venv --python 3.11 .venv
uv pip install --python .venv\Scripts\python.exe .
```

The explicit `--python` selects the project environment rather than relying on whatever interpreter `uv pip` might otherwise select. To install the development tools when contributing, normal installation with the extra is `uv pip install --python .venv\Scripts\python.exe ".[dev]"` or `uv pip install --python .venv\Scripts\python.exe . --extra dev`; the clean-venv verification above was for the non-editable package install and did not claim a separate clean-environment test of every development extra.

The two console-script names are equivalent: `stata-workbench` and `stata-workbench-mcp`. Calling the executable through the project virtual environment's `Scripts\stata-workbench.exe` is one option, and `stata-workbench` on PATH works when that environment is activated. In the examples below we call the environment executable directly so activation is optional:

```powershell
& '.\.venv\Scripts\stata-workbench.exe' --version
& '.\.venv\Scripts\stata-workbench.exe' doctor
& '.\.venv\Scripts\stata-workbench.exe' serve --port 43217
```

`serve` runs in the foreground; use another terminal for HTTP checks and MCP requests. The default is streamable HTTP on loopback. `stata-workbench mcp` (or `serve --transport stdio`) is the stdio transport.

### Installation notes

- **`uv sync` and `uv pip install -e .` are not the recommended workflow for a checkout in a non-ASCII (for example Chinese) path here.** With `uv sync --python 3.11` / `uv pip install -e .`, the maintainer observed a mojibake editable `.pth` in such a path and a failed editable import. The tested workaround is a **non-editable local install** as shown above: `uv venv --python 3.11 .venv`, then `uv pip install --python .venv\Scripts\python.exe .`. The maintainer verified that this builds the wheel, that installing the built wheel into a clean venv under the Chinese project path makes `stata-workbench --version` report `0.1.0` and imports correctly, and that the `--no-deps` clean-venv check worked because the dependencies had already been installed in the original environment. Editable installs are not claimed to be fixed.
- The package is tested here with Python **3.11.15**; project metadata allows `>=3.11,<3.14` but only 3.11 has probe evidence in this snapshot. If installing a prebuilt local wheel, normal dependency resolution is preferred; `--no-deps` is only appropriate when you have separately ensured the declared compatible dependencies are already installed.
- Contributors can exercise the source tree without an editable install by putting `src` on `PYTHONPATH` (`$env:PYTHONPATH = "$repo\src"`) and invoking the virtual environment's Python. This is a source-development aid, not evidence that editable packaging works.
- Keep the repository path, Stata paths, and data paths as real absolute paths in client configuration. Quoting protects spaces in PowerShell and JSON. Non-ASCII paths can work in the probe environment, but they are not a promise about every Stata command, third-party client, or legacy `.do` file. `run_file` accepts `file_encoding` such as `gb18030` or `cp1252` for legacy files; UTF-8 is the default.

## Configure and start

The server reads process environment variables. Set them in the terminal that starts `serve`, or in the `env` block of a stdio client. Replace every path below with a path that exists on your machine; these are examples, not Stata's installation defaults.

```powershell
$env:SWM_EDITION = 'mp'
$env:SWM_STATA_HOME = 'D:\path\to\your\Stata'
$env:SWM_PYSTATA_PATH = 'D:\path\to\your\Stata\utilities'
$env:SWM_DATA_DIR = 'D:\swm\data'
$env:SWM_ALLOWED_ROOTS = 'D:\swm\projects;D:\swm\data'
& 'D:\path\to\stata-workbench-mcp\.venv\Scripts\stata-workbench.exe' serve --port 43217
```

`SWM_PYSTATA_PATH` must be the directory that contains the `pystata` package (typically the Stata installation's `utilities` directory, if PyStata is present there). `SWM_STATA_HOME` is the Stata installation directory. Instead of passing `SWM_STATA_HOME`, the server attempts limited PATH discovery: `stata-mp` for the default `mp` edition, otherwise `stata`; and it infers `SWM_PYSTATA_PATH` only when `<SWM_STATA_HOME>/utilities/pystata` exists. Explicit paths are easier to diagnose. `SWM_PYTHON` is optional: leave it unset to use the interpreter running the server; set it only to a compatible Python executable that can launch the worker and load your PyStata.

Check configuration paths with `doctor` before starting:

```powershell
& '.\.venv\Scripts\stata-workbench.exe' doctor
```

`doctor` prints JSON checks for a writable `data_dir`, existing `allowed_roots`, `stata_home`, `pystata/config.py` below `SWM_PYSTATA_PATH`, and the selected Python path. It creates and removes a tiny probe file in `data_dir`. It **does not start Stata, check your license, or prove that your Stata/Python combination initializes**. Starting the HTTP server also does not initialize Stata. The first real initialization happens when a session or batch job needs a worker; `server_info` starts nothing and reports a Stata version only after a session has already reported one.

With the HTTP server running, a loopback health check is:

```powershell
Invoke-RestMethod 'http://127.0.0.1:43217/health'
```

The response is JSON with `ok`, `service`, `version`, `sessions`, and `active_sessions`. `ok: true` means the server is running and not shutting down; it is not a Stata health or license check. The MCP endpoint is `http://127.0.0.1:43217/mcp`. `serve --port` accepts a port from 1024 through 65535; if your chosen port is occupied, choose a free one and update the client URL. There is no remote-bind or authentication option.

## Connect an MCP client

All client files below are templates in [examples](examples/README.md). Paths in a configuration file are data read by that client or by the server process; **do not assume `%SWM_STATA_HOME%`, `$SWM_STATA_HOME`, or `${SWM_STATA_HOME}` will be expanded**. Put the actual absolute paths in the values (and double backslashes inside JSON). In a PowerShell session you can set real environment variables as shown above before launching a stdio server manually; the JSON `env` block is the portable way to supply them to a client-spawned process. Whether a particular third-party client supports every field, expansion, or streamable HTTP is determined by that client.

### DeepSeek Harness (DSH) with `mcp-manager`, streamable HTTP

Start this project's HTTP server first on its own default port `43217`. For a DSH installation that uses `@deepseek-ai/dsh-mcp-manager`, add a new server row through the supported patch-overlay/settings mechanism. The following is an **additive overlay fragment**, also available as [dsh.swm.patch.yml](examples/dsh.swm.patch.yml); it is not a replacement for DSH's configuration file:

```yaml
- insert:
    - id: mcp-server-stata-workbench
      name: '@deepseek-ai/dsh-mcp-manager/server'
      config:
        serverName: stata-workbench
        transport: streamable-http
        url: http://127.0.0.1:43217/mcp
```

This adds only the `stata-workbench` server. A server row declared this way takes the fields of a `servers` entry except `enabled`, so no `enabled` key is included here. Apply it using the overlay mechanism supported by your DSH version, or add the equivalent server in DSH settings. The fragment has not been installed into a DSH profile as part of writing these docs.

**Leave the existing MCP manager/plugin and its other servers unchanged.** Do not replace the whole `servers` map, edit an unrelated plugin's endpoint, or repoint an existing port `4000` integration. Stata Workbench MCP defaults to `43217`, does not auto-discover or take over port `4000`, and does not stop or reconfigure any other local service. It is an additional local server that you start explicitly.

### Other clients: generic stdio JSON (`command` / `args` / `env`)

Most MCP clients that support local stdio servers accept a variant of the `mcpServers` shape below. Check your client's own schema and reload/restart procedure. This template is also [mcp.stdio.json](examples/mcp.stdio.json).

```json
{
  "mcpServers": {
    "stata-workbench": {
      "command": "D:\\path\\to\\stata-workbench-mcp\\.venv\\Scripts\\stata-workbench.exe",
      "args": ["mcp"],
      "env": {
        "SWM_EDITION": "mp",
        "SWM_STATA_HOME": "D:\\path\\to\\your\\Stata",
        "SWM_PYSTATA_PATH": "D:\\path\\to\\your\\Stata\\utilities",
        "SWM_PYTHON": "D:\\path\\to\\stata-workbench-mcp\\.venv\\Scripts\\python.exe",
        "SWM_DATA_DIR": "D:\\swm\\data",
        "SWM_ALLOWED_ROOTS": "D:\\swm\\projects;D:\\swm\\data"
      }
    }
  }
}
```

- `command` is the installed console-script `.exe`; `args` is exactly `["mcp"]` for stdio. Configure either stdio **or** HTTP, not both for one client entry. Do not run `serve` inside a stdio entry.
- The `env` values must be real paths on Windows. `SWM_ALLOWED_ROOTS` uses `;` to separate roots on Windows. `SWM_PYTHON` may be omitted to default to the server's interpreter; it is shown explicitly in the template to make the interpreter choice visible. If your client drops environment variables, populate all needed `SWM_*` values explicitly. One installed MCP SDK stdio client inherits only a short allowlist of system variables and then merges `server.env`, so silently depending on variables exported elsewhere is unreliable.
- Do not put API keys, passwords, Stata license codes, or research data in these config templates. v0.1.0 needs no project API key.

### All `SWM_*` settings

Settings are read from the environment at server startup by `Settings.from_env()` in [settings.py](src/stata_workbench_mcp/settings.py). Changing them requires restarting the server process. Path values are expanded and resolved to absolute paths; relative paths are relative to the server's working directory. Booleans or JSON configuration files are not used.

| Environment variable | Default | Meaning and constraints |
|---|---|---|
| `SWM_DATA_DIR` | `~/.stata-workbench-mcp` | Writable local state directory: `state.json`, `jobs/` logs, and `logs/` runtime diagnostics. Create it in a private location; logs may be sensitive. |
| `SWM_ALLOWED_ROOTS` | the server process's current working directory | `os.pathsep`-separated directories (`;` on Windows, `:` on POSIX). Bounds supervisor-accepted `working_dir` and `run_file` inputs only. Not a sandbox for Stata commands. Set it explicitly. |
| `SWM_STATA_HOME` | inferred from `stata-mp`/`stata` on PATH, if found | Stata installation directory. Used for path validation/diagnostics and as the base for the default `utilities/pystata` lookup. |
| `SWM_PYSTATA_PATH` | inferred `<SWM_STATA_HOME>/utilities` only if its `pystata` directory exists | Directory containing the `pystata` package to put on the worker's import path. Must match your Stata/PyStata installation. |
| `SWM_PYTHON` | the interpreter running the server | Optional worker Python executable. Leave unset normally; set only if that compatible interpreter should run `-m stata_workbench_mcp.worker` and initialize PyStata. |
| `SWM_EDITION` | `mp` | One of `mp`, `se`, `be` (case-insensitive), passed to PyStata initialization. Only `mp` on Stata 19.5 has probe evidence here. |
| `SWM_MAX_SESSIONS` | `4` | Integer, `1`–`64`: maximum simultaneously starting/ready/busy sessions. Closed/lost sessions do not free their records from `session_list`, but do not occupy a live session slot. |
| `SWM_MAX_JOBS` | `200` | Integer, `2`–`10000`: retained job records. On later submissions, overflow terminal jobs are pruned oldest-finished first; their log files are deleted. Do not rely on indefinite job/log retention. |
| `SWM_MAX_WORKERS` | `2` | Integer, `1`–`32`: global concurrency slots for executing Stata jobs across sessions and batch. An idle open session still holds its Stata runtime; this is not a session-count cap. |
| `SWM_MAX_JOBS_PER_SESSION` | `16` | Integer, `1`–`128`: per-session queue admission limit. Rejected session work does not become an accepted job for the caller. |
| `SWM_DEFAULT_TIMEOUT` | `600` seconds | Float, greater than `0` and at most `604800` (7 days). Default execution deadline for a job when the call's `timeout` is omitted. |
| `SWM_INIT_TIMEOUT` | `120` seconds | Float, greater than `0` and at most `1800`: runtime startup/handshake budget. Not a limit on analysis time. |
| `SWM_CANCEL_GRACE` | `3` seconds | Float, greater than `0` and at most `60`: how long a running job gets to respond to cooperative cancellation before the runtime is forced down. |
| `SWM_SHUTDOWN_TIMEOUT` | `15` seconds | Float, greater than `0` and at most `120`: graceful shutdown wait before a worker is killed during close. |
| `SWM_MAX_LOG_BYTES` | `67108864` (64 MiB) | Integer, at least `65536`: byte limit for the whole-log resource snapshot. It is not a worker-side log truncation setting. For logs larger than this gate, or for live reading, use `job_output` slices. |

The internal per-slice ceiling is a fixed **4 MiB** (`MAX_OUTPUT_BYTES`), not an environment variable. The only environment variables are the fifteen listed above. There is no separate write-root, graph, network, or sandbox setting.

## MCP tools and resource

The public tools in v0.1.0 are the following ten tools and one resource. Parameter defaults are shown; `timeout=None` means use `SWM_DEFAULT_TIMEOUT`.

| Tool | Parameters | What it does |
|---|---|---|
| `server_info` | none | Reports version, limits, allowed roots, capabilities, and any already-observed Stata version. Does not start Stata. |
| `session_open` | `working_dir=None` | Starts a new persistent, isolated Stata/PyStata runtime. `None` uses the first allowed root. The directory must exist inside allowed roots. Returns `SessionInfo`. |
| `session_list` | none | Lists known sessions, including `closed` and `lost` historical records. A lost or closed ID cannot be reused. |
| `session_status` | `session_id` | Reads lifecycle state without executing Stata. |
| `session_close` | `session_id` | Asks a session to close, cancels its queued/running work as far as possible, and releases its runtime and handles. Returns a session snapshot. |
| `run_code` | `code`, `session_id=None`, `mode="session"`, `working_dir=None`, `timeout=None`, `wait_seconds=10` | Submits inline Stata code. Session mode requires an explicit `session_id`. `mode="batch"` is independent and rejects `session_id`. Returns `RunResult`. |
| `run_file` | `file`, `session_id=None`, `mode="batch"`, `working_dir=None`, `timeout=None`, `wait_seconds=10`, `file_encoding="utf-8"` | Reads a local `.do` file inside allowed roots and submits its contents. Defaults to isolated batch. Session mode requires an explicit `session_id`; batch rejects it. `file_encoding` applies only to files, not inline code. Returns `RunResult`. |
| `job_status` | `job_id` | Returns a `JobView`, including the current `status`, `return_code`, error summary, available log bytes, and log path. |
| `job_output` | `job_id`, `offset=0`, `max_bytes=262144` | Reads UTF-8 text from the job log starting at a **byte** offset. `max_bytes` is `1`–`4194304` (4 MiB). Returns an `OutputSlice`; a chunk may exceed the requested `max_bytes` slightly to finish multi-byte UTF-8 characters (more noticeably for extremely small `max_bytes` on multibyte text). |
| `job_cancel` | `job_id` | Requests cancellation of queued/running work and returns a `JobView` snapshot. A still-pending snapshot is not a final result; poll `job_status`. |

**Resource:** `stata-workbench://jobs/{job_id}/log`. It returns a complete UTF-8 log snapshot assembled internally in slices when the job log is within `SWM_MAX_LOG_BYTES`; above that limit it returns an error directing you to `job_output`. It is not an MCP subscription or a live push stream. The packaged-server MCP walkthrough exercised this resource on a completed real-Stata job; the returned text matched the full log. Prefer `job_output` for large, growing, or still-running logs and for offsets. See the [tool guide](docs/guides/tools.zh.md).

### Sessions and batch are different tools for different jobs

- A **session** is a persistent Stata runtime for stateful analysis: data in memory, macros, returned results, and working directory persist between its jobs. Jobs in one session execute one at a time. Other sessions and batch jobs are separate processes; they do not share Stata memory. Use `session_open` explicitly and retain its `session_id`; there is no implicit default or auto-created session. Calling `run_code` without `session_id` in its default session mode is an error.
- A **batch job** gets a fresh, isolated Stata runtime for that job only. It does not inherit an open session's data or state, needs no open session, and is torn down when finished. Its `mode` is explicit (`run_code(..., mode="batch")` or the default of `run_file`); passing a `session_id` in batch mode is rejected. The fresh runtime explains why batch scripts should load or create everything they need themselves.
- For session calls, the working directory is fixed at `session_open`. Omitting `working_dir` on later calls preserves the current Stata working directory, including a `cd` you issued inside the session. Passing the same original directory again is allowed and inserts a resetting `cd` preamble; passing a different directory is rejected. Start a new session to change its base directory.
- For batch calls, `working_dir` selects the fresh runtime's directory; `None` uses the first allowed root. It is not changed to the `.do` file's parent directory. Use an explicit `working_dir` for relative `save`/`use`/`include` paths.
- The `file` argument of `run_file` is resolved on the **server** side and must name an existing `.do` file inside allowed roots. Prefer an absolute path; a relative `file` is resolved against the server process's working directory, not against the Stata runtime directory. The file is decoded strictly with `file_encoding` (a leading UTF-8 BOM is removed) and sent as Stata code; batch does not `cd` to the do-file's directory.

### `RunResult`, waits, deadlines, and complete status semantics

`run_code` and `run_file` return `RunResult = { job: JobView, output: OutputSlice | null }`. `wait_seconds` (`0`–`600`, default `10`) controls only how long that tool call waits for a possible result. It is **not** the job's execution timeout. If the job finishes within the wait and `wait_seconds > 0`, `output` is an initial log slice (at most 256 KiB), not necessarily the whole log. If `wait_seconds=0`, `output` is `null` even if the job has already finished. If the wait expires first, `job.status` may be `queued` or `running` and the job continues independently; a tool call returning, timing out at the client, or losing its caller is not a job cancellation. Poll `job_status` and read `job_output` using `job_id`.

The job's `timeout` is a separate execution budget: a positive float up to `604800` seconds, defaulting to `SWM_DEFAULT_TIMEOUT`. The deadline is set when the job is accepted, so time spent queued also counts against it. Server-side validation/queue errors are raised as MCP tool errors rather than returned as a successfully accepted job.

`JobView.status` and `OutputSlice.status` use the same lifecycle vocabulary. Only a **terminal** status is a final result; `pending` below is a group of nonterminal states.

| Status | Kind | Meaning | `return_code` | Effect on a session |
|---|---|---|---|---|
| `queued` | pending | Accepted and waiting to execute. Not a result of any kind. | `null` | None; keep polling. |
| `running` | pending | Dispatched or executing. It may later finish, fail, time out, or be cancelled. | `null` | None; keep polling and read available output. |
| `succeeded` | terminal | Runtime reported a normal completion with raw Stata return code `0` and no supervisor/protocol fatal error. | `0` | Still usable unless independently closed/lost. This means the job completed successfully at the return-code level, not that a specification is valid or every intended file/value is correct. |
| `stata_error` | terminal | The runtime reported a real nonzero Stata return code `n`; `error` reads like `Stata returned r(n).` The log contains the diagnostic. | `n` (positive) | Supervisor keeps the session for returned Stata errors; inspect `session_status` and repair state/code. Batch is discarded. |
| `cancelled` | terminal | Cancellation won: queued work was cancelled before running, Stata's break handler returned a nonzero result with cancellation, or forced cancellation won. | Nonzero integer for a cooperative cancelled run; may be `null` for queued/forced cancellation | Queued cancellation and a Stata-cooperative session break do not by themselves discard the session; user state may be partial. If grace expires or the control channel is unavailable throughout grace, the worker is stopped and the session is lost and must be rebuilt. A cancelled batch job's runtime is always torn down. |
| `timed_out` | terminal | The job exceeded its execution deadline. The supervisor stops the worker before publishing this final state. | `null` | **The session is discarded and reported lost. Re-run `session_open` and recreate all in-memory state.** A batch timeout only discards that batch runtime. |
| `worker_lost` | terminal | The runtime died, disconnected, sent an invalid/out-of-order protocol event, or the supervisor restarted while the job was unfinished. State cannot be trusted. | `null` | **Lost; never reuse this ID.** Open a new session and recreate state. |
| `failed` | terminal | A supervisor/runtime infrastructure failure, such as a batch runtime that could not start or a fatal capture/protocol/I/O failure. `error` explains it; it is not a Stata `r(n)` result. | `null`; a Stata runtime fatal with a captured integer code may retain that code alongside the error | No automatic retry. Some failures discard the worker; inspect `session_status` and reopen if it is not usable. |

A terminal job is never silently restarted. `job_cancel` is a **request**, not a synchronously guaranteed `cancelled` outcome: the job may already have reached `succeeded` or `stata_error`; a returned snapshot may still be pending. Cancellation normally uses Stata's cooperative break mechanism during `SWM_CANCEL_GRACE`; when that grace expires, the runtime is stopped and the job becomes `cancelled` while the associated session is lost. If the runtime command channel disappears before normal completion, the job is `worker_lost` instead, even if cancellation had been requested. Treat `timed_out`, `worker_lost`, or a cancelled job where the runtime was forced down as invalidating the old session: `session_status(session_id).state == "lost"` means **create a new session and regenerate/load data; do not try to revive the old ID**. Likewise a server restart marks previously open sessions lost and unfinished persisted jobs `worker_lost`.

Use the terminal `status` as the authoritative outcome. Do not infer success from `return_code == 0` alone, from a truthy-looking log, from `eof`, from MCP transport success, or from an exit code attached to an intermediate event. Check the terminal status and read the log for the Stata diagnostic. `error` is a short lifecycle summary, not a substitute for output. For ordinary Stata errors the log lets you map `r(n)` to the failing command; fixed prose cannot replace the actual diagnostic. For failures, an error string can include local paths or the tail of runtime diagnostics, so treat it as sensitive too.

### Logs, stdout, and byte offsets

Stata's native command echo and output are retained. The worker explicitly enables `set showcommand on` in each execution and captures the output into the job log; it does not inject a seed, enable a reproducibility seed automatically, rewrite your plotting commands, or take over your own Stata log files. Random streams remain Stata's native streams unless your submitted code sets a seed. `run_code` can contain multiple commands; internally the code is executed as a do-file block. `run_file` does not rewrite user commands; a session-mode call may prepend its working-directory preamble as described above.

`job_output` returns `OutputSlice` fields: `job_id`, `status`, `text`, `next_offset`, `available`, `eof`, `truncated`, `return_code`, `error`, `log_path`.

- `offset` is a **byte** position, not a character or line number. `next_offset` is the byte position to supply on the next call for that same job. The default read is 262,144 bytes (`max_bytes` range: 1 byte to 4 MiB). The reader returns whole UTF-8 code points: if the requested byte boundary splits a character and more bytes are already available, it reads further whole-code-point regions to avoid returning broken text, so `next_offset - offset` can exceed `max_bytes`. Under the default-sized slices this overshoot is small; with an extremely small `max_bytes`, such as 1 byte on a long run of CJK text, it can be much larger because the reader may continue until the text decodes cleanly or reaches the available end. Undecodable bytes are replaced with the Unicode replacement character rather than stalling polling. Always use the returned offsets; do not assume each call advances by exactly `max_bytes` characters or bytes.
- `available` is the current byte size of the log. `truncated` means more bytes were already available beyond this slice. `next_offset < available` usually means more to read. When `eof` is `true`, the job was terminal and this slice reached its then-available end; keep polling the authoritative status if you need the final outcome. `eof: false` is normal for a pending job even when you have caught up to the current end; an empty pending slice can leave `next_offset == offset`. Do not busy-spin or assume finality from that.
- Continue with `offset=next_offset` until the job is terminal and you have consumed the complete log. If a slice contains no progress while the job is pending (for example, only an incomplete UTF-8 character is available so far), poll `job_status` again later. An `offset` greater than the current log size is rejected; restart that job at offset `0`. Do not carry an offset to another job. Terminal output can still be `truncated: true` when only a prefix fit in one call. Very large logs may require many slices, and retention pruning can remove old job records/logs.
- The resource returns the complete text snapshot rather than an offset slice, subject to `SWM_MAX_LOG_BYTES`. For logs that are large, growing, unfinished, or over the resource limit, use `job_output` and offsets.

**Logs may contain sensitive research data.** They can include command echo, data values, estimates, variable labels, file paths, and anything your code displays. Runtime diagnostic logs may include arguments, stack traces, and environment details. `data_dir` also stores `state.json` with job paths, states, and errors. There is no redaction, application-level encryption, or multi-user access control in v0.1.0. Choose a private `SWM_DATA_DIR`, do not expose it, and never publish or commit real logs, datasets, credentials, or state files.

## Short end-to-end tutorial

This uses only synthetic toy data. It is a usage walkthrough; the evidence and limitations of the tested implementation are recorded in the [changelog](CHANGELOG.md). The snippets in [examples/toy_session.do](examples/toy_session.do) and [examples/toy_batch.do](examples/toy_batch.do) are the same toys to copy. Choose an existing demo directory inside `SWM_ALLOWED_ROOTS`, for example `D:\swm\projects\swm-demo`, and let the server's environment from above point to it. The Chinese [tutorial guide](docs/guides/tutorial.zh.md) expands the polling and output loop.

1. **Open a session explicitly.** The returned ID is dynamic; store it as `sid`.

   ```json
   {"working_dir": "D:\\swm\\projects\\swm-demo"}
   ```

   Call `session_open` with that argument. A successful `SessionInfo` has `state: "ready"`, a `session_id` such as `s-1a2b3c4d5e6f`, and one backend entry with its PID, edition, Stata version, and Python version. Runtime values vary by machine. Remember that `sid`; nothing chooses a default session for you.

2. **Create, inspect, and save the session's toy data with `run_code`.** Copy the content from [examples/toy_session.do](examples/toy_session.do) into the `code` argument and also pass `mode: "session"`, `session_id: sid`, and `wait_seconds: 30`:

   ```stata
   clear
   set obs 5
   generate int id = _n
   generate double treated = mod(id, 2)
   generate double income = 100 + 10 * id
   generate double score = 50 + 2 * treated + 0.25 * income
   display "SWM_TOY_SESSION rows=" _N
   quietly summarize score
   display "SWM_TOY_SESSION score_mean=" %8.2f r(mean)
   save "swm_session_toy.dta", replace
   ```

   The code creates five observations, shows five rows and a mean score of `83.70`, and saves `swm_session_toy.dta` in the demo directory. With `wait_seconds=30` a quick toy job normally returns a terminal `succeeded` job immediately; use its `job.job_id` for `job_output` if you want the complete echoed log. If instead you set `wait_seconds=0`, `output` is `null` and you must poll: call `job_status` with that ID until `status` is terminal. A `queued` or `running` answer is only pending. Actual log text, IDs, versions, and byte counts come from your own run, not from this example.

3. **Run a self-contained file as a batch job.** With the demo directory as `working_dir`, call `run_file` on the absolute path of [examples/toy_batch.do](examples/toy_batch.do), e.g. `file: "D:\\path\\to\\stata-workbench-mcp\\examples\\toy_batch.do"`, `mode: "batch"`, `wait_seconds: 0`. Do not pass `session_id`. It independently creates the same deterministic toy and saves `swm_batch_toy.dta`; it never sees the session's in-memory copy. `RunResult.job.mode` is `batch`, `session_id` is `null`, and `output` is `null` because of the zero wait. Keep its `bid = job.job_id`.

4. **Poll and page output using `offset`.** Call `job_status` for `bid` until its `status` is terminal (for example `succeeded` with `return_code: 0`). Then call `job_output` with `job_id: bid`, `offset: 0`, and optionally a small `max_bytes` such as `256` to see paging. The result includes a fresh `status`, `text`, `next_offset`, `available`, `truncated`, and `eof`. If it is not `eof` and more output is already available, call `job_output` again with `job_id: bid` and `offset: <previous next_offset>`; never count characters by hand. Continue until terminal and `eof: true`. If the job is still pending with no new bytes, poll its status later instead of spinning. The toy log normally fits in one default-sized slice, so a second offset call is only needed when the returned slice was actually truncated or you deliberately requested tiny slices.

5. **Close the session.** Call `session_close` with `session_id: sid` when done to release its runtime and file handles. If a job has reached `timed_out`, `worker_lost`, or its cancelled session is `lost`, close is not a revival: open a new session and recreate data before continuing.

## Security boundaries and safe use

- **`allowed_roots` is input validation, not a code sandbox.** It checks directories supplied as `working_dir` and the `run_file` path before dispatch. Stata code submitted through `run_code` or inside a `.do` file is arbitrary trusted code. It can execute shell/system operations, load extensions, read and write files outside allowed roots, and access the network using the OS account's permissions. Path checks do not confine what Stata itself does.
- **Stdio is not a sandbox.** The server is a child process with its user's privileges and receives the configured environment. The stdio transport is local process IPC; it has no remote authentication layer. Trust the client and the environment.
- **Loopback HTTP is neither authentication nor a sandbox.** v0.1.0 binds `127.0.0.1` only, uses no remote authentication or multi-tenancy, and has DNS-rebinding host/origin restrictions. Do not expose `/mcp` or `/health` with a public bind, tunnel, port forward, or reverse proxy and do not bypass those restrictions. Other local processes may still reach loopback services; the design assumes a single trusted local user. `server_info` reports `remote_auth: false`.
- **No data protection is added for you.** Captured logs, runtime diagnostics, and state can contain sensitive research or environment information. Redact before sharing. Never commit real data, credentials, Stata license material, or logs to this repository; the provided toys are synthetic. For vulnerability reporting see [SECURITY.md](SECURITY.md); never include real licensed data or secrets in a report.

## What v0.1.0 does not do

- No remote authentication, authorization, TLS termination, or multi-tenant isolation; not a hosted service.
- No live push notifications, streaming transport updates, or resource subscriptions. Output is pulled via `job_output`/`job_status`; the resource is a snapshot.
- No structured estimation extraction: no typed `e()` results, coefficient tables, standard errors, or p-value objects solely from the returned MCP values. Read native Stata text/logs instead. `structured_estimates` is `false`.
- No automatic graph export, plotting rewrite, or graphical artifact capture. Use your own Stata graph-export commands and files if needed. `graph_export` is `false`.
- No arbitrary-Stata-code sandbox, OS containment, permission broker, or remote execution sandbox. `allowed_roots` is not one.
- No Stata-free CI promise or bundled substitute engine. Unit tests can substitute fake workers for supervisor protocol tests, but real Stata/PyStata verification needs a licensed local installation; CI policy belongs to the repository's workflows. v0.1.0 does not ship Stata and cannot make a no-Stata runner execute real Stata.
- No PyPI release, automatic Stata/PyStata installation, universal version compatibility claim, or automatic takeover of another service or port. No automatic restart/resume of a terminal job, and no durable recovery of lost Stata memory.

Additional Chinese guides: [documentation index](docs/README.md), [configuration](docs/guides/configuration.zh.md), [tools and lifecycle](docs/guides/tools.zh.md), [tutorial](docs/guides/tutorial.zh.md), and [troubleshooting](docs/guides/troubleshooting.zh.md).

## Agent skill for this MCP

The repository ships an agent skill at [`skills/stata-workbench/`](skills/stata-workbench/README.md). Its entry [`SKILL.md`](skills/stata-workbench/SKILL.md) teaches an agent to select explicit session or independent batch, distinguish job status from return text, poll pending work without duplicate submission, page UTF-8 logs with byte offsets, cancel/recover safely and preserve research provenance. It is a portable Agent Skill (Markdown and YAML frontmatter), separate from the Python package; installing or upgrading the wheel does not automatically install it into a Harness. Copy the full skill directory to the Harness's local skill root as described in the [skill installation note](skills/stata-workbench/README.md), then verify the catalog lists `stata-workbench` and the tools are connected. The skill's examples use bare operations with a clearly identified DSH `mcp__stata-workbench__*` naming example; your client's actual registered names remain authoritative. It does not bundle Stata, credentials or registry scripts.

## Development, verification, and license

See [CONTRIBUTING.md](CONTRIBUTING.md) for the local development workflow, test expectations, and documentation/example conventions. Locally, the protocol/state-machine suite and licensed real-Stata integration suite passed; GitHub-hosted checks cover the unlicensed tests, not a claim of running Stata on every platform. The [changelog](CHANGELOG.md) records the verification boundary and remaining limitations.

The project code is released under the [MIT License](LICENSE), copyright © 2026 Karuisawa-Mrs. That license does not grant any rights to Stata, PyStata, or third-party data; your own licensed Stata terms continue to apply.
