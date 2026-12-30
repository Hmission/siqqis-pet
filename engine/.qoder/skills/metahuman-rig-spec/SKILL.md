---
name: metahuman-rig-spec
description: "MetaHuman 绑定规范查询（骨架命名/轴向/控制器/LOD/DNA 控制通道映射）：需要核对 MetaHuman Kelvin 类工程的标准骨架、CTRL 命名、DNA 控制映射或 Rig Contract 字段时使用"
version: "0.1.0-draft"
---
<!-- D-FORMAT:v3 -->
<!-- Phase 1 收敛草案（2026-12-27）：研究结论已由 docs/research/rig 证据支撑；Phase 3 实测后升版 -->

# MetaHuman 绑定规范查询（metahuman-rig-spec · draft）

> 依据：`docs/research/rig/MH_RIG_SPEC.md`（§3.5–§3.5.9）、`docs/research/rig/OFFICIAL_UE_DCC_CHAIN.md`（§6 版本矩阵）、`PHASE0_BASELINE_AUDIT_20261227.md`（§9）、`PHASE1_CONVERGENCE.md`。
> 本 Skill 只做**只读查询/核对**，不修改场景与 DNA。

## 输入契约

- `scene`：目标 Maya 场景（标准 MetaHuman 导出工程，如 `<标准MetaHuman场景>.mb`）。
- `dna`：`body.dna` / `head.dna` 路径（可选，用于控制通道映射）。
- 可选 `contract`：待校验的 Rig Contract JSON（字段：`character.read` / `skeleton.joints` / `controls` / `face.control_curves`）。
- 前置：Maya 会话只读；不开隔离实例覆盖现场；当前会话 `modified=false`。

## 执行步骤

1. **只读基线确认**：`maya_status` 确认 `scene_name`、`modified=false`、`selection`；记录 md5/mtime（只读）。
2. **DNA 代际先判（2026-12-27 第 6 批 / 2026-12-28 第 13 批更正）**：读 DNA `getDBName()`/`getName()`/关节/网格/权重计数：`MH.6`=官方 head（870 关节/50 网格/843 FACIAL/174 GUI/782 BS/545 PSD，如 Kelvin head.dna、SKM_Face.dna、**SR 新预设 MH_Ada_Head.dna**）；`MHB.1`=官方 body（342 关节/4 网格/raw 176/8 swing/8 twist/72 RBF/215 pose，如 Kelvin body.dna、SKM_Body.dna、mhb1.dna、**SR 新预设 MH_Ada_Body.dna**）；`metahuman`=SR 2024 老 Archetype 组合 DNA（旧 MH_Ada.dna 等 54 网格）；`MetaHuman`=旧/第三方 RL DNA（hebe_rl 无权重）。**代际不同不可互相替代**；官方 Character Assembler 1.1.14 只认 head `MH.6` + body `MHB.1`（无 manifest 的 preset 对需 `--preset`）。
3. **轴向/单位核对**：`cmds.upAxis(q=True, axis=True)`、`currentUnit`；用 `root/pelvis/head/ball_l` 世界坐标推断：`up=+Z`、角色左=+X、面朝=-Y（Kelvin 实测）；A-pose 判定看 `hand_l` 世界坐标。
4. **骨架核对**：主链 26 关节（`root, pelvis, spine_01..05, neck_01..02, head, clavicle_l/r, upperarm/lowerarm/hand_l/r, thigh/calf/foot/ball_l/r`）；twist 26 根（父子见 `PHASE0 §9.2`）；全场景 `joint` 1185 = 843 `FACIAL_*` + 342 body。
5. **控制器核对**：`CTRL_*` transform 181（C24/L70/R70/全局17），形状均为 mesh；`FacialControls` 对象集 173 = DNA head GUI 161 节点 + 12 个非 GUI 控制；20 个非 GUI 控制分类见 `MH_RIG_SPEC §3.5.9`。
6. **DNA 核对（PyDNA 只读）**：`mayapy.exe`(3.10) + `MetaHumanForMaya/env/2024.json` PATH/PYTHONPATH → `dna.FileStream(path, AccessMode_Read, OpenMode_Binary)` → `dna.BinaryStreamReader(stream).read()`；取 `getGUIControlName(i)`/`getRawControlName(i)`/`getJointName(i)`/`getBlendShapeChannelName(i)`/`getLODCount()`。关键恒等式：head GUI 174 条（161 节点）↔ 现场 CTRL 100% 同名同属性（`tx/ty/tz/rx/ry/rz→translateX/Y/Z/rotateX/Y/Z`）；`head.dna` joints 870 = 843 FACIAL + 27 头颈/肩臂身体关节；`body.dna` 342 = 现场 342。
7. **输出**：按 Rig Contract 字段生成核对报告（`skeleton.joints`、`controls`、`face.control_curves`），差异逐条列证据。

