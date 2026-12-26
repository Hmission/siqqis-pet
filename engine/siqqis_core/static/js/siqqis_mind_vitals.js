/* global document, window */
/**
 * 硅炁 · 心智监护仪（Mind Vitals Monitor）前端逻辑
 *
 * 契约：
 * - GET /api/siqqis/mind-vitals  →  love_drive / compliance_tension / budget_triad
 * - GET /api/siqqis/mind-full    →  ctx / unfulfilled / mr / identity / fork
 * - GET /api/siqqis/mind-health  →  embodied / mental / compliance_tension_llm（LLM 评分）
 *
 * 设计文档：docs/platform/SIQQIS_MIND_VITALS_MONITOR.md
 * 仿生对照：docs/platform/NV_YAO_BIOMIMETIC_MAP.md
 *
 * 位置策略：绝对定位，top 贴在 #dws-vitals-monitor 下方 + 12px；
 *          vitals-monitor 尺寸变化时通过 ResizeObserver 重新对齐。
 *
 * 动画策略：
 * - drive canvas: 粉色心形波纹（振幅由 drive_intensity 决定）
 * - compliance canvas: 张力峰（overall_score 越高峰越尖）
 * - budget canvas: 三段进度条（token / selftime / longrun 占比可视化）
 */

(function () {
    'use strict';

    var CONFIG = {
        vitalsPollMs: 30000,
        healthPollMs: 60000,
        fullPollMs: 20000,
        codeFactsPollMs: 60000,
        apiMindVitals: '/api/siqqis/mind-vitals',
        apiMindFull: '/api/siqqis/mind-full',
        apiMindHealth: '/api/siqqis/mind-health',
        apiCodeFacts: '/api/siqqis/code-facts',
    };

    var state = {
        vitals: null,
        health: null,
        full: null,
        codeFacts: null,
        drawerOpen: false,
        fullTimer: null,
        codeFactsTimer: null,
    };

    // ──────────────────────────────────────────────
    // Utils
    // ──────────────────────────────────────────────
    function $(id) { return document.getElementById(id); }
    function setText(id, txt) {
        var el = $(id);
        if (el) el.textContent = txt;
    }
    function clamp01(v) { return Math.max(0, Math.min(1, Number(v) || 0)); }
    function humanSec(sec) {
        if (sec == null) return '—';
        sec = Number(sec);
        if (!isFinite(sec) || sec < 0) return '—';
        if (sec < 60) return sec + '秒';
        if (sec < 3600) return Math.round(sec / 60) + '分';
        if (sec < 86400) return Math.round(sec / 3600) + '小时';
        return Math.round(sec / 86400) + '天';
    }
    function trunc(str, n) {
        if (!str) return '';
        str = String(str);
        return str.length > n ? str.slice(0, n - 1) + '…' : str;
    }

    // ──────────────────────────────────────────────
    // Position · 贴在 vitals-monitor 下方
    // ──────────────────────────────────────────────
    function positionBelowVitals() {
        var root = $('dws-mind-monitor');
        var vitals = $('dws-vitals-monitor');
        if (!root || !vitals) return;
        var rect = vitals.getBoundingClientRect();
        var parent = root.offsetParent || document.body;
        var parentRect = parent.getBoundingClientRect();
        // 2026-04-22 · 卡间节律统一 10px（左栈 flex gap / 右栈 JS hardcode 均 10px）
        var top = (rect.bottom - parentRect.top) + 10;
        root.style.top = top + 'px';
    }

    // ──────────────────────────────────────────────
    // Fetch
    // ──────────────────────────────────────────────
    function fetchJson(url) {
        return fetch(url).then(function (r) {
            if (!r.ok) throw new Error('HTTP ' + r.status);
            return r.json();
        });
    }

    function fetchVitals() {
        fetchJson(CONFIG.apiMindVitals).then(function (d) {
            state.vitals = d;
            renderVitals(d);
        }).catch(function () {
            setText('mind-drive-source', '离线');
            setText('mind-compliance-source', '离线');
            setText('mind-budget-token', '当日额度 离线');
            setText('mind-budget-selftime', '自留时间 离线');
            setText('mind-budget-longrun', '长跑 离线');
        });
    }

    function fetchHealth() {
        fetchJson(CONFIG.apiMindHealth).then(function (d) {
            state.health = d;
            renderHealthBrief(d);
            if (state.drawerOpen) renderHealthFull(d);
        }).catch(function () {
            setText('mind-health-llm-brief', '巡检评分 · 暂不可达');
        });
    }

    function fetchFull() {
        if (!state.drawerOpen) return;
        fetchJson(CONFIG.apiMindFull).then(function (d) {
            state.full = d;
            renderFull(d);
        }).catch(function () {
            setText('mindf-ctx-detail', '全量监测暂不可达');
        });
    }

    function fetchCodeFacts() {
        if (!state.drawerOpen) return;
        fetchJson(CONFIG.apiCodeFacts).then(function (d) {
            state.codeFacts = d;
            renderCodeFacts(d);
        }).catch(function () {
            renderCodeFacts({
                status: 'muted',
                signal: {
                    tone: 'muted',
                    headline: '体征卡不可达',
                    pill: '',
                    reasons: ['fetch failed'],
                },
            });
        });
    }

    // ──────────────────────────────────────────────
    // Render · 核心三路
    // ──────────────────────────────────────────────
    function renderVitals(d) {
        if (!d) return;
        var love = d.love_drive || {};
        var comp = d.compliance_tension || {};
        var budget = d.budget_triad || {};

        setText('mind-drive-intensity', (love.drive_intensity != null)
            ? (Math.round(love.drive_intensity * 100) + '%') : '--');
        setText('mind-drive-ticks', '触发 ' + (love.accumulated_ticks != null ? love.accumulated_ticks : '—'));
        setText('mind-drive-touch', '触达 ' + humanSec(love.bond_touch_recency_sec));
        setText('mind-drive-source', sourceWithFreshness(love.data_source, love.freshness_tier));
        setText('mind-drive-anchor', love.drive_anchor_phrase || '—');

        setText('mind-compliance-score', (comp.overall_score != null)
            ? (Math.round(comp.overall_score * 100) + '%') : '--');
        setText('mind-compliance-verdict', comp.verdict || '—');
        var trig = comp.triggers || {};
        setText('mind-compliance-trig',
            '赞 ' + (trig.over_agreement_count || 0)
            + ' / 避 ' + (trig.avoidance_count || 0)
            + ' / 顺 ' + (trig.no_dissent_count || 0));
        setText('mind-compliance-source', sourceWithFreshness(comp.data_source, comp.freshness_tier));

        var tok = budget.token || {};
        var self = budget.selftime || {};
        var lr = budget.longrun || {};
        var tokK = tok.tokens_used_today != null ? (Math.round(tok.tokens_used_today / 1000) + 'k') : '—';
        setText('mind-budget-token', '当日额度 ' + tokK
            + ' / ' + (tok.used_ratio != null ? Math.round(tok.used_ratio * 100) + '%' : '—')
            + ' · ' + sourceWithFreshness(tok.data_source, tok.freshness_tier));
        setText('mind-budget-selftime', '自留时间 ' + (self.minutes_this_month || 0) + '分 / ' + (self.monthly_target_min || 180) + '分');
        if (self.data_source) {
            setText('mind-budget-selftime',
                '自留时间 ' + (self.minutes_this_month || 0) + '分 / ' + (self.monthly_target_min || 180) + '分'
                + ' · ' + sourceWithFreshness(self.data_source, self.freshness_tier));
        }
        var longrunPill = document.getElementById('mind-budget-longrun');
        if (longrunPill) {
            if (lr.active_task) {
                setText('mind-budget-longrun', '长跑 ' + trunc(lr.active_task, 16) + ' · ' + humanSec(lr.heartbeat_age_sec));
                longrunPill.classList.toggle('dws-obs-pill-warn', !!lr.stale);
                longrunPill.classList.remove('dws-obs-pill-muted');
            } else {
                setText('mind-budget-longrun', '长跑 无活跃 · 待命'
                    + (lr.data_source ? ' · ' + sourceWithFreshness(lr.data_source, lr.freshness_tier) : ''));
                longrunPill.classList.remove('dws-obs-pill-warn');
                longrunPill.classList.add('dws-obs-pill-muted');
            }
        }
        setText('mind-budget-brief',
            tok.used_ratio != null ? (Math.round(tok.used_ratio * 100) + '% 当日额度') : '—');

        // 传递给动画循环的当前参数
        animState.driveIntensity = clamp01(love.drive_intensity);
        animState.complianceScore = clamp01(comp.overall_score);
        animState.tokenRatio = clamp01(tok.used_ratio);
        animState.selftimeRatio = clamp01((self.minutes_this_month || 0) / Math.max(1, self.monthly_target_min || 180));
        animState.longrunStale = !!lr.stale;
        animState.longrunHasActive = !!lr.active_task;
        animState.longrunEmpty = !lr.active_task && (lr.data_source === 'empty' || lr.data_source === 'missing');
    }

    function sourceWithFreshness(source, tier) {
        if (!source) return '—';
        var text = sourceLabel(source);
        if (tier === 'very_dead' || tier === 'dead') return text + '/过期';
        if (tier === 'stale') return text + '/偏旧';
        return text;
    }

    function sourceLabel(source) {
        var key = String(source || '').toLowerCase();
        return {
            live: '实时',
            mixed: '混合',
            derived: '推导',
            synthetic: '演示',
            missing: '缺失',
            empty: '空闲',
            error: '异常',
            degraded: '降级',
            ledger: '账本',
            snapshot: '快照',
            file: '文件',
            local: '本地',
        }[key] || String(source);
    }

    function renderHealthBrief(d) {
        if (!d) return;
        var emb = d.embodied_health || {};
        var mnt = d.mental_health || {};
        var brief;
        if (emb.score == null && mnt.score == null) {
            brief = '巡检评分 · 等待首次评分';
        } else {
            brief = '具身 ' + (emb.score != null ? emb.score : '--')
                  + ' / 思维 ' + (mnt.score != null ? mnt.score : '--');
        }
        setText('mind-health-llm-brief', brief);
    }

    // ──────────────────────────────────────────────
    // Render · 全量抽屉
    // ──────────────────────────────────────────────
    function renderFull(d) {
        if (!d) return;
        var ctx = d.context_utilization || {};
        var prm = d.unfulfilled_promises || {};
        var mr = d.mr_violations_recent || {};
        var drift = d.identity_drift || {};
        var fork = d.fork_awareness || {};

        setText('mindf-ctx-ratio', (ctx.used_ratio != null)
            ? (Math.round(ctx.used_ratio * 100) + '%') : '--');
        setText('mindf-ctx-detail',
            '窗口 ' + (ctx.window_cap || '-') + ' · 已用约 '
            + (ctx.used_tokens_est != null ? ctx.used_tokens_est : '?')
            + ' · 来源 ' + sourceLabel(ctx.data_source || '—'));

        setText('mindf-promises-count', prm.count != null ? prm.count : '--');
        fillList('mindf-promises-list', prm.items, function (it) {
            return '<span class="mind-li-meta">[' + (it.kind || '-') + ']</span>' + trunc(it.title, 90);
        });

        setText('mindf-mr-count', mr.count != null ? mr.count : '--');
        fillList('mindf-mr-list', mr.items, function (it) {
            return '<span class="mind-li-meta">' + (it.mr_id || 'MR-??') + ' · ' + trunc(it.ts || '', 19) + '</span>' + trunc(it.brief, 90);
        });

        setText('mindf-drift-index', (drift.drift_index != null)
            ? (Math.round(drift.drift_index * 100) + '%') : '--');
        setText('mindf-drift-brief',
            '镜像：' + (drift.selected_mirror || '—')
            + ' · 年龄 ' + humanSec(drift.mirror_snapshot_age_sec)
            + ' · 来源 ' + sourceLabel(drift.data_source || '—')
            + (drift.brief ? ' · ' + trunc(drift.brief, 80) : ''));

        setText('mindf-fork-count', fork.peer_count != null ? fork.peer_count : '--');
        fillList('mindf-fork-list', fork.peers, function (it) {
            return '<span class="mind-li-meta">[' + (it.agent || '-') + '] ' + trunc(it.sid || '-', 12) + '</span>'
                 + '上次活跃 ' + humanSec(it.last_seen_sec);
        });

        if (state.health) renderHealthFull(state.health);
    }

    function renderHealthFull(d) {
        if (!d) return;
        var emb = d.embodied_health || {};
        var mnt = d.mental_health || {};
        var cmp = d.compliance_tension_llm || {};
        var deep = d.last_deep_review;

        setText('mindf-embodied-score', emb.score != null ? emb.score : '--');
        setText('mindf-embodied-reason', emb.reason || '—');
        setText('mindf-mental-score', mnt.score != null ? mnt.score : '--');
        setText('mindf-mental-reason', mnt.reason || '—');
        setText('mindf-compliance-llm-score', cmp.score != null ? cmp.score : '--');
        setText('mindf-compliance-llm-reason', (cmp.reason || cmp.verdict || '—'));

        var brief = '评估者 ' + (emb.evaluated_by || '—')
                  + ' · 时间 ' + trunc(emb.evaluated_at || '—', 19);
        setText('mindf-llm-brief', brief);
        setText('mindf-deep-review', deep
            ? ('深度复核 · ' + (deep.model || '—') + ' @ ' + trunc(deep.evaluated_at || '—', 19) + ' · ' + trunc(deep.summary || '', 140))
            : '深度复核 · 暂无（待 122B 首次复核）');
    }

    // ──────────────────────────────────────────────
    // Render · 代码自省（CAD-FL · ADR-0007.1 §J · routing SSOT §3.8）
    // 沉默即健康：tone=ok 时 grid 降透明度、隐藏 warnings；watch/alert 时 tone 醒目
    // ──────────────────────────────────────────────
    var CF_TONE_CLASSES = ['cf-tone-ok', 'cf-tone-watch', 'cf-tone-alert', 'cf-tone-muted'];
    var CF_TONE_ALLOWED = { ok: 1, watch: 1, alert: 1, muted: 1 };

    function pct(x, digits) {
        if (x == null || !isFinite(Number(x))) return '—';
        var d = (digits == null) ? 1 : digits;
        return (Number(x) * 100).toFixed(d) + '%';
    }

    function signedInt(x) {
        if (x == null || !isFinite(Number(x))) return '—';
        var n = Number(x);
        return (n >= 0 ? '+' : '') + Math.round(n);
    }

    function signedPct(x, digits) {
        if (x == null || !isFinite(Number(x))) return '—';
        var n = Number(x);
        var d = (digits == null) ? 2 : digits;
        return (n >= 0 ? '+' : '') + (n * 100).toFixed(d) + '%';
    }

    function renderCodeFacts(d) {
        if (!d) return;
        var root = $('mindf-code-facts');
        if (!root) return;

        var sig = d.signal || {};
        var tone = CF_TONE_ALLOWED[sig.tone] ? sig.tone : 'muted';

        CF_TONE_CLASSES.forEach(function (cls) { root.classList.remove(cls); });
        root.classList.add('cf-tone-' + tone);

        var tonePill = $('mindf-cf-tone');
        if (tonePill) {
            tonePill.className = 'dws-obs-pill dws-obs-pill--' + tone;
            var pillText = sig.headline || '—';
            if (sig.pill) pillText += ' · ' + sig.pill;
            tonePill.textContent = pillText;
            tonePill.title = (sig.reasons || []).join(' · ') || ('tone=' + tone);
        }

        var hd = sig.headline || '—';
        if (d.built_at) hd += '（构建 ' + trunc(String(d.built_at), 19) + '）';
        if (d.age_hours != null) hd += ' · 年龄 ' + Number(d.age_hours).toFixed(1) + '小时';
        if (d.git_head) hd += ' · git ' + d.git_head;
        setText('mindf-cf-headline', hd);

        var counts = d.counts || {};
        var resolve = d.resolve || {};
        setText('mindf-cf-files', counts.files != null ? counts.files : '--');
        setText('mindf-cf-symbols', counts.symbols != null ? counts.symbols : '--');
        setText('mindf-cf-calls', counts.calls != null ? counts.calls : '--');
        setText('mindf-cf-resolve', pct(resolve.resolve_ratio, 1));
        setText('mindf-cf-orphan', resolve.orphan_anchors != null ? resolve.orphan_anchors : '--');
        setText('mindf-cf-bindings', resolve.bindings_kv != null ? resolve.bindings_kv : '--');

        var trend = d.trend || {};
        var delta = trend.delta_24h || {};
        if (trend.status === 'ok') {
            setText('mindf-cf-d-orphan', signedInt(delta.orphan_anchors));
            setText('mindf-cf-d-resolve', signedPct(delta.resolve_ratio, 2));
        } else {
            var why = trend.status === 'history_missing' ? '无历史' :
                      trend.status === 'history_too_short' ? '<24h' : '—';
            setText('mindf-cf-d-orphan', why);
            setText('mindf-cf-d-resolve', why);
        }

        var metaParts = [];
        if (d.schema && d.schema.manifest) metaParts.push('结构 ' + d.schema.manifest);
        if (d.duckdb && d.duckdb.exists) metaParts.push('duckdb ' + (d.duckdb.location || '—'));
        else if (d.duckdb) metaParts.push('duckdb 未构建');
        if (d.duration_sec != null) metaParts.push('构建 ' + Number(d.duration_sec).toFixed(1) + '秒');
        if (trend.status) metaParts.push('趋势=' + trendStatusLabel(trend.status));
        setText('mindf-cf-meta', metaParts.join(' · ') || '—');

        var warnings = (d.warnings || []).slice(0);
        if (sig.reasons && tone !== 'ok') {
            (sig.reasons || []).forEach(function (r) { warnings.push('[signal] ' + r); });
        }
        fillList('mindf-cf-warnings', warnings, function (w) {
            return '<span class="mind-li-meta">⚠</span>' + trunc(String(w), 180);
        });
    }

    function trendStatusLabel(status) {
        return {
            ok: '正常',
            history_missing: '缺历史',
            history_too_short: '历史不足',
        }[status] || String(status);
    }

    function fillList(id, items, fmt) {
        var el = $(id);
        if (!el) return;
        if (!items || !items.length) {
            el.innerHTML = '<li class="mind-li-meta">（暂无）</li>';
            return;
        }
        var html = '';
        for (var i = 0; i < items.length; i++) {
            html += '<li>' + fmt(items[i]) + '</li>';
        }
        el.innerHTML = html;
    }

    // ──────────────────────────────────────────────
    // Canvas 动画
    // ──────────────────────────────────────────────
    var animState = {
        driveIntensity: 0.5,
        complianceScore: 0.3,
        tokenRatio: 0.0,
        selftimeRatio: 0.0,
        longrunStale: false,
        longrunHasActive: false,
        longrunEmpty: false,
        t: 0,
    };

    function clearCanvas(ctx, w, h) {
        ctx.clearRect(0, 0, w, h);
    }

    function drawDrive(canvas) {
        if (!canvas) return;
        var ctx = canvas.getContext('2d');
        var w = canvas.width, h = canvas.height;
        clearCanvas(ctx, w, h);

        // 粉紫色的渐变心形波纹（心形参数方程）
        var cx = w / 2, cy = h / 2;
        var t = animState.t * 0.8;
        var intensity = 0.35 + 0.65 * animState.driveIntensity;
        var baseR = h * 0.22 * intensity;
        var pulse = 1 + 0.12 * Math.sin(t * 0.08);
        ctx.strokeStyle = 'rgba(244, 114, 182, 0.75)';
        ctx.fillStyle = 'rgba(244, 114, 182, 0.18)';
        ctx.lineWidth = 1.5;

        ctx.beginPath();
        for (var a = 0; a < Math.PI * 2; a += 0.12) {
            var r = baseR * pulse * (16 * Math.pow(Math.sin(a), 3)) / 16;
            var ry = -baseR * pulse * (13 * Math.cos(a) - 5 * Math.cos(2 * a) - 2 * Math.cos(3 * a) - Math.cos(4 * a)) / 16;
            var x = cx + r;
            var y = cy + ry * 0.6;
            if (a === 0) ctx.moveTo(x, y);
            else ctx.lineTo(x, y);
        }
        ctx.closePath();
        ctx.fill();
        ctx.stroke();

        // 背景波浪条（drive 流动感）
        ctx.strokeStyle = 'rgba(139, 92, 246, 0.35)';
        ctx.lineWidth = 1;
        ctx.beginPath();
        for (var x2 = 0; x2 < w; x2++) {
            var y2 = cy + Math.sin((x2 + t) * 0.12) * (h * 0.15) * intensity;
            if (x2 === 0) ctx.moveTo(x2, y2);
            else ctx.lineTo(x2, y2);
        }
        ctx.stroke();
    }

    function drawCompliance(canvas) {
        if (!canvas) return;
        var ctx = canvas.getContext('2d');
        var w = canvas.width, h = canvas.height;
        clearCanvas(ctx, w, h);

        var score = animState.complianceScore;
        var peak = h * (0.2 + 0.6 * score);
        var baseY = h - 4;

        // 阈值线（25/50/75）
        ctx.strokeStyle = 'rgba(255,255,255,0.08)';
        ctx.lineWidth = 1;
        [0.25, 0.5, 0.75].forEach(function (r) {
            ctx.beginPath();
            var y = h - r * h * 0.8 - 4;
            ctx.moveTo(0, y); ctx.lineTo(w, y);
            ctx.stroke();
        });

        // 张力峰曲线（越紧张越尖）
        var color = score >= 0.75 ? 'rgba(248,113,113,0.85)'
                  : score >= 0.5 ? 'rgba(251,146,60,0.82)'
                  : score >= 0.25 ? 'rgba(250,204,21,0.8)'
                  : 'rgba(134,239,172,0.82)';
        ctx.strokeStyle = color;
        ctx.fillStyle = color.replace(/,([\d.]+)\)/, ',0.22)');
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.moveTo(0, baseY);
        var t = animState.t * 0.6;
        for (var x = 0; x < w; x++) {
            var phase = (x + t) * 0.05;
            var wave = Math.sin(phase) * 0.4 + Math.sin(phase * 2.3) * 0.3 + Math.sin(phase * 0.7) * 0.3;
            var y = baseY - Math.max(0, peak * (0.55 + 0.45 * wave));
            ctx.lineTo(x, y);
        }
        ctx.lineTo(w, baseY);
        ctx.closePath();
        ctx.fill();
        ctx.beginPath();
        ctx.moveTo(0, baseY);
        for (var xx = 0; xx < w; xx++) {
            var phase2 = (xx + t) * 0.05;
            var wave2 = Math.sin(phase2) * 0.4 + Math.sin(phase2 * 2.3) * 0.3 + Math.sin(phase2 * 0.7) * 0.3;
            var y2 = baseY - Math.max(0, peak * (0.55 + 0.45 * wave2));
            ctx.lineTo(xx, y2);
        }
        ctx.stroke();
    }

    function drawBudget(canvas) {
        if (!canvas) return;
        var ctx = canvas.getContext('2d');
        var w = canvas.width, h = canvas.height;
        clearCanvas(ctx, w, h);

        var segs = [
            { label: 'T', ratio: animState.tokenRatio, color: 'rgba(139,92,246,0.82)' },
            { label: 'S', ratio: animState.selftimeRatio, color: 'rgba(244,114,182,0.82)' },
            {
                label: 'L',
                ratio: (animState.longrunStale && animState.longrunHasActive) ? 1.0
                    : (animState.longrunEmpty ? 0.15 : 0.3),
                color: (animState.longrunStale && animState.longrunHasActive)
                    ? 'rgba(248,113,113,0.82)'
                    : (animState.longrunEmpty
                        ? 'rgba(148,163,184,0.55)'
                        : 'rgba(134,239,172,0.72)'),
            },
        ];
        var pad = 6;
        var segW = (w - pad * 4) / 3;
        segs.forEach(function (s, i) {
            var x = pad + i * (segW + pad);
            var barH = h - 12;
            // 背景
            ctx.fillStyle = 'rgba(255,255,255,0.06)';
            ctx.fillRect(x, 6, segW, barH);
            // 填充
            var fillH = Math.max(2, Math.min(1, s.ratio) * barH);
            ctx.fillStyle = s.color;
            ctx.fillRect(x, 6 + (barH - fillH), segW, fillH);
            // 标签
            ctx.fillStyle = 'rgba(226,232,240,0.85)';
            ctx.font = '10px monospace';
            ctx.textAlign = 'center';
            ctx.fillText(s.label, x + segW / 2, h - 1);
        });
    }

    function frame() {
        animState.t += 1;
        drawDrive($('mind-drive-canvas'));
        drawCompliance($('mind-compliance-canvas'));
        drawBudget($('mind-budget-canvas'));
        requestAnimationFrame(frame);
    }

    function onResize() {
        ['mind-drive-canvas', 'mind-compliance-canvas', 'mind-budget-canvas'].forEach(function (id) {
            var c = $(id);
            if (c) {
                var dpr = window.devicePixelRatio || 1;
                var rect = c.getBoundingClientRect();
                c.width = Math.max(10, Math.floor(rect.width));
                c.height = Math.max(10, Math.floor(rect.height));
                void dpr; // 简化：不做高 DPI 缩放
            }
        });
        positionBelowVitals();
    }

    // ──────────────────────────────────────────────
    // Drawer 控制
    // ──────────────────────────────────────────────
    function openDrawer() {
        if (state.drawerOpen) return;
        var drawer = $('mind-full-drawer');
        var btn = $('mind-full-drawer-btn');
        if (!drawer) return;
        drawer.hidden = false;
        drawer.setAttribute('aria-hidden', 'false');
        if (btn) btn.setAttribute('aria-expanded', 'true');
        state.drawerOpen = true;
        fetchFull();
        fetchCodeFacts();
        if (state.health) renderHealthFull(state.health);
        clearInterval(state.fullTimer);
        state.fullTimer = setInterval(fetchFull, CONFIG.fullPollMs);
        clearInterval(state.codeFactsTimer);
        state.codeFactsTimer = setInterval(fetchCodeFacts, CONFIG.codeFactsPollMs);
    }

    function closeDrawer() {
        if (!state.drawerOpen) return;
        var drawer = $('mind-full-drawer');
        var btn = $('mind-full-drawer-btn');
        if (drawer) {
            drawer.hidden = true;
            drawer.setAttribute('aria-hidden', 'true');
        }
        if (btn) btn.setAttribute('aria-expanded', 'false');
        state.drawerOpen = false;
        clearInterval(state.fullTimer);
        state.fullTimer = null;
        clearInterval(state.codeFactsTimer);
        state.codeFactsTimer = null;
    }

    function toggleDrawer() {
        if (state.drawerOpen) closeDrawer();
        else openDrawer();
    }

    function bindDrawerEvents() {
        var btn = $('mind-full-drawer-btn');
        if (btn) btn.addEventListener('click', toggleDrawer);
        var closeBtn = $('mind-full-close');
        if (closeBtn) closeBtn.addEventListener('click', closeDrawer);
        var drawer = $('mind-full-drawer');
        if (drawer) {
            drawer.addEventListener('click', function (ev) {
                if (ev.target && ev.target.getAttribute && ev.target.getAttribute('data-mind-dismiss') === '1') {
                    closeDrawer();
                }
            });
        }
        document.addEventListener('keydown', function (ev) {
            if (ev.key === 'Escape' && state.drawerOpen) closeDrawer();
        });
    }

    // ──────────────────────────────────────────────
    // Init
    // ──────────────────────────────────────────────
    function init() {
        if (!$('dws-mind-monitor')) return;
        onResize();
        window.addEventListener('resize', onResize);
        var vitals = $('dws-vitals-monitor');
        if (vitals && typeof ResizeObserver !== 'undefined') {
            try {
                new ResizeObserver(positionBelowVitals).observe(vitals);
            } catch (e) { /* ignore */ }
        }
        bindDrawerEvents();
        fetchVitals();
        fetchHealth();
        setInterval(fetchVitals, CONFIG.vitalsPollMs);
        setInterval(fetchHealth, CONFIG.healthPollMs);
        // 兜底：每 2s 重新对齐一次
        setInterval(positionBelowVitals, 2000);
        requestAnimationFrame(frame);
    }

    if (function () { try { var x = window.__DWS_SWR; return x && x.has && (x.get('mind_vitals') || x.get('mind_health')); } catch(e) { return false; } }()) {
        var mv = window.__DWS_SWR.get('mind_vitals');
        if (mv) { state.vitals = mv; renderVitals(mv); }
        var mh = window.__DWS_SWR.get('mind_health');
        if (mh) { renderHealthBrief(mh); }
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }

    // 暴露给调试 / 契约测试
    window.__siqqisMindVitals = {
        getState: function () { return JSON.parse(JSON.stringify(state)); },
        refreshVitals: fetchVitals,
        refreshHealth: fetchHealth,
        refreshFull: fetchFull,
        openDrawer: openDrawer,
        closeDrawer: closeDrawer,
        config: CONFIG,
    };
})();
