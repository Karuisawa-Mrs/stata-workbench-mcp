"""MCP adapter: thin, typed tools over Supervisor. Also hosts the local health check."""

from __future__ import annotations

import asyncio
from importlib.metadata import PackageNotFoundError, version
from typing import Annotated, Literal

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ResourceError, ToolError
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import Field
from starlette.requests import Request
from starlette.responses import JSONResponse

from .models import JobView, OutputSlice, RunResult, SessionInfo
from .settings import MAX_OUTPUT_BYTES, Settings
from .supervisor import Supervisor, SupervisorError


def _version() -> str:
    try:
        return version("stata-workbench-mcp")
    except PackageNotFoundError:
        return "0.1.0"


def build_server(supervisor: Supervisor, settings: Settings) -> FastMCP:
    mcp = FastMCP(
        "Stata Workbench MCP",
        instructions=(
            "Supervised local Stata. Open an explicit session for stateful work; use run_file with mode=batch for independent scripts. "
            "A job returned before completion may still be running: use job_status, job_output(offset=next_offset), and job_cancel. "
            "Check job.status: succeeded is the only successful terminal state. Timeouts and cancellations may discard the session; "
            "a lost session cannot be reused. Logs may contain research data."
        ),
        host="127.0.0.1",
        port=43217,
        streamable_http_path="/mcp",
        json_response=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=["127.0.0.1:*", "localhost:*", "[::1]:*"],
            allowed_origins=["http://127.0.0.1:*", "http://localhost:*"],
        ),
    )

    def call(fn, *args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except SupervisorError as exc:
            raise ToolError(str(exc)) from None

    # ---------- core ----------

    @mcp.tool()
    def server_info() -> dict:
        """Report server/backend versions, limits, and capabilities. Does not start Stata."""
        return {
            "name": "stata-workbench-mcp",
            "version": _version(),
            "protocol": "mcp",
            "backend": "PyStata in isolated process per session; same runtime per batch job",
            "stata_version": next(
                (b.stata_version for s in supervisor.list_sessions() for b in s.backends if b.stata_version), None
            ),
            "limits": {
                "max_sessions": settings.max_sessions,
                "max_workers": settings.max_workers,
                "max_jobs_per_session": settings.max_jobs_per_session,
                "max_log_bytes": settings.max_log_bytes,
                "default_timeout": settings.default_timeout,
                "max_output_slice_bytes": MAX_OUTPUT_BYTES,
            },
            "allowed_roots": [str(x) for x in settings.allowed_roots],
            "capabilities": {
                "persistent_sessions": True,
                "batch": True,
                "cancel": True,
                "incremental_output": True,
                "live_push_notifications": False,
                "structured_estimates": False,
                "graph_export": False,
                "remote_auth": False,
            },
        }

    @mcp.tool()
    async def session_open(working_dir: str | None = None) -> SessionInfo:
        """Start a new persistent Stata runtime. Explicitly supply working_dir within allowed roots when needed."""
        return await asyncio.to_thread(call, supervisor.open_session, working_dir)

    @mcp.tool()
    def session_list() -> list[SessionInfo]:
        """List sessions, including closed and lost sessions. A lost session cannot be reused."""
        return supervisor.list_sessions()

    @mcp.tool()
    def session_status(session_id: str) -> SessionInfo:
        """Read a session's current lifecycle state without executing Stata."""
        return call(supervisor.session_info, session_id)

    @mcp.tool()
    async def session_close(session_id: str) -> SessionInfo:
        """Cancel pending work and close a session, releasing its Stata runtime and file handles."""
        return await asyncio.to_thread(call, supervisor.session_close, session_id)

    # ---------- execution ----------

    @mcp.tool()
    async def run_code(
        code: Annotated[
            str,
            Field(
                description="Stata commands or a do-file block. Command echo stays on; no injected seed or rewritten graph/log commands."
            ),
        ],
        session_id: str | None = None,
        mode: Literal["session", "batch"] = "session",
        working_dir: str | None = None,
        timeout: float | None = None,
        wait_seconds: float = 10,
    ) -> RunResult:
        """Run Stata code with native command echo and logging, without injected seeds or rewritten commands. Batch is independent and returns a log. Session retains state and is serialized per session. A pending job must be polled; timeout is the job's execution limit, not the polling limit."""
        return await asyncio.to_thread(
            call,
            supervisor.submit,
            mode=mode,
            code=code,
            session_id=session_id,
            working_dir=working_dir,
            timeout=timeout,
            wait=wait_seconds,
        )

    @mcp.tool()
    async def run_file(
        file: Annotated[str, Field(description="Path to a local .do file inside allowed roots.")],
        session_id: str | None = None,
        mode: Literal["session", "batch"] = "batch",
        working_dir: str | None = None,
        timeout: float | None = None,
        wait_seconds: float = 10,
        file_encoding: str = "utf-8",
    ) -> RunResult:
        """Run an unmodified .do file. Batch is isolated; session runs in existing state and sets directory only at open.
        Use file_encoding for legacy local files such as gb18030 or cp1252."""
        return await asyncio.to_thread(
            call,
            supervisor.submit,
            mode=mode,
            file=file,
            session_id=session_id,
            working_dir=working_dir,
            timeout=timeout,
            wait=wait_seconds,
            file_encoding=file_encoding,
        )

    @mcp.tool()
    def job_status(job_id: str) -> JobView:
        """Check job state and return code. Pending means running or waiting; terminal results never silently restart."""
        return call(supervisor.job_status, job_id)

    @mcp.tool()
    def job_output(job_id: str, offset: int = 0, max_bytes: int = 262144) -> OutputSlice:
        """Read UTF-8 output from a byte offset. Advance using next_offset; truncated means more is available now, eof means final."""
        return call(supervisor.read_output, job_id, offset, max_bytes)

    @mcp.tool()
    async def job_cancel(job_id: str) -> JobView:
        """Request interruption of a running job or cancel a queued job. If grace expires the runtime is stopped and session lost."""
        return await asyncio.to_thread(call, supervisor.job_cancel, job_id)

    @mcp.resource("stata-workbench://jobs/{job_id}/log")
    def job_log(job_id: str) -> str:
        """UTF-8 text snapshot of a job's log, up to SWM_MAX_LOG_BYTES. Prefer job_output for large, growing, or finished logs."""
        view = call(supervisor.job_status, job_id)
        if view.output_available > settings.max_log_bytes:
            raise ResourceError(
                f"Log is {view.output_available} bytes, above the {settings.max_log_bytes}-byte resource limit; use job_output offsets."
            )
        parts: list[str] = []
        offset = 0
        try:
            while True:
                chunk = call(supervisor.read_output, job_id, offset, MAX_OUTPUT_BYTES)
                if chunk.next_offset == offset and not chunk.eof:
                    raise ResourceError("Log has not advanced; retry the resource or use job_output when more data is available.")
                parts.append(chunk.text)
                offset = chunk.next_offset
                if chunk.eof:
                    break
        except SupervisorError as exc:
            raise ResourceError(str(exc)) from None
        return "".join(parts)

    # ---------- loopback diagnostics ----------

    @mcp.custom_route("/health", methods=["GET"])
    async def health(_: Request) -> JSONResponse:
        sessions = supervisor.list_sessions()
        return JSONResponse(
            {
                "ok": not supervisor._closing,
                "service": "stata-workbench-mcp",
                "version": _version(),
                "sessions": len(sessions),
                "active_sessions": sum(s.state in {"ready", "busy"} for s in sessions),
            }
        )

    return mcp


def run_server(settings: Settings, transport: Literal["stdio", "streamable-http"] = "streamable-http", port: int = 43217) -> None:
    supervisor = Supervisor(settings)
    mcp = build_server(supervisor, settings)
    if port < 1024 or port > 65535:
        supervisor.close()
        raise ValueError("port must be between 1024 and 65535")
    if transport != "streamable-http":
        supervisor.close()
        raise ValueError("use the 'mcp' command or --transport stdio for the stdio transport")
    mcp.settings.port = port
    try:
        mcp.run(transport="streamable-http")
    finally:
        supervisor.close()
