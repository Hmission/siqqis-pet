// dazhi_float_ui.js - 浮球/拖拽/面板/模态框
// 从 _partial_dazhi_float.html 拆分

  var wrap = document.getElementById('dazhi-float-wrap');
  function applyOrbStyle(style) {
    if (!wrap) return;
    var prev = wrap.getAttribute('data-orb-style');
    var s = (style || 'E').toString().trim().toUpperCase();
    if (['A','B','C','D','E'].indexOf(s) >= 0) wrap.setAttribute('data-orb-style', s);
    else wrap.setAttribute('data-orb-style', 'E');
    if (prev === 'E' && s !== 'E' && window.DazhiOrbE && window.DazhiOrbE.dispose) window.DazhiOrbE.dispose();
    if (s === 'E') startOrbE();
  }
  /**
   * 先从后端加载已保存参数 → 写入 params → 再 init 渲染。
   * 这样首帧就用正确参数，不会"先大后跳小"。
   */
  function _fetchThenInit(canvas) {
    if (!window.DazhiOrbE) return;
    window.DazhiOrbE.fetchActiveParams(function() {
      window.DazhiOrbE.init(canvas);
      if (window.DazhiOrbE.connectDebugWS) {
        try { window.DazhiOrbE.connectDebugWS(); } catch(e) {}
      }
    });
  }
  function startOrbE() {
    var canvas = document.getElementById('dazhi-orb-e-canvas');
    if (!canvas) return;
    if (window.DazhiOrbE && window.DazhiOrbE.init) {
      _fetchThenInit(canvas);
      return;
    }
    if (window._dazhiOrbELoading) return;
    window._dazhiOrbELoading = true;
    function finishLoad() {
      window._dazhiOrbELoading = false;
      if (window.DazhiOrbE && window.DazhiOrbE.init) {
        _fetchThenInit(canvas);
      }
    }
    function loadOrbRuntime() {
      if (window.DazhiOrbE && window.DazhiOrbE.init) {
        finishLoad();
        return;
      }
      var s2 = document.createElement('script');
      s2.src = window.__DAZHI_ORB_E_SRC__ || '/static/js/dazhi_orb_e.js';
      s2.onload = finishLoad;
      s2.onerror = function() {
        window._dazhiOrbELoading = false;
        console.error('[dazhi_float_ui] 加载 DazhiOrbE 失败');
      };
      document.head.appendChild(s2);
    }
    if (window.THREE) {
      loadOrbRuntime();
      return;
    }
    // ADR-0191: 使用本地 /siqqis/static/js/vendor/three.module.js 路径，
    // 消除 CDN 外部依赖 (jsdelivr) 的 DNS/TLS/可用性风险。
    // 浏览器 ES Module 缓存按 URL 去重：settings_siqqis.html 的 importmap 将
    // 'three' 映射到此本地 URL → orrery 和 dazhi_float 共享同一 Three.js 实例。
    // 无 importmap 的页面仍通过此 URL 独立加载，无重复。
    import('/siqqis/static/js/vendor/three.module.js')
      .then(function(THREE) {
        window.THREE = THREE;
        loadOrbRuntime();
      })
      .catch(function(error) {
        window._dazhiOrbELoading = false;
        console.error('[dazhi_float_ui] 加载 Three.js 失败:', error);
      });
  }
  window.dazhiStartOrbE = startOrbE;
  /* E 款为默认——HTML 已设 data-orb-style="E"，立即开始加载 Three.js */
  if (wrap) {
    startOrbE();
    fetch(window._apiOrigin() + '/api/dazhi/config', { cache: 'no-store' }).then(function(r){ return r.json(); }).then(function(cfg){
      var s = (cfg.float_orb_style || 'E').toString().trim().toUpperCase();
      if (s !== 'E') applyOrbStyle(s); /* 仅当后端配置非 E 时才切换 */
    }).catch(function(){ /* 保持 E，无需操作 */ });
  }
  var STORAGE_KEY = 'dazhi_float_position';
  var NAV_GAP = 10;
  var FLOAT_FALLBACK_LEFT = 24;
  var FLOAT_FALLBACK_BOTTOM = 24;
  var SESSION_KEY = 'dazhi_session_id';
  var MESSAGES_KEY_SINGLE = 'dazhi_chat_messages_single';
  var MESSAGES_KEY_GROUP = 'dazhi_chat_messages_group';
  var INBOX_KEY = 'dazhi_inbox_messages';
  function getMessagesKey() {
    var activeTab = document.querySelector('.dazhi-chat-tab.active');
    var mode = activeTab ? activeTab.getAttribute('data-mode') : 'single';
    return mode === 'group' ? MESSAGES_KEY_GROUP : MESSAGES_KEY_SINGLE;
  }
  var sessionId;
  var toUserIds = [];
  var toUsernames = [];
  var suggestTimer = null;
  var suggestSelected = 0;
  try {
    sessionId = sessionStorage.getItem(SESSION_KEY);
    if (!sessionId) {
      sessionId = 'dazhi-' + (Math.random().toString(36).slice(2) + Date.now().toString(36));
      sessionStorage.setItem(SESSION_KEY, sessionId);
    }
  } catch (e) {
    sessionId = 'dazhi-' + Date.now();
  }
  if (!wrap) wrap = document.getElementById('dazhi-float-wrap');
  var btn = document.getElementById('dazhi-float-btn');
  var panel = document.getElementById('dazhi-panel');
  var closeBtn = document.getElementById('dazhi-panel-close');
  var messagesEl = document.getElementById('dazhi-messages');
  var inputEl = document.getElementById('dazhi-input');
  var sendBtn = document.getElementById('dazhi-send');
  var suggestEl = document.getElementById('dazhi-at-suggest');
  var toUsersEl = document.getElementById('dazhi-to-users');
  var floatBtn = document.getElementById('dazhi-float-btn');
  var contextCenterEl = document.getElementById('dazhi-context-center');
  var contextSummaryEl = document.getElementById('dazhi-context-summary');
  var contextChipsEl = document.getElementById('dazhi-context-chips');
  function getCurrentCenterInfo() {
    var path = ((window.location && window.location.pathname) || '').toLowerCase();
    if (path.indexOf('/lab/agent-console') === 0) {
      return { label: '智能体调试中心', summary: '这里优先看当前运行、请求摘要、厂商拒绝与可自动修复项。', primaryAgent: 'plumber' };
    }
    if (path.indexOf('/dispatch') === 0) {
      return { label: '调度中心', summary: '这里优先找塔台看队列、lane、资源和失败分流。', primaryAgent: 'dispatch' };
    }
    if (path.indexOf('/review') === 0) {
      return { label: '审校中心', summary: '这里优先找导演看建议、草稿和审校依据；异常再转管道工。', primaryAgent: 'director' };
    }
    if (path.indexOf('/lab/studio') === 0 || path.indexOf('/lab/workflow') === 0) {
      return { label: 'Workflow Studio', summary: '这里优先找管道工看画布、连线、修单和诊断摘要。', primaryAgent: 'plumber' };
    }
    if (path.indexOf('/creative-center') === 0 || path.indexOf('/creative') === 0) {
      return { label: '创编中心', summary: '这里继续保持接力投影，大致负责帮你判断是否要转调度或审校。', primaryAgent: 'dazhi' };
    }
    return { label: '总控入口', summary: '当前页可帮你判断该找谁、先看什么、下一步怎么接力。', primaryAgent: 'dazhi' };
  }
  function getStructuredPageContext() {
    if (window.AgentConsoleIssueHub && typeof window.AgentConsoleIssueHub.capturePageContext === 'function') {
      return window.AgentConsoleIssueHub.capturePageContext();
    }
    var center = getCurrentCenterInfo();
    return {
      route: (window.location && window.location.pathname) || '',
      page_type: center.label,
      selected_model: '',
      api_config_id: ''
    };
  }
  function getStructuredSessionContext() {
    if (window.AgentConsoleIssueHub && typeof window.AgentConsoleIssueHub.captureSessionContext === 'function') {
      return window.AgentConsoleIssueHub.captureSessionContext();
    }
    return {};
  }
  window.getDazhiStructuredContext = function() {
    return {
      page_context: getStructuredPageContext(),
      session_context: getStructuredSessionContext()
    };
  };
  function getScopeSummary() {
    var params = new URLSearchParams((window.location && window.location.search) || '');
    var taskId = params.get('task_id') || params.get('review_task_id') || '';
    var workflowId = params.get('workflow_id') || '';
    var projectNameEl = document.getElementById('project-name');
    var workflowNameEl = document.getElementById('current-workflow-name');
    var projectName = projectNameEl ? (projectNameEl.textContent || '').trim() : '';
    var workflowName = workflowNameEl ? (workflowNameEl.textContent || '').trim() : '';
    var bits = [];
    if (projectName && projectName !== '请选择项目') bits.push(projectName);
    if (workflowName && workflowName !== '未命名流程') bits.push(workflowName);
    if (taskId) bits.push('任务 ' + taskId);
    if (!taskId && workflowId) bits.push('工作流 ' + workflowId);
    return bits.join(' · ');
  }
  function setContextChipActive(agentId) {
    if (!contextChipsEl) return;
    contextChipsEl.querySelectorAll('.dazhi-context-chip').forEach(function(btn) {
      btn.classList.toggle('is-active', btn.getAttribute('data-agent') === agentId);
    });
  }
  function focusAgentFromContext(agentId) {
    var singleTab = document.querySelector('.dazhi-chat-tab[data-mode="single"]');
    var groupTab = document.querySelector('.dazhi-chat-tab[data-mode="group"]');
    var targetRow = document.getElementById('dazhi-target-row');
    var targetSelect = document.getElementById('dazhi-target-agent');
    if (agentId === 'dazhi') {
      if (singleTab) singleTab.click();
      setContextChipActive('dazhi');
      if (inputEl) inputEl.focus();
      return;
    }
    if (typeof window.showGroupTab === 'function') window.showGroupTab();
    if (groupTab) groupTab.click();
    if (targetRow) targetRow.style.display = 'flex';
    if (targetSelect) targetSelect.value = agentId;
    setContextChipActive(agentId);
    if (inputEl) inputEl.focus();
  }
  function refreshDazhiContext() {
    var center = getCurrentCenterInfo();
    var scope = getScopeSummary();
    if (contextCenterEl) contextCenterEl.textContent = center.label;
    if (contextSummaryEl) {
      contextSummaryEl.textContent = scope ? (center.summary + ' 当前范围：' + scope + '。') : center.summary;
    }
    setContextChipActive(center.primaryAgent);
  }
  if (contextChipsEl && !contextChipsEl._bound) {
    contextChipsEl._bound = true;
    contextChipsEl.addEventListener('click', function(e) {
      var chip = e.target && e.target.closest ? e.target.closest('.dazhi-context-chip') : null;
      if (!chip) return;
      focusAgentFromContext(chip.getAttribute('data-agent') || 'dazhi');
    });
  }
  refreshDazhiContext();
  function getOrbSize() {
      if (!wrap) return 52;
      var r = wrap.getBoundingClientRect();
      var w = (r.width != null && r.width > 0) ? r.width : (r.right - r.left);
      return (w > 100) ? 156 : 52;
    }

  /* E 款容器 156px，但大王可通过调试面板把球调得很小（camera_distance 调大），
     此时视觉球体远小于容器。pad 设为 70，允许容器大部分超出视口，
     只保留中心约 16px 在屏幕内，这样即使球很小也能贴到屏幕边缘 */
  function getDragPad() {
    return (wrap && wrap.getAttribute('data-orb-style') === 'E') ? 70 : 0;
  }
  var hasUserMovedFloat = false;
  var anchorRetryTimer = null;
  var navAnchorObserver = null;
  function clearAnchorWatchers() {
    if (anchorRetryTimer) {
      clearTimeout(anchorRetryTimer);
      anchorRetryTimer = null;
    }
    if (navAnchorObserver) {
      navAnchorObserver.disconnect();
      navAnchorObserver = null;
    }
  }
  function isNavItemVisible(el) {
    return !!(el && el.offsetParent !== null);
  }
  function applyFallbackPosition() {
    if (!wrap) return;
    wrap.style.bottom = FLOAT_FALLBACK_BOTTOM + 'px';
    wrap.style.left = FLOAT_FALLBACK_LEFT + 'px';
    wrap.style.top = 'auto';
    wrap.style.right = 'auto';
  }
  function applyAbsolutePosition(left, top) {
    if (!wrap) return;
    wrap.style.left = left + 'px';
    wrap.style.top = top + 'px';
    wrap.style.bottom = 'auto';
    wrap.style.right = 'auto';
  }
  function pickNavAnchorTarget() {
    if (isSettingsShellPage()) return null;
    /* 锚定仪表盘（导航栏最后一个可见项），浮球出现在导航栏末尾 */
    var target = document.getElementById('nav-dashboard');
    if (isNavItemVisible(target)) return target;
    var items = document.querySelectorAll('.nav-menu .nav-item');
    for (var i = items.length - 1; i >= 0; i -= 1) {
      if (isNavItemVisible(items[i])) return items[i];
    }
    return null;
  }
  function isSettingsShellPage() {
    try {
      return document.documentElement.classList.contains('settings-domain-shell')
        || (((window.location && window.location.pathname) || '').indexOf('/settings/') === 0);
    } catch (e) {
      return false;
    }
  }
  function computeNavAnchorPosition() {
    if (!wrap) return null;
    var target = pickNavAnchorTarget();
    if (!target) return null;
    var rect = target.getBoundingClientRect();
    if (!rect || (rect.width === 0 && rect.height === 0)) return null;
    var orb = getOrbSize();
    var isE = wrap.getAttribute('data-orb-style') === 'E';
    var visualPad = isE ? 8 : 0;
    var visualOrb = Math.max(24, orb - 2 * visualPad);
    var left = rect.right + NAV_GAP - visualPad;
    var top = rect.top + (rect.height - visualOrb) / 2 - visualPad;
    var pad = getDragPad();
    var maxL = Math.max(-pad, (window.innerWidth || 800) - orb + pad);
    var maxT = Math.max(-pad, (window.innerHeight || 600) - orb + pad);
    left = Math.max(-pad, Math.min(maxL, left));
    top = Math.max(-pad, Math.min(maxT, top));
    return { left: left, top: top };
  }
  function anchorToNavLab() {
    var pos = computeNavAnchorPosition();
    if (!pos) return false;
    applyAbsolutePosition(pos.left, pos.top);
    return true;
  }
  function scheduleAnchorRetry(attempt) {
    if (hasUserMovedFloat) return;
    if (anchorToNavLab()) {
      clearAnchorWatchers();
      return;
    }
    if (attempt >= 20) return;
    anchorRetryTimer = setTimeout(function() {
      scheduleAnchorRetry(attempt + 1);
    }, 120);
  }
  function watchNavAnchorReady() {
    if (hasUserMovedFloat || navAnchorObserver || typeof MutationObserver === 'undefined') return;
    var navMenu = document.querySelector('.nav-menu');
    if (!navMenu) return;
    navAnchorObserver = new MutationObserver(function() {
      if (hasUserMovedFloat) {
        clearAnchorWatchers();
        return;
      }
      if (anchorToNavLab()) clearAnchorWatchers();
    });
    navAnchorObserver.observe(navMenu, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ['class', 'style']
    });
  }
  function loadPosition() {
    if (!wrap || hasUserMovedFloat) return;
    clearAnchorWatchers();
    if (anchorToNavLab()) return;
    applyFallbackPosition();
    watchNavAnchorReady();
    scheduleAnchorRetry(0);
  }
  try {
    localStorage.removeItem(STORAGE_KEY);
  } catch (e) {}
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', loadPosition, { once: true });
  } else {
    loadPosition();
  }
  window.addEventListener('load', function() {
    if (!hasUserMovedFloat) loadPosition();
  });

  var drag = { active: false, startX: 0, startY: 0, startLeft: 0, startTop: 0 };
  function onDragStart(e) {
    e.preventDefault();
    var r = wrap.getBoundingClientRect();
    drag.active = true;
    drag.startX = e.clientX !== undefined ? e.clientX : e.touches[0].clientX;
    drag.startY = e.clientY !== undefined ? e.clientY : e.touches[0].clientY;
    drag.startLeft = r.left;
    drag.startTop = r.top;
    wrap.style.left = r.left + 'px';
    wrap.style.top = r.top + 'px';
    wrap.style.bottom = 'auto';
    wrap.style.right = 'auto';
  }
  function onDragMove(e) {
    if (!drag.active) return;
    e.preventDefault();
    var x = e.clientX !== undefined ? e.clientX : e.touches[0].clientX;
    var y = e.clientY !== undefined ? e.clientY : e.touches[0].clientY;
    if (Math.abs(x - drag.startX) > 5 || Math.abs(y - drag.startY) > 5) {
      clickMoved = true;
      hasUserMovedFloat = true;
      clearAnchorWatchers();
    }
    var left = drag.startLeft + (x - drag.startX);
    var top = drag.startTop + (y - drag.startY);
    var orb = getOrbSize();
    var pad = getDragPad();
    var maxL = window.innerWidth - orb + pad;
    var maxT = window.innerHeight - orb + pad;
    /* 悬浮球可拖到页面任意位置（含标签栏区域），z-index 保证始终最顶层 */
    left = Math.max(-pad, Math.min(maxL, left));
    top = Math.max(-pad, Math.min(maxT, top));
    wrap.style.left = left + 'px';
    wrap.style.top = top + 'px';
  }
  function onDragEnd(e) {
    if (!drag.active) return;
    drag.active = false;
    if (panel && panel.style.display === 'flex') updatePanelPlacement();
  }
  var clickMoved = false;
  btn.addEventListener('mousedown', function(e) {
    clickMoved = false;
    onDragStart(e);
  });
  btn.addEventListener('touchstart', function(e) {
    clickMoved = false;
    onDragStart(e);
  }, { passive: false });
  document.addEventListener('mousemove', onDragMove);
  document.addEventListener('touchmove', onDragMove, { passive: false });
  document.addEventListener('mouseup', onDragEnd);
  document.addEventListener('touchend', onDragEnd);
  var _debugUserFetchPromise = null;
  function fetchDebugGateUser() {
    if (_debugUserFetchPromise) return _debugUserFetchPromise;
    _debugUserFetchPromise = fetch(window._apiOrigin() + '/api/auth/me', { credentials: 'include', cache: 'no-store' })
      .then(function(res) {
        if (!res.ok) return null;
        return res.json();
      })
      .catch(function() {
        return null;
      });
    return _debugUserFetchPromise;
  }
  function isLocalDebugAccount(user) {
    if (!user || typeof user !== 'object') return false;
    return user.logout_allowed === false;
  }
  function showDebugGateDenied() {
    var msg = '仅本地账户可打开 UI 调试面板';
    if (typeof window.dazhiAlert === 'function') {
      window.dazhiAlert(msg);
    } else {
      alert(msg);
    }
  }
  btn.addEventListener('click', async function(e) {
    if (clickMoved) { e.preventDefault(); e.stopPropagation(); return; }
    /* Shift+点击：打开 UI 实时调试面板（新窗口） */
    if (e.shiftKey) {
      e.preventDefault(); e.stopPropagation();
      var me = window.currentUser;
      if (!me) {
        me = await fetchDebugGateUser();
      }
      if (!isLocalDebugAccount(me)) {
        showDebugGateDenied();
        return;
      }
      window.open('/debug/ui-panel', '_dazhi_debug', 'width=900,height=700');
      return;
    }
    if (panel.style.display === 'flex') hidePanel(); else showPanel();
  });

  var ORB_GAP = 8;
  var PANEL_DEFAULT_W = 360;
  var PANEL_DEFAULT_H = 760; /* 从 380 增加到 760（加高一倍） */
  var MIN_PANEL_W = 260;
  var MIN_PANEL_H = 440; /* 从 220 增加到 440（加高一倍） */

  function getPlacement() {
    /* 弹窗始终跟随悬浮球，根据四周可用空间选最佳方位 */
    var r = wrap.getBoundingClientRect();
    var orb = Math.round(getOrbSize());
    var rightSpace = (window.innerWidth || 800) - (r.left + orb);
    var leftSpace = r.left;
    var bottomSpace = (window.innerHeight || 600) - (r.top + orb);
    var topSpace = r.top;
    if (rightSpace >= 320) return 'right';
    if (leftSpace >= 320) return 'left';
    if (bottomSpace >= 280) return 'bottom';
    if (topSpace >= 280) return 'top';
    return rightSpace >= leftSpace ? 'right' : 'left';
  }

  function updatePanelPlacement() {
    if (!panel || panel.style.display === 'none') return;
    var r = wrap.getBoundingClientRect();
    var vw = window.innerWidth || 800;
    var vh = window.innerHeight || 600;
    var navH = 68; /* 导航栏安全区 */
    var edgePad = 8; /* 与视口边缘最小间距 */
    var orb = Math.round(getOrbSize());

    /* E 款视觉修正：canvas 156px，但 3D 球体（含辉光）视觉直径约 140px，
       四周约 8px 空白。弹窗定位时扣除这个空白，让弹窗贴着视觉球体边缘 */
    var isE = wrap.getAttribute('data-orb-style') === 'E';
    var visualPad = isE ? 8 : 0;  /* 每侧视觉空白像素 */
    var visualOrb = orb - 2 * visualPad; /* 视觉球体直径 */

    var bottomSpace = vh - (r.top + orb);
    var topSpace = r.top;
    var placement = getPlacement();
    panel.setAttribute('data-placement', placement);

    /* 计算面板尺寸 */
    var w = panel.offsetWidth || PANEL_DEFAULT_W;
    var h = panel.offsetHeight || PANEL_DEFAULT_H;
    w = Math.max(MIN_PANEL_W, Math.min(vw * 0.9, w));
    var maxH = Math.max(MIN_PANEL_H, vh * 0.7);
    h = Math.max(MIN_PANEL_H, Math.min(maxH, h));

    /* 先算面板在视口中的理想绝对坐标（left/top），再转为相对于 wrap 的偏移 */
    var absLeft, absTop;

    if (placement === 'right') {
      absLeft = r.left + orb - visualPad + ORB_GAP;
      absTop = r.top + visualPad;
      if (absTop + h > vh - edgePad) absTop = vh - edgePad - h;
    } else if (placement === 'left') {
      absLeft = r.left + visualPad - w - ORB_GAP;
      absTop = r.top + visualPad;
      if (absTop + h > vh - edgePad) absTop = vh - edgePad - h;
    } else if (placement === 'bottom') {
      absLeft = r.left + (orb - w) / 2;
      absTop = r.top + orb - visualPad + ORB_GAP;
      var hBelow = Math.min(h, Math.max(200, bottomSpace - ORB_GAP));
      h = hBelow;
    } else { /* top */
      absLeft = r.left + (orb - w) / 2;
      absTop = r.top + visualPad - h - ORB_GAP;
      var hAbove = Math.min(h, Math.max(200, topSpace - ORB_GAP));
      h = hAbove;
      absTop = r.top + visualPad - h - ORB_GAP;
    }

    /* 视口边界裁剪：确保面板不超出屏幕 */
    if (absLeft < edgePad) absLeft = edgePad;
    if (absLeft + w > vw - edgePad) absLeft = vw - edgePad - w;
    if (absTop < navH) absTop = navH;
    if (absTop + h > vh - edgePad) absTop = vh - edgePad - h;

    /* 转为相对于 wrap 的偏移 */
    var relLeft = absLeft - r.left;
    var relTop = absTop - r.top;

    panel.style.width = w + 'px';
    panel.style.height = h + 'px';
    panel.style.left = relLeft + 'px';
    panel.style.top = relTop + 'px';
    panel.style.right = 'auto';
    panel.style.bottom = 'auto';
  }

  function showPanel(){
    panel.style.display = 'flex';
    requestAnimationFrame(function() {
      requestAnimationFrame(function() {
        updatePanelPlacement();
      });
    });
    fetchInboxAndMerge();
    fetchAlertsAndShowBanner();
    refreshDazhiContext();
    // 检查是否有已存在的群聊房间（打开面板时检查）
    // 延迟一点执行，确保checkAndRestoreGroupChat函数已定义
    setTimeout(function() {
      if (typeof checkAndRestoreGroupChat === 'function') {
        checkAndRestoreGroupChat();
      }
    }, 200);
  }
  function hidePanel(){ panel.style.display = 'none'; }

  window.addEventListener('resize', function() {
    if (!hasUserMovedFloat) {
      if (!anchorToNavLab()) applyFallbackPosition();
    }
    if (panel && panel.style.display === 'flex') updatePanelPlacement();
  });

  var lastUnreadAlertIds = [];
  var latestConsoleAssistPayload = null;
  function ensureAssistBannerActions() {
    var banner = document.getElementById('dazhi-alerts-banner');
    if (!banner) return null;
    var actions = document.getElementById('dazhi-alerts-actions');
    if (!actions) {
      actions = document.createElement('div');
      actions.id = 'dazhi-alerts-actions';
      actions.style.display = 'flex';
      actions.style.gap = '8px';
      actions.style.flexWrap = 'wrap';
      actions.style.marginLeft = '8px';
      banner.appendChild(actions);
    }
    return actions;
  }
  function clearAssistBannerActions() {
    var actions = document.getElementById('dazhi-alerts-actions');
    if (actions) actions.innerHTML = '';
  }
  function openPanelAndFocusIssue() {
    showPanel();
    if (latestConsoleAssistPayload && latestConsoleAssistPayload.assistant_reply && typeof addMsg === 'function') {
      addMsg('assistant', latestConsoleAssistPayload.assistant_reply, {
        from_agent: 'dazhi',
        capability_notice: latestConsoleAssistPayload.capability_notice || null
      });
    }
  }
  function runConsoleAssistRemedy() {
    if (!latestConsoleAssistPayload || !latestConsoleAssistPayload.issue_signal) return;
    var ctx = window.getDazhiStructuredContext ? window.getDazhiStructuredContext() : { page_context: {}, session_context: {} };
    var confirmTask = window.dazhiConfirm ? window.dazhiConfirm('大致准备在后台修复参考媒体并自动重试当前智能体调试中心，是否继续？') : Promise.resolve(confirm('大致准备在后台修复参考媒体并自动重试当前智能体调试中心，是否继续？'));
    confirmTask.then(function(confirmed) {
      if (!confirmed) return;
      fetch(window._apiOrigin() + '/api/dazhi/assist/console-remedy', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          issue_signal: latestConsoleAssistPayload.issue_signal,
          page_context: ctx.page_context,
          session_context: ctx.session_context
        })
      }).then(function(r) { return r.json(); }).then(function(data) {
        latestConsoleAssistPayload = data || null;
        if (window.AgentConsoleIssueHub && typeof window.AgentConsoleIssueHub.setLatestAssist === 'function') {
          window.AgentConsoleIssueHub.setLatestAssist(data || null);
        }
        if (typeof addMsg === 'function' && data && data.assistant_reply) {
          addMsg('assistant', data.assistant_reply, { from_agent: 'dazhi', capability_notice: data.capability_notice || null });
        }
        if (data && data.ok && data.patched_inputs && window.AgentConsoleIssueHub && typeof window.AgentConsoleIssueHub.retryWithPatch === 'function') {
          notifyInfo('大致已完成媒体修复，正在自动重试当前运行');
          window.AgentConsoleIssueHub.retryWithPatch(data.patched_inputs || {});
        } else if (data && !data.ok) {
          notifyWarning((data && data.assistant_reply) || '媒体修复未通过');
        }
      }).catch(function(err) {
        notifyWarning('媒体修复失败：' + ((err && err.message) || err));
      });
    });
  }
  function showConsoleAssistBanner(payload) {
    var banner = document.getElementById('dazhi-alerts-banner');
    var bannerText = banner ? banner.querySelector('.dazhi-alerts-text') : null;
    var markReadBtn = document.getElementById('dazhi-alerts-mark-read');
    var actions = ensureAssistBannerActions();
    if (!banner || !bannerText || !payload) return;
    latestConsoleAssistPayload = payload;
    banner.dataset.mode = 'console-assist';
    bannerText.textContent = (payload.issue_signal && payload.issue_signal.summary) || (payload.assistant_reply || '当前智能体调试中心有新的运行问题');
    if (markReadBtn) markReadBtn.style.display = 'none';
    clearAssistBannerActions();
    if (actions) {
      var openBtn = document.createElement('button');
      openBtn.type = 'button';
      openBtn.className = 'dazhi-alerts-mark-read';
      openBtn.textContent = '查看建议';
      openBtn.addEventListener('click', function() { openPanelAndFocusIssue(); });
      actions.appendChild(openBtn);
      if (payload.remedy && payload.remedy.available) {
        var remedyBtn = document.createElement('button');
        remedyBtn.type = 'button';
        remedyBtn.className = 'dazhi-alerts-mark-read';
        remedyBtn.textContent = '一键修复';
        remedyBtn.addEventListener('click', function() { runConsoleAssistRemedy(); });
        actions.appendChild(remedyBtn);
      }
    }
    banner.style.display = 'flex';
  }
  function handleConsoleIssueForDazhi(issuePayload) {
    if (!issuePayload || !issuePayload.error_message) return;
    if (window._dazhiLatestConsoleIssueKey === issuePayload.error_message + '|' + (issuePayload.task_id || '')) return;
    window._dazhiLatestConsoleIssueKey = issuePayload.error_message + '|' + (issuePayload.task_id || '');
    var ctx = window.getDazhiStructuredContext ? window.getDazhiStructuredContext() : { page_context: {}, session_context: {} };
    fetch(window._apiOrigin() + '/api/dazhi/assist/console-issue', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        issue_signal: issuePayload,
        page_context: ctx.page_context,
        session_context: ctx.session_context
      })
    }).then(function(r) { return r.json(); }).then(function(data) {
      latestConsoleAssistPayload = data || null;
      if (window.AgentConsoleIssueHub && typeof window.AgentConsoleIssueHub.setLatestAssist === 'function') {
        window.AgentConsoleIssueHub.setLatestAssist(data || null);
      }
      showConsoleAssistBanner(data);
      if (panel.style.display !== 'flex' && data && data.remedy && data.remedy.available && typeof window.dazhiAlert === 'function') {
        window.dazhiAlert('大致发现当前智能体调试中心有一个可自动修复的问题，打开浮球可一键处理。');
      }
    }).catch(function(err) {
      console.warn('[dazhi_float_ui] console issue assist failed', err);
    });
  }
  function fetchAlertsAndShowBanner() {
    var banner = document.getElementById('dazhi-alerts-banner');
    var markReadBtn = document.getElementById('dazhi-alerts-mark-read');
    var bannerText = banner ? banner.querySelector('.dazhi-alerts-text') : null;
    if (!banner) return;
    if (banner.dataset.mode === 'console-assist' && latestConsoleAssistPayload) {
      showConsoleAssistBanner(latestConsoleAssistPayload);
      return;
    }
    fetch(window._apiOrigin() + '/api/dazhi/alerts?unread_only=true').then(function(r) { return r.json(); }).then(function(data) {
      var alerts = (data && data.alerts) ? data.alerts : [];
      lastUnreadAlertIds = (alerts || []).map(function(a) { return a.alert_id; });
      if (lastUnreadAlertIds.length > 0) {
        if (bannerText) {
          bannerText.textContent = '系统检测到 ' + lastUnreadAlertIds.length + ' 条未读告警，详情可问管道工。';
        }
        banner.dataset.mode = 'alerts';
        clearAssistBannerActions();
        if (markReadBtn) markReadBtn.style.display = 'inline-flex';
        banner.style.display = 'flex';
      } else {
        banner.style.display = 'none';
      }
    }).catch(function() { banner.style.display = 'none'; });
    if (markReadBtn && !markReadBtn._bound) {
      markReadBtn._bound = true;
      markReadBtn.addEventListener('click', function() {
        if (lastUnreadAlertIds.length === 0) return;
        var ids = lastUnreadAlertIds.slice();
        banner.style.display = 'none';
        banner.dataset.mode = '';
        lastUnreadAlertIds = [];
        markReadBtn.disabled = true;
        Promise.all(ids.map(function(id) {
          return fetch(window._apiOrigin() + '/api/dazhi/alerts/' + encodeURIComponent(id) + '/read', { method: 'PUT' }).catch(function() {
            return null;
          });
        })).finally(function() {
          markReadBtn.disabled = false;
          fetchAlertsAndShowBanner();
        });
      });
    }
  }
  if (window.AgentConsoleIssueHub && !window.AgentConsoleIssueHub._dazhiSubscribed) {
    window.AgentConsoleIssueHub._dazhiSubscribed = true;
    window.AgentConsoleIssueHub.subscribe(function(eventName, payload) {
      if (eventName === 'issue') handleConsoleIssueForDazhi(payload);
    });
  }
  closeBtn.addEventListener('click', hidePanel);

  (function initResize() {
    var grip = document.getElementById('dazhi-panel-resize');
    if (!grip || !panel) return;
    var res = { active: false, startX: 0, startY: 0, startW: 0, startH: 0, startTop: 0, startBottom: '' };
    function onResizeStart(e) {
      e.preventDefault();
      res.active = true;
      res.startX = e.clientX !== undefined ? e.clientX : e.touches[0].clientX;
      res.startY = e.clientY !== undefined ? e.clientY : e.touches[0].clientY;
      res.startW = panel.offsetWidth;
      res.startH = panel.offsetHeight;
      res.startTop = parseFloat(panel.style.top) || 0;
      res.startBottom = panel.style.bottom || '';
    }
    function onResizeMove(e) {
      if (!res.active) return;
      e.preventDefault();
      var x = e.clientX !== undefined ? e.clientX : e.touches[0].clientX;
      var y = e.clientY !== undefined ? e.clientY : e.touches[0].clientY;
      var dx = x - res.startX;
      var dy = y - res.startY;
      var newW = Math.max(MIN_PANEL_W, Math.min(window.innerWidth * 0.9, res.startW + dx));
      var newH = Math.max(MIN_PANEL_H, Math.min(window.innerHeight * 0.7, res.startH - dy));
      panel.style.width = newW + 'px';
      panel.style.height = newH + 'px';
      var placement = panel.getAttribute('data-placement') || 'right';
      if (placement === 'top') {
        panel.style.top = 'auto';
        panel.style.bottom = res.startBottom || (getOrbSize() + ORB_GAP) + 'px';
      } else {
        var newTop = res.startTop + (res.startH - newH);
        panel.style.top = newTop + 'px';
        panel.style.bottom = 'auto';
      }
    }
    function onResizeEnd() { res.active = false; updatePanelPlacement(); }
    grip.addEventListener('mousedown', onResizeStart);
    grip.addEventListener('touchstart', onResizeStart, { passive: false });
    document.addEventListener('mousemove', onResizeMove);
    document.addEventListener('touchmove', onResizeMove, { passive: false });
    document.addEventListener('mouseup', onResizeEnd);
    document.addEventListener('touchend', onResizeEnd);
  })();
  var clearBtn = document.getElementById('dazhi-panel-clear');
  if (clearBtn) {
    clearBtn.addEventListener('click', function() {
      messagesEl.innerHTML = '';
      try { sessionStorage.removeItem(getMessagesKey()); } catch (e) {}
    });
  }

  // 自定义模态框函数
  function showDazhiModal(message, type) {
    var overlay = document.getElementById('dazhi-modal-overlay');
    var messageEl = document.getElementById('dazhi-modal-message');
    var buttonsEl = document.getElementById('dazhi-modal-buttons');
    
    if (!overlay || !messageEl || !buttonsEl) {
      // 降级到原生弹窗
      if (type === 'alert') {
        alert(message);
        return Promise.resolve(true);
      } else {
        return Promise.resolve(confirm(message));
      }
    }
    
    messageEl.textContent = message;
    buttonsEl.innerHTML = '';
    
    return new Promise(function(resolve) {
      if (type === 'alert') {
        // alert类型：只有一个确定按钮
        var okBtn = document.createElement('button');
        okBtn.className = 'dazhi-modal-btn dazhi-modal-btn-primary';
        okBtn.textContent = '确定';
        okBtn.onclick = function() {
          overlay.style.display = 'none';
          resolve(true);
        };
        buttonsEl.appendChild(okBtn);
      } else if (type === 'confirm') {
        // confirm类型：有确定和取消按钮
        var cancelBtn = document.createElement('button');
        cancelBtn.className = 'dazhi-modal-btn dazhi-modal-btn-secondary';
        cancelBtn.textContent = '取消';
        cancelBtn.onclick = function() {
          overlay.style.display = 'none';
          resolve(false);
        };
        buttonsEl.appendChild(cancelBtn);
        
        var okBtn = document.createElement('button');
        okBtn.className = 'dazhi-modal-btn dazhi-modal-btn-primary';
        okBtn.textContent = '确定';
        okBtn.onclick = function() {
          overlay.style.display = 'none';
          resolve(true);
        };
        buttonsEl.appendChild(okBtn);
      }
      
      // 点击遮罩层关闭（仅alert类型）
      if (type === 'alert') {
        overlay.onclick = function(e) {
          if (e.target === overlay) {
            overlay.style.display = 'none';
            resolve(true);
          }
        };
      } else {
        overlay.onclick = null;
      }
      
      overlay.style.display = 'flex';
    });
  }
  
  // 替换原生alert和confirm
  window.dazhiAlert = function(message) {
    return showDazhiModal(message, 'alert');
  };
  
  window.dazhiConfirm = function(message) {
    return showDazhiModal(message, 'confirm');
  };

