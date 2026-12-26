# Agent 修复指南

> 状态：active · v1.0 · 2026-11-26
> 给任何 IDE Agent：先理解生命契约，再改代码；不要把“改绿”当成“修好”。

## 读文档顺序

1. [CYBER_LIFE_MODEL.md](CYBER_LIFE_MODEL.md)：生命不变量
2. [CAPABILITY_MATRIX.md](CAPABILITY_MATRIX.md)：当前真实能力状态
3. [LIFE_SERVICE_RUNTIME.md](LIFE_SERVICE_RUNTIME.md)：启动、数据根、保活
4. [ORGAN_MASTER_TREE.md](ORGAN_MASTER_TREE.md)：器官和链路
5. [INSTALL_MATRIX.md](INSTALL_MATRIX.md)：安装边界

## 修复前必须确认

- 这个问题属于哪个器官？对应矩阵状态是什么？
- 是用户面问题、生命服务问题、安装问题，还是仅内部能力未开放？
- 是否已有文档承诺？如果文档没有承诺，不能擅自扩成新产品面。
- 是否可以用一个**单链路**修复，而不是加 fallback、补丁或第二状态源？

## 不可破坏的生命不变量

1. 一个用户、一个生命、一个 8099、一个数据根。
2. 窗口关闭不终止生命服务。
3. 0 保留 0；缺测显示 `null/missing/stale/partial`。
4. 隐藏能力必须保留状态；不得静默存在。
5. 公开面零内部引擎代号；内部代号只留内部层。
6. 安装器不得假成功；失败必须非 0。
7. 未验证宿主扩展不得写成已验证。

## 修复流程

```
定位器官
  ↓
读设计文档/能力矩阵
  ↓
写或更新设计说明
  ↓
最小代码改动
  ↓
跑验证：
  python scripts/audit_release.py
  python scripts/verify_engine.py
  python scan_purity.py
  python -m unittest tests.test_install
  ↓
更新 CAPABILITY_MATRIX / ORGAN_TREE
  ↓
精确提交
```

## 禁止事项

- 不用全局字符串替换来“清理”内部代号。
- 不把“有端点”写成“用户可用”。
- 不为了一个未验证宿主伪造 exact 扩展 API。
- 不在公开 engine 中重新引入内部 API Gateway。
- 不用假默认值（77/68 等）让缺测看起来正常。
- 不新增第二套生命服务、数据根或健康分。

## “锋利”的判据

- 一条链路只做一件事。
- 每个公开端点要么被 UI 使用，要么被明确标为 `ops/ready/hidden`。
- 每个隐藏能力都有文档状态，不让用户猜。
- 每个失败都有可读原因和下一步，不吞错。
- 加能力前先确认不会让安装、启动、身体或记忆变复杂。