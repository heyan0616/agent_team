# Windows 受限环境兼容性评估与落地（2026-12-25）

## 结论

原方案的大方向合理，可以在本仓库落地；但它不是“改两行就能完成”，并且有两处需要修正：

1. **Windows 的 Job Object 失败必须 fail-closed**，但 POSIX 上的 `resource.setrlimit` 失败不能
   跟着变成致命错误。macOS 上降低 `RLIMIT_AS` 会直接抛 `ValueError: current limit exceeds
   maximum limit`（即使当前进程 VSZ 约 435 MiB、请求 512 MiB 也不允许），如果把 import Guard
   与 `setrlimit` 的异常路径改得太严格，会让原本正常的 inline Skill 全部失败。因此 POSIX 保持
   best-effort 的 CPU/内存限制，Windows 才走严格失败。
2. **“子进程必须先等待、绑定成功后才执行用户代码”可以做到，但不必用 `CREATE_SUSPENDED`。**
   asyncio 的 `create_subprocess_exec` 在 Windows 上拿不到创建线程的句柄，强行用
   `win32process.CreateProcess` 会绕开标准 asyncio 子进程生命周期。当前实现让受信任的
   harness 子进程在**读取、编译和执行用户代码之前**创建并绑定自己的 Job Object；任何一步
   失败就打印 `__SKILL_UNAVAILABLE__` 并以专用退出码结束，父进程映射为
   `runtime_unavailable`。用户代码没有任何执行机会，安全语义等价；harness 本身是仓库代码，
   不在用户可控的 import/执行阶段。

此外，原清单里提到的 `WINDOWS_RECOVERY.md` 在本仓库不存在，本文不依赖该文件或任何备份覆盖。

## 已实施的修改

### 1. Inline Python Skill sandbox（[backend/app/runtime/skill_runtime.py](../backend/app/runtime/skill_runtime.py)）

- `resource` 改为可选 import；Windows 不进入 POSIX 的 `preexec_fn` / `start_new_session` 分支。
- Windows 子进程使用 `CREATE_NO_WINDOW`，环境变量只保留 Python 运行所需的最小集合
  （`SYSTEMROOT`、`WINDIR`、`COMSPEC`、`PATHEXT`、`PATH`、`TEMP`、`TMP`）。
- 受信任 harness 在读取/compile/exec 用户入口之前执行 `_install_windows_job()`：
  - 创建 Job Object，读取 `JobObjectExtendedLimitInformation`；
  - 设置 `JOB_OBJECT_LIMIT_JOB_TIME | JOB_OBJECT_LIMIT_PROCESS_MEMORY |
    JOB_OBJECT_LIMIT_JOB_MEMORY | JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`；
  - `PerJobUserTimeLimit = timeout_seconds * 10_000_000`（Windows 100ns 单位），
    `ProcessMemoryLimit` 与 `JobMemoryLimit` 均为 384 MiB；
  - `AssignProcessToJobObject(job, GetCurrentProcess())` 成功后才加载用户入口；
  - `pywin32` 缺失、创建/查询/设置/绑定任一失败：关闭句柄、不执行用户代码，父进程收到
    `runtime_unavailable` 错误。
- `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` 保证 harness 退出（正常退出、异常或超时后被父进程
  kill）时清理它创建的子孙进程。它不等价于“父进程意外死亡时子进程立即消失”：job 句柄在
  harness 自己手里，父进程仍然需要 wall-clock 看门狗确认超时；这一点在原清单里没有说清。

### 2. 依赖与测试

- [pyproject.toml](../pyproject.toml) 增加条件依赖 `pywin32>=306; sys_platform == "win32"`；
  macOS/Linux 不安装 pywin32。
- [backend/tests/test_windows_compat.py](../backend/tests/test_windows_compat.py) 新增 7 个测试，
  通过假的 `win32job` / `win32process` 模块验证：
  - 限制值、flags 与在绑定后执行；
  - SetInformation 失败、AssignProcess 失败时 fail-closed 并关闭句柄；
  - 缺少 pywin32 时的错误；
  - Windows 最小环境变量；
  - 不可用协议映射到 API 的 `runtime_unavailable`；
  - 无限循环在数秒内被终止。
- 不能把这些 mock 测试等同于“已在 Windows 上验证 Job Object 生效”。真实 Windows 主机上
  仍需按下方清单做一次冒烟；本机是 macOS，无法伪造内核级 Job Object 的内存/时间行为。

### 3. 前端 WASM 构建

