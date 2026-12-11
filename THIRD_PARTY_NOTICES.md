# 第三方组件声明（THIRD_PARTY_NOTICES）

本仓分发时附带的第三方代码与其许可。`mochi2d.js` 的 license banner 引用了本文件，
因此**本文件必须随发行包一起分发**（此前缺失，属合规缺口）。

## 运行时直接依赖

| 组件 | 版本 | 许可 | 用途 | 声明位置 |
|---|---|---|---|---|
| Electron | ^45.6.1 | MIT | 桌面壳 | `node_modules/electron/LICENSE` |
| Mochi2D | 0.24.1 | MIT | `.moc3` 渲染与求值（含本项目 3D 视差改动） | `vendor/mochi2d/LICENSE` |
| fflate | 0.8.x | MIT | 打包进 `mochi2d.js`：zip 读取、PNG 压缩 | `vendor/mochi2d/THIRD_PARTY_NOTICES.md` |
| musl 数学函数 | — | MIT | 打包进 `mochi2d.js`：求值器的旋转函数 | `vendor/mochi2d/THIRD_PARTY_NOTICES.md` |
| nostr-tools | ^2.26.1 | MIT | 社交协议底座（Nostr 事件/密钥） | `node_modules/nostr-tools/LICENSE` |
| marked | 见 `public/vendor/marked.min.js` | MIT | 聊天 Markdown 渲染 | `apps/pet/public/vendor/` |
| highlight.js | 见 `public/vendor/highlight.min.js` | BSD-3-Clause | 代码高亮 | `apps/pet/public/vendor/` |
| DOMPurify | 见 `public/vendor/purify.min.js` | Apache-2.0 / MPL-2.0 双许可 | 渲染结果消毒 | `apps/pet/public/vendor/` |

## 主题/皮肤中的字体与图形

`apps/pet/public/skins/` 下的皮肤图由本项目制作，不引用第三方字体文件。

## 明确**不分发**的工具（仅检测与编排）

下列工具属创作者侧链路，**不随本仓分发**，由使用者自装；`scripts/doctor.mjs` 只做存在性检测：

| 工具 | 许可 | 说明 |
|---|---|---|
| ComfyUI | GPL-3.0 | 用户自装 |
| PSD2Live | GPL-3.0（部分模块 MIT） | 用户自装 |
| See-through | Apache-2.0（代码）/ OpenRAIL（权重） | 用户自装 |

> 仓内不 vendor 任何 GPL 二进制、权重或源码树（产品升级方案 §6-5）。

## 修改过的第三方代码

`vendor/mochi2d` 相对上游有改动：`src/render/model/model-renderer.ts`、`src/lib/live-model.ts`、`src/lib/view.ts`
新增逐层深度视差（`FrameOptions.depth` / `camera`）。改动在 MIT 下可自由再分发，保留原版权与许可声明即可。