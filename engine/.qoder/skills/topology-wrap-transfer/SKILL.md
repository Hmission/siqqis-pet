---
name: topology-wrap-transfer
description: "四足/多足/人形网格的 MetaHuman 拓扑传递研究与质量门：需要选 Wrap/ShrinkWrap/Transfer Attributes/Wrap4D 路线、核对官方能力边界或设计传递质量检查表时使用"
version: "0.1.0-draft"
---
<!-- D-FORMAT:v3 -->
<!-- Phase 1 收敛草案（2026-12-27）：证据见 docs/research/rig/TOPOLOGY_TRANSFER_RESEARCH.md §3-§8 -->

# 拓扑传递研究（topology-wrap-transfer · draft）

> 依据：`docs/research/rig/TOPOLOGY_TRANSFER_RESEARCH.md`（§3–§8）、`PHASE1_CONVERGENCE.md`（§1/§3）。
> 纪律：只在副本/新版本试验，不覆盖原工程；不复制 SuperRigging 预设/FBX/`.skin`/`.mb` 数据。

## 输入契约

- `source_topology`：MetaHuman 拓扑源（`head_lod0_mesh` 24,049v/24,002f、`body_lod0_mesh` 30,455v/30,408f；UV 仅 `map1`）。
- `target_mesh`：目标生物/人形网格（含 rest pose、尺度单位 cm、up/forward 轴信息）。
- `landmarks`：语义对应点集（可选但四足/多足必需）：头/脊柱/四肢根-中-末、尾/翼/额外腿挂接点。
- `axis`：target up/forward（用于对齐与后续 Contract 记录）。

## 执行步骤

1. **约束先装**：记录 up/forward 轴（Kelvin 为 Z-up/左+X/前-Y；SR 用 YAxisUp/ZAxisUp 两套模板 + 骨盆/头高差探测）；确认单位 cm。
2. **对齐**：语义 landmarks/rest pose 对齐（比例/朝向/关节位置），保存对齐变换与 landmarks JSON。
3. **传递路线选择**（官方语义，见 1C §7）：
   - 贴合：`ShrinkWrap`（wrapper 投影到 target；投影法：Toward Inner Object / Toward Center / Parallel To Axes / Vertex Normals / Closest / Closest If No Intersection / Bidirectional）或 `Wrap`（按影响对象点邻近度驱动，`Weight Threshold` 0.000–1.000 默认 0.000；`Max Distance` cm 默认 1，0=无限大）。
   - 属性迁移：`transferAttributes`：Sample space `World`（默认）/ `Local`（需相同变换）/ `UV`（要求双方已有 UV；多 UV 集默认当前集）/ `Component`（要求拓扑完全相同）/ `Topology`（顶点/面/边数量相同但 ID 关系可不同）；法线传后存 user normals；Mirroring/Flip UVs 默认 Off；Color borders 默认 Preserve。
   - 复杂/极端拓扑评估 R3DS Wrap4D 2023.10.1（本机 `C:\Program Files\Faceform\Wrap4D 2023.10.1\Wrap.exe`）——仅评估，不默认引入。
4. **质量度量（自建，官方无阈值）**：表面距离误差、法线/UV 保持、面翻转/非流形、关节区拉伸、体积/接触、权重迁移效果（`TOPOLOGY_TRANSFER_RESEARCH §5` 待公式化）。
5. **额外肢体链**：主链沿用 MetaHuman 骨架；尾/翼/多腿/角作为 `extra_chains` 挂接并写 Rig Contract；验证自定义肢体驱动与 UE 导出（Phase 4）。
6. **输出**：传递结果网格（副本）、质量报告 JSON、landmarks/对齐记录、门禁结论。

## 验收门

- 不手工重画拓扑即可完成传递（Phase 4 验收口径）；
- 质量报告全部指标有阈值与实测值，超阈必须 fail（不得补绿）；
- 原始工程/原始场景 0 修改（副本验证 + md5 校验）；
- 轴向/单位/landmarks 写入记录，可重跑。

## 已知失败模式

1. **误以为官方有自动语义对应**：Wrap/ShrinkWrap/Transfer Attributes 只提供几何/属性工具，不做语义 landmark 匹配与自动权重迁移。
2. **跨拓扑 UV 传递前提**：`Sample space=UV` 需源/目标已有 UV；`Component/Topology` 要求拓扑同构/等量；Kelvin 仅 `map1`。
3. **只信 Maya upAxis**：Y-Up 会话打开 Z-Up 场景时 `upAxis` 仍 y；需显式探测（参考 `SGEnableJointOrient.mel:1078-1097`）。
4. **照搬 SuperRigging 预设/权重**：其 Wrap 预设只覆盖人形源（CC3/DAZ/VAM/VFace）→ MetaHuman；`.skin` 是二进制权重快照（头 `skinCluster<N>`，按 mesh 名存取），非通用算法且不得复制。
5. **拓扑传递源→目标方向反了**：目标是把 MetaHuman 拓扑"贴"到生物模型，再在传递后的 MH 拓扑上绑定；不要反过来把生物拓扑贴到 MH。
6. **在原始 Kelvin 会话试验**：含 `fuckVirus_gene` 风险且不可保存；必须另开清理副本。
