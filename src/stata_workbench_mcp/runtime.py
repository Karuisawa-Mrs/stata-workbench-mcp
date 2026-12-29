"""Supervisor-side handle for an isolated PyStata runtime process."""

from __future__ import annotations

import os
import queue
import secrets
import subprocess
import sys
import threading
import time
import uuid
from multiprocessing.connection import Connection, Listener
from pathlib import Path
from typing import Any

import psutil

from .settings import Settings


class WorkerStartError(RuntimeError):
    pass


class WorkerLost(RuntimeError):
    pass


def _address(suffix: str) -> str:
    token = uuid.uuid4().hex
    if os.name == "nt":
        return rf"\\.\pipe\swm-{token}-{suffix}"
    return str(Path(os.environ.get("TMPDIR", "/tmp")) / f"swm-{token}-{suffix}")


class WorkerProcess:
    def __init__(self, settings: Settings, cwd: Path, log_file: Path) -> None:
        self.settings = settings
        self.cwd = cwd
        self.log_file = log_file
        self.proc: subprocess.Popen[bytes] | None = None
        self.cmd: Connection | None = None
        self.ctrl: Connection | None = None
        self.info: dict[str, Any] = {}
        self._stderr: Any = None

    def start(self) -> dict[str, Any]:
        s = self.settings
        family = "AF_PIPE" if os.name == "nt" else "AF_UNIX"
        authkey = secrets.token_bytes(32)
        command_listener = Listener(_address("cmd"), family=family, authkey=authkey)
        control_listener = Listener(_address("ctrl"), family=family, authkey=authkey)
        self._stderr = self.log_file.open("ab")
        try:
            env = os.environ.copy()
            config: dict[str, str] = {
                "SWM_PIPE_KEY": authkey.hex(),
                "SWM_EDITION": s.edition,
                "SWM_PYSTATA_PATH": str(s.pystata_path) if s.pystata_path else "",
                "PYTHONUTF8": "1",
                "PYTHONIOENCODING": "utf-8",
            }
            config["SWM_PIPE_CMD"] = str(command_listener.address)
            config["SWM_PIPE_CTRL"] = str(control_listener.address)
            env.update(config)
            source = str(Path(__file__).resolve().parents[1])
            env["PYTHONPATH"] = os.pathsep.join(filter(None, [source, env.get("PYTHONPATH", "")]))
            python = str(s.python or Path(sys.executable))
            creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            self.proc = subprocess.Popen(
                [python, "-m", "stata_workbench_mcp.worker"],
                cwd=str(self.cwd),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=self._stderr,
                stderr=subprocess.STDOUT,
                creationflags=creationflags,
                start_new_session=os.name != "nt",
            )
            deadline = time.monotonic() + s.initialization_timeout
            self.cmd = self._accept(command_listener, deadline)
            self.ctrl = self._accept(control_listener, deadline)
            message = self._receive(deadline)
            if message.get("event") == "init_error":
                raise WorkerStartError(message.get("error", "Stata initialization failed"))
            if message.get("event") != "ready":
                raise WorkerStartError(f"unexpected runtime greeting: {message!r}")
            self.info = {k: v for k, v in message.items() if k not in {"event"}}
            return self.info
        except BaseException:
            self.kill()
            raise
        finally:
            command_listener.close()
            control_listener.close()
            self._close_stderr()

    def _accept(self, listener: Listener, deadline: float) -> Connection:
        remaining = max(0.0, deadline - time.monotonic())
        if remaining <= 0:
            raise WorkerStartError("timed out waiting for Stata runtime to connect")
        accepted: queue.Queue[Connection | BaseException] = queue.Queue(maxsize=1)

        def accept_one() -> None:
            try:
                accepted.put(listener.accept())
            except BaseException as exc:
                accepted.put(exc)

        threading.Thread(target=accept_one, name="swm-accept", daemon=True).start()
        while True:
            try:
                connection = accepted.get(timeout=0.1)
                break
            except queue.Empty:
                if self.proc is not None and self.proc.poll() is not None:
                    raise WorkerStartError(
                        f"Stata runtime exited during initialization with code {self.proc.returncode}"
                    ) from None
                if time.monotonic() >= deadline:
                    raise WorkerStartError("timed out waiting for Stata runtime to connect") from None
        if isinstance(connection, BaseException):
            raise WorkerStartError(f"could not accept Stata runtime connection: {connection}")
        return connection

    def _receive(self, deadline: float | None = None) -> dict[str, Any]:
        if self.cmd is None:
            raise WorkerLost("runtime command channel is closed")
        try:
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or not self.cmd.poll(remaining):
                    raise WorkerLost("timed out waiting for Stata runtime")
            return self.cmd.recv()
        except (EOFError, OSError) as exc:
            raise WorkerLost(f"Stata runtime exited or disconnected: {exc}") from exc

    def receive(self, deadline: float | None = None) -> dict[str, Any]:
        try:
            return self._receive(deadline)
        except WorkerLost:
            if self.proc is not None and self.proc.poll() is not None:
                raise WorkerLost(f"Stata runtime exited with code {self.proc.returncode}") from None
            raise

    def send(self, message: dict[str, Any]) -> None:
        if self.cmd is None:
            raise WorkerLost("runtime command channel is closed")
        try:
            self.cmd.send(message)
        except (EOFError, OSError) as exc:
            raise WorkerLost(f"could not send to Stata runtime: {exc}") from exc

    def request_cancel(self, job_id: str) -> bool:
        if self.ctrl is None:
            return False
        try:
            self.ctrl.send({"type": "cancel", "job_id": job_id})
            return True
        except (EOFError, OSError):
            return False

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def shutdown(self) -> None:
        if self.alive() and self.cmd is not None:
            try:
                self.send({"type": "shutdown"})
                deadline = time.monotonic() + self.settings.shutdown_timeout
                reply = self.receive(deadline)
                if reply.get("event") != "bye":
                    self.kill()
                    return
                proc = self.proc
                if proc is not None and proc.poll() is None:
                    try:
                        # Reply means Stata shut down; wait for the runtime process
                        # itself to exit so callers do not observe a revived lock.
                        proc.wait(timeout=max(0.1, deadline - time.monotonic()))
                    except subprocess.TimeoutExpired:
                        self.kill()
                        return
            except (WorkerLost, OSError):
                self.kill()
                return
        self._cleanup_connections()

    def kill(self) -> None:
        proc = self.proc
        if proc is not None:
            try:
                parent = psutil.Process(proc.pid)
                children = parent.children(recursive=True)
                for item in children + [parent]:
                    try:
                        item.kill()
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        pass
                psutil.wait_procs(children + [parent], timeout=5)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
            if proc.poll() is None:
                try:
                    proc.kill()
                    proc.wait(timeout=5)
                except (OSError, subprocess.TimeoutExpired):
                    pass
        self._cleanup_connections()
        self._close_stderr()

    def _cleanup_connections(self) -> None:
        for connection in (self.cmd, self.ctrl):
            if connection is not None:
                try:
                    connection.close()
                except OSError:
                    pass
        self.cmd = None
        self.ctrl = None

    def _close_stderr(self) -> None:
        if self._stderr is not None:
            try:
                self._stderr.close()
            except OSError:
                pass
            self._stderr = None
