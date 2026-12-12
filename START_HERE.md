# 验收台

> 这个文件由 `scripts/init_pet.py` 自动生成。**按顺序跑完 6 步**，再进入任何正式使用。

- **初始化时间**：2026-12-11T16:43:24Z
- **你的原话**：验一键安装
- **引擎状态**：已就位

---

## 必跑 6 步

### 第 0 步 · 装 Python 依赖（引擎需要，只做一次）

引擎是 Python 写的。**没装依赖之前，门禁与健康检查会报 `ModuleNotFoundError`。**

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r engine/requirements.txt
```

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r engine/requirements.txt
```

> 若 `engine/` 还没就位，先跳过本步——桌宠前端可独立启动，只是暂时没有记忆与门禁能力。

### 第 1 步 · 让它认识你（最重要）

刚装好的它**还不知道你是谁**：称呼与口吻是"待设定"状态，不是预设某个名字。

直接对助手说：

```text
开始初始化设定
```

它会按 `init/ONBOARDING_PROMPTS.md` 的四层问你——**怎么称呼你、它用什么口吻、默认怎么分工、第一件想做的事**。答完它会写进 `ONBOARDING_PROFILE.json`，并同步到桌宠的身份。

### 第 2 步 · 绑定当前窗口会话（每个新窗口一次）

门禁要求每个 shell 窗口固定一个 `DWS_SESSION`，否则 route/execute 会被 `session_unbound` 拦住。

```powershell
powershell -ExecutionPolicy Bypass -File .\init_session.ps1
```

```bash
source ./init_session.sh
```

这两个脚本会：随机生成 `DWS_SESSION` → 写入当前 shell → 跑一次 gate 验收。

### 第 3 步 · 确认门禁 posture

上一步 gate 会打印一段 JSON。**只看两处、四个字段**：

**① `session_contract`（判断"窗口绑上了没"）**

| 字段 | 期望值 | 不对时的含义 |
|---|---|---|
| `dws_session_env_set` | **`true`** | `false` = 当前 shell 没有 `DWS_SESSION`，后续全被拦 |
| `resolved_session_id` | **与 `$env:DWS_SESSION` 一致** | 不一致 = 串窗 |

**② `execution_guard`（判断"现在能不能动"）**

| 字段 | 期望值 | 含义 |
|---|---|---|
| `allow_execute` | 首次 **`false` 是正常的** | `false` + `reason: route_required` = 必须先 route，不是错误 |
| `allow_route` | **`true`** | `false` = 看 `reason` |

**顺手看一眼**：`gate` 是 `clear` / `idle` / `agent_active`（出现 `session_unbound` 就是没绑上）；`governance_stage` 是 `clear`。

> ⚠️ **新手最容易误判的一点**：看到 `allow_execute: false` 不要以为装坏了——它在说"你要先 route"。真正的错误信号是 `dws_session_env_set: false`。

### 第 4 步 · 最小烟测

```bash
python engine/scripts/workspace_init.py --smoke-test
```

返回 code 0 + gate 输出含 `session_id` 即门禁通过。

### 第 5 步 · 启动桌宠

**双击桌面上的「硅炁桌宠」快捷方式**（推荐，无黑窗），或直接双击仓库根目录的 `PetLauncher.exe`；命令行等价：`npm start`。

| 场景 | 用哪个 |
|---|---|
| 首次启动 / 已在跑（幂等，不会开第二只） | 桌面「硅炁桌宠」/ `PetLauncher.exe` |
| 改了前端要重开 | `restart_pet.cmd`（会闪一下黑窗，有日志，排错用） |
| 只关不开 | `powershell -File scripts\restart_pet.ps1 -NoStart` |

**启动器是仓库根目录的 `PetLauncher.exe`**（源码 `tools/launcher/PetLauncher.cs`，`tools\launcher\build.cmd` 可重编译）。
它用 `CreateProcess` + `DETACHED_PROCESS` 拉起 electron，不挂任何控制台——关掉启动器、关掉快捷方式、关掉黑窗，桌宠都继续跑。
启动失败时不弹看不懂的错误码：详情写进 `logs\launcher.log`，界面上只有一句人话提示。
快捷方式丢了可跑 `powershell -File tools\launcher\create_shortcut.ps1` 重建。

启动后**托盘里有图标**：右键可显示/隐藏、刷新形象、退出；关掉桌宠窗口＝退出程序。

桌宠会连本地引擎；引擎没起来时，桌宠以**降级模式**运行（能聊天、能共振，但没有记忆与门禁能力），并在界面上明说，不伪造。

---

## 你可以直接对助手说

- **「开始初始化设定」** → 必做第一步
- 「确认一下门禁正常吗」→ 它会跑 gate 并解读
- 「我上次改的那个文件是什么」→ 它从记忆里捞（引擎就位时）
- 「我要专注 25 分钟」→ 进入共同专注

---

## 附加文件

| 文件 | 作用 |
|---|---|
| `ONBOARDING_PROFILE.json` | 你的初始化设定（称呼/口吻/分工/目标） |
| `init/ONBOARDING_PROMPTS.md` | 四层提问模板 |
| `init/profile.schema.json` | 设定文件的校验标准 |
| `init_session.ps1` / `.sh` | 会话自举（每个新窗口跑一次） |

---

## 最小可用（如果只想先看看）

```bash
npm start
```

不需要引擎、不需要配置。它会出现，会说话，会共振——但**不会记得你**。要它记住你，走完第 0 步和第 1 步。