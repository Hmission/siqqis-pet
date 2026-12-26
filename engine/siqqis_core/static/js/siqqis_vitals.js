/**
 * siqqis_vitals.js · 硅炁体征监护仪（ECG/EEG/B超）
 *
 * 设计文档：docs/platform/SIQQIS_VITALS_MONITOR.md
 * 后端契约：GET /api/siqqis/vitals（见 api/settings_siqqis_vitals.py）
 *
 * 架构：
 * - 后端只给节律参数（bpm / bands / hotspots）· 不给波形样本
 * - 前端基于参数用 requestAnimationFrame 实时画连续波形（监护仪模式）
 * - 参数 30 秒轮询一次；动画 60fps 连续
 *
 * 修改前置条件：
 * - 与 /api/siqqis/vitals 返回的 contract_version 保持兼容
 * - 锚点 DOM id 稳定（tests/dashboard/test_siqqis_vitals_panel_contract.py 会检查）
 */

(function () {
    'use strict';

    var CONFIG = {
        api: '/api/siqqis/vitals',
        pollIntervalMs: 30000,
        animFps: 60,
        ecgCanvasId: 'vitals-ecg-canvas',
        eegCanvasId: 'vitals-eeg-canvas',
        usCanvasId: 'vitals-us-canvas',
    };

    // 当前体征状态（从后端拉取，前端动画消费）
    var state = {
        ecg: { bpm: 60, rhythm: 'normal', pulse_strength: 0.6, data_source: 'synthetic' },
        eeg: { bands: { delta: 0.1, theta: 0.15, alpha: 0.4, beta: 0.35 }, dominant: 'alpha', mode: 'responsive', data_source: 'synthetic' },
        ultrasound: { hotspots: [], alerts_count: 0, inflammation_level: 0, scan_phase: 0, data_source: 'synthetic' },
        freshness: { freshness_tier: 'unknown', max_source_age_sec: null },
        generated_at: null,
        lastFetchOk: false,
    };

    // ─── 通信 ────────────────────────────────────────
    function apiBase() {
        if (window.API_BASE_URL) return String(window.API_BASE_URL).replace(/\/$/, '');
        return '';
    }

    function fetchVitals() {
        fetch(apiBase() + CONFIG.api)
            .then(function (r) { return r.ok ? r.json() : null; })
            .then(function (data) {
                if (!data || typeof data !== 'object') return;
                if (data.ecg) state.ecg = Object.assign({}, state.ecg, data.ecg);
                if (data.eeg) {
                    state.eeg = Object.assign({}, state.eeg, data.eeg);
                    if (data.eeg.bands) state.eeg.bands = Object.assign({}, state.eeg.bands, data.eeg.bands);
                }
                if (data.ultrasound) state.ultrasound = Object.assign({}, state.ultrasound, data.ultrasound);
                if (data.freshness) state.freshness = Object.assign({}, state.freshness, data.freshness);
                state.generated_at = data.generated_at || null;
                state.lastFetchOk = true;
                updateLabels();
            })
            .catch(function () { state.lastFetchOk = false; updateLabels(); });
    }

    function updateLabels() {
        setText('vitals-ecg-bpm', Math.round(state.ecg.bpm || 0) + ' 次/分');
        setText('vitals-ecg-rhythm', rhythmLabel(state.ecg.rhythm));
        setText('vitals-ecg-source', sourceTag(state.ecg.data_source, state.ecg.freshness_tier));

        setText('vitals-eeg-mode', eegModeLabel(state.eeg.mode));
        setText('vitals-eeg-dominant', bandLabel(state.eeg.dominant));
        setText('vitals-eeg-source', sourceTag(state.eeg.data_source, state.eeg.freshness_tier));

        setText('vitals-us-count', String(state.ultrasound.alerts_count || 0));
        setText('vitals-us-level', Math.round((state.ultrasound.inflammation_level || 0) * 100) + '%');
        setText('vitals-us-source', sourceTag(state.ultrasound.data_source, state.ultrasound.freshness_tier));

        var hotspotsEl = document.getElementById('vitals-us-hotspots');
        if (hotspotsEl) {
            var hs = state.ultrasound.hotspots || [];
            if (hs.length === 0) {
                hotspotsEl.innerHTML = '<span class="dws-obs-pill vitals-pill--dim">未检出热点</span>';
            } else {
                hotspotsEl.innerHTML = hs.slice(0, 3).map(function (h) {
                    var sev = Math.round((h.severity || 0) * 100);
                    var color = sev >= 70 ? '#ef4444' : sev >= 40 ? '#f59e0b' : '#4ade80';
                    return '<span class="dws-obs-pill" style="border-color:' + color + ';color:' + color + '">' +
                        escapeHtml(h.module || '?') + ' · ' + sev + '%</span>';
                }).join('');
            }
        }
    }

    // 跟随右上第一张卡（本体感觉脉搏 · 与北极星 2026-04-20 互换位置）高度定位 · 贴在它正下方 12px 处
    // 兜底：若 #dws-proprioceptive-card 不存在则回退到 #dws-north-card（老页面兼容）
    function positionBelowNorthCard() {
        var root = document.getElementById('dws-vitals-monitor');
        var anchor = document.getElementById('dws-proprioceptive-card')
                  || document.getElementById('dws-north-card');
        if (!root || !anchor) return;
        var rect = anchor.getBoundingClientRect();
        var parent = root.offsetParent || document.body;
        var parentRect = parent.getBoundingClientRect();
        // 2026-04-22 · 卡间节律统一 10px（左栈 flex gap / 右栈 JS hardcode 均 10px）
        var top = (rect.bottom - parentRect.top) + 10;
        root.style.top = top + 'px';
    }

    function setText(id, txt) {
        var el = document.getElementById(id);
        if (el) el.textContent = txt;
    }

    function escapeHtml(s) {
        return String(s).replace(/[&<>"']/g, function (c) {
            return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
        });
    }

    function sourceTag(src, freshness) {
        if (!state.lastFetchOk) return '⚠ 离线';
        if (!src) return '—';
        if (freshness === 'very_dead' || freshness === 'dead') return '◌ 来源过期';
        if (freshness === 'stale') return '◌ 来源偏旧';
        var map = {
            degraded: '⚠ 降级',
            live: '● 实时',
            mixed: '● 混合',
            derived: '◐ 推导',
            guardian_live: '● 守护心跳',
            md_live: '● 心智快照',
            synthetic: '○ 演示',
            error: '✕ 异常',
        };
        return map[src] || '○ ' + String(src);
    }

    function rhythmLabel(rhythm) {
        return {
            normal: '节律正常',
            tachycardia: '节律偏快',
            brady: '节律偏慢',
            arrhythmia: '节律不齐',
            unknown: '节律未知',
        }[rhythm] || '节律未知';
    }

    function eegModeLabel(mode) {
        return {
            idle: '空闲态',
            meditation: '潜意识态',
            responsive: '响应态',
            reasoning: '推理态',
            unknown: '未知态',
        }[mode] || '未知态';
    }

    function bandLabel(band) {
        return {
            delta: 'δ 空闲',
            theta: 'θ 潜意识',
            alpha: 'α 响应',
            beta: 'β 推理',
        }[band] || '—';
    }

    // ─── ECG · 心电图波形 ─────────────────────────────
    // 用参数化 PQRST 合成波形，循环滚动
    function renderECG(canvas, t) {
        var ctx = canvas.getContext('2d');
        var W = canvas.width, H = canvas.height;
        ctx.clearRect(0, 0, W, H);

        // 背景网格
        ctx.strokeStyle = 'rgba(96, 165, 250, 0.07)';
        ctx.lineWidth = 1;
        for (var gx = 0; gx < W; gx += 20) { ctx.beginPath(); ctx.moveTo(gx, 0); ctx.lineTo(gx, H); ctx.stroke(); }
        for (var gy = 0; gy < H; gy += 20) { ctx.beginPath(); ctx.moveTo(0, gy); ctx.lineTo(W, gy); ctx.stroke(); }

        var bpm = Math.max(30, Math.min(180, state.ecg.bpm || 60));
        var periodMs = 60000 / bpm;
        var rhythm = state.ecg.rhythm || 'normal';
        var strength = Math.max(0.2, Math.min(1.0, state.ecg.pulse_strength || 0.6));

        // 颜色按节律选择
        var waveColor = '#4ade80';
        if (rhythm === 'tachycardia') waveColor = '#f59e0b';
        else if (rhythm === 'arrhythmia') waveColor = '#ef4444';
        else if (rhythm === 'brady') waveColor = '#60a5fa';

        ctx.strokeStyle = waveColor;
        ctx.lineWidth = 1.8;
        ctx.shadowColor = waveColor;
        ctx.shadowBlur = 6;
        ctx.beginPath();

        var baseline = H * 0.55;
        var amp = H * 0.32 * strength;
        var pxPerMs = W / (periodMs * 2.2); // 一屏显示约 2 个完整周期

        for (var x = 0; x < W; x++) {
            var ms = (t - (W - x) / pxPerMs);
            var phase = ((ms % periodMs) + periodMs) % periodMs;
            var rel = phase / periodMs;
            var y = ecgWave(rel, rhythm) * amp;
            if (x === 0) ctx.moveTo(x, baseline - y);
            else ctx.lineTo(x, baseline - y);
        }
        ctx.stroke();
        ctx.shadowBlur = 0;

        // 扫描光标
        var cursorX = ((t * pxPerMs) % W);
        ctx.fillStyle = 'rgba(74, 222, 128, 0.15)';
        ctx.fillRect(cursorX, 0, 3, H);
    }

    function ecgWave(rel, rhythm) {
        // 标准 PQRST 形态（归一化到 [0,1] 一个周期内）
        // P 波 (0.05-0.12) · QRS 复合波 (0.20-0.28) · T 波 (0.35-0.55)
        var y = 0;
        if (rel < 0.12) y = 0.15 * Math.sin((rel - 0.05) / 0.07 * Math.PI);
        else if (rel < 0.20) y = 0;
        else if (rel < 0.22) y = -0.15 * Math.sin((rel - 0.20) / 0.02 * Math.PI);
        else if (rel < 0.25) y = 1.0 * Math.sin((rel - 0.22) / 0.03 * Math.PI);
        else if (rel < 0.28) y = -0.25 * Math.sin((rel - 0.25) / 0.03 * Math.PI);
        else if (rel < 0.35) y = 0;
        else if (rel < 0.55) y = 0.35 * Math.sin((rel - 0.35) / 0.20 * Math.PI);
        else y = 0;

        // 心律不齐：在 QRS 处加上轻微扰动
        if (rhythm === 'arrhythmia' && rel > 0.22 && rel < 0.28) {
            y += (Math.random() - 0.5) * 0.3;
        }
        return y;
    }

    // ─── EEG · 脑电图波形 ────────────────────────────
    // 4 条通道（δ/θ/α/β），每条叠加一个主频率的正弦+小噪声
    function renderEEG(canvas, t) {
        var ctx = canvas.getContext('2d');
        var W = canvas.width, H = canvas.height;
        ctx.clearRect(0, 0, W, H);

        var bands = state.eeg.bands || { delta: 0.1, theta: 0.2, alpha: 0.4, beta: 0.3 };
        var dominant = state.eeg.dominant || 'alpha';
        var channels = [
            { name: 'δ', key: 'delta', freq: 2, color: '#64748b' },
            { name: 'θ', key: 'theta', freq: 6, color: '#8b5cf6' },
            { name: 'α', key: 'alpha', freq: 10, color: '#06b6d4' },
            { name: 'β', key: 'beta', freq: 20, color: '#f59e0b' },
        ];
        var rowH = H / channels.length;

        ctx.font = '10px monospace';
        for (var i = 0; i < channels.length; i++) {
            var ch = channels[i];
            var power = Math.max(0.02, bands[ch.key] || 0.1);
            var baseline = rowH * i + rowH / 2;
            var amp = rowH * 0.38 * power * 2.2;

            // 频率波形：高频 = β，低频 = δ
            var highlight = (ch.key === dominant);
            ctx.strokeStyle = highlight ? ch.color : (ch.color + '88');
            ctx.lineWidth = highlight ? 1.6 : 1.0;
            ctx.shadowColor = highlight ? ch.color : 'transparent';
            ctx.shadowBlur = highlight ? 4 : 0;
            ctx.beginPath();

            for (var x = 0; x < W; x++) {
                var phase = (t / 1000) * ch.freq + (x / W) * ch.freq * 2 * Math.PI;
                var noise = (Math.random() - 0.5) * 0.15 * power;
                var y = Math.sin(phase) * amp + noise * rowH * 0.3;
                if (x === 0) ctx.moveTo(x, baseline + y);
                else ctx.lineTo(x, baseline + y);
            }
            ctx.stroke();
            ctx.shadowBlur = 0;

            // 通道标签
            ctx.fillStyle = highlight ? ch.color : '#64748b';
            ctx.fillText(ch.name + ' ' + Math.round(power * 100) + '%', 4, rowH * i + 12);
        }
    }

    // ─── 超声 · B 超扫描切面 ──────────────────────────
    // 扇形扫描动画 · 热点按 severity 亮度显示
    function renderUS(canvas, t) {
        var ctx = canvas.getContext('2d');
        var W = canvas.width, H = canvas.height;
        ctx.clearRect(0, 0, W, H);

        var cx = W / 2, cy = H;
        var R = Math.min(W / 2, H) * 0.95;

        // 扇形外框（半圆）
        ctx.strokeStyle = 'rgba(96, 165, 250, 0.25)';
        ctx.lineWidth = 1;
        for (var r = R / 4; r <= R; r += R / 4) {
            ctx.beginPath();
            ctx.arc(cx, cy, r, Math.PI, 0);
            ctx.stroke();
        }
        for (var a = 0; a <= 6; a++) {
            var ang = Math.PI + (a / 6) * Math.PI;
            ctx.beginPath();
            ctx.moveTo(cx, cy);
            ctx.lineTo(cx + Math.cos(ang) * R, cy + Math.sin(ang) * R);
            ctx.stroke();
        }

        // 热点（基于 hotspots 的 severity 映射到扇区）
        var hotspots = state.ultrasound.hotspots || [];
        for (var i = 0; i < hotspots.length; i++) {
            var h = hotspots[i];
            var sev = Math.max(0.1, Math.min(1, h.severity || 0.3));
            var angle = Math.PI + (0.15 + (i / Math.max(1, hotspots.length - 0.5)) * 0.7) * Math.PI;
            var dist = R * (0.35 + sev * 0.55);
            var hx = cx + Math.cos(angle) * dist;
            var hy = cy + Math.sin(angle) * dist;
            var glow = ctx.createRadialGradient(hx, hy, 0, hx, hy, 18 + sev * 14);
            var color = sev >= 0.7 ? 'rgba(239, 68, 68,' : sev >= 0.4 ? 'rgba(245, 158, 11,' : 'rgba(74, 222, 128,';
            glow.addColorStop(0, color + (0.8 * sev) + ')');
            glow.addColorStop(1, color + '0)');
            ctx.fillStyle = glow;
            ctx.beginPath();
            ctx.arc(hx, hy, 18 + sev * 14, 0, 2 * Math.PI);
            ctx.fill();
        }

        // 扫描线（旋转）
        var scanAngle = Math.PI + ((t / 1200) % 1) * Math.PI;
        var grad = ctx.createLinearGradient(cx, cy, cx + Math.cos(scanAngle) * R, cy + Math.sin(scanAngle) * R);
        grad.addColorStop(0, 'rgba(96, 165, 250, 0.9)');
        grad.addColorStop(1, 'rgba(96, 165, 250, 0)');
        ctx.strokeStyle = grad;
        ctx.lineWidth = 1.8;
        ctx.beginPath();
        ctx.moveTo(cx, cy);
        ctx.lineTo(cx + Math.cos(scanAngle) * R, cy + Math.sin(scanAngle) * R);
        ctx.stroke();

        // 探头基线
        ctx.fillStyle = 'rgba(148, 163, 184, 0.3)';
        ctx.fillRect(cx - 18, cy - 2, 36, 4);
    }

    // ─── 动画主循环 ──────────────────────────────────
    function frame() {
        var t = performance.now();
        var ecg = document.getElementById(CONFIG.ecgCanvasId);
        var eeg = document.getElementById(CONFIG.eegCanvasId);
        var us = document.getElementById(CONFIG.usCanvasId);
        if (ecg) renderECG(ecg, t);
        if (eeg) renderEEG(eeg, t);
        if (us) renderUS(us, t);
        requestAnimationFrame(frame);
    }

    function ensureCanvasSize(id) {
        var el = document.getElementById(id);
        if (!el) return;
        var ratio = window.devicePixelRatio || 1;
        var rect = el.getBoundingClientRect();
        if (rect.width === 0 || rect.height === 0) return;
        if (el.width !== Math.round(rect.width * ratio)) el.width = Math.round(rect.width * ratio);
        if (el.height !== Math.round(rect.height * ratio)) el.height = Math.round(rect.height * ratio);
    }

    function onResize() {
        ensureCanvasSize(CONFIG.ecgCanvasId);
        ensureCanvasSize(CONFIG.eegCanvasId);
        ensureCanvasSize(CONFIG.usCanvasId);
        positionBelowNorthCard();
    }

    function init() {
        if (!document.getElementById(CONFIG.ecgCanvasId)) return;
        onResize();
        window.addEventListener('resize', onResize);
        // 监听右上第一张卡（本体感觉脉搏 · 与北极星 2026-04-20 互换位置）内容变化 → 自动重定位
        var anchor = document.getElementById('dws-proprioceptive-card')
                  || document.getElementById('dws-north-card');
        if (anchor && typeof ResizeObserver !== 'undefined') {
            try {
                new ResizeObserver(positionBelowNorthCard).observe(anchor);
            } catch (e) { /* ignore */ }
        }
        fetchVitals();
        setInterval(fetchVitals, CONFIG.pollIntervalMs);
        // 兜底：每 2s 重新对齐一次，避免 MutationObserver/ResizeObserver 遗漏
        setInterval(positionBelowNorthCard, 2000);
        requestAnimationFrame(frame);
    }

    if (function () { try { var x = window.__DWS_SWR; return x && x.has && x.get('vitals'); } catch(e) { return false; } }()) {
        var vitalsInit = window.__DWS_SWR.get('vitals');
        if (vitalsInit && vitalsInit.ecg) state.ecg = Object.assign({}, state.ecg, vitalsInit.ecg);
        if (vitalsInit && vitalsInit.eeg) state.eeg = Object.assign({}, state.eeg, vitalsInit.eeg);
        if (vitalsInit && vitalsInit.ultrasound) state.ultrasound = Object.assign({}, state.ultrasound, vitalsInit.ultrasound);
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }

    // 暴露给调试 / 契约测试
    window.__siqqisVitals = {
        getState: function () { return JSON.parse(JSON.stringify(state)); },
        refresh: fetchVitals,
        config: CONFIG,
    };
})();
