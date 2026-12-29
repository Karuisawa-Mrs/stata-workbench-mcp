"""Command-line entry point for the local server and diagnostics."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import __version__


def doctor(settings) -> int:
    checks: list[dict] = []
    data = settings.data_dir
    try:
        data.mkdir(parents=True, exist_ok=True)
        probe = data / f".probe-{os.getpid()}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        checks.append({"check": "data_dir", "ok": True, "detail": str(data)})
    except OSError as exc:
        checks.append({"check": "data_dir", "ok": False, "detail": str(exc)})
    checks.append(
        {
            "check": "allowed_roots",
            "ok": bool(settings.allowed_roots) and all(p.is_dir() for p in settings.allowed_roots),
            "detail": [str(p) for p in settings.allowed_roots],
        }
    )
    home = settings.stata_home
    checks.append(
        {"check": "stata_home", "ok": bool(home and home.is_dir()), "detail": str(home) if home else "Set SWM_STATA_HOME"}
    )
    checks.append(
        {
            "check": "pystata",
            "ok": bool(settings.pystata_path and (settings.pystata_path / "pystata" / "config.py").is_file()),
            "detail": str(settings.pystata_path) if settings.pystata_path else "Set SWM_PYSTATA_PATH",
        }
    )
    py = settings.python or Path(sys.executable)
    checks.append({"check": "python", "ok": py.exists(), "detail": str(py)})
    import importlib.util

    checks.append(
        {
            "check": "psutil",
            "ok": importlib.util.find_spec("psutil") is not None,
            "detail": "runtime process supervision dependency",
        }
    )
    print(
        json.dumps({"ok": all(c["ok"] for c in checks), "version": __version__, "checks": checks}, indent=2, ensure_ascii=False)
    )
    return 0 if all(c["ok"] for c in checks) else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="stata-workbench", description="Supervised local Stata MCP server")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command")
    serve = sub.add_parser("serve", help="Start the local MCP server (default)")
    serve.add_argument("--transport", choices=["http", "stdio"], default="http")
    serve.add_argument("--port", type=int, default=43217)
    sub.add_parser("doctor", help="Check config paths without starting Stata")
    sub.add_parser("mcp", help="Run on stdio for MCP clients")
    args = parser.parse_args(argv)
    from .settings import Settings

    if args.command is None:
        args.command = "serve"
        args.transport = "http"
        args.port = 43217
    try:
        settings = Settings.from_env()
    except ValueError as exc:
        parser.error(str(exc))
    if args.command == "doctor":
        return doctor(settings)
    if args.command == "mcp" or getattr(args, "transport", None) == "stdio":
        if args.command == "serve" and args.port != 43217 and args.transport != "http":
            parser.error("--port is only valid with --transport http")
        from .server import build_server
        from .supervisor import Supervisor

        supervisor = Supervisor(settings)
        try:
            build_server(supervisor, settings).run(transport="stdio")
        finally:
            supervisor.close()
        return 0
    try:
        from .server import run_server

        run_server(settings, transport="streamable-http", port=args.port)
    except (OSError, ValueError) as exc:
        print(f"stata-workbench: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
