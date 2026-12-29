"""Private Stata runtime process. Only this process loads Stata/PyStata."""

from __future__ import annotations

import os
import sys
import tempfile
import threading
import traceback
from multiprocessing.connection import Client
from typing import Any


class Runtime:
    def __init__(self, edition: str, pystata_path: str | None) -> None:
        if pystata_path:
            sys.path.insert(0, pystata_path)
        from pystata import config

        # Importing pystata.stata checks initialization at import time.
        config.init(edition, splash=False)
        self.config = config
        self.info = {
            "stata_version": str(getattr(config, "stversion", "") or ""),
            "edition": edition,
            "python": sys.version.split()[0],
        }

    def run(self, log_path: str, code: str) -> dict[str, Any]:
        """Call the same synchronous primitive under PyStata's run(); capture its
        return code directly rather than relying on exceptions or callback output."""
        config = self.config
        fatal: str | None = None
        rc: int | None = None
        lock = threading.Lock()
        stop = threading.Event()
        with open(log_path, "w", encoding="utf-8", newline="\n") as output:

            def drain() -> None:
                with lock:
                    while True:
                        chunk = config.get_output()
                        if not chunk:
                            return
                        output.write(chunk)
                        output.flush()

            def capture() -> None:
                while not stop.wait(0.02):
                    try:
                        drain()
                    except BaseException as exc:
                        if not stop.is_set():
                            # Keep running Stata; record the capture failure in the
                            # real result rather than silently returning empty output.
                            nonlocal fatal
                            if fatal is None:
                                fatal = f"output capture failed: {type(exc).__name__}: {str(exc)[:300]}"

            temp_path: str | None = None
            try:
                config.stlib.StataSO_ClearOutputBuffer()
                # The low-level API evaluates one command line; multiline Stata
                # requires include of a do-file. PyStata's run() does this too,
                # but its error path both raises and occasionally drops buffered diagnostics.
                echo_rc = int(config.stlib.StataSO_Execute(config.get_encode_str("set showcommand on"), False))
                if echo_rc != 0:
                    raise RuntimeError(f"could not set Stata command echo (rc={echo_rc})")
                config.stlib.StataSO_ClearOutputBuffer()
                with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", suffix=".do", delete=False) as tmp:
                    tmp.write(code)
                    tmp.write("\n\n")
                    temp_path = tmp.name
                    os.chmod(temp_path, 0o600)
                include = 'include "' + temp_path.replace('"', '""').replace("\\", "/") + '"'
                stop.clear()
                poller = threading.Thread(target=capture, name="stata-output", daemon=True)
                poller.start()
                try:
                    rc = int(config.stlib.StataSO_Execute(config.get_encode_str(include), False))
                finally:
                    stop.set()
                    poller.join(timeout=2)
                    drain()
            except BaseException as exc:
                fatal = f"{type(exc).__name__}: {str(exc)[:1200]}"
                if rc is not None:
                    rc = None
            finally:
                if temp_path is not None:
                    try:
                        os.unlink(temp_path)
                    except OSError as exc:
                        if fatal is None:
                            fatal = f"could not remove internal temporary do-file: {exc}"
        return {"rc": rc, "fatal": fatal}


def _serve(cmd: Any, ctrl: Any, runtime: Runtime) -> None:
    executing = threading.Event()
    interrupted = threading.Event()
    state_lock = threading.Lock()
    cancel_requested_job: str | None = None
    config = runtime.config

    def control_loop() -> None:
        nonlocal cancel_requested_job
        while True:
            try:
                message = ctrl.recv()
            except (EOFError, OSError):
                # Losing the supervisor is not a reason to leave a long Stata
                # computation running unsupervised in the background. Request a
                # cooperative break when possible, then enforce process exit.
                with state_lock:
                    if executing.is_set() and not interrupted.is_set():
                        interrupted.set()
                        try:
                            config.stlib.StataSO_SetBreak()
                        except BaseException:
                            pass
                threading.Timer(1.0, lambda: os._exit(1)).start()
                return
            if message.get("type") == "cancel":
                with state_lock:
                    # One break per job; only while Stata is executing. A break
                    # before `started` is remembered for this exact job.
                    if executing.is_set() and not interrupted.is_set():
                        interrupted.set()
                        config.stlib.StataSO_SetBreak()
                    elif not executing.is_set():
                        cancel_requested_job = message.get("job_id")

    threading.Thread(target=control_loop, name="stata-control", daemon=True).start()
    try:
        while True:
            message = cmd.recv()
            kind = message.get("type")
            if kind == "shutdown":
                cmd.send({"event": "bye"})
                return
            if kind != "run":
                cmd.send({"event": "internal_error", "error": f"unknown worker message: {kind}"})
                continue
            job_id = message["job_id"]
            with state_lock:
                # A cancel that arrived before this job was dequeued must not
                # leak into the running job as a lingering OS-level break.
                pending_cancel = cancel_requested_job == job_id
                cancel_requested_job = None
                interrupted.clear()
                if pending_cancel:
                    cmd.send(
                        {
                            "event": "finished",
                            "job_id": job_id,
                            "rc": 1,
                            "fatal": None,
                            "cancelled": True,
                        }
                    )
                    continue
                executing.set()
            try:
                cmd.send({"event": "started", "job_id": job_id, "pid": os.getpid()})
                result = runtime.run(message["log_path"], message["code"])
                with state_lock:
                    executing.clear()
                    was_interrupted = interrupted.is_set()
                cmd.send(
                    {
                        "event": "finished",
                        "job_id": job_id,
                        "rc": result["rc"],
                        "fatal": result["fatal"],
                        "cancelled": was_interrupted,
                    }
                )
                if result["fatal"] and result["rc"] is None:
                    return
            except (EOFError, OSError):
                return
            except BaseException as exc:
                try:
                    cmd.send({"event": "internal_error", "error": f"{type(exc).__name__}: {exc}"})
                except (EOFError, OSError):
                    return
                return
    except (EOFError, OSError):
        return


def main() -> int:
    key = bytes.fromhex(os.environ.pop("SWM_PIPE_KEY"))
    cmd = Client(os.environ.pop("SWM_PIPE_CMD"), authkey=key)
    ctrl = Client(os.environ.pop("SWM_PIPE_CTRL"), authkey=key)
    try:
        runtime = Runtime(os.environ.get("SWM_EDITION", "mp"), os.environ.get("SWM_PYSTATA_PATH"))
    except BaseException as exc:
        detail = f"{type(exc).__name__}: {exc}"
        try:
            cmd.send({"event": "init_error", "error": detail[:4000], "trace": traceback.format_exc()[-4000:]})
        except (EOFError, OSError):
            pass
        return 1
    cmd.send({"event": "ready", "pid": os.getpid(), **runtime.info})
    return _serve_with_close(cmd, ctrl, runtime)


def _serve_with_close(cmd: Any, ctrl: Any, runtime: Runtime) -> int:
    try:
        _serve(cmd, ctrl, runtime)
    finally:
        for connection in (cmd, ctrl):
            try:
                connection.close()
            except OSError:
                pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
