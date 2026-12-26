/**
 * 硅炁指南针瀑布图 — 实时渲染 CompassAnchor 时序流。
 *
 * SSE: /api/execution/compass-stream
 * DOM: #dws-compass-waterfall (settings_siqqis.html)
 *
 * 设计: 纯 CSS/SVG，零依赖。每链一行，锚点按时序左→右排列，
 *       颜色区分 ok/warn/fail，hover 弹出 detail tooltip。
 */
(function () {
  'use strict';

  var MAX_CHAINS = 8;
  var MAX_ANCHORS = 40;
  var RECONNECT_BASE_MS = 1000;
  var RECONNECT_MAX_MS = 30000;

  var _chains = {};       // chain_id → [anchor, ...]
  var _chainOrder = [];   // 最近活跃的 chain_id 在前
  var _es = null;
  var _reconnectTimer = null;
  var _reconnectDelay = RECONNECT_BASE_MS;
  var _container = null;
  var _statusDot = null;
  var _statusText = null;

  var apiBase = (window._apiOrigin ? window._apiOrigin() : '') + (window.API_BASE || '');
  var STREAM_URL = apiBase + '/api/execution/compass-stream';

  /* ── 状态色 ─────────────────────────────────────── */
  function statusColor(status) {
    switch ((status || '').toLowerCase()) {
      case 'ok':    return '#22c55e';
      case 'warn':  return '#f59e0b';
      case 'fail':  return '#ef4444';
      case 'skip':  return '#94a3b8';
      default:      return '#a78bfa';
    }
  }

  /* ── 时间格式 ────────────────────────────────────── */
  function fmtTime(ts) {
    if (!ts) return '';
    try {
      var d = new Date(ts);
      return d.toLocaleTimeString('zh-CN', { hour12: false }) + '.' +
             String(d.getMilliseconds()).padStart(3, '0');
    } catch (e) { return ''; }
  }

  function fmtElapsed(ms) {
    if (ms == null) return '';
    if (ms < 1) return '<1ms';
    if (ms < 1000) return Math.round(ms) + 'ms';
    return (ms / 1000).toFixed(2) + 's';
  }

  /* ── SSE 连接 ────────────────────────────────────── */
  function connect() {
    if (_es) { try { _es.close(); } catch (e) {} }
    _setStatus('connecting');

    try {
      _es = new EventSource(STREAM_URL);
    } catch (e) {
      _setStatus('error');
      _scheduleReconnect();
      return;
    }

    _es.onopen = function () {
      _reconnectDelay = RECONNECT_BASE_MS;
      _setStatus('connected');
    };

    _es.onmessage = function (ev) {
      try {
        var anchor = JSON.parse(ev.data);
        _pushAnchor(anchor);
        _render();
      } catch (e) { /* ignore parse error */ }
    };

    _es.onerror = function () {
      _setStatus('error');
      try { _es.close(); } catch (e) {}
      _scheduleReconnect();
    };
  }

  function _scheduleReconnect() {
    if (_reconnectTimer) return;
    _reconnectTimer = setTimeout(function () {
      _reconnectTimer = null;
      connect();
    }, _reconnectDelay);
    _reconnectDelay = Math.min(_reconnectDelay * 2, RECONNECT_MAX_MS);
  }

  function _setStatus(state) {
    if (!_statusDot || !_statusText) return;
    var map = {
      connecting: { color: '#f59e0b', text: '连接中' },
      connected:  { color: '#22c55e', text: '已连接' },
      error:      { color: '#ef4444', text: '重连中' },
      closed:     { color: '#94a3b8', text: '已断开' }
    };
    var s = map[state] || map.closed;
    _statusDot.style.background = s.color;
    _statusDot.style.boxShadow = '0 0 6px ' + s.color;
    _statusText.textContent = s.text;
  }

  /* ── 数据管理 ────────────────────────────────────── */
  function _pushAnchor(anchor) {
    var cid = anchor.chain_id || 'unknown';
    if (!_chains[cid]) {
      _chains[cid] = [];
      _chainOrder.unshift(cid);
      if (_chainOrder.length > MAX_CHAINS) {
        var old = _chainOrder.pop();
        delete _chains[old];
      }
    } else {
      // 移到最前
      var idx = _chainOrder.indexOf(cid);
      if (idx > 0) _chainOrder.splice(idx, 1);
      if (idx !== 0) _chainOrder.unshift(cid);
    }
    _chains[cid].push(anchor);
    if (_chains[cid].length > MAX_ANCHORS) _chains[cid].shift();
  }

  /* ── 渲染 ────────────────────────────────────────── */
  function _render() {
    if (!_container) return;
    var ids = _chainOrder.filter(function (id) { return _chains[id] && _chains[id].length; });
    if (!ids.length) {
      _container.innerHTML =
        '<div class="cwf-empty">' +
          '<div class="cwf-empty-icon">🧭</div>' +
          '<div>等待指南针锚点事件…</div>' +
        '</div>';
      return;
    }

    var html = '';
    ids.forEach(function (cid) {
      var anchors = _chains[cid];
      var latest = anchors[anchors.length - 1];
      var okCount = anchors.filter(function (a) { return (a.status || '').toLowerCase() === 'ok'; }).length;
      var failCount = anchors.filter(function (a) { return (a.status || '').toLowerCase() === 'fail'; }).length;

      html += '<div class="cwf-chain">';
      html += '<div class="cwf-chain-header">';
      html += '  <span class="cwf-chain-id" title="' + _esc(cid) + '">' + _esc(_shortId(cid)) + '</span>';
      html += '  <span class="cwf-chain-stats">';
      if (okCount) html += '<span class="cwf-stat--ok">' + okCount + ' ok</span>';
      if (failCount) html += '<span class="cwf-stat--fail">' + failCount + ' fail</span>';
      html += '  <span class="cwf-chain-count">' + anchors.length + ' anchors</span>';
      html += '  </span>';
      html += '</div>';
      html += '<div class="cwf-timeline">';

      anchors.forEach(function (a, i) {
        var prev = i > 0 ? anchors[i - 1] : null;
        var gap = '';
        if (prev && a.ts && prev.ts) {
          try {
            var ms = new Date(a.ts) - new Date(prev.ts);
            if (ms > 0) gap = fmtElapsed(ms);
          } catch (e) {}
        }
        var color = statusColor(a.status);
        var tip = (a.anchor_id || '?') + ' · ' + (a.status || '?') +
                  (a.elapsed_ms ? ' · ' + fmtElapsed(a.elapsed_ms) : '') +
                  (gap ? ' · Δ' + gap : '');
        if (a.detail && typeof a.detail === 'object' && Object.keys(a.detail).length) {
          tip += '\n' + JSON.stringify(a.detail, null, 1);
        }

        if (gap) {
          html += '<div class="cwf-gap" title="Δ ' + _esc(gap) + '">' +
                  '<span class="cwf-gap-line"></span>' +
                  '<span class="cwf-gap-label">' + _esc(gap) + '</span>' +
                  '<span class="cwf-gap-line"></span>' +
                  '</div>';
        }
        html += '<div class="cwf-anchor" style="--anchor-color:' + color + '" title="' + _esc(tip) + '">';
        html += '  <svg width="14" height="14" viewBox="0 0 14 14">' +
                '  <circle cx="7" cy="7" r="5" fill="' + color + '" opacity="0.85"/>' +
                '  <circle cx="7" cy="7" r="2.5" fill="#050508"/>' +
                '</svg>';
        html += '  <span class="cwf-anchor-label">' + _esc(a.anchor_id || '?') + '</span>';
        html += '</div>';
      });

      html += '</div>'; // /cwf-timeline
      html += '<div class="cwf-chain-footer">' +
              '<span class="cwf-ts">' + _esc(fmtTime(latest.ts)) + '</span>' +
              '</div>';
      html += '</div>'; // /cwf-chain
    });

    _container.innerHTML = html;
  }

  function _esc(s) {
    if (!s) return '';
    return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;')
                    .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  function _shortId(cid) {
    if (cid.length <= 12) return cid;
    return cid.slice(0, 4) + '…' + cid.slice(-4);
  }

  /* ── 初始化 ──────────────────────────────────────── */
  function init() {
    _container = document.getElementById('dws-compass-waterfall');
    _statusDot = document.getElementById('dws-compass-status-dot');
    _statusText = document.getElementById('dws-compass-status-text');
    if (!_container) return;

    _setStatus('connecting');
    _render(); // show empty state
    connect();
  }

  // 延迟加载 — 跟随 loadScript 时机
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init, { once: true });
  } else {
    // 页面已加载，延迟 500ms 避免阻塞首屏
    setTimeout(init, 500);
  }
})();
