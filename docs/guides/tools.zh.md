# 工具、字段与作业生命周期

返回 [文档索引](../README.md) · [中文主 README](../../README.zh-CN.md) · [English README](../../README.md)

权威 schema 见 [models.py](../../src/stata_workbench_mcp/models.py)，注册与描述见 [server.py](../../src/stata_workbench_mcp/server.py)，状态机在 [supervisor.py](../../src/stata_workbench_mcp/supervisor.py)，真实返回码采集在 [worker.py](../../src/stata_workbench_mcp/worker.py)。本页说明当前 v0.1.0 **开发快照**的接口契约；实现已写不等于所有场景完成真实验收。

## 1. 十个工具和一个资源

| 工具 | 参数与默认值 | 返回/说明 |
|---|---|---|
| `server_info` | 无 | 字典：`name`、`version`、`protocol`、`backend`、`stata_version`（从已存在的会话后端取第一个非空值，否则 `null`）、`limits`（`max_sessions`、`max_workers`、`max_jobs_per_session`、`max_log_bytes`、`default_timeout`、`max_output_slice_bytes`）、`allowed_roots`、`capabilities`。不启动 Stata，不返回真实估算结果。能力：`persistent_sessions: true`、`batch: true`、`cancel: true`、`incremental_output: true`、`live_push_notifications: false`、`structured_estimates: false`、`graph_export: false`、`remote_auth: false`。 |
| `session_open` | `working_dir: str \| None = None` | 新建并启动独立运行时，返回 `SessionInfo`。`None` 用 `allowed_roots[0]`。目录必须存在且解析后位于允许根之下（含根本身），否则工具错误。成功通常 `state: "ready"`、`backends: [{epoch: 1, pid, stata_version, edition, python}]`；若失败，相关错误可能与运行时日志摘要一起返回，记录中的会话可能 `lost`。 |
| `session_list` | 无 | `list[SessionInfo]`，包含历史 `closed`/`lost`，不能因为仍列出就复用。 |
| `session_status` | `session_id: str` | 返回 `SessionInfo`，只读，不执行 Stata。未知 ID 是工具错误。 |
| `session_close` | `session_id: str` | 请求关闭，返回关闭过程观察到的 `SessionInfo`；可能仍 `closing`，应查 `session_status` 等其关闭。已 `closed`/`lost` 的关闭不复活。关闭取消队列和在途工作，可能让在途作业 `cancelled` 或 `worker_lost`，释放 worker 和文件句柄。 |
| `run_code` | `code: str`；`session_id: str \| None = None`；`mode: "session" \| "batch" = "session"`；`working_dir: str \| None = None`；`timeout: float \| None = None`；`wait_seconds: float = 10` | 提交内联 Stata 代码，返回 `RunResult`。默认 session 但**必须显式 `session_id`**；batch 不接受 `session_id`。空白或含 NUL 的代码被拒绝，UTF-8 字节数 >2 MiB 被拒绝（改用 `.do`）。保留原生命令回显/随机流，不自动注入 seed、不改写绘图或日志命令。 |
| `run_file` | `file: str`；`session_id: str \| None = None`；`mode: "session" \| "batch" = "batch"`；`working_dir: str \| None = None`；`timeout: float \| None = None`；`wait_seconds: float = 10`；`file_encoding: str = "utf-8"` | 服务端解析 `file` 为允许根内存在的 `.do`（后缀大小写不敏感）；按编码严格解码、去 UTF-8 BOM、拒绝 NUL，提交内容，返回 `RunResult`。batch 默认且禁止 `session_id`；会话模式需显式 `session_id`。不原地改 `.do`；会话显式回传目录时可能加 `capture cd` 前导。`file_encoding` 对 inline `code` 无效/被拒绝。建议 `gb18030`/`cp1252` 等仅在旧本地文件需要时用。 |
| `job_status` | `job_id: str` | 返回 `JobView`。不阻塞等待完成，不取消或重启。 |
| `job_output` | `job_id: str`；`offset: int = 0`；`max_bytes: int = 262144` | 从**字节**偏移读日志，返回 `OutputSlice`。`offset >= 0`，`0 < max_bytes <= 4194304`；无效参数/超出现有日志末尾/未知作业报错。 |
| `job_cancel` | `job_id: str` | 请求取消，最多等约 `SWM_CANCEL_GRACE + 1` 秒后返回快照 `JobView`，可能仍 pending；终态以之后查询为准。 |

