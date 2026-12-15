---
name: Bug report / 问题反馈
about: 提交问题帮助改进硅炁桌宠
title: "[Bug]: "
labels: bug
assignees: ''
---

<!-- 请尽量填全信息；信息不足的问题可能无法复现 -->

**问题描述 / Describe the bug**
发生了什么？期望是什么？

**复现步骤 / To Reproduce**
1. 打开 / 点击 ...
2. ...
3. 看到 ...

**环境 / Environment**
- 系统：Windows 10/11 / macOS / Linux（版本）
- Node.js 版本：
- 桌宠版本 / commit：
- 形象包：例如 deepfash2q（或「无模型，引导页」）
- 屏幕缩放 / 分辨率：
- 启动方式：`硅炁桌宠.exe` / `npm start`

**相关证据 / Evidence**
- 终端输出 / `logs/launcher.log` 尾部
- `npm run verify` 输出
- `npm run doctor` 输出
- 截图或录屏（如适用）

**连接了哪个宿主 / Host**
- [ ] Qoder（hook 已装）
- [ ] DeepSeek Harness / DSH（hook 已装）
- [ ] 其它（未装 hook，走进程兜底）
- [ ] 只启动桌宠本身

**是否影响 UI / 性能**
- [ ] 界面显示异常
- [ ] 状态不亮 / 假亮（请贴 `/api/pet/status` 或 `siqqisPet.perf.stats()` 输出）
- [ ] 静息仍占 CPU / 帧率异常
- [ ] 其它
