/**
 * 硅炁能力总览页：九链/跨链桥分数、技能树、天观 Tab、智能链巡检、行星/桥浮层、效率附注、hash 深链。
 * 由 settings_siqqis.html 拆分；依赖 DOM 先于本脚本闭合，及 window.API_BASE、window.__siqqis（orrery）。
 */
(function() {
    var apiBase = (window._apiOrigin ? window._apiOrigin() : '') + (window.API_BASE || '');

    /* ── 九链 + 六桥：单请求 evolution/history（chain_scores + bridge_scores 与治理巡检同源） ── */
    function _applyChainScoreEl(chainId, scoreVal, blind) {
        var el = document.getElementById('cs-' + chainId);
        if (!el) return;
        if (scoreVal === null || scoreVal === undefined || isNaN(scoreVal)) {
            el.textContent = '—';
            el.style.color = '#6b7280';
            return;
        }
        var s = Number(scoreVal);
        el.textContent = s + '%';
        el.style.color = blind ? '#94a3b8' : (s >= 70 ? '#4ade80' : s >= 40 ? '#f59e0b' : '#f87171');
    }

    function _applyBridgeScoreEl(bridgeId, scoreVal) {
        var el = document.getElementById('bs-' + bridgeId);
        if (!el) return;
        if (scoreVal === null || scoreVal === undefined || isNaN(scoreVal)) {
            el.textContent = '—';
            el.style.color = '#6b7280';
            return;
        }
        var s = Math.round(Number(scoreVal));
        el.textContent = s + '%';
        el.style.color = s >= 70 ? '#4ade80' : s >= 40 ? '#f59e0b' : '#f87171';
    }

    function loadChainScores() {
        var url = apiBase + '/api/siqqis/evolution/history';
        fetch(url).then(function(r) {
            if (!r.ok) throw new Error('HTTP ' + r.status);
            return r.json();
        }).then(function(d) {
            var chains = ['intelligence','trust','cognitive','governance','evolution','business','observable','dev','infra'];
            var csSsot = d.chain_scores || {};
            var cm = d.chain_maturity || {};
            for (var i = 0; i < chains.length; i++) {
                var cid = chains[i];
                var row = csSsot[cid];
                if (row && row.score !== undefined && row.score !== null) {
                    _applyChainScoreEl(cid, row.score, row.blind);
                } else if (cm[cid] && cm[cid].score !== undefined) {
                    _applyChainScoreEl(cid, cm[cid].score, false);
                } else {
                    _applyChainScoreEl(cid, null, false);
                }
            }
            var bridges = ['trust_gate','audit_trail','governance_eval','evolution_drive','business_feedback','cognitive_sync'];
            var br = d.bridge_scores || {};
            for (var b = 0; b < bridges.length; b++) {
                var bid = bridges[b];
                var brow = br[bid];
                _applyBridgeScoreEl(bid, brow ? brow.score : null);
            }
        }).catch(function(err) {
            console.warn('[硅炁] 九链/跨链桥分数加载失败:', err && err.message ? err.message : err);
            var chains2 = ['intelligence','trust','cognitive','governance','evolution','business','observable','dev','infra'];
            for (var j = 0; j < chains2.length; j++) {
                var el = document.getElementById('cs-' + chains2[j]);
                if (el) { el.textContent = '!'; el.style.color = '#f87171'; }
            }
            var bridges2 = ['trust_gate','audit_trail','governance_eval','evolution_drive','business_feedback','cognitive_sync'];
            for (var k = 0; k < bridges2.length; k++) {
                var bel = document.getElementById('bs-' + bridges2[k]);
                if (bel) { bel.textContent = '!'; bel.style.color = '#f87171'; }
            }
        });
    }

    /* ── 内嵌技能树（双列评分网格，天观模式专用） ── */
    var SKILL_ICONS_HTML = ['◉','◎','⬡','⚡','✦','♻','◈','⚖','⚙','∞','⇌','⊕'];
    function loadInlineSkillTree() {
        var grid = document.getElementById('skill-grid');
        if (!grid) return;

        fetch(apiBase + '/api/siqqis/skill-tree').then(function(r){ return r.json(); }).then(function(d) {
            var details = d.details || [];
            var maxS = d.max_score || 4;

            // 全局暴露供天观 hover 卡片使用
            window.__skillTreeDetails = details;
            window.__skillTreeMeta = {
                scan_time: d.scan_time || '', source: d.source || '',
                freshness: d.freshness || {}, warnings: d.warnings || [],
                data_available: d.data_available !== false, unavailable_reason: d.unavailable_reason || '',
                scoring_version: d.scoring_version || '', generated_at: d.generated_at || ''
            };
            // 时序修复：fetch完成后补绑维度到视觉mesh + hitbox（hitbox是raycasting实际命中对象）
            if (window.__siqqis && window.__siqqis.getState) {
                var _st = window.__siqqis.getState();
                if (_st && _st.planets) {
                    for (var _j = 0; _j < _st.planets.length; _j++) {
                        var _pd = _st.planets[_j];
                        if (_pd.mesh) {
                            _pd.mesh.userData.skillDimension = details[_j] || null;
                            _pd.mesh.userData.skillIcon = SKILL_ICONS_HTML[_j] || '◈';
                        }
                        var _hitKey = '__hit_' + (_pd.node && _pd.node.id);
                        var _hitEntry = _st.nodeMap && _st.nodeMap[_hitKey];
                        if (_hitEntry && _hitEntry.mesh) {
                            _hitEntry.mesh.userData.skillDimension = details[_j] || null;
                            _hitEntry.mesh.userData.skillIcon = SKILL_ICONS_HTML[_j] || '◈';
                        }
                    }
                }
            }

            var html = '';
            for (var i = 0; i < details.length; i++) {
                var dim = details[i];
                var score = dim.score || 0;
                var pct = Math.round((score / maxS) * 100);
                var barColor = score >= 4 ? '#8b5cf6' : score >= 3 ? '#3b82f6' : score >= 2 ? '#f59e0b' : '#ef4444';
                var icon = SKILL_ICONS_HTML[i] || '◈';
                html += '<div style="display:flex;align-items:center;gap:3px;padding:2px 0;">' +
                    '<span style="color:' + (dim.color || barColor) + ';font-size:10px;width:12px;text-align:center;flex-shrink:0;">' + icon + '</span>' +
                    '<span style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:10px;color:#94a3b8;">' + (dim.label_cn || '') + '</span>' +
                    '<div style="width:28px;height:3px;background:rgba(255,255,255,0.1);border-radius:2px;margin:0 2px;flex-shrink:0;">' +
                    '<div style="width:' + pct + '%;height:100%;background:' + barColor + ';border-radius:2px;"></div></div>' +
                    '<span style="font-size:10px;color:' + barColor + ';width:18px;text-align:right;flex-shrink:0;">' + score.toFixed(1) + '</span>' +
                    '</div>';
            }
            if (!html) html = '<div style="color:#666;grid-column:1/-1;text-align:center;padding:8px;font-size:11px;">暂无数据</div>';
            var _stEsc = function (s) {
                return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;')
                    .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
            };
            var stf = d.freshness || {};
            var stTone = stf.status === 'stale' ? '#f59e0b' : (stf.status === 'fresh' ? '#4ade80' : '#94a3b8');
            var stTag = stf.status === 'stale' ? '历史成绩 · 待刷新' : (stf.status === 'fresh' ? '近期实测' : '时效未知');
            var stWhen = d.scan_time ? String(d.scan_time).replace('T', ' ').replace('Z', '').substring(0, 16) : '未知';
            var stAge = (stf.age_days != null) ? (' · ' + stf.age_days + ' 天前') : '';
            var stWarn = d.warnings || [];
            var stTip = [(stf.reason || ''), '来源 ' + (d.source || '-'), '政策 ' + (stf.policy || '-'),
                         stWarn.length ? ('警告: ' + stWarn.join(' | ')) : ''].join(' · ');
            var stLine = '<div style="grid-column:1/-1;font-size:10px;color:' + stTone + ';margin-bottom:4px;"' +
                ' title="' + _stEsc(stTip) + '">' + _stEsc(stTag) + ' · 采样 ' + _stEsc(stWhen) + _stEsc(stAge) +
                (d.data_available === false ? ' · <span style="color:#f87171;">账本不可用</span>' : '') + '</div>';
            grid.innerHTML = stLine + html;
        }).catch(function() {
            var grid2 = document.getElementById('skill-grid');
            if (grid2) grid2.innerHTML = '<div style="color:#888;grid-column:1/-1;text-align:center;padding:8px;font-size:11px;">加载失败</div>';
        });
    }

    /* ── 改造5: 元规则摘要三药丸（数据源统一为 /situation，与系统内核一致）── */
    function loadMetaPills() {
        var pillsDiv = document.getElementById('meta-pills');
        if (!pillsDiv) return;
        pillsDiv.innerHTML = '<span style="color:#6b7280;font-size:10px;">加载中...</span>';
        fetch(apiBase + '/api/siqqis/situation').then(function(r){ return r.json(); }).then(function(d) {
            var live = d.orrery_live || {};
            var govScore = live.governanceScore !== undefined ? live.governanceScore : ((d.governance || {}).score || '--');
            var avg711 = live.health711 !== undefined ? live.health711 : ((d['711_maturity'] || {}).avg_pct || '--');
            var pct = parseFloat(avg711) || 0;
            var level = pct >= 90 ? 'L5' : pct >= 80 ? 'L4' : pct >= 70 ? 'L3' : pct >= 50 ? 'L2' : 'L1';
            var levelZh = zhMaturityLevel(level);
            var pd2 = document.getElementById('meta-pills');
            if (!pd2) return;
            pd2.innerHTML =
                '<span style="padding:3px 10px;border-radius:10px;font-size:10px;background:rgba(245,158,11,0.15);border:1px solid rgba(245,158,11,0.4);color:#fbbf24;">治理 ' + govScore + '</span>' +
                '<span style="padding:3px 10px;border-radius:10px;font-size:10px;background:rgba(139,92,246,0.15);border:1px solid rgba(139,92,246,0.4);color:#c4b5fd;">七自均分 ' + avg711 + '%</span>' +
                '<span style="padding:3px 10px;border-radius:10px;font-size:10px;background:rgba(59,130,246,0.15);border:1px solid rgba(59,130,246,0.4);color:#93c5fd;">' + levelZh + '·成熟</span>';
        }).catch(function() {
            var pd = document.getElementById('meta-pills');
            if (pd) pd.innerHTML = '';
        });
    }

    loadChainScores();
    window.addEventListener('dws:genome-ready', function() { loadChainScores(); });
    setInterval(loadChainScores, 60000);

    window.__dwShowSkillTree = function() {
        loadInlineSkillTree();
    };

    /* ── 天观模式魔方：完整元规则卡片（九链脉搏 + 治理纪律 + 能力峰值）── */
    function loadMetaRulesCard() {
        var card = document.getElementById('galaxy-floating-card');
        var body = card && card.querySelector('.card-body');
        if (!body) return;
        body.innerHTML = '<div style="text-align:center;color:#888;padding:20px;">加载中...</div>';

        Promise.all([
            fetch(apiBase + '/api/siqqis/skill-tree').then(function(r){ return r.json(); }),
            fetch(apiBase + '/api/siqqis/situation').then(function(r){ return r.json(); }),
            fetch(apiBase + '/api/agent-router/stats').then(function(r){ return r.json(); }).catch(function(){ return {}; })
        ]).then(function(res) {
            var skillData  = res[0];
            var sitData    = res[1];
            var routerData = res[2];
            var live = sitData.orrery_live || {};

            // ── 治理纪律 ──
            var gov = sitData.governance || {};
            var govScore = live.governanceScore !== undefined ? live.governanceScore : (gov.score || '--');
            var avg711 = live.health711 !== undefined ? live.health711 : ((sitData['711_maturity'] || {}).avg_pct || '--');
            var alerts = live.alerts !== undefined ? live.alerts : ((sitData.health || {}).active_alerts || 0);
            var alertCol = alerts > 0 ? '#ef4444' : '#4ade80';

            // ── 能力峰值 Top3 ──
            var details = skillData.details || [];
            var top3 = details.slice().sort(function(a,b){return (b.score||0)-(a.score||0);}).slice(0,3);
            var top3Pills = top3.map(function(d,i){
                var colors = ['#8b5cf6','#3b82f6','#059669'];
                var bc = colors[i];
                return '<span style="padding:3px 10px;border-radius:8px;font-size:11px;background:rgba(0,0,0,0.25);border:1px solid ' + bc + ';color:' + bc + ';">' +
                    (d.label_cn||'') + ' <b>' + (d.score||0).toFixed(1) + '</b></span>';
            }).join('');

            // ── SIQQIS_CORE 运行态 ──
            var totalRoutes = routerData.total_routes || 0;
            var inboxPending = live.inboxPending !== undefined ? live.inboxPending : (sitData.inbox_pending || 0);
            var kgNodes = (sitData.knowledge || {}).kg_nodes || 0;
            var inboxCol = inboxPending > 3 ? '#f59e0b' : '#4ade80';

            body.innerHTML =
                '<div style="margin-bottom:10px;">' +
                '<div style="font-size:10px;color:#6b7280;margin-bottom:6px;letter-spacing:0.04em;">系统运行态</div>' +
                '<div style="display:flex;gap:6px;flex-wrap:wrap;">' +
                '<span style="padding:3px 10px;border-radius:8px;font-size:11px;background:rgba(96,165,250,0.1);border:1px solid rgba(96,165,250,0.35);color:#93c5fd;">路由 ' + totalRoutes + ' 次</span>' +
                '<span style="padding:3px 10px;border-radius:8px;font-size:11px;background:rgba(0,0,0,0.2);border:1px solid ' + inboxCol + ';color:' + inboxCol + ';">收件 ' + inboxPending + ' 条</span>' +
                '<span style="padding:3px 10px;border-radius:8px;font-size:11px;background:rgba(167,139,250,0.1);border:1px solid rgba(167,139,250,0.3);color:#a78bfa;">知识图谱 ' + kgNodes + ' 节点</span>' +
                '</div>' +
                '</div>' +
                '<div style="border-top:1px solid rgba(255,255,255,0.06);padding-top:8px;margin-bottom:10px;">' +
                '<div style="font-size:10px;color:#6b7280;margin-bottom:6px;letter-spacing:0.04em;">治理纪律</div>' +
                '<div style="display:flex;gap:6px;flex-wrap:wrap;">' +
                '<span style="padding:3px 10px;border-radius:8px;font-size:11px;background:rgba(245,158,11,0.12);border:1px solid rgba(245,158,11,0.35);color:#fbbf24;">治理分 ' + govScore + '</span>' +
                '<span style="padding:3px 10px;border-radius:8px;font-size:11px;background:rgba(139,92,246,0.12);border:1px solid rgba(139,92,246,0.35);color:#c4b5fd;">七自均分 ' + avg711 + '%</span>' +
                '<span style="padding:3px 10px;border-radius:8px;font-size:11px;background:rgba(0,0,0,0.2);border:1px solid ' + alertCol + ';color:' + alertCol + ';">告警 ' + alerts + '</span>' +
                '</div>' +
                '</div>' +
                '<div style="border-top:1px solid rgba(255,255,255,0.06);padding-top:8px;">' +
                '<div style="font-size:10px;color:#6b7280;margin-bottom:6px;letter-spacing:0.04em;">能力峰值</div>' +
                '<div style="display:flex;gap:5px;flex-wrap:wrap;">' + top3Pills + '</div>' +
                '</div>';
        }).catch(function() {
            body.innerHTML = '<div style="color:#888;padding:20px;text-align:center;">加载失败</div>';
        });
    }

    /* 挂载到 galaxyDrawer 供 interaction.js 调用 */
    setTimeout(function() {
        if (window.__galaxyDrawer) {
            window.__galaxyDrawer.loadMetaRulesCard = loadMetaRulesCard;
        }
    }, 1500);

    /* ── 能力总览 Tab 切换 ── */
    var coTabs = document.getElementById('co-tabs');
    if (coTabs) {
        coTabs.addEventListener('click', function(e) {
            var tab = e.target.closest('.co-tab');
            if (!tab) return;
            coTabs.querySelectorAll('.co-tab').forEach(function(t) { t.classList.remove('active'); });
            tab.classList.add('active');
            var pane = tab.dataset.pane;
            document.querySelectorAll('#capability-overview .co-pane').forEach(function(p) { p.classList.remove('active'); });
            var target = document.getElementById('co-pane-' + pane);
            if (target) target.classList.add('active');
            if (pane === 'radar') { loadInlineSkillTree(); loadMetaPills(); }
        });
    }

    /* ── 改造1: 天观模式切换回调 ── */
    window.__coSwitchToCelestial = function() {
        var modeBtn = document.getElementById('dws-celestial-btn');
        if (modeBtn) {
            modeBtn.setAttribute('aria-pressed', 'true');
            modeBtn.title = '天观已开启：侧栏让位，主图显示演化复盘视角';
            modeBtn.innerHTML = '<span class="dws-icon-token dws-icon-token--mode">🌌</span> 内观';
        }
        var tabs = document.getElementById('co-tabs');
        if (tabs) tabs.classList.add('visible');
        var coTabs2 = document.getElementById('co-tabs');
        if (coTabs2) {
            coTabs2.querySelectorAll('.co-tab').forEach(function(t) { t.classList.remove('active'); });
            var radarTab = coTabs2.querySelector('[data-pane="radar"]');
            if (radarTab) radarTab.classList.add('active');
        }
        document.querySelectorAll('#capability-overview .co-pane').forEach(function(p) { p.classList.remove('active'); });
        var radarPane = document.getElementById('co-pane-radar');
        if (radarPane) radarPane.classList.add('active');
        loadInlineSkillTree();
        loadMetaPills();
    };

    window.__coSwitchToNormal = function() {
        var modeBtn = document.getElementById('dws-celestial-btn');
        if (modeBtn) {
            modeBtn.setAttribute('aria-pressed', 'false');
            modeBtn.title = '内观/天观切换';
            modeBtn.innerHTML = '<span class="dws-icon-token dws-icon-token--mode">🌳</span> 天观';
        }
        var tabs = document.getElementById('co-tabs');
        if (tabs) tabs.classList.remove('visible');
        var coTabs2 = document.getElementById('co-tabs');
        if (coTabs2) {
            coTabs2.querySelectorAll('.co-tab').forEach(function(t) { t.classList.remove('active'); });
            var chainsTab = coTabs2.querySelector('[data-pane="chains"]');
            if (chainsTab) chainsTab.classList.add('active');
        }
        document.querySelectorAll('#capability-overview .co-pane').forEach(function(p) { p.classList.remove('active'); });
        var chainsPane = document.getElementById('co-pane-chains');
        if (chainsPane) chainsPane.classList.add('active');
        // 关闭 hover 卡片
        var hc = document.getElementById('orrery-hover-card');
        if (hc) hc.style.display = 'none';
    };

    /* ── 改造4: 九链行点击 → flyTo + 行星详情卡片 ── */
    var CHAIN_NAMES_MAP = {
        intelligence:'智能链', trust:'信任链', cognitive:'认知链',
        governance:'治理链', evolution:'演化链', business:'业务链',
        observable:'可观测链', dev:'开发链', infra:'基础设施链'
    };
    var CHAIN_COLORS_MAP = {
        intelligence:'#f97316', trust:'#22c55e', cognitive:'#3b82f6',
        governance:'#f59e0b', evolution:'#a855f7', business:'#ec4899',
        observable:'#06b6d4', dev:'#eab308', infra:'#94a3b8'
    };

    /** 效率趋势符号/英文枚举 → 中文附注 */
    function zhEffTrend(t) {
        var s = String(t == null ? '' : t).trim();
        if (!s) return '';
        var low = s.toLowerCase();
        if (low === 'up' || s === '↑') return '↑升';
        if (low === 'down' || s === '↓') return '↓降';
        if (low === 'stable' || s === '→' || s === '—') return s === '—' ? '—' : '→稳';
        return s;
    }

    /** L1–L5 / 英文等级 → 中文展示 */
    function zhMaturityLevel(ml) {
        var s = String(ml == null ? '' : ml).trim();
        if (!s || s === '--') return '—';
        var up = s.toUpperCase();
        if (/^L[1-5]$/.test(up)) {
            var n = up.charAt(1);
            var cn = { '1': '一', '2': '二', '3': '三', '4': '四', '5': '五' }[n] || n;
            return '第' + cn + '级';
        }
        return s;
    }

    var _FALLBACK_KIND_ZH = {
        gate_rejected: '门禁拒绝',
        tool_error: '工具错误',
        mcp_error: 'MCP 错误',
        timeout: '超时',
        parse_error: '解析错误',
        unknown: '未分类',
        legacy: '历史遗留'
    };

    function zhFallbackKind(k) {
        var key = String(k || '');
        return _FALLBACK_KIND_ZH[key] || _FALLBACK_KIND_ZH[key.toLowerCase()] || key;
    }

    function zhExecPermission(v) {
        var k = String(v || '').toLowerCase();
        if (k === 'allow') return '允许';
        if (k === 'deny' || k === 'blocked') return '拒绝';
        if (k === 'read_only') return '只读';
        if (k === 'auto_pass') return '自动通过';
        if (!v || v === '--') return '—';
        return String(v);
    }

    function zhStabilityStatus(v) {
        var k = String(v || '').toLowerCase();
        if (k === 'pass' || k === 'ok') return '通过';
        if (k === 'warn') return '关注';
        if (k === 'fail') return '失败';
        if (!v || v === '--') return '—';
        return String(v);
    }

    var _MIRROR_ZH = {
        mirror_plain_cn: '素镜（中文）',
        mirror_opus_ccn: 'Opus 镜像',
        mirror_opus: 'Opus 镜像'
    };

    function zhMirrorLabel(raw) {
        var s = String(raw || '').trim();
        if (!s || s === '--') return '—';
        var low = s.toLowerCase();
        if (_MIRROR_ZH[low]) return _MIRROR_ZH[low];
        if (low.indexOf('plain_cn') >= 0) return '素镜（中文）';
        if (low.indexOf('opus') >= 0) return 'Opus 镜像';
        return s;
    }

    var _EMOTION_DIM_ZH = {
        urgency: '紧迫',
        curiosity: '好奇',
        commitment: '投入',
        fatigue: '疲劳',
        trust: '信任'
    };

    var _BIAS_MODE_ZH = {
        default: '默认',
        strict: '严格',
        relaxed: '宽松',
        balanced: '均衡'
    };

    function intelligenceStateTone(state) {
        if (state === '稳态') return { color:'#4ade80', bg:'rgba(74,222,128,0.12)', border:'rgba(74,222,128,0.35)' };
        if (state === '观察') return { color:'#fbbf24', bg:'rgba(251,191,36,0.12)', border:'rgba(251,191,36,0.35)' };
        if (state === '告警') return { color:'#f87171', bg:'rgba(248,113,113,0.12)', border:'rgba(248,113,113,0.35)' };
        return { color:'#94a3b8', bg:'rgba(148,163,184,0.12)', border:'rgba(148,163,184,0.3)' };
    }

    function hideIntelligencePatrol() {
        var patrol = document.getElementById('pdc-intelligence-patrol');
        if (patrol) patrol.style.display = 'none';
    }

    function setIntelligencePatrolLoading(message) {
        var patrol = document.getElementById('pdc-intelligence-patrol');
        var overview = document.getElementById('pdc-intel-overview');
        var chain = document.getElementById('pdc-intel-chain');
        var anchors = document.getElementById('pdc-intel-anchors');
        var actions = document.getElementById('pdc-intel-actions');
        var history = document.getElementById('pdc-intel-history');
        var updated = document.getElementById('pdc-intel-updated');
        var emotion = document.getElementById('pdc-intel-emotion');
        if (!patrol || !overview || !chain || !anchors || !actions || !history || !updated) return;
        patrol.style.display = 'block';
        overview.textContent = message || '加载中...';
        chain.innerHTML = '<div style="font-size:10px;color:#6b7280;">正在读取统一稳定性快照...</div>';
        if (emotion) emotion.innerHTML = '<div style="font-size:10px;color:#6b7280;">正在读取情感投影...</div>';
        anchors.innerHTML = '<div style="font-size:10px;color:#6b7280;">正在提炼主要风险...</div>';
        actions.innerHTML = '<div style="font-size:10px;color:#6b7280;">正在投影治理/记忆证据...</div>';
        history.innerHTML = '<div style="font-size:10px;color:#6b7280;">正在生成建议动作...</div>';
        updated.textContent = '--';
    }

    function stabilityTone(status) {
        if (status === 'pass' || status === 'allow') return { color:'#86efac', bg:'rgba(34,197,94,0.12)', border:'rgba(74,222,128,0.28)' };
        if (status === 'warn' || status === 'read_only') return { color:'#fcd34d', bg:'rgba(245,158,11,0.12)', border:'rgba(251,191,36,0.28)' };
        if (status === 'fail' || status === 'blocked') return { color:'#fca5a5', bg:'rgba(239,68,68,0.12)', border:'rgba(248,113,113,0.28)' };
        return { color:'#cbd5e1', bg:'rgba(148,163,184,0.12)', border:'rgba(148,163,184,0.28)' };
    }

    function formatStabilityTime(value) {
        if (!value) return '--';
        var date = new Date(value);
        if (isNaN(date.getTime())) return '--';
        return date.toLocaleTimeString('zh-CN', {hour:'2-digit', minute:'2-digit'});
    }

    function makeStabilityBadge(label, value, tone) {
        return '<span style="padding:2px 8px;border-radius:999px;font-size:10px;color:' + tone.color + ';background:' + tone.bg + ';border:1px solid ' + tone.border + ';">' +
            escapeHtml(label) + ' ' + escapeHtml(String(value || '--')) + '</span>';
    }

    function renderIntelligencePatrol(payload) {
        var patrol = document.getElementById('pdc-intelligence-patrol');
        var overview = document.getElementById('pdc-intel-overview');
        var chain = document.getElementById('pdc-intel-chain');
        var anchors = document.getElementById('pdc-intel-anchors');
        var actions = document.getElementById('pdc-intel-actions');
        var history = document.getElementById('pdc-intel-history');
        var updated = document.getElementById('pdc-intel-updated');
        if (!patrol || !overview || !chain || !anchors || !actions || !history || !updated) return;

        patrol.style.display = 'block';
        overview.textContent = payload.human_brief || payload.overview || '当前暂无执行稳定性摘要。';
        updated.textContent = formatStabilityTime(payload.updated_at);

        var statusTone = stabilityTone(payload.status);
        var permissionTone = stabilityTone(payload.exec_permission);
        var lockSummary = (payload.active_locks || []).length ? payload.active_locks.join(' / ') : '无';
        chain.innerHTML =
            '<div style="padding:8px 10px;border-radius:10px;background:rgba(15,23,42,0.6);border:1px solid rgba(148,163,184,0.12);">' +
                '<div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:6px;">' +
                    '<span style="font-size:11px;font-weight:600;color:#f8fafc;">执行稳定性统一视图</span>' +
                    '<span style="padding:2px 8px;border-radius:999px;font-size:10px;color:' + statusTone.color + ';background:' + statusTone.bg + ';border:1px solid ' + statusTone.border + ';">' + escapeHtml(zhStabilityStatus(payload.status)) + '</span>' +
                '</div>' +
                '<div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px;">' +
                    makeStabilityBadge('执行许可', zhExecPermission(payload.exec_permission), permissionTone) +
                    makeStabilityBadge('阻断', payload.blocked_count || 0, permissionTone) +
                    makeStabilityBadge('漂移', payload.drift_count || 0, statusTone) +
                    makeStabilityBadge('缺核', payload.missing_core || 0, stabilityTone((payload.missing_core || 0) > 0 ? 'warn' : 'pass')) +
                '</div>' +
                '<div style="display:grid;grid-template-columns:1fr 1fr;gap:6px;">' +
                    '<div style="padding:6px 8px;border-radius:8px;background:rgba(30,41,59,0.55);border:1px solid rgba(148,163,184,0.1);">' +
                        '<div style="font-size:9px;color:#94a3b8;margin-bottom:2px;">镜像</div>' +
                        '<div style="font-size:10px;color:#e2e8f0;line-height:1.5;">' + escapeHtml(zhMirrorLabel(payload.selected_mirror)) + '</div>' +
                    '</div>' +
                    '<div style="padding:6px 8px;border-radius:8px;background:rgba(30,41,59,0.55);border:1px solid rgba(148,163,184,0.1);">' +
                        '<div style="font-size:9px;color:#94a3b8;margin-bottom:2px;">来源</div>' +
                        '<div style="font-size:10px;color:#e2e8f0;line-height:1.5;">' + escapeHtml(payload.selected_mirror_source || '--') + '</div>' +
                    '</div>' +
                    '<div style="padding:6px 8px;border-radius:8px;background:rgba(30,41,59,0.55);border:1px solid rgba(148,163,184,0.1);grid-column:1 / -1;">' +
                        '<div style="font-size:9px;color:#94a3b8;margin-bottom:2px;">活动锁</div>' +
                        '<div style="font-size:10px;color:#e2e8f0;line-height:1.5;">' + escapeHtml(lockSummary) + '</div>' +
                    '</div>' +
                '</div>' +
            '</div>';

        var emotionEl = document.getElementById('pdc-intel-emotion');
        if (emotionEl) {
            var rg = payload.rollout_guard || {};
            var ee = payload.emotion_engine || {};
            var bias = ee.bias || {};
            var st = ee.state || {};
            var dims = st.dimensions && typeof st.dimensions === 'object' ? st.dimensions : {};
            var dimKeys = ['urgency', 'curiosity', 'commitment', 'fatigue', 'trust'];
            var dimParts = [];
            for (var di = 0; di < dimKeys.length; di++) {
                var dk = dimKeys[di];
                if (dims[dk] !== undefined && dims[dk] !== null) {
                    var dkl = (_EMOTION_DIM_ZH[dk] || dk) + ':' + Number(dims[dk]).toFixed(2);
                    dimParts.push(dkl);
                }
            }
            var tonOn = stabilityTone('pass');
            var tonOff = { color:'#94a3b8', bg:'rgba(148,163,184,0.12)', border:'rgba(148,163,184,0.28)' };
            function emotionPill(on, lbl) {
                return makeStabilityBadge(lbl, on ? '开' : '关', on ? tonOn : tonOff);
            }
            var le = ee.latest_event || {};
            var evtType = le.event_type ? String(le.event_type) : '';
            var biasModeRaw = String(bias.mode || '').toLowerCase();
            var biasModeZh = _BIAS_MODE_ZH[biasModeRaw] || (bias.mode || '--');
            emotionEl.innerHTML =
                '<div style="padding:8px 10px;border-radius:10px;background:rgba(15,23,42,0.6);border:1px solid rgba(244,114,182,0.15);">' +
                    '<div style="font-size:10px;font-weight:600;color:#f9a8d4;margin-bottom:6px;">灰度开关（治理策略）</div>' +
                    '<div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:8px;">' +
                        emotionPill(!!rg.emotion_bias_enabled, '偏置') +
                        emotionPill(!!rg.emotion_projection_enabled, '投影') +
                        emotionPill(!!rg.emotion_learning_enabled, '学习') +
                    '</div>' +
                    '<div style="font-size:9px;color:#94a3b8;margin-bottom:4px;">偏置模式</div>' +
                    '<div style="font-size:10px;color:#e2e8f0;margin-bottom:6px;">' + escapeHtml(biasModeZh) + '</div>' +
                    '<div style="font-size:9px;color:#94a3b8;margin-bottom:4px;">五维状态（快照）</div>' +
                    '<div style="font-size:10px;color:#e2e8f0;line-height:1.5;word-break:break-all;">' +
                        escapeHtml(dimParts.length ? dimParts.join(' · ') : '暂无维度数据') +
                    '</div>' +
                    (evtType ? '<div style="font-size:9px;color:#6b7280;margin-top:6px;">最近事件: ' + escapeHtml(evtType) + '</div>' : '') +
                '</div>';
        }

        anchors.innerHTML = '';
        (payload.top_risks || []).forEach(function(item) {
            var row = document.createElement('div');
            row.style.cssText = 'font-size:10px;line-height:1.6;color:#fca5a5;padding:6px 8px;border-radius:8px;background:rgba(127,29,29,0.12);border:1px solid rgba(248,113,113,0.15);';
            row.textContent = item;
            anchors.appendChild(row);
        });
        if (!anchors.children.length) anchors.innerHTML = '<div style="font-size:10px;color:#6b7280;">暂无显式风险锚点。</div>';

        actions.innerHTML = '';
        var evidence = payload.evidence || {};
        [
            { label: '治理', value: evidence.governance },
            { label: '巡检', value: evidence.patrol },
            { label: '短记忆', value: evidence.session_memory },
            { label: '跨会话', value: evidence.session_context },
            { label: '数据源', value: evidence.source }
        ].forEach(function(item) {
            if (!item.value) return;
            var row = document.createElement('div');
            row.style.cssText = 'font-size:10px;line-height:1.6;color:#d8b4fe;padding:6px 8px;border-radius:8px;background:rgba(88,28,135,0.12);border:1px solid rgba(192,132,252,0.18);';
            row.innerHTML = '<span style="color:#c4b5fd;">' + escapeHtml(item.label) + ':</span> ' + escapeHtml(String(item.value));
            actions.appendChild(row);
        });
        if (!actions.children.length) actions.innerHTML = '<div style="font-size:10px;color:#6b7280;">暂无证据投影。</div>';

        history.innerHTML = '';
        (payload.suggested_actions || []).forEach(function(item, idx) {
            var block = document.createElement('div');
            var tone = idx === 0
                ? 'color:#86efac;background:rgba(20,83,45,0.18);border:1px solid rgba(74,222,128,0.18);'
                : 'color:#c4b5fd;background:rgba(49,46,129,0.18);border:1px solid rgba(129,140,248,0.2);';
            block.style.cssText = 'padding:8px 10px;border-radius:10px;' + tone;
            block.innerHTML =
                '<div style="font-size:10px;font-weight:600;margin-bottom:6px;">' + escapeHtml(idx === 0 ? '优先动作' : '补充动作') + '</div>' +
                '<div style="font-size:10px;line-height:1.6;">' + escapeHtml(item) + '</div>';
            history.appendChild(block);
        });
        if (!history.children.length) history.innerHTML = '<div style="font-size:10px;color:#6b7280;">暂无建议动作。</div>';
    }

    function loadIntelligencePatrol() {
        setIntelligencePatrolLoading('执行稳定性聚合中...');
        fetch(apiBase + '/api/siqqis/execution-stability')
            .then(function(r) { return r.ok ? r.json() : Promise.reject(new Error('巡检接口不可用')); })
            .then(function(payload) { renderIntelligencePatrol(payload || {}); })
            .catch(function(err) {
                renderIntelligencePatrol({
                    human_brief: '执行稳定性巡检暂时不可用，当前无法读取统一稳定性快照。',
                    top_risks: [err && err.message ? err.message : '巡检加载失败'],
                    suggested_actions: ['检查 /api/siqqis/execution-stability 接口与 latest_check 数据源。']
                });
            });
    }

    // G4: KG 全球观测 — 在行星详情卡中注入知识图谱统计信息与一键下钻入口
    function loadKgObservation(chainId, chainName, scoreNum, planetData) {
        var kgStats = document.getElementById('pdc-kg-stats');
        var kgDive = document.getElementById('pdc-kg-dive');
        if (!kgStats) return;
        // 先渲染 DWS 本地数据占位（即时响应），然后异步拉取 KG 真实数据替换
        var moonCount = (planetData && planetData.moons) ? planetData.moons.length : 0;
        var fallbackNodes = moonCount + 1;
        var fallbackRate = Math.min(scoreNum, 100);
        var fc = fallbackRate >= 70 ? '#4ade80' : fallbackRate >= 40 ? '#f59e0b' : '#f87171';
        kgStats.innerHTML =
            '<div style="display:flex;justify-content:space-between;"><span>KG 节点数</span><span id="pdc-kg-node-count" style="color:' + fc + ';">' + fallbackNodes.toLocaleString() + '</span></div>' +
            '<div style="display:flex;justify-content:space-between;"><span>KG 边数</span><span id="pdc-kg-edge-count" style="color:' + fc + ';">--</span></div>' +
            '<div style="display:flex;justify-content:space-between;"><span>九可通过率</span><span id="pdc-kg-pass-rate" style="color:' + fc + ';">' + fallbackRate.toFixed(0) + '%</span></div>';
        // 异步获取 KG 真实数据：优先 read window.__kgLensProjection（orrery 已拉取），其次 fetch API
        function applyRealKgData(kd) {
            if (!kd || kd.status !== 'ok') return;
            var b = kd.basic || {};
            var g = kd.governance || {};
            var nc = b.node_count || 0;
            var ec = b.edge_count || 0;
            var pr = (typeof g.ninecan_pass_rate === 'number') ? g.ninecan_pass_rate * 100 : fallbackRate;
            var pc = pr >= 70 ? '#4ade80' : pr >= 40 ? '#f59e0b' : '#f87171';
            var elN = document.getElementById('pdc-kg-node-count');
            var elE = document.getElementById('pdc-kg-edge-count');
            var elR = document.getElementById('pdc-kg-pass-rate');
            if (elN) { elN.textContent = nc.toLocaleString(); elN.style.color = pc; }
            if (elE) { elE.textContent = ec.toLocaleString(); elE.style.color = pc; }
            if (elR) { elR.textContent = pr.toFixed(0) + '%'; elR.style.color = pc; }
        }
        var cached = window.__kgLensProjection;
        if (cached && cached.status === 'ok') {
            applyRealKgData(cached);
        } else {
            var apiBase = (window._apiOrigin ? window._apiOrigin() : '') + (window.API_BASE || '');
            var xhr = new XMLHttpRequest();
            xhr.open('GET', apiBase + '/api/siqqis/kg-lens-projection', true);
            xhr.timeout = 5000;
            xhr.onload = function() {
                if (xhr.status === 200) {
                    try { applyRealKgData(JSON.parse(xhr.responseText)); } catch(e) {}
                }
            };
            xhr.send();
        }
        if (kgDive) {
            kgDive.onclick = function(e) {
                e.stopPropagation();
                var params = [];
                if (chainId) params.push('focus=' + encodeURIComponent(chainId));
                window.location.href = '/settings/kg' + (params.length ? '?' + params.join('&') : '');
            };
        }
    }

    function showPlanetDetail(chainId, event) {
        if (window.__siqqis && window.__siqqis.focusChain) {
            // suppressCard=true：从UI卡片触发，不激活全页遮罩
            window.__siqqis.focusChain(chainId, true);
        }
        var card = document.getElementById('planet-detail-card');
        if (!card) return;
        var chainName = CHAIN_NAMES_MAP[chainId] || chainId;
        var chainColor = CHAIN_COLORS_MAP[chainId] || '#c4b5fd';
        var isIntelligence = chainId === 'intelligence';
        card.style.width = isIntelligence ? '420px' : '260px';
        card.style.maxWidth = isIntelligence ? '420px' : '260px';
        card.style.maxHeight = isIntelligence ? '72vh' : '';
        card.style.overflowY = isIntelligence ? 'auto' : 'visible';
        var pdcName = document.getElementById('pdc-name');
        if (pdcName) { pdcName.textContent = chainName; pdcName.style.color = chainColor; }
        var scoreEl = document.getElementById('cs-' + chainId);
        var scoreStr = scoreEl ? scoreEl.textContent : '--';
        var scoreNum = parseFloat(scoreStr) || 0;
        var pdcScore = document.getElementById('pdc-score');
        var pdcBar = document.getElementById('pdc-bar');
        if (pdcScore) { pdcScore.textContent = scoreStr; pdcScore.style.color = scoreNum >= 70 ? '#4ade80' : scoreNum >= 40 ? '#f59e0b' : '#f87171'; }
        if (pdcBar) { pdcBar.style.width = Math.min(scoreNum, 100) + '%'; pdcBar.style.background = scoreNum >= 70 ? '#4ade80' : scoreNum >= 40 ? '#f59e0b' : '#f87171'; }
        // 卫星药丸
        var moonList = document.getElementById('pdc-moon-list');
        if (moonList) {
            moonList.innerHTML = '';
            var planetData = null;
            if (window.__siqqis && window.__siqqis.getPlanets) {
                var planets = window.__siqqis.getPlanets();
                for (var pi = 0; pi < planets.length; pi++) {
                    if (planets[pi].chain === chainId) { planetData = planets[pi]; break; }
                }
            }
            if (planetData && planetData.moons && planetData.moons.length) {
                for (var mi = 0; mi < planetData.moons.length; mi++) {
                    var moon = planetData.moons[mi];
                    var moonNode = moon.node || {};
                    var mStatus = moonNode.status || 'vision';
                    var mColor = mStatus === 'mature' ? '#22c55e' : mStatus === 'emerging' ? '#f59e0b' : '#6b7280';
                    var mBg = mStatus === 'mature' ? 'rgba(34,197,94,0.15)' : mStatus === 'emerging' ? 'rgba(245,158,11,0.15)' : 'rgba(107,114,128,0.15)';
                    var mId = moonNode.id || ('moon_' + mi);
                    var mName = moonNode.name || ('卫星' + (mi + 1));
                    var pill = document.createElement('span');
                    pill.style.cssText = 'padding:2px 8px;border-radius:10px;font-size:10px;cursor:pointer;background:' + mBg + ';border:1px solid ' + mColor + ';color:' + mColor + ';';
                    pill.textContent = mName;
                    (function(mid) {
                        pill.onclick = function() {
                            if (window.__siqqis && window.__siqqis.focusMoonById) {
                                window.__siqqis.focusMoonById(mid);
                            }
                        };
                    })(mId);
                    moonList.appendChild(pill);
                }
            } else {
                moonList.innerHTML = '<span style="color:#6b7280;font-size:10px;">暂无卫星</span>';
            }
        }
        // G4: KG 全球观测 — 为行星详情卡注入知识图谱统计信息与一键下钻入口
        loadKgObservation(chainId, chainName, scoreNum, planetData);
        if (isIntelligence) {
            loadIntelligencePatrol();
        } else {
            hideIntelligencePatrol();
        }
        // 固定在能力总览卡片右侧，不随鼠标漂移
        var coEl = document.getElementById('capability-overview');
        var coRect = coEl ? coEl.getBoundingClientRect() : null;
        var ex, ey;
        var estimateWidth = isIntelligence ? 428 : 265;
        var estimateHeight = isIntelligence ? 520 : 240;
        if (coRect) {
            ex = coRect.right + 8;
            ey = coRect.top;
            // 右侧溢出则改到左侧
            if (ex + estimateWidth > window.innerWidth) ex = coRect.left - estimateWidth - 8;
            // 垂直溢出修正
            if (ey + estimateHeight > window.innerHeight) ey = window.innerHeight - estimateHeight - 8;
            if (ey < 8) ey = 8;
        } else {
            ex = event.clientX + 12;
            ey = event.clientY + 12;
        }
        card.style.left = ex + 'px'; card.style.top = ey + 'px'; card.style.display = 'block';
    }

    document.querySelectorAll('.co-chain-row[data-chain]').forEach(function(row) {
        row.addEventListener('click', function(e) {
            var chain = this.dataset.chain;
            if (chain) showPlanetDetail(chain, e);
        });
    });

    /* ── 改造3: 跨链桥 focusBridge ── */
    var BRIDGE_META_HTML = {
        trust_gate:        { name:'信任门禁', from:'trust',       to:'governance'  },
        audit_trail:       { name:'审计追踪', from:'observable',  to:'governance'  },
        governance_eval:   { name:'治理评估', from:'governance',  to:'evolution'   },
        evolution_drive:   { name:'演化驱动', from:'evolution',   to:'dev'         },
        business_feedback: { name:'业务反馈', from:'business',    to:'cognitive'   },
        cognitive_sync:    { name:'认知同步', from:'cognitive',   to:'intelligence'}
    };

    function focusBridge(bridgeId, event) {
        var meta = BRIDGE_META_HTML[bridgeId];
        if (!meta) return;
        // 3D flyTo（通过 __siqqis.focusBridge 处理）
        if (window.__siqqis && window.__siqqis.focusBridge) {
            window.__siqqis.focusBridge(bridgeId);
        }
        var card = document.getElementById('bridge-detail-card');
        if (!card) return;
        var bdcName = document.getElementById('bdc-name');
        if (bdcName) bdcName.textContent = meta.name;
        var bdcConn = document.getElementById('bdc-connection');
        if (bdcConn) bdcConn.textContent = (CHAIN_NAMES_MAP[meta.from] || meta.from) + ' → ' + (CHAIN_NAMES_MAP[meta.to] || meta.to);
        var scoreEl = document.getElementById('bs-' + bridgeId);
        var scoreStr = scoreEl ? scoreEl.textContent : '--';
        var scoreNum = parseFloat(scoreStr) || 0;
        var bdcScore = document.getElementById('bdc-score');
        if (bdcScore) { bdcScore.textContent = scoreStr; bdcScore.style.color = scoreNum >= 70 ? '#4ade80' : scoreNum >= 40 ? '#f59e0b' : '#f87171'; }
        var barColor = scoreNum >= 70 ? '#4ade80' : scoreNum >= 40 ? '#f59e0b' : '#f87171';
        var bdcBar = document.getElementById('bdc-bar');
        if (bdcBar) { bdcBar.style.width = Math.min(scoreNum, 100) + '%'; bdcBar.style.background = barColor; }
        var bdcTime = document.getElementById('bdc-time');
        if (bdcTime) bdcTime.textContent = new Date().toLocaleTimeString('zh-CN', {hour:'2-digit', minute:'2-digit'});
        var bdcStatus = document.getElementById('bdc-status');
        if (bdcStatus) {
            var sLabel = scoreNum >= 70 ? '健康' : scoreNum >= 40 ? '告警' : '异常';
            bdcStatus.textContent = sLabel;
            bdcStatus.style.cssText = 'padding:2px 8px;border-radius:10px;font-size:10px;color:' + barColor + ';border:1px solid ' + barColor + ';background:rgba(0,0,0,0.2);';
        }
        document.getElementById('bdc-alert').style.display = 'none';
        var ex = event.clientX + 12, ey = event.clientY + 12;
        if (ex + 200 > window.innerWidth) ex = event.clientX - 212;
        if (ey + 200 > window.innerHeight) ey = event.clientY - 212;
        card.style.left = ex + 'px'; card.style.top = ey + 'px'; card.style.display = 'block';
    }

    /* ── 效率仪表加载（记分附注与守护进程巡检语义分离；依据进浮层不占行高） ── */
    var __kfEffToggleBound = false;
    function __bindKfEffFallbackToggle() {
        if (__kfEffToggleBound) return;
        var btn = document.getElementById('kf-eff-fallback-toggle');
        var pop = document.getElementById('kf-eff-fallback-popover');
        var card = pop ? pop.querySelector('.kf-eff-fallback-popover-card') : null;
        var body = document.getElementById('kf-eff-fallback-popover-body');
        var backdrop = pop ? pop.querySelector('.kf-eff-fallback-popover-backdrop') : null;
        var closeBtn = document.getElementById('kf-eff-popover-close');
        if (!btn || !pop || !card || !body) return;
        __kfEffToggleBound = true;
        function closePop() {
            pop.hidden = true;
            pop.setAttribute('aria-hidden', 'true');
            btn.setAttribute('aria-expanded', 'false');
            btn.textContent = '展开记分依据 ▾';
        }
        function openPop() {
            body.innerHTML = window.__kfEffPopoverHtml || '<div style="color:#64748b;">暂无明细</div>';
            var feed = document.getElementById('dws-kernel-feed');
            var fr = feed ? feed.getBoundingClientRect() : { top: 8, left: 8, right: 8 };
            var margin = 10;
            var desiredW = Math.min(420, window.innerWidth - 16);
            var left = fr.right + margin;
            if (left + desiredW > window.innerWidth - 8) {
                left = Math.max(8, fr.left - desiredW - margin);
            }
            if (left < 8 || left + desiredW > window.innerWidth - 4) {
                left = 8;
                desiredW = Math.min(420, window.innerWidth - 16);
            }
            var top = Math.max(8, fr.top);
            var maxH = Math.min(480, window.innerHeight - top - 12);
            card.style.width = desiredW + 'px';
            card.style.left = left + 'px';
            card.style.top = top + 'px';
            card.style.maxHeight = maxH + 'px';
            pop.hidden = false;
            pop.setAttribute('aria-hidden', 'false');
            btn.setAttribute('aria-expanded', 'true');
            btn.textContent = '收起记分依据 ▴';
        }
        btn.addEventListener('click', function (e) {
            e.stopPropagation();
            if (pop.hidden) openPop(); else closePop();
        });
        if (backdrop) {
            backdrop.addEventListener('click', closePop);
        }
        if (closeBtn) {
            closeBtn.addEventListener('click', closePop);
        }
        document.addEventListener('keydown', function (ev) {
            if (ev.key === 'Escape' && pop && !pop.hidden) closePop();
        });
    }
    function __buildEfficiencyFallbackDetailHtml(d, summaryPlain) {
        var parts = [];
        if (summaryPlain && String(summaryPlain).trim()) {
            parts.push('<div style="margin-bottom:10px;padding:6px 8px;border-radius:8px;background:rgba(30,41,59,0.5);border:1px solid rgba(148,163,184,0.12);color:#e2e8f0;font-size:10px;line-height:1.5;">' +
                escapeHtml(String(summaryPlain).trim()) + '</div>');
        }
        var fb = d.moe_fallback_breakdown;
        if (fb && typeof fb === 'object') {
            var total = fb.fallback_total != null ? fb.fallback_total : 0;
            var byk = fb.by_kind || {};
            var keys = Object.keys(byk);
            if (total > 0 || keys.length || fb.legacy_unlabeled) {
                parts.push('<div style="margin-bottom:6px;color:#cbd5e1;font-weight:600;">7日兜底读入（工程明细）</div>');
                if (total > 0) {
                    parts.push('<div>合计 <b>' + escapeHtml(String(total)) + '</b> 次</div>');
                }
                for (var i = 0; i < keys.length; i++) {
                    var k = keys[i];
                    var kzh = zhFallbackKind(k);
                    parts.push('<div>分项「' + escapeHtml(kzh) + '」：' + escapeHtml(String(byk[k])) + '</div>');
                }
                if (fb.legacy_unlabeled) {
                    parts.push('<div>历史未标注字段行：<b>' + escapeHtml(String(fb.legacy_unlabeled)) + '</b></div>');
                }
            }
        }
        if (d.scoring_notes && Array.isArray(d.scoring_notes) && d.scoring_notes.length) {
            parts.push('<div style="margin-top:8px;color:#cbd5e1;font-weight:600;">记分背景说明</div>');
            for (var j = 0; j < d.scoring_notes.length; j++) {
                parts.push('<div style="margin-top:2px;">· ' + escapeHtml(String(d.scoring_notes[j])) + '</div>');
            }
        }
        return parts.length ? parts.join('') : '<div style="color:#64748b;">暂无明细</div>';
    }
    function loadEfficiency() {
        fetch(apiBase + '/api/siqqis/efficiency').then(function(r) { return r.json(); }).then(function(d) {
            var eOverall = document.getElementById('kf-e-overall');
            var eTrend = document.getElementById('kf-e-trend');
            var eCost = document.getElementById('kf-e-cost');
            var eSpeed = document.getElementById('kf-e-speed');
            var eQuality = document.getElementById('kf-e-quality');
            var eMaturity = document.getElementById('kf-e-maturity');
            if (eOverall) {
                var ov = d.overall || 0;
                eOverall.textContent = ov;
                eOverall.style.color = ov >= 80 ? '#4ade80' : ov >= 60 ? '#f59e0b' : '#f87171';
            }
            if (eTrend) eTrend.textContent = zhEffTrend(d.trend);
            if (eCost) {
                var ci = d.cost_index || 0;
                eCost.textContent = ci;
                eCost.style.color = ci >= 80 ? '#4ade80' : ci >= 60 ? '#06b6d4' : '#f87171';
            }
            if (eSpeed) {
                var si = d.speed_index;
                if (si === undefined || si === null || si === '') {
                    eSpeed.textContent = '--';
                    eSpeed.style.color = '#64748b';
                } else {
                    var sn = parseFloat(si);
                    eSpeed.textContent = sn;
                    eSpeed.style.color = sn >= 80 ? '#4ade80' : sn >= 60 ? '#38bdf8' : '#f87171';
                }
            }
            if (eQuality) {
                var qi = d.quality_index || 0;
                eQuality.textContent = qi;
                eQuality.style.color = qi >= 80 ? '#4ade80' : qi >= 60 ? '#f59e0b' : '#f87171';
            }
            if (eMaturity) eMaturity.textContent = zhMaturityLevel(d.maturity_level || '--');

            var l0EffVal = document.getElementById('kf-l0-eff-val');
            var l0Trend = document.getElementById('kf-l0-trend');
            if (l0EffVal && eOverall) {
                l0EffVal.textContent = eOverall.textContent;
                l0EffVal.style.color = eOverall.style.color || '';
            }
            if (l0Trend && eTrend) {
                l0Trend.textContent = eTrend.textContent ? String(eTrend.textContent).trim() : '';
            }

            // 兼容 sink：#kf-e-overall-hero / -trend 已降级为隐藏锚点（效率综合已回归 L0 #kf-e-overall）
            // 同步写入仅为了给旧契约/外部查询提供一致快照 · 无视觉效果
            var heroVal = document.getElementById('kf-e-overall-hero');
            var heroTrend = document.getElementById('kf-e-overall-hero-trend');
            if (heroVal && eOverall) heroVal.textContent = eOverall.textContent;
            if (heroTrend && eTrend) heroTrend.textContent = eTrend.textContent ? String(eTrend.textContent).trim() : '';

            var annex = document.getElementById('kf-eff-annex');
            var l1 = document.getElementById('kf-eff-fallback-l1');
            var pillsEl = document.getElementById('kf-eff-pills');
            var toggle = document.getElementById('kf-eff-fallback-toggle');
            var detail = document.getElementById('kf-eff-fallback-detail');
            var nextAction = document.getElementById('kf-eff-next-action');
            var nextTitle = document.getElementById('kf-eff-next-title');
            var nextMeta = document.getElementById('kf-eff-next-meta');
            var topAction = d.top_next_action || (Array.isArray(d.adoption_queue) && d.adoption_queue.length ? d.adoption_queue[0] : null);
            var hasNextAction = !!(topAction && (topAction.label || topAction.id));
            var hasDetail = !!d.efficiency_fallback_has_detail;
            var summary = (d.efficiency_fallback_summary && String(d.efficiency_fallback_summary).trim())
                ? String(d.efficiency_fallback_summary).trim()
                : '';
            if (!hasDetail && !summary) {
                var fb0 = d.moe_fallback_breakdown;
                var n0 = d.scoring_notes && Array.isArray(d.scoring_notes) && d.scoring_notes.length;
                if (fb0 || n0) {
                    hasDetail = true;
                    if (!summary) {
                        var t0 = fb0 && fb0.fallback_total != null ? Number(fb0.fallback_total) : 0;
                        if (t0 > 0) {
                            summary = '近7日存在路由兜底读入 ' + t0 + ' 次，仅供趋势观察，不单独构成执行阻断。';
                        } else {
                            summary = '效率记分含背景或分项归因（观察口径），展开可看依据。';
                        }
                    }
                }
            }
            if (nextAction) {
                if (hasNextAction) {
                    nextAction.hidden = false;
                    if (nextTitle) nextTitle.textContent = String(topAction.label || topAction.id || '待执行');
                    if (nextMeta) {
                        var metaParts = [];
                        if (topAction.priority) metaParts.push(String(topAction.priority));
                        if (topAction.owner) metaParts.push('专工 ' + String(topAction.owner));
                        if (topAction.metric) metaParts.push(String(topAction.metric));
                        nextMeta.textContent = metaParts.join(' · ');
                    }
                    nextAction.title = topAction.why || topAction.adopt_command || '';
                } else {
                    nextAction.hidden = true;
                    if (nextTitle) nextTitle.textContent = '--';
                    if (nextMeta) nextMeta.textContent = '--';
                    nextAction.title = '';
                }
            }
            if (annex && l1) {
                if (!hasDetail && !summary && !hasNextAction) {
                    annex.style.display = 'none';
                    l1.textContent = '';
                    if (pillsEl) pillsEl.innerHTML = '';
                    if (detail) { detail.innerHTML = ''; detail.hidden = true; }
                    if (toggle) { toggle.style.display = 'none'; }
                    window.__kfEffPopoverHtml = '';
                } else {
                    annex.style.display = 'block';
                    l1.textContent = '';
                    var fb1 = d.moe_fallback_breakdown || {};
                    var fbn = fb1.fallback_total != null ? Number(fb1.fallback_total) : 0;
                    var hasNotes = d.scoring_notes && Array.isArray(d.scoring_notes) && d.scoring_notes.length;
                    var pillsH = hasNextAction ? obsPillHtml('行动队列 ' + ((d.adoption_queue && d.adoption_queue.length) || 1) + ' 项', 'watch') : '';
                    pillsH += obsPillHtml('近7日兜底 ' + fbn + ' 次', fbn > 0 ? 'watch' : 'ok');
                    if (hasNotes) pillsH += obsPillHtml('背景', 'muted');
                    if (summary) pillsH += obsPillHtml('摘要', 'muted', summary);
                    if (pillsEl) pillsEl.innerHTML = pillsH;
                    if (detail) {
                        detail.innerHTML = __buildEfficiencyFallbackDetailHtml(d, summary);
                        detail.hidden = true;
                    }
                    window.__kfEffPopoverHtml = __buildEfficiencyFallbackDetailHtml(d, summary);
                    if (toggle) {
                        toggle.style.display = (hasDetail || summary) ? 'inline-block' : 'none';
                        toggle.setAttribute('aria-expanded', 'false');
                        toggle.textContent = '展开记分依据 ▾';
                    }
                    var pop0 = document.getElementById('kf-eff-fallback-popover');
                    if (pop0 && !pop0.hidden) {
                        var body0 = document.getElementById('kf-eff-fallback-popover-body');
                        if (body0) body0.innerHTML = window.__kfEffPopoverHtml || '';
                    }
                    __bindKfEffFallbackToggle();
                }
            }
        }).catch(function() {});
    }
    setTimeout(loadEfficiency, 2500);
    setInterval(loadEfficiency, 120000);

    /* ── §5.5 阶段1：hash → 切 Tab + scrollIntoView（系统管理九页深链） ── */
    function dwsNavigateFromHash() {
        var raw = (window.location.hash || '').replace(/^#/, '');
        if (!raw) return;
        var el = document.getElementById(raw);
        if (!el) return;
        var inRadar = el.closest && el.closest('#co-pane-radar');
        var inChains = el.closest && el.closest('#co-pane-chains');
        var coTabs = document.getElementById('co-tabs');
        if (inRadar && coTabs) {
            coTabs.querySelectorAll('.co-tab').forEach(function(t) { t.classList.remove('active'); });
            var rt = coTabs.querySelector('[data-pane="radar"]');
            if (rt) rt.classList.add('active');
            document.querySelectorAll('#capability-overview .co-pane').forEach(function(p) { p.classList.remove('active'); });
            var rp = document.getElementById('co-pane-radar');
            if (rp) rp.classList.add('active');
            loadInlineSkillTree();
            loadMetaPills();
        } else if (inChains && coTabs) {
            coTabs.querySelectorAll('.co-tab').forEach(function(t) { t.classList.remove('active'); });
            var ct = coTabs.querySelector('[data-pane="chains"]');
            if (ct) ct.classList.add('active');
            document.querySelectorAll('#capability-overview .co-pane').forEach(function(p) { p.classList.remove('active'); });
            var cp = document.getElementById('co-pane-chains');
            if (cp) cp.classList.add('active');
        }
        setTimeout(function() {
            try { el.scrollIntoView({ behavior: 'smooth', block: 'nearest' }); } catch (e2) {}
        }, 400);
    }

    // DWS-FIX-2026-05-11: 本脚本通过 loadScript() 动态注入，DOMContentLoaded 早已触发。
    // 改用 readyState 双分支（PATTERN-2 · dynamic-template-lifecycle.mdc）。
    function __initDwsCapNav() {
        setTimeout(dwsNavigateFromHash, 200);
        var nbtn = document.getElementById('dws-north-evidence-toggle');
        var npanel = document.getElementById('dws-north-evidence');
        if (nbtn && npanel) {
            nbtn.addEventListener('click', function () {
                var open = npanel.hidden;
                npanel.hidden = !open;
                nbtn.setAttribute('aria-expanded', open ? 'true' : 'false');
                nbtn.textContent = open ? '说明与证据 ▴' : '说明与证据 ▾';
            });
        }
    }
    // 初始数据注入 — SWR 0ms 首显（内联 DOM 操作，不依赖额外 helper 函数）
    (function () {
        var swr = window.__DWS_SWR;
        if (!swr || !swr.has) return;
        var sit = swr.get('situation');
        if (sit) {
            var pd = document.getElementById('meta-pills');
            if (pd) {
                var live = sit.orrery_live || {};
                var govScore = live.governanceScore !== undefined ? live.governanceScore : ((sit.governance || {}).score || '--');
                var avg711 = live.health711 !== undefined ? live.health711 : ((sit['711_maturity'] || {}).avg_pct || '--');
                var pct = parseFloat(avg711) || 0;
                var level = pct >= 90 ? 'L5' : pct >= 80 ? 'L4' : pct >= 70 ? 'L3' : pct >= 50 ? 'L2' : 'L1';
                pd.innerHTML =
                    '<span style="padding:3px 10px;border-radius:10px;font-size:10px;background:rgba(245,158,11,0.15);border:1px solid rgba(245,158,11,0.4);color:#fbbf24;">治理 ' + govScore + '</span>' +
                    '<span style="padding:3px 10px;border-radius:10px;font-size:10px;background:rgba(139,92,246,0.15);border:1px solid rgba(139,92,246,0.4);color:#c4b5fd;">七自均分 ' + avg711 + '%</span>' +
                    '<span style="padding:3px 10px;border-radius:10px;font-size:10px;background:rgba(59,130,246,0.15);border:1px solid rgba(59,130,246,0.4);color:#93c5fd;">' + level + '·成熟</span>';
            }
        }
        var ef = swr.get('efficiency');
        if (ef) {
            var eOverall = document.getElementById('kf-e-overall');
            var eTrend = document.getElementById('kf-e-trend');
            var eCost = document.getElementById('kf-e-cost');
            var eSpeed = document.getElementById('kf-e-speed');
            var eQuality = document.getElementById('kf-e-quality');
            var eMaturity = document.getElementById('kf-e-maturity');
            if (eOverall) { var ov = ef.overall || 0; eOverall.textContent = ov; eOverall.style.color = ov >= 80 ? '#4ade80' : ov >= 60 ? '#f59e0b' : '#f87171'; }
            if (eTrend) eTrend.textContent = ef.trend === 'improving' ? '↑ 提升' : ef.trend === 'declining' ? '↓ 下降' : '→ 持平';
            if (eCost) { var ci = ef.cost_index || 0; eCost.textContent = ci; eCost.style.color = ci >= 80 ? '#4ade80' : ci >= 60 ? '#06b6d4' : '#f87171'; }
            if (eSpeed) { var si = ef.speed_index; if (si !== undefined && si !== null && si !== '') { eSpeed.textContent = si; eSpeed.style.color = si >= 80 ? '#4ade80' : si >= 60 ? '#06b6d4' : '#f87171'; } }
            if (eQuality) { var qi = ef.quality_index; if (qi !== undefined && qi !== null && qi !== '') { eQuality.textContent = qi; eQuality.style.color = qi >= 80 ? '#4ade80' : qi >= 60 ? '#f59e0b' : '#f87171'; } }
            if (eMaturity) { var av = ef.maturity_avg; eMaturity.textContent = av !== undefined && av !== null ? av + '%' : '--'; }
        }
    })();

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', __initDwsCapNav);
    } else {
        __initDwsCapNav();
    }
    window.addEventListener('hashchange', dwsNavigateFromHash);
})();
