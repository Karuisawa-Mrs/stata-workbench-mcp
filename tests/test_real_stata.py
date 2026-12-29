"""Integration tests against a real licensed Stata runtime.

Skipped unless SWM_TEST_STATA_HOME points at an installed Stata directory.
Every test owns a temporary data directory and allowed root; the user's SWM_*
environment variables are never used. Run with the project interpreter and SHA-256
verification below to confirm .do files and user-authored logs stay untouched.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any

import psutil
import pytest

from stata_workbench_mcp.server import build_server
from stata_workbench_mcp.settings import Settings
from stata_workbench_mcp.supervisor import Supervisor, SupervisorError

pytestmark = pytest.mark.stata

TERMINAL = ("succeeded", "stata_error", "cancelled", "timed_out", "worker_lost", "failed")
STATA_HOME = os.environ.get("SWM_TEST_STATA_HOME", "")
if not STATA_HOME:
    pytest.skip("SWM_TEST_STATA_HOME is not set; real Stata integration tests were not run", allow_module_level=True)

PYSTATA = os.environ.get("SWM_TEST_PYSTATA_PATH") or str(Path(STATA_HOME) / "utilities")
TIMEOUT = 30.0


def _settings(data_dir: Path, allowed_root: Path, **overrides: str) -> Settings:
    env = {
        "SWM_DATA_DIR": str(data_dir),
        "SWM_ALLOWED_ROOTS": str(allowed_root),
        "SWM_STATA_HOME": STATA_HOME,
        "SWM_PYSTATA_PATH": PYSTATA,
        "SWM_PYTHON": sys.executable,
        "SWM_EDITION": "mp",
        "SWM_INIT_TIMEOUT": "120",
        "SWM_CANCEL_GRACE": "4",
        "SWM_SHUTDOWN_TIMEOUT": "15",
        **overrides,
    }
    return Settings.from_env(env)


@pytest.fixture
def workbench(tmp_path: Path):
    """Each test gets a clean Supervisor and private dirs named with Chinese and spaces."""
    root = tmp_path / "允许 根目录"
    work = root / "中文 工作目录"
    other = root / "另一个 工作目录"
    work.mkdir(parents=True)
    other.mkdir()
    data = tmp_path / "临时 数据目录"
    supervisor = Supervisor(_settings(data, root))
    try:
        yield {"supervisor": supervisor, "root": root, "work": work, "other": other, "data": data}
    finally:
        try:
            supervisor.close()
        finally:
            _assert_no_stale_runtimes(supervisor)


def _assert_no_stale_runtimes(supervisor: Supervisor) -> None:
    for job in supervisor._jobs.values():
        worker = job.worker
        if worker is not None and worker.proc is not None:
            assert not worker.alive(), f"job runtime {worker.proc.pid} is still alive after close"
    for session in supervisor._sessions.values():
        worker = session.worker
        if worker is not None and worker.proc is not None:
            assert not worker.alive(), f"session runtime {worker.proc.pid} is still alive after close"


def _pid_alive(pid: int) -> bool:
    try:
        proc = psutil.Process(pid)
        return proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return False


def _assert_pid_dead(pid: int) -> None:
    proc = psutil.Process(pid) if psutil.pid_exists(pid) else None
    if proc is not None:
        assert not proc.is_running() or proc.status() == psutil.STATUS_ZOMBIE, f"runtime process {pid} still alive"


def _wait_terminal(supervisor: Supervisor, job_id: str, deadline: float) -> Any:
    while time.monotonic() < deadline:
        view = supervisor.job_status(job_id)
        if view.status in TERMINAL:
            return view
        time.sleep(0.025)
    raise AssertionError(f"job {job_id} did not reach a terminal state: {supervisor.job_status(job_id)}")


def _read_to_end(supervisor: Supervisor, job_id: str, *, chunk: int = 262144, deadline: float | None = None) -> str:
    """Reassemble strictly by next_offset, exactly as a client polling job_output should."""
    offset = 0
    parts: list[str] = []
    while True:
        sl = supervisor.read_output(job_id, offset=offset, max_bytes=chunk)
        assert sl.next_offset >= offset
        if sl.next_offset == offset:
            assert sl.eof, f"reader made no progress before EOF at byte {offset}: {sl}"
        parts.append(sl.text)
        offset = sl.next_offset
        if sl.eof:
            return "".join(parts)
        if deadline is not None and time.monotonic() >= deadline:
            raise AssertionError(f"log did not reach EOF for {job_id} at byte {offset}")


def _observe(supervisor: Supervisor, job_id: str, *, timeout: float = TIMEOUT) -> tuple[Any, str]:
    view = _wait_terminal(supervisor, job_id, time.monotonic() + timeout)
    return view, _read_to_end(supervisor, job_id)


def _run(
    supervisor: Supervisor,
    *,
    session_id: str | None = None,
    code: str | None = None,
    file: str | None = None,
    mode: str = "session",
    timeout: float = TIMEOUT,
    waiting: float = TIMEOUT,
    **kwargs: Any,
) -> tuple[Any, str]:
    result = supervisor.submit(
        mode=mode,
        session_id=session_id if mode == "session" else None,
        code=code,
        file=file,
        timeout=timeout,
        wait=waiting,
        **kwargs,
    )
    view, text = _observe(supervisor, result.job.job_id, timeout=timeout + 30)
    return view, text


def _logical_text(text: str) -> str:
    """Unwrap Stata output and drop echoed commands, leaving only what Stata printed."""
    joined = text.replace("\r\n", "\n").replace("\n> ", "").replace("\r", "")
    return "\n".join(line for line in joined.split("\n") if not re.match(r"^\s*(?:\.|\d+\.)\s", line))


def _runtime_pid(supervisor: Supervisor, session_id: str) -> int:
    return supervisor.session_info(session_id).backends[0].pid


def _path_variants(path: Path) -> tuple[str, ...]:
    return {str(path), path.as_posix(), str(path).rstrip("\\/")}


def test_env_is_hermetic(tmp_path: Path) -> None:
    data = tmp_path / "数据 dir"
    root = tmp_path / "根 dir"
    settings = _settings(data, root)
    assert STATA_HOME
    assert settings.data_dir == data.resolve()
    assert settings.allowed_roots == [root.resolve()]
    assert settings.edition == "mp"
    assert settings.python == Path(sys.executable).resolve()
    assert settings.pystata_path == Path(PYSTATA).resolve()


def test_session_state_persists_and_blocks_are_rich(workbench: dict[str, Any]) -> None:
    sup: Supervisor = workbench["supervisor"]
    info = sup.open_session(str(workbench["work"]))
    sid = info.session_id
    try:
        assert info.state == "ready" and info.backends and info.backends[0].pid > 0
        assert info.working_dir in _path_variants(workbench["work"])
        assert info.backends[0].stata_version
        assert info.backends[0].edition == "mp"

        r, text = _run(
            sup,
            session_id=sid,
            code=(
                "clear\n"
                "set obs 4\n"
                "quietly generate double base = _n\n"
                "quietly generate double adjusted = .\n"
                'quietly generate str16 note = ""\n'
                "quietly global step = 41\n"
                "quietly scalar anchor = 7\n"
                "foreach i of numlist 1/4 {\n"
                "    // 中文注释；注释中的宏不应影响循环\n"
                "    * 星号注释与 $step\n"
                "    quietly replace adjusted = `i' * $step in `i'\n"
                "    quietly replace note = \"行`i'\" in `i'\n"
                "}\n"
                'noisily display "CHECK_N=" _N\n'
                'noisily display "CHECK_A2=" adjusted[2]\n'
                'noisily display "CHECK_A4=" adjusted[4]\n'
                'noisily display "CHECK_G=" $step\n'
                'noisily display "CHECK_S=" anchor\n'
                'noisily display "CHECK_Z=" note[3]\n'
            ),
        )
        assert r.status == "succeeded" and r.return_code == 0 and r.error is None
        flat = _logical_text(text)
        assert "CHECK_N=4" in flat
        assert "CHECK_A2=82" in flat and "CHECK_A4=164" in flat
        assert "CHECK_G=41" in flat and "CHECK_S=7" in flat and "CHECK_Z=行3" in flat

        r, text = _run(
            sup,
            session_id=sid,
            code=(
                'noisily display "NEXT_A=" adjusted[3] + anchor\n'
                'noisily display "NEXT_G=" $step\n'
                "quietly summarize adjusted, meanonly\n"
                'noisily display "QUIET_N=" r(N)\n'
                'noisily display "AFTER_QUIET_OK"\n'
            ),
        )
        assert r.status == "succeeded" and r.return_code == 0
        flat = _logical_text(text)
        assert "NEXT_A=130" in flat and "NEXT_G=41" in flat
        assert "QUIET_N=4" in flat and "AFTER_QUIET_OK" in flat
        assert "r(" not in flat
    finally:
        assert sup.session_close(sid).state == "closed"


def test_stata_errors_are_visible_and_capture_keeps_session_usable(workbench: dict[str, Any]) -> None:
    sup: Supervisor = workbench["supervisor"]
    sid = sup.open_session(str(workbench["work"])).session_id
    try:
        r, text = _run(sup, session_id=sid, code="set obs 3\ngenerate double survive = _n * 3\nassert 1 == 2\n")
        assert r.status == "stata_error" and r.return_code == 9
        assert r.error is not None and "r(9)" in r.error
        assert "assert 1 == 2" in text and "assertion is false" in _logical_text(text)
        assert r.log_path and Path(r.log_path).is_file()
        assert Path(r.log_path).read_bytes() == text.encode("utf-8")

        r, text = _run(sup, session_id=sid, code="this_command_does_not_exist\n")
        assert r.status == "stata_error" and r.return_code == 199
        assert r.error is not None and "r(199)" in r.error
        assert "this_command_does_not_exist" in text and "r(199)" in text  # type: ignore[operator]
        assert "unrecognized" in _logical_text(text)

        r, text = _run(
            sup,
            session_id=sid,
            code=(
                "capture noisily assert 2 == 3\n"
                "local observed = _rc\n"
                "assert `observed' == 9\n"
                'noisily display "CAPTURE_RC=" `observed\'\n'
                'noisily display "SURVIVE=" survive[1]\n'
                'noisily display "AFTER_ERRORS_OK"\n'
            ),
        )
        assert r.status == "succeeded" and r.return_code == 0
        flat = _logical_text(text)
        assert "CAPTURE_RC=9" in flat and "SURVIVE=3" in flat
        assert "AFTER_ERRORS_OK" in flat
        assert "capture noisily assert 2 == 3" in text
    finally:
        closed = sup.session_close(sid)
        assert closed.state == "closed"


def test_full_log_and_incremental_utf8_chunks_reassemble(workbench: dict[str, Any]) -> None:
    sup: Supervisor = workbench["supervisor"]
    sid = sup.open_session(str(workbench["work"])).session_id
    try:
        payload = 'noisily display "MIX 中文 mixed 行一二三 — emoji 🎯 END"\n'
        r, text = _run(sup, session_id=sid, code=payload)
        assert r.status == "succeeded" and r.return_code == 0
        log = Path(r.log_path)
        assert log.is_file() and r.log_path == str(log)
        expected = log.read_bytes()
        assert expected == text.encode("utf-8") and len(expected) > 4
        assert "MIX 中文 mixed 行一二三 — emoji 🎯 END" in text
        assert "\r\n" not in text
        assert sup.read_output(r.job_id, 0, 1024 * 1024).text == expected.decode("utf-8")
        lead = expected.index("中".encode())
        for size in (1, 2, 3, 4, 5, 7, 16, len(expected) - 1):
            offset = 0
            parts: list[str] = []
            calls = 0
            while calls < 10000:
                sl = sup.read_output(r.job_id, offset=offset, max_bytes=size)
                calls += 1
                assert sl.next_offset >= offset, (size, offset, sl)
                if sl.next_offset == offset:
                    pytest.fail(f"no progress at offset {offset} with max_bytes={size}, near lead={lead}: {sl}")
                parts.append(sl.text)
                assert "\ufffd" not in sl.text
                assert len(sl.text.encode("utf-8")) == sl.next_offset - offset
                offset = sl.next_offset
                if sl.eof:
                    break
            assert calls < 10000 and offset == len(expected)
            joined = "".join(parts)
            assert joined == expected.decode("utf-8")
            assert joined.encode("utf-8") == expected
        with pytest.raises(SupervisorError):
            sup.read_output(r.job_id, len(expected) + 1, 16)
        with pytest.raises(SupervisorError):
            sup.read_output(r.job_id, 0, 0)

        # While a job is still running, output already written must be readable incrementally.
        code = (
            "set more off\nset linesize 255\n"
            'noisily display "STREAM_BEGIN"\n'
            "sleep 350\n"
            "forvalues i = 1/120 {\n"
            '    noisily display "LIVE_`i\' 中文"\n'
            "}\n"
            'noisily display "STREAM_END"\n'
        )
        r0 = sup.submit(mode="session", session_id=sid, code=code, timeout=30, wait=0)
        offset = 0
        pieces: list[str] = []
        saw_running_partial = False
        deadline = time.monotonic() + TIMEOUT
        while time.monotonic() < deadline:
            sl = sup.read_output(r0.job.job_id, offset=offset, max_bytes=31)
            if sl.next_offset > offset:
                assert sl.next_offset - offset == len(sl.text.encode("utf-8"))
                pieces.append(sl.text)
                offset = sl.next_offset
                if sl.status == "running":
                    saw_running_partial = True
            if sl.eof:
                break
            time.sleep(0.03)
        view = sup.job_status(r0.job.job_id)
        assert view.status == "succeeded" and view.return_code == 0
        live_joined = "".join(pieces)
        assert saw_running_partial, "expected to read a nonempty partial UTF-8 chunk while running"
        assert live_joined.encode("utf-8") == Path(view.log_path).read_bytes()
        assert "STREAM_BEGIN" in live_joined and "STREAM_END" in live_joined
        for i in (1, 60, 120):
            assert f"LIVE_{i} 中文" in live_joined
    finally:
        closed = sup.session_close(sid)
        assert closed.state == "closed"


def test_run_file_unmodified_no_seed_injection_user_log_and_batch_isolation(workbench: dict[str, Any]) -> None:
    sup: Supervisor = workbench["supervisor"]
    work: Path = workbench["work"]
    other: Path = workbench["other"]
    scripts = work / "脚本 目录"
    scripts.mkdir()
    data_child = work / "子 数据 目录"
    data_child.mkdir()
    sid = sup.open_session(str(work)).session_id
    try:
        r, seed_text = _run(sup, session_id=sid, code='noisily display "INITIAL_SEED=" c(seed)\n')
        assert r.status == "succeeded"
        initial_seed_match = re.search(r"INITIAL_SEED=(\S+)", _logical_text(seed_text))
        assert initial_seed_match is not None
        initial_seed = initial_seed_match.group(1)
        r, _ = _run(
            sup,
            session_id=sid,
            code=(
                "set obs 3\n"
                "quietly generate double session_only = _n * 11\n"
                'quietly global owner = "from_session"\n'
                'quietly display "SESSION_READY"\n'
            ),
        )
        assert r.status == "succeeded"

        user_log = work / "用户 自己 的日志.log"
        first = (
            'log using "用户 自己 的日志.log", text replace\n'
            "log on\n"
            'noisily display "USER_DO_中文输出"\n'
            'global owner = "changed_by_do"\n'
            'noisily display "PRESEED=" c(seed)\n'
            'noisily display "DO_MARKER"\n'
            "log off\n"
            "log close\n"
        )
        second = (
            'noisily display "DO_FILE_NUMBER_TWO"\n'
            'noisily display "OWNER=$owner"\n'
            'noisily display "IN_MEMORY=" _N\n'
            'noisily display "DRAWCWD=" c(pwd)\n'
            "if _N == 0 set obs 1\n"
            "quietly generate double draw = runiform()\n"
            'noisily display "DRAW1=" %21.17g draw[1]\n'
        )
        first_path, second_path = scripts / "第一部分 中文.do", scripts / "第二部分.do"
        first_path.write_bytes(first.encode("utf-8"))
        second_path.write_bytes(second.encode("utf-8"))
        hashes = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in (first_path, second_path)}
        jobs_dir = workbench["data"] / "jobs"
        before_jobs = {p.name for p in jobs_dir.iterdir()}
        assert not user_log.exists()

        r, text = _run(sup, session_id=sid, file=str(first_path), mode="session", working_dir=str(work))
        assert r.status == "succeeded" and r.return_code == 0
        assert "USER_DO_中文输出" in text and "DO_MARKER" in text
        first_flat = _logical_text(text)
        assert "r(" not in first_flat
        assert f"PRESEED={initial_seed}" in first_flat, "the do-file must not observe a workbench-injected seed"
        # User-owned log is written by Stata itself, not overwritten by the workbench log.
        assert user_log.is_file()
        own_log = user_log.read_text(encoding="utf-8", errors="replace")
        assert "USER_DO_中文输出" in own_log and "DO_MARKER" in own_log
        assert str(r.log_path) not in own_log.replace("\\", "/")
        assert Path(r.log_path).name not in own_log
        assert hashes[first_path] == hashlib.sha256(first_path.read_bytes()).hexdigest()
        assert {p.name for p in scripts.iterdir()} == {"第一部分 中文.do", "第二部分.do"}
        assert before_jobs | {Path(r.log_path).name} == {p.name for p in jobs_dir.iterdir()}

        # Second run: session file state, explicit cwd persistence, and no injected seed.
        r2, text2 = _run(sup, session_id=sid, file=str(second_path), mode="session", working_dir=str(work))
        assert r2.status == "succeeded" and r2.return_code == 0
        flat = _logical_text(text2)
        assert "DO_FILE_NUMBER_TWO" in flat
        assert "OWNER=changed_by_do" in flat
        assert "IN_MEMORY=3" in flat
        assert any(value in flat for value in _path_variants(work)), flat[-700:]
        assert "invalid syntax" not in flat.lower()
        assert "pwd off" not in flat
        # Neither .do seeded before its first runiform: two fresh runtimes with the same default RNG state agree.
        r3, text3 = _run(sup, mode="batch", file=str(second_path), working_dir=str(other))
        flat3 = _logical_text(text3)
        assert r3.status == "succeeded" and r3.return_code == 0
        assert "DO_FILE_NUMBER_TWO" in flat3
        assert "OWNER=" in flat3 and "OWNER=changed_by_do" not in flat3
        assert "IN_MEMORY=0" in flat3
        draw_values = re.findall(r"DRAW1=\s*([0-9.eE+-]+)", flat)
        draw_batch = re.findall(r"DRAW1=\s*([0-9.eE+-]+)", flat3)
        assert draw_values and draw_batch and draw_values[0] == draw_batch[0], (draw_values, draw_batch)
        assert draw_values[0] not in (".", "0")

        # Explicit user seeding is passed through verbatim; a wrapper seed would alter this value.
        seeded = scripts / "显式种子.do"
        seeded.write_bytes(b'set seed 424242\nnoisily display "EXPLICIT_SEED=" c(seed)\n')
        r_seed, text_seed = _run(sup, session_id=sid, file=str(seeded), working_dir=str(work))
        seed_output = _logical_text(text_seed)
        assert r_seed.status == "succeeded" and "EXPLICIT_SEED=" in seed_output
        assert f"EXPLICIT_SEED={initial_seed}" not in seed_output
        explicit_seed_match = re.search(r"EXPLICIT_SEED=(\S+)", seed_output)
        assert explicit_seed_match is not None
        explicit_seed = explicit_seed_match.group(1)
        r_seed2, text_seed2 = _run(sup, session_id=sid, file=str(seeded), working_dir=str(work))
        assert r_seed2.status == "succeeded"
        assert "set seed 424242" in text_seed2 and explicit_seed in _logical_text(text_seed2)
        r_seed3, text_seed3 = _run(sup, session_id=sid, code='noisily display "PRESEED_AFTER=" c(seed)\n')
        assert r_seed3.status == "succeeded" and f"PRESEED_AFTER={explicit_seed}" in _logical_text(text_seed3)

        r4, text4 = _run(
            sup,
            code='noisily display "BATCH_CWD[" c(pwd) "]"\nnoisily display "BATCH_N=" _N\n'
            'capture noisily confirm variable session_only\nnoisily display "BATCH_HAS_SESSION_VAR=" (_rc == 0)\n'
            'capture noisily display "BATCH_OWNER=$owner"\n'
            'capture mkdir made_by_batch\nnoisily display "MKDIR_RC=" _rc\n',
            mode="batch",
            working_dir=str(data_child),
        )
        flat4 = _logical_text(text4)
        assert r4.status == "succeeded" and r4.return_code == 0
        assert "BATCH_N=0" in flat4 and "BATCH_HAS_SESSION_VAR=0" in flat4
        assert "BATCH_OWNER=" in flat4 and "BATCH_OWNER=from_session" not in flat4
        assert "MKDIR_RC=0" in flat4
        assert (data_child / "made_by_batch").is_dir()
        assert not (work / "made_by_batch").exists()
        cwd_matches = re.findall(r"BATCH_CWD\[(.*?)\]", flat4)
        assert cwd_matches and cwd_matches[0] in _path_variants(data_child), cwd_matches  # type: ignore[arg-type]
        assert "r(" not in flat4

        # Batch with its own user log must not clobber the session user's log or the workbench job log.
        batch_log = work / "批次 用户.log"
        batch_script = scripts / "批次日志.do"
        batch_code = 'log using "' + batch_log.as_posix() + '", text replace\nnoisily display "BATCH_USER_LOG_中文"\nlog close\n'
        batch_script.write_bytes(batch_code.encode("utf-8"))
        original_user_log = user_log.read_bytes()
        r5, text5 = _run(sup, mode="batch", file=str(batch_script), working_dir=str(other))
        assert r5.status == "succeeded" and r5.return_code == 0
        assert batch_log.is_file() and "BATCH_USER_LOG_中文" in batch_log.read_text(encoding="utf-8", errors="replace")
        assert r5.log_path != str(batch_log)
        assert "BATCH_USER_LOG_中文" in text5
        assert user_log.read_bytes() == original_user_log
        for p, digest in hashes.items():
            assert hashlib.sha256(p.read_bytes()).hexdigest() == digest
        assert hashlib.sha256(batch_script.read_bytes()).hexdigest() == hashlib.sha256(batch_code.encode("utf-8")).hexdigest()

        # Session state remains exactly as the .do left it, including changed global but original data.
        r6, text6 = _run(
            sup,
            session_id=sid,
            code=(
                'noisily display "STILL_N=" _N\n'
                'noisily display "STILL_SECRET=" session_only[2]\n'
                'noisily display "STILL_OWNER=$owner"\n'
                'noisily display "STILL_CWD=" c(pwd)\n'
            ),
        )
        flat6 = _logical_text(text6)
        assert r6.status == "succeeded" and r6.return_code == 0
        assert "STILL_N=3" in flat6 and "STILL_SECRET=22" in flat6 and "STILL_OWNER=changed_by_do" in flat6
        still_cwd = re.search(r"STILL_CWD=([^\n]+)", flat6)
        assert still_cwd and still_cwd.group(1).strip() in _path_variants(work), flat6[-500:]

        # Inline cd is real persistent state through subsequent calls; code/do never rewrite cwd back.
        r7, text7 = _run(sup, session_id=sid, code=f'cd "{data_child.as_posix()}"\nnoisily display "INLINE_CD=" c(pwd)\n')
        assert r7.status == "succeeded"
        r8, text8 = _run(sup, session_id=sid, code='noisily display "PERSISTENT_CD=" c(pwd)\n')
        flat8 = _logical_text(text8)
        assert "r(" not in flat8 and any(value in flat8 for value in _path_variants(data_child)), flat8
        assert r8.status == "succeeded"
    finally:
        assert sup.session_close(sid).state == "closed"


def test_cancel_running_loop_is_terminal_prompt_and_isolated(workbench: dict[str, Any]) -> None:
    sup: Supervisor = workbench["supervisor"]
    a = sup.open_session(str(workbench["work"]))
    b = sup.open_session(str(workbench["work"]))
    sa, sb = a.session_id, b.session_id
    pa, pb = a.backends[0].pid, b.backends[0].pid
    assert pa != pb and _pid_alive(pa) and _pid_alive(pb)
    try:
        r, _ = _run(sup, session_id=sa, code='set obs 1\ngenerate double sentinel = 99\nquietly display "OK"\n')
        assert r.status == "succeeded"
        r, text = _run(sup, session_id=sb, code='noisily display "NEIGHBOR_READY"\n')
        assert r.status == "succeeded" and "NEIGHBOR_READY" in text

        loop = (
            "set more off\nset linesize 255\n"
            'noisily display "CANCEL_LOOP_BEGIN"\n'
            "local acc = 0\n"
            "forvalues i = 1/50000000 {\n"
            "    local acc = `acc' + `i'\n"
            "}\n"
            'noisily display "CANCELLED_LOOP_FINISHED `acc\'"\n'
        )
        r = sup.submit(mode="session", session_id=sa, code=loop, timeout=120, wait=0)
        target = r.job.job_id
        deadline = time.monotonic() + 15
        while sup.job_status(target).status != "running" and time.monotonic() < deadline:
            time.sleep(0.025)
        assert sup.job_status(target).status == "running"
        reached_loop = time.monotonic() + 15
        while "CANCEL_LOOP_BEGIN" not in _logical_text(sup.read_output(target).text) and time.monotonic() < reached_loop:
            time.sleep(0.025)
        assert "CANCEL_LOOP_BEGIN" in _logical_text(sup.read_output(target).text)
        assert "CANCELLED_LOOP_FINISHED" not in _logical_text(sup.read_output(target).text)

        queued = sup.submit(
            mode="session", session_id=sa, code='noisily display "QUEUED_SHOULD_NOT_COUNT"\n', timeout=20, wait=0
        ).job.job_id
        assert sup.job_status(queued).status == "queued"
        r, text = _run(sup, session_id=sb, code='noisily display "NEIGHBOR_WHILE_LOOP_RUNS"\n')
        assert r.status == "succeeded" and "NEIGHBOR_WHILE_LOOP_RUNS" in text
        assert _pid_alive(pb)

        started = time.monotonic()
        cancelled = sup.job_cancel(target)
        elapsed = time.monotonic() - started
        assert cancelled.status == "cancelled" and cancelled.return_code == 1
        assert cancelled.error and "break" in cancelled.error.lower()
        assert elapsed < 6.0
        final = sup.job_status(target)
        assert final.status == cancelled.status
        text_after = _read_to_end(sup, target)
        assert "CANCELLED_LOOP_FINISHED" not in text_after and "r(1)" in text_after

        queued_final = _wait_terminal(sup, queued, time.monotonic() + 15)
        assert queued_final.status == "succeeded", "after Stata's handled break the session should still be usable"
        assert "QUEUED_SHOULD_NOT_COUNT" in _logical_text(_read_to_end(sup, queued))
        # Real session state still exists after an interrupt handled by Stata's break.
        r, text = _run(sup, session_id=sa, code='noisily display "AFTER_BREAK=" sentinel[1]\n')
        assert r.status == "succeeded" and "AFTER_BREAK=99" in _logical_text(text)

        r, text = _run(sup, session_id=sb, code='noisily display "NEIGHBOR_AFTER_CANCEL"\n')
        assert r.status == "succeeded" and "NEIGHBOR_AFTER_CANCEL" in text
        assert _pid_alive(pb) and _runtime_pid(sup, sb) == pb
    finally:
        for sid in (sa, sb):
            closed = sup.session_close(sid)
            assert closed.state in {"closed", "lost"}
            assert sup.job_status(target).status in TERMINAL


def test_real_timeout_loses_old_session_and_new_session_recovers(workbench: dict[str, Any]) -> None:
    sup: Supervisor = workbench["supervisor"]
    a = sup.open_session(str(workbench["work"]))
    b = sup.open_session(str(workbench["work"]))
    sa, sb = a.session_id, b.session_id
    pb = b.backends[0].pid
    loop = (
        "set more off\nset linesize 255\n"
        'noisily display "TIMEOUT_LOOP_BEGIN"\n'
        "local acc = 0\n"
        "forvalues i = 1/50000000 {\n"
        "    local acc = `acc' + `i'\n"
        "}\n"
        'noisily display "TIMEOUT_LOOP_FINISHED `acc\'"\n'
    )
    try:
        r, text = _run(sup, session_id=sb, code='set obs 1\ngenerate double other_kept = 17\nnoisily display "B_READY"\n')
        assert r.status == "succeeded"
        started = time.monotonic()
        submitted = sup.submit(mode="session", session_id=sa, code=loop, timeout=0.7, wait=0)
        target = submitted.job.job_id
        view = _wait_terminal(sup, target, time.monotonic() + 12)
        elapsed = time.monotonic() - started
        assert view.status == "timed_out" and view.return_code is None
        assert view.error and "deadline" in view.error.lower() and "discarded" in view.error.lower()
        assert 0.69 <= elapsed < 8, elapsed
        old_state = sup.session_info(sa)
        assert old_state.state == "lost" and old_state.error
        _assert_pid_dead(a.backends[0].pid)
        text = _read_to_end(sup, target)
        assert "TIMEOUT_LOOP_BEGIN" in _logical_text(text) and "TIMEOUT_LOOP_FINISHED" not in _logical_text(text)
        with pytest.raises(SupervisorError):
            sup.submit(mode="session", session_id=sa, code='display "SHOULD_NOT_RUN"', timeout=10, wait=5)
        assert sup.session_info(sa).state == "lost"
        # Old runtime had time-sensitive output; it is not restarted implicitly and no late log appears.
        time.sleep(0.25)
        assert sup.job_status(target).status == "timed_out"
        assert "TIMEOUT_LOOP_FINISHED" not in _logical_text(_read_to_end(sup, target))
        # A live sibling was not collateral damage.
        r, text = _run(sup, session_id=sb, code='noisily display "OTHER_KEY=" other_kept[1]\n')
        assert r.status == "succeeded" and "OTHER_KEY=17" in _logical_text(text)
        assert _runtime_pid(sup, sb) == pb and _pid_alive(pb)
        fresh = sup.open_session(str(workbench["work"]))
        assert fresh.session_id not in {sa, sb} and fresh.state == "ready" and fresh.backends[0].pid != pb
        r, text = _run(sup, session_id=fresh.session_id, code='noisily display "NEW_SESSION_OK=" _N\n')
        assert r.status == "succeeded" and "NEW_SESSION_OK=0" in _logical_text(text)
        assert sup.session_close(fresh.session_id).state == "closed"
        _assert_pid_dead(fresh.backends[0].pid)
    finally:
        for sid in (sa, sb):
            closed = sup.session_close(sid)
            assert closed.state == "closed" or (sid == sa and closed.state == "lost")


def test_parallel_sessions_and_same_session_queue_return_only_their_own_results(workbench: dict[str, Any]) -> None:
    sup: Supervisor = workbench["supervisor"]
    sessions = [sup.open_session(str(workbench["work"])) for _ in range(3)]
    ids = [s.session_id for s in sessions]
    assert len({s.backends[0].pid for s in sessions}) == 3
    markers = {sid: f"SESSION_{i}_中文_TOKEN" for i, sid in enumerate(ids)}
    try:
        for i, sid in enumerate(ids):
            r, text = _run(
                sup,
                session_id=sid,
                code=(
                    f"set obs 1\n"
                    f"generate double owner_id = {i}\n"
                    f'quietly global token = "{markers[sid]}"\n'
                    f'noisily display "{markers[sid]}"\n'
                ),
            )
            assert r.status == "succeeded" and markers[sid] in _logical_text(text)

        # Submit simultaneously from separate client threads: each must get only its own output.
        pending: list[Any] = [None] * len(ids)
        errors: list[BaseException] = []

        def fire(i: int, sid: str) -> None:
            try:
                pending[i] = sup.submit(
                    mode="session",
                    session_id=sid,
                    code=(
                        f"set more off\n"
                        f"sleep {120 * (i + 1)}\n"
                        f"forvalues k = 1/120 {{\n"
                        f'    quietly display "."\n'
                        f"}}\n"
                        f'noisily display "PARALLEL_OK {markers[sid]} "\n'
                        f'noisily display "OWNER=" owner_id[1] " TOKEN=$token"\n'
                    ),
                    timeout=40,
                    wait=0,
                )
            except BaseException as exc:
                errors.append(exc)

        import threading

        threads = [threading.Thread(target=fire, args=(i, sid)) for i, sid in enumerate(ids)]
        started = time.monotonic()
        for t in threads:
            t.start()
        for t in threads:
            t.join(15)
        assert not errors and all(pending), (errors, pending)
        final_wait = time.monotonic() + 50
        views = [_wait_terminal(sup, p.job.job_id, final_wait) for p in pending]  # type: ignore[union-attr]
        texts = [_read_to_end(sup, p.job.job_id) for p in pending]  # type: ignore[union-attr]
        assert time.monotonic() - started < 45
        for i, (view, text) in enumerate(zip(views, texts, strict=True)):
            assert view.status == "succeeded" and view.return_code == 0, (view, text[-500:])
            assert view.session_id == ids[i] and view.job_id == pending[i].job.job_id
            flat = _logical_text(text)
            assert f"PARALLEL_OK {markers[ids[i]]}" in flat
            assert f"OWNER={i} TOKEN={markers[ids[i]]}" in flat
            for j, other in enumerate(ids):
                if j != i:
                    assert markers[other] not in flat
            assert "invalid syntax" not in flat.lower()

        # Same-session concurrency: one running job, several queued; each log belongs to its submitter.
        same: list[Any] = []
        for i in range(4):
            code = (
                f"set obs 1\n"
                f"generate double counter{i} = {i}\n"
                f"sleep {220 if i == 0 else 0}\n"
                f'noisily display "SAME_OK_{i} owner=" owner_id[1] " token=$token "\n'
                f'noisily display "SAME_COUNT={i}"\n'
            )
            same.append(sup.submit(mode="session", session_id=ids[0], code=code, timeout=30, wait=0))
        # They were issued before any finished; the first is running, the rest queued.
        statuses = [sup.job_status(r.job.job_id).status for r in same]
        assert statuses[0] == "running" and all(s == "queued" for s in statuses[1:]), statuses
        deadline = time.monotonic() + 30
        for i, r in enumerate(same):
            view, text = _observe(sup, r.job.job_id, timeout=max(1.0, deadline - time.monotonic()))
            assert view.status == "succeeded" and view.return_code == 0
            flat = _logical_text(text)
            assert f"SAME_OK_{i} owner=0 token={markers[ids[0]]}" in flat
            assert f"SAME_COUNT={i}" in flat
            for j in range(4):
                if j != i:
                    assert f"SAME_OK_{j} " not in flat and f"SAME_COUNT={j}" not in flat
        # Each job wrote a distinct real log file; no cross-job mixing.
        log_bytes = [Path(r.job.log_path).read_bytes() for r in same]
        assert len(set(log_bytes)) == 4
        assert all(f"SAME_OK_{i} ".encode() in b for i, b in enumerate(log_bytes))
        # The state after the queue: last inline job already observes earlier generated data.
        r, text = _run(sup, session_id=ids[0], code='noisily display "FINAL_COUNTER3=" counter3[1]\n')
        assert r.status == "succeeded" and "FINAL_COUNTER3=3" in _logical_text(text)
    finally:
        for sid in ids:
            closed = sup.session_close(sid)
            assert closed.state in {"closed", "lost"}
            if closed.backends:
                _assert_pid_dead(closed.backends[0].pid)


def test_close_releases_processes_and_log_handles_including_busy(workbench: dict[str, Any]) -> None:
    sup: Supervisor = workbench["supervisor"]
    idle = sup.open_session(str(workbench["work"]))
    busy = sup.open_session(str(workbench["work"]))
    pids = [s.backends[0].pid for s in (idle, busy)]
    try:
        r, _ = _run(sup, session_id=busy.session_id, code='quietly display "READY"\n')
        assert r.status == "succeeded"
        # Create a user-controlled log left open: closing must release Stata's handle on it.
        user_log = workbench["work"] / "关闭时 仍打开.log"
        r, text = _run(
            sup,
            session_id=idle.session_id,
            code=f'log using "{user_log.as_posix()}", text replace\nnoisily display "OPEN_LOG_中文"\n',
        )
        assert r.status == "succeeded"
        assert user_log.is_file() and "OPEN_LOG_中文" in user_log.read_text(encoding="utf-8", errors="replace")

        # A real long-running job on the busy session, then close while it runs.
        loopy = (
            "noisily display \"CLOSE_WHILE_BUSY\"\nlocal acc = 0\nforvalues i = 1/50000000 {\n    local acc = `acc' + `i'\n}\n"
        )
        running = sup.submit(mode="session", session_id=busy.session_id, code=loopy, timeout=120, wait=0).job.job_id
        deadline = time.monotonic() + 15
        while sup.job_status(running).status != "running" and time.monotonic() < deadline:
            time.sleep(0.025)
        assert sup.job_status(running).status == "running"

        started = time.monotonic()
        closed_idle = sup.session_close(idle.session_id)
        elapsed_idle = time.monotonic() - started
        assert closed_idle.state == "closed" and closed_idle.error == "Session closed."
        assert elapsed_idle < 15
        _assert_pid_dead(pids[0])
        # No process holds the user's log now: Windows allows rename/delete and append.
        freed = user_log.with_name("释放后 可重命名.log")
        os.replace(user_log, freed)
        with freed.open("ab") as handle:
            handle.write(b"after close\n")

        started = time.monotonic()
        closed_busy = sup.session_close(busy.session_id)
        elapsed_busy = time.monotonic() - started
        assert closed_busy.state == "closed", closed_busy
        assert elapsed_busy < 20, elapsed_busy
        _assert_pid_dead(pids[1])
        job = _wait_terminal(sup, running, time.monotonic() + 3)
        assert job.status in TERMINAL and job.status != "succeeded", job
        log_path = Path(job.log_path)
        job_text = _read_to_end(sup, running)
        assert "CLOSE_WHILE_BUSY" in _logical_text(job_text)
        os.replace(log_path, log_path.with_name("已释放 作业日志.log"))
        # Closing an already-closed session is idempotent and never starts a runtime.
        again = sup.session_close(busy.session_id)
        assert again.state == "closed" and not _pid_alive(pids[1])
        assert all(not _pid_alive(pid) for pid in pids)
    finally:
        sup.close()
    assert all(s.state in {"closed", "lost"} for s in sup.list_sessions())


def test_mcp_adapter_round_trip_and_structured_errors(workbench: dict[str, Any]) -> None:
    sup: Supervisor = workbench["supervisor"]
    settings = sup.settings
    mcp = build_server(sup, settings)

    async def call(name: str, arguments: dict[str, Any] | None = None) -> Any:
        result = await mcp.call_tool(name, arguments or {})
        # FastMCP returns (content_blocks, structured_dict) for typed results.
        if isinstance(result, tuple):
            return result[1]
        return result

    async def scenario() -> None:
        tools = {tool.name for tool in await mcp.list_tools()}
        assert {"session_open", "run_code", "run_file", "job_output", "job_status", "job_cancel", "session_close"} <= tools
        opened = await call("session_open", {"working_dir": str(workbench["work"])})
        if isinstance(opened, str):
            opened = json.loads(opened)
        sid = opened["session_id"]
        try:
            result = await call(
                "run_code",
                {
                    "code": 'set obs 1\ngenerate double via_mcp = 6 * 7\nnoisily display "MCP_中文_OK=" via_mcp[1]\n',
                    "session_id": sid,
                    "timeout": 20,
                    "wait_seconds": 20,
                },
            )
            assert result["job"]["status"] == "succeeded" and result["job"]["return_code"] == 0
            assert "MCP_中文_OK=42" in _logical_text(result["output"]["text"])
            assert result["output"]["eof"] is True
            jid = result["job"]["job_id"]
            again = await call("job_output", {"job_id": jid, "offset": 0, "max_bytes": 3})
            assert again["next_offset"] > 0 and again["next_offset"] <= 6
            assert "job_status" in tools
            full = await call("job_status", {"job_id": jid})
            assert full["status"] == "succeeded" and full["return_code"] == 0
            failing = await call("run_code", {"code": "assert 5 == 6\n", "session_id": sid, "timeout": 20, "wait_seconds": 20})
            assert failing["job"]["status"] == "stata_error" and failing["job"]["return_code"] == 9
            assert "assertion is false" in _logical_text(failing["output"]["text"])
        finally:
            closed = await call("session_close", {"session_id": sid})
            if isinstance(closed, str):
                closed = json.loads(closed)
            assert closed["state"] == "closed"
            _assert_pid_dead(opened["backends"][0]["pid"])

    asyncio.run(scenario())