**Resource**：`stata-workbench://jobs/{job_id}/log` 返回整份日志的 UTF-8 文本快照。源码先读取作业大小，超过 `SWM_MAX_LOG_BYTES` 时返回资源错误并建议 `job_output`；否则内部按 4 MiB 上限分片汇总，不消费未读到 EOF 的匆忙快照。这是快照而非订阅/推送；读取可能随写入增长，不要把它当原子冻结的终态证明。小/大/增长中的实时日志均应优先用 `job_output`。打包后的服务已通过 MCP 客户端在真实 Stata 终态作业上读取资源，返回文本与完整日志一致；如果客户端只支持工具或该资源失败，继续用 `job_output`，不据此声称 Stata 执行失败。

## 2. 请求校验与结果对象

`RunResult`:

```text
{
  "job": JobView,
  "output": OutputSlice | null
}
```

`JobView` 字段：

- `job_id`: 服务生成，如作业 `j-<12hex>`、会话 `s-<12hex>`；只是标识，不预设其格式做客户端解析。
- `mode`: `"session"` 或 `"batch"`；`session_id`: 批处理为 `null`，会话模式为关联 ID。
- `status`: 见状态表；`return_code`: 见返回码列，未到终态或强制终止/失联/超时等不受理真实码时为 `null`；`error`: 简短生命周期/异常说明或 `null`。
- `output_available`: 当前作业日志字节大小；`log_path`: 作业日志位置（可能 `null`，通常位于 `SWM_DATA_DIR/jobs`）。

`SessionInfo` 字段：`session_id`、`state`（`starting`/`ready`/`busy`/`closing`/`closed`/`lost`）、`created_at`（UTC ISO 字符串）、`working_dir`（字符串或 `null`）、`error`（字符串或 `null`）、`backends`（`RuntimeInfo` 列表，含 `epoch`、`pid`、`stata_version`、`edition`、`python`）。

校验/接纳工具错误：例如缺 session、批处理带 session、无许可目录、目录不存在、文件非 `.do`、编码解码失败、会话不存在/不可用、队列满。未知 `job_id` 等也报错。被接纳的作业不是必然成功；请检查返回的 `job.job_id` 和最终状态。

## 3. 会话和批处理：隔离、路径与串行

- **显式会话。** 先 `session_open`，保存返回 `session_id`。后续 `run_code`/`run_file` 显式 `mode:"session", session_id:<sid>`。没有 `default` 隐式选择，默认字段 `session_id=None` 会触发缺少显式会话的错误。Open 在达到活跃会话上限或 worker 初始化失败时返回错误；启动失败不能被算作 ready 会话。
- **同会话串行。** 作业按队列一次一个执行，`session.state` 会在队列繁忙时 `busy`，空闲 `ready`。一般不会交错执行你的估计命令。不同会话为不同进程，可受 `SWM_MAX_WORKERS` 限制并行；批处理也占该槽，不共用会话内存或日志。
- **批处理独立。** 提交 `run_code(..., mode="batch")` 或默认的 `run_file`；不传 `session_id`。当执行需要开始，批处理获取全局槽并创建新 worker，作业结束后销毁，不论成功/错误/取消/超时。脚本应自给自足，重新 `use` 需要的磁盘数据。没有隐式从会话继承数据、估计值、宏、标量或 Stata 工作目录。
- **工作目录。** 打开会话时决定注册目录（不传用第一允许根）。后续会话调用：`working_dir=None` 不注入 `cd`，你在会话中 `cd` 会保留在当前 Stata；指定与原目录相等时在脚本前加 `capture cd "<dir>"; if _rc error _rc`，不靠工具自动切到别处；不同目录直接拒绝。`cd` 报 `_rc` 会作为错误传出。批处理每次以当次 `working_dir` 启动，不传第一允许根，不自动使用 `.do` 所在目录。`file` 路径由服务端解析，相对它用服务端 cwd，建议绝对路径；批处理的 `working_dir` 与 `file` 的父目录可以不同。
- **路径不是沙箱。** `allowed_roots` 是 supervisor 对 `working_dir` 与 `file` 输入做的校验；`code` 和 do-file 中的 Stata 可自行访问根外文件、shell、网络。唯一受信本地用户的使用假设不可丢。

