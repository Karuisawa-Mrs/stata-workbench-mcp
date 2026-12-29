# 短教程：从会话玩具数据到独立批处理与偏移日志

返回 [文档索引](../README.md) · [中文主 README](../../README.zh-CN.md) · [English README](../../README.md)

本教程只跑**合成玩具数据**，不接触真实研究数据。它是 MCP 工具用法演示，不是一次真实探针转录，也不保证所有 Stata 版本设置相同。请用 [配置指南](configuration.zh.md) 安装、启动服务并在客户端连好，再按下列步骤操作。

## 准备

设本地仓库在 `D:\path\to\stata-workbench-mcp`，已按推荐非 editable 方式安装并确认 `doctor` 的路径。创建演示目录 `D:\swm\demo`（真实路径自定），确保它位于 `SWM_ALLOWED_ROOTS`。用于本教程的服务进程环境例：

```powershell
$env:SWM_EDITION = 'mp'
$env:SWM_STATA_HOME = 'D:\path\to\your\Stata'
$env:SWM_PYSTATA_PATH = 'D:\path\to\your\Stata\utilities'
$env:SWM_DATA_DIR = 'D:\swm\data'
$env:SWM_ALLOWED_ROOTS = 'D:\swm\projects;D:\swm\demo'
& 'D:\path\to\stata-workbench-mcp\.venv\Scripts\stata-workbench.exe' serve --port 43217
```

DSH 使用 [mcp-manager 叠加模板](../../examples/dsh.swm.patch.yml) 连 `http://127.0.0.1:43217/mcp`，不要改现有插件和 4000 服务。其他客户端见 [通用 stdio 模板](../../examples/mcp.stdio.json)。以下 `<sid>`、`<job_id>`、`<batch_id>` 是占位符；实际工具调用由 MCP 客户端发出，下例的 JSON 是工具参数/返回结构，不是 PowerShell 命令。

## 1. 显式打开会话 `session_open`

调用 `session_open`：

```json
{"working_dir": "D:\\swm\\demo"}
```

返回 `SessionInfo`。从真实结果取 `session_id` 记为 `<sid>`；`state` 应为 `"ready"`，`backends` 有该 worker 的 `pid`、真实 `stata_version`、`edition`、`python`。如失败，查公开错误与运行时诊断路径（可能在本机 `SWM_DATA_DIR\logs`），不要假称会话已经打开。这里不会自动打开 `default` 会话；保存 ID 是调用方责任。

## 2. 在同一个会话生成、显示、保存玩具数据 `run_code`

`run_code` 的参数示例（把 `<sid>` 换成上一步真实 ID；`code` 的文本与 [examples/toy_session.do](../../examples/toy_session.do) 一致，`mode` 默认就是 `"session"`，但 `session_id` 无默认所以要显式写）：

```json
{
  "session_id": "<sid>",
  "mode": "session",
  "wait_seconds": 30,
  "code": "clear\nset obs 5\ngenerate int id = _n\ngenerate double treated = mod(id, 2)\ngenerate double income = 100 + 10 * id\ngenerate double score = 50 + 2 * treated + 0.25 * income\ndisplay \"SWM_TOY_SESSION rows=\" _N\nquietly summarize score\ndisplay \"SWM_TOY_SESSION score_mean=\" %8.2f r(mean)\nsave \"swm_session_toy.dta\", replace\n"
}
```

实际上客户端也可通过 MCP 工具参数把多行写成自然换行。这段 toys：

- 清空当前会话数据以防旧数据影响 `_N`；设 5 行并给 `id` 1–5；`treated` 在 0/1 交替；`income` 从 110 到 150；`score` 代入为：id 1→80.00，2→83.50，3→88.00，4→91.50，5→96.00，均值为 `83.70`，行数 `5`。`summarize` 的值域不会在这五个数上改变均值。
- `display` 将玩具标志、行数与均值打进原生日志；`save` 写入会话的当前工作目录。正常应创建 `D:\swm\demo\swm_session_toy.dta`（前提：你未在会话里先 `cd` 到别处；这里只新开会话并直接运行，所以用演示目录）。之后同目录有另一个批处理文件，二者文件名不同不互相覆盖。
- 返回 `RunResult`：`job.job_id` 是动态值，记作 `<job_id>`；`job.status` 若到终态正常是 `succeeded`，`return_code: 0`，`error: null`；若在 30 秒等待期内尚未结束，则可能 `queued`/`running`，不是成功。`output` 为初始片段，本身不是最终保证。若返回工具错误/未成功终态，先按日志排错，不要进入下一步假设保存成功。

可以调用 `job_status(job_id="<job_id>")` 直到终态；再用 `job_output(job_id="<job_id>", offset=0)` 查看回显。小玩具通常一片读完，若 `truncated: false, eof: true` 且 `status:"succeeded"` 就是终态日志完整。实际 `text`、`available` 和 ID 随 Stata 版本/环境可能不同，上面给出的数值来自玩具计算，不是日志实录。

## 3. 验证会话状态跨调用仍在（建议）

保持 `<sid>` 不变，再调用一次 `run_code`：

```json
{
  "session_id": "<sid>",
  "mode": "session",
  "code": "quietly count\ndisplay \"SWM_PERSISTS n=\" r(N)\n",
  "wait_seconds": 30
}
```

它不清数据，所以 `r(N)` 正常应为 5；这就是会话内存延续的含义，而不只是磁盘上存在 `.dta`。`r()` 是上一个 Stata 命令的返回结果，`quietly count` 后 `display` 要用 `r(N)`，不要让别的命令先覆盖它。这里是建议的用户校验步骤；实际验证范围与限制见[变更记录](../../CHANGELOG.md)。

