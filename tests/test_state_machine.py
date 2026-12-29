from __future__ import annotations

import json
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

import pytest

from stata_workbench_mcp import supervisor as supervisor_module
from stata_workbench_mcp.runtime import WorkerLost, WorkerStartError
from stata_workbench_mcp.settings import Settings
from stata_workbench_mcp.supervisor import Supervisor, SupervisorError

TERMINAL = {"succeeded", "stata_error", "cancelled", "timed_out", "worker_lost", "failed"}


def wait_until(predicate, *, timeout: float = 3.0, message: str = "condition"):
    deadline = time.monotonic() + timeout
    while True:
        value = predicate()
        if value:
            return value
        if time.monotonic() >= deadline:
            raise AssertionError(f"timed out waiting for {message}")
        time.sleep(0.002)


def only_run_for(worker: FakeWorker, job_id: str) -> dict[str, Any]:
    runs = [run for run in worker.runs if run["job_id"] == job_id]
    assert len(runs) == 1
    return runs[0]


class FakeCommandChannel:
    def __init__(self, worker: FakeWorker) -> None:
        self._worker = worker

    def poll(self, timeout: float | None = 0.0) -> bool:
        return self._worker._poll(timeout)

    def recv(self) -> Any:
        return self._worker._recv()

    def close(self) -> None:
        pass


class FakeWorker:
    """A protocol-level worker substitute; it never creates a process or pipe."""

    def __init__(self, runtime: FakeRuntime, settings: Settings, cwd: Path, log_file: Path, pid: int) -> None:
        self.runtime = runtime
        self.settings = settings
        self.cwd = Path(cwd)
        self.log_file = Path(log_file)
        self.pid = pid
        self.cmd = FakeCommandChannel(self)
        self.ctrl: Any = None
        self.proc: Any = self
        self.info: dict[str, Any] = {"pid": pid}
        self.cond = threading.Condition()
        self._pending: deque[Any] = deque()
        self._eof = False
        self._channel_error: BaseException | None = None
        self._alive = False
        self.last_run_job: str | None = None
        self.runs: list[dict[str, Any]] = []
        self._runs_by_job: dict[str, dict[str, Any]] = {}
        self.started_jobs: set[str] = set()
        self.active_jobs: set[str] = set()
        self.finished_jobs: list[str] = []
        self.max_active = 0
        self.cancel_calls = 0
        self.cancel_jobs: list[str | None] = []
        self.kill_calls = 0
        self.shutdown_calls = 0
        self.timeline: list[tuple[str, Any]] = []

    def default_info(self) -> dict[str, Any]:
        return {"pid": self.pid, "stata_version": "fake-18", "edition": "mp", "python": "3.11"}

    def start(self) -> dict[str, Any]:
        info = self.runtime.on_start(self) if self.runtime.on_start is not None else self.default_info()
        self.info = dict(info)
        with self.cond:
            self._alive = True
            self.timeline.append(("start", self.pid))
            self.cond.notify_all()
        return dict(self.info)

    def send(self, message: dict[str, Any]) -> None:
        hook = self.runtime.on_send
        if hook is not None:
            hook(self, message)
        kind = message.get("type")
        record = dict(message)
        with self.cond:
            if not self._alive:
                raise WorkerLost("fake runtime command channel is closed")
            if kind == "run":
                job_id = record["job_id"]
                self.runs.append(record)
                self._runs_by_job[job_id] = record
                self.last_run_job = job_id
                self.active_jobs.add(job_id)
                self.max_active = max(self.max_active, len(self.active_jobs))
                self.timeline.append(("run", job_id))
                self.cond.notify_all()
            elif kind != "shutdown":
                self.timeline.append(("unknown", kind))
        if kind == "run":
            self.runtime.on_run(self, record)
        elif kind != "shutdown":
            self.emit_raw({"event": "internal_error", "error": f"unknown worker message: {kind}"})

    def request_cancel(self, job_id: str | None = None) -> bool:
        with self.cond:
            self.cancel_calls += 1
            if job_id is None:
                job_id = self.last_run_job
            self.cancel_jobs.append(job_id)
            self.timeline.append(("cancel_request", job_id))
            self.cond.notify_all()
        return bool(self.runtime.on_cancel(self, job_id, self.cancel_calls))

    def alive(self) -> bool:
        return self._alive

    def shutdown(self) -> None:
        with self.cond:
            self.shutdown_calls += 1
            self.timeline.append(("shutdown", None))
            self._alive = False
            self.cond.notify_all()

    def kill(self) -> None:
        with self.cond:
            self.kill_calls += 1
            self.timeline.append(("kill", None))
            self._alive = False
            self.cond.notify_all()

    def _poll(self, timeout: float | None) -> bool:
        deadline = None if timeout is None else time.monotonic() + max(0.0, timeout)
        with self.cond:
            while not self._pending and not self._eof:
                if deadline is None:
                    self.cond.wait()
                    continue
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self.cond.wait(remaining)
            return True

    def _recv(self) -> Any:
        with self.cond:
            while not self._pending and not self._eof:
                self.cond.wait()
            if self._pending:
                message = self._pending.popleft()
                event = message.get("event") if isinstance(message, dict) else "non-dict"
                self.timeline.append(("deliver", event))
                return message
            if self._channel_error is not None:
                raise self._channel_error
            raise EOFError("fake runtime command channel closed")

    def emit_raw(self, message: Any) -> None:
        with self.cond:
            self._pending.append(message)
            event = message.get("event") if isinstance(message, dict) else "non-dict"
            self.timeline.append(("emit", event))
            self.cond.notify_all()

    def emit_started(self, job_id: str | None = None) -> None:
        jid = self.last_run_job if job_id is None else job_id
        assert jid is not None
        with self.cond:
            self.started_jobs.add(jid)
        self.emit_raw({"event": "started", "job_id": jid, "pid": self.pid})

    def emit_finished(
        self,
        rc: int | None = 0,
        *,
        job_id: str | None = None,
        cancelled: bool = False,
        fatal: str | None = None,
        output: str | None = None,
    ) -> None:
        jid = self.last_run_job if job_id is None else job_id
        assert jid is not None
        if output is not None:
            record = self._runs_by_job[jid]
            with open(record["log_path"], "w", encoding="utf-8", newline="\n") as handle:
                handle.write(output)
        self.emit_raw({"event": "finished", "job_id": jid, "rc": rc, "fatal": fatal, "cancelled": cancelled})
        with self.cond:
            self.active_jobs.discard(jid)
            self.finished_jobs.append(jid)

    def exit_process(self) -> None:
        with self.cond:
            self._alive = False
            self.timeline.append(("exit", None))
            self.cond.notify_all()

    def disconnect(self, error: BaseException | None = None) -> None:
        with self.cond:
            self._eof = True
            self._channel_error = error
            self._alive = False
            self.timeline.append(("disconnect", type(error).__name__ if error else "EOFError"))
            self.cond.notify_all()


def _emit_started_only(worker: FakeWorker, message: dict[str, Any]) -> None:
    worker.emit_started(message["job_id"])


def _acknowledge_only(worker: FakeWorker, job_id: str | None, call_number: int) -> bool:
    return True