## 验收门

- 所有结论带节点路径/属性值/DNA 索引名或命令输出；无 "凭印象" 结论。
- 轴向/单位/选中的核对与 `maya_status` 输出一致。
- DNA 映射覆盖：head GUI 174/174 命中、raw 251/251 ∈ `CTRL_expressions` keyable、body raw 176 = 44 关节×4 四元数。
- 只读：未调用写/选/保存命令，`modified` 保持 false。

## 已知失败模式

1. **节点名直觉陷阱**：`body_rl4Embedded` 指向 `head.dna`，`body_rl4Embedded1` 指向 `body.dna`——必须读 `.dnaFilePath`，不可按名字猜。
2. **只信 `upAxis`**：在 Y-Up Maya 会话打开 Z-Up 场景时 `upAxis` 仍为 y（SuperRigging 注释同证）→ 需配合身体高差/坐标探测（`pelvis` vs `head` 的 Z/Y 差）。
3. **字符串表≠场景图**：`.mb` 二进制扫描会多出 Shape/插头（曾把 181 CTRL 误读为 330）；最终以 Maya 查询为准。
4. **RL4 模板为空**：`controlTemplate/...` 在 Kelvin 命中为空串/占位符，控制映射要读 DNA，不要读模板。
5. **Maya 会话带毒**：`scene_HBroot.mb` 含 `breed_gene`（guard 内存删）/`fuckVirus_gene`（仍在内存）→ 严禁保存当前会话；先另存清理副本。
6. 官方 2024 帮助页 JS 壳不可直读；规范类结论以实测 + 官方归档文档为准并注明边界。
7. **DNA 代际与文件名陷阱**：旧 `files/presets/metahuman/MH_Ada.dna`（DB `metahuman`, 2024 老合并代）/`hebe_rl.dna`（DB `MetaHuman`, 0 权重）不是官方 `MH.6`+`MHB.1`；但 **SR Presets.json 的 MH Ada 预设经 OSS 可下载 `MH_Ada_Head.dna`（MH.6 870/50/174+782+545）+ `MH_Ada_Body.dna`（MHB.1 342/4/176+8+8+72+215）= 官方新 Ada 标准**，不要因文件名 MH_Ada 误判为老代。先用 PyDNA 读 DBName/关节/权重/bbox；目标网格 rest（如 Hebe0910 Orig=Hebe250609 DNA）与 Ada 形状不同（主骨差 1.7–16.3cm），不可静默互代。
8. **旧代际 Bridge 场景**：UE 5.0–5.5 Bridge 导出的 Maya 身体含驱动骨架/UERBFSolver/自定义节点网络，与 UE 5.6+ DCC Export 结构不同；迁移只可用官方 Pose Editor `Convert Legacy MetaHuman Scene to DNA`（破坏性，先备份），且不能导入 UE 内 MetaHuman Creator。


## 身体修型 / 定位基线 / IKFK 根因速查（2026-12-28 第 9–13 批，详见 `docs/research/rig/MH_BODY_RIG_BASELINE_20261228.md §13`）

