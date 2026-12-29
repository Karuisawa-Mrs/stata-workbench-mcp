"""Public result contracts shared by the supervisor, CLI, and MCP adapter."""

from typing import Literal

from pydantic import BaseModel, Field

Terminal = Literal["succeeded", "stata_error", "cancelled", "timed_out", "worker_lost", "failed"]
Pending = Literal["queued", "running"]
SessionState = Literal["starting", "ready", "busy", "closing", "closed", "lost"]
RunMode = Literal["session", "batch"]


class SessionInfo(BaseModel):
    session_id: str
    state: SessionState
    created_at: str
    working_dir: str | None = None
    error: str | None = None
    backends: list["RuntimeInfo"] = Field(default_factory=list)


class RuntimeInfo(BaseModel):
    epoch: int = 0
    pid: int
    stata_version: str = ""
    edition: str = ""
    python: str = ""


class JobView(BaseModel):
    job_id: str
    mode: RunMode
    session_id: str | None = None
    status: Terminal | Pending
    return_code: int | None = None
    error: str | None = None
    output_available: int = 0
    log_path: str | None = None


class OutputSlice(BaseModel):
    job_id: str
    status: Terminal | Pending
    text: str
    next_offset: int = Field(description="Next byte offset; pass it back to resume reading.")
    available: int = Field(description="Bytes currently available in the log.")
    eof: bool
    truncated: bool = False
    return_code: int | None = None
    error: str | None = None
    log_path: str | None = None


class RunResult(BaseModel):
    job: JobView
    output: OutputSlice | None = None


SessionInfo.model_rebuild()
