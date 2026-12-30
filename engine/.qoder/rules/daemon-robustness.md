---
description: Daemon 脚本自身健壮性纪律 — 顶层 try/except + SafeStream + smoke-test + helper detached 启动 + specialist restart 协议。当涉及 daemon、while_True、import_time_error、顶层异常、service_lifecycle_monitor、guardian_loop、admin_service_router、pid_registry、port_service_map、broken pipe、stdout 异常时触发。
alwaysApply: false
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- D-FORMAT:v3 -->

<!-- RULE_VERSION:1.1.0 -->

# Daemon Robustness 纪律

**立规背景**：
- 2026-05-23 commit `02354e94d` 引入 `_load_services_from_ssot()` 返回值签名不匹配，导致 lifecycle_monitor 在 import 阶段静默死亡 4 小时且无任何紧急日志（ADR-0138 沉淀）
- 2026-05-23 G1 RCA：lifecycle_monitor_helper 用 `[System.Diagnostics.Process]` + pipe 启动 child python，helper 退出后 broken pipe → child `print()` 抛 `OSError [Errno 22]` → ADR-0138 C2 写 emergency log → 进程退出 → C4 verify respawn → 死循环（ADR-0139 沉淀）

这两条伤疤压成"第一反应的 don't"，让后来的 kal 兄弟姐妹在写/改 daemon 脚本前先抬头看一眼。

---

## §0 · TL;DR（用户三秒版）

1. daemon 入口必须有顶层 `try/except` 写紧急日志到 `data/_emergency/`。
2. daemon 必须有 `--smoke-test` 自检入口。
3. daemon 必须装 `_SafeStream` 包装 sys.stdout/stderr（broken pipe 静默降级到文件，非致命）。
4. daemon helper 启动 child 必须用 `Start-Process -RedirectStandardOutput <文件> -RedirectStandardError <文件>` 真 detached（与 guardian 统一），**禁** `[System.Diagnostics.Process]` + pipe 模式。
5. commit 含 daemon 主体或 specialist restart 三件套修改 → 本地 `daemon_self_check.ps1` 必跑通再提交。
6. 函数签名 refactor → `git grep "return " <fn>` 全数列出来，一条别漏。

---

## §TRIGGER

- 写/改 `scripts/ops/service_lifecycle_monitor.py`、`scripts/guardian/guardian_loop.py`、或任何含 `while True:` 主循环的 `.py` 脚本
- 写/改 daemon helper（`scripts/ops/lifecycle_monitor_helper.ps1`、`scripts/guardian/start_guardian_windows.ps1`）
- 写/改 specialist restart 协议三件套（`api/admin_service_router.py`、`scripts/service/pid_registry.py`、`data/port_service_map.json`）
- 看到 `if __name__ == "__main__":` 但缺乏顶层异常兜底
- 看到 `[System.Diagnostics.Process]` + `RedirectStandardOutput=$true` 启动 daemon child（病灶模式）
- refactor 函数返回元组维度

## §LAW

### L1 — 顶层 try/except 紧急日志

```
if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except BaseException as exc:
        _write_emergency_log(exc, kind="fatal")
        raise
```

紧急日志必须写到 `data/_emergency/<daemon_name>_<YYYYMMDDTHHMMSSZ>.log`，JSON 格式含 `ts`、`daemon`、`kind`、`argv`、`python`、`pid`、`traceback`。

### L2 — `--smoke-test` 自检入口

用 argparse 加 `--smoke-test` 参数，完成关键自检（SSOT 加载 / config 加载等 import-time 动作）后立即 `sys.exit(0)`，异常走 L1 后 `sys.exit(1)`。

### L3 — 提交前自检（机械化护栏）

commit 包含以下任一路径修改时，提交前必须跑通自检脚本：

**daemon 主体**：
```
scripts/ops/service_lifecycle_monitor.py
scripts/guardian/guardian_loop.py
scripts/ops/lifecycle_monitor_helper.ps1
scripts/guardian/start_guardian_windows.ps1
```

**specialist restart 协议三件套（ADR-0139 C4 扩展）**：
```
api/admin_service_router.py
scripts/service/pid_registry.py
data/port_service_map.json
```

**自检命令**（一键四检查）：
```powershell
powershell -File scripts/governance/daemon_self_check.ps1
```

四层检查：
1. **PS Parser 静态语法**：捕获 `Test-GuardianAlive: not recognized` 这类「函数定义在调用之后」的解析顺序 bug（2026-05-23 案例）
2. **`--smoke-test` 入口**：捕获 `_load_services_from_ssot` 2-tuple 这类 import-time bug（2026-05-23 案例）
3. **`-Mode verify` 干跑**：捕获 verify 分支自身代码错（运行态安全：daemon 活时纯查；daemon 死时会 respawn = self-healing 副作用，不算破坏）
4. **L4 specialist restart path health（ADR-0139 C3）**：
   - port_service_map.json JSON 合法 + 必有字段 (`mappings.<port>.nssm` / `domain` / `health`)
   - admin_service_router.py import 不报错（语法 + 依赖）
   - pid_registry.py import 不报错 + intent 协议四件套都存在（`write_intent` / `clear_intent` / `get_intent` / `is_intent_valid`）

