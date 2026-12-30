---
name: metahuman-plugin-reverse
description: "MetaHuman/SuperRigging/Megascans Maya 插件逆向与排查：需要确认 PointTools/SuperRiggingEditor/官方 MetaHumanForMaya 入口、同名插件冲突、调用链步骤或许可证边界时使用"
version: "0.1.0-draft"
---
<!-- D-FORMAT:v3 -->
<!-- Phase 1 收敛草案（2026-12-27）：证据见 docs/research/rig/MH_PLUGIN_WORKFLOW.md / PHASE0 §4/§9.5 -->

# MetaHuman 插件逆向与冲突排查（metahuman-plugin-reverse · draft）

> 依据：`docs/research/rig/MH_PLUGIN_WORKFLOW.md`（§2–§7.4 / §7.8 / §8）、`OFFICIAL_UE_DCC_CHAIN.md`、`PHASE0_BASELINE_AUDIT_20261227.md`（§4/§9.5）。
> 纪律：只读逆向、静态读源码；**不运行第三方一键绑定/导出**；不复制 SuperRigging/Epic 代码、预设、DNA、`.skin`、`.mb` 资产。

## 输入契约

- `maya_session`：运行中 Maya（只读 `maya_mcp` 桥或文件只读）。
- `target`：排查对象——`pointtools` / `official_metahuman` / `official_dcc_chain` / `plugin_conflict` / `workflow_chain` / `license_boundary`。
- 可选 `script`：要静态阅读的 SuperRigging 脚本名（`SGCreateMenuItem.mel`、`SGCreateBodyCtrl.mel`、`SGExportFBXWindow.mel` 等）。

## 执行步骤

0. **官方链路先定位（2026-12-27 第 6 批）**：按 `OFFICIAL_UE_DCC_CHAIN.md` 查当前属于哪代：UE5.6+ 新链路 = UE `MetaHumanCharacterEditorPipelineTools.cpp:262`（PipelineType=DCC）→ `MetaHumanCharacterDCCExport.cpp:686-786` 产 bundle（`head.dna` MH.6 + `body.dna` MHB.1 + `Maps/SourceAssets/ExportManifest.json/<name>.png`）→ Maya `MetaHumanForMaya 1.1.14` Character Assembler（`ui/app.py:182-219`、`config.py:142-156`、`importer.py`）；回导 = Expression Editor（head DNA → UE `ImportFromFaceDna`）/ Pose Editor（body DNA → UE `ImportFromBodyDna`）/ Groom Exporter（Alembic）/ RigLogic FBX+DNA。UE5.0–5.5 旧链路 = Quixel Bridge 独立应用（`C:/Program Files/Bridge/Bridge.exe`）+ UE `Engine/Plugins/Bridge`（v2025.0.1，依赖 `MetaHumanSDK`，`BrowserBinding.cpp:155-179`）+ Maya 驱动骨架/UERBFSolver 场景。不要混代际。
1. **现场插件加载态（只读）**：`cmds.pluginInfo(name, q=True, loaded=True/path=True)` 查 `embeddedRL4`、`MayaUERBFPlugin`、`SuperRiggingEditor2024`、`cbsNode`、`DNACalibMayaPlugin`、`riglogic4_maya`、`PreviewRigLogic`、`SwingTwistEvaluatorPlugin`；记录 loaded 与 path。
2. **三方同名冲突识别**：同名提供者 = 官方 MetaHumanForMaya（`MayaUERBFPlugin` 5.6.0.0）、SuperRiggingEditor `plug-ins/2024`（5.4.0.0，md5 `84059628...`）、Megascans MSLiveLink `DHI/plugins/.../2024`（5.4.0.0，同 md5）；`embeddedRL4.mll` 同三方。用 PE 固定版本/ md5 判定，不要仅凭文件名。
3. **入口定位**：`PointTools` = `SuperRiggingEditor/scripts/SGCreateMenuItem.mel:17-18` → `EXECUTE_SUPER_RIGGING`（`:105`，冲突检测后 `eval("SuperRiggingWindow;")`）；`SuperRiggingWindow` 编译在 `SuperRiggingEditor2024.mll`（`scripts/` 无源码）。官方入口：`MetaHumanForMaya/plugin/MetaHumanForMaya.py:484-539`（Character Assembler / Expression Editor / Pose Editor / Groom Exporter）。
4. **调用链静态追踪**（按目标脚本）：
   - 绑定：`SGCreateBodyCtrl→files/meta_body_ctrl/meta_body_ctrl.py`（1535 行步骤表见 `MH_PLUGIN_WORKFLOW §7.3`）；`SGCreateRL4Node→createEmbeddedNodeRL4`；`SGCurrentProjectDNA`；`SGStandardizedNaming`；`SGFastBindSkinCluster`（`skin_buffer/<mesh>.skin`）；`SGRBFDeformer` 拓扑。
   - 导出：`SGExportFBXWindow.mel:49-66`（硬编码 `FBXExportUpAxis "y"`、仅第 1 帧）与 `:79-197`（要求 `DHIhead:root`/`DHIbody:root`）。
   - 轴向：`SGImportSkeleton.mel:9-36`（按 `upAxis` 选 `YAxisUp/ZAxisUp/full_rig.mb`）；`SGEnableJointOrient.mel:1078-1097`（骨盆/头高差兜底）。
