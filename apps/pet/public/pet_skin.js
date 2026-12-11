/**
 * 桌宠皮肤渲染器（L1 契约实现）
 *
 * 职责：把 skin.json 里的「设计基准尺寸」换算成当前窗口下的 CSS 变量。
 * 规则（与 docs/superpowers/specs/2026-12-10-pet-contract-v1.md §1.3 一致）：
 *
 *   k = clamp(viewportWidth / baseWidth, minK, maxK)
 *
 *   高度定标类（overlay / tile / corner / stretch-w）：
 *     displayH = hostPx × k
 *     displayW = srcW × (displayH / srcH)      ← 只按高度定标，位图不拉伸
 *   显式宽高类（hostW/hostH）：
 *     displayW = hostW × k，displayH = hostH × k
 *   九宫格（frame）：
 *     border-image-width = slice × k
 *
 * 渲染器只输出 CSS 变量，具体摆放仍在 skin.css —— 但 CSS 里**不再出现魔法数字**，
 * 一律 `var(--sk-…)`。变量缺失时尺寸为 0（故障可见），不做像素兜底。
 */

const DEFAULT_CANDIDATES = [
  "./skins/maid-atelier/skin.json",
];

function clamp(value, lo, hi) {
  return Math.min(hi, Math.max(lo, value));
}

function scaleNumber(raw, k) {
  return Math.round(raw * k * 100) / 100;
}