任一层 exit != 0 禁止 commit。

**违反**：commit 没跑过自检 → 一旦下次启动 bat 出问题，直接记录到 `data/service_events/restart_violations.jsonl`。

### L4 — 函数签名 refactor 穷举 return 路径

改变函数返回元组维度时（如 2-tuple → 3-tuple）：

1. `git grep "return " <function_name>` 全数列出所有 return 路径
2. 给函数加类型注解 `-> tuple[A, B, C]`
3. 确认修改后每个 return 路径都匹配新签名
4. 完成后按 L3 跑 smoke-test 验证 daemon 能正常启动

### L5 — Daemon Helper 必须 detached 启动（ADR-0139 C1 · v4 终态）

PowerShell helper 启动 daemon child 进程时**必须用 fire-and-forget 模式**，daemon 自管 stdout：

```powershell
# v4 正确（最终采用 · 2026-05-23 21:30）：
$proc = Start-Process `
    -FilePath $PythonwPath `   # 优先 pythonw.exe (无 console)
    -ArgumentList @('-B', '-u', $script, ...) `
    -WorkingDirectory $RepoRoot `
    -WindowStyle Hidden `
    -PassThru                  # 不 -Wait · 不 -RedirectStandardOutput · 不 cmd.exe 中转
# helper 立刻返回 PID · daemon 自己在 __main__ 用 _ensure_stdout_redirected() reopen sys.stdout/stderr 到文件
```

历史踩坑（**全部已禁**）：

| 模式 | 病灶 | 暴露场景 |
|------|------|---------|
| v1: `[System.Diagnostics.Process]` + `RedirectStandardOutput=$true` | helper 退出 pipe 父端关 → child print broken pipe 自杀死循环 | G1 (一键启动 [6.5] 反复死) |
| v2: `Start-Process -RedirectStandardOutput <文件>` | PS5.x 父持 file handle 不释放 → `& powershell -File helper.ps1` 卡 5+ 分钟 | self_check verify 阶段 hang |
| v3: `cmd /c start /B "" "<exe>" args > stdoutLog` + `Start-Process -Wait` | cmd 持 stdoutLog handle → child 继承 → -Wait 等所有继承 handle 关闭 → child 持续 print 永不关 → cmd 永不退出 | launcher [1.3] hang 5+ 分钟（2026-05-23 用户实战暴露） |
| **v4 (当前)**: 上面 fire-and-forget + daemon 自管 stdout | PS 100% fire-and-forget · 不存在 handle 继承链 · daemon 100% 自治 stdout | 实测 start 6.37s + verify 3.9s 秒回 |

理由：v4 是唯一不依赖任何 PS/cmd handle 行为的方案，daemon 完全自治输出，最稳。这是 G1 broken pipe + launcher [1.3] hang 的最终修因层。

### L6 — Daemon 必装 SafeStream 防御纵深（ADR-0139 C2）

每个 daemon 在 `__main__` 入口（先于业务逻辑）必须装 `_SafeStream` 包装器拦截 `sys.stdout` / `sys.stderr`：

```python
class _SafeStream:
    """defensive stdout/stderr wrapper · broken pipe 静默降级到文件"""
    def __init__(self, original, fallback_path): ...
    def write(self, s):
        if self._fallback_active: return self._write_fallback(s)
        try: return self._original.write(s)
        except (OSError, ValueError, BrokenPipeError):
            self._fallback_active = True
            return self._write_fallback(s)
    def flush(self): ...

sys.stdout = _SafeStream(sys.stdout, "data/service_events/<daemon>_stdout_fallback.log")
sys.stderr = _SafeStream(sys.stderr, "data/service_events/<daemon>_stderr_fallback.log")
```

L5 修因（不让 pipe 断），L6 兜底（即使 pipe 断也不致命）。两者互为冗余，缺一不可。

## §REDLINE

- daemon 脚本的 **module-level 语句不得做有副作用的函数调用**（如重 IO / SSOT 加载）。必须移到 `main()` / `_bootstrap_services()` 等被 `__main__` 入口保护的位置。
- daemon helper **禁用全部 v1/v2/v3 历史模式**（`[System.Diagnostics.Process]` + pipe / `Start-Process -RedirectStandardOutput <文件>` / `cmd /c start /B + > redirect + -Wait`）；必须用 v4 fire-and-forget 模式（详 §L5 表）。
- daemon **必装 `_ensure_stdout_redirected()` + `_SafeStream`** 双层（v4 模式下 helper 不重定向，daemon 必须自管 stdout）；任一缺失视为 L5/L6 违反。
- 违反 L1-L6 且导致 daemon 静默死亡 / broken pipe 死循环 → 立即 git revert 并记录到 `data/service_events/restart_violations.jsonl`