如果此时报 `stata_error` 或终态未达到，先读该次新作业日志，不要沿用上次日志；如果需要新会话，重新 open、重新生成或 `use`，旧 `<sid>` 不可复用。

## 4. 独立批处理 `run_file`

先找到仓库示例 `.do` 的真实绝对路径，例如 `D:\path\to\stata-workbench-mcp\examples\toy_batch.do`。调 `run_file`，参数：

```json
{
  "file": "D:\\path\\to\\stata-workbench-mcp\\examples\\toy_batch.do",
  "mode": "batch",
  "working_dir": "D:\\swm\\demo",
  "wait_seconds": 0
}
```

注意不传 `session_id`。脚本 [examples/toy_batch.do](../../examples/toy_batch.do) 自己在全新 Stata 里 `clear`、生成同样的 5 行、`display "SWM_TOY_BATCH rows=" _N`、计算均值 `83.70`、`save "swm_batch_toy.dta", replace`。因此正常保存到 `D:\swm\demo\swm_batch_toy.dta`，不是单凭继承会话而得到数据；即使会话已关闭或包含不同数据，批处理独立运行也不受影响。若给批处理传 `session_id` 会被拒绝，别这么做。

返回 `RunResult`：因为 `wait_seconds: 0`，`output` 必为 `null`；`job.mode` 为 `"batch"`、`job.session_id: null`、`status` 会是 `queued` 或 `running` 或已经完成之一。取 `job.job_id` 记作 `<batch_id>`。这里的 fast toy 很可能在你第一次查询前就结束，但客户端不能凭极快就跳过分页/终态。

## 5. 查询终态并用 `job_output` 的 `next_offset` 读完整日志

先 `job_status(job_id="<batch_id>")`，若 `queued`/`running`，稍后再查。正常最终 `status: "succeeded"`、`return_code: 0`。若 `status: "stata_error"`，看 `error` 中真实 `r(n)` 并读日志定位失败命令；若是 `timed_out`/`worker_lost`/`failed` 等，按[工具与终态](tools.zh.md)处理，不把异常写成成功。

为演示分页，第一次刻意取小片（工具参数）：

```json
{"job_id": "<batch_id>", "offset": 0, "max_bytes": 256}
```

返回 `OutputSlice` 结构示意（仅结构；`text`、字节数、ID 等实际值非预设）：

```json
{
  "job_id": "<batch_id>",
  "status": "succeeded",
  "text": "first returned text slice",
  "next_offset": 0,
  "available": 0,
  "eof": false,
  "truncated": false,
  "return_code": 0,
  "error": null,
  "log_path": "path returned by your server"
}
```

读取规则：

- 若已经 `eof: true`，日志读完（同时确认终态是 `succeeded` 而非仅返回码 0）。若 `next_offset < available`，设置下一次工具参数 `offset` 为这次**返回的 `next_offset`**，仍用同一个 `<batch_id>`，不要手算字符宽度，不把 `<job_id>` 偏移带过来。反复直到 `eof: true`。默认 `max_bytes` 是 262,144 字节（256 KiB）；正常玩具日志较小，用默认很可能一片完整，小 `max_bytes=256` 或日志更大时才需多片。UTF-8 中文文本可能让每片实际字节略超请求；极小请求可能按解码边界多读，按返回值准。
- 若 `status` 仍 pending、没有更多已写日志，`eof:false` 且暂时不推进是正常的。查 `job_status` 或稍后重读该作业，不要忙等、不要因此断定 Stata 卡住，也不要仅由 `truncated:false` 判断最终完成。
- 若报 `offset` 超过日志大小（`offset > available`），从该作业 `offset=0` 重新开始。若日志已超资源上限，不影响 `job_output` 的分片读取；资源接口 `stata-workbench://jobs/<batch_id>/log` 返回整个快照且受 `SWM_MAX_LOG_BYTES` 约束，资源未实测时用分页工具最稳妥。

最后可再确认一次 `job_status` 终态与读取时一致；不要仅凭 `return_code==0` 或 `eof` 单独宣称成功。需要保存输出审计的，把实际文本自行写入你受控的脱敏/授权的产物目录；不要提交日志到公开仓库。

## 6. 收尾与失败恢复

调 `session_close(session_id="<sid>")`，必要时查看 `session_status`，以释放运行时资源与句柄。批处理在本次作业完成后已自行销毁运行时，不需要 `session_close`、也不能拿批处理作业 ID 当会话 ID。

| 发生了什么 | 下一步做什么 |
|---|---|
| `status: timed_out`，作业有明确的错误说明 | 原会话已被废止、报 `lost`；新建 `session_open`，重新 `use "swm_session_toy.dta", clear` 或重新生成、重新设随机种子和模型，再继续。 |
| `worker_lost`、服务在作业中重启 | 不复用旧 session ID；新会话，检查已落盘数据/文件是否可用，明确重提需要的工作。 |
| `job_cancel` 返回仍未结束 | 仅取消请求已发，继续查终态，等待宽限；若最终取消迫停，原会话 `lost`，同样重建。 |
| `stata_error` | 读完整日志定位错误命令和 `r(n)`；会话可能仍可用但状态可能部分改变，必要时 `clear`/重载/新开。 |
| `failed` 且报启动/基础设施问题 | 查错误、`doctor`、运行日志；不要给终态作业反复盲目重试，修环境后明确提交新作业/新会话。 |

想继续学习，读[配置全表](configuration.zh.md)、[工具与生命周期](tools.zh.md)、[排错](troubleshooting.zh.md)。本教程不使用真实数据、不证明任何未列明 Stata/Python 组合、也不提供绕过 Stata 授权的方法。