## 4. 等待与作业执行超限

1. `wait_seconds` 默认 10 秒，允许 `0 <= wait <= 600`。它仅控制当次 `run_code`/`run_file` 在返回前最多等待多久观察到作业完成；**不取消**不完成的工作。
2. `timeout` 不传则 `SWM_DEFAULT_TIMEOUT` 默认 600 秒。传入时必须 `0 < timeout <= 604800`；获准时记为单调时钟 deadline，排队和执行都消耗预算。
3. 返回的 `RunResult.job.status` 可以仍是 pending。调用方拿到 `job_id` 后，后续 `job_status` 或 `job_output` 独立观察，不需要保持某次 `run_*` 的调用连接。客户端超时/断开不是 `job_cancel`。
4. `wait_seconds > 0` 且等待返回时作业已经终态，`RunResult.output` 是当时从 0 开始的默认最多 256 KiB 初始片段；不保证完整输出。若 wait 为 0，服务没有初始片段，总是 `output: null`，即使作业已立刻结束；随后必须 `job_output`。不要把「有 output」当作终态或成功的信号。

## 5. 终态与 pending 完整表

`Terminal = succeeded | stata_error | cancelled | timed_out | worker_lost | failed`。`Pending = queued | running`。两者互斥，没有 `pending` 这个字面 status；本文的 pending 指后两者这一组非终态。未到终态时 `JobView.return_code` 与 `OutputSlice.return_code` 是 `null`。

| status | 终态？ | 条件/含义 | `return_code` | 会话/运行时后果 |
|---|---|---|---|---|
| `queued` | 否 | 已接纳、尚未执行；可能等槽或等会话前序作业。 | `null` | 未开始；可取消。 |
| `running` | 否 | 已派发/执行中；后续可转任一合适的终态。 | `null` | 可在同会话排队；不表示最终成功。 |
| `succeeded` | 是 | Stata 原生执行为零返回码，运行时未报告 fatal/捕获/协议内部错误。 | `0` | 会话通常可继续；批处理仍在该作业结束后销毁其 worker。分析含义由用户自己验证。 |
| `stata_error` | 是 | Stata 返回真实非零 `n`，`error` 是 `Stata returned r(n).`。日志保留诊断命令/错误。 | 整数 `n>0` | 通常不丢弃会话，但错误前的状态修改可能留存；检查后使用显式 `clear`/重载/新会话。批处理仍销毁。 |
| `cancelled` | 是 | 排队取消、原生执行中 break 后返回非零且确认取消，或宽限到期/控制通道持续不可用后强制取消。 | 排队或强制停止可为 `null`；协作中断是运行时回报的非零整数（预执行取消可为 1） | 排队取消/成功协作 break 通常不直接丢弃会话，数据可能部分更新；强制停止且宽限到期会先 lost。批处理任何取消都销毁 worker。 |
| `timed_out` | 是 | 单调时钟 deadline 到点，放弃作业并终止其 worker。 | `null` | **会话 `lost`，必须新开会话并重建内存状态。** 批处理只损失独立运行时。 |
| `worker_lost` | 是 | worker 崩溃/断联、无效码、乱序/畸形协议事件、命令通道消失或 supervisor 重启后此前未完成。 | `null` | **不重用会话或旧运行时。** 批处理保留的日志可能仍可读，但不会自动重跑。 |
| `failed` | 是 | 基础设施/运行时失败：启动失败、内部错误、致命输出捕获错误、supervisor 读写错误等。 | 一般 `null`；若运行时回报了真实整数且同时 fatal，为保留诊断可带该整数。 | `error` 是异常说明非正常 Stata 结果。有的 worker 会直接流失；查 `session_status`，不可用就开新会话。不自动重试。 |

