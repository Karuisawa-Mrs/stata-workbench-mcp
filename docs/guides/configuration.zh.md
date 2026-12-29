# 配置、安装与客户端连接

返回 [文档索引](../README.md) · [中文主 README](../../README.zh-CN.md) · [English README](../../README.md)

本指南对应 v0.1.0 公开预览版。配置的唯一权威实现是 [settings.py](../../src/stata_workbench_mcp/settings.py) 的 `Settings.from_env()`；下文区分本机已实测的本地安装、按代码校验的配置规则和未验证的外部兼容性。Stata/PyStata 由用户自行安装和授权，项目不捆绑也不绕过许可。

## 1. 先选对可执行文件和 Python

只支持本地源码或本地构建 wheel。Windows 在含中文的仓库路径下，**推荐且已由维护者实测的是非 editable 安装**：

```powershell
Set-Location 'D:\path\to\stata-workbench-mcp'
uv venv --python 3.11 .venv
uv pip install --python .venv\Scripts\python.exe .
& '.\.venv\Scripts\stata-workbench.exe' --version
# 0.1.0
```

维护者报告此命令能构建并安装本地非 editable 包；同一份在中文路径构建的 wheel 装入干净虚拟环境后，版本命令与 import 正常。该干净环境检查用了 `--no-deps`（因依赖已在原环境测试），正常安装会解析依赖。未发布到 PyPI，不承诺其他操作系统或其他 Python 版本。元数据为 `>=3.11,<3.14`，实测只有 3.11.15 探针。

`uv sync`、`uv pip install -e .` 在该中文路径下曾出现乱码的 editable `.pth`，editable import 失败。因此不要把 editable 写成推荐或已修复；也无需为了写文档重复在用户数据上尝试该有坑的安装。需要开发 extra 时，正常依赖解析下用 `uv pip install --python .venv\Scripts\python.exe ".[dev]"`；项目测试可在源码目录以 `PYTHONPATH=src` 运行，或安装非 editable 包后运行。两个脚本入口等价：`stata-workbench` 与 `stata-workbench-mcp`。若已把环境加入 PATH 或激活，可用 `stata-workbench`；文档多用 `& '.\.venv\Scripts\stata-workbench.exe'` 避免激活。

| CLI | 用途 |
|---|---|
| `stata-workbench --version` | 输出包版本（本快照 `0.1.0`）。 |
| `stata-workbench --help` / `serve --help` 等 | 查看用法；无子命令时默认走本地 HTTP `serve`。 |
| `stata-workbench doctor` | 检查路径，输出 JSON；不启动 Stata。 |
| `stata-workbench serve [--port 43217]` | 前台运行 streamable HTTP；默认 host `127.0.0.1`，端点 `/mcp`；端口范围 1024–65535。 |
| `stata-workbench serve --transport stdio` 或 `stata-workbench mcp` | 客户端管理的 stdio 服务。`serve --port` 不能用于 stdio。 |

## 2. `doctor` 的真实含义

```powershell
& '.\.venv\Scripts\stata-workbench.exe' doctor
```

JSON 顶层有 `ok`、`version`、`checks`；`checks` 的每项为 `check`、`ok`、`detail`。检查项：

- `data_dir`：能创建数据目录并写入、删除一个临时探针文件。
- `allowed_roots`：列表非空且每项当前是目录。
- `stata_home`：`SWM_STATA_HOME` 或有限推断结果为存在的目录。失败提示 `Set SWM_STATA_HOME`。
- `pystata`：在 `SWM_PYSTATA_PATH` 下实际发现 `pystata/config.py`。失败提示 `Set SWM_PYSTATA_PATH`。
- `python`：`SWM_PYTHON` 或运行服务的解释器路径存在（只查文件存在，不跑 Stata 初始化）。

全部正常退出 0，否则退出 1。**它不检查 license、不导入 PyStata、不启动 Stata、不读取研究数据。** 真实初始化在 `session_open` 或首次批处理时发生，失败信息可能附带本地运行时诊断路径及尾部摘要。两者都可能含敏感内容，分享前脱敏。

## 3. 最小 PowerShell 启动环境

下面均为替换用占位路径，不要原样粘贴到已配置好的机器上覆盖真实变量：

```powershell
$env:SWM_EDITION = 'mp'
$env:SWM_STATA_HOME = 'D:\path\to\your\Stata'
$env:SWM_PYSTATA_PATH = 'D:\path\to\your\Stata\utilities'
$env:SWM_DATA_DIR = 'D:\swm\data'
$env:SWM_ALLOWED_ROOTS = 'D:\swm\projects;D:\swm\demo'
& '.\.venv\Scripts\stata-workbench.exe' serve --port 43217
```

