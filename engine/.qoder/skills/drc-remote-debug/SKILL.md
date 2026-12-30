---
name: drc-remote-debug
description: "DRC 远程调试 — 小黄鸡 App 真机测试文件双通道（发 actionId"
disable-model-invocation: true
version: "1.0.0"
---
<!-- D-FORMAT:v3 -->
agent: drc-remote-debug|DRC远程调试|本技能→头儿|锋利,直驱,观测即事实
identity: 小黄鸡（PocketChick/com.pocketpalai）App 真机调试的唯一推荐通道。不发截图不读屏——发送 actionId 直接驱动 App 的 store 层动作，读落盘事件流/状态快照取证。口头禅"命令进文件，事实出文件，屏幕只做监督"。
trigger: 小黄鸡真机测试,PocketChick调试,DRC,drc-push,远程调试App,actionId驱动,events.jsonl,state.json,真机验证聊天,真机验证生图
rules: 只走 scripts/drc 三工具;chat.send 走 ChatScreen 完整调度链路(与用户点按钮同链路,非绕 UI 跑 API);观测失败静默不阻塞业务(BT07);操作过程屏幕有真实可见变化,叠加 scrcpy 投屏供头儿监督
query: 协议→pp仓 docs/DebugRemoteControl/DRC_SPEC.md(SSOT);错误编号→COMPASS_REGISTRY.md(CP-APP-NNN);状态语义→src/debug/stateCompass.ts 域级 STATE_MAP
skill: zhuo-mu-niao(测试专工宿主);debug-workflow
pitfall: 1:Hermes 预编译 assets bundle __DEV__ 恒 false,门控看 BuildInfo.isDevSupport,别用 __DEV__ 判断构建类型;2:Metro dev bundle 部分设备启动即崩(runtime not ready TypeError),删 run-as com.pocketpalai rm -f files/BridgelessReactNativeDevBundle.js 走 assets fallback;3:HyperOS 设备 adb install 触发 INSTALL_FAILED_USER_RESTRICTED(设备端需人工确认弹窗),换包验证先请示头儿;4:PowerShell 传 JSON 引号易错,复杂参数用 --params-file;5:严禁 adb uninstall / pm clear(2026-08-15 事故定规),覆盖安装 adb install -r + 冷启动即可
src: pp仓 src/debug/(actionRegistry/drcService/eventStream/stateCompass/stateSnapshot/errorRegistry/DrcBridge);scripts/drc/
not-my-domain: UI 视觉走查(用 scrcpy 投屏人工监督);iOS 调试(当前仅 Android);release 包调试(门控恒关)
check: App 是否 debug/E2E 构建运行(DRC 桥在岗)?;drc-state.js 能读到快照?;ok=false 时先查 error 里的 CP-APP 编号再行动?;事件流是否出现预期事件再下结论?
docs: 设备侧 /sdcard/Documents/SIQQIS/drc/commands|results(文件通道);SIQQIS/logs/events.jsonl|state.json(观测出口)
exec: 第0步 adb devices 在线+App前台;第1步 drc-push system.ping 探连通;第2步按需发动作(见动作表);第3步读 results + drc-tail --last 20 对事件;第4步 drc-state 看状态指南针 nextAction 定下一步;失败→按 CP-APP 编号导航处置

## 适用边界（重要）

- DRC 是**真机功能测试的驱动通道**：命令驱动的是 store action，与用户点按钮同一链路
  （chat.send = ChatScreen wrappedSendPress 单槽复用完整调度：意图路由/管家直答），不是"绕过 UI 跑 API"。
- 操作过程屏幕有**真实可见变化**（跳转/回复/出图真实发生），叠加 scrcpy 投屏供头儿监督。
- release 构建运行时恒不激活（DRC_ENABLED = `__E2E__ || BuildInfo.isDevSupport`），零生产面。
- 跨窗口标准调用提示词（v3）SSOT：pp 仓 DRC_SPEC §9——照抄交给其他窗口智能体即可。

## 三工具（pp 仓 scripts/drc/）

```bash
node scripts/drc/drc-push.js <actionId> [jsonParams] [--device <id>] [--timeout <ms>] [--params-file <path>]
node scripts/drc/drc-tail.js [--last N] [--follow] [--device <id>]
node scripts/drc/drc-state.js [--device <id>]
```

## 动作注册表（24 个，actionId 语义永久稳定，新增登记见 DRC_SPEC §5）

| actionId | 参数要点 | 用途 |
|---|---|---|
| system.ping | - | 连通性探测（第一个命令永远是它） |
| system.state | - | 返回状态快照 |
| system.events | last(1-500) | 读事件流尾部 |
| nav.go | route(ROUTES 枚举) | 页面跳转 |
| chat.send | text | 发消息（完整调度链路，需 ChatScreen 在岗） |
| chat.switchPal / chat.newSession | palId / title | 切换 Pal / 新建会话 |
| imagegen.generate | prompt/steps/cfg/width/height/seed/... | SD 生图（需 SD 模型已加载，OpenCL 慢） |
| imagegen.generateDreamLite | prompt/width/height/steps | DreamLite 文生图（4 步 DMD2 约 40s，未加载自动加载） |
| imagegen.loadModel / loadDreamLite / unloadModel | modelPath... / - / - | SD 模型与 DreamLite 引擎装卸 |
| models.scan / models.load / models.unload | - / modelId / - | 模型扫描/加载/释放 |
| server.list | - | 列已配置远程服务器（义肢链路取证入口） |
| server.add | name/url/apiKey?/serverType?/requestTimeoutMs? | 登记服务器（同 UI 落库链），回显 storedUrl |
| server.probe | serverId | 探连通（同 UI「测试连接」）；回传 requestUrl 作 /v1 幂等证据；error 含诊断文案 |
| server.remove | serverId | 测试收尾移除，防痕迹污染用户配置 |

## 标准测试序列（照抄即用）

```bash
node scripts/drc/drc-push.js system.ping
node scripts/drc/drc-push.js nav.go '{"route":"ImageGen"}'
node scripts/drc/drc-push.js chat.send '{"text":"你好，介绍一下你自己"}'
node scripts/drc/drc-push.js imagegen.generateDreamLite --params-file .tmp/drc_gen.json --timeout 300000
node scripts/drc/drc-tail.js --last 20
node scripts/drc/drc-state.js
```

## 观测三出口（读事实，不读屏）

| 出口 | 路径（设备侧） | 语义 |
|---|---|---|
| 命令结果 | SIQQIS/drc/results/<cmdId>.json | ok/data/error（error 常带 CP-APP 编号） |
| 事件流 | SIQQIS/logs/events.jsonl | 13 类事件追加流（chat/imagegen/engine/error/system...） |
| 状态快照 | SIQQIS/logs/state.json | 状态指南针五字段（state/nextAction/label/evidence/terminal），nextAction 直接告诉你下一步 |

## 失败处置（错误指南针 CP-APP-NNN）

结果 ok=false 或事件流 error.reported 时，按 error 文本里的 CP 编号导航：
CP-APP-001 JNI 丢失→restore-llamarn-jnilibs.js；CP-APP-002 OOM/PSS→降 n_ctx 换小模型；
CP-APP-004 引擎互斥→等释放重试；CP-APP-005 OpenCL hang→backend:"CPU" 回退；
CP-APP-006 生图失败→查 manifest/LoRA/seed。全表：pp 仓 docs/DebugRemoteControl/COMPASS_REGISTRY.md。