class FakeRuntime:
    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.instances: list[FakeWorker] = []
        self.on_run = _emit_started_only
        self.on_cancel = _acknowledge_only
        self.on_start = None
        self.on_send = None
        self._next_pid = 7100
        monkeypatch.setattr(supervisor_module, "WorkerProcess", self)

    def __call__(self, settings: Settings, cwd: Path, log_file: Path) -> FakeWorker:
        worker = FakeWorker(self, settings, cwd, log_file, self._next_pid)
        self._next_pid += 1
        self.instances.append(worker)
        return worker


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeRuntime:
    return FakeRuntime(monkeypatch)


@pytest.fixture
def workdir(tmp_path: Path) -> Path:
    directory = tmp_path / "work"
    directory.mkdir()
    return directory


@pytest.fixture
def settings_factory(tmp_path: Path, workdir: Path):
    def factory(**overrides: Any) -> Settings:
        values: dict[str, Any] = {
            "data_dir": tmp_path / "data",
            "allowed_roots": [workdir],
            "cancel_grace": 0.12,
            "shutdown_timeout": 0.4,
            "default_timeout": 5.0,
        }
        values.update(overrides)
        return Settings(**values)

    return factory


@pytest.fixture
def make_supervisor():
    created: list[Supervisor] = []

    def factory(settings: Settings) -> Supervisor:
        supervisor = Supervisor(settings)
        created.append(supervisor)
        return supervisor

    yield factory
    for supervisor in created:
        for job in list(supervisor._jobs.values()):
            if not job.done.is_set():
                supervisor._finish(job, "failed", error="test teardown")
        supervisor.close()


def open_session(supervisor: Supervisor) -> tuple[str, FakeWorker]:
    session = supervisor.open_session()
    assert session.state == "ready"
    return session.session_id, supervisor._sessions[session.session_id].worker  # type: ignore[return-value]


def start_job(supervisor: Supervisor, **kwargs: Any):
    kwargs.setdefault("wait", 0)
    return supervisor.submit(**kwargs).job