- [frontend/package.json](../frontend/package.json) 增加 top-level `overrides`：
  `rollup -> npm:@rollup/wasm-node@4.71.1`、`esbuild -> npm:esbuild-wasm@0.21.5`。版本是按当前
  Vite 5.4.21 的依赖范围选的，不是取最新版。
- 重新生成 [frontend/package-lock.json](../frontend/package-lock.json)，删除了所有
  `@rollup/rollup-*` / `@esbuild/*` 平台原生包条目；`npm ci` 可复现。macOS 上仍会装
  chokidar 的 optional dependency `fsevents`（带 `fsevents.node`，仅 darwin），Windows 不会
  安装这个包；Vite 构建实际使用的 `rollup` / `esbuild` 已经是 WASM 包，没有 `.node`。
- 在 macOS 上用 Node 25 / npm 11 验证了干净的 `npm ci` + `npm run build`（2.32s）和 Vite
  dev server（`/`、`/src/main.tsx`、`/src/pages/Agents.tsx` 均 200）。`npm run build` 的
  `tsc -b` 也正常通过。
- 代价：所有平台都用 WASM 版 Rollup/esbuild，构建速度比原生实现慢一点，但本仓库这个体量
  实测差异很小。若公司策略连 WebAssembly 也拦截，这条路径不可行；替代方案是在可运行 Node
  的机器/CI 上预构建 `frontend/dist`，Windows 运行环境只托管静态产物，不跑 Node。

### 4. Windows 启动命令

- 在 [README.md](../README.md#windows-受限环境) 增加了 PowerShell 示例：
  设置 `PYTHONPATH` 为 `backend`，用 `.venv\Scripts\python.exe -m app.cli serve`，不依赖
  `.venv/bin/nexus` 或 editable install 生成的 `nexus` shim。
- 同一写法适用于 `worker`、`validate`、`migrate-postgres`（把子命令换成对应命令）。

## 其他检查结果

- 全局搜索 `resource`、`fork`、`forkpty`、`termios`、`fcntl`、`pwd`、`grp`、`start_new_session`、
  `preexec_fn`、`os.killpg` 等 POSIX-only 调用：除已修改的 Skill sandbox 外，只剩
  [backend/app/cli.py](../backend/app/cli.py) 的 `signal.SIGINT/SIGTERM` 优雅退出和
  [backend/tests/test_queue.py](../backend/tests/test_queue.py) 的跨进程测试信号；Windows
  的 signal 模块支持 SIGTERM，且该测试只在设置 PostgreSQL 的集成测试里执行。没有发现其他
  直接阻塞 Windows 的 `resource` / fork 用法。
- 启动脚本和文档里的 `.venv/bin/python` 仅表示 POSIX；Windows 用 `.venv\Scripts\python.exe`。
- Docker 路径没有在本次改动中验证；它属于可选部署方式，Windows 上要求 Docker Desktop /
  可用的容器环境，这不属于原清单的四项改动。

## 验证记录与真机验收清单

本机（macOS）验证结果：

```text
backend: 120 passed, 3 skipped
backend/tests/test_windows_compat.py: 7 passed
ruff check backend pyproject.toml: All checks passed
frontend: npm ci (203 packages) + npm run build: built OK; npm run build via tsc -b + vite build
```

在真实 Windows 主机上（建议在受限公司账号下）按顺序跑：

```powershell
py -3.11 -m venv .venv
.venv\Scripts\python.exe -m pip install -e ".[dev]"
.venv\Scripts\python.exe -c "import win32job, win32process; print('pywin32 OK')"
.venv\Scripts\python.exe -m pytest backend/tests/test_windows_compat.py -q
.venv\Scripts\python.exe -m pytest -q

cd frontend
npm ci
npm run build
npm run dev -- --port 5173
```

再在页面里创建并测试一个 inline Python Skill：

- 正常返回结果；
- 无限循环能在几秒内结束；
- `import win32job` 可用且没有 `runtime_unavailable`。

错误分支（SetInformation/Assign 失败、缺 pywin32）已由单元测试的假模块覆盖；真实 Windows
Job Object 的实际 384 MiB 内存限制和 CPU 时间限制仍需真机运行一次确认。若真机上
`runtime_unavailable` 的 `error` 显示 `pywin32 is unavailable`，检查公司 Python 源是否禁止安装
`pywin32` 的 Windows wheel；如果显示 `Windows Job Object setup failed`，通常是父进程已在限制
更严格、禁止 breakaway 的 Job Object 中，此时**不会**降级为无约束运行，这是有意的 fail-closed
行为。
