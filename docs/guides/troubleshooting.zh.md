# 排错指南

返回 [文档索引](../README.md) · [中文主 README](../../README.zh-CN.md) · [English README](../../README.md)

先分清哪一层出错：**本地安装 → 路径诊断 → 服务传输 → Stata 初始化 → Stata 作业执行 → 日志读取**。不要把所有错误都叫“Stata 挂了”，也不要把工具错误或 pending 写成成功终态。遇到疑似安全漏洞，按 [SECURITY.md](../../SECURITY.md) 私下报告，绝不附带真实数据、日志或凭据。

## 1. 安装与虚拟环境

| 现象 | 原因/处置 |
|---|---|
| 用默认 `python` 得到版本不符合、依赖怪异或包缺失 | 本机系统 Python 可能不是 3.11。显式 `uv venv --python 3.11 .venv` 并用 `uv pip install --python .venv\Scripts\python.exe .`；运行时调用该 `.venv` 的入口，不要混用全局解释器。 |
| `uv sync`/editable 安装后 `import stata_workbench_mcp` 失败 | 维护者在含中文的仓库路径实测 editable 生成的 `.pth` 乱码、import 失败。改用上面已实测的非 editable 本地构建安装，不要宣布 editable 已绕过。检查 `Scripts/python.exe` 与安装包指向同一环境。 |
| 干净环境用 `--no-deps` 后缺 `mcp`/`pydantic`/`psutil` | 该选项跳过了依赖解析，只适合依赖已单独确认完整的环境；正常安装应去掉它让项目解析依赖。不要靠 `PYTHONPATH` 把另一个环境的依赖乱拼。 |
| `pip install stata-workbench-mcp` 查找失败 | v0.1.0 尚未发布到 PyPI，应本地构建/安装；不需要把命令写得像公开包已可用。 |
| 入口命令不可识别但 exe 存在 | 直接 `& '.\.venv\Scripts\stata-workbench.exe'` 或激活 `.venv`；检查 `stata-workbench --version` 输出 `0.1.0`。两个等价入口是 `stata-workbench`、`stata-workbench-mcp`。 |

## 2. 路径设置、`doctor` 与 MCP 传输

| 现象 | 原因/处置 |
|---|---|
| `doctor` 的 `data_dir` 失败 | 数据目录不可建/不可写，或指向不能写的位置/文件。修目录权限或换私有本地 `SWM_DATA_DIR`，重开终端让变量生效。 |
| `allowed_roots` 失败 | 有允许根不存在。`SWM_ALLOWED_ROOTS` 用 Windows `;` 分隔，不是逗号；填真实存在的目录。漏设时默认是服务 cwd，可能不含你的演示目录。 |
| `stata_home` 提示 `Set SWM_STATA_HOME` | PATH 推断没找到或目录错。填 Stata 安装根目录，注意不是 worker Python 或 `.venv` 路径；不要拷贝别人的路径当真实环境。 |
| `pystata` 检查不到 `pystata/config.py` | 核对你的 Stata 授权版本是否安装/包含 PyStata、实际目录是否为 `utilities`；设置含 `pystata` 包的 `SWM_PYSTATA_PATH`。项目不提供一个保证所有版本都适用的目录推断，也不代装/绕过许可。 |
| `doctor` 全过但 `session_open` 仍失败 | 正常边界：doctor 不加载 Stata，也不验证 license。看 `session_open` 真实错误及 `SWM_DATA_DIR\logs\runtime-s-*.log` 的尾部诊断，核对 Stata、PyStata、edition 与 Python 的兼容安装。若导入/初始化时报 `mcs` 或平台模块缺失，通常是用户选择的 Stata/Python 组合或 PyStata 配置不兼容，需按 Stata 官方支持矩阵修正环境，不能关闭校验或用未授权组件硬绕；具体错误以真实日志为准。 |
| `python` 路径检查失败或 Python 3.11 之外的版本 | 显式 `SWM_PYTHON` 真实解释器（正常留空用服务自身），确保其能导入兼容 PyStata；不要声称 3.11 探针证明了 3.12/3.13 或所有 Stata 版本。 |
| 客户端里 `%SWM_STATA_HOME%`、`$VAR` 或 `${VAR}` 全是原样/路径不存在 | JSON/YAML 路径是普通值，不保证被展开；填实际绝对路径，JSON 用 `\\`。stdio 客户端可能只继承白名单环境，把 `SWM_*` 都放到它的 `env`，不要依赖另一个 PowerShell 的 `$env:`。 |
| DSH 或客户端连不到、改坏其他插件 | HTTP 要先单独启动本项目 `serve` 且 URL 是 `http://127.0.0.1:43217/mcp`，不是 `/health`；stdio 是客户端拉起的 `command`+`args:["mcp"]`，不是访问 URL。DSH 用新增 server 的叠加片段，不要整份替换 `servers`、不要碰现有插件和其他端口（如 `4000`）；若已有服务占原配置端口，由你选择空闲端口并只新增自己的 URL。上述 DSH YAML 是新增服务器的叠加片段，未在当前 DSH profile 中实际装载联调；请按你的 DSH 版本核对语法并填入真实绝对路径。 |

