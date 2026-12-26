/**
 * 硅炁统一轮询器 — 收敛 19 个独立 setInterval 为单个批量请求。
 *
 * 使用: SiqqisPoller.init({ interval: 30000 })
 *       SiqqisPoller.on('situation', callback)
 *       SiqqisPoller.on('execution_stability', callback)
 *
 * 设计文档: docs/platform/SIQQIS_POLLER_DESIGN.md
 */
(function () {
  'use strict';

  var _interval = 30000;       // 默认 30s 轮询
  var _timer = null;
  var _running = false;
  var _listeners = {};         // key → [callback, ...]
  var _lastData = {};          // 上次数据，降级时复用
  var _callbacks = {};         // key → single callback (legacy mode)

  var apiBase = (window._apiOrigin ? window._apiOrigin() : '') + (window.API_BASE || '');
  var BATCH_URL = apiBase + '/api/siqqis/batch';

  function _emit(key, data) {
    if (_listeners[key]) {
      _listeners[key].forEach(function (cb) {
        try { cb(data); } catch (e) { /* ignore */ }
      });
    }
    if (_callbacks[key]) {
      try { _callbacks[key](data); } catch (e) { /* ignore */ }
    }
  }

  function _fetchBatch() {
    if (_running) return;
    _running = true;
    fetch(BATCH_URL)
      .then(function (r) { return r.ok ? r.json() : Promise.reject(new Error('batch unavailable')); })
      .then(function (payload) {
        _lastData = payload || {};
        // 分发每个 key
        for (var k in _lastData) {
          if (k === 'generated_at' || k === '_errors' || k === '_cache_errors') continue;
          _emit(k, _lastData[k]);
        }
        // 兼容旧代码: 分发完整 batch payload
        _emit('_batch', _lastData);
      })
      .catch(function () {
        // 降级: 使用上次数据
        if (_lastData && Object.keys(_lastData).length > 0) {
          for (var k in _lastData) {
            if (k === 'generated_at' || k === '_errors' || k === '_cache_errors') continue;
            _emit(k, _lastData[k]);
          }
          _emit('_batch', _lastData);
        }
      })
      .finally(function () { _running = false; });
  }

  window.SiqqisPoller = {
    /** 启动轮询器 */
    init: function (opts) {
      opts = opts || {};
      if (opts.interval) _interval = opts.interval;
      this.stop();
      _fetchBatch(); // 首次立即请求
      _timer = setInterval(_fetchBatch, _interval);
    },

    /** 停止轮询 */
    stop: function () {
      if (_timer) { clearInterval(_timer); _timer = null; }
    },

    /** 订阅某个 key 的数据更新 */
    on: function (key, callback) {
      if (!_listeners[key]) _listeners[key] = [];
      _listeners[key].push(callback);
    },

    /** 取消订阅 */
    off: function (key, callback) {
      if (!_listeners[key]) return;
      _listeners[key] = _listeners[key].filter(function (cb) { return cb !== callback; });
    },

    /** 注册单个回调（旧版兼容） */
    register: function (key, callback) {
      _callbacks[key] = callback;
    },

    /** 取消注册 */
    unregister: function (key) {
      delete _callbacks[key];
    },

    /** 强制立即刷新 */
    refresh: function () { _fetchBatch(); },

    /** 获取上次数据 */
    lastData: function () { return _lastData; },

    /** 获取上次某个 key 的数据 */
    get: function (key) { return _lastData ? _lastData[key] : undefined; }
  };
})();