def read_persisted(settings: Settings) -> dict[str, Any]:
    return json.loads((settings.data_dir / "state.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("outcome", ["success", "error", "cancel"])
def test_terminal_outcomes_are_exclusive(
    fake: FakeRuntime, settings_factory, make_supervisor, workdir: Path, outcome: str
) -> None:
    def run_outcome(worker: FakeWorker, message: dict[str, Any]) -> None:
        worker.emit_started(message["job_id"])
        if outcome == "success":
            worker.emit_finished(0, job_id=message["job_id"])
        elif outcome == "error":
            worker.emit_finished(7, job_id=message["job_id"])

    def cancel_outcome(worker: FakeWorker, job_id: str | None, call_number: int) -> bool:
        worker.emit_finished(1, job_id=job_id, cancelled=True)
        return True

    fake.on_run = run_outcome
    fake.on_cancel = cancel_outcome
    settings = settings_factory()
    supervisor = make_supervisor(settings)
    session_id, worker = open_session(supervisor)
    if outcome == "success":
        expected_status, expected_rc, error_fragment = "succeeded", 0, None
        competing = [("stata_error", 7), ("cancelled", 1), ("timed_out", None)]
    elif outcome == "error":
        expected_status, expected_rc, error_fragment = "stata_error", 7, "r(7)"
        competing = [("succeeded", 0), ("cancelled", 1), ("failed", None)]
    else:
        expected_status, expected_rc, error_fragment = "cancelled", 1, "break handler"
        competing = [("succeeded", 0), ("stata_error", 7), ("failed", None)]
    if outcome == "cancel":
        job = start_job(supervisor, mode="session", session_id=session_id, code="display 1")
        wait_until(lambda: job.job_id in worker.started_jobs, message="cancellable job to start")
        job = supervisor.job_cancel(job.job_id)
    else:
        job = supervisor.submit(mode="session", session_id=session_id, code="display 1", wait=5).job

    assert job.status == expected_status
    assert job.return_code == expected_rc
    if error_fragment is not None:
        assert job.error is not None and error_fragment in job.error
    else:
        assert job.error is None
    first_finish = supervisor._jobs[job.job_id].finished_at
    error_before = job.error

    for other_status, other_rc in competing:
        assert supervisor._finish(supervisor._jobs[job.job_id], other_status, rc=other_rc, error="competing outcome") is False

    final = supervisor.job_status(job.job_id)
    assert final.status == expected_status
    assert final.return_code == expected_rc
    assert final.error == error_before
    assert supervisor._jobs[job.job_id].finished_at == first_finish
    assert supervisor.job_cancel(job.job_id).status == expected_status
    assert supervisor.job_status(job.job_id).status == expected_status
    assert supervisor.session_info(session_id).state == "ready"
    assert [entry["status"] for entry in read_persisted(settings)["jobs"] if entry["job_id"] == job.job_id] == [expected_status]
    assert read_persisted(settings)["jobs"][0]["return_code"] == expected_rc
    assert worker.active_jobs == set()


@pytest.mark.parametrize("outcome, rc", [("extends", 0), ("times out", 1)])
@pytest.mark.parametrize("acknowledged", [True, False])
def test_natural_result_is_not_overwritten_by_concurrent_cancel(
    fake: FakeRuntime, settings_factory, make_supervisor, outcome: str, rc: int, acknowledged: bool
) -> None:
    def complete_during_cancel(worker: FakeWorker, job_id: str | None, call_number: int) -> bool:
        assert worker.alive()
        worker.emit_finished(0 if outcome == "extends" else rc, job_id=job_id, cancelled=False)
        return acknowledged

    fake.on_cancel = complete_during_cancel
    settings = settings_factory()
    supervisor = make_supervisor(settings)
    session_id, worker = open_session(supervisor)
    job = start_job(supervisor, mode="session", session_id=session_id, code="display natural")
    wait_until(lambda: job.job_id in worker.started_jobs, message="job to start")
    assert supervisor.job_status(job.job_id).status == "running"

    final = supervisor.job_cancel(job.job_id)

    expected = "succeeded" if outcome == "extends" else "stata_error"
    assert final.status == expected
    assert final.return_code == (0 if outcome == "extends" else rc)
    assert worker.cancel_calls >= 1
    assert worker.finished_jobs == [job.job_id]
    assert supervisor.job_cancel(job.job_id).status == expected
    # The terminal job event can be published just before the session loop
    # finishes its post-job bookkeeping; wait for that observable ready state.
    wait_until(lambda: supervisor.session_info(session_id).state == "ready", message="session ready after natural result")
    assert worker.alive()
    assert worker.kill_calls == 0
    assert read_persisted(settings)["jobs"][0]["status"] == expected


def test_cancel_queued_job_never_executes(fake: FakeRuntime, settings_factory, make_supervisor) -> None:
    settings = settings_factory()
    supervisor = make_supervisor(settings)
    session_id, worker = open_session(supervisor)
    first = start_job(supervisor, mode="session", session_id=session_id, code="display first")
    wait_until(lambda: first.job_id in worker.started_jobs, message="first job to start")

    queued = start_job(supervisor, mode="session", session_id=session_id, code="display queued-never-run")
    assert queued.status == "queued"
    assert queued.job_id != first.job_id
    cancelled = supervisor.job_cancel(queued.job_id)

    assert cancelled.status == "cancelled"
    assert cancelled.return_code is None
    assert cancelled.error is not None and "before execution" in cancelled.error
    assert [run["job_id"] for run in worker.runs] == [first.job_id]

    worker.emit_finished(0, job_id=first.job_id)
    wait_until(lambda: supervisor.job_status(first.job_id).status == "succeeded", message="first job to finish")
    wait_until(lambda: supervisor.session_info(session_id).state == "ready", message="session to become ready")
    assert [run["job_id"] for run in worker.runs] == [first.job_id]
    assert all("queued-never-run" not in run["code"] for run in worker.runs)
    assert supervisor.job_status(queued.job_id).status == "cancelled"
    assert worker.cancel_jobs == []
    assert worker.max_active == 1


def test_cancel_requested_before_run_is_delivered_still_settles_cancelled(
    fake: FakeRuntime, settings_factory, make_supervisor
) -> None:
    send_entered = threading.Event()
    allow_send = threading.Event()

    def block_send(worker: FakeWorker, message: dict[str, Any]) -> None:
        if message.get("type") == "run":
            # Model a worker that begins executing as soon as it has read the
            # instruction. FakeWorker.send holds its condition lock across this
            # callback, so model the already-dispatched job explicitly; this
            # keeps the test's control request independent of fake-side locking.
            worker.active_jobs.add(message["job_id"])
            send_entered.set()
            assert allow_send.wait(3)

    fake.on_send = block_send
    fake.on_run = lambda worker, message: None

    def cancel_before_started(worker: FakeWorker, job_id: str | None, call_number: int) -> bool:
        # The worker control loop dequeues this cancel before emitting `started`;
        # this is the real quick-stop protocol, not a synthetic error event.
        worker.emit_finished(1, job_id=job_id, cancelled=True)
        return True

    fake.on_cancel = cancel_before_started
    supervisor = make_supervisor(settings_factory())
    session_id, worker = open_session(supervisor)
    job = start_job(supervisor, mode="session", session_id=session_id, code="display racing")
    assert send_entered.wait(3)
    internal = supervisor._jobs[job.job_id]
    assert internal.status == "running"
    assert worker.runs == []
    assert worker.started_jobs == set()

    cancel_result: dict[str, Any] = {}
    cancel_entered = threading.Event()

    def request_cancel() -> None:
        cancel_entered.set()
        cancel_result["view"] = supervisor.job_cancel(job.job_id)

    cancel_thread = threading.Thread(target=request_cancel, daemon=True)
    cancel_thread.start()
    try:
        # job_cancel legitimately waits for the supervisor lock held across
        # send(run). Let the request reach that point, then release the send.
        assert cancel_entered.wait(1.0)
        time.sleep(0.1)
        assert worker.cancel_calls == 0
    finally:
        allow_send.set()
    cancel_thread.join(3)
    assert not cancel_thread.is_alive()
    assert cancel_result["view"].status == "cancelled"
    assert cancel_result["view"].return_code == 1
    assert cancel_result["view"].error is not None and "before Stata started" in cancel_result["view"].error
    assert [run["job_id"] for run in worker.runs] == [job.job_id]
    kinds = [kind for kind, _ in worker.timeline if kind in {"run", "cancel_request", "emit"}]
    assert kinds[:3] == ["run", "cancel_request", "emit"]
    assert worker.started_jobs == set()
    emitted = [value for kind, value in worker.timeline if kind == "emit"]
    assert emitted == ["finished"]
    assert worker.cancel_calls == 1
    assert worker.alive()
    wait_until(lambda: supervisor.session_info(session_id).state == "ready", message="session ready after quick-stop")
    assert supervisor.job_status(job.job_id).status == "cancelled"


def test_forced_cancel_grace_expiry_loses_session_and_blocks_old_id(fake: FakeRuntime, settings_factory, make_supervisor) -> None:
    settings = settings_factory(max_sessions=1, cancel_grace=0.08)
    supervisor = make_supervisor(settings)
    session_id, worker = open_session(supervisor)
    job = start_job(supervisor, mode="session", session_id=session_id, code="display uncooperative")
    wait_until(lambda: job.job_id in worker.started_jobs, message="job start")

    final = supervisor.job_cancel(job.job_id)

    assert final.status == "cancelled"
    assert final.return_code is None
    assert final.error is not None and final.error.strip()
    assert worker.cancel_calls == 1
    assert worker.kill_calls >= 1
    assert not worker.alive()
    info = supervisor.session_info(session_id)
    assert info.state == "lost"
    assert info.error is not None and info.error.strip()
    assert supervisor.job_status(job.job_id).status == "cancelled"
    assert read_persisted(settings)["jobs"][0]["status"] == "cancelled"
    assert read_persisted(settings)["jobs"][0]["return_code"] is None
    assert supervisor.read_output(job.job_id).eof is True

    with pytest.raises(SupervisorError, match="lost"):
        supervisor.submit(mode="session", session_id=session_id, code="display stale", wait=0)
    assert supervisor.session_info(session_id).state == "lost"
    assert supervisor.job_status(job.job_id).status == "cancelled"
    assert len(worker.runs) == 1

    def finish_normally(worker: FakeWorker, message: dict[str, Any]) -> None:
        worker.emit_started(message["job_id"])
        worker.emit_finished(0, job_id=message["job_id"], output="fresh-session-ok\n")

    fake.on_run = finish_normally
    fresh = supervisor.open_session()
    assert fresh.session_id != session_id
    assert fresh.state == "ready"
    fresh_worker = fake.instances[-1]
    assert fresh_worker is not worker and fresh_worker.alive()
    result = supervisor.submit(mode="session", session_id=fresh.session_id, code="display fresh", wait=5)
    assert result.job.status == "succeeded"
    assert result.job.return_code == 0
    assert result.output is not None and result.output.text == "fresh-session-ok\n"
    assert supervisor.session_info(session_id).state == "lost"
    assert [run["job_id"] for run in worker.runs] == [job.job_id]


def test_timeout_loses_session_and_fresh_session_is_usable(fake: FakeRuntime, settings_factory, make_supervisor) -> None:
    settings = settings_factory(max_sessions=1, cancel_grace=0.08, default_timeout=1.0)
    supervisor = make_supervisor(settings)
    session_id, worker = open_session(supervisor)
    job = start_job(supervisor, mode="session", session_id=session_id, code="display slow", timeout=0.12)
    internal = supervisor._jobs[job.job_id]
    assert internal.done.wait(3)
    final = supervisor.job_status(job.job_id)

    assert final.status == "timed_out"
    assert final.return_code is None
    assert final.error is not None and "deadline" in final.error.lower()
    assert worker.kill_calls >= 1
    assert not worker.alive()
    info = supervisor.session_info(session_id)
    assert info.state == "lost"
    assert info.error is not None
    assert read_persisted(settings)["jobs"][0]["status"] == "timed_out"
    assert supervisor.read_output(job.job_id).eof is True
    with pytest.raises(SupervisorError, match="lost"):
        supervisor.submit(mode="session", session_id=session_id, code="display stale", wait=0)
    assert len(worker.runs) == 1

    def finish_normally(worker: FakeWorker, message: dict[str, Any]) -> None:
        worker.emit_started(message["job_id"])
        worker.emit_finished(0, job_id=message["job_id"], output="after-timeout-ok\n")

    fake.on_run = finish_normally
    fresh = supervisor.open_session()
    assert fresh.session_id != session_id and fresh.state == "ready"
    result = supervisor.submit(mode="session", session_id=fresh.session_id, code="display fresh", wait=5)
    assert result.job.status == "succeeded"
    assert result.job.return_code == 0
    assert result.output is not None and result.output.text == "after-timeout-ok\n"
    assert supervisor.job_status(job.job_id).status == "timed_out"
    assert supervisor.session_info(session_id).state == "lost"


def test_timeout_gives_queued_jobs_a_terminal_state(fake: FakeRuntime, settings_factory, make_supervisor) -> None:
    settings = settings_factory(max_sessions=1, cancel_grace=0.08, default_timeout=0.25)
    supervisor = make_supervisor(settings)
    session_id, worker = open_session(supervisor)
    first = start_job(supervisor, mode="session", session_id=session_id, code="display head", timeout=0.12)
    wait_until(lambda: first.job_id in worker.started_jobs, message="head job to start")
    queued = start_job(supervisor, mode="session", session_id=session_id, code="display waiting", timeout=5)
    assert queued.status == "queued"
    assert supervisor._jobs[first.job_id].done.wait(3)
    assert supervisor.job_status(first.job_id).status == "timed_out"
    assert supervisor.session_info(session_id).state == "lost"

    wait_until(lambda: supervisor.job_status(queued.job_id).status in TERMINAL, timeout=0.6, message="queued job terminal")
    final = supervisor.job_status(queued.job_id)
    assert final.status != "succeeded"
    assert final.status in TERMINAL
    assert final.error is not None
    assert read_persisted(settings)["jobs"][1]["status"] in TERMINAL
    assert [run["job_id"] for run in worker.runs] == [first.job_id]


def test_expired_queued_session_job_never_dispatches(fake: FakeRuntime, settings_factory, make_supervisor) -> None:
    # A short job waiting behind a long one exhausts its own deadline while queued.
    # When the worker frees up, it must settle as timed_out without running any code.
    settings = settings_factory(max_sessions=1, max_workers=1, default_timeout=3.0)
    supervisor = make_supervisor(settings)
    session_id, worker = open_session(supervisor)
    # Hold the single global execution slot with a batch job on its own runtime.
    # The session worker is ready, but the short session job waits for the slot
    # and exceeds its own deadline before that slot becomes available.
    blocker = start_job(supervisor, mode="batch", code="display occupy-slot", timeout=3.0)
    wait_until(lambda: len(fake.instances) == 2 and blocker.job_id in fake.instances[1].started_jobs, message="blocking batch")
    short = start_job(supervisor, mode="session", session_id=session_id, code="display expired", timeout=0.09)
    assert short.status == "queued"
    behind = start_job(supervisor, mode="session", session_id=session_id, code="display behind-expired", timeout=3.0)
    assert behind.status == "queued"
    assert supervisor._jobs[short.job_id].done.wait(0.8)
    expired = supervisor.job_status(short.job_id)
    assert expired.status == "timed_out"
    assert expired.return_code is None
    assert expired.error is not None and "not dispatched" in expired.error
    wait_until(
        lambda: supervisor.session_info(session_id).state == "lost" and not worker.alive(), message="expired session discarded"
    )
    assert worker.runs == [] and worker.kill_calls >= 1
    assert supervisor._sessions[session_id].queue == []
    queued_final = supervisor.job_status(behind.job_id)
    assert queued_final.status == "failed" and queued_final.return_code is None
    assert queued_final.error is not None and "Session was lost before this job started" in queued_final.error
    with pytest.raises(SupervisorError, match="lost"):
        supervisor.submit(mode="session", session_id=session_id, code="display stale", wait=0)
    persisted = {job["job_id"]: job["status"] for job in read_persisted(settings)["jobs"]}
    assert persisted.get(blocker.job_id) in {"running", "succeeded"}
    assert persisted.get(short.job_id) == "timed_out" and persisted.get(behind.job_id) == "failed"
    assert supervisor.read_output(short.job_id).text == ""
    assert supervisor.read_output(short.job_id).eof
    assert supervisor.read_output(behind.job_id).text == ""
    assert supervisor.read_output(behind.job_id).eof

    fake.instances[1].emit_finished(0, job_id=blocker.job_id, output="SLOT_RELEASED\n")
    assert supervisor._jobs[blocker.job_id].done.wait(3)
    assert supervisor.job_status(blocker.job_id).status == "succeeded"
    assert not worker.alive() and worker.runs == []

    fresh = supervisor.open_session()
    assert fresh.session_id != session_id and fresh.state == "ready"
    fresh_worker = fake.instances[-1]
    assert fresh_worker is not worker and fresh_worker.alive()
    follow = start_job(supervisor, mode="session", session_id=fresh.session_id, code="display follow", timeout=2.0)
    wait_until(lambda: follow.job_id in fresh_worker.started_jobs, message="fresh session uses the released slot")
    fresh_worker.emit_finished(0, job_id=follow.job_id)
    assert supervisor._jobs[follow.job_id].done.wait(3)
    assert supervisor.job_status(follow.job_id).status == "succeeded"
    assert [run["job_id"] for run in fresh_worker.runs] == [follow.job_id]
    assert "display expired" not in (supervisor.read_output(blocker.job_id).text + supervisor.read_output(follow.job_id).text)

    def finish_batch(worker: FakeWorker, message: dict[str, Any]) -> None:
        worker.emit_started(message["job_id"])
        worker.emit_finished(0, job_id=message["job_id"])

    fake.on_run = finish_batch
    batch = start_job(supervisor, mode="batch", code="display other worker", timeout=2.0)
    assert supervisor._jobs[batch.job_id].done.wait(3)
    assert supervisor.job_status(batch.job_id).status == "succeeded"
    assert supervisor.session_info(fresh.session_id).state == "ready" and fresh_worker.alive()


def test_expired_queued_batch_job_never_starts_runtime(fake: FakeRuntime, settings_factory, make_supervisor) -> None:
    settings = settings_factory(max_workers=1, default_timeout=3.0)
    supervisor = make_supervisor(settings)
    first = start_job(supervisor, mode="batch", code="display head-batch", timeout=2.0)
    wait_until(lambda: len(fake.instances) == 1 and first.job_id in fake.instances[0].started_jobs, message="batch blocking job")
    before = len(fake.instances)
    short = start_job(supervisor, mode="batch", code="display expired-batch", timeout=0.09)
    assert short.status == "queued"
    assert supervisor._jobs[short.job_id].done.wait(0.8)
    expired = supervisor.job_status(short.job_id)
    assert expired.status == "timed_out" and expired.return_code is None
    assert expired.error is not None and "not dispatched" in expired.error
    assert len(fake.instances) == before
    assert [run["job_id"] for run in fake.instances[0].runs] == [first.job_id]
    fake.instances[0].emit_finished(0, job_id=first.job_id)
    assert supervisor._jobs[first.job_id].done.wait(3)
    assert len(fake.instances) == before
    assert read_persisted(settings)["jobs"][1]["status"] == "timed_out"


def test_unacknowledged_cancel_is_bounded_and_discards_runtime(fake: FakeRuntime, settings_factory, make_supervisor) -> None:
    fake.on_cancel = lambda worker, job_id, call_number: False
    settings = settings_factory(cancel_grace=0.06, default_timeout=0.5)
    supervisor = make_supervisor(settings)
    session_id, worker = open_session(supervisor)
    job = start_job(supervisor, mode="session", session_id=session_id, code="display no control channel")
    wait_until(lambda: job.job_id in worker.started_jobs, message="job to start")
    started = time.monotonic()
    final = supervisor.job_cancel(job.job_id)
    elapsed = time.monotonic() - started

    assert final.status == "cancelled", f"cancel acknowledgement failure was not handled promptly (elapsed={elapsed:.3f}s)"
    assert final.return_code is None
    assert final.error is not None and final.error.strip()
    assert supervisor.session_info(session_id).state == "lost"
    assert worker.kill_calls >= 1 and not worker.alive()
    assert worker.cancel_calls >= 1
    assert worker.cancel_jobs == [job.job_id] * worker.cancel_calls
    assert elapsed < max(settings.cancel_grace + 0.6, 0.4)
    assert len(worker.runs) == 1
    with pytest.raises(SupervisorError):
        supervisor.submit(mode="session", session_id=session_id, code="display stale", wait=0)


@pytest.mark.parametrize("fault", ["exit", "eof", "oserror"])
def test_runtime_exit_or_disconnect_mid_job_is_worker_lost_without_success(
    fake: FakeRuntime, settings_factory, make_supervisor, fault: str
) -> None:
    def break_channel(worker: FakeWorker, message: dict[str, Any]) -> None:
        worker.emit_started(message["job_id"])
        if fault == "exit":
            worker.exit_process()
        elif fault == "eof":
            worker.disconnect()
        else:
            worker.disconnect(OSError("simulated broken pipe"))

    fake.on_run = break_channel
    settings = settings_factory()
    supervisor = make_supervisor(settings)
    session_id, worker = open_session(supervisor)
    job = supervisor.submit(mode="session", session_id=session_id, code="display interrupted", wait=5).job

    assert job.status == "worker_lost"
    assert job.return_code is None
    assert job.error is not None and job.error.strip()
    assert job.status != "succeeded"
    assert worker.finished_jobs == []
    assert worker.kill_calls >= 1
    assert not worker.alive()
    info = supervisor.session_info(session_id)
    assert info.state == "lost"
    assert info.error is not None
    assert read_persisted(settings)["jobs"][0]["status"] == "worker_lost"
    assert read_persisted(settings)["jobs"][0]["return_code"] is None
    output = supervisor.read_output(job.job_id)
    assert output.status == "worker_lost"
    assert output.eof is True
    assert output.text == ""
    with pytest.raises(SupervisorError, match="lost"):
        supervisor.submit(mode="session", session_id=session_id, code="display stale", wait=0)
    assert len(worker.runs) == 1


@pytest.mark.parametrize(
    "fault", ["internal_error", "fatal_without_rc", "invalid_rc", "malformed", "unexpected_event", "wrong_job_id"]
)
def test_worker_protocol_faults_never_turn_into_success(fake: FakeRuntime, settings_factory, make_supervisor, fault: str) -> None:
    def faulty(worker: FakeWorker, message: dict[str, Any]) -> None:
        jid = message["job_id"]
        worker.emit_started(jid)
        if fault == "internal_error":
            worker.emit_raw({"event": "internal_error", "error": "simulated capture failure"})
        elif fault == "fatal_without_rc":
            worker.emit_finished(None, job_id=jid, fatal="simulated fatal runtime failure")
        elif fault == "invalid_rc":
            worker.emit_finished(-3, job_id=jid)
        elif fault == "malformed":
            worker.emit_raw("not-an-event")
        elif fault == "unexpected_event":
            worker.emit_raw({"event": "progress", "job_id": jid})
        else:
            worker.emit_finished(0, job_id=jid + "-other", output="WRONG JOB SUCCESS\n")

    fake.on_run = faulty
    settings = settings_factory()
    supervisor = make_supervisor(settings)
    session_id, worker = open_session(supervisor)
    job = supervisor.submit(mode="session", session_id=session_id, code="display protocol fault", wait=5).job

    expected_status = "failed" if fault == "internal_error" else "worker_lost"
    assert job.status == expected_status
    assert job.return_code is None
    assert job.error is not None and job.error.strip()
    assert job.status != "succeeded"
    assert supervisor.session_info(session_id).state == "lost"
    assert worker.kill_calls >= 1 and not worker.alive()
    persisted = read_persisted(settings)["jobs"][0]
    assert persisted["status"] == expected_status
    assert persisted["return_code"] is None
    if fault == "internal_error":
        assert "simulated capture failure" in job.error
    output = supervisor.read_output(job.job_id)
    assert "WRONG JOB SUCCESS" not in output.text
    assert output.status == expected_status


def test_fatal_finish_with_return_code_is_failed_not_success_or_timeout(
    fake: FakeRuntime, settings_factory, make_supervisor
) -> None:
    def fatal_finish(worker: FakeWorker, message: dict[str, Any]) -> None:
        worker.emit_started(message["job_id"])
        worker.emit_finished(0, job_id=message["job_id"], fatal="output capture failed after execution")

    fake.on_run = fatal_finish
    settings = settings_factory()
    supervisor = make_supervisor(settings)
    session_id, worker = open_session(supervisor)
    job = supervisor.submit(mode="session", session_id=session_id, code="display fatal", wait=5).job

    assert job.status == "failed"
    assert job.error is not None and "output capture failed after execution" in job.error
    assert job.status not in {"succeeded", "timed_out", "cancelled"}
    # A fatal capture failure accompanied by a return code must remain a
    # failure and must discard the runtime state: the code is not a result
    # that users may trust as a successful terminal state.
    assert supervisor.job_cancel(job.job_id).status == "failed"
    persisted = read_persisted(settings)["jobs"][0]
    assert persisted["status"] == "failed"
    assert persisted["return_code"] in {None, 0}
    info = supervisor.session_info(session_id)
    assert info.state == "lost"
    assert worker.kill_calls >= 1 and not worker.alive()
    with pytest.raises(SupervisorError):
        supervisor.submit(mode="session", session_id=session_id, code="display stale", wait=0)


def test_same_session_jobs_are_serial_and_keep_own_results_and_outputs(
    fake: FakeRuntime, settings_factory, make_supervisor
) -> None:
    block_release = threading.Event()

    def on_run(worker: FakeWorker, message: dict[str, Any]) -> None:
        jid = message["job_id"]
        code = message["code"].strip()

        def respond() -> None:
            # Model an in-process PyStata worker: execution runs off the command
            # reader thread and reports its result asynchronously. Blocking the
            # caller's send() would hold up FakeWorker's own public lock and
            # prevent the test from submitting or cancelling other work.
            worker.emit_started(jid)
            if code == "display A":
                assert block_release.wait(3)
                worker.emit_finished(0, job_id=jid, output="OUTPUT_ONLY_A\n")
            elif code == "display OK_B":
                worker.emit_finished(0, job_id=jid, output="OUTPUT_ONLY_B\n")
            elif code == "display BAD_C":
                worker.emit_finished(6, job_id=jid, output="OUTPUT_ONLY_C\n")
            else:
                worker.emit_raw({"event": "internal_error", "error": f"unexpected code: {code!r}"})

        threading.Thread(target=respond, name="fake-stata-exec", daemon=True).start()

    fake.on_run = on_run
    settings = settings_factory(max_workers=1)
    supervisor = make_supervisor(settings)
    session_id, worker = open_session(supervisor)
    first = start_job(supervisor, mode="session", session_id=session_id, code="display A")
    wait_until(lambda: first.job_id in worker.started_jobs, message="job A to start")

    threads: list[threading.Thread] = []
    results: dict[str, Any] = {}
    errors: list[BaseException] = []
    submitted: dict[str, str] = {}

    def call_submit(tag: str, code: str) -> None:
        try:
            results[tag] = supervisor.submit(mode="session", session_id=session_id, code=code, wait=5)
        except BaseException as exc:
            errors.append(exc)

    for tag, code in (("second", "display OK_B"), ("third", "display BAD_C")):
        thread = threading.Thread(target=call_submit, args=(tag, code), daemon=True)
        threads.append(thread)
        thread.start()
        submitted[tag] = code
    try:
        wait_until(
            lambda: len(supervisor._sessions[session_id].queue) == 2,
            message="both later submissions to queue behind A",
        )
        queued_views = [job for job in supervisor._jobs.values() if job.job_id != first.job_id]
        assert len(queued_views) == 2
        assert {job.status for job in queued_views} == {"queued"}
        assert [run["job_id"] for run in worker.runs] == [first.job_id]
        assert worker.max_active == 1
        assert len(worker.runs) == 1
    finally:
        block_release.set()
    for thread in threads:
        thread.join(5)
        assert not thread.is_alive()
    assert not errors

    assert worker.max_active == 1
    assert len(fake.instances) == 1
    assert len(worker.runs) == 3
    run_ids = [run["job_id"] for run in worker.runs]
    assert run_ids[0] == first.job_id
    assert len(set(run_ids)) == 3
    assert set(results) == {"second", "third"}
    job_ids: dict[str, str] = {"first": first.job_id}
    for tag in ("second", "third"):
        returned = results[tag].job
        job_ids[tag] = returned.job_id
        assert returned.session_id == session_id
        assert returned.job_id not in {first.job_id, job_ids.get("first")}
    assert len(set(job_ids.values())) == 3
    assert set(run_ids) == set(job_ids.values())
    for tag in ("second", "third"):
        assert submitted[tag] == worker.runs[run_ids.index(job_ids[tag])]["code"].strip()

    expected = {
        "first": ("succeeded", 0, "OUTPUT_ONLY_A\n"),
        "second": ("succeeded", 0, "OUTPUT_ONLY_B\n"),
        "third": ("stata_error", 6, "OUTPUT_ONLY_C\n"),
    }
    for tag, (status, rc, text) in expected.items():
        view = supervisor.job_status(job_ids[tag])
        assert view.job_id == job_ids[tag]
        assert view.status == status
        assert view.return_code == rc
        output = supervisor.read_output(job_ids[tag])
        assert output.job_id == job_ids[tag]
        assert output.status == status
        assert output.return_code == rc
        assert output.eof is True
        assert output.text == text
        assert output.log_path == view.log_path
        for other_tag, (_, _, other_text) in expected.items():
            if other_tag != tag:
                assert other_text not in output.text
    assert len({supervisor.job_status(jid).log_path for jid in job_ids.values()}) == 3
    wait_until(lambda: supervisor.session_info(session_id).state == "ready", message="session to idle")
    assert supervisor.job_cancel(first.job_id).status == "succeeded"
    assert worker.alive() and worker.kill_calls == 0
    events = [kind for kind, _ in worker.timeline if kind in {"run", "emit"}]
    assert events == ["run", "emit", "emit", "run", "emit", "emit", "run", "emit", "emit"]
    assert [value for kind, value in worker.timeline if kind == "run"] == run_ids


def test_batch_jobs_get_isolated_runtimes_and_are_cleaned_up(
    fake: FakeRuntime, settings_factory, make_supervisor, workdir: Path
) -> None:
    settings = settings_factory(max_workers=2, max_sessions=1)
    supervisor = make_supervisor(settings)
    session_id, session_worker = open_session(supervisor)

    first = start_job(supervisor, mode="batch", code="display batch-one")
    second = start_job(supervisor, mode="batch", code="display batch-two")
    wait_until(lambda: len(fake.instances) == 3, message="two independent batch runtimes")
    batch_workers = fake.instances[1:3]
    wait_until(
        lambda: all(
            any(any(run["job_id"] == job.job_id for run in worker.runs) for worker in batch_workers) for job in (first, second)
        ),
        message="both batch jobs to reach their own runtime",
    )
    worker_by_job: dict[str, FakeWorker] = {}
    for job in (first, second):
        owner = next((worker for worker in batch_workers if any(run["job_id"] == job.job_id for run in worker.runs)), None)
        assert owner is not None
        worker_by_job[job.job_id] = owner
        assert job.session_id is None
    assert worker_by_job[first.job_id] is not worker_by_job[second.job_id]
    assert len({worker.pid for worker in batch_workers}) == 2
    for job, worker in worker_by_job.items():
        assert worker is not session_worker
        assert worker.cwd == workdir.resolve()
        assert len(worker.runs) == 1
        assert worker.runs[0]["job_id"] == job
        assert worker.log_file == settings.data_dir / "logs" / f"runtime-{job}.log"
        assert worker.alive()
    assert worker_by_job[first.job_id].max_active == 1
    assert worker_by_job[second.job_id].max_active == 1
    assert session_worker.runs == []
    assert len(session_worker.active_jobs | batch_workers[0].active_jobs | batch_workers[1].active_jobs) == 2

    worker_by_job[first.job_id].emit_finished(0, job_id=first.job_id, output="BATCH_ONE_OUT\n")
    worker_by_job[second.job_id].emit_finished(9, job_id=second.job_id, output="BATCH_TWO_OUT\n")
    wait_until(
        lambda: all(supervisor.job_status(job.job_id).status in TERMINAL for job in (first, second)),
        message="both batch results",
    )
    first_view = supervisor.job_status(first.job_id)
    second_view = supervisor.job_status(second.job_id)
    assert (first_view.status, first_view.return_code) == ("succeeded", 0)
    assert (second_view.status, second_view.return_code) == ("stata_error", 9)
    assert supervisor.read_output(first.job_id).text == "BATCH_ONE_OUT\n"
    assert supervisor.read_output(second.job_id).text == "BATCH_TWO_OUT\n"
    for jid, worker in worker_by_job.items():
        assert worker.kill_calls >= 1 and not worker.alive()
        assert worker.finished_jobs == [jid]
    assert session_worker.alive()
    assert session_worker.kill_calls == 0 and session_worker.shutdown_calls == 0
    assert supervisor.session_info(session_id).state == "ready"
    assert read_persisted(settings)["jobs"][0]["status"] == "succeeded"
    assert read_persisted(settings)["jobs"][1]["status"] == "stata_error"

    supervisor.close()
    assert supervisor.session_info(session_id).state == "closed"
    assert not session_worker.alive()
    assert session_worker.shutdown_calls == 1 and session_worker.kill_calls == 0
    for worker in batch_workers:
        assert not worker.alive()
    kills_at_close = [worker.kill_calls for worker in batch_workers]
    shutdowns_at_close = session_worker.shutdown_calls
    supervisor.close()
    assert [worker.kill_calls for worker in batch_workers] == kills_at_close
    assert session_worker.shutdown_calls == shutdowns_at_close


def test_batch_start_failure_is_terminal_and_does_not_poison_next_batch(
    fake: FakeRuntime, settings_factory, make_supervisor
) -> None:
    attempts = {"count": 0}

    def start(worker: FakeWorker) -> dict[str, Any]:
        attempts["count"] += 1
        if attempts["count"] == 1:
            worker.kill()
            raise WorkerStartError("simulated Stata initialization failure")
        return worker.default_info()

    def auto_success(worker: FakeWorker, message: dict[str, Any]) -> None:
        worker.emit_started(message["job_id"])
        worker.emit_finished(0, job_id=message["job_id"], output="batch-retry-ok\n")

    fake.on_start = start
    fake.on_run = auto_success
    settings = settings_factory()
    supervisor = make_supervisor(settings)
    failed = supervisor.submit(mode="batch", code="display init fails", wait=5).job
    assert failed.status == "failed"
    assert failed.return_code is None
    assert failed.error is not None and "simulated Stata initialization failure" in failed.error
    assert failed.session_id is None
    first_worker = fake.instances[0]
    assert first_worker.kill_calls >= 1 and not first_worker.alive()
    assert read_persisted(settings)["jobs"][0]["status"] == "failed"

    healthy = supervisor.submit(mode="batch", code="display retry", wait=5)
    assert healthy.job.status == "succeeded"
    assert healthy.job.return_code == 0
    assert healthy.output is not None and healthy.output.text == "batch-retry-ok\n"
    assert len(fake.instances) == 2
    second_worker = fake.instances[1]
    assert second_worker is not first_worker
    assert second_worker.kill_calls >= 1 and not second_worker.alive()
    assert second_worker.timeline.count(("kill", None)) >= 1
    assert supervisor.list_sessions() == []


def test_start_failure_marks_session_lost_and_next_session_can_start(
    fake: FakeRuntime, settings_factory, make_supervisor
) -> None:
    attempts = {"count": 0}

    def start(worker: FakeWorker) -> dict[str, Any]:
        attempts["count"] += 1
        if attempts["count"] == 1:
            worker.kill()
            raise WorkerStartError("simulated init failure")
        return worker.default_info()

    def auto_success(worker: FakeWorker, message: dict[str, Any]) -> None:
        worker.emit_started(message["job_id"])
        worker.emit_finished(0, job_id=message["job_id"])

    fake.on_start = start
    fake.on_run = auto_success
    settings = settings_factory(max_sessions=1)
    supervisor = make_supervisor(settings)
    with pytest.raises(SupervisorError, match="simulated init failure"):
        supervisor.open_session()
    sessions = supervisor.list_sessions()
    assert len(sessions) == 1
    assert sessions[0].state == "lost"
    assert sessions[0].error is not None and "simulated init failure" in sessions[0].error
    assert not fake.instances[0].alive()
    assert read_persisted(settings)["sessions"][0]["state"] == "lost"

    fresh = supervisor.open_session()
    assert fresh.session_id != sessions[0].session_id
    assert fresh.state == "ready"
    result = supervisor.submit(mode="session", session_id=fresh.session_id, code="display recovered", wait=5)
    assert result.job.status == "succeeded" and result.job.return_code == 0
    assert len(fake.instances) == 2


def test_close_cancels_and_reaps_uncooperative_session_and_batch_workers(
    fake: FakeRuntime, settings_factory, make_supervisor
) -> None:
    settings = settings_factory(max_sessions=1, max_workers=2, cancel_grace=0.08, shutdown_timeout=0.1)
    supervisor = make_supervisor(settings)
    session_id, session_worker = open_session(supervisor)
    running = start_job(supervisor, mode="session", session_id=session_id, code="display session-running")
    wait_until(lambda: running.job_id in session_worker.started_jobs, message="session job running")
    queued = start_job(supervisor, mode="session", session_id=session_id, code="display session-queued")
    assert queued.status == "queued"
    batch = start_job(supervisor, mode="batch", code="display batch-running")
    batch_worker = fake.instances[1]
    wait_until(lambda: batch.job_id in batch_worker.started_jobs, message="batch job running")

    started = time.monotonic()
    supervisor.close()
    elapsed = time.monotonic() - started

    assert elapsed < 2.0
    running_view = supervisor.job_status(running.job_id)
    queued_view = supervisor.job_status(queued.job_id)
    batch_view = supervisor.job_status(batch.job_id)
    assert running_view.status in {"cancelled", "worker_lost"}
    assert running_view.status != "succeeded"
    assert queued_view.status == "cancelled"
    assert queued_view.return_code is None
    assert queued_view.error is not None and "before the job started" in queued_view.error
    assert batch_view.status in {"cancelled", "worker_lost"}
    assert batch_view.status != "succeeded"
    for worker in (session_worker, batch_worker):
        assert worker.kill_calls >= 1
        assert not worker.alive()
    assert len(session_worker.runs) == 1
    assert len(batch_worker.runs) == 1
    persisted = read_persisted(settings)
    assert all(entry["status"] in TERMINAL for entry in persisted["jobs"])
    assert {entry["status"] for entry in persisted["jobs"]} <= {"cancelled", "worker_lost"}
    assert persisted["sessions"][0]["state"] in {"lost", "closed"}
    info = supervisor.session_info(session_id)
    assert info.state in {"lost", "closed"}
    assert info.error is not None

    kill_counts = [worker.kill_calls for worker in (session_worker, batch_worker)]
    with pytest.raises(SupervisorError, match="shutting down"):
        supervisor.submit(mode="batch", code="display too late", wait=0)
    with pytest.raises(SupervisorError, match="shutting down"):
        supervisor.open_session()
    with pytest.raises(SupervisorError, match=r"lost|closed|shutting down"):
        supervisor.submit(mode="session", session_id=session_id, code="display stale", wait=0)
    assert len(fake.instances) == 2
    assert [worker.kill_calls for worker in (session_worker, batch_worker)] == kill_counts
    supervisor.close()
    assert [worker.kill_calls for worker in (session_worker, batch_worker)] == kill_counts


def test_close_cooperative_session_cancels_queue_and_shuts_down_worker(
    fake: FakeRuntime, settings_factory, make_supervisor
) -> None:
    def cooperate(worker: FakeWorker, job_id: str | None, call_number: int) -> bool:
        worker.emit_finished(1, job_id=job_id, cancelled=True)
        return True

    fake.on_cancel = cooperate
    settings = settings_factory(max_sessions=2)
    supervisor = make_supervisor(settings)
    session_id, worker = open_session(supervisor)
    idle_id, idle_worker = open_session(supervisor)
    running = start_job(supervisor, mode="session", session_id=session_id, code="display interrupted-by-close")
    wait_until(lambda: running.job_id in worker.started_jobs, message="job to start")
    queued = start_job(supervisor, mode="session", session_id=session_id, code="display queued-at-close")
    assert queued.status == "queued"

    supervisor.close()

    # Closing is a fence, not a failed-interrupt contract: either the running
    # job already observed the graceful break (cancelled), or the old runtime
    # had to be revoked while it was still running (worker_lost). It must never
    # report success or be silently dropped.
    first = supervisor.job_status(running.job_id)
    second = supervisor.job_status(queued.job_id)
    assert first.status in {"cancelled", "worker_lost"}
    if first.status == "cancelled":
        assert first.return_code == 1
    else:
        assert first.return_code is None
    assert first.status not in {"succeeded", "stata_error", "timed_out", "failed"}
    assert second.status == "cancelled"
    assert second.return_code is None
    assert second.error is not None and "before the job started" in second.error
    assert [run["job_id"] for run in worker.runs] == [running.job_id]
    assert not worker.alive()
    assert worker.shutdown_calls + worker.kill_calls >= 1
    for sid in (session_id, idle_id):
        info = supervisor.session_info(sid)
        assert info.state in {"closed", "lost"}
        assert info.error is not None
    assert not idle_worker.alive()
    persisted = read_persisted(settings)
    assert all(entry["status"] in TERMINAL for entry in persisted["jobs"])
    assert next(entry["status"] for entry in persisted["jobs"] if entry["job_id"] == second.job_id) == "cancelled"
    with pytest.raises(SupervisorError, match="shutting down"):
        supervisor.submit(mode="session", session_id=session_id, code="display after-close", wait=0)
    shutdowns = worker.shutdown_calls
    kills = worker.kill_calls
    supervisor.close()
    assert worker.shutdown_calls == shutdowns and worker.kill_calls == kills
    assert idle_worker.shutdown_calls == 1


def test_persisted_inflight_jobs_load_as_worker_lost_and_terminal_history_is_kept(
    fake: FakeRuntime, settings_factory, make_supervisor, workdir: Path
) -> None:
    settings = settings_factory(max_sessions=1)
    settings.data_dir.mkdir(parents=True)
    old_session = "s-before-restart"
    raw = {
        "version": 1,
        "jobs": [
            {
                "job_id": "j-was-running",
                "mode": "session",
                "session_id": old_session,
                "status": "running",
                "return_code": None,
                "error": None,
                "log_path": None,
                "created_at": "2026-01-01T00:00:00+00:00",
                "started_at": "2026-01-01T00:00:01+00:00",
                "finished_at": None,
            },
            {
                "job_id": "j-was-queued",
                "mode": "session",
                "session_id": old_session,
                "status": "queued",
                "return_code": None,
                "error": None,
                "log_path": None,
                "created_at": "2026-01-01T00:00:01+00:00",
                "started_at": None,
                "finished_at": None,
            },
            {
                "job_id": "j-was-batch-running",
                "mode": "batch",
                "session_id": None,
                "status": "running",
                "return_code": None,
                "error": None,
                "log_file": None,
                "created_at": "2026-01-01T00:00:02+00:00",
                "started_at": "2026-01-01T00:00:03+00:00",
                "finished_at": None,
            },
            {
                "job_id": "j-old-success",
                "mode": "batch",
                "session_id": None,
                "status": "succeeded",
                "return_code": 0,
                "error": None,
                "log_file": None,
                "created_at": "2025-12-31T23:59:00+00:00",
                "started_at": "2025-12-31T23:59:01+00:00",
                "finished_at": "2025-12-31T23:59:02+00:00",
            },
            {
                "job_id": "j-old-stata-error",
                "mode": "session",
                "session_id": old_session,
                "status": "stata_error",
                "return_code": 4,
                "error": "Stata returned r(4).",
                "log_file": None,
                "created_at": "2025-12-31T23:58:00+00:00",
                "started_at": "2025-12-31T23:58:01+00:00",
                "finished_at": "2025-12-31T23:58:02+00:00",
            },
        ],
        "sessions": [
            {
                "session_id": old_session,
                "state": "ready",
                "working_dir": str(workdir),
                "error": None,
                "created_at": "2025-12-31T23:57:00+00:00",
            }
        ],
    }
    (settings.data_dir / "state.json").write_text(json.dumps(raw), encoding="utf-8")
    supervisor = make_supervisor(settings)

    for job_id in ("j-was-running", "j-was-queued", "j-was-batch-running"):
        view = supervisor.job_status(job_id)
        assert view.status == "worker_lost"
        assert view.status != "succeeded"
        assert view.return_code is None
        assert view.error is not None and "restarted" in view.error.lower()
        assert supervisor._jobs[job_id].done.is_set()
        assert supervisor._jobs[job_id].finished_at is not None
        output = supervisor.read_output(job_id)
        assert output.status == "worker_lost"
        assert output.eof is True
    old_success = supervisor.job_status("j-old-success")
    assert old_success.status == "succeeded"
    assert old_success.return_code == 0
    assert old_success.error is None
    assert supervisor.job_status("j-old-stata-error").status == "stata_error"
    assert supervisor.job_status("j-old-stata-error").return_code == 4
    info = supervisor.session_info(old_session)
    assert info.state == "lost"
    assert info.error is not None and "restarted" in info.error.lower()
    assert fake.instances == []

    persisted = read_persisted(settings)
    statuses = {entry["job_id"]: entry["status"] for entry in persisted["jobs"]}
    assert statuses["j-was-running"] == "worker_lost"
    assert statuses["j-was-queued"] == "worker_lost"
    assert statuses["j-was-batch-running"] == "worker_lost"
    assert statuses["j-old-success"] == "succeeded"
    assert statuses["j-old-stata-error"] == "stata_error"
    assert all(entry["status"] in TERMINAL for entry in persisted["jobs"])
    assert persisted["sessions"][0]["state"] == "lost"

    with pytest.raises(SupervisorError, match="lost"):
        supervisor.submit(mode="session", session_id=old_session, code="display stale", wait=0)
    assert supervisor.job_status("j-was-running").status == "worker_lost"
    assert supervisor.job_status("j-was-queued").status == "worker_lost"
    assert len(supervisor._sessions[old_session].queue) == 0
    assert len(fake.instances) == 0

    def auto_success(worker: FakeWorker, message: dict[str, Any]) -> None:
        worker.emit_started(message["job_id"])
        worker.emit_finished(0, job_id=message["job_id"], output="post-restart-ok\n")

    fake.on_run = auto_success
    fresh = supervisor.open_session()
    assert fresh.session_id != old_session and fresh.state == "ready"
    result = supervisor.submit(mode="session", session_id=fresh.session_id, code="display fresh", wait=5)
    assert result.job.status == "succeeded" and result.job.return_code == 0
    assert result.output is not None and result.output.text == "post-restart-ok\n"
    assert supervisor.job_status("j-was-running").status == "worker_lost"
    assert supervisor.job_status("j-was-queued").status == "worker_lost"
    assert supervisor.session_info(old_session).state == "lost"