## 3. 启动、健康检查、会话与队列

| 现象 | 原因/处置 |
|---|---|
| `/health` 返回 `ok:true` 但会话起不来 | `/health.ok` 只说明服务在运行且未关闭；不检查 Stata/license。`server_info.stata_version` 初次也可能 `null`，只有已有会话报告版本后才有值。看真实初始化错误和运行日志。 |
| `serve` 提示端口无法绑定或参数不合法 | 端口仅支持 1024–65535；换空闲本机端口并更新客户端 URL，不暴露到外网。`mcp`/stdio 不要加 `--port` 或 `serve --port`；`serve --transport http` 是 HTTP 默认。 |
| `session_id is required for session mode` | 没有隐式 `default` 会话。`run_code` 默认 `session`，要显式 `session_open`，保存返回 ID 并传回；独立脚本可显式 `mode:"batch"`。 |
| `session_id is not valid in batch mode` | 批处理独立，不继承会话，不要传 `session_id`；它只以自己的 `working_dir` 启动新 Stata。 |
| `Path is outside SWM_ALLOWED_ROOTS` / `Working directory does not exist` | 检查允许根的绝对规范路径，文件/目录真实存在，所需演示、数据、输出路径被正确设置。`run_file.file` 本身也必须位于允许根，相对 `file` 按服务 cwd 解析，优先绝对路径；批处理不自动 cd 到文件父目录。`allowed_roots` 只是入口校验，不是 Stata shell 沙箱。 |
| 同一会话传新 `working_dir` 被拒 | 会话目录固定于 open；省略保留当前 `cd`，相同目录才允许重置，不同目录开新会话。批处理每任务可另选目录。 |
| `Session limit reached` / `queue is full` | 对应 `SWM_MAX_SESSIONS` 或 `SWM_MAX_JOBS_PER_SESSION`。适当关闭空闲会话或减少在途队列；不要无限提高配置期待更多资源。全局执行槽还受 `SWM_MAX_WORKERS` 及机器资源约束。 |
| 长时间 `queued` 或 `running` | 可能等执行槽/前序会话作业/Stata 计算，不是已成功。用 `job_status` 判断 pending 终态，按需查已有日志。`wait_seconds` 只是单次调用观察等待，过期不取消作业；`timeout` 是作业期限（默认 600 秒，排队也计时）。需要中止可 `job_cancel`，但它只是请求。 |

## 4. Stata 作业的错误、取消、超时、丢失

