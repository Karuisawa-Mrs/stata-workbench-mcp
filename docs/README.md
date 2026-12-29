# Stata Workbench MCP documentation

Project homepage: **[English README](../README.md)** · **[简体中文 README](../README.zh-CN.md)**. Both READMEs are self-contained; the focused guides below are in Simplified Chinese and link to source paths for precise behavior. English client templates and Stata toy scripts are in [examples](../examples/README.md).

v0.1.0 is a public preview intended for local use. See the [verification record and limitations](../CHANGELOG.md); real-Stata checks are limited to Windows Stata 19.5 MP + Python 3.11. Stata/PyStata are user-supplied and licensed separately. Documentation never asks for license keys, passwords, tokens, or real research data.

| Guide | Use it for |
|---|---|
| [Configuration](guides/configuration.zh.md) | All fifteen `SWM_*` environment variables, defaults/ranges, `doctor`, startup, and portable client templates. |
| [Tools and lifecycle](guides/tools.zh.md) | Ten tools, one log resource, request/result fields, sessions versus batch, all six terminal statuses plus two pending states, cancellation and logs. |
| [Tutorial](guides/tutorial.zh.md) | Synthetic toy data: explicit `session_open`, `run_code` generate/display/save, isolated `run_file` batch, polling and `job_output` byte offsets. |
| [Troubleshooting](guides/troubleshooting.zh.md) | Local install/encoding pitfalls, PyStata/license-adjacent symptoms, `mcs`, timeouts, lost sessions, offsets and security-safe reporting. |

Related repository files: [Contributing](../CONTRIBUTING.md) · [Security](../SECURITY.md) · [Changelog](../CHANGELOG.md) · [MIT License](../LICENSE).

The in-repository links are relative so they work both locally and after publication. User-facing client examples contain placeholder Windows paths; replace them with real paths before use.