### 判定规则（不要互相替代）

- **终态 status 才权威。** 成功需要 `status=="succeeded"`；不要只看 `return_code==0`，也不要用 `eof`、HTTP/工具调用完成、`/health.ok`、出现某个正常日志片段、`output != null` 或未抛错单独推断。相反，需要 Stata 真实错误时看终态 `stata_error` 与日志中的命令诊断，`r(n)` 是 Stata 返回码而不是一次性脚本进程 OS 退出码。批处理或工具内部失败不是 `stata_error`。
- **`error` 是摘要，非日志替代。** 例如 `Stata returned r(198).` 对应语法类错误码；具体出错命令要在日志中定位。报告可泄露路径/数据，按敏感性处理。
- **取消是请求。** 完成已写入时取消不会倒带。`job_cancel` 等待后仍可能 `running`/`queued`，必须查状态。若命令通道先消失可能终态 `worker_lost`；若宽限到点且取消仍在，supervisor 先废止会话再杀 worker，发布 `cancelled`。不是每个 `cancelled` 都意味着会话 destroyed，但**强制 cancelled 会话 `lost`；不放心时用 session_status 核实**。
- **超时/丢失之后只重建。** `timed_out`、`worker_lost` 发布前已终止旧 worker、会话标 `lost`；`session_list` 留历史可供审计但不是可继续用的句柄。再次对旧 ID 发命令会出错。应重新 `session_open`，`use` 已保存数据或重新计算/设随机种子/重设模型；不能只等一会再试旧内存。已保存的 `.dta`、导出表、图是你主动写的持久产物，不在自动恢复承诺中。
- **服务重启不恢复 Stata 内存。** 加载 `state.json` 后旧会话被标 `lost` 并带重启说明，未完成作业成 `worker_lost`，已终态保留其记录。旧日志如仍在可读；大日志和实时进度用 offsets。`state.json` 损坏时 supervisor 构造可给出错误与备份位置；不意味着可以从备份继续 Stata 内存。
- **终态无隐式重试、无静默重启。** 如果用户要重算，应明确新提交一个作业并理解副作用；不要仅重新读取旧 job 期待续跑。

## 6. 日志捕获和 `OutputSlice`

worker 仅在拥有自己授权的 Stata 的进程里导入 PyStata、调用 `config.init(edition, splash=False)`；通过低层同步 Stata 执行接口包含一个临时 do-file 来执行提交的多行代码。**每个作业设置 `set showcommand on`** 并捕获 `config.get_output()` 写入该作业 UTF-8 日志。保留显式命令回显及原生随机流；不自动 `set seed`、不改写绘图或用户自定义日志命令。内部临时 do-file 用于执行，不是改写用户 `.do` 磁盘文件。stderr/运行时诊断另存 `SWM_DATA_DIR/logs/runtime-*.log`，启动失败的 `error` 可能含末尾摘要。

`OutputSlice`：