- `SWM_STATA_HOME` 为 Stata 安装根，不应填 `stata.exe` 本身；`SWM_PYSTATA_PATH` 是包含 `pystata` 的目录，是否位于 `utilities` 取决于你的 Stata 安装布局，以实际为准。
- 省略 `SWM_STATA_HOME` 时，程序按默认 edition 尝试 `shutil.which('stata-mp')`（仅 `mp`），其他 edition 查 `stata`，用可执行文件解析后的父目录；查不到则空。省略 `SWM_PYSTATA_PATH` 且 home 存在时，只看 `<home>/utilities/pystata` 是否存在才推断。显式写更利于诊断。
- `SWM_PYTHON` 默认当前服务进程解释器。仅当需要指定兼容且可加载 PyStata 的 Python 时才设置；不能把这个开关理解为支持任意 Python 版本。
- `SWM_ALLOWED_ROOTS` 未设置/分隔后没有非空项时用**服务器进程 cwd**，不是客户端 cwd，也不保证含演示目录。`os.pathsep` 在 Windows 是 `;`；POSIX 是冒号，但本快照没有 POSIX 实测。
- 路径做 `expanduser()`、`resolve()`；设为相对路径时相对服务进程工作目录。都是用环境变量，不是项目根目录的 `.env` 或配置文件；设置后需重启服务。
- 启动前 `doctor` 的 Python 默认也是运行服务的解释器。通过安装入口 `.exe` 调用时，它使用同一虚拟环境。stdio 客户端模板中显式 `SWM_PYTHON` 可把 worker 解释器选择写清；通常留空也可用服务解释器。

### HTTP 健康检查

```powershell
Invoke-RestMethod 'http://127.0.0.1:43217/health'
```

成功响应形如 `{"ok":true,"service":"stata-workbench-mcp","version":"0.1.0","sessions":0,"active_sessions":0}`。`ok` 仅表明 `not supervisor._closing`，`active_sessions` 统计状态 `ready`/`busy` 的会话记录；都**不**说明 Stata 已初始化或分析成功。`serve` 会占用前台，请另开终端检查。服务启动不初始化 Stata，`server_info` 也只读当前配置和已经观察到的版本。端口冲突选其他合法端口并同步客户端 URL；不修改或接管其他服务。

## 4. 十五个 `SWM_*` 全部配置

数值由 Pydantic 校验，不合法启动时报错；布尔值无对应开关。标为秒的时间在代码中用于单调时钟预算或等待，不要把它们误当每次轮询间隔。下表与 v0.1.0 当前源码对应；默认值适用于未设置或空白/未设置时，数值项若设置了非空字符串会尝试转换。

| 变量 | 默认 | 范围/约束 | 行为细节 |
|---|---|---|---|
| `SWM_DATA_DIR` | `Path.home() / '.stata-workbench-mcp'` 解析为绝对路径 | 可写目录 | 存放 `state.json`、`jobs/` 和 `logs/`。非空时使用并解析，通常启动/初始化时会建目录。保护此处的敏感日志/状态。 |
| `SWM_ALLOWED_ROOTS` | `[Path.cwd().resolve()]` | 至少一个目录才通过 doctor；运行时逐个要求真实存在目录 | Windows `;` 分隔，空项过滤。只限制 `working_dir` 与 `file` 的输入解析；不限制 Stata 自己的文件访问。 |
| `SWM_STATA_HOME` | PATH 推断，可能 `None` | 诊断要求存在目录 | 不直接当作 Stata 可执行文件的完整路径配置；不保证自动兼容不同安装。 |
| `SWM_PYSTATA_PATH` | 推断或 `None` | 诊断要求 `<path>\pystata\config.py` 存在 | 运行时 worker 将它插入 `sys.path[0]` 后导入 `pystata.config`；目录必须匹配授权安装。 |
| `SWM_PYTHON` | 未设用 `Path(sys.executable)` | 非空路径解析 | 仅用于启动 `python -m stata_workbench_mcp.worker`。服务自己的依赖仍由安装它的 Python 提供。 |
| `SWM_EDITION` | `mp` | `mp` / `se` / `be`，大小写不敏感 | 传给 `config.init(edition, splash=False)`。仅 Windows/19.5/MP/3.11 探针有证据，不是通用兼容承诺。 |
| `SWM_MAX_SESSIONS` | `4` | int，1–64 | 同时处于 `starting`/`ready`/`busy` 的会话名额。关闭/丢失历史不占名额，但可能仍可通过 list 查到。 |
| `SWM_MAX_JOBS` | `200` | int，2–10000 | 接纳新作业前按终态 `finished_at`（或创建时间兜底）最旧优先移除到不超过上限；尝试删除对应作业日志。活跃作业不符合清理条件，保留记录不是永久审计。 |
| `SWM_MAX_WORKERS` | `2` | int，1–32 | 全局执行并发信号量，会话实际执行与批处理运行时启动/停止占用；空闲打开会话不算在这里。启动会话成功会多一个 Stata 进程，不等同于把这数改成会话上限。 |
| `SWM_MAX_JOBS_PER_SESSION` | `16` | int，1–128 | 判据是会话 queue 长度及接纳时计数，超过拒绝为工具错误。不是全局批处理并发上限。 |
| `SWM_DEFAULT_TIMEOUT` | `600.0` 秒 | 浮点，>0 且 ≤604800（7 天） | `run_*` 未传 timeout 的默认作业执行期限。等待 `wait_seconds` 默认是 10 秒，两者完全不同。 |
| `SWM_INIT_TIMEOUT` | `120.0` 秒 | 浮点，>0 且 ≤1800 | Worker 启动握手预算，含等待命令/控制连接和 ready 回报；并非作业 deadline。 |
| `SWM_CANCEL_GRACE` | `3.0` 秒 | 浮点，>0 且 ≤60 | 请求取消后等 Stata 协作中断的宽限；到期停 worker、作业 `cancelled` 或 `worker_lost`，会话被丢弃。`job_cancel` 本身最多等约 `cancel_grace+1` 秒再返还快照。 |
| `SWM_SHUTDOWN_TIMEOUT` | `15.0` 秒 | 浮点，>0 且 ≤120 | `session_close`/服务退出时等 worker 协作关闭预算，超时强杀。整个关闭流程等待上限还加 grace 等余量。 |
| `SWM_MAX_LOG_BYTES` | `67108864`（64 MiB） | int，≥65536，无显式上限 | 资源 URI 整份返回大小门槛，超过报错建议 offsets；不是逐片读取上限，不是 Stata 自动停工阈值。有安全上限 `MAX_OUTPUT_BYTES=4194304` 固定用于每片与资源聚合。 |