| 状态/现象 | 处置 |
|---|---|
| 作业终态 `stata_error`，`error: Stata returned r(n).` | 这是真实非零 Stata 返回码，非交接失败。从 `job_output` 完整读日志定位失败命令及诊断；`r(198)` 一类提示查语法/参数，但以真实信息为准，不凭码猜。修代码/数据后显式重提。普通 Stata 错一般保留会话，但出错前状态可能已部分变化，必要时 `clear`/重新载入/开新会话。 |
| `status: failed`，`error` 是 runtime 启动/捕获/协议/I/O 异常 | 是生命周期/基础设施问题，不是正常 Stata `r(n)`；查看完整 error 和运行日志。已终态不自动重试。根据 `session_status` 是否可用决定继续或新开会话，并修环境。 |
| `job_cancel` 返回 `cancelled`，但不知道会话是否仍可用 | 排队取消和 Stata 协作 break 通常不销毁会话；宽限期到期或控制通道一直不可用而强制取消会停 worker 并标记会话 `lost`。检查 `session_status(session_id)`；若 `lost`，必须新建会话、重新载入数据和设置。即便未丢失，取消可能留在部分执行状态。 |
| `job_cancel` 返回时还是 `queued`/`running` | 当前快照尚未终态，取消是请求不是同步完成证明；等会再查 `job_status`，已胜出的成功/错误结果不会被改写。 |
| `timed_out` | deadline 到点后 worker 停掉、状态发布前会话已废。旧内存可能含部分副作用，不能继续用；不要增加等待后复用旧 ID。新会话，从保存文件重新载入或重新生成，明确重新提交工作。批处理超时只丢独立运行时。 |
| `worker_lost`（崩溃、EOF、断联、重启后未完成、非法返回码/乱序事件等） | 状态不可信，旧会话无复用价值。`session_list` 里旧记录用于追踪而非恢复；新建会话。检查 `error` 与已存在日志，可能只含已完成前缀；用 `job_output` 验证是否到达终态和 `eof`。 |
| pending 时日志读到 `eof:false` 或空片段 | 这不是失败也不是完成；等更多输出或检查状态。不要只凭 `return_code` 字段（pending 是 null）或客户端调用成功下结论。 |
| 终端 `0` 退出但结果不对 | 成功终态只意味着 Stata 返回 0。检查你的 Stata 脚本、估计设定、保存文件、随机种子、样本/路径与警告；项目不会自动注入 seed 或审查计量正确性。 |

## 5. 日志、编码和偏移

| 现象 | 处置 |
|---|---|
| `offset is beyond current log size` / `offset must be >= 0 and max_bytes between 1 and 4194304` | 只传同作业实测的 `next_offset`，别把字符数/别的作业偏移/猜测绝对量传入；`max_bytes` 在 1–4194304（4 MiB）内。偏移超末端的作业从 `offset=0` 重读。 |
| 中文被拆、乱码或 `next_offset` 不是你想的字符数 | offsets 是字节；用返回 `next_offset`。默认读取 256 KiB。为不破坏多字节字符，极小 `max_bytes` 可能让一片比请求更大甚至报空片段；不足以完整字符时等追加再读，不是卡死。解码不可恢复的字节按替换字符显示，不意味着原始数据内容可还原。 |
| 只看到 `RunResult.output` 一部分 / `wait_seconds=0` 时 `output` 为 null | 初始 output 不是完整保证，0 秒等待不取初始片段。拿 `job_id` 调 `job_output`，终态且分页读完 `eof:true` 才完成日志读取。 |
| 资源 URI 读取整份日志报错或未成功 | 资源受 `SWM_MAX_LOG_BYTES`（默认 64 MiB）门槛；超限它建议 offsets。未完成/增长/大日志优先 `job_output`；聚合路径已修但尚未由独立资源探针确认，不把资源失败当 Stata 失败。 |
| 很久后再查旧 job 报未知 | `SWM_MAX_JOBS` 保留上限会修剪最旧终态记录和日志；服务目录可能更换/重启保留旧记录但无内存。需长期审计就自己把已完成日志安全归档，不依赖服务永久保存。 |
| 日志像乱码或含意外系统信息 | 检查 `file_encoding`（仅影响读取 `.do` 输入文件；默认 utf-8，旧文件可能 gb18030/cp1252），日志本身捕获为 UTF-8，但 Stata 自身编码/系统 locale 也可能影响原生文本。内部错误和路径可能含敏感信息，别直接发公开 issue。 |

## 6. 安全与求援提醒

- Stata/PyStata/许可和 Python 兼容问题请按 StataCorp 自己授权渠道处理；本项目没有绕过许可、捆绑安装或保证任意版本的功能。
- `allowed_roots`、stdio、环回 HTTP 都不是代码沙箱；不要为了“能跑”开放公网、关闭 DNS 重绑保护或执行不受信任脚本。没有远程认证和租户隔离，仅单机可信用户使用。
- 请求帮助时提供版本快照、脱敏后的错误、合成数据复现与真实终态；附日志前清除本地路径、用户名、数据值、估计内容、凭据、许可证材料和任何真实研究信息。绝不提交真实 `.dta`/`.do` 研究脚本、日志或 `state.json`。
- 漏洞走私密 advisory；普通可复现 bug 可走仓库 issue 模板（如已提供）并先去敏。不要声称有未配置的邮箱、快速响应、赏金或安全认证。
