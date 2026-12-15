# 小宠图像尺寸契约（#platform-pets）

> 契约值：**小宠（绑定形象 canvas）显示高度 = 234px**。
> 判词来源：大王 2026-12-12（"小宠昨天就是 234 像素高度"）。
> 本文件是这份尺寸的唯一文档落点。改尺寸必须同步改这里并在 commit message 写明。

---

## 1. 为什么有这个契约

12-11 首版（`a16bfba`）小宠按挂载顺序给尺寸：**1–2 只 234px**、3 只以上 140px。

12-12 13:01 的 UI 统一件（`e29de1b` P1-P5）把它改成"固定 216 渲染 + 按只数 `--pet-scale` 缩放"，
**没有任何文档记录**；下午 `ca6c49e` 又加了 `syncPetScale()` 按槽宽反推（4 只 → 0.565），
小宠实际显示 216×0.565 ≈ **122px**——相对 234 **缩小了约一半**。大王次日发现并判定：
"小宠昨天就是 234 像素高度……没写文档，被重置了。"

结论：**234px 是用户可见的视觉契约，不是实现细节**。实现怎么改（渲染分辨率/缩放方式）随便，
但用户看到的图像高度必须是 234px。

## 2. 当前实现（2026-12-12 回归后）

| 位置 | 内容 |
|---|---|
| `apps/pet/public/index.html` · `mountPlatformModel()` | `SMALL_PET_PX = 234`（canvas 渲染分辨率） |
| `apps/pet/public/index.html` · CSS `#platform-pets` | `--pet-scale: 1`（不再按只数缩放） |
| `apps/pet/public/index.html` | `syncPetScale()` 已删除（它曾把尺寸压到 122px） |
| CSS `canvas.pet-canvas` | `max-height/max-width: 234px` 正好兜住 |

**允许的既有观感**：同排 4 只时每只 234px 宽，在 128px 槽位上横向重叠 —— 这是 234px 时代的
原始观感（槽宽 126/128px 是横向布局，图像向上/两侧溢出不挡点击：`pointer-events: none`）。

## 3. 相关尺寸（同一套视觉，改动需一起检查）

- 小宠槽位：`width 126px / max-width 126px / height 118px`，`gap: 8px`，`left/right: 12px`，`bottom: var(--platform-bottom) = 84px`（2026-12-15 起与大宠视觉底部对齐；原 48px / maid 主题 132px）
- 显隐开关与隐藏后消息转投大宠通知栈：见 [SMALL_PETS_VISIBILITY_CONTRACT](SMALL_PETS_VISIBILITY_CONTRACT.md)
- 贴图回退（模型加载失败时 `<img>`）：`height: 78px`（234 = 78 × 3 倍的历史出处）
- 主窗口：`560 × 760`（main.js `createWindow`）
- 层级：小宠 z-index 10 > 大宠 2

## 4. 修改纪律

1. 改 234 这个数 = 改用户契约 → 必须大王明确确认。
2. 任何触及小宠尺寸的提交，必须同步更新本文件（历史一节追加一行：日期 + 提交号 + 改了什么 + 为什么）。
3. commit message 必须写清"小宠显示高度从 X 变为 Y"，禁止只写"渲染方式优化"这类看不到视觉结果的措辞。

## 5. 变更历史

- 2026-12-15：小宠行底距统一为 `var(--platform-bottom) = 84px`（原基础 48px、maid 主题被皮肤覆盖为 132px）。实测大宠视觉底部 ≈647px，原小宠脚底 ≈598px 偏高约 49px；下移后脚底 ≈647px 对齐。基础/style 与 `html body.skin-maid #platform-pets` 同用该变量。
