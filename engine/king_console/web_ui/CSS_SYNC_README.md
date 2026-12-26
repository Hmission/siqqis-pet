# King Console CSS 同步契约

## 问题

`vite.config.ts` 中 `emptyOutDir: true` + `publicDir` 共存体系下：
- 直接改 `king_console/static/styles/*` 会在下次 `npm run build` 被 **清空覆盖**
- 只改 `web_ui/public/styles/*` 则 deploy 时 Flask 不认（Flask 只读 `static/`）

## 方案

`scripts/sync-css-back.js` 在 `prebuild` + `postbuild` 自动把 `static/styles/` 拷回 `public/styles/`。

## 修改 CSS 时请遵守

| 操作 | 改哪个文件 | 需要 build？ |
|------|-----------|-------------|
| 修复 bug / 改颜色 / 加样式（**推荐**） | 直接改 `static/styles/` → 顺手 `npm run build` 即可 | 推荐跑一次 build 让两边一致 |
| 改 React 组件样式（`governance-modal.css` 等） | 改 `web_ui/src/styles/*` → 必须 `npm run build` | **必须** |
| 热修 / 临时改颜色 | 直接改 `static/styles/base.css` → 刷新浏览器即生效 | 不需要 |
| 开发调试 | 任意一边改均可 → 但 **常驻修改** 要在两边都改（或跑一次 build） | 推荐 |

## 不在此范围的模块

- `human_review/web_ui` — 有独立 `emptyOutDir: false`，不受此约束
- `editing_center` / `settings_center` / `dashboard_center` — 纯 Jinja2 服务端渲染，无 Vite 覆盖风险
