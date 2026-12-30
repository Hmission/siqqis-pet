---
trigger: model_decision
description: "Maya 回归测试必须在前端可见 Maya GUI（干净副本/commandPort）执行；非必要禁止无头 maya -batch/mayapy 跑回归；跑前查挂起进程、跑完收尾并汇报证据。做 Maya rig 构建/校验/ikfk-baseline/动作应用/实机验证或想启动无头 Maya 时必读。"
---

<!-- D-FORMAT:v3 -->
<!-- RULE_VERSION:1.0.0 -->

# Maya 回归测试前端优先规则（用户 2026-12-28 定规）

§SCOPE{ 所有 Maya 实机回归测试 ∧ Maya rig 构建/校验/ikfk-baseline/motion-apply ∧ DCC 装配/导出验证 ∧ 任何拟启动 `maya.exe -batch` / `mayapy` 无头执行的场景 }

§TRIGGER{ 要做 Maya 实机验证时 · 想跑无头 batch/mayapy 前 · 报告 Maya 验证成功前 }

§RULE_1_FRONTEND_DEFAULT(强制){
  默认路径 = 前端可见的 Maya GUI 会话：
  - 优先连接到已经打开的 GUI Maya（commandPort / 脚本编辑器 / MCP），在未保存的新场景或干净副本上执行；
  - 必须让用户能实时看到每一步执行（脚本内容、阶段输出、结果摘要），并先告知操作哪个场景、是否写盘；
  - 写操作仅在干净副本/未保存新场景，保存/覆盖前先征得允许；不覆盖用户现场。
}

§RULE_2_HEADLESS_EXCEPTION(强制){
  禁止默认或“图省事”启动无头 `maya.exe -batch` / `mayapy` 跑回归。
  只有以下两类才允许无头：
  (1) 用户明确指示用无头；
  (2) 纯离线单元测试/确实无法在 GUI 表达（例如 CI 无显示）且已先向用户说明理由与风险。
  用了无头必须如实标注“headless 验证”，不得冒充实机前端 GUI 验证；同时注明输出证据路径与未覆盖项。
}

§RULE_3_PROCESS_HYGIENE(强制){
  - 跑前先查是否已有挂起/残留 Maya（`maya.exe`），不要叠加启动；
  - 自己启动的实例必须可识别、可收尾：设置有限超时与阶段日志；失败/卡死先保留证据，不静默重试；
  - 跑完/失败后清理自己启动的进程（先按命令行核对归属，只杀自己的 PID）；
  - 禁止强杀/重启用户已打开的 GUI Maya，除非用户明确授权；
  - 若前端 Maya 已卡死，先向用户报告卡点与进程状态，不擅自杀进程。
}

§RULE_3B_ISOLATED_LAUNCH(强制){
  需要独立隔离 Maya 实例时（不中断用户已开 GUI）：
  - 用独立 MAYA_APP_DIR，必须设置 `MAYA_NO_HOME=1`（可加 `MAYA_NO_HOME_ICON=1`），否则全新 app dir 默认 `showHomeScreenOnStartup=true`，Maya 只显示 `MayaAppHomeWindow` 欢迎页并隐藏 `MayaWindow`（界面停在启动欢迎页，非实际工作面板）；
  - Windows Maya 2024 的 maya.exe 不支持 `-commandPort` CLI 参数（会打印帮助 Output Window）；在 `$MAYA_APP_DIR/scripts/userSetup.py` 中调用 `cmds.commandPort(name="127.0.0.1:<port>", sourceType="python")`；
  - `$MAYA_APP_DIR/scripts/userSetup.py` 除 commandPort 外，用 `cmds.evalDeferred(_open_panel, lowestPriority=True)` 在启动空闲后 `from siqqis_rig_maya import maya_ui_qt; maya_ui_qt.show()`，使隔离实例直接停在硅炁绑定面板（优先用 `python scripts/ops/maya_isolated_launch.py --port <port> --app-dir <dir>` 自动生成并启动）；
  - 启动后必须用可见窗口枚举/Qt top-level 核对 `MayaWindow` 可见且无 `MayaAppHomeWindow`，再开始执行；只清理自己 PID；
  - 2026-12-30 复现记录：全新 app dir 无 MAYA_NO_HOME → 仅 MayaAppHomeWindow 可见；加 MAYA_NO_HOME=1 后仅 MayaWindow 可见；加 userSetup 自动 show 后 visible = siqiRigQtWindow + MayaWindow。
}

§RULE_4_EVIDENCE(强制){
  汇报 Maya 验证结果必须写清：前端/无头（哪种）、场景路径（是否副本）、命令或脚本入口、阶段完成到哪一步、关键读数、进程是否已清理、未验证项；禁止只报“全绿”。
}

§FAILURE_LOG_REF{
  2026-12-28：SIQQIS rig v3 期间多次 headless `maya.exe -batch` 在打开复用临时场景路径时挂起，拖挂执行窗；用户纠偏：以后 Maya 回归必须前端执行，便于实时查看执行是否正确。
}