/** 把 "auto 69px" / "102px 32px" 这类尺寸串里的数字部分乘 k（auto/百分比/max() 原样保留） */
function scaleSizeList(list, k, key, hostPx) {
  return list.map((part) => {
    if (/^auto$/i.test(part)) return part;
    if (/%/.test(part) || /max\(|clamp\(|calc\(/.test(part)) return part;
    const m = /^(-?[\d.]+)px$/.exec(part);
    if (!m) return part;
    const n = Number(m[1]);
    if (n === 0) return part;
    // hostPx 是「基准高度」，占位数值按 k 缩；其它（偏移）也按 k 缩
    return `${scaleNumber(n, k)}px`;
  });
}

export async function loadSkinDescriptor(path = "") {
  const candidates = path ? [path] : DEFAULT_CANDIDATES;
  for (const url of candidates) {
    try {
      const res = await fetch(url, { cache: "no-store" });
      if (!res.ok) continue;
      return await res.json();
    } catch {
      /* 下一个候选 */
    }
  }
  return null;
}

export function computeScale(descriptor, viewportWidth) {
  const scale = descriptor.scale || {};
  const baseWidth = Number(scale.baseWidth) || 720;
  const minK = Number(scale.minK) || 0.4;
  const maxK = Number(scale.maxK) || 1;
  return clamp(viewportWidth / baseWidth, minK, maxK);
}

/**
 * 算出每个资产的显示尺寸。返回 { key: {w,h,srcW,srcH,k} }。
 * 纯函数：不碰 DOM，便于契约测试直接断言。
 */
export function resolveAssetSizes(descriptor, k) {
  const out = {};
  for (const asset of descriptor.assets || []) {
    const key = asset.key;
    if (!key) continue;
    const srcW = Number(asset.srcW) || 0;
    const srcH = Number(asset.srcH) || 0;
    let w = 0;
    let h = 0;
    if (asset.hostW && asset.hostH) {
      w = scaleNumber(Number(asset.hostW), k);
      h = scaleNumber(Number(asset.hostH), k);
    } else if (asset.hostH) {
      // 只给高度（缎带填充这类横向拉伸件）：宽度按源宽高比推
      h = scaleNumber(Number(asset.hostH), k);
      w = srcH > 0 ? scaleNumber(srcW * (h / srcH), 1) : 0;
    } else if (asset.hostPx) {
      h = scaleNumber(Number(asset.hostPx), k);
      w = srcH > 0 ? scaleNumber(srcW * (h / srcH), 1) : 0;
    } else if (srcH > 0) {
      // 没有宿主尺寸声明就用源尺寸 × k（不该出现；出现说明 skin.json 缺字段）
      h = scaleNumber(srcH, k);
      w = scaleNumber(srcW, k);
    }
    out[key] = {
      w,
      h,
      containerH: asset.containerPx ? scaleNumber(Number(asset.containerPx), k) : null,
      srcW,
      srcH,
      k,
      role: asset.role || "overlay",
      offsetX: asset.offsetX ? scaleNumber(Number(asset.offsetX), k) : null,
      // 0 是合法值（中段填满到中线），不能当成缺省 -> 只有 undefined 才不发变量
      fillInset: asset.fillInsetPx === undefined || asset.fillInsetPx === null ? null : scaleNumber(Number(asset.fillInsetPx), k),
      slice: asset.slice || null,
    };
  }
  return out;
}

/**
 * 输入框（composer）布局：**不改缩放公式**，只是把 skin.json 里 composer 段的
 * 设计值同样按 k 缩一遍，再用渲染器已算好的蝴蝶结尺寸算「组件总高」。
 *
 * 所有数值都以她 DSH 页面的实测为基准（见 docs/superpowers/plans/2026-12-09-pet-gap-audit.md §11.4）：
 *   - 蝴蝶结底边钉在卡片顶边 → 它整体位于卡片之上，占高 = bowH
 *   - 缎带层以她的 :before inset（frameTop/frameSide）为锚点，横跨卡片两侧各 frameSide
 */
export function resolveComposerLayout(descriptor, k, viewportWidth) {
  const c = descriptor.composer || {};
  const d = c.design || {};
  const content = c.content || {};
  const lace = c.lace || {};
  const num = (v) => Number(v) || 0;
  // **一个缩放因子贯穿全部几何**：桌宠的输入框 = 她 720 档设计的等比缩小
  // 我们的卡片宽恒等于她的（视口 − 2×16），所以她的固定像素值 1:1 照用；s 只作为「整体做小一圈」的旋钮
  const s = num(c.designScale) || 1;
  const z = (v) => Math.round(num(v) * s * 100) / 100;
  const bowH = z(d.bowH);
  // 文字不随 s 缩（可读性例外）；几何（边框/缎带/蕾丝/圆角/内边距）全部随 s
  const fontPx = num(content.fontPx) || 13;
  const linePx = fontPx * (num(content.lineHeight) || 1.45);
  const padTop = z(d.laceTop + d.laceH - d.frameTop + 2);   // 让开蕾丝墨迹
  const padBottom = z(d.padBottom);
  const minLines = num(content.minLines) || 2;
  const toolbarH = z(d.toolbarH);
  const minHeight = Math.round(padTop + minLines * linePx + 6 + toolbarH + padBottom);
  return {
    scale: s,
    // 卡片宽 = (视口 − 32) × s，居中：整体缩小时盒子一起缩，不是拉满
    marginX: Math.round(((viewportWidth - (viewportWidth - 32) * s) / 2) * 100) / 100,
    bottom: z(c.bottom),
    padTop,
    padBottom,
    minHeight,
    radiusCard: z(d.radiusCard),
    // 白面圆角按方向取：横向 = 侧边框 − 帧外扩；纵向「上 = 上边框 − 上外扩」「下 = 下边框 − 下外扩」。
    // 她的内角本来就不等（54/72/52 对 14/20/18），用同一个半径会在底角多缩进去一块。
    radiusX: z(d.bwSide - d.frameSide),
    radiusTopY: z(d.bwTop - d.frameTop),
    radiusBottomY: z(d.bwBottom - d.frameBottom),
    radiusSurface: z(d.radiusSurface),
    surfaceTop: z((d.surface || {}).top),
    surfaceSide: z((d.surface || {}).side),
    surfaceBottom: z((d.surface || {}).bottom),
    frameTop: z(d.frameTop),
    frameSide: z(d.frameSide),
    frameBottom: z(d.frameBottom),
    frameBwTop: z(d.bwTop),
    frameBwSide: z(d.bwSide),
    frameBwBottom: z(d.bwBottom),
    capW: z(d.capW),
    capH: z(d.capH),
    capX: z(d.capX),
    capY: z(d.capY),
    fillX: z(d.fillX),
    fillInset: z(d.fillInset),
    bowW: Math.round(268 * (bowH / 121) * 100) / 100,
    bowH,
    // 蝴蝶结顶 = 帧顶 + bowY ⇒ 相对卡片顶是 -(frameTop - bowY)
    bowTop: -(z(d.frameTop) - z(d.bowY)),
    bowY: z(d.bowY),
    bowDrop: z(d.frameTop) - z(d.bowY) * 0 + 0 + (z(d.bowH) - z(d.frameTop) + z(d.bowY)),
    laceTop: z(d.laceTop) - z(d.frameTop),
    laceLeft: z(d.laceSide) - z(d.frameSide),
    laceW: z(d.laceW),
    laceH: z(d.laceH),
    contentFontPx: fontPx,
    minLines: num(content.minLines) || 1,
    toolbarH,
    contentMaxPx: Math.round(num(content.maxLines) * num(content.fontPx) * num(content.lineHeight) * s),
    contentMinPx: Math.round(num(content.minLines) * num(content.fontPx) * num(content.lineHeight) * s),
    // 从窗口底到帧顶：底距 + 帧上外扩（卡片高度动态，另由 --sk-card-h 补）
    bottomReserve: z(c.bottom) + z(d.frameTop),
  };
}

/** 把 composer 布局写成 CSS 变量（她的固定像素值直接发，不再乘 k） */
export function applyComposerVariables(layout, root = document.documentElement) {
  const px = (n, v) => root.style.setProperty(`--sk-${n}`, `${v}px`);
  px("composer-mx", layout.marginX);
  px("composer-bottom", layout.bottom);
  px("composer-padtop", layout.padTop);
  px("composer-padbottom", layout.padBottom);
  px("composer-minh", layout.minHeight);
  px("card-radius-x", layout.radiusSurface);
  px("card-radius-y", layout.radiusSurface);
  // 白底（核心底）外扩：铺满九宫格盒，描边像素图叠在上面 —— 否则内外层之间会露缝
  root.style.setProperty("--sk-surface-top", `${layout.surfaceTop}px`);
  root.style.setProperty("--sk-surface-side", `${layout.surfaceSide}px`);
  root.style.setProperty("--sk-surface-bottom", `${layout.surfaceBottom}px`);
  px("composer-radius", layout.radiusCard);
  px("frame-top", layout.frameTop);
  px("frame-side", layout.frameSide);
  px("frame-bottom", layout.frameBottom);
  px("frame-bw-top", layout.frameBwTop);
  px("frame-bw-side", layout.frameBwSide);
  px("frame-bw-bottom", layout.frameBwBottom);
  px("ribbon-cap-w", layout.capW);
  px("ribbon-cap-h", layout.capH);
  px("ribbon-capx", layout.capX);
  px("ribbon-capy", layout.capY);
  px("ribbon-fillx", layout.fillX);
  px("ribbon-fill-inset", layout.fillInset);
  px("bow-w", layout.bowW);
  px("bow-h", layout.bowH);
  px("bow-top", layout.bowTop);
  px("bow-y", layout.bowY);
  px("bow-drop", layout.bowDrop);
  px("lace-top", layout.laceTop);
  px("lace-left", layout.laceLeft);
  px("lace-w", layout.laceW);
  px("lace-h", layout.laceH);
  root.style.setProperty("--sk-composer-fontpx", `${layout.contentFontPx}px`);
  px("scale", layout.scale);
  px("toolbar-h", layout.toolbarH);
  px("content-max", layout.contentMaxPx);
  px("reserve-bottom", layout.bottomReserve);
  root.dataset.skinBranch = layout.branch;
}
/** 把 composer 布局写成 CSS 变量（尺寸全在渲染器里算，CSS 里不许出现魔法数字） */
/** 把尺寸写进 :root 的 CSS 变量：--sk-<key>-w / -h / -off */
export function applySkinVariables(sizes, root = document.documentElement) {
  for (const [key, size] of Object.entries(sizes)) {
    root.style.setProperty(`--sk-${key}-w`, `${size.w}px`);
    root.style.setProperty(`--sk-${key}-h`, `${size.h}px`);
    if (size.offsetX !== null) root.style.setProperty(`--sk-${key}-off`, `${size.offsetX}px`);
    if (size.containerH !== null) root.style.setProperty(`--sk-${key}-ch`, `${size.containerH}px`);
    if (size.fillInset !== null) root.style.setProperty(`--sk-${key}-inset`, `${size.fillInset}px`);
    // 九宫格：边框宽度按 k 缩（slice 用原图比例值，不缩）
    if (size.role === "frame" && size.slice) {
      const parts = size.slice.split(/\s+/).map((n) => (/^\d+(\.\d+)?$/.test(n) ? scaleNumber(Number(n), size.k) : n));
      root.style.setProperty(`--sk-${key}-slice`, size.slice);
      root.style.setProperty(`--sk-${key}-bw`, parts.join(" "));
    }
  }
}

/**
 * 一次性完成：读描述 → 算 k → 写变量 → 打标记。
 * 失败返回 null（调用方据此决定是否降级渲染，但**不**在 CSS 里做像素兜底）。
 */
/**
 * 把蝴蝶结挂进输入框卡片里，并跟踪卡片高度。
 * 理由：她的蝴蝶结是 :before 的一层 background，天然跟着卡片盒；桌宠把它做成独立元素是为了能断言，
 * 但独立元素若用 fixed + 底距定位，卡片一长高就错位 —— 所以搬进卡片做绝对定位（top = 帧顶 + bowY）。
 */
export function mountComposerChrome() {
  if (typeof document === "undefined") return null;
  const card = document.getElementById("chatbar");
  const bow = document.getElementById("skin-maid-bow");
  if (!card) return null;
  if (bow && bow.parentElement !== card) card.appendChild(bow);
  // 衬底：独立一层（她 ::after 的 inset 4/-8/-10），所有装饰锚在布局盒上
  let surf = document.getElementById("skin-maid-surface");
  if (!surf) {
    surf = document.createElement("div");
    surf.id = "skin-maid-surface";
    surf.setAttribute("aria-hidden", "true");
  }
  if (surf.parentElement !== card) card.insertBefore(surf, card.firstChild);
  if (typeof ResizeObserver !== "undefined") {
    const root = document.documentElement;
    const sync = () => root.style.setProperty("--sk-card-h", `${card.offsetHeight}px`);
    if (!mountComposerChrome._ro) {
      mountComposerChrome._ro = new ResizeObserver(sync);
      mountComposerChrome._ro.observe(card);
    }
    sync();
  }
  return card;
}

export async function initSkin(viewportWidth = window.innerWidth, path = "") {
  const descriptor = await loadSkinDescriptor(path);
  if (!descriptor) return null;
  const k = computeScale(descriptor, viewportWidth);
  const sizes = resolveAssetSizes(descriptor, k);
  applySkinVariables(sizes);
  const layout = resolveComposerLayout(descriptor, k, viewportWidth);
  applyComposerVariables(layout);
  mountComposerChrome();
  document.body.classList.add("skin-ready");
  document.body.dataset.skin = descriptor.id || "";
  return { descriptor, k, sizes, layout };
}

if (typeof window !== "undefined") {
  window.__siqqisSkin = {
    initSkin,
    computeScale,
    resolveAssetSizes,
    resolveComposerLayout,
    applySkinVariables,
    applyComposerVariables,
    loadSkinDescriptor,
  };
}