# Stata in empirical economics and reproducible research

Use [SKILL.md](../SKILL.md) for the MCP contract. This note covers interactions with common research workflows, especially when `dsh-econ-research` or general `econ-*` skills are also loaded. Those skills direct **what** econometric evidence to collect and how to write it; the workbench changes **how** Stata is executed. Do not infer research approval from successful execution.

## Scripts, seeds and provenance

- Keep real analysis in a project-owned `.do`, not only in an ephemeral inline call. The workbench executes the file's decoded contents without modifying it. Its job capture is a server-owned record under the service data directory, not an automatic output in your paper project.
- If the research requires a project log, open it explicitly in the script with native Stata `log using`, use a unique name you own, and close only that named log. Do not use `capture log close _all` in a sub-script: it may close a parent or third-party command's log. The workbench's independent job capture is not the script's own log and cannot be mistaken for a user-owned log handle.
- Set the seed explicitly (for example `set seed 242424` before random draws) and record it in your own script when reproducible sampling matters. The workbench deliberately does not inject seeds. Native results still depend on data, code, Stata version/packages, and random streams.
- Save derived data/tables into the project's designated derived/results directory; never overwrite frozen inputs or adopted tables by convenience. Batch isolation protects memory, not your file system. Two commits of the same job or retries can still overwrite files with the same path.
- Completion means both layers: the execution result is terminal `succeeded`, and the intended output artifact was produced by that run. Check file existence, nonempty relevant content, expected sample/iteration output and observed coefficients. Text in the log can echo user statements and therefore is not by itself execution proof.

## DSH economics research workbench (`dsh-econ-research` when installed)

Keep the plugin's own gates and User-Only boundaries intact:

- A researcher exclusively approves topics, design conventions, stages, plans, adoption/mainline decisions. A tool call that runs successfully cannot self-approve or update protected truth files directly. Register only allowed pending candidates through the relevant native tool when requested.
- `econ_experiment_log` typically requires real project-relative `scriptPath` and `logPath` files plus observed coefficient/sample details. The server's job log path may be on another drive or outside that project. It is legitimate diagnostic evidence, but cannot satisfy a provenance gate that explicitly requires a project file. Write and archive the project log from your own script; use a path actually inside that project. Do not silently copy/rename server logs to game provenance or claim an external log was produced inside the project.
- Distinguish the job's authoritative `run_code`/`run_file` outcome from a downstream restatement: `econ_experiment_log` registration succeeds only when its script/log files exist and pass its validation. Conversely, registration is not proof of estimation success; it should be consistent with the observed terminal `succeeded` job and actual saved outputs. If the plugin reports stale `econMcpInstalled` or an unavailable old-name tool, report the merge/version mismatch to the maintainer rather than calling the old server to bypass it.
- The plugin may also provide independent Python fixed-effects fits. Those are not calls to this MCP and do not inherit a session's Stata memory. Do not label a Python fit as Stata output. Use Stata MCP when the specified estimator/package is native Stata or existing Stata session memory is required.
- Claim only what was observed for this environment. The workbench returns unstructured native text and `return_code`; exporting model matrices with native `esttab`, `outreg2`, `putexcel`/other installed commands or saved matrices is the script's responsibility. Do not fabricate structured `e()` objects, graph files or diagnostics the tools did not return. Check community command availability; never silently install packages or change licenses during an estimation run.

## General econometric discipline that still applies

The common `econ-toolchain-estimation` skill and phase skills own estimator and reporting methodology. These parts are independent of transport and remain in force:

- Decide estimand, specification, fixed effects/clustering and sample rules before interpreting output; inspect data cleaning and missingness; keep descriptive and regression outputs on the same data pipeline when consistency is required.
- Distinguish an estimation completing from a claim being supported. Diagnostics, identification, multiple testing, robustness and paper reporting gates cannot be waived because an MCP call returned `succeeded`.
- Error codes and logs have separate roles. Stata's `return_code` and terminal state are authoritative for execution. Native logs may embed harmless "not found" messages, source-code echoes, or `capture` output; a plain text search for "error" is not a status classifier. For a failed native job, the runtime's `stata_error` and `return_code` are authoritative, and captured diagnostics explain it. Some errors are catchable with `capture` and deliberately do not fail the job; inspect `_rc` and domain validity.
- Statistics and outputs may differ across Stata releases, editions and installed packages. The workbench's verified environment does not establish the same features on another installation. Report actual version/edition where materially relevant; do not assume undocumented packages or GPU/runtime support.
- For survival/reportability, retain the precise code, input identity, seed and outputs that actually produced a reported number. A pending or failed job is not provenance; a successful job is not a substitute for checking the reported number.

## Path and text handling

- Absolute paths should account for allowed roots and current project location. Use forward-slash Stata paths or properly quoted Windows paths, especially with spaces or non-ASCII names. The MCP returns captured UTF-8 text; read it at byte offsets if a preview is truncated or contains CJK/emoji.
- `file_encoding` is the source `.do` file's encoding, not an instruction to convert datasets or all outputs. Modern UTF-8 is default. For legacy GB18030 sources specify that explicitly and verify the generated project log encoding/consumer compatibility; never silently replace corrupted diagnostics.
- Consequences of timeout or forced cancellation may include partial files. Inspect and quarantine/recompute derived artifacts on a deliberate rerun; never treat partial lines as complete observations or silently merge outputs from two attempts.
