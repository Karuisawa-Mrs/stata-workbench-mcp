# Stata Workbench MCP

**在本地、受监督地运行 Stata，并把每一次分析变成一个可观察、可核对的作业。**

Stata Workbench MCP 是一个通过[模型上下文协议（MCP）](https://modelcontextprotocol.io/)为本地 MCP 客户端提供 Stata 执行能力的小型服务。它有两种工作方式：显式打开一个**持久会话**，在同一份 Stata 内存状态上连续做分析；或者把一份自包含的 `.do` 文件交给**独立批处理**，在一个全新的 Stata 进程中跑完即回收。每次获准提交的工作都会得到一个 `job_id`，可以用终态、真实返回码和按字节分页读取的 UTF-8 日志来核验结果。

本项目是**独立编写的 MIT 许可新实现**，初始作者为 [Karuisawa-Mrs](https://github.com/Karuisawa-Mrs)。它不是 StataCorp 的官方产品，与 StataCorp 没有关联，也未获其背书。公开仓库：[Karuisawa-Mrs/stata-workbench-mcp](https://github.com/Karuisawa-Mrs/stata-workbench-mcp)。

[English README](README.md) · [参与贡献](CONTRIBUTING.md) · [安全策略](SECURITY.md) · [变更记录](CHANGELOG.md) · [MIT 许可证](LICENSE)

> **v0.1.0 公开预览版（2026-12-29）。** 从源码或本地构建的 wheel 安装使用；**尚未发布到 PyPI**。在 Windows + Stata 19.5 MP + Python 3.11.15 上，32 项协议与状态机测试、10 项真实 Stata 集成测试全部通过，打包后的服务也已通过 HTTP 与 stdio MCP 客户端实测。其他 Stata 版本、edition、Python 版本与操作系统未验证。验证证据和剩余限制见[变更记录](CHANGELOG.md)。

## 1. 你需要自己准备什么

- **一套你有权使用、并且启用了 PyStata 的 Stata 安装。** 本项目不捆绑、不代装、不出售 Stata、PyStata 或任何许可证，也不绕过许可、激活、订阅或授权检查。你必须按自己的 Stata 许可和 StataCorp 的官方说明，自行安装授权并确认所用的 Stata/Python 组合受支持。
- **Python `>=3.11,<3.14`**：这是 [pyproject.toml](pyproject.toml) 的包元数据范围。**当前实测只有 Windows + Stata 19.5 MP + Python 3.11.15 探针**；没有证据说明 3.12、3.13、其他 Stata 版本、其他 edition 或 Linux/macOS 同样可用。`SWM_EDITION` 接受 `mp`、`se`、`be` 只是程序输入选项，不是兼容性保证。项目无法宣称“支持所有 Stata 版本”。
- **本仓库的本地检出目录。** 核心 Python 依赖由打包元数据管理，直接依赖是 `mcp`、`pydantic` 和 `psutil`。利用 `doctor` 和首次 `session_open`/批处理可以尽早暴露环境问题，但这不能代替你对自己 Stata 许可与安装的判断。

### 本机验证边界（不要把探针当作全面验收）

维护者在 Windows 上以 Stata **19.5 MP + Python 3.11** 做过探针：Python 可导入 PyStata，运行时能在隔离子进程中启动并回报真实 Stata 版本/edition 信息，成功与 Stata 错误会按其原始返回码区分，而且一个会话的数据和状态可以跨调用存活。维护者还实测了 Windows 含中文的安装路径下的**非 editable** 本地构建安装：干净虚拟环境装好 wheel 后 `stata-workbench --version` 输出 `0.1.0` 且 import 正常；该干净环境的 wheel 安装用 `--no-deps` 是因为依赖已在原环境测试，正常安装会解析依赖。最终本地验收中，**32 项协议与状态机测试、10 项真实 Stata 集成测试全部通过**；打包后的服务也通过 HTTP 与 stdio 两种 MCP 客户端完成了会话、成功/错误、取消、中断后重建、UTF-8 分片与终态作业资源读取。**这只是本机环境的兼容性证据**：其他 Stata 版本、其他 edition、其他 Python 版本或其余操作系统未验证；未在平台 CI 上运行真实 Stata。

## 2. 在 Windows 上安装（从本地源码，非 editable）

打开 PowerShell，进入你克隆或获得的仓库目录，将下例的 `D:\path\to\stata-workbench-mcp` 换成真实绝对路径。项目路径可以含中文，但**不要把 editable 安装当作当前推荐方式**。

```powershell
Set-Location 'D:\path\to\stata-workbench-mcp'
uv venv --python 3.11 .venv
uv pip install --python .venv\Scripts\python.exe .
```

- 上述命令已由维护者在这台机器上实测：`uv venv --python 3.11 .venv` 后，`uv pip install --python .venv\Scripts\python.exe .` 构建并安装了**非 editable 的本地 wheel**。显式 `--python` 指定虚拟环境解释器，避免 `uv pip` 误选别的 Python（本项目默认 `python` 可能不是 3.11）。
- **`uv sync`、`uv sync --python 3.11` 或 `uv pip install -e .` 不推荐作为当前安装路径。** 维护者在含中文的项目路径下实测 editable 安装生成了乱码的 `.pth`，结果是 `editable import` 失败。非 editable 的本地安装是目前已实测可用的办法；没有宣称 editable 的编码问题已经修复，也没有在干净环境逐一实测 `uv sync` 或 editable。
- 需要开发工具（`pytest`、`pytest-asyncio`、`ruff`、`mypy`、`build`、`hatchling`）时可额外安装 `dev` extra，例如 `uv pip install --python .venv\Scripts\python.exe ".[dev]"`。这是按标准打包声明给出的开发安装命令，干净环境验收由维护者决定，不代表所有测试已验证。
- 若已有单独构建的本地 wheel，可在确认依赖已齐全时安装该 wheel，或正常解析依赖安装。**不要**把 `--no-deps` 当作通用安装步骤。
- 安装后有两个等价的控制台入口：`stata-workbench` 与 `stata-workbench-mcp`。激活 `.venv` 后可直接调用 `stata-workbench`；不想激活时，直接用 `& '.\.venv\Scripts\stata-workbench.exe' ...`。下面统一用后者。
- 开发源码时也可以把 `src` 放入 `PYTHONPATH` 后调用 `.venv\Scripts\python.exe -m stata_workbench_mcp ...`；这帮助开发者在 editable 不可用时读源码，**不是** editable 已解决的证明。

确认入口可用：

```powershell
& '.\.venv\Scripts\stata-workbench.exe' --version
# 应输出 0.1.0
& '.\.venv\Scripts\stata-workbench.exe' --help
```

## 3. 配置环境、启动服务与健康检查

配置只通过进程环境变量提供，由 [settings.py](src/stata_workbench_mcp/settings.py) 的 `Settings.from_env()` 在启动时读取。建议为本地工作建一个专用演示目录，例如 `D:\swm\demo`，让 `SWM_ALLOWED_ROOTS` 包含它。下式中的 Stata、数据与演示目录全是占位路径，请替换成你机器上的真实位置：

```powershell
$env:SWM_EDITION = 'mp'
$env:SWM_STATA_HOME = 'D:\path\to\your\Stata'
$env:SWM_PYSTATA_PATH = 'D:\path\to\your\Stata\utilities'
$env:SWM_DATA_DIR = 'D:\swm\data'
$env:SWM_ALLOWED_ROOTS = 'D:\swm\projects;D:\swm\demo'
New-Item -ItemType Directory -Force -Path 'D:\swm\demo','D:\swm\data' | Out-Null
& '.\.venv\Scripts\stata-workbench.exe' doctor
& '.\.venv\Scripts\stata-workbench.exe' serve --port 43217
```

- `SWM_STATA_HOME` 指向 Stata 安装根目录；`SWM_PYSTATA_PATH` 指向**含有 `pystata` 包的那个目录**（在 Stata 自带 PyStata 的安装中通常是其 `utilities` 目录）。不要想当然地认为所有版本都采用同一相对布局；如果 `doctor` 的 `pystata` 项失败，先核对你的 Stata 安装里 `pystata/config.py` 所在位置。
- 不设置 `SWM_STATA_HOME` 时，程序会尝试从 PATH 查找：默认 `mp` 查 `stata-mp`，否则查 `stata`；找到时用它的父目录。没有单独给定 `SWM_PYSTATA_PATH` 时，只在 `<SWM_STATA_HOME>/utilities/pystata` 存在时推断它。显式路径更容易排查，是推荐做法。PATH 中找不到时 `doctor` 会提示 `Set SWM_STATA_HOME`。
- `SWM_PYTHON` 可不设，默认使用运行服务自身的 Python。仅当你有一个兼容且能加载自己 PyStata 的解释器时，才显式设置它来启动运行时 worker。它不是用来绕过项目所声明的 Python 范围的。
- `SWM_DATA_DIR` 默认 `~/.stata-workbench-mcp`；示例把它放到自己的工作目录下，便于理解和清理。它应位于私有位置，理由见安全章节。

`doctor` 输出 JSON，包含 `ok`、`version` 和逐项 `checks`：数据目录可创建并可写探针文件；各允许根目录存在；`stata_home` 存在；在 `SWM_PYSTATA_PATH` 下能发现 `pystata/config.py`；所选 Python 解释器文件存在。任一项失败时退出码为 1。它是**路径诊断**，不会启动 Stata、加载 PyStata 或检查许可证；即使 `doctor` 全部正常，也不能因此说 Stata 一定可初始化。`server_info` 同样不会启动 Stata。

`serve` 默认在**前台**以 MCP streamable HTTP 启动，监听 `127.0.0.1:43217`，路径 `/mcp`，JSON 响应。`serve --port` 必须在 `1024`–`65535` 之间；指定的端口被占用时换一个空闲端口，并同步修改 MCP 客户端 URL。HTTP 服务启动时也不初始化 Stata；第一次真实的 Stata 初始化发生在 `session_open` 或提交批处理时。服务端只支持环回绑定，没有远程暴露配置。另开一个终端做健康检查：

```powershell
Invoke-RestMethod 'http://127.0.0.1:43217/health'
```

返回形如 `{"ok": true, "service": "stata-workbench-mcp", "version": "0.1.0", "sessions": 0, "active_sessions": 0}` 的 JSON（数值随当前状态变化）。`ok: true` 只表示进程在运行且未处于关闭流程，**不证明 Stata 可用、许可证有效或某个分析正确**。`/health` 是本机诊断入口，不是 MCP 工具，也不是带认证的管理 API。

stdio 模式不是启动 `serve`，而是 `& '.\.venv\Scripts\stata-workbench.exe' mcp`（或 `serve --transport stdio`）；它通常由 MCP 客户端作为子进程启动。`serve --port` 只适用于 HTTP；不要给 stdio 命令加 `--port`。在终端手工运行 stdio 会占用该终端的前台标准输入输出，你通常不应直接在普通终端里交互式运行它。

### 全部 `SWM_*` 环境变量

目前一共只有以下十五个环境变量，没有 `SWM_WRITE_ROOT`、图形自动导出、监听远程地址或鉴权开关。修改后需要重启服务进程。路径会展开 `~` 并 `resolve()`；相对路径相对于服务进程工作目录，建议全部使用真实绝对路径。数值超出范围或不能解析会在启动时被拒绝。

| 环境变量 | 默认值 | 含义、边界和使用注意 |
|---|---|---|
| `SWM_DATA_DIR` | `~/.stata-workbench-mcp` | 本地可写状态目录；下面有 `state.json`、`jobs/` 作业日志、`logs/` 运行时诊断日志。创建和保留策略见下。 |
| `SWM_ALLOWED_ROOTS` | 服务进程当前工作目录 | 分隔符为 `os.pathsep` 的目录列表，Windows 上为 `;`。约束 `working_dir` 与 `run_file` 的 `file` 路径；**不是** Stata 代码沙箱。建议显式设置，默认值随启动目录而变，容易和客户端工作目录不一致。 |
| `SWM_STATA_HOME` | 尝试从 PATH 的 `stata-mp`/`stata` 推断 | Stata 安装根目录，用于诊断和作为默认 `utilities/pystata` 的推断基础。显式给出最清楚。 |
| `SWM_PYSTATA_PATH` | 仅当上面的 `<home>/utilities/pystata` 存在时推断 | 加入 worker 导入路径、供 `from pystata import config` 的目录；应与你的 Stata 安装匹配。 |
| `SWM_PYTHON` | 启动服务所用的解释器 | 可选，仅覆盖 worker 启动用的 Python 可执行文件。正常留空；设置时须能加载兼容的 PyStata。 |
| `SWM_EDITION` | `mp` | `mp`、`se`、`be` 之一，不区分大小写，传给 PyStata 初始化。只实测过 19.5 `mp`，其他 edition 不作保证。 |
| `SWM_MAX_SESSIONS` | `4` | 整数，`1`–`64`；同时存在的 `starting`/`ready`/`busy` 会话上限。`closed`/`lost` 历史记录仍在 `session_list` 中，但不占活跃会话名额。 |
| `SWM_MAX_JOBS` | `200` | 整数，`2`–`10000`；保留的作业记录数量上限。后续提交出现溢出时，先按结束时间移除最旧的终态作业并尝试删除其输出日志；不承诺无限保留。 |
| `SWM_MAX_WORKERS` | `2` | 整数，`1`–`32`；跨会话和批处理的 Stata 实际执行并发槽总数。一个空闲但打开的会话仍占着自己的 Stata 进程，因此这不是会话数上限。 |
| `SWM_MAX_JOBS_PER_SESSION` | `16` | 整数，`1`–`128`；单个会话的队列接纳上限。超限的提交对调用方表现为工具错误，不作为已接纳作业继续处理。 |
| `SWM_DEFAULT_TIMEOUT` | `600` 秒 | 浮点数，`>0` 且 `<=604800`（7 天）；调用未传 `timeout` 时的作业执行期限。不是工具调用的等待时长。 |
| `SWM_INIT_TIMEOUT` | `120` 秒 | 浮点数，`>0` 且 `<=1800`；运行时启动和通道握手预算，不限制分析本身的总时长。 |
| `SWM_CANCEL_GRACE` | `3` 秒 | 浮点数，`>0` 且 `<=60`；请求取消后给正在运行的作业协作中断的宽限；到期仍未结束则强制停掉运行时。 |
| `SWM_SHUTDOWN_TIMEOUT` | `15` 秒 | 浮点数，`>0` 且 `<=120`；正常关闭会话时等待 worker 退出的预算，超时后强杀。 |
| `SWM_MAX_LOG_BYTES` | `67108864`（64 MiB） | 整数，至少 `65536`；整份日志 MCP 资源返回的字节数门槛。超过它时资源接口报错并建议用 `job_output`。这不是截断设置，也不应把它当作会必然触发停机的 Stata 内存上限。 |

内部每次 `job_output` 读取的分片上限固定为 **4 MiB**（`MAX_OUTPUT_BYTES`），不是环境变量。实验性的 `write_root` 已不在当前源码的配置模型中，也不读取任何对应环境变量。不要把源码里的常量或计划中的能力写成已支持配置。

## 4. 接入 MCP 客户端

下面是可复制的模板，文件都在 [examples](examples/README.md)。注意：**配置文件中的路径是给客户端或服务进程读取的普通字符串。不要假定 `%SWM_STATA_HOME%`、`$env:SWM_STATA_HOME`、`${SWM_STATA_HOME}` 会在 JSON/YAML 值里被展开。** 请填入实际的 Windows 绝对路径；JSON 字符串里每个反斜杠要写成 `\\`。 PowerShell 环境变量（上一节）只对在该终端里直接启动的进程有效；对客户端自动拉起的 stdio 子进程，请把变量放进它的 `env` 块，或使用客户端自己的环境配置。不同客户端对字段、环境展开和 streamable HTTP 的支持各自不同，以其文档为准。

### 4.1 DeepSeek Harness（DSH）使用 `mcp-manager` 的 streamable HTTP

先按上一节**单独启动**本项目服务，例如监听默认 `http://127.0.0.1:43217`。然后在你的 DSH 安装里用 `@deepseek-ai/dsh-mcp-manager` 支持的补丁叠加/设置机制**新增**一台服务器，而不是重写整个配置。以下是可叠加的补丁片段，同时也是 [examples/dsh.swm.patch.yml](examples/dsh.swm.patch.yml) 的内容：

```yaml
- insert:
    - id: mcp-server-stata-workbench
      name: '@deepseek-ai/dsh-mcp-manager/server'
      config:
        serverName: stata-workbench
        transport: streamable-http
        url: http://127.0.0.1:43217/mcp
```

这段 YAML 的含义：`insert` 新增一个独立的 server 行；`serverName` 是 `stata-workbench`；作为独立 server 行声明的配置不接受 `enabled` 字段，所以这里故意不写 `enabled`。它不会替换 DSH 的整个 `servers` 映射，也不会修改其他服务器。把该片段放进你所用 DSH 版本支持的 patch overlay，或通过 DSH 设置界面添加等价条目。此片段按 local mcp-manager 的公开字段核对过，但撰写文档时**没有**把它装入某个真实 DSH profile 做端到端联调。

**不要动现有的插件、现有的 MCP manager 配置或其他服务器；不要碰或自动接管现有服务的 `4000` 端口。** 本项目没有自动发现、植入、代理或接管 `4000` 的逻辑。它的默认监听是 `43217`；如果 `43217` 被占用，自行选择另一个空闲端口并同时修改 `url`。本项目只看自己在 MCP 中注册的工具与资源，不改变其他插件的工具或配置。

### 4.2 通用 stdio 客户端：`command` / `args` / `env`

支持本地 stdio server 的 MCP 客户端通常使用 `mcpServers` 形状（不同客户端的文件名/键可能略有差异，请查其文档）。完整示例在 [examples/mcp.stdio.json](examples/mcp.stdio.json)：

```json
{
  "mcpServers": {
    "stata-workbench": {
      "command": "D:\\path\\to\\stata-workbench-mcp\\.venv\\Scripts\\stata-workbench.exe",
      "args": ["mcp"],
      "env": {
        "SWM_EDITION": "mp",
        "SWM_STATA_HOME": "D:\\path\\to\\your\\Stata",
        "SWM_PYSTATA_PATH": "D:\\path\\to\\your\\Stata\\utilities",
        "SWM_PYTHON": "D:\\path\\to\\stata-workbench-mcp\\.venv\\Scripts\\python.exe",
        "SWM_DATA_DIR": "D:\\swm\\data",
        "SWM_ALLOWED_ROOTS": "D:\\swm\\projects;D:\\swm\\demo"
      }
    }
  }
}
```

- `command` 是本地安装后生成的可执行入口；`args` 对 stdio 恰好是 `["mcp"]`。如果客户端接受另一种写法，也可使用同一可执行文件的 `["serve","--transport","stdio"]`。不要在 `args` 里加 `serve --port`。
- stdio 模式下客户端通过子进程的标准输入输出与它通信，**不是**去访问 `http://127.0.0.1:43217/mcp`。一个客户端条目只选一种传输：要 HTTP 就填 URL，不要在同一个条目同时配置 `command` 与 HTTP。
- `env` 是给子进程的环境配置。已核查当前项目依赖的一类 MCP Python SDK stdio 客户端只会默认继承白名单里的少数系统环境变量，再合并 `server.env`；因此不要把 `SWM_*` 只设在另一个终端或系统设置里就假定子进程能看到。文档模板显式提供全部相关值。某些客户端的 `env` 可能是合并语义而不是纯继承，以该客户端为准；必要时把所需值全部显式填入。
- `SWM_PYTHON` 示例显式写了，是提醒你选对 3.11 的项目解释器；若你确定安装环境正确，也可以省略。`SWM_ALLOWED_ROOTS` 在 Windows 用 `;` 分隔。`command`/路径里出现非 ASCII 或空格时，JSON 的转义只负责传值，请同时按具体客户端验证其是否支持该路径。
- 模板无凭据：v0.1.0 不需要本项目 API Key。不要往配置、示例或仓库里放真实密码、许可证代码或研究数据。

## 5. 工具、资源与调用约定

当前公开接口是 **10 个工具和 1 个资源**。更细的参数、输出字段和场景见[工具与生命周期参考](docs/guides/tools.zh.md)；项目里没有 CLI 子命令能直接执行 Stata，真正的分析通过 MCP 的 `run_code`/`run_file` 提交。

| 工具 | 参数（括号内为默认值） | 作用与返回 |
|---|---|---|
| `server_info` | 无 | 返回包版本、后端描述、当前限制、允许根目录、能力标记，以及已观察到的 Stata 版本（无则 `null`）。**不启动 Stata**。当前能力字段为 `persistent_sessions: true`、`batch: true`、`cancel: true`、`incremental_output: true`、`live_push_notifications: false`、`structured_estimates: false`、`graph_export: false`、`remote_auth: false`。 |
| `session_open` | `working_dir=None` | 启动一个独立、持久的 Stata/PyStata 运行时并返回 `SessionInfo`。不传目录时用第一个允许根目录；必须在允许根内且存在。成功通常为 `state: "ready"`，`backends` 含进程信息。 |
| `session_list` | 无 | 列出全部已知会话，包括 `closed` 与 `lost` 的历史记录。历史 ID 不可重用。 |
| `session_status` | `session_id` | 读取一个会话当前生命周期状态，不执行 Stata。未知 ID 为工具错误。 |
| `session_close` | `session_id` | 请求关闭会话，取消其排队/运行中的工作并释放运行时和文件句柄，返回 `SessionInfo`。返回快照不一定立刻已是 `closed`，必要时查看 `session_status`。 |
| `run_code` | `code`；`session_id=None`；`mode="session"`；`working_dir=None`；`timeout=None`；`wait_seconds=10` | 把内联 Stata 代码作为一个 do-file 块提交。会话模式必须显式提供 `session_id`；`mode="batch"` 独立执行且不得传 `session_id`。返回 `RunResult`。文本空白或超过 2 MiB 的代码会被拒绝，大脚本请存为 `.do` 用 `run_file`。 |
| `run_file` | `file`；`session_id=None`；`mode="batch"`；`working_dir=None`；`timeout=None`；`wait_seconds=10`；`file_encoding="utf-8"` | 读取允许根内现有的本地 `.do` 文件内容并提交。默认批处理；会话模式仍须显式 `session_id`。`mode="batch"` 时传 `session_id` 会被拒绝。`file_encoding` 仅用于文件，可用 `gb18030`、`cp1252` 等，内联代码不支持另设编码。返回 `RunResult`。 |
| `job_status` | `job_id` | 返回 `JobView`：`job_id`、`mode`、`session_id`、`status`、`return_code`、`error`、`output_available`（当前可用日志字节数）、`log_path`。 |
| `job_output` | `job_id`；`offset=0`；`max_bytes=262144`（256 KiB） | 从字节偏移读取日志，返回 `OutputSlice`。`offset >= 0`，`0 < max_bytes <= 4194304`（4 MiB）。UTF-8 边界处理见下。 |
| `job_cancel` | `job_id` | 请求取消排队或运行中的作业，等待至多约 `SWM_CANCEL_GRACE + 1` 秒后返回当时的 `JobView`。它**不是**同步保证已取消；返回的 `cancelled` 才是终态，仍为 `running`/`queued` 要再查。 |

**资源**：MCP resource URI 为 `stata-workbench://jobs/{job_id}/log`（这里 `stata-workbench:` 是 URI scheme 的一部分，不是另一个服务 URL；例如作业 ID 为 `j-...` 时完整 URI 是 `stata-workbench://jobs/j-.../log`）。资源接口不分页返回，而是在日志大小不超过 `SWM_MAX_LOG_BYTES` 时把内部分片拼成一份完整 UTF-8 文本；超过门槛时返回错误并建议改用 `job_output`。这是快照，不是订阅/推送。打包后的服务已通过 MCP 客户端读取过一个真实 Stata 终态作业的资源，返回文本与完整日志一致；大日志、增长中的日志或需要控制分片时，仍优先用 `job_output` 按偏移读取，不要把资源接口当成实时流。未知 ID 或超限错误会作为 MCP 错误返回，不应被当作成功文本。

### 5.1 会话模式与批处理模式：先选对，再执行

| 维度 | 会话（`session_open` + `run_code`/`run_file`） | 批处理（`run_code`/`run_file` 的 `mode="batch"`） |
|---|---|---|
| 运行时 | 每个会话一个持久的隔离 Stata/PyStata worker，跨调用保留 | 每个作业新建自己的隔离 worker，结束后回收；不依附任何会话 |
| 状态 | 数据、宏、标量、估计结果、Stata 工作目录在同一个会话内延续 | 不继承任何打开会话的数据、内存、设置或 `cd`；脚本自己 `use`/生成所需数据 |
| 是否要开会话 | 必须先 `session_open` 并保存返回的 `session_id` | 不需要，传 `session_id` 反而错误 |
| 并发 | 同一会话内的作业按队列**串行**，不同会话可并行，受全局执行槽限制 | 独立排队占用全局槽，可和会话及其他批处理并行 |
| 截图中途收尾 | 正常运行或普通 Stata `r(n)` 后通常继续可用 | 作业结束后运行时销毁，包括取消、超时、错误或成功 |
| 适合 | 探索、交互式逐步建模、跨调用查看/继续内存数据 | 可复现的完整 `.do`、清扫式独立任务、不需要上一个会话状态的计算 |

**没有隐式 `default` 会话，也没有自动创建或自动挑选会话。** `run_code` 的 `mode` 默认是 `"session"`，但 `session_id` 默认 `None`；不传 `session_id` 会得到明确的工具错误，而不是“帮你悄悄开一个”。必须保留 `session_id` 并在后续会话调用里显式传回；`session_list` 可以用来找回已有 ID，但不能拿 `closed`/`lost` 的旧 ID 再用，也不能把 `session_id` 填进批处理。要显式加锁式的串行访问，就用同一个会话 ID；要隔离状态，就开新会话或发批处理。

路径规则也很重要：

- **会话工作目录在 `session_open` 时确定底层目录。** 后续调用省略 `working_dir` 时不会覆盖 Stata 当前目录，所以你在此前作业里 `cd` 到别处可以继续生效。若显式传入 `working_dir`，它必须等于打开时的原始目录，服务端会在执行前 `capture cd` 回该目录（失败则报出 `_rc`）；传入不同目录会报错。要换基础目录，开新会话。不要依赖未承诺的路径或会话内状态恢复。
- **批处理目录**由当次 `working_dir` 指定（必须是允许根内已有目录）；不传用第一个允许根。它**不会**自动改成 `.do` 文件所在目录，也没有会话式 `cd` 前导。请在脚本里用绝对路径或显式 `cd`，或给批处理传 `working_dir`，并记住 `run_file` 的 `file` 参数与服务端的 cwd 相关。
- **`run_file` 的 `file`** 由**服务端**在主进程解析：相对路径相对服务进程工作目录，不是 Stata 会话目录，也不是批处理运行目录。优先传绝对路径。文件必须存在、后缀 `.do`、位于允许根内；内容按 `file_encoding` 严格解码（去掉 UTF-8 BOM）后作为代码整体提交。它不修改你磁盘上的 `.do` 原文件；实际传给 Stata 的代码在会话显式回传目录时可能加上上述 `cd` 前导，或为执行内部使用临时 do-file。其他 Stata 命令保持原样。

### 5.2 `RunResult`、等待时间与执行超时不是一回事

一次被接纳的 `run_code`/`run_file` 返回：

```json
{
  "job": {
    "job_id": "j-example",
    "mode": "batch",
    "session_id": null,
    "status": "pending",
    "return_code": null,
    "error": null,
    "output_available": 0,
    "log_path": "path/returned/by/server"
  },
  "output": null
}
```

上面只是**结构示意**，展示尚未完成时 `job.status` 可能是 `queued`/`running`，示例值不是某次实测日志。实际 JSON 的 `status` 会是具体状态，所有 ID 和路径以返回为准。

- `wait_seconds`（`0`–`600`，默认 `10`）仅决定当次工具调用最多等多久观察结果。它不是作业执行期限。等待到期而作业仍在排队或执行时，工具会正常带着 `job_id` 返回 pending，**作业不会因此被取消或自动结束**；客户端工具超时/调用方中断也不是作业取消请求。
- `timeout` 是另设的**作业执行 `timeout`**：正浮点数，最多 `604800` 秒（7 天），不传用 `SWM_DEFAULT_TIMEOUT`。它在作业获准时设置绝对期限，因此排队耗时也算在预算内；超时由 supervisor 停掉运行时并给终态 `timed_out`。
- 如果在 `wait_seconds > 0` 的等待内作业已到终态，`output` 会包含当时从 offset 0 读到的最多 256 KiB 日志片段；它不一定包含全部输出。`wait_seconds=0` 时即使作业瞬间已经结束，`output` 也总为 `null`，必须自己 `job_output`。`wait_seconds` 超过 0 但作业尚未结束时也通常 `output: null`（或由实现返回空片段）；最稳妥的方法是始终根据 `job_id` 读取 `job_output` 的结果，而不是假设初始 `RunResult.output` 是完整日志或最终状态。
- 空白代码、无效 mode/ID、不允许的目录、超限参数等被 supervisor 在处理前拒绝时会抛 MCP 工具错误，而不是伪装成正常返回的作业。拿到 `job_id` 之后，请以查询同一作业的 `job_status` 为准。不要从错误字符串中猜最终状态，也不要给终态作业自行重试期待续跑。

### 5.3 终态、`pending` 与真实 Stata `r(n)`：完整分类

`JobView.status` 与 `OutputSlice.status` 使用同一组值。**只有终态才是最终结果**；`queued` 和 `running` 都是 pending，不是成功也不是失败。

| 状态 | 类别 | 精确含义 | `return_code` | 对会话/运行时的意义 |
|---|---|---|---|---|
| `queued` | pending | 已获准、在队列等待；还没开始执行，不能据此判断任何结果。 | `null` | 保持会话，稍后再查。 |
| `running` | pending | 已被派发/正在执行；将来可能成功、Stata 报错、被取消、超时或丢失。 | `null` | 保持会话，可同时读取已有日志；不要当终态。 |
| `succeeded` | 终态 | 运行时正常回报原始 Stata 返回码 `0`，且没有 supervisor/协议致命错误。 | `0` | 会话通常仍可继续使用。这只表示该作业在返回码层面正常完成，**不等于**计量设定正确、结果符合预期或输出文件内容无误。 |
| `stata_error` | 终态 | 运行时报告了真实的非零 Stata 返回码 `n`；`error` 形如 `Stata returned r(n).`，日志中有诊断。 | 正整数 `n` | supervisor 不会仅因此丢弃会话；检查 `session_status`、错误命令和可能的部分状态再继续。批处理运行时仍会被销毁。 |
| `cancelled` | 终态 | 取消在该作业上胜出：排队中/开始执行前被取消；Stata break handler 返回非零结果并标记取消；或宽限到期后强制取消。 | 协作中断的原生执行通常是对应的非零整数；排队/强制终止可能为 `null` | 排队取消或成功的协作中断本身不会令会话失效，但用户状态可能只执行了一部分。宽限到期或控制通道一直不可用时，worker 被停掉、会话 `lost`，必须重建。批处理无论哪种取消都回收运行时。 |
| `timed_out` | 终态 | 作业超过自己的执行期限；在发布此终态前先停掉运行时、废止会话状态。 | `null` | **会话丢失，不能恢复旧内存。重新 `session_open` 并重建数据与状态。** 批处理超时只丢弃该批处理运行时。 |
| `worker_lost` | 终态 | 运行时崩溃、意外退出、断联、非法/乱序协议事件，或 supervisor 重启时作业未完成；无法信任其状态。 | `null` | **丢失，旧会话 ID 绝不能再复用。** 新开会话，并从脚本/已保存文件重新载入数据。 |
| `failed` | 终态 | supervisor/运行时基础设施失败，如批处理无法启动、输出捕获或协议/IO 致命错误。`error` 提供原因，它不是正常的 Stata `r(n)` 错误。 | 通常为 `null`；运行时在已捕获到真实整数码时可能保留该码并同时标记错误 | 不自动重试。某些失败会丢弃 worker；先看 `session_status`，不处于可用状态就重开。 |

再强调几个容易误判的边界：

- **不要只看返回码。** `return_code == 0` 单独不能证明终态成功：要看 `status` 是否 `succeeded`，以及 `error` 和日志。也不要仅凭工具调用没抛异常、HTTP 200、`/health` 的 `ok`、`eof`、日志里看起来正常的行或某个中间进程退出码判断成功。相反，Stata 自己的错误码必须是真实 `r(n)` 加终态 `stata_error`；不要直接把 `return_code` 当成唯一的诊断，实际失败的 Stata 命令和解释在日志里。
- **`job_cancel` 是请求。** 如果作业已经 `succeeded` 或 `stata_error`，取消不会把它改写成 `cancelled`；终态一旦写入就不会被静默重跑。若 `job_cancel` 返回时仍 pending，耐心查 `job_status`。若取消请求发出后运行时命令通道先消失，超时类边界会报 `worker_lost` 而不是 `cancelled`。
- **超时/失联之后，不要把原 `session_id` 当可复活容器。** 超时或 `worker_lost` 的作业会先将会话标成 `lost` 再发终态，保证你看到终态时旧进程已被处置；取消宽限到期也如此。下一次调用旧 ID 会因会话不可用而失败。正确恢复是 `session_open` 新会话、重新 `use` 数据/重新生成/重新设置宏和模型状态，再审慎地提交所需工作；不要只发送一条依赖旧内存的后续命令。
- **正常 Stata 非零码后，不要盲目假定事务回滚。** `stata_error` 不自动丢弃会话，但出错前已经完成的修改可能还在内存里。需要干净状态时，用显式 `clear`、重新载入、或干脆开一个新会话而不是复用不确定状态。
- **批处理永远独立。** 在一个会话里 `save` 了文件是显式落盘的产物；批处理要读它必须自己 `use`。同样，在批处理 `clear` 或改全局设置不会影响你的会话。不要依赖进程间内存共享。
- **持久化的作业元数据不是持久化的 Stata 内存。** 服务重启加载 `state.json` 后，之前未到终态的作业会变成 `worker_lost`，之前会话被标为 `lost`；已经落盘的终态和日志可供查看（在未被清理前），但不能恢复内存或让 pending 作业自动续跑。终态作业不会自动重试；目前没有自动恢复/自动重启旧会话的承诺。

### 5.4 日志、字节分页与 `eof`

每次执行时，worker 在 PyStata 运行时中显式启用 `set showcommand on`，保留 Stata 的命令回显、原生输出与随机流。工具不会自动注入 `seed`，不会自动固定随机数种子，不会改写你的绘图或 Stata 日志命令。若要可复现，请在自己的代码中显式设置随机种子、数据版本和保存位置；若要生成图或导出表格，请按要求自己写 Stata 命令，项目不自动导出图。每次提交的代码内部作为临时 do-file 块被包含执行，所以可以给 `run_code` 多行代码；错误诊断保留在捕获输出里。实际执行器不把 `run_stdout` 当作 MCP stdio 控制通道，避免污染协议。

`job_output(job_id, offset, max_bytes)` 返回 `OutputSlice`：

| 字段 | 含义 |
|---|---|
| `job_id`、`status` | 所属作业与读取时快照状态；状态仍可以是 pending。 |
| `text` | 从 `offset` 起解出的 UTF-8 文本片段，可能为空。 |
| `next_offset` | 下一次读取同一作业应传回的**下一个字节位置**。 |
| `available` | 读取结束时日志当前可用字节总数。 |
| `truncated` | 是否已有更多字节超出本次返回的末尾；为 `true` 表示现在还有可读部分。 |
| `eof` | 仅当作业终态**且** `next_offset` 已达到当时 `available` 时才为 `true`。它本身不表示成功。 |
| `return_code`、`error`、`log_path` | 同一作业的相关结果字段和本地日志路径。 |

- **字节偏移，不是字符或行号。** 先用 `offset=0`，每次把上次返回的 `next_offset` 原样传给同一个 `job_id`。中文每个汉字在 UTF-8 通常占 3 字节；按字符数推算偏移会错位。不同作业不能共用偏移；某作业的 `offset` 超过当前 `available` 会被拒绝，应从该作业 offset 0 重读。
- **默认单次读取 262,144 字节，可传 `max_bytes` 从 1 到 4,194,304。** 为不拆开 UTF-8 多字节字符，若边界正好切到字符中间，读取器会额外纳入完整字符所需字节，甚至继续读到一个可正常解码的边界；因此 `next_offset - offset` 可略超过 `max_bytes`，在极小 `max_bytes`（例如对一段中文传 1）时会明显超出。不要把 `max_bytes` 当硬字符数上限。无法解码的字节用 Unicode 替换字符表示，而不是让 polling 永远卡住。始终信任返回的 `next_offset`。
- **`truncated`、`eof` 与 pending 的组合。** 若 `next_offset < available`，通常还有数据可读（`truncated: true`）。实时日志暂时只到末尾时 `truncated: false` 但 `eof: false`，作业仍 pending；此刻没有新字节可以先查状态，稍后再拉，不要忙循环。终态且本次没读完时 `truncated: true`、`eof: false`，继续带 `next_offset` 读；终态且已到达当时的日志末尾时 `eof: true`，此时可以按作业状态和日志内容下结论。如果极小请求只碰到尚未写完的不完整 UTF-8 字符，可能返回空文本且 `next_offset == offset`，随后更多字节可用时再读即可。
- **完整读取策略。** 解析的时候先 `job_status` 到终态，再从 0 循环 `job_output`，直到该终态下 `eof: true`；或者实时带偏移拉取，但最终仍以终态后的完整日志为准。终态是权威状态，只有终态 `succeeded` 才是成功；`eof: true` 伴随 `stata_error` 是正常的错误日志结束。日志很大时可能很多片。`SWM_MAX_JOBS` 保留上限会清理旧终态记录及日志，如需研究审计，应自己把完整输出复制到受控的产物位置，而不是依赖服务永久保存。

## 6. 小型端到端教程（合成玩具数据）

下面只使用**合成的、无需真实研究数据的玩具示例**。它说明怎么调用、怎么区分等待与执行、怎么接日志；不是真 Stata 探针日志的逐字转录，实际输出与均值小数位以你的 Stata 版本为准。完整分步说明还见[新手教程](docs/guides/tutorial.zh.md)，可直接复制的玩具脚本为 [examples/toy_session.do](examples/toy_session.do) 和 [examples/toy_batch.do](examples/toy_batch.do)。

先准备一个确实存在且在 `SWM_ALLOWED_ROOTS` 里的演示目录，例如 `D:\swm\demo`，把下面的 `<sid>`、`<job_id>`、`<batch_id>` 当占位符；实际 ID 和 Stata 输出都是动态的。工具通过你的 MCP 客户端以工具调用 JSON 参数发出，不是终端子命令。

1. **打开持久的玩具会话。** 调 `session_open`，参数 `{"working_dir": "D:\\swm\\demo"}`。返回的 `SessionInfo.session_id` 类似于 `s-xxxxxxxxxxxx`，把它记为 `sid`；成功时 `state` 是 `ready`，`backends` 里有真实进程 `pid`、`stata_version`、`edition`、`python`。不要把示例 ID 当真实 ID，也不要叫服务帮你创建默认会话。如果启动失败，查 `session_list` 或返回的错误中的运行时诊断路径，先修环境再试。

2. **用 `run_code` 生成、显示并保存玩具数据。** 调 `run_code`，`session_id` 填上一步的 `sid`，`mode` 填 `"session"`，`wait_seconds: 30`，`code` 填下面文本（与 [examples/toy_session.do](examples/toy_session.do) 一致）：

   ```stata
   clear
   set obs 5
   generate int id = _n
   generate double treated = mod(id, 2)
   generate double income = 100 + 10 * id
   generate double score = 50 + 2 * treated + 0.25 * income
   display "SWM_TOY_SESSION rows=" _N
   quietly summarize score
   display "SWM_TOY_SESSION score_mean=" %8.2f r(mean)
   save "swm_session_toy.dta", replace
   ```

   这段代码清空会话当前数据，生成 5 行；`treated` 为 id 的奇偶标志；`income = 100 + 10 * id`；`score = 50 + 2 * treated + 0.25 * income`。`display` 会回显合成的行数 `5` 和均值 `83.70`，随后把 `swm_session_toy.dta` **保存在会话当前工作目录**（若之前没在会话里 `cd`，就是演示目录）。工具返回 `RunResult`：`job.job_id` 是本次作业 ID；如果等待期内已完成，`job.status` 通常是 `succeeded`、`return_code` 为 `0`，初始 `output` 是该次读到的日志（可能只是一部分）。若 `status` 仍为 `queued`/`running`，它只是 pending，别宣称已成功；之后用 `job_status(job_id)` 再查。不要从 `error: null` 单独推断成功。

3. **读取这次会话作业的输出。** 可选：用第 2 步返回的作业 ID 调 `job_output(job_id=<job_id>, offset=0)`，确认日志含 Stata 回显和玩具行/均值。然后再向同一个 `sid` 发一次独立的小调用，例如 `run_code` 的 `code` 为 `quietly count` 换行 `display "SWM_PERSISTS n=" r(N)`，`session_id: sid`、`mode: "session"`。它应见 `n=5`，证明这 5 行是同一会话内存，而不是上一步文件偶然被重新载入。这里不要 `/clear`，否则就是你自己清了内存。此验证小段是建议操作，不是此文档的实测日志；`r(N)` 是上一条 `count` 的结果，不同 Stata 命令会自行改变 `r()`。

4. **用 `run_file` 跑独立批处理。** 保存或直接使用仓库的 [examples/toy_batch.do](examples/toy_batch.do)，通过 `run_file` 提交：`file` 填**该 `.do` 的绝对路径**，例如 `"D:\\path\\to\\stata-workbench-mcp\\examples\\toy_batch.do"`；`mode: "batch"`；`working_dir: "D:\\swm\\demo"`；`wait_seconds: 0`；**不要传 `session_id`**。它的内容是：

   ```stata
   clear
   set obs 5
   generate int id = _n
   generate double treated = mod(id, 2)
   generate double income = 100 + 10 * id
   generate double score = 50 + 2 * treated + 0.25 * income
   display "SWM_TOY_BATCH rows=" _N
   quietly summarize score
   display "SWM_TOY_BATCH score_mean=" %8.2f r(mean)
   save "swm_batch_toy.dta", replace
   ```

   它在**全新进程**里重新创建同样的玩具，显示行数 `5` 和均值 `83.70`，并保存 `swm_batch_toy.dta` 到作为批处理 `working_dir` 的演示目录。`RunResult.job.mode` 应为 `batch`、`session_id: null`；因为 `wait_seconds: 0`，`output` 必为 `null`。拿到 `job_id`，下面记为 `bid`。批处理看不到会话内存；它之所以能得到同样数据，是因为脚本从头自己生成了它们，而不是继承了会话。不要期待批处理看到你只在上一步会话里 `generate` 的临时变量。

5. **轮询终态并带 `offset` 读日志。** 对 `bid` 调 `job_status`：`queued` 或 `running` 都只是 pending，等待后再查，直到看到终态（快速玩具通常最终是 `succeeded`、`return_code: 0`）。然后调 `job_output(job_id=<bid>, offset=0, max_bytes=256)` 故意每次只取很少字节来观察分页；得到 `text`、`next_offset`、`available`、`truncated`、`eof`。只要 `eof` 还不是 `true`，且新读取有进展，就用**上次返回值里的** `offset=<previous next_offset>` 继续读同一个 `bid`；不要手算文本长度或拿 `<job_id>` 的偏移套到批处理上。若作业还 pending、暂时没新数据，先查 `job_status` 过一会儿再读，不要空转。默认 256 KiB 通常一次就能读完玩具输出，此时不必为了形式再读一次；`max_bytes=256` 或更大真实输出才需要多次。终态 `stata_error` 同样可以按偏移读完日志寻找真实 `r(n)` 的命令，只是最终状态不是成功。资源 URI `stata-workbench://jobs/<bid>/log` 可读取同一份完成的日志快照；大日志、实时日志或资源故障时应优先 `job_output`。

6. **结束。** 调 `session_close(session_id=sid)` 请求释放会话 worker 与文件句柄，必要时查一下 `session_status`。若某次已得到 `timed_out` 或 `worker_lost`，或者取消导致会话 `lost`，不要继续对旧 ID 发分析代码或修修补补等待恢复；重新 `session_open`，再用 `use "swm_session_toy.dta", clear` 或重新生成来恢复。如果 `.dta` 没保存，内存状态无法从 `session_list` 或 `state.json` 恢复。显式保存的 `.dta` 是你的研究文件；作业日志由服务管理且可被保留上限清理。

## 7. 安全边界：哪些限制不是防护

- **`allowed_roots` 不是代码沙箱。** 它只检查提交的 `working_dir` 与会话/文件入口路径。通过 `run_code` 或 do-file 执行的 Stata 是你信任的任意代码，可以调用系统 shell、加载外部包、读写允许根之外的文件、访问网络，能力取决于运行它的操作系统账号。不要因为路径校验通过就把不受信任的 `.do` 交给它执行；项目没有按命令、文件路径、网络或内存资源隔离 Stata 请求的机制。
- **stdio 不是安全沙箱。** 本地客户端拉起的服务子进程以当前用户权限运行，能读配置环境和本地文件。stdio 只是本地进程间协议通道；不要把它当远程认证。
- **环回 HTTP 既不是认证也不是沙箱。** 服务只绑定 `127.0.0.1`，启用 DNS rebinding 的 Host/Origin 校验，但没有用户登录、令牌鉴权、TLS 终止或多租户隔离。不要用 `0.0.0.0` 改写、端口转发、反向代理或隧道把 `/mcp`、`/health` 暴露给其他机器，也不要关闭主机/来源校验。即使只在环回地址，本机其他进程也可能访问端口；安全模型假设一个可信的本地用户，建议在专用个人工作站上使用。远程认证明确属于 v0.1.0 不做的能力，`server_info.capabilities.remote_auth` 为 `false`。
- **日志可能包含敏感研究数据，且本项目不会替你脱敏。** Stata 回显的命令、数据值、估计表、标签、文件路径、环境细节、堆栈信息都可能进入 `jobs/<id>.log`、`logs/runtime-*.log` 或工具返回的 `error`。`state.json` 也可能带本地路径和错误摘要。配置私有的 `SWM_DATA_DIR`，按你所在机构的数据管理规则处理日志、临时 do-file、分析输出和备份。若你的研究要求加密或访问控制，由你自行在操作系统/磁盘/保险库层落实，本项目没有应用层加密或擦除承诺。
- **不要提交真实数据、凭据或日志。** 永远不要把真实研究数据、个人身份信息、API 密钥、密码、Stata 许可证文件/授权码、运行日志或带本机路径的状态文件提交到公开仓库或贴进 issue。示例只用合成玩具。分享问题日志前先删去本地路径、用户名、数据值、注册信息与授权材料；如果你怀疑有凭据泄露，按 [SECURITY.md](SECURITY.md) 的私密方式报告。安全报告同样不要附带真实授权数据或秘密。

## 8. v0.1.0 明确不做的事

- **远程认证、多租户**：没有用户账户、OAuth/令牌鉴权、RBAC、TLS 终止、远程监听或多用户隔离；仅供单用户本机使用。
- **流式推送**：没有 MCP 进度/日志通知、SSE 增量推送或资源订阅。虽提供增量/分页读取的 `job_output`（`incremental_output: true`）和可轮询状态，但这不是服务器主动推流；资源是整份快照。
- **结构化 `e()`、`r()`、`P` 值等估计结果**：没有从 Stata 结果对象编出的类型化系数、标准误、置信区间、p 值、表格对象；`structured_estimates: false`。读取原生回显/日志，自己解析并核验。
- **图形自动导出**：不自动保存 PNG/PDF/SVG，不注入或重写 `graph export`，不抓图；`graph_export: false`。如需要，请在提交的代码里自行导出并验证文件。
- **任意 Stata 代码沙箱**：没有容器、命名空间、权限代理、命令白名单、网络禁令或独立低权限账户；`allowed_roots` 仅是路径输入校验。
- **无需 Stata 的 CI 或替代引擎**：不附带 Stata、仿真许可或开源 Stata 引擎；没有“无 Stata 也能真实运行”的承诺。纯 Python 单元测试可以替换 worker 验证协议状态机；真实 Stata 探针/验收必须使用本地授权的 Stata 与 PyStata。仓库 CI 的实际配置和政策由维护者负责，文档不代替 CI 结果。
- 另外也**没有**：自动安装 Stata/PyStata、通用版本兼容保证、PyPI 正式发布、自动接管 `4000` 端口、终态自动重试、服务重启后的 Stata 内存恢复、当前声明的实验性多租户或 GUI。未声明的能力不要依赖。

## 9. 排错入口、协作与许可

## 10. 配套 Agent Skill

仓库随附供智能体阅读的 [`skills/stata-workbench/`](skills/stata-workbench/README.md)。入口是 [SKILL.md](skills/stata-workbench/SKILL.md)，配套 [API 与分页/恢复配方](skills/stata-workbench/references/api-and-recipes.md)和[经济研究中的日志、溯真与安全用法](skills/stata-workbench/references/economics-research.md)。它教智能体先选显式会话或独立批处理，正确区分终态、返回码与回显文字，轮询而不重复提交，按字节游标读 UTF-8 日志，谨慎取消/重建，以及把研究结果写入项目自有日志而不是把服务捕获日志冒充交付件。

这是独立的可移植 Agent Skill（Markdown + YAML frontmatter），不是 Python 包的替代品；**升级或安装 wheel 不会自动把它装进任何 Harness**。请把整个 `skills/stata-workbench` 目录复制到所用 Harness 的本地技能根（见[skill 安装说明](skills/stata-workbench/README.md)），例如 DSH 用户级 `~/.dsh/skills/stata-workbench`，再确认技能目录列出 `stata-workbench` 且 MCP 工具已连接。DSH 通过 `serverName` 注册工具（示例 `mcp__stata-workbench__server_info`）；其他客户端以实际工具名为准。它不捆绑 Stata、凭据、安装脚本或许可证，也不会代替经济研究工作台自己的 User-Only 采纳与冻结规则。

常见问题（`doctor` 路径、`pyvenv.cfg`/乱码 `.pth`、`mcs` 不存在、启动超时、没有默认会话、`working_dir` 被拒绝、日志解码或偏移、超时后的重建、端口冲突）见[中文排错指南](docs/guides/troubleshooting.zh.md)。配置逐项细节见[配置参考](docs/guides/configuration.zh.md)，工具/字段/终态详见[工具与生命周期](docs/guides/tools.zh.md)，示例总览见[examples](examples/README.md)。文档总入口在 [docs/README.md](docs/README.md)。

开发与测试约定见 [CONTRIBUTING.md](CONTRIBUTING.md)，漏洞私密报告方式见 [SECURITY.md](SECURITY.md)，本快照的已知范围与验证边界见 [CHANGELOG.md](CHANGELOG.md)。项目采用 [MIT License](LICENSE)，版权 © 2026 Karuisawa-Mrs；该许可只覆盖本仓库独立编写的代码与文档，不授予 Stata、PyStata 或任何第三方数据的权利，也不会替代你的 Stata 许可义务。
