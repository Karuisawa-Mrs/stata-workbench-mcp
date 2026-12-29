"""The portable agent skill stays discoverable and linked to the workbench contract."""

from __future__ import annotations

import json
import re
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / "skills" / "stata-workbench"
TOOLS = {
    "server_info",
    "session_open",
    "session_list",
    "session_status",
    "session_close",
    "run_code",
    "run_file",
    "job_status",
    "job_output",
    "job_cancel",
}


def test_skill_frontmatter_and_resources_are_self_contained() -> None:
    entry = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    match = re.match(r"\A---\n(.*?)\n---\n", entry, re.S)
    assert match is not None
    headers = dict(line.split(": ", 1) for line in match.group(1).splitlines())
    assert headers["name"] == "stata-workbench"
    description = json.loads(headers["description"])
    assert 3 <= len(description) <= 500 and "Stata Workbench" in description
    assert set(headers) == {"name", "description", "version"}
    assert headers["version"] == "0.1.0"
    assert len(entry) <= 25000
    assert sorted(p.relative_to(SKILL).as_posix() for p in SKILL.rglob("*") if p.is_file()) == [
        "README.md",
        "SKILL.md",
        "references/api-and-recipes.md",
        "references/economics-research.md",
    ]
    for resource in SKILL.rglob("*.md"):
        for link in re.findall(r"\]\(([^)]+)\)", resource.read_text(encoding="utf-8")):
            if "://" in link:
                continue
            target = (resource.parent / link.split("#")[0]).resolve()
            assert target.is_relative_to(SKILL.resolve()) and target.exists(), (resource.name, link)


def test_skill_documents_each_operation_and_its_key_parameters() -> None:
    reference = (SKILL / "references" / "api-and-recipes.md").read_text(encoding="utf-8")
    for tool in TOOLS:
        assert f"| `{tool}` |" in reference, tool
    for parameter in ("session_id", "working_dir", "wait_seconds", "timeout", "file_encoding", "max_bytes", "next_offset"):
        assert f"`{parameter}" in reference, parameter
    entry = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    for status in ("succeeded", "stata_error", "cancelled", "timed_out", "worker_lost", "failed", "queued", "running"):
        assert f"`{status}`" in entry, status
    guidance_text = (entry + reference + SKILL.joinpath("references/economics-research.md").read_text(encoding="utf-8")).lower()
    for guidance in ("mcp__stata-workbench__", "no default session", "user-only"):
        assert guidance in guidance_text, guidance


def test_examples_do_not_advertise_old_stata_mcp_as_a_fallback() -> None:
    for resource in SKILL.rglob("*.md"):
        body = resource.read_text(encoding="utf-8")
        assert not re.search(r"mcp__stata-mcp__|stata_run_selection|stata_run_file|stata_session|localhost:4000", body), (
            resource.name
        )
