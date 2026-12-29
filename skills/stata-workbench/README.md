# Stata Workbench agent skill

Portable instructions for agents using this project's MCP. They live in this repository so they stay aligned with the tool contract, not inside Stata or in the server process. The skill is plain Markdown with YAML frontmatter; it needs no API key, executable or script to read.

| File | Purpose |
|---|---|
| `SKILL.md` | Always-loaded entry: choose session vs batch, interpret terminal status, poll and page logs, cancel/recover safely. |
| `references/api-and-recipes.md` | Parameter/result reference, UTF-8 byte cursor recipes and edge cases. |
| `references/economics-research.md` | Native project logs, provenance and safeguards when used with economics research skills or `dsh-econ-research`. |

## DSH

For a user-wide skill, copy this directory (not just `SKILL.md`) to `C:\Users\<you>\.dsh\skills\stata-workbench` (or `~/.dsh/skills/stata-workbench`), keeping `SKILL.md` and `references/` together. For one project, place it at `<project>/.dsh/skills/stata-workbench` or `<project>/.agents/skills/stata-workbench`. DSH discovers `<skill>/SKILL.md` under configured roots and watches them; in a running profile, load `stata-workbench` when the catalog lists it, or start a new session if your profile does not include the user filesystem root. Do not put it only under this repository's `skills/` and expect a different project's cwd to discover it automatically.

DSH combines the MCP's registered serverName with the operation: with `serverName: stata-workbench`, operations appear as `mcp__stata-workbench__server_info`, `...__session_open`, `...__run_code`, and so on. The exact catalog in the current session is authoritative. Do not load the skill just because Stata is discussed if the tools are not connected; its first instruction is to report that absence.

The repository's `examples/dsh.swm.patch.yml` is one way to attach the server. Do not change the user's existing profile manually to install this skill or the server; use supported DSH controls. Review the economics plugin's own skill separately when it is installed: it controls research truth files and User-Only decisions, not MCP transport.

## Other Harnesses and reuse

Place the directory in the Harness's standard personal or project skill location (for example an Agent Skills-compatible `~/.agents/skills/stata-workbench` if supported) and verify its catalog entry. Use the MCP tools as exposed by your client, mapping bare names like `run_code` to its namespace. Clients that only support tools can use these instructions; no resource subscription is required. Stdio is recommended for a harness-managed process; loopback HTTP is an alternative after starting the server. This skill never asks an agent to read credentials or install Stata.

## Maintenance

The contract source is `src/stata_workbench_mcp/server.py`, `models.py`, and `supervisor.py`; docs and live tool schemas must agree. Keep tool examples serverName-neutral except for clearly identified DSH examples. When a tool/parameter/status changes, update `SKILL.md` and the two references and verify against live schemas. Do not add hard-coded machine paths, secrets, licensed text or old `stata-mcp` operations as fallbacks. The skill was written for the verified v0.1.0 server contract; no runtime code or version change is implied by a skill-only edit.