5. **许可证/边界判定**：SuperRigging 专有（`SGCreateMenuItem.mel` 头 `www.pointart.net`）仅行为参考；其捆绑 `files/poseDriverConnect/python/epic_pose_wrangler` 属 Epic 许可不复制；官方 MetaHumanForMaya 受 Epic/Fab EULA，只调用已安装接口不打包。
6. **输出**：插件加载态表 + 冲突矩阵 + 入口/调用链表（带行号）+ 不可见缺口 + 许可证边界。

## 验收门

- 每个加载/入口/步骤结论带 `pluginInfo` 实值或脚本行号；
- 插件版本判定用固定版本/md5（同 md5 不得归因单一来源）；
- 未运行插件/未改偏好/未写场景；
- 明确区分“静态可证”与“mll 内不可见”（GUI 按钮→proc 映射）。

## 已知失败模式

1. **同 md5 双拷贝**：崩溃模块 5.4.0.0 可来自 SR 或 Megascans，不可唯一归因（曾误判后更正）。
2. **WER 加载表不含已卸载模块**：`MayaUERBFPlugin.mll_unloaded` 不在 LoadedModule 列表，需结合事件日志版本 + 现场 pluginInfo。
3. **官方模块“已注册≠已加载”**：`MAYA_MODULE_PATH` 注册了 MetaHumanForMaya，但 Kelvin 会话官方六插件全未加载。
4. **默认命令白名单拦截**：`maya_mcp` 只读执行会拦 `file/currentUnit/group/.group()`/`eval`；改用 `maya_status`、`ls/xform/getAttr/pluginInfo`，正则用 `.groups()`。
5. **Maya 安全弹窗阻塞 commandPort**：打开带 scriptNode 的场景会弹“已标记内置 Python 函数 - 安全警告”；场景未加载完。仅经授权点“拒绝/勾选应用于全部”才能继续；禁止点允许。
6. **导出脚本命名空间假设**：SR 脚本依赖 `DHIhead:root`/`DHIbody:root` 与 `*_lodN_grp`，Kelvin 场景不满足，不能直接套用。
7. **Bridge 误当 Maya 桥**：UE `Engine/Plugins/Bridge` 是 Quixel Megascans Link（依赖 MetaHumanSDK 导入 Quixel MetaHuman 包），属 UE5.0–5.5 旧导出链路的 UE 端；它不是 UE5.6+ 的 DCC Export（`MetaHumanCharacterDCCExport.cpp`），也不在 Maya 内。
8. **DNA 代际/版本混用**：`MH_Ada.dna` DB `metahuman`、`hebe_rl.dna` DB `MetaHuman`；官方 Character Assembler 1.1.14 硬性 `supported_versions=["MH.6"]`（head），body 实测 `MHB.1`。先读 `getDBName()` 再判定，不看文件名/大小。
9. **官方装配覆盖场景**：`mh_character_assembler/importer.py:64` 直接 `cmds.file(new=True, force=True)`；调用前后必须双闸+干净副本+备份，绝不能对带毒/未保存现场直接执行。
