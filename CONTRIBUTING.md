# Contributing to Stata Workbench MCP

Thank you for helping improve the project. v0.1.0 is an early public preview of an independent MIT implementation; see the [English README](README.md) and [changelog](CHANGELOG.md) for scope. Please keep issues and pull requests focused and respectful; do not include real research data, credentials, or license material in contributions (see [SECURITY.md](SECURITY.md)).

## Set up a local checkout

The tested Windows install route is non-editable, including under non-ASCII paths. With Python 3.11.15 available to `uv`, from the repository root:

```powershell
uv venv --python 3.11 .venv
uv pip install --python .venv\Scripts\python.exe --extra dev .
```

If `--extra dev` syntax is not accepted by your `uv pip` version, use `uv pip install --python .venv\Scripts\python.exe ".[dev]"` or install the project and its [pyproject.toml](pyproject.toml) `dev` extra separately. Normal dependency installation is preferred; do not use `--no-deps` unless you have consciously prepared the compatible dependencies. `uv sync` and `uv pip install -e .` are not recommended here: the maintainer observed a garbled editable `.pth` and failed import under the Chinese project path. Non-editable installation is the tested workaround; editable packaging is not claimed fixed. Running tools from an editable-style source setup using `PYTHONPATH=src` is only a development aid and should not be presented as validation of editable installs.

Project metadata declares Python `>=3.11,<3.14`. Current runtime belief rests on a Windows Stata 19.5 MP + Python 3.11.15 probe, not a compatibility matrix. For other Stata versions, editions, or platforms, describe the exact environment and evidence rather than generalizing.

## Architecture in one paragraph

- `src/stata_workbench_mcp/settings.py` loads environment configuration; `models.py` defines public result shapes.
- `server.py` is the MCP adapter, registered tools/resource, and loopback `/health`; `__main__.py` is the CLI for `serve`, `doctor`, and stdio `mcp`.
- `supervisor.py` owns job/session state, queueing, worker placement, cancellation, result classification, and log slicing. It never imports Stata/PyStata.
- `runtime.py` manages the isolated worker process and its local IPC; `worker.py` is the only module that initializes PyStata with the user's installation. Respect this boundary so unit tests can substitute fake workers without a native Stata dependency.

## Tests and checks

The declared development tools are `pytest`, `pytest-asyncio`, `ruff`, `mypy`, and `build`. The project defines the `stata` marker for tests requiring an installed Stata license and PyStata. Use ordinary pytest selection to keep unlicensed checks separate; do not strip or mislabel a test just to make a run green.

```powershell
& '.\.venv\Scripts\python.exe' -m pytest -q -m "not stata"
& '.\.venv\Scripts\python.exe' -m pytest -q -m stata
& '.\.venv\Scripts\python.exe' -m ruff check src tests
& '.\.venv\Scripts\python.exe' -m mypy src
```

At v0.1.0 on the maintainer's Windows machine (Stata 19.5 MP, Python 3.11.15), all 32 no-Stata protocol/state-machine tests and all 10 real-Stata integration tests passed; HTTP and stdio MCP end-to-end checks were also run. Do not claim real-Stata tests passed on a machine without licensed Stata/PyStata. The licensed suite is skipped unless `SWM_TEST_STATA_HOME` points to your Stata installation. GitHub-hosted CI runs the unlicensed tests across Python 3.11–3.13 on Windows and Linux; the optional self-hosted Stata job runs only on manual dispatch with `run_real_stata` enabled and a separately configured licensed runner and `SWM_TEST_STATA_HOME` repository variable. New tests must use synthetic data; never depend on licensed files in shared CI.

When changing lifecycle or observability code, add or update tests for the contract you touched: terminal versus pending status, success/error distinction, timeout/cancel grace, discarded sessions, batch isolation, malformed runtime events, state reload, byte-safe UTF-8 output, and resource size/aggregation behavior. Contribution checklists should reflect the changed behavior rather than promise already-passing gates.

## Pull requests and compatibility

- Keep changes small and explain the user-visible behavior and test evidence. Separate unrelated refactors from bug fixes or docs.
- Preserve the ten-tool/resource surface unless a feature deliberately extends it and updates README, guides, examples, types, and tests consistently. Do not silently add a default session, change return-code classification, or auto-restart terminal jobs.
- Tool descriptions are public documentation. If you change command echo, seeding, plotting, working-directory handling, or output encoding, update both the code wording and user guides.
- Keep Stata/PyStata optional at development time where possible: supervisor unit tests should not require a license; real-runtime checks belong behind the documented marker or clearly identified local probes. CI configuration is maintained by the project maintainer; documentation does not guarantee that any workflow runs Stata.
- No contribution may bundle Stata/PyStata binaries or license material, bypass license/activation controls, or claim universal Stata compatibility without evidence.
- Do not commit real `.dta`, `.do` research scripts, job logs, `state.json`, `.tmp-smoke`, caches, local virtualenvs, or secrets. The synthetic toy examples are intentional public fixtures. Avoid putting personal paths in tests or docs.
- Documentation is maintained in English ([README](README.md)) and Simplified Chinese ([README.zh-CN.md](README.zh-CN.md)); focused guides are currently Chinese. Keep relative links valid and change both front doors when behavior differs. State verification boundaries explicitly; do not convert a planned test into a passed claim.

## Maintainer release checklist

Lead/maintainer responsibilities: review the final source diff, run static/runtime/resource tests under the documented environment, check CI results, verify clean-environment non-editable installation, update [CHANGELOG](CHANGELOG.md) for the new version, and check public repository links and the security reporting route. Documentation contributors do not publish packages, create releases, or operate GitHub on the project's behalf. By contributing you agree that your original contribution is provided under the repository's [MIT License](LICENSE); do not contribute third-party copyrighted material without compatible permission.
