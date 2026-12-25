# 接力：桌宠「无黑窗启动器」这条链没修好（2026-12-12 21:20）

> 交接对象：下一个窗口的智能体。**产品本体是好的，坏的只有"启动器"这一条链。**
> 大王已明确：本窗口停止折腾启动器，交给下一个窗口。

---

## 0. 一眼结论

- 桌宠本体、UI、小宠、通知、对话、共振都正常；`start_pet.cmd` 能起来（会闪一个黑窗）。
- **「双击、无黑窗、还带托盘」那套启动器没做成**：`.vbs` 走 wscript 这条路在这台机器上退出码不稳定，弹的对话框吓到大王了。
- **已撤**：桌面快捷方式（删除）、两个 `.vbs`（移到 `docs/wip/launchers/`，不再在根目录可双击）。
- 现在唯一推荐入口：**`F:\SiqqisPet\start_pet.cmd`**（有黑窗，但稳）。

---

## 1. 仓库与提交

| 仓 | 路径 | HEAD |
|---|---|---|
| 产品仓 | `F:\SiqqisPet` | `5e7ee15`（+ 本次：vbs 移入 `docs/wip/launchers/`） |
| 母仓 | `F:\SIQQIS_CORE` | 指针 `config/siqqis_pet_limb.json` 跟到产品仓提交 |

本窗口已闭环、**不要重做**的部分：
- UI 统一件（胶囊/卡片/通知栈/对话窗/音效）— 见 `docs/audit/2026-12-12-pet-ui-closure-audit.md`
- 小宠：CSS 嵌套修复、按槽宽自适应缩放、层级（z 10 > 大宠 2）
- 旧对话链路退役（V35）、工坊能力化（V34）、死代码门 `scripts/lint_frontend.mjs`
- 契约测试靶子已从旧仓改指产品仓（`tests/pet` → `scripts/pet/pet_paths.py`）

---

## 2. 失败现场（原样记录）

| 次 | 现象 | 退出码 |
|---|---|---|
| 1 | WSH 弹框：`脚本 F:\SiqqisPet\restart_pet.vbs 第 21 行 未结束的字符串常量 800A0409` | 编译器错误 |
| 2 | 双击桌面图标：`桌宠启动失败，退出码 -196608` | `-196608` = `0xFFFD0000` |
| 3 | 手工 `cscript restart_pet.vbs` | 时快时慢：0.5s / 12s / 30s 超时 |

`-196608` 不像脚本业务返回（脚本只会 0/1），更像 PowerShell 启动/终止异常码。

---

## 3. 已试过、**别再重复**的路

| 尝试 | 结果 | 结论 |
|---|---|---|
| `.vbs` 里 `sh.Run("powershell -File "...")`, 0, True | rc 不稳（0/1/-196608） | **放弃 wscript 这条路** |
| `.vbs` 用 `"""` 拼引号 | 语法炸过（800A0409 的另一半原因） | 要写就用 `Chr(34)` 拼 |
| `.vbs` 存 UTF-8 无 BOM | 中文被按 ANSI 读，字符串裂开 | **必须 UTF-16（带 BOM）或纯 ASCII** |
| `.vbs` 里多行 `_` 续行的 MsgBox | 又一处易碎点 | 单行 MsgBox |
| `Start-Process -FilePath electron.exe` | 子进程挂在调用者控制台 → **关黑窗即死** | 不能用 |
| `Win32_Process.Create`（WMI） | 能脱离控制台，但这台机器 WMI 被 hook 抢，偶发卡 20s+ | 可用但不稳 |
| `cmd /c start "" exe .`（在 PowerShell 里 `&` 捕获输出） | 子进程继承 stdout → **父进程挂 77s** | 不能用捕获方式调用 |
| `[System.Diagnostics.Process]::Start($psi)` + `UseShellExecute=$true` | 快（1–6s）且脱离控制台；但整条链仍出现过 rc=1 | **方向对，但没调通到可用** |

---

## 4. 下一位的建议（择一，别再混着来）

**A. 最省事（推荐先上）**
桌面快捷方式直接指向 `F:\SiqqisPet\start_pet.cmd`，接受 1–2 秒黑窗。稳定、零维护。
（若要「已在跑就不重复开」，在 `start_pet.cmd` 里加一句 `tasklist` 判重即可。）

**B. 真做 GUI 启动器**
写一个最小 **WinExe**（C# `System.Windows.Forms` 不出窗口 / Rust / Go 都行）或 `mshta` 包一层，
**不要用 wscript**。逻辑只有：枚举本仓 electron → 杀 → `CreateProcess`（`DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP`）拉起。
这样天然不继承控制台、不阻塞、失败可以自己弹原生对话框。

**C. 先取证再改**
把弹框改成写日志：vbs 里 `sh.Run` 前后各写一行（cmd/rc/时间），
PS 里 `$PSCommandPath`、`$LASTEXITCODE`、`$Error[0]` 全落 `logs/launcher.log`，
拿三次失败的真实记录再决定走 A 还是 B。

---

## 5. 验收标准（谁做都要过）

1. 双击入口 **3 次**：无弹窗、桌宠在跑（4 个 electron 进程）、托盘有图标。
2. **关掉启动器窗口后桌宠仍活着**（用 `taskkill /T` 杀掉启动器 cmd 树，检查新 PID 存活）。
3. 连续 5 次启动/重启，耗时稳定 ≤6s。
4. 失败时**不弹**看不懂的码，只写日志 + 人话提示。

---

## 6. 现场速查

```powershell
# 桌宠在不在（只认本仓 electron）
Get-Process electron | Where-Object { $_.Path -ieq 'F:\SiqqisPet\node_modules\electron\dist\electron.exe' }

# 推荐入口
F:\SiqqisPet\start_pet.cmd

# 只关不开
powershell -File F:\SiqqisPet\scripts\restart_pet.ps1 -NoStart

# 死代码门 / 布局门
node F:\SiqqisPet\scripts\lint_frontend.mjs
node F:\SiqqisPet\test\ui_layout.check.mjs
```

---

## 7. 一句提醒

启动器的失败**不影响产品功能**；别因为它去改 `main.js` 的窗口/托盘逻辑（那部分已验证正常：
`new Tray(...)`、`win.on("closed") → app.quit()`）。只修「怎么把进程拉起来」这一件事。