- **基准 DNA（第 13 批纠偏）**：默认用 **Ada 官方 preset**（SR Presets.json OSS：`MH_Ada_Head.7z`→`MH_Ada_Head.dna` MH.6；`MH_Ada_Body.7z`→`MH_Ada_Body.dna` MHB.1）；`official-bundle-check --preset` + `official-assemble --preset` 可无 ExportManifest 装配。勿用 Hebe250609 当基准自比（循环论证）；旧 `MH_Ada.dna`/`JointsInfo.json` 是 2024 老代。
- **官方定位/朝向**：DNA neutral_translation/rotation 是唯一真源；MHB.1 坐标描述符 `{x:0=left,y:2=up,z:4=front}`、cm/deg；Maya `MayaJointHandler` 直接把 neutral_rotation 写 `jointOrient`、non-root 相对父级 `cmds.joint(p,o,r=True)`，Y 场景直通 / Z 场景 `(x,-z,y)` + root delta（head(0,-90,0)/body(90,0,0)）；bind pose `rotate=0`、关节名唯一；四肢骨长轴沿局部 ±X，body twist_axis=X。Ada 官方装配 body-baseline：位置 max 0.00021cm、jointOrient max 0.0005°。
- **SuperRigging 定位/绑定链（第 13 批补正）**：`full_rig.mb` = 342 MHBody+870 MHHead（名集合与 Ada DNA 100% 同，模板坐标与 Ada 差 0.5–4.0cm）；`SGRepairJointForLOD 0 head/body` 用 `SGGetJoints -njt/-njr/-p` 重写 t/jo/parent；`SGSet*NeutralJointTranslations`/`SGRefreshNeutralJointTranslations/Rotations`/`SGDescriptor -sd` 回写 neutral；`SGCreateRL4NodeLod` 重建 RL4；`SGEnableJointOrient.mel`（Aim/Up/Orient/Finger Amend/Pole 三角/Reference tangent）可移动肘膝并重算扭转 1/3、2/3 且保持手脚趾世界矩阵；`SGBindSkinClusterWeights` 从 DNA 绑权，`.skin` 是 pose/LOD 重绑预设；`meta_body_ctrl.py` 基于 legacy `root_drv` 建独立 motion/IK/FK 链、`root_ctrl` 与 body/hips 分离、IK/pole 挂 root_ctrl（行 867-871）、reverse foot/手指（当前 full_rig 无 root_drv，不能直接套 5.6 场景，取其分层原则）。
- **身体修型（MHB.1）**：无 BS/PSD（bs=0,psd=0）；raw controls 176=44关节×qx/qy/qz/qw；RBF 72 solvers/215 poses 驱动 227 校正关节（例：upperarm→in/out/fwd/bck；lowerarm→in/out/fwd/bck+tricep/bicep；calf→knee/kneeBack/twistCor；clavicle→out/scap/spine_04_latissimus/pec；foot→ankle_fwd/bck；hand→wrist_inner/outer；手指含 `_half` solvers）；Swing 8×[0.5]→`*_correctiveRoot_*`；Twist 8：foot→calf_twist(0.5/0)、hand→lowerarm_twist(0.8/0.2)、thigh→thigh_twist(0/0.5)、upperarm→upperarm_twist(0.2/0.8)，均 axis X；由 `embeddedNodeRL4(body.dna)` 求值，Pose Editor 可解包编辑。
- **基线命令**：`python -m siqqis_rig_maya dna-blueprint --dna h_body=... --out bp.json` → `python -m siqqis_rig_maya body-baseline --blueprint bp.json --tag h_body --scan snapshot.json --out baseline.json`（检查 DNA 头/坐标/单位/修型不变量 + 主链位置/jointOrient；容差 0.005cm/0.05°）。
- **IK/FK v2.2（2026-12-28 第 13 批）**：控制 36 = `CTRL_siqqis_global`(约束 root) + `CTRL_siqqis_hips`(约束 pelvis) + 10 core body_fk + 4×(switch,pole,ik,3fk)；IK/pole 挂 **global**（hips 动不拖 IK 手脚），spine/FK 腿/switch 挂 hips，FK 臂挂 clavicle；22 orientConstraint（四肢 j0/j1 单 FK；hand/foot j2 双目标 FK reverse + IK switch；core always）；`pole_distance≈height*0.75`；`verify` 9/9、`ikfk-baseline` **12 门**（含 `hips_plant_ik_targets`：hips 下降 5cm→head/pelvis -5cm、foot/hand 0、膝弯）；Ada 实机 12/12；测 hips 用下降（下蹲）方向，A-pose 四肢近伸直，上抬易超臂长。仍缺：手指/脚趾/Reverse Foot/脚滚、显式 twist、独立 motion/driver 层。
- **Pre-bind 规整/重绑（第 18 批 A 项）**：`python -m siqqis_rig_maya prebind-plan --scan snap.json --force-symmetry --force-shoulder-plane --force-leg-plane --out prebind_plan.json`（默认高跟门禁阻断；`--allow-foot-pose-risk` 放行）→ `prebind-apply --plan ... [--execute --confirm-clean-copy]`。契约：rest pose 必须（`rotate≈0` 且 jointOrient 链≡世界旋转）；不改 DNA/RL4（`rl4_policy=preserve_verify`）；rebind 用 influence `worldInverseMatrix` 重写 `bindPreMatrix[i]` 且权重摘要不变；verify 6 门。已蒙皮场景控制层计划若仍有 `joint_position_overrides` 会被 executor 硬拦（先 prebind→重扫→重出计划）。标准官方 Ada 三开关全开只有 4 关节 0.00045cm/0.0997° 级差；biaozhun 高跟被门禁拦。详见设计 §1.8 与研究卡 §6。
- **IK/FK v3（第 19 批 Phase 3 Step 4）**：快照含完整 58 指趾（`joints.digits`）自动 `rig_plan.v3`：84 个 `siqqis_motion_*` 独立 motion/driver 关节（connectAttr→官方 deform，RL4 保留）；102 控制（36 原有 + 4 follow + 2 fingers master + 58 digit fk + 2 ball）+70 helpers+82 orientConstraint；手指 `CTRL_siqqis_fingers_{l,r}.{thumb,index,middle,ring,pinky}_curl/spread`；腿 IK ctrl 自定义 `roll/ball_lift/toe_twist`（ball 枢轴滚脚、ball 贴地补偿）；`verify` 14 门、`ikfk-baseline` 18 门。动作应用 `python -m siqqis_rig_maya motion-apply --mapping ... --targets/--available ... --rig-plan ... --start --end [--execute --confirm-clean-copy]`：64 槽校验拦 `pinky_01_l` typo、临时约束→逐帧 inclusive IK 匹配→bakeResults→清理。边界：未做 SR 两段 arc 双 ikHandle；v3 需官方干净副本；详见研究卡 §16/设计 §1.9。
- **Step 5/6 官方次级/RL4 + DNA 往返（第 20 批）**：`secondary-baseline --scan ... --head-blueprint ... --body-blueprint ... [--head-tag/--body-tag]`（6 门）；前端 GUI Maya 跑 `secondary-probe --execute --confirm-clean-copy --port 19888`（upperarm/calf/clavicle 驱动 RL4 响应并还原）；新空场景跑 `pose-roundtrip --body-dna ... --out-dna ... --execute --confirm-clean-copy`（官方 PoseEditor API，72 solvers）与 `expression-roundtrip --head-dna ... --out-dna ... --execute ...`（官方 Expression Editor Resources/RigDataHandler/lib.save_dna）；`dna-blueprint` + `dna-roundtrip-check --kind body|head`（7 门语义比对；Expression 输出字节数可不同，不承诺逐字节；不覆盖源 DNA）；`rig-roundtrip-gate` 聚合五门证据，缺 UE 导入证据默认失败（UE C++ ImportFromBodyDna/FaceDna 无 Python 暴露，需前端 UE 5.6 编辑器工具）。前端 GUI Maya 验证优先，禁非必要无头（AGENTS §9）。
