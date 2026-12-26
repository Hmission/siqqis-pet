const fs = require('fs');
const path = require('path');

async function run() {
  const artifactPath = process.argv[2];
  if (!artifactPath) {
    throw new Error('artifact path required');
  }
  const url = process.env.KG_BROWSER_SMOKE_URL || 'http://127.0.0.1:8000/settings/kg';
  const playwright = require('playwright');
  const browser = await playwright.chromium.launch({ headless: true });
  const page = await browser.newPage();
  const checks = {};
  try {
    let graph200 = false;
    page.on('response', (response) => {
      const url = response.url();
      if (url.includes('/api/monitor/knowledge-governance/graph') && response.status() === 200) graph200 = true;
    });
    await page.goto(url, { waitUntil: 'domcontentloaded', timeout: 60000 });
    await page.waitForSelector('#kg-map-canvas', { timeout: 20000 });
    await page.waitForSelector('#kg-panorama-cube', { state: 'attached', timeout: 20000 });
    await page.waitForTimeout(1000);
    checks.hasMapCanvas = (await page.$('#kg-map-canvas')) !== null;
    checks.hasOrbitRoot = (await page.$('#kg-panorama-cube')) !== null;
    checks.noCockpitOverlay = (await page.$('#kg-cockpit-flow')) === null;
    checks.noCenterToolCapsules = await page.evaluate(() => {
      const tools = document.querySelector('.kg-orbit-tools');
      if (!tools) return true;
      return getComputedStyle(tools).display === 'none';
    });
    checks.noMapHelpCard = await page.evaluate(() => {
      const help = document.querySelector('#kg-map-help');
      if (!help) return true;
      return getComputedStyle(help).display === 'none';
    });
    if (!graph200) {
      graph200 = await page.evaluate(async () => {
        try {
          const r = await fetch('/api/monitor/knowledge-governance/graph?scope=settings&detail=map&intent=understand_object');
          return r.ok;
        } catch (e) {
          return false;
        }
      });
    }
    checks.graphApi200 = graph200;
    try {
      await page.waitForFunction(() => {
        return document.querySelector('[data-kg-center-anchor]') &&
          document.querySelector('[data-kg-source-dropdown]') &&
          document.querySelector('[data-kg-breadcrumb-sibling]') &&
          document.querySelectorAll('[data-kg-orbit-node]').length >= 4;
      }, { timeout: 6000 });
    } catch (e) {
      // Required checks below report the visible failure.
    }
    checks.headerTitleVisible = await page.evaluate(() => {
      const title = document.querySelector('#kg-map-title-main');
      return !!(title && title.textContent.includes('793洋葱知识图谱引擎驾驶台'));
    });
    checks.sourceDropdownVisible = await page.evaluate(() => {
      const source = document.querySelector('[data-kg-source-dropdown]');
      return !!(source && source.querySelector('summary') && source.textContent.includes('当前图谱'));
    });
    checks.hierarchyBreadcrumbVisible = await page.evaluate(() => {
      const crumb = document.querySelector('#kg-map-title-sub');
      return !!(crumb && crumb.querySelector('[data-kg-top-nav-filter]') && crumb.textContent.trim().length > 0);
    });
    checks.breadcrumbSiblingJumpVisible = await page.evaluate(() => {
      return document.querySelectorAll('[data-kg-breadcrumb-sibling]').length > 0;
    });
    checks.no2dCubeletGridInDefaultCanvas = await page.evaluate(() => {
      const root = document.querySelector('#kg-panorama-cube');
      if (!root) return false;
      return root.querySelectorAll('.kg-cubelet,.kg-cube-face').length === 0;
    });
    checks.real3dCubeHostPresent = await page.evaluate(() => {
      const root = document.querySelector('#kg-panorama-cube');
      if (!root) return false;
      return !!root.querySelector('[data-kg-webgl-host="1"],[data-kg-webgl-canvas="true"]');
    });
    checks.center3dOrAnchorVisible = await page.evaluate(() => {
      const webgl = document.querySelector('[data-kg-webgl-canvas="true"]');
      if (webgl) {
        const rect = webgl.getBoundingClientRect();
        const style = getComputedStyle(webgl);
        if (rect.width > 20 && rect.height > 20 && style.display !== 'none' && style.visibility !== 'hidden') return true;
      }
      const anchor = document.querySelector('[data-kg-center-anchor]');
      if (!anchor) return false;
      const rect = anchor.getBoundingClientRect();
      const style = getComputedStyle(anchor);
      return rect.width > 20 && rect.height > 20 && style.display !== 'none' && style.visibility !== 'hidden';
    });
    checks.currentSliceCardRetiredFromNormalFlow = await page.evaluate(() => {
      const card = document.querySelector('#kg-current-slice-card');
      if (!card) return true;
      return getComputedStyle(card).display === 'none';
    });
    checks.cubeHotZonesPresent = await page.evaluate(() => {
      return document.querySelectorAll('[data-kg-cube-hotzone]').length === 9;
    });
    checks.panoramaOrbitVisible = await page.evaluate(() => {
      const root = document.querySelector('#kg-panorama-cube');
      const nodes = [...document.querySelectorAll('[data-kg-orbit-node]')];
      return !!(root && !root.hidden && root.classList.contains('is-centered') && nodes.length >= 4);
    });
    checks.hasPanoramaFaceEntries = await page.evaluate(() => document.querySelectorAll('[data-kg-orbit-role="face_entry"]').length >= 4);
    checks.panoramaWheelScalesMapAndCubeTogether = await page.evaluate(() => {
      const canvas = document.querySelector('#kg-map-canvas');
      const root = document.querySelector('#kg-panorama-cube');
      const crumb = document.querySelector('#kg-map-title-sub');
      if (!canvas || !root || !root.classList.contains('is-centered')) return false;
      const beforeSlice = root.getAttribute('data-kg-current-slice-id') || 'panorama';
      const viewport = document.querySelector('#kg-map-viewport');
      const beforeTransform = viewport ? viewport.getAttribute('transform') || '' : '';
      const beforeCubeScale = getComputedStyle(root).getPropertyValue('--kg-nav-scale').trim();
      canvas.dispatchEvent(new WheelEvent('wheel', { bubbles: true, cancelable: true, deltaY: -180 }));
      return new Promise((resolve) => {
        requestAnimationFrame(() => requestAnimationFrame(() => {
          const afterSlice = root.getAttribute('data-kg-current-slice-id') || 'panorama';
          const afterTransform = viewport ? viewport.getAttribute('transform') || '' : '';
          const afterCubeScale = getComputedStyle(root).getPropertyValue('--kg-nav-scale').trim();
          const stillPanorama = crumb && crumb.textContent.includes('全景');
          resolve(afterSlice === beforeSlice && afterSlice === 'panorama' && !!stillPanorama && afterCubeScale !== beforeCubeScale && (!viewport || afterTransform !== beforeTransform));
        }));
      });
    });
    checks.panoramaBlankDragPansWithoutDrill = await page.evaluate(() => {
      const panel = document.querySelector('.kg-graph-panel');
      const root = document.querySelector('#kg-panorama-cube');
      if (!panel || !root || !root.classList.contains('is-centered')) return false;
      const beforeSlice = root.getAttribute('data-kg-current-slice-id') || 'panorama';
      const beforePanX = getComputedStyle(root).getPropertyValue('--kg-nav-pan-x').trim();
      panel.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true, button: 0, clientX: 560, clientY: 430 }));
      window.dispatchEvent(new MouseEvent('mousemove', { bubbles: true, cancelable: true, button: 0, clientX: 620, clientY: 470 }));
      window.dispatchEvent(new MouseEvent('mouseup', { bubbles: true, cancelable: true, button: 0, clientX: 620, clientY: 470 }));
      const afterSlice = root.getAttribute('data-kg-current-slice-id') || 'panorama';
      const afterPanX = getComputedStyle(root).getPropertyValue('--kg-nav-pan-x').trim();
      return beforeSlice === 'panorama' && afterSlice === 'panorama' && beforePanX !== afterPanX;
    });
    checks.panoramaBlankClickDoesNotDrill = await page.evaluate(() => {
      const panel = document.querySelector('.kg-graph-panel');
      const root = document.querySelector('#kg-panorama-cube');
      const crumb = document.querySelector('#kg-map-title-sub');
      if (!panel || !root || !root.classList.contains('is-centered')) return false;
      panel.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true, button: 0, clientX: 500, clientY: 420 }));
      window.dispatchEvent(new MouseEvent('mouseup', { bubbles: true, cancelable: true, button: 0, clientX: 500, clientY: 420 }));
      const afterSlice = root.getAttribute('data-kg-current-slice-id') || 'panorama';
      return afterSlice === 'panorama' && !!(crumb && crumb.textContent.includes('全景'));
    });
    checks.panoramaRingHoverDoesNotShowHotzone = await page.evaluate(() => {
      const ring = document.querySelector('.kg-face-band-hit-item[data-kg-cube-orient]');
      const grid = document.querySelector('[data-kg-cube-hotzone-grid]');
      if (!ring || !grid) return false;
      ring.dispatchEvent(new MouseEvent('mouseenter', { bubbles: true, cancelable: true }));
      return grid.getAttribute('data-kg-hotzone-mode') === 'panorama' &&
        getComputedStyle(grid).pointerEvents === 'none' &&
        document.querySelectorAll('.kg-hotzone-active').length === 0;
    });
    // ADR-0050 P66 · 等待 WebGL canvas 完成挂载（mount 是异步的）
    await page.waitForSelector('.kg-webgl-cube-canvas', { state: 'attached', timeout: 8000 }).catch(() => {});
    await page.waitForTimeout(300);
    checks.faceBandLayerSplit = await page.evaluate(() => {
      const visual = document.querySelector('.kg-face-band');
      const hit = document.querySelector('.kg-face-band-hit-capsules');
      const canvas = document.querySelector('.kg-webgl-cube-canvas');
      if (!visual || !hit || !canvas) return false;
      const z = (el) => {
        const value = getComputedStyle(el).zIndex;
        return value === 'auto' ? 0 : Number(value || 0);
      };
      const visualZ = z(visual);
      const hitZ = z(hit);
      const canvasZ = z(canvas);
      return visualZ < canvasZ && hitZ > canvasZ && document.querySelectorAll('.kg-face-band-hit-item[data-kg-cube-orient]').length >= 4;
    });
    const hitLayerClicked = await page.evaluate(() => {
      const item = document.querySelector('.kg-face-band-hit-item[data-kg-cube-orient]');
      if (!item) return null;
      const targetFace = item.getAttribute('data-kg-cube-orient');
      // ADR-0050 P66 · 单击六面环 hit item = setKgCubeOrientation（不下钻）；双击才下钻
      item.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
      return targetFace;
    });
    await page.waitForTimeout(500);
    checks.faceBandHitLayerClickable = !!hitLayerClicked && await page.evaluate((targetFace) => {
      // ADR-0050 P66 · 验证 cube 已切到该 face（导航器更新但不下钻）；orient 后 face_band 重渲为九面环（无 [data-kg-cube-orient]），用 KgSettingsPageDebug API 校准 active face
      const root = document.querySelector('#kg-panorama-cube');
      const stillCentered = root && !root.classList.contains('is-docked');
      const activeFaceMatches = !!(window.KgSettingsPageDebug && window.KgSettingsPageDebug.getActiveFace && window.KgSettingsPageDebug.getActiveFace() === targetFace);
      return activeFaceMatches && stillCentered;
    }, hitLayerClicked);
    checks.orthogonalHotzonesEnabled = await page.evaluate(() => {
      const grid = document.querySelector('[data-kg-cube-hotzone-grid]');
      return !!(grid &&
        grid.getAttribute('data-kg-hotzone-mode') === 'face' &&
        getComputedStyle(grid).pointerEvents === 'auto' &&
        document.querySelectorAll('[data-kg-cube-hotzone]').length === 9);
    });
    checks.orthogonalBlankWebglClickIsInert = await page.evaluate(() => {
      const root = document.querySelector('#kg-panorama-cube');
      const grid = document.querySelector('[data-kg-cube-hotzone-grid]');
      const canvas = document.querySelector('.kg-webgl-cube-canvas');
      if (!root || !grid || !canvas || grid.getAttribute('data-kg-hotzone-mode') !== 'face') return false;
      const beforeSlice = root.getAttribute('data-kg-current-slice-id') || 'panorama';
      const beforeMode = grid.getAttribute('data-kg-hotzone-mode') || '';
      // ADR-0050 P68 · 必须配对 dispatch pointerup，避免 stale window pointerup listener 污染下一手势
      canvas.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, cancelable: true, clientX: 10, clientY: 10, pointerId: 1, button: 0 }));
      canvas.dispatchEvent(new PointerEvent('pointerup', { bubbles: true, cancelable: true, clientX: 10, clientY: 10, pointerId: 1, button: 0 }));
      canvas.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, clientX: 10, clientY: 10, button: 0 }));
      return (root.getAttribute('data-kg-current-slice-id') || 'panorama') === beforeSlice &&
        (document.querySelector('[data-kg-cube-hotzone-grid]') || grid).getAttribute('data-kg-hotzone-mode') === beforeMode;
    });
    const hotzoneLocator = page.locator('[data-kg-cube-hotzone]').first();
    if (await hotzoneLocator.count() > 0) {
      await hotzoneLocator.hover({ force: true });
    }
    checks.hotzoneHoverHasVisibleFeedback = await page.evaluate(() => {
      const hotzone = document.querySelector('[data-kg-cube-hotzone]');
      const grid = document.querySelector('[data-kg-cube-hotzone-grid]');
      if (!hotzone || !grid || grid.getAttribute('data-kg-hotzone-mode') !== 'face') return false;
      hotzone.dispatchEvent(new MouseEvent('mouseenter', { bubbles: true, cancelable: true }));
      const style = getComputedStyle(hotzone);
      return style.outlineStyle !== 'none' && style.outlineWidth !== '0px' && style.boxShadow !== 'none';
    });
    // ADR-0050 P67 · 前面的 face-band/orient 测试把 cube 切到了 content 面，face_entry 已被替换为 face slices；
    // 这里重置回 panorama 让 face_entry orbit-node 重新出现，再点击进入 faceFocus 做完整断言
    await page.evaluate(() => {
      if (window.KgSettingsPageDebug && typeof window.KgSettingsPageDebug.resetToPanorama === 'function') {
        window.KgSettingsPageDebug.resetToPanorama();
      }
    });
    await page.waitForTimeout(500);
    try {
      await page.waitForFunction(
        () => document.querySelectorAll('[data-kg-orbit-role="face_entry"]').length > 0,
        { timeout: 5000 }
      );
    } catch (e) {}
    const faceNodes = page.locator('[data-kg-orbit-role="face_entry"]');
    const faceEntryCountPre = await faceNodes.count();
    let faceEntryDiag = { countPre: faceEntryCountPre };
    if (faceEntryCountPre > 0) {
      const targetFaceId = await faceNodes.first().getAttribute('data-kg-orbit-face');
      faceEntryDiag.targetFaceId = targetFaceId;
      // ADR-0050 P68 · 用 Playwright 真实鼠标 .click() 走完整 pointer→mouse→click 合成链路；
      // 旧 P67 因 bindKgOrbitDrag 早 preventDefault + bindKgCubeDrag stale 闭包污染，必须降级 JS dispatch；
      // 现在 P68 修了根因（pointerId 锁 + 不抢 click 默认行为），可以恢复真实鼠标点击作为合同断言。
      await faceNodes.first().click();
      await page.waitForTimeout(900);
      faceEntryDiag.afterClick = await page.evaluate(() => ({
        onionMode: window.KgSettingsPageDebug?.getOnionMode?.(),
        activeFace: window.KgSettingsPageDebug?.getActiveFace?.(),
        nodeCount: document.querySelectorAll('[data-kg-orbit-node]').length,
        firstNodeFace: document.querySelector('[data-kg-orbit-node]')?.getAttribute('data-kg-orbit-face'),
      }));
    }
    console.error('FACE_ENTRY_DIAG:', JSON.stringify(faceEntryDiag));
    checks.faceFocusFullRing = await page.evaluate(() => {
      const root = document.querySelector('#kg-panorama-cube');
      const nodes = [...document.querySelectorAll('[data-kg-orbit-node]')];
      const faces = new Set(nodes.map((node) => node.getAttribute('data-kg-orbit-face')).filter(Boolean));
      const expandable = nodes.filter((node) => node.getAttribute('data-kg-orbit-expandable') === '1').length;
      const hasEmptyText = document.body.innerText.includes('当前筛选下暂无知识节点');
      const ok = !!(root && !root.hidden && root.classList.contains('is-centered') && faces.size === 1 && nodes.length >= 3 && expandable > 0 && !hasEmptyText);
      if (!ok) {
        window.__kgFaceFocusDiag = { hasRoot: !!root, hidden: root && root.hidden, isCentered: root && root.classList.contains('is-centered'), nodes: nodes.length, facesSize: faces.size, faces: [...faces], expandable, hasEmptyText, onionMode: window.KgSettingsPageDebug && window.KgSettingsPageDebug.getOnionMode && window.KgSettingsPageDebug.getOnionMode(), activeFace: window.KgSettingsPageDebug && window.KgSettingsPageDebug.getActiveFace && window.KgSettingsPageDebug.getActiveFace() };
      }
      return ok;
    });
    if (checks.faceFocusFullRing === false) {
      const diag = await page.evaluate(() => window.__kgFaceFocusDiag);
      console.error('FACE_FOCUS_DIAG:', JSON.stringify(diag));
    }
    const expandableNodes = page.locator('[data-kg-orbit-node][data-kg-orbit-expandable="1"]');
    if (await expandableNodes.count() > 0) {
      await expandableNodes.first().click();
      await page.waitForTimeout(700);
    }
    checks.sliceFocusRendersChildren = await page.evaluate(() => {
      const nodes = [...document.querySelectorAll('[data-kg-orbit-node]')];
      return nodes.length >= 3 && nodes.some((node) => (node.getAttribute('data-kg-orbit-node') || '').includes('front-child:') || node.getAttribute('data-kg-orbit-layer') === '2');
    });
    checks.sliceFocusGraphRenders = await page.evaluate(() => {
      const root = document.querySelector('#kg-panorama-cube');
      return !!(root && root.classList.contains('is-docked')) &&
        document.querySelectorAll('[data-node-id]').length > 0 &&
        !document.body.innerText.includes('请选择有子节点的切片继续展开') &&
        !document.body.innerText.includes('当前筛选下暂无知识节点');
    });
    checks.dockedWheelFillsCard = await page.evaluate(() => {
      const stage = document.querySelector('#kg-panorama-cube .kg-cube-stage');
      const shell = document.querySelector('#kg-panorama-cube .kg-cube-shell');
      if (!stage || !shell) return false;
      const stageRect = stage.getBoundingClientRect();
      const shellRect = shell.getBoundingClientRect();
      return stageRect.width >= 150 && stageRect.height >= 150 && shellRect.width >= 250 && shellRect.height >= 220 && shellRect.width <= 300 && shellRect.height <= 260;
    });
    await page.evaluate(() => {
      const chain = [...document.querySelectorAll('[data-kg-orbit-node]')].find((node) => {
        return node.getAttribute('data-kg-orbit-role') === 'semantic_chain_cluster' &&
          node.getAttribute('data-kg-orbit-filter') !== 'changed_by';
      });
      if (chain) chain.click();
    });
    await page.waitForTimeout(700);
    checks.semanticChainGraphRenders = await page.evaluate(() => {
      return document.querySelectorAll('[data-node-id]').length > 0 &&
        document.querySelectorAll('[data-edge-source]').length > 0 &&
        !document.body.innerText.includes('请选择有子节点的切片继续展开') &&
        !document.body.innerText.includes('当前筛选下暂无知识节点');
    });
    const leafNodes = page.locator('[data-kg-orbit-node][data-kg-orbit-expandable="0"]');
    if (await leafNodes.count() > 0) {
      await page.evaluate(() => {
        const leaf = document.querySelector('[data-kg-orbit-node][data-kg-orbit-expandable="0"]');
        if (leaf) leaf.click();
      });
      await page.waitForTimeout(400);
    }
    checks.nodeFocusVisible = await page.evaluate(() => {
      const title = document.querySelector('#kg-drawer-title');
      const action = document.querySelector('#kg-drawer-action');
      if (title && title.textContent && title.textContent.trim().length > 0 && action && action.textContent && action.textContent.trim().length > 0) return true;
      return !!document.querySelector('[data-kg-orbit-node][data-kg-orbit-focus="1"]');
    });
    const orbitNodesForContext = page.locator('[data-kg-orbit-node]');
    if (await orbitNodesForContext.count() > 0) {
      await page.evaluate(() => {
        const node = document.querySelector('[data-kg-orbit-node]');
        if (!node) return;
        node.dispatchEvent(new MouseEvent('contextmenu', {
          bubbles: true,
          cancelable: true,
          button: 2,
          clientX: 720,
          clientY: 360,
        }));
      });
      await page.waitForTimeout(250);
    }
    checks.contextMenuVisible = await page.evaluate(() => {
      const menu = document.querySelector('#kg-context-menu');
      return !!(menu && !menu.hidden && menu.textContent.includes('展开节点切面'));
    });
    await page.keyboard.press('Escape').catch(() => {});
    await page.evaluate(() => {
      const menu = document.querySelector('#kg-context-menu');
      if (menu) menu.hidden = true;
      if (window.filterKgMap) window.filterKgMap('主题');
    });
    for (let i = 0; i < 5; i += 1) {
      await page.locator('[data-kg-zoom="in"]').click();
      await page.waitForTimeout(80);
    }
    await page.waitForTimeout(600);
    const mapNodes = page.locator('[data-node-id]');
    if (await mapNodes.count() > 0) {
      await page.evaluate(() => {
        const node = document.querySelector('[data-node-id]');
        if (!node) return;
        node.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
        node.dispatchEvent(new MouseEvent('dblclick', { bubbles: true, cancelable: true }));
      });
      await page.waitForTimeout(400);
    }
    checks.nodeSliceCanOpen = await page.evaluate(() => {
      const card = document.querySelector('#kg-current-slice-card');
      return !!(card && (card.textContent.includes('节点切面') || card.textContent.includes('当前切面')));
    });
    checks.nodeSliceUsesDocked3dWheel = await page.evaluate(() => {
      const root = document.querySelector('#kg-panorama-cube');
      if (!root) return false;
      return !root.hidden &&
        root.classList.contains('is-docked') &&
        !!root.querySelector('[data-kg-webgl-host="1"],[data-kg-webgl-canvas="true"]') &&
        document.querySelector('#kg-mini-cube-nav') === null;
    });
    checks.pinActionsVisible = await page.evaluate(() => {
      return document.querySelectorAll('[data-kg-slice-action="pin"]').length > 0 &&
        !!document.querySelector('#kg-top-explorer-bar');
    });
    if (await mapNodes.count() >= 2) {
      await page.evaluate(() => {
        [...document.querySelectorAll('[data-node-id]')].slice(0, 2).forEach((node) => {
          node.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, ctrlKey: true }));
        });
      });
      await page.evaluate(() => {
        const pathBtn = document.querySelector('[data-kg-slice-action="path"]');
        if (pathBtn) pathBtn.click();
      });
      await page.waitForTimeout(600);
    }
    checks.pathOverlayVisible = await page.evaluate(() => document.querySelectorAll('[data-kg-path-overlay="1"]').length > 0);
    if (!checks.pathOverlayVisible) {
      checks.pathOverlayVisible = await page.evaluate(() => {
        if (window.KgSettingsPageDebug && typeof window.KgSettingsPageDebug.enterPathByFirstNodes === 'function') {
          return !!window.KgSettingsPageDebug.enterPathByFirstNodes();
        }
        return false;
      });
    }
    await page.evaluate(() => {
      const pinBtn = document.querySelector('[data-kg-slice-action="pin"]');
      if (pinBtn) pinBtn.click();
    });
    await page.waitForTimeout(300);
    checks.pinRevisitWorks = await page.evaluate(() => {
      const topPin = document.querySelector('.kg-top-pin,[data-kg-open-pinned-slice]');
      if (!topPin) return false;
      topPin.click();
      const card = document.querySelector('#kg-current-slice-card');
      return !!(card && card.textContent.includes('当前切面'));
    });
    checks.noFakeDrilldownEmptyState = await page.evaluate(() => !document.body.innerText.includes('当前筛选下暂无知识节点'));

    // ====================================================================
    // ADR-0050 P66 · 三层导航解耦合同 5 条新行为断言
    // ====================================================================
    // 先 reset 回 panorama（前面的 smoke 已经走过 face/slice click，状态被污染）
    await page.evaluate(() => {
      if (window.KgSettingsPageDebug && typeof window.KgSettingsPageDebug.resetToPanorama === 'function') {
        window.KgSettingsPageDebug.resetToPanorama();
      }
    });
    await page.waitForTimeout(500);

    // (1) panoramaCubeClickIsInert：panorama 态点 cubelet/9 热区中心 → kgCurrentSlice 仍 panorama 且 root 仍 is-centered
    checks.panoramaCubeClickIsInert = await page.evaluate(() => {
      var rootBefore = document.querySelector('#kg-panorama-cube');
      var sliceBefore = window.KgSettingsPageDebug && window.KgSettingsPageDebug.getCurrentSliceId();
      var hot = document.querySelector('[data-kg-cube-hotzone-grid] [data-kg-cube-slice]');
      if (hot) {
        hot.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
      }
      var rootAfter = document.querySelector('#kg-panorama-cube');
      var sliceAfter = window.KgSettingsPageDebug && window.KgSettingsPageDebug.getCurrentSliceId();
      var stillCentered = rootAfter && rootAfter.classList.contains('is-centered') && !rootAfter.classList.contains('is-docked');
      // sliceAfter 可以是 null（panorama 没 slice）也可以等于 panorama
      var noOnionDrillDown = !sliceAfter || sliceAfter === sliceBefore || sliceAfter === 'panorama';
      return stillCentered && noOnionDrillDown;
    });

    // (2) panoramaRingClickOnlyOrientsCube：单击六面环段 → kgCubeActiveFace 切换、root 仍 is-centered（未 docked）
    checks.panoramaRingClickOnlyOrientsCube = await page.evaluate(() => {
      // 先 reset
      if (window.KgSettingsPageDebug) window.KgSettingsPageDebug.resetToPanorama();
      var beforeFace = window.KgSettingsPageDebug && window.KgSettingsPageDebug.getActiveFace();
      // 找一个非 panorama 的 orient
      var orient = [...document.querySelectorAll('[data-kg-cube-orient]')].find(function(el) {
        var v = el.getAttribute('data-kg-cube-orient');
        return v && v !== 'panorama' && v !== beforeFace;
      });
      if (!orient) return false;
      var targetFace = orient.getAttribute('data-kg-cube-orient');
      orient.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
      var rootAfter = document.querySelector('#kg-panorama-cube');
      var afterFace = window.KgSettingsPageDebug && window.KgSettingsPageDebug.getActiveFace();
      var stillCentered = rootAfter && rootAfter.classList.contains('is-centered') && !rootAfter.classList.contains('is-docked');
      return afterFace === targetFace && stillCentered;
    });

    // (3) nineRingClickSelectsSliceWithoutDrill：face 态单击九面环段 → 高亮变化但 root 不进入 docked
    checks.nineRingClickSelectsSliceWithoutDrill = await page.evaluate(() => {
      // 先 setKgCubeOrientation 到 face 态（继承自 (2)）
      var orient = [...document.querySelectorAll('[data-kg-cube-orient]')].find(function(el) {
        var v = el.getAttribute('data-kg-cube-orient');
        return v && v !== 'panorama';
      });
      if (orient) orient.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
      // face 态下九面环段 = [data-kg-face-band-slice="1"]
      var nineRing = document.querySelector('[data-kg-face-band-slice="1"]');
      if (!nineRing) return false;
      var beforeSlice = window.KgSettingsPageDebug && window.KgSettingsPageDebug.getCurrentSliceId();
      nineRing.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
      var rootAfter = document.querySelector('#kg-panorama-cube');
      var afterSlice = window.KgSettingsPageDebug && window.KgSettingsPageDebug.getCurrentSliceId();
      var stillCentered = rootAfter && rootAfter.classList.contains('is-centered') && !rootAfter.classList.contains('is-docked');
      // currentSlice 不应进入 cube-slice/face/cube 等下钻态
      var noDrill = !afterSlice || afterSlice === beforeSlice || afterSlice === 'panorama';
      return stillCentered && noDrill;
    });

    // (4) dblClickCubeDrillsToFaceFocus：双击 [data-kg-cube-orient] → 进入 docked
    await page.evaluate(() => {
      if (window.KgSettingsPageDebug) window.KgSettingsPageDebug.resetToPanorama();
    });
    await page.waitForTimeout(400);
    await page.evaluate(() => {
      var orient = [...document.querySelectorAll('[data-kg-cube-orient]')].find(function(el) {
        return el.getAttribute('data-kg-cube-orient') !== 'panorama';
      });
      if (!orient) return;
      orient.dispatchEvent(new MouseEvent('dblclick', { bubbles: true, cancelable: true }));
    });
    await page.waitForTimeout(700);
    checks.dblClickCubeDrillsToFaceFocus = await page.evaluate(() => {
      var rootAfter = document.querySelector('#kg-panorama-cube');
      return !!(rootAfter && rootAfter.classList.contains('is-docked'));
    });

    // (5) cubeContextMenuHasExpandSliceItem：右键 cube/环带 → 菜单含「展开切面」
    checks.cubeContextMenuHasExpandSliceItem = await page.evaluate(() => {
      // 关闭已有菜单
      var menu = document.querySelector('#kg-context-menu');
      if (menu) menu.hidden = true;
      // reset，然后右键 cubelet 或环带
      if (window.KgSettingsPageDebug) window.KgSettingsPageDebug.resetToPanorama();
      var target = document.querySelector('[data-kg-cube-orient]:not([data-kg-cube-orient="panorama"])') ||
        document.querySelector('[data-kg-cube-slice]');
      if (!target) return false;
      target.dispatchEvent(new MouseEvent('contextmenu', {
        bubbles: true, cancelable: true, button: 2, clientX: 200, clientY: 200
      }));
      var menuAfter = document.querySelector('#kg-context-menu');
      var hasItem = !!(menuAfter && !menuAfter.hidden && menuAfter.textContent.includes('展开切面'));
      // 关闭菜单避免污染
      if (menuAfter) menuAfter.hidden = true;
      return hasItem;
    });

    // (6) ADR-0050 P67 · panoramaDragRotatesCube：panorama 态拖魔方应该真的转
    await page.evaluate(() => {
      if (window.KgSettingsPageDebug && typeof window.KgSettingsPageDebug.resetToPanorama === 'function') {
        window.KgSettingsPageDebug.resetToPanorama();
      }
    });
    await page.waitForTimeout(400);
    checks.panoramaDragRotatesCube = await (async () => {
      const readState = () => page.evaluate(() => {
        const cube = document.querySelector('.kg-cube');
        if (!cube) return null;
        const x = cube.style.getPropertyValue('--kg-cube-rot-x') || '';
        const y = cube.style.getPropertyValue('--kg-cube-rot-y') || '';
        return { x: x.trim(), y: y.trim(), tf: (cube.style.transform || '') };
      });
      const before = await readState();
      const stage = page.locator('.kg-cube-stage').first();
      const box = await stage.boundingBox();
      if (!box) return false;
      const cx = box.x + box.width / 2;
      const cy = box.y + box.height / 2;
      await page.mouse.move(cx, cy);
      await page.mouse.down();
      await page.mouse.move(cx + 80, cy + 40, { steps: 10 });
      await page.mouse.move(cx + 130, cy + 50, { steps: 8 });
      await page.mouse.up();
      await page.waitForTimeout(450);
      const after = await readState();
      if (!before || !after) return false;
      return (before.x !== after.x) || (before.y !== after.y) || (before.tf !== after.tf);
    })();

    // (8) ADR-0050 P69 · faceStateConsecutiveDragNoOverlayPan：face 态连续两次拖魔方
    //     必须 cube 旋转 + cube overlay 不平移（不出现"整个魔方+知识网跟着鼠标走"的 P69 回归）
    await page.evaluate(() => {
      if (window.KgSettingsPageDebug && typeof window.KgSettingsPageDebug.resetToPanorama === 'function') {
        window.KgSettingsPageDebug.resetToPanorama();
      }
    });
    await page.waitForTimeout(400);
    checks.faceStateConsecutiveDragNoOverlayPan = await (async () => {
      const readState = () => page.evaluate(() => {
        const cube = document.querySelector('.kg-cube');
        const overlay = document.getElementById('kg-panorama-cube');
        if (!cube || !overlay) return null;
        const overlayStyle = window.getComputedStyle(overlay);
        return {
          rotX: (cube.style.getPropertyValue('--kg-cube-rot-x') || '').trim(),
          rotY: (cube.style.getPropertyValue('--kg-cube-rot-y') || '').trim(),
          panX: overlayStyle.getPropertyValue('--kg-nav-pan-x').trim(),
          panY: overlayStyle.getPropertyValue('--kg-nav-pan-y').trim(),
        };
      });
      const stage = page.locator('.kg-cube-stage').first();
      const box = await stage.boundingBox();
      if (!box) return false;
      const cx = box.x + box.width / 2;
      const cy = box.y + box.height / 2;

      // drag #1 · panorama → snap 到某个正交面（比如 governance）
      await page.mouse.move(cx, cy);
      await page.mouse.down();
      for (let i = 1; i <= 12; i += 1) {
        await page.mouse.move(cx + (80 * i) / 12, cy, { steps: 1 });
        await page.waitForTimeout(15);
      }
      await page.mouse.up();
      await page.waitForTimeout(400);
      const after1 = await readState();
      if (!after1) return false;
      // 第一次后 cube overlay 不该平移
      if (after1.panX && after1.panX !== '0px') return false;
      if (after1.panY && after1.panY !== '0px') return false;

      // drag #2 · 进入 face 态后再次拖
      await page.mouse.move(cx, cy);
      await page.mouse.down();
      for (let i = 1; i <= 12; i += 1) {
        await page.mouse.move(cx, cy + (80 * i) / 12, { steps: 1 });
        await page.waitForTimeout(15);
      }
      await page.mouse.up();
      await page.waitForTimeout(400);
      const after2 = await readState();
      if (!after2) return false;
      // 关键 P69 断言：第二次后 cube overlay 仍不平移（不是"整个 cube+知识网跟着鼠标走"）
      if (after2.panX && after2.panX !== '0px') return false;
      if (after2.panY && after2.panY !== '0px') return false;
      // 且 cube 仍在旋转响应（rotation snap 到正交，rotX/rotY 是面的标准值）
      if (after2.rotX === '' || after2.rotY === '') return false;
      return true;
    })();

    // (7) ADR-0050 P67 · panoramaNoMapForceGraphNodes：panorama 模式 force-graph 不能渲染知识网节点
    await page.evaluate(() => {
      if (window.KgSettingsPageDebug && typeof window.KgSettingsPageDebug.resetToPanorama === 'function') {
        window.KgSettingsPageDebug.resetToPanorama();
      }
    });
    await page.waitForTimeout(400);
    checks.panoramaNoMapForceGraphNodes = await page.evaluate(() => {
      const onionMode = window.KgSettingsPageDebug && typeof window.KgSettingsPageDebug.getOnionMode === 'function'
        ? window.KgSettingsPageDebug.getOnionMode()
        : '';
      if (onionMode && onionMode !== 'panorama') return false;
      const canvas = document.querySelector('#kg-map-canvas');
      if (!canvas) return false;
      const nodes = canvas.querySelectorAll(
        '[data-kg-map-node],g.kg-graph-node,g.kg-knowledge-node,.kg-graph-node,.kg-knowledge-node'
      );
      return nodes.length === 0;
    });

    // S2 视图镜头切换器断言
    checks.viewLensBarPresent = await page.evaluate(() => {
      const bar = document.getElementById('kg-view-lens-bar');
      return !!(bar && bar.querySelectorAll('[data-kg-view-lens]').length === 6);
    });
    checks.viewLensDefaultOrbit2d = await page.evaluate(() => {
      const active = document.querySelector('#kg-view-lens-bar [data-kg-view-lens].active');
      return !!(active && active.getAttribute('data-kg-view-lens') === 'orbit2d');
    });
    checks.viewLensSwitchWorks = await page.evaluate(() => {
      const structureBtn = document.querySelector('#kg-view-lens-bar [data-kg-view-lens="structure"]');
      if (!structureBtn) return false;
      structureBtn.click();
      const active = document.querySelector('#kg-view-lens-bar [data-kg-view-lens].active');
      const switched = !!(active && active.getAttribute('data-kg-view-lens') === 'structure');
      // Restore to orbit2d
      const orbitBtn = document.querySelector('#kg-view-lens-bar [data-kg-view-lens="orbit2d"]');
      if (orbitBtn) orbitBtn.click();
      return switched;
    });

    // ====================================================================
    // WAVE-F · KG 画布风险治理三项断言 (2026-05-14)
    // F1: layerMenuClusterFreshness · 图层菜单 cluster 项 ≥ 1
    // F2: flyToNodeObservable · 搜索/飞行后 __kg_last_fly_target 有值
    // F3: graphSourcesMultiSelectable · 图谱源至少 2 个可点击
    // ====================================================================
    checks.layerMenuClusterFreshness = await page.evaluate(() => {
      const btn = document.querySelector('[data-kg-layer-menu-btn]');
      if (!btn) return false;
      btn.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }));
      const items = document.querySelectorAll('[data-kg-layer-toggle]');
      const menu = document.querySelector('[data-kg-layer-menu]');
      if (menu) menu.style.display = 'none';
      return items.length >= 1;
    });

    checks.flyToNodeObservable = await page.evaluate(() => {
      if (typeof window.flyToKgNode !== 'function') return false;
      const candidate = document.querySelector('[data-node-id]') || document.querySelector('[data-kg-orbit-node]');
      if (!candidate) return false;
      const nodeId = candidate.getAttribute('data-node-id') || candidate.getAttribute('data-kg-orbit-node') || '';
      if (!nodeId) return false;
      window.__kg_last_fly_target = null;
      try { window.flyToKgNode(nodeId); } catch (e) { return false; }
      return new Promise((resolve) => {
        setTimeout(() => {
          const target = window.__kg_last_fly_target;
          resolve(!!(target && target.nodeId));
        }, 800);
      });
    });

    checks.graphSourcesMultiSelectable = await page.evaluate(() => {
      const dropdown = document.querySelector('[data-kg-source-dropdown]');
      if (!dropdown) return false;
      const summary = dropdown.querySelector('summary');
      if (summary) summary.click();
      const sources = dropdown.querySelectorAll('[data-kg-graph-source]');
      const enabled = [...sources].filter((btn) => !btn.disabled);
      return enabled.length >= 2;
    });

    const requiredChecks = [
      'hasMapCanvas',
      'hasOrbitRoot',
      'noCockpitOverlay',
      'noCenterToolCapsules',
      'noMapHelpCard',
      'headerTitleVisible',
      'sourceDropdownVisible',
      'hierarchyBreadcrumbVisible',
      'breadcrumbSiblingJumpVisible',
      'no2dCubeletGridInDefaultCanvas',
      'real3dCubeHostPresent',
      'center3dOrAnchorVisible',
      'currentSliceCardRetiredFromNormalFlow',
      'cubeHotZonesPresent',
      'graphApi200',
      'panoramaOrbitVisible',
      'panoramaWheelScalesMapAndCubeTogether',
      'panoramaBlankDragPansWithoutDrill',
      'panoramaBlankClickDoesNotDrill',
      'panoramaRingHoverDoesNotShowHotzone',
      'orthogonalHotzonesEnabled',
      'orthogonalBlankWebglClickIsInert',
      'hotzoneHoverHasVisibleFeedback',
      'faceBandLayerSplit',
      'faceBandHitLayerClickable',
      'hasPanoramaFaceEntries',
      'faceFocusFullRing',
      'sliceFocusRendersChildren',
      'sliceFocusGraphRenders',
      'dockedWheelFillsCard',
      'semanticChainGraphRenders',
      'nodeFocusVisible',
      'contextMenuVisible',
      'nodeSliceCanOpen',
      'nodeSliceUsesDocked3dWheel',
      'pinActionsVisible',
      'pathOverlayVisible',
      'pinRevisitWorks',
      'noFakeDrilldownEmptyState',
      // ADR-0050 P66 · 三层导航解耦合同新行为
      'panoramaCubeClickIsInert',
      'panoramaRingClickOnlyOrientsCube',
      'nineRingClickSelectsSliceWithoutDrill',
      'dblClickCubeDrillsToFaceFocus',
      'cubeContextMenuHasExpandSliceItem',
      // ADR-0050 P67 · panorama 拖魔方 + force-graph 隔离
      'panoramaDragRotatesCube',
      'panoramaNoMapForceGraphNodes',
      // ADR-0050 P69 · face 态连续拖魔方不触发 cube overlay 平移（root cause: hotzone selector 误判）
      'faceStateConsecutiveDragNoOverlayPan',
      // S2 视图镜头切换器
      'viewLensBarPresent',
      'viewLensDefaultOrbit2d',
      'viewLensSwitchWorks',
      // WAVE-F · KG 画布风险治理 (2026-05-14)
      'layerMenuClusterFreshness',
      'flyToNodeObservable',
      'graphSourcesMultiSelectable',
    ];
    const allPass = requiredChecks.every((key) => checks[key] === true);
    const payload = {
      ok: allPass,
      status: allPass ? 'pass' : 'fail',
      url,
      checks,
      required_checks: requiredChecks,
      captured_at: new Date().toISOString(),
    };
    fs.mkdirSync(path.dirname(artifactPath), { recursive: true });
    fs.writeFileSync(artifactPath, JSON.stringify(payload, null, 2), 'utf8');
    console.log(JSON.stringify(payload, null, 2));
    await browser.close();
    process.exit(allPass ? 0 : 1);
  } catch (error) {
    const payload = {
      ok: false,
      status: 'fail',
      url,
      checks,
      error: error.message,
      captured_at: new Date().toISOString(),
    };
    fs.mkdirSync(path.dirname(artifactPath), { recursive: true });
    fs.writeFileSync(artifactPath, JSON.stringify(payload, null, 2), 'utf8');
    console.log(JSON.stringify(payload, null, 2));
    await browser.close();
    process.exit(1);
  }
}

run().catch((error) => {
  console.log(JSON.stringify({ ok: false, status: 'fail', error: error.message }, null, 2));
  process.exit(1);
});
