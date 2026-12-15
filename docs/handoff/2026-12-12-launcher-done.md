# 桌宠「无黑窗启动器」闭环记录（2026-12-12 21:40）

> 更名记录（2026-12-15）：启动器产物已由 `PetLauncher.exe` 更名为 **`硅炁桌宠.exe`**（构建/快捷方式/打包/文档一律用新名；下文旧名仅作历史记录）。
>
> 接 `2026-12-12-launcher-handoff.md`。本窗口完成：**换掉 wscript 路线，做最小 WinExe 启动器**，全项验收通过。

---

## 1. 结论

- 新入口：**`F:\SiqqisPet\PetLauncher.exe`**（双击无黑窗），桌面快捷方式「硅炁桌宠」已重建指向它。
- 产品本体（`apps/pet/main.js` 窗口/托盘逻辑）**一行未动**。
- 旧的 wscript/.vbs 路线不再使用（文件仍在 `docs/wip/launchers/` 留作证据）。

## 2. 改了什么

| 文件 | 内容 |
|---|---|
| `tools/launcher/PetLauncher.cs` | 新增。最小 WinExe：找仓库根 → 判重（本仓 electron 已在跑则静默退出）→ `CreateProcess` + `DETACHED_PROCESS \| CREATE_NEW_PROCESS_GROUP` 拉起 → 轮询 ≤20s 确认 → 失败写 `logs/launcher.log` + 一次人话 MessageBox |
| `tools/launcher/build.cmd` | 新增。用系统自带 `csc.exe` 编译（无需 SDK），带产品图标 `apps/pet/pet.ico` |
| `tools/launcher/create_shortcut.ps1` | 新增。重建桌面快捷方式 |
| `PetLauncher.exe` | 新增（编译产物，9KB，入库保证双击即用） |
| `scripts/restart_pet.ps1` | **根因修复**：taskkill 对已消失 PID 写 stderr，`$ErrorActionPreference='Stop'` 下变成终止错误 → 脚本中止、杀了没起、rc=1（实测复现）。改为 `cmd /c taskkill ... 1>nul 2>nul`；Process.Start 失败也改成人话提示 |
| `START_HERE.md` / `README.md` | 启动入口改为 PetLauncher.exe / 桌面快捷方式 |

## 3. 根因（两条，都有实测证据）

1. **restart_pet.ps1 的偶发 rc=1**：多进程逐个 taskkill 时，主进程一杀、子进程 PID 随即消失，
   下一次 taskkill 报 `ERROR: process not found` → NativeCommandError 在 Stop 策略下**中止整个脚本**，
   于是"进程杀了、新的没起、rc=1"。修复前实测 5 次里 1 次命中（petProcs=0, rc=1）。
2. **wscript/.vbs 路线本身**：rc 0/1/-196608 不定 + 编译期语法坑（UTF-16/引号），已弃用，不再碰。

另一个设计坑（实现时发现并修掉）：失败弹窗一度在持有 named mutex 时弹出，
弹窗不关则后续所有双击都静默退出（日志 `another launcher instance`）。现在 **mutex 只保护启动竞态，失败弹窗在释放 mutex 之后弹**。

## 4. 验收证据（2026-12-12 实测）

| 项 | 结果 |
|---|---|
| 双击（桌面快捷方式）3 次 | 全部 rc=0、无弹窗、无 launcher 残留进程；桌宠 4 进程；electron 出现 253/46/57 ms |
| 托盘图标 | UI Automation 在溢出面板找到 `硅炁桌宠 spike` |
| `taskkill /T` 启动器树 | 桌宠 4 → 4 存活 |
| 连续 5 次重启（含停止，restart_pet.ps1 全流程） | 全 rc=0；2552/3981/3737/2947/3610 ms，max 3981 ms ≤ 6s |
| 失败路径（模拟依赖缺失） | 只弹一条人话：「桌宠的依赖还没装好。请先在桌宠文件夹里运行 npm install，装好后再双击。」rc=1，详情在 `logs/launcher.log`（UTF-8） |

## 5. 备注

- 启动器幂等：已在跑时双击直接静默退出（不会开第二只）；并发双击由 named mutex 串行化。
- `start_pet.cmd` / `restart_pet.cmd` 保留为命令行/排错入口（会有黑窗，这是预期）。
- 重编译启动器：`tools\launcher\build.cmd`。