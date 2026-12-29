"""Local configuration; no secrets belong in this file."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator

MAX_OUTPUT_BYTES = 4 * 1024 * 1024


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    data_dir: Path
    allowed_roots: list[Path]
    stata_home: Path | None = None
    pystata_path: Path | None = None
    python: Path | None = None
    edition: str = "mp"
    max_sessions: int = Field(default=4, ge=1, le=64)
    max_jobs: int = Field(default=200, ge=2, le=10000)
    max_jobs_per_session: int = Field(default=16, ge=1, le=128)
    max_workers: int = Field(default=2, ge=1, le=32)
    default_timeout: float = Field(default=600, gt=0, le=86400 * 7)
    initialization_timeout: float = Field(default=120, gt=0, le=1800)
    cancel_grace: float = Field(default=3, gt=0, le=60)
    shutdown_timeout: float = Field(default=15, gt=0, le=120)
    max_log_bytes: int = Field(default=64 * 1024 * 1024, ge=65536)

    @field_validator("edition")
    @classmethod
    def _edition(cls, value: str) -> str:
        value = value.lower()
        if value not in {"mp", "se", "be"}:
            raise ValueError("edition must be mp, se, or be")
        return value

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> Settings:
        e = os.environ if env is None else env

        def path(name: str) -> Path | None:
            value = e.get(name, "").strip()
            return Path(value).expanduser().resolve() if value else None

        data = path("SWM_DATA_DIR") or (Path.home() / ".stata-workbench-mcp").resolve()
        roots = e.get("SWM_ALLOWED_ROOTS", "").split(os.pathsep)
        home = e.get("SWM_STATA_HOME", "").strip()
        if not home:
            exe = shutil.which("stata-mp" if e.get("SWM_EDITION", "mp") == "mp" else "stata")
            home = str(Path(exe).resolve().parent) if exe else ""
        pystata = e.get("SWM_PYSTATA_PATH", "").strip()
        if not pystata and home:
            candidate = Path(home) / "utilities"
            if (candidate / "pystata").is_dir():
                pystata = str(candidate)
        values: dict = {
            "data_dir": data,
            "allowed_roots": [Path(x).expanduser().resolve() for x in roots if x] or [Path.cwd().resolve()],
            "stata_home": Path(home).expanduser().resolve() if home else None,
            "pystata_path": Path(pystata).expanduser().resolve() if pystata else None,
            "python": path("SWM_PYTHON"),
            "edition": e.get("SWM_EDITION", "mp"),
        }
        for key, name, kind in [
            ("max_sessions", "SWM_MAX_SESSIONS", int),
            ("max_jobs", "SWM_MAX_JOBS", int),
            ("max_workers", "SWM_MAX_WORKERS", int),
            ("max_jobs_per_session", "SWM_MAX_JOBS_PER_SESSION", int),
            ("default_timeout", "SWM_DEFAULT_TIMEOUT", float),
            ("initialization_timeout", "SWM_INIT_TIMEOUT", float),
            ("cancel_grace", "SWM_CANCEL_GRACE", float),
            ("shutdown_timeout", "SWM_SHUTDOWN_TIMEOUT", float),
            ("max_log_bytes", "SWM_MAX_LOG_BYTES", int),
        ]:
            if e.get(name, "").strip():
                values[key] = kind(e[name])
        return cls(**values)