**没有**的环境项：`SWM_WRITE_ROOT`（当前源码无此配置字段）、`SWM_HOST`、`SWM_PORT`、`SWM_TRANSPORT`、`SWM_AUTH_TOKEN`、`SWM_SEED`、`SWM_FILE_ENCODING`（文件编码是 `run_file` 参数，默认 utf-8）。端口通过 `serve --port`，传输通过 `--transport`/`mcp`。外部运行 Stata 的 `SWM_PIPE_*` 是 supervisor 发给内部 worker 的私有通信变量，不是给用户设置的服务配置，不要写入客户端模板。版本元数据、代码内部常量或未实现字段不是已支持配置。

## 5. DSH 与通用 stdio 模板

见 [examples](../../examples/README.md)；不要假定 YAML/JSON 值里的环境变量自动展开。

### DSH mcp-manager（streamable HTTP）

先单独启动本项目 HTTP 服务，再通过支持补丁叠加的方式插入新 server 行。[dsh.swm.patch.yml](../../examples/dsh.swm.patch.yml)：

```yaml
- insert:
    - id: mcp-server-stata-workbench
      name: '@deepseek-ai/dsh-mcp-manager/server'
      config:
        serverName: stata-workbench
        transport: streamable-http
        url: http://127.0.0.1:43217/mcp
```

`serverName` 共享命名空间，选不冲突的新名字；独立行不接受 `enabled`。不要整份覆盖 `servers`，不要动现有插件或其他服务器，也不要改造/抢占别的端口 **4000** 集成。默认只使用自己的 `43217`。该语法和字段是按 DSH mcp-manager 文档核对，**未在本文写作时装入真实 DSH profile 联调**；apply 方式以所用版本为准。

### 通用 stdio JSON

[mcp.stdio.json](../../examples/mcp.stdio.json) 可用 `command`: `D:\\...\\.venv\\Scripts\\stata-workbench.exe`，`args`: `["mcp"]`，并在 `env` 写明 `SWM_EDITION`、`SWM_STATA_HOME`、`SWM_PYSTATA_PATH`、`SWM_PYTHON`、`SWM_DATA_DIR`、`SWM_ALLOWED_ROOTS` 的真实 Windows 绝对路径。JSON 要双反斜杠，`SWM_ALLOWED_ROOTS` 用 `;` 分隔；没有自动 `%VAR%` 或 `$VAR` 展开。当前项目依赖的 MCP stdio SDK 客户端只继承少量系统环境白名单再合并 `server.env`，所以请显式传 `SWM_*`。其他客户端 schema 不同时只取 `command`/`args`/`env` 等概念映射。不要同时给一个条目配 command 与 URL；一个 stdio 启动不要带 `--port`。配置模板中无任何真实密钥，v0.1.0 不需要本项目 API Key。

## 6. 配置自检清单

- [ ] Windows 是实际被支持的操作系统测试范围；Python 是 3.11.15 探针环境，Stata 是用户自行安装的 19.5 MP + PyStata（其他组合需另行验证）。
- [ ] 非 editable 本地安装，命令入口可输出版本；不依赖损坏的 `.pth`。
- [ ] `doctor` 各项路径正确，记住它不验证 license/真实初始化。
- [ ] `SWM_ALLOWED_ROOTS` 含演示目录、脚本所在的 `.do` 访问路径和数据目录；`run_file.file` 是服务端可见绝对路径。
- [ ] `SWM_DATA_DIR` 私有；日志不提交；不在客户端或仓库保存真实凭据。
- [ ] HTTP 客户端连 `/mcp` 而非 `/health`；stdio 客户端不自行加 URL；默认 HTTP 端口不与其他服务冲突，不自动接管 4000。
- [ ] 已读[工具与终态](tools.zh.md)和[排错](troubleshooting.zh.md)，知道超时或强制取消后必须新建会话。
