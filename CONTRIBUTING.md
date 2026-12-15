# 贡献指南（Contributing）

感谢你愿意一起把桌面上的数字伙伴做得更好！欢迎 Bug 报告、功能建议、文档修正与 Pull Request。

## 行为准则

参与本项目即表示同意遵守 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。

## 先提 Issue，再提 PR

- 发现 Bug / 有想法：先开 [Issue](https://github.com/Hmission)（仓库建好后请用仓库 Issues 入口），按模板填写；提前讨论能避免返工。
- 安全漏洞：**不要**公开开 Issue，按 [SECURITY.md](SECURITY.md) 私下联系维护者。

## 开发环境

- Node.js **≥ 20**（ESM、`node --test`）
- Python **≥ 3.10**（hook、构建与工坊脚本，纯标准库为主）
- Windows 10/11 为主平台（启动器 `硅炁桌宠.exe` 为 Windows 专属）；macOS / Linux 可用 `npm start` 开发调试

```bash
npm install
npm run doctor          # 环境自检
npm run verify          # 结构/接线/契约/行为门
npm start               # 或 Windows 双击 硅炁桌宠.exe
```

> 角色模型资产不入 git；`npm run sync-assets` 需要显式 `PET_MODELS_SRC`。没有模型也能启动，页面显示引导页（这是有意设计，不是 Bug）。

## 测试

提交 PR 前至少跑通与你改动相关的门：

| 命令 | 覆盖 |
|---|---|
| `npm run verify` | 结构/接线/契约/死代码/状态行为门（干净克隆可跑） |
| `npm test` / `npm run test:status` | 状态源往返与 T0/T2 三档诚实规则 |
| `npm run test:ui` | Electron + CDP UI 布局契约 |
| `npm run test:idle-perf` | 静息 0 帧 / 30fps / maxPixelRatio |
| `npm run e2e:clean-boot` | 干净数据根冷启动（不假亮/不假警/缺件可解释） |
| `npm run test:petpack` | 资产接入六类负例 + 正例 + 零残留 |
| `npm run test:pack-persist` | 形象选择跨重启保留 |

改了 UI / 性能 / 状态链路时，请把对应的实测读数写进 PR 描述（如帧计数、CPU/DWM 对比、测试输出尾部）。

## 提交规范（Conventional Commits）

使用清晰的英文或中文 subject，推荐前缀：

- `feat:` 新功能
- `fix:` Bug 修复
- `docs:` 文档
- `perf:` 性能
- `refactor:` 重构
- `test:` 测试
- `chore:` 工具/依赖/配置

## Pull Request 检查清单

- [ ] 一个 PR 只做一个逻辑变更（可独立回滚）
- [ ] 已跑通相关测试门并贴出输出
- [ ] 涉及用户可见行为变化 → 同步更新 README / `docs/`（UI 契约在 `docs/ui/`，AI 契约在 `docs/ai/`）
- [ ] 涉及第三方代码 → 更新 `THIRD_PARTY_NOTICES.md`，不引入 GPL 二进制/权重
- [ ] 不提交模型资产、`data/`、日志与本地路径（`.gitignore` 已覆盖）
- [ ] 不在代码/截图中残留真实密钥、凭证或个人绝对路径
- [ ] 已阅读并遵守 `ASSETS_LICENSE` 与 `TRADEMARK`

## 文档变更

- 对外定位/介绍语气：改 `docs/APP_INTRO_COPY.md`（唯一文案真源）再同步 README。
- 契约以「授权闸 → 三态验收 → 缺件替代路径 → 失败如实报」为准；未验证的宿主/能力必须明说「未验证 / 待核实」，不写夸大口径。