| 字段 | 说明 |
|---|---|
| `job_id` | 所查询作业。 |
| `status` | 快照时刻状态，可能 pending/终态；以 `job_status` 终态为准。 |
| `text` | 本次从 `offset` 解出的文本，可能空。 |
| `next_offset` | 已消费到的字节偏移，下一个读取传它。 |
| `available` | 当次日志已有字节总数。 |
| `truncated` | `available - next_offset > 0`：本次结果后当前还有字节未返回；不等于任务失败或丢失。 |
| `eof` | `status in TERMINAL and next_offset >= available`。只有终态且读到当时末尾才真；不代替成功状态。 |
| `return_code`、`error`、`log_path` | 与作业相关的诊断/path，值可能 `null`。 |

分页算法（语言无关）：

```text
job_id = submitted.job.job_id
loop:
    view = job_status(job_id)
    if view.status is terminal: break
    wait a little or use your client's supported delay
# 初读或终态后完整审计都可从 0 开始
offset = 0
parts = []
loop:
    slice = job_output(job_id, offset=offset, max_bytes=262144)  # 256 KiB, may eat more bytes for whole UTF-8
    parts.append(slice.text)
    # job_output.status may be a fresher snapshot than view; terminal success is authoritative
    offset = slice.next_offset
    if slice.eof:
        if slice.status is terminal: break
    if slice.status is terminal and slice.next_offset < slice.available: continue  # catch up
    if slice.next_offset == offset_before and slice.status not terminal:
        later poll job_status; do not spin
text = "".join(parts)
assert terminal_status == "succeeded"  # only a success claim; check r(n)/log too
```

最后一行是伪代码不变量：哪怕 `eof` 为真，若 `stata_error` 或 `cancelled`，也不能把日志读全写成成功；不要从瞬时 `slice.status` 的冲突快照擅自改写终态。建议最后 `job_status` 配对确认同一个终态和 return_code。

### UTF-8、小 `max_bytes` 和偏移边界

- `offset` 和 `next_offset` 是 **UTF-8 原始日志字节位置**，不是 Python 字符下标。中文等字符多字节；不要拿 `len(text)` 相加。
- 当前实现为保持返回的文本是完整 UTF-8 字符，边界落在字符中间而尚有后续字节时，会继续读取到文本能正常解码（可能到可用日志末端）。所以一次实际返回的字节数可能略大于 `max_bytes`；默认 256 KiB 时通常只是很小边界补偿，若人为设 `max_bytes=1` 且后面是很长中文文本，读取可能一直增长到下一个可解码边界/当前可用末端，远大于 1。
- 无法解码的字节在解码时用替换字符显示，确保拉取能推进；不要把替换字符当成原 Stata 输出内容。
- pending 时写入可能尚未完整到字符边界；极小 `max_bytes` 可能返回空串和同一个 `next_offset`，等写入追加后再读；不要空转轮询。
- `offset > available` 是工具错误，重启该作业 `offset=0`，不存在“跳过未产生字节”保证。重复 `offset=0` 可以重读已有日志；不要一个作业的 offset 复用到另一个。
- 终态可以 `truncated: true`（未读完）、`eof: false`，继续读；终态可 `truncated:false,eof:true` 但仍 `stata_error`；pending 可以 `truncated:false,eof:false` 且 `text` 是全部目前输出，但不是最终结果。
- `SWM_MAX_JOBS` 修剪可能移除旧终态作业日志，长期审计需要自行保留经授权的产物。`SWM_MAX_LOG_BYTES` 控制整份资源门槛，不是 `job_output` 每片上限（4 MiB），也不是 Stata 会被杀掉的阈值。

## 7. 什么不做

不做远程鉴权/多租户、静默接管 `4000` 或任何其他服务、隐式 default 会话、批处理继承会话、终态自动重启、内存持久化、流式推送/订阅、结构化 `e()`/p-value 提取、自动图形导出或任意代码沙箱、免 Stata 的 CI 替代引擎。资源和配置的已实测范围见 [CHANGELOG](../../CHANGELOG.md)；不得把本指南的输入选项和设计说明包装成全版本实测认证。
