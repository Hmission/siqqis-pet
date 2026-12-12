# UI 音效来源与许可（sfx-credits）

> 状态：**本仓自产（纯合成）**，无第三方素材。2026-12-12 起生效。

## 一、当前这套

| 槽位 | 文件 | 用途 | 触发点 |
|---|---|---|---|
| `task` | `public/sfx/task.wav` | 新任务进入 / 任务焦点变化 | `updateSystemFeed`（task 水位变化） |
| `done` | `public/sfx/done.wav` | 任务完成 / 闭环 / 新形象入橱 | `handleLifeEvents`、工坊成功 |
| `waiting` | `public/sfx/waiting.wav` | 需要大王确认 | `activity=waiting`、`PermissionRequest` |
| `alert` | `public/sfx/alert.wav` | 告警 / 失败 / 生命服务断流 | `activity=alert`、断流提示 |
| `info` | `public/sfx/info.wav` | 新通知 / 大王消息未读 +1 | `updateSystemFeed`（notif 水位） |
| `social` | `public/sfx/social.wav` | 来信 / 好友 | `updateSystemFeed`（social 水位） |
| `system` | `public/sfx/system.wav` | 小宠上下线等轻提示 | 预留（当前由通知栈 system 类驱动） |
| `ui` | `public/sfx/ui.wav` | 面板开合 | **默认关**（`siqqis_sfx_ui=0`） |

- 生成脚本：`tools/gen_sfx.py`（numpy 合成，44.1kHz / 16bit / 单声道 / 峰值 −6 dBFS）
- 许可：随代码 **MIT**，可商用、可改、无需署名。
- 合计体积：约 200KB。

## 二、门槛与纪律

- 只在**事件跳变**时响；轮询同状态、动作播放、hover 一律不响。
- 同类 1.2s 限流，跨类 350ms 缝；静音 / 音量 / 界面音都存 localStorage。
- 静音快捷键：`Ctrl/Cmd + Shift + M`；开关也在「皮肤 → 声音」。

## 三、想换成更二次元的包（可选）

契约固定：**文件名不变，同名覆盖即可**，代码零改动。

候选（按推荐度）：

1. BOOTH「かわいい効果音パック40種」— 免费 / 商用 OK / 无需署名，含通知·チャイム·キラキラ等
   <https://booth.pm/zh-tw/items/9125304>
2. Kenney *Interface Sounds*（68 个，CC0）— <https://kenney.nl/assets/interface-sounds>
3. Kenney *51 UI sound effects*（CC0）— <https://opengameart.org/content/51-ui-sound-effects-buttons-switches-and-clicks>
4. Lokif *GUI Sound Effects*（CC0）— <https://opengameart.org/content/gui-sound-effects>

替换后必须：
- 在本文件登记「槽位 ← 原包文件名 + 许可 + 是否需署名」；
- 同步更新 `ASSETS_LICENSE` 第五节；
- 转成 44.1kHz/16bit 单声道、峰值 −6dBFS、单文件 ≤600ms（超了就把静音头尾裁掉）。

## 四、可复现

```bash
python tools/gen_sfx.py            # 默认写 apps/pet/public/sfx
python tools/gen_sfx.py --out tmp # 试听对比
```

改音高关系就改 `tools/gen_sfx.py` 里的 `build()`（大调五声，音越高越「俏」；低音两连下行是告警）。