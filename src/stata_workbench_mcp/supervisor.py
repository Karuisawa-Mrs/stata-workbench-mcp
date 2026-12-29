"""Job/session supervision. This module never imports Stata or PyStata."""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .models import JobView, OutputSlice, RunMode, RunResult, RuntimeInfo, SessionInfo, SessionState
from .runtime import WorkerLost, WorkerProcess, WorkerStartError
from .settings import MAX_OUTPUT_BYTES, Settings

TERMINAL = {"succeeded", "stata_error", "cancelled", "timed_out", "worker_lost", "failed"}


class SupervisorError(Exception):
    """A user-facing validation or lifecycle error."""


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _id(prefix: str) -> str:
    return prefix + "-" + uuid.uuid4().hex[:12]


@dataclass
class Job:
    job_id: str
    mode: RunMode
    session_id: str | None
    status: str = "queued"
    return_code: int | None = None
    error: str | None = None
    log_path: Path | None = None
    created_at: str = field(default_factory=_now)
    started_at: str | None = None
    finished_at: str | None = None
    deadline: float | None = None
    cancel_requested: threading.Event = field(default_factory=threading.Event)
    done: threading.Event = field(default_factory=threading.Event)
    payload: dict[str, Any] | None = None
    worker: WorkerProcess | None = None
    owned_worker: bool = False

    def view(self) -> JobView:
        available = self.log_path.stat().st_size if self.log_path and self.log_path.exists() else 0
        return JobView(
            job_id=self.job_id,
            mode=self.mode,
            session_id=self.session_id,
            status=self.status,  # type: ignore[arg-type]
            return_code=self.return_code,
            error=self.error,
            output_available=available,
            log_path=str(self.log_path) if self.log_path else None,
        )

    def disk(self) -> dict[str, Any]:
        return {
            **self.view().model_dump(exclude={"output_available"}),
            "log_file": self.log_path.name if self.log_path else None,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
        }


@dataclass
class Session:
    session_id: str
    working_dir: Path
    state: SessionState = "starting"
    created_at: str = field(default_factory=_now)
    error: str | None = None
    queue: list[str] = field(default_factory=list)
    closing: bool = False
    backends: list[RuntimeInfo] = field(default_factory=list)
    worker: WorkerProcess | None = field(default=None, repr=False)
    thread: threading.Thread | None = field(default=None, repr=False)
    condition: threading.Condition = field(default_factory=threading.Condition, repr=False)

    def view(self) -> SessionInfo:
        return SessionInfo(
            session_id=self.session_id,
            state=self.state,
            created_at=self.created_at,  # type: ignore[arg-type]
            working_dir=str(self.working_dir),
            error=self.error,
            backends=list(self.backends),
        )


class Supervisor:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.data_dir = settings.data_dir
        self.jobs_dir = self.data_dir / "jobs"
        self.logs_dir = self.data_dir / "logs"
        self.jobs_dir.mkdir(parents=True, exist_ok=True)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._lifecycle_lock = threading.RLock()
        self._closed_sessions: set[str] = set()
        self._jobs: dict[str, Job] = {}
        self._sessions: dict[str, Session] = {}
        self._closing = False
        self._slots = threading.BoundedSemaphore(settings.max_workers)
        self._load_state()

    # ---------- durable metadata ----------

    @property
    def _state_path(self) -> Path:
        return self.data_dir / "state.json"

    def _load_state(self) -> None:
        path = self._state_path
        if not path.exists():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not isinstance(data.get("jobs"), list) or not isinstance(data.get("sessions"), list):
                raise ValueError("unexpected state schema")
            now = _now()
            for raw in data["jobs"]:
                job = Job(
                    raw["job_id"],
                    raw["mode"],
                    raw.get("session_id"),
                    raw["status"],
                    raw.get("return_code"),
                    raw.get("error"),
                    self.jobs_dir / raw["log_file"] if raw.get("log_file") else None,
                    raw.get("created_at", now),
                    raw.get("started_at"),
                    raw.get("finished_at"),
                )
                if job.status not in TERMINAL:
                    job.status = "worker_lost"
                    job.error = "Supervisor restarted before this job reached a terminal state."
                    job.finished_at = now
                    job.done.set()
                self._jobs[job.job_id] = job
            for raw in data["sessions"]:
                sid = raw["session_id"]
                self._sessions[sid] = Session(
                    sid,
                    Path(raw["working_dir"]),
                    "lost",
                    raw.get("created_at", now),
                    "Supervisor restarted; this session is no longer available.",
                )
        except (OSError, ValueError, KeyError, TypeError) as exc:
            backup = path.with_suffix(f".corrupt-{int(time.time())}.json")
            try:
                os.replace(path, backup)
            except OSError:
                pass
            raise SupervisorError(f"Cannot read preserved state {path}: {exc}. A corrupt copy was moved to {backup}.") from exc
        self._persist()

    def _persist(self) -> None:
        with self._lock:
            data = {
                "version": 1,
                "jobs": [j.disk() for j in self._jobs.values()],
                "sessions": [
                    {**s.view().model_dump(exclude={"backends"}), "working_dir": str(s.working_dir)}
                    for s in self._sessions.values()
                ],
            }
            tmp = self.data_dir / f".state-{os.getpid()}-{threading.get_ident()}.tmp"
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            for attempt in range(20):
                try:
                    os.replace(tmp, self._state_path)
                    break
                except PermissionError:
                    if attempt == 19:
                        tmp.unlink(missing_ok=True)
                        raise
                    time.sleep(0.02)

    def _mark_lost_locked(self, session_id: str, error: str) -> None:
        session = self._sessions.get(session_id)
        if session is None or session.state in {"closed", "lost"} or session.closing:
            return
        session.state = "lost"
        session.error = error
        for jid in list(session.queue):
            pending = self._jobs[jid]
            if pending.status not in TERMINAL:
                self._finish(pending, "failed", error="Session was lost before this job started: " + error, already_locked=True)
        session.queue.clear()

    def _expire_if_due(self, job: Job) -> bool:
        """Finish an unstarted job whose admission deadline has elapsed, without dispatching it."""
        if job.deadline is not None and time.monotonic() >= job.deadline:
            return self._finish(
                job,
                "timed_out",
                error="Execution deadline expired before Stata started; job was not dispatched.",
            )
        return False

    def _finish(
        self,
        job: Job,
        status: str,
        *,
        rc: int | None = None,
        error: str | None = None,
        discard_session: bool = False,
        already_locked: bool = False,
    ) -> bool:
        if status not in TERMINAL:
            raise ValueError(f"not terminal: {status}")
        with self._lock:
            if job.status in TERMINAL:
                return False
            if (
                not already_locked
                and job.mode == "session"
                and job.session_id
                and (discard_session or status in {"timed_out", "worker_lost"})
            ):
                self._mark_lost_locked(job.session_id, error or "Runtime state is no longer trustworthy.")
            job.status = status
            job.return_code = rc if status in {"succeeded", "stata_error", "cancelled", "failed"} else None
            job.error = error
            job.finished_at = _now()
            job.payload = None
            job.done.set()
            self._persist()
            return True

    # ---------- validation ----------

    def _inside(self, value: str | Path, *, directory: bool = False) -> Path:
        if "\x00" in str(value):
            raise SupervisorError("Paths must not contain NUL bytes")
        path = Path(value).expanduser().resolve()
        if not any(path == root or path.is_relative_to(root) for root in self.settings.allowed_roots):
            raise SupervisorError(f"Path is outside SWM_ALLOWED_ROOTS: {path}")
        if directory and not path.is_dir():
            raise SupervisorError(f"Working directory does not exist: {path}")
        return path

    def _job(self, job_id: str) -> Job:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise SupervisorError(f"Unknown job_id: {job_id}")
            return job

    def _session(self, session_id: str) -> Session:
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                raise SupervisorError(f"Unknown session_id: {session_id}")
            return session

    # ---------- sessions ----------

    def open_session(self, working_dir: str | None = None) -> SessionInfo:
        with self._lifecycle_lock:
            return self._open_session(working_dir)

    def _open_session(self, working_dir: str | None = None) -> SessionInfo:
        directory = self._inside(working_dir, directory=True) if working_dir else self.settings.allowed_roots[0]
        if not directory.is_dir():
            raise SupervisorError(f"Working directory does not exist: {directory}")
        self._ensure_writable()
        sid = _id("s")
        session = Session(sid, directory)
        with self._lock:
            alive = sum(s.state in {"starting", "ready", "busy"} for s in self._sessions.values())
            if alive >= self.settings.max_sessions:
                raise SupervisorError(f"Session limit reached ({self.settings.max_sessions}); close a session first")
            self._sessions[sid] = session
            self._persist()
        try:
            worker = WorkerProcess(self.settings, directory, self.logs_dir / f"runtime-{sid}.log")
            info = worker.start()
            session.backends.append(RuntimeInfo(epoch=1, **info))
            with self._lock:
                if session.closing:
                    worker.kill()
                    raise WorkerLost("Session was closed during initialization.")
                session.worker = worker
                session.state = "ready"
                session.thread = threading.Thread(target=self._session_loop, args=(session,), name=f"session-{sid}", daemon=True)
                session.thread.start()
            return self.session_info(sid)
        except (SupervisorError, WorkerStartError, WorkerLost, OSError, ValueError) as exc:
            self._lose_session(
                session, f"Could not start Stata: {exc}{self._runtime_log_hint(self.logs_dir / f'runtime-{sid}.log')}"
            )
            raise SupervisorError(session.error or str(exc)) from exc

    def _ensure_writable(self) -> None:
        with self._lock:
            if self._closing:
                raise SupervisorError("Supervisor is shutting down")

    def _runtime_log_hint(self, path: Path) -> str:
        try:
            text = path.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            text = ""
        return f" Runtime diagnostics: {path}" + (f" — {text[-800:]}" if text else "")

    def list_sessions(self) -> list[SessionInfo]:
        with self._lock:
            return [s.view() for s in self._sessions.values()]

    def session_info(self, session_id: str) -> SessionInfo:
        with self._lock:
            return self._session(session_id).view()

    def session_close(self, session_id: str) -> SessionInfo:
        with self._lifecycle_lock:
            return self._session_close(session_id)

    def _session_close(self, session_id: str) -> SessionInfo:
        session = self._session(session_id)
        with session.condition:
            if session_id in self._closed_sessions or session.state in {"closed", "lost", "closing"}:
                thread = session.thread
            else:
                session.closing = True
                self._closed_sessions.add(session_id)
                session.state = "closing"
                for jid in session.queue:
                    self._finish(self._jobs[jid], "cancelled", error="Session closed before the job started.")
                session.queue.clear()
                for job in list(self._jobs.values()):
                    if job.session_id == session_id and not job.done.is_set():
                        job.cancel_requested.set()
                thread = session.thread
                session.condition.notify_all()
                if thread is None:
                    session.state = "closed"
                    session.error = session.error or "Session closed."
                    if session.worker is not None:
                        session.worker.kill()
                        session.worker = None
                    self._persist()
        if thread is not None and thread is not threading.current_thread():
            thread.join(self.settings.cancel_grace + self.settings.shutdown_timeout + 3)
        return self.session_info(session_id)

    def _detach(self, session: Session, worker: WorkerProcess | None, error: str) -> None:
        if worker is not None:
            worker.kill()
        with session.condition:
            with self._lock:
                if session.state not in {"closed", "lost"}:
                    if session.closing:
                        session.state = "closed"
                        session.error = "Session closed."
                    else:
                        session.state = "lost"
                        session.error = error
                    for jid in session.queue:
                        pending = self._jobs.get(jid)
                        if pending is not None and pending.status not in TERMINAL:
                            self._finish(
                                pending,
                                "cancelled" if session.closing else "failed",
                                error="Session closed before this job started."
                                if session.closing
                                else f"Session lost before this job started: {error}",
                            )
                    session.queue.clear()
                    for job in list(self._jobs.values()):
                        if job.session_id == session.session_id and job.status == "running":
                            job.worker = None
                            self._finish(
                                job,
                                "worker_lost",
                                error="Session closed while the runtime was being terminated." if session.closing else error,
                            )
                self._persist()
            session.condition.notify_all()

    def _lose_session(self, session: Session, error: str) -> None:
        with self._lock:
            worker = session.worker
            session.worker = None
        self._detach(session, worker, error)

    def _session_loop(self, session: Session) -> None:
        worker = session.worker
        assert worker is not None
        try:
            while True:
                with session.condition:
                    session.condition.wait_for(lambda: bool(session.queue) or session.closing)
                    if not session.queue:
                        if session.closing:
                            worker.shutdown()
                            with self._lock:
                                session.state = "closed"
                                session.error = session.error or "Session closed."
                                self._persist()
                            return
                        continue
                    jid = session.queue.pop(0)
                job = self._jobs[jid]
                acquired = False
                lost = False
                try:
                    while not acquired:
                        if job.done.is_set() or session.closing:
                            self._finish(job, "cancelled", error="Cancelled before execution started.")
                            break
                        if job.cancel_requested.is_set():
                            self._finish(job, "cancelled", error="Cancelled before execution started.")
                            break
                        if self._expire_if_due(job):
                            lost = True
                            break
                        timeout = 0.04 if job.deadline is None else max(0.0, min(0.04, job.deadline - time.monotonic()))
                        acquired = self._slots.acquire(timeout=timeout)
                        if not acquired and self._expire_if_due(job):
                            lost = True
                    if acquired and not lost:
                        with self._lock:
                            if job.done.is_set():
                                pass
                            elif self._expire_if_due(job):
                                lost = True
                            else:
                                job.worker = worker
                        if not lost:
                            lost = self._execute(job)
                            self._slots.release()
                            acquired = False
                finally:
                    if acquired:
                        self._slots.release()
                    with session.condition:
                        with self._lock:
                            if job.worker is worker and job.done.is_set():
                                job.worker = None
                            if not session.closing and not lost and session.state not in {"lost", "closed"}:
                                pending = any(p not in TERMINAL for p in session.queue)
                                session.state = "busy" if pending else "ready"
                                self._persist()
                        session.condition.notify_all()
                if lost:
                    self._lose_session(session, f"Stata runtime {worker.info.get('pid')} was lost: {job.error or 'no response'}")
                    return
        except BaseException as exc:
            self._lose_session(session, f"Session dispatcher failed: {type(exc).__name__}: {exc}")

    # ---------- submission ----------

    def submit(
        self,
        *,
        mode: str,
        code: str | None = None,
        file: str | None = None,
        session_id: str | None = None,
        working_dir: str | None = None,
        timeout: float | None = None,
        file_encoding: str = "utf-8",
        wait: float = 10,
    ) -> RunResult:
        self._ensure_writable()
        if (code is None) == (file is None):
            raise SupervisorError("Provide exactly one of code or file")
        if code is not None and file_encoding != "utf-8":
            raise SupervisorError("file_encoding applies only to file, not inline code")
        if code is not None:
            if not code.strip():
                raise SupervisorError("code must not be blank")
            if "\x00" in code:
                raise SupervisorError("code must not contain NUL bytes")
            if len(code.encode("utf-8")) > 2 * 1024 * 1024:
                raise SupervisorError("code exceeds 2 MiB; put it in a .do file and use run_file")
        limit = self.settings.default_timeout if timeout is None else timeout
        if not 0 < limit <= 86400 * 7:
            raise SupervisorError("timeout must be between 0 seconds and 7 days")
        if not 0 <= wait <= 600:
            raise SupervisorError("wait_seconds must be between 0 and 600")
        directory = self._inside(working_dir, directory=True) if working_dir is not None else None
        if mode == "session":
            if not session_id:
                raise SupervisorError("session_id is required for session mode")
            if directory is not None and directory != self._session(session_id).working_dir:
                raise SupervisorError(
                    "A session keeps its working directory; pass the original working_dir or start a new session"
                )
        elif mode == "batch":
            if session_id is not None:
                raise SupervisorError("session_id is not valid in batch mode")
            if directory is None:
                directory = self.settings.allowed_roots[0]
            if not directory.is_dir():
                raise SupervisorError(f"Working directory does not exist: {directory}")
        else:
            raise SupervisorError("mode must be session or batch")
        payload = self._build_payload(
            code=code,
            file=file,
            working_dir=directory if mode == "session" else None,
            session_mode=mode == "session",
            file_encoding=file_encoding,
        )
        job_id = _id("j")
        run_mode: RunMode = "session" if mode == "session" else "batch"
        job = Job(
            job_id, run_mode, session_id if mode == "session" else None, log_path=self.jobs_dir / f"{job_id}.log", payload=payload
        )
        job.deadline = time.monotonic() + limit
        with self._lock:
            self._prune_jobs()
            self._jobs[job_id] = job
            self._persist()
        if mode == "session":
            session = self._session(session_id or "")
            with session.condition:
                if self._closing or session.closing or session.state not in {"ready", "busy"}:
                    self._finish(job, "failed", error="Session is not available.")
                    raise SupervisorError(f"Session {session_id} is {session.state}; open a new session instead.")
                if sum(self._jobs[j].status not in TERMINAL for j in session.queue) >= self.settings.max_jobs_per_session:
                    self._finish(job, "failed", error="Session queue was full.")
                    raise SupervisorError(f"Session {session_id} queue is full ({self.settings.max_jobs_per_session})")
                session.queue.append(job_id)
                session.state = "busy"
                session.condition.notify_all()
        else:
            threading.Thread(target=self._batch_entry, args=(job, directory), name=f"batch-{job_id}", daemon=True).start()
        job.done.wait(wait)
        view = job.view()
        output = self.read_output(job_id) if job.done.is_set() and wait > 0 else None
        return RunResult(job=view, output=output)

    def _build_payload(
        self, *, code: str | None, file: str | None, working_dir: Path | None, session_mode: bool, file_encoding: str
    ) -> dict[str, Any]:
        script = code or ""
        if file is not None:
            source = self._inside(file)
            if not source.is_file():
                raise SupervisorError(f"Do-file does not exist or is not a file: {source}")
            if source.suffix.lower() != ".do":
                raise SupervisorError("run_file expects a .do file")
            try:
                script = source.read_bytes().decode(file_encoding, errors="strict")
            except (UnicodeError, LookupError) as exc:
                raise SupervisorError(f"{source} cannot be decoded as {file_encoding!r}: {exc}") from exc
            script = script.lstrip("\ufeff")
            if "\x00" in script:
                raise SupervisorError("Do-file contains NUL bytes")
        if session_mode and working_dir is not None:
            # Each job is a do-file block, so cd only persists inside the session
            # via pwd. The session's cwd is fixed at open and validated above.
            quoted = str(working_dir).replace('"', '""')
            script = f'capture cd "{quoted}"\nif _rc error _rc\n' + script
        return {"code": script + "\n\n"}

    def _prune_jobs(self) -> None:
        overflow = len(self._jobs) - self.settings.max_jobs
        if overflow <= 0:
            return
        terminal = sorted((j for j in self._jobs.values() if j.done.is_set()), key=lambda j: j.finished_at or j.created_at)
        for job in terminal[:overflow]:
            if job.log_path is not None:
                try:
                    job.log_path.unlink(missing_ok=True)
                except OSError:
                    pass
            self._jobs.pop(job.job_id, None)

    # ---------- execution ----------

    def _execute(self, job: Job) -> bool:
        """Returns True when the assigned runtime must be discarded (or is already gone)."""
        worker = job.worker
        if worker is None:
            self._finish(job, "failed", error="No runtime was assigned to this job.")
            return False
        with self._lock:
            if job.done.is_set():
                return False
            if self._expire_if_due(job):
                return job.mode == "session"
            job.status = "running"
            job.started_at = _now()
            self._persist()
        # Cancellation before the first worker instruction is observed directly
        # by the runtime; it never starts user code or touches Stata's break state.
        payload = job.payload
        if payload is None:
            self._finish(job, "failed", error="Missing job payload.")
            return False
        started = False
        rc: Any = None
        fatal: Any = None
        was_cancelled = False
        forced = self._Slots(self)

        def discard(status: str, error: str, *, session_discarded: bool = False) -> bool:
            # Do not publish a terminal state that invites a retry or a PID check
            # while the old Stata process is still alive. Revoke the session first
            # under the lock, kill the process, then publish the job's final state.
            with self._lock:
                if job.mode == "session" and job.session_id and (session_discarded or status in {"timed_out", "worker_lost"}):
                    self._mark_lost_locked(job.session_id, error)
            worker.kill()
            self._finish(job, status, error=error, discard_session=False, already_locked=False)
            return True

        try:
            with self._lock:
                if self._expire_if_due(job):
                    # No user-code instruction was sent to this runtime yet.
                    return job.mode == "session"
                worker.send({"type": "run", "job_id": job.job_id, "log_path": str(job.log_path), **payload})
            while True:
                now = time.monotonic()
                if job.cancel_requested.is_set() and not forced.cancel_sent:
                    forced.cancel_sent = worker.request_cancel(job.job_id)
                    if forced.cancel_sent_at is None:
                        forced.cancel_sent_at = time.monotonic()
                if forced.cancel_sent_at is not None and now - forced.cancel_sent_at >= self.settings.cancel_grace:
                    if job.cancel_requested.is_set():
                        reason = (
                            "Cancellation grace expired; runtime was stopped and session state discarded."
                            if forced.cancel_sent
                            else "Runtime control channel was unavailable; cancellation grace expired and session state was discarded."
                        )
                        return discard("cancelled", reason, session_discarded=True)
                    return discard("worker_lost", "Runtime did not cooperate after its cancellation deadline.")
                if job.deadline is not None and now >= job.deadline:
                    return discard(
                        "timed_out", "Execution exceeded its deadline; runtime was stopped and session state discarded."
                    )
                cmd = worker.cmd
                if cmd is None:
                    return discard("worker_lost", "Runtime command channel disappeared before completion.")
                wait_for = 0.04
                if job.deadline is not None:
                    wait_for = min(wait_for, max(0.001, job.deadline - now))
                if forced.cancel_sent_at is not None:
                    wait_for = min(wait_for, max(0.001, self.settings.cancel_grace - (now - forced.cancel_sent_at)))
                try:
                    if not cmd.poll(wait_for):
                        if not worker.alive():
                            return discard("worker_lost", "Runtime process exited before reporting a terminal result.")
                        continue
                    message = cmd.recv()
                except (EOFError, OSError) as exc:
                    return discard("worker_lost", f"Runtime disconnected before reporting a terminal result: {exc}")
                if not isinstance(message, dict):
                    return discard("worker_lost", "Malformed runtime event.")
                event = message.get("event")
                if event == "started" and message.get("job_id") == job.job_id:
                    started = True
                    continue
                if event == "finished" and message.get("job_id") == job.job_id:
                    rc = message.get("rc")
                    fatal = message.get("fatal")
                    was_cancelled = bool(message.get("cancelled"))
                    break
                if event == "internal_error":
                    return discard("failed", str(message.get("error", "Runtime internal error.")), session_discarded=True)
                return discard("worker_lost", "Runtime sent an unexpected or out-of-order event.")
            if fatal is not None and rc is None:
                return discard("worker_lost", str(fatal) + " Session state was discarded.", session_discarded=True)
            if not isinstance(rc, int) or isinstance(rc, bool) or rc < 0:
                return discard(
                    "worker_lost", f"Invalid runtime return code {rc!r}; session state was discarded.", session_discarded=True
                )
            if fatal is not None:
                # A protocol mismatch means we cannot trust the result or the
                # session's return-code state, even if Stata itself ran something.
                return discard("failed", str(fatal), session_discarded=True)
            if was_cancelled and rc != 0:
                message = (
                    "Execution interrupted by Stata's break handler."
                    if started
                    else "Execution cancelled before Stata started it."
                )
                self._finish(job, "cancelled", rc=rc, error=message)
                return job.mode == "batch"
            if rc == 0:
                self._finish(job, "succeeded", rc=0)
                return False
            self._finish(job, "stata_error", rc=rc, error=f"Stata returned r({rc}).")
            return False
        except WorkerLost as exc:
            return discard("worker_lost", str(exc))
        except (OSError, ValueError) as exc:
            return discard("failed", f"Supervisor I/O error: {type(exc).__name__}: {exc}", session_discarded=True)
        except BaseException as exc:
            # Unknown runtime state: never claim success or reuse it.
            return discard("worker_lost", f"Supervisor failure: {type(exc).__name__}: {exc}")

    class _Slots:
        def __init__(self, supervisor: Supervisor) -> None:
            self.supervisor = supervisor
            self.cancel_sent = False
            self.cancel_sent_at: float | None = None

    def _batch_entry(self, job: Job, directory: Path) -> None:
        worker: WorkerProcess | None = None
        acquired = False
        try:
            while not acquired:
                if job.cancel_requested.is_set():
                    self._finish(job, "cancelled", error="Batch job was cancelled before execution.")
                    return
                if self._expire_if_due(job):
                    return
                timeout = 0.04 if job.deadline is None else max(0.0, min(0.04, job.deadline - time.monotonic()))
                acquired = self._slots.acquire(timeout=timeout)
            if job.cancel_requested.is_set():
                self._finish(job, "cancelled", error="Batch job was cancelled before execution.")
                return
            if self._expire_if_due(job):
                return
            runtime_log = self.logs_dir / f"runtime-{job.job_id}.log"
            worker = WorkerProcess(self.settings, directory, runtime_log)
            worker.start()
            with self._lock:
                if job.done.is_set() or self._closing:
                    self._finish(job, "cancelled", error="Batch job was cancelled before execution.")
                    return
                if self._expire_if_due(job):
                    return
                job.worker = worker
            # Keep sharing the batch worker while stopping it; the two phases are
            # protected by the same slot until the process is fully gone.
            self._execute(job)
        except (WorkerStartError, WorkerLost, OSError, ValueError) as exc:
            self._finish(
                job,
                "failed",
                error=f"Could not start batch runtime: {exc}{self._runtime_log_hint(self.logs_dir / f'runtime-{job.job_id}.log')}",
            )
        except BaseException as exc:
            self._finish(job, "worker_lost", error=f"Batch supervision failed: {type(exc).__name__}: {exc}")
        finally:
            if worker is not None:
                worker.kill()
            with self._lock:
                job.worker = None
                self._finish(job, "worker_lost", error="Batch supervision ended without a confirmed terminal result.")
            if acquired:
                self._slots.release()

    # ---------- observation and cancellation ----------

    def job_status(self, job_id: str) -> JobView:
        return self._job(job_id).view()

    def job_cancel(self, job_id: str) -> JobView:
        job = self._job(job_id)
        with self._lock:
            if not job.done.is_set():
                job.cancel_requested.set()
                if job.status == "queued":
                    self._finish(job, "cancelled", error="Cancelled before execution started.")
        job.done.wait(self.settings.cancel_grace + 1)
        return job.view()

    def read_output(self, job_id: str, offset: int = 0, max_bytes: int = 256 * 1024) -> OutputSlice:
        if offset < 0 or not 0 < max_bytes <= MAX_OUTPUT_BYTES:
            raise SupervisorError(f"offset must be >= 0 and max_bytes between 1 and {MAX_OUTPUT_BYTES}")
        job = self._job(job_id)
        path = job.log_path
        if path is None or not path.exists():
            snapshot = job.view()
            return OutputSlice(
                job_id=job_id,
                status=snapshot.status,
                text="",
                next_offset=offset,
                available=0,
                eof=snapshot.status in TERMINAL,
                return_code=snapshot.return_code,
                error=snapshot.error,
                log_path=snapshot.log_path,
            )
        with open(path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            available = handle.tell()
            if offset > available:
                raise SupervisorError(f"offset {offset} is beyond current log size {available}; restart from offset 0")
            handle.seek(offset)
            end = min(offset + max_bytes, available)
            raw = handle.read(end - offset)
        # max_bytes bounds the returned chunk loosely: a chunk always contains
        # only whole UTF-8 code points, even if they extend up to 3 bytes past
        # the boundary. This keeps tiny slices (1 or 2 bytes) from stalling on CJK.
        while end < available:
            try:
                raw.decode("utf-8")
                break
            except UnicodeDecodeError as exc:
                if exc.reason != "unexpected end of data" or exc.end != len(raw):
                    break
                with open(path, "rb") as handle:
                    handle.seek(end)
                    extra = handle.read(4)
                if not extra:
                    break
                raw += extra
                end += len(extra)
        consumed = len(raw)
        text = raw.decode("utf-8", errors="replace")
        snapshot = job.view()
        next_offset = offset + consumed
        return OutputSlice(
            job_id=job_id,
            status=snapshot.status,
            text=text,
            next_offset=next_offset,
            available=available,
            eof=snapshot.status in TERMINAL and next_offset >= available,
            truncated=available - next_offset > 0,
            return_code=snapshot.return_code,
            error=snapshot.error,
            log_path=snapshot.log_path,
        )

    def close(self) -> None:
        with self._lock:
            if self._closing:
                return
            self._closing = True
        with self._lifecycle_lock:
            for job in self._jobs.values():
                if job.mode == "batch" and not job.done.is_set():
                    job.cancel_requested.set()
            sessions = [s for s in self._sessions.values() if s.state in {"ready", "busy", "starting"}]
            for session in sessions:
                if session.state in {"ready", "busy"}:
                    self._session_close(session.session_id)
        deadline = time.monotonic() + self.settings.cancel_grace + self.settings.shutdown_timeout + 3
        while time.monotonic() < deadline:
            with self._lock:
                if all(j.done.is_set() for j in self._jobs.values()):
                    break
            time.sleep(0.04)
        with self._lock:
            # Any job still pending after the grace period has an unavailable
            # runtime; revoke its state and make that visible to the caller.
            for job in self._jobs.values():
                if not job.done.is_set():
                    if job.worker is not None:
                        job.worker.kill()
                    self._finish(
                        job,
                        "cancelled" if job.cancel_requested.is_set() else "worker_lost",
                        error="Supervisor shut down before the job reported a result.",
                    )
            for session in self._sessions.values():
                if session.state not in {"closed", "lost"}:
                    session.state = "closed"
                    session.error = session.error or "Supervisor shut down."
                    if session.worker is not None:
                        session.worker.kill()
                        session.worker = None
            self._persist()
