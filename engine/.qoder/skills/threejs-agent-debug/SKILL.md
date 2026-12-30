---
name: threejs-agent-debug
description: "Three.js场景智能调试 — threejs-devtools-mcp封装工"
disable-model-invocation: true
version: "1.0.0"
---
<!-- D-FORMAT:v3 -->
<!-- provenance: 2026-05-12 · 14专工工具链升级 · P1狐美人 -->
agent: threejs-agent-debug|Three.js调试代理|美人→哎，那个谁|AI驱动的Three.js场景诊断

# Three.js场景智能调试 Skill

> 封装 threejs-devtools-mcp（59个MCP工具）+ Needle Inspector 工作流，为狐美人提供AI原生的Three.js调试能力。

## 何时触发

- Three.js场景中模型不可见/位置错误
- 材质/着色器/纹理效果异常
- 动画播放不流畅或卡顿
- 新3D组件的性能分析
- 从vanilla Three.js迁移到React Three Fiber

## 工具矩阵

### threejs-devtools-mcp（59个工具）
| 类别 | 工具数 | 典型操作 |
|------|--------|---------|
| 对象操作 | 15+ | 查看/修改/删除场景对象、位置/旋转/缩放调整 |
| 材质调试 | 10+ | 查看/修改材质属性、着色器检查 |
| 纹理检查 | 5+ | 纹理加载状态、UV映射检查 |
| 动画调试 | 8+ | 动画播放/暂停/帧步进、骨骼检查 |
| 性能监控 | 5+ | FPS统计、draw call计数、内存使用 |
| 代码生成 | 5+ | 从场景状态生成Three.js代码 |

### Needle Inspector（Chrome扩展）
- 场景层级树可视化
- 实时属性编辑
- 自由相机模式
- MCP Server集成（AI助手分析场景属性）

## 诊断工作流

```
┌─ Phase 1: 初步诊断 ────────────────────────────┐
│ 问题描述 → threejs-devtools-mcp快速扫描         │
│  ↓ 获取场景概览（对象数/draw call/材质数/FPS） │
│  ↓ 定位问题对象                                 │
├─ Phase 2: 深度分析 ────────────────────────────┤
│ 材质问题 → 查shader/map/wireframe               │
│ 位置问题 → 查position/rotation/scale            │
│ 不可见  → 查visible/renderOrder/layer           │
│ 动画问题 → 查animationClips/mixer               │
│ 性能问题 → 查draw call/memory/geometry count    │
├─ Phase 3: 修正验证 ────────────────────────────┤
│ threejs-devtools-mcp实时修改 → 观察效果         │
│ 确认修复 → 代码生成 → 应用到源码                │
│ Needle Inspector可视化对比修复前后              │
└─────────────────────────────────────────────────┘
```

## 常见问题速查

| 症状 | 可能原因 | MCP工具 |
|------|---------|---------|
| 模型不可见 | camera.far不够、模型scale=0、material.visible=false | `list_objects` → `get_object` |
| 材质黑色 | 缺少光照、map加载失败 | `get_material` → `list_lights` |
| 动画不动 | animationMixer未update、clip未play | `list_animations` → `start_animation` |
| FPS低 | geometry过多、draw call高 | `get_performance` → `list_objects` |
| 贴图花屏 | UV映射错误、texture.wrapS/T | `get_texture` |

## 与狐美人的协作

- 狐美人写Three.js组件 → 自动加载threejs-agent-debug进行诊断
- 诊断发现问题 → 狐美人修复代码 → 重新诊断验证
- 新3D组件 → 性能基线（FPS/memory/draw call）+ 归档

## 检查清单

- [ ] 场景概览已获取（对象数/FPS/draw call）？
- [ ] 问题对象已定位？
- [ ] 材质/位置/动画已逐项检查？
- [ ] 实时修改已验证修复方向？
- [ ] 代码生成已应用到源码？
- [ ] 性能基线已归档？
