// === block 1 ===

(function() {
    function getCapabilityHostIdByTab(tabId) {
        var map = {
            dazhi: 'capability-observability-dazhi',
            dispatch: 'capability-observability-dispatch',
            director: 'capability-observability-director',
            plumber: 'capability-observability-plumber',
            creative: 'capability-observability-creative_assistant'
        };
        return map[tabId] || '';
    }

    function focusCapabilityCard(tabId) {
        var hostId = getCapabilityHostIdByTab(tabId);
        if (!hostId) return;
        var host = document.getElementById(hostId);
        if (!host) return;
        host.scrollIntoView({ behavior: 'smooth', block: 'center' });
        host.classList.remove('capability-focus-glow');
        void host.offsetWidth;
        host.classList.add('capability-focus-glow');
        window.clearTimeout(host.__capabilityFocusTimer);
        host.__capabilityFocusTimer = window.setTimeout(function() {
            host.classList.remove('capability-focus-glow');
        }, 2200);
    }

    function activatePropertyTab(tabId, syncHash) {
        var tabs = document.getElementById('property-tabs');
        if (!tabs || !tabId) return;
        var targetTab = tabs.querySelector('.property-tab[data-tab="' + tabId + '"]');
        if (!targetTab) return;
        tabs.querySelectorAll('.property-tab').forEach(function(x) { x.classList.remove('active'); });
        document.querySelectorAll('.property-tab-panel').forEach(function(p) { p.classList.remove('active'); });
        targetTab.classList.add('active');
        var panel = document.getElementById('panel-' + tabId);
        if (panel) panel.classList.add('active');
        if (syncHash) {
            if (window.location.hash !== '#' + tabId) {
                window.location.hash = tabId;
            }
        }
    }

    window.__activateMonitorDazhiTab = activatePropertyTab;
    window.__focusMonitorDazhiCapability = focusCapabilityCard;
    var tabs = document.getElementById('property-tabs');
    if (tabs) {
        tabs.querySelectorAll('.property-tab').forEach(function(tab) {
            tab.addEventListener('click', function() {
                var t = this.getAttribute('data-tab');
                activatePropertyTab(t, true);
            });
        });
    }
})();

// === block 2 ===

(function() {
    function isLlmType(st) {
        if (!st) return false;
        var s = (st + '').toLowerCase();
        return s === 'llm' || s === 'chat' || s === 'doubao' || s === 'claude' || s === 'gemini' || s === 'openai';
    }
    function loadApiConfigSelect(selId) {
        var sel = document.getElementById(selId);
        if (!sel) return Promise.resolve();
        return fetch('/api/gateway/config/list').then(function(r) { return r.json(); }).then(function(data) {
            var configs = data.configs || data.items || data || [];
            sel.innerHTML = '<option value="">-- 未选择（使用默认） --</option>';
            if (Array.isArray(configs)) {
                configs.forEach(function(cfg) {
                    if (cfg.is_active === false) return;
                    if (!isLlmType(cfg.service_type)) return;
                    var o = document.createElement('option');
                    o.value = cfg.id || cfg.config_id || '';
                    o.textContent = (cfg.name || cfg.id || '') + (cfg.service_type ? ' (' + cfg.service_type + ')' : '');
                    sel.appendChild(o);
                });
            }
            return data;
        }).catch(function() { sel.innerHTML = '<option value="">-- 加载失败 --</option>'; });
    }
    function setSelectValue(selId, value) {
        var sel = document.getElementById(selId);
        if (!sel || !value) return;
        var found = Array.from(sel.options).find(function(opt) { return opt.value === value; });
        if (found) sel.value = value;
    }

    // --- 塔台：Skill 开关（与大致一致）---
    var DISPATCH_SKILL_IDS = ['persona_chitchat','persona_agent_evaluation','persona_agent_bicker','persona_agent_gossip'];
    var DISPATCH_SKILL_LABELS = { persona_chitchat: '闲聊', persona_agent_evaluation: '评价他智能体', persona_agent_bicker: '拌嘴', persona_agent_gossip: '八卦' };
    function renderDispatchSkills(skills) {
        var el = document.getElementById('dispatch-skills');
        if (!el) return;
        el.innerHTML = '';
        DISPATCH_SKILL_IDS.forEach(function(sid) {
            var enabled = (skills && skills[sid] !== undefined) ? !!skills[sid] : true;
            var row = document.createElement('div');
            row.className = 'dazhi-skill-row';
            row.innerHTML = '<span>' + (DISPATCH_SKILL_LABELS[sid] || sid) + '</span><div class="dazhi-toggle' + (enabled ? ' on' : '') + '" data-skill="' + sid + '"></div>';
            el.appendChild(row);
        });
        el.querySelectorAll('.dazhi-toggle').forEach(function(t) {
            t.addEventListener('click', function() {
                var sid = this.dataset.skill;
                if (sid) this.classList.toggle('on');
            });
        });
    }
    function getDispatchSkillsFromDom() {
        var out = {};
        document.querySelectorAll('#dispatch-skills .dazhi-toggle[data-skill]').forEach(function(t) { out[t.dataset.skill] = t.classList.contains('on'); });
        return out;
    }

    // --- 塔台：load / save ---
    function loadDispatchConfig() {
        fetch('/api/dazhi/dispatch/config').then(function(r) { return r.ok ? r.json() : null; }).then(function(c) {
            if (!c) return;
            var id = function(x) { return document.getElementById(x); };
            if (id('dispatch-persona')) id('dispatch-persona').value = c.persona || '';
            if (id('dispatch-template-prompt')) id('dispatch-template-prompt').value = c.template_prompt || '';
            renderDispatchSkills(c.skills || {});
            var mp = c.memory_policy || {};
            if (id('dispatch-short-rounds')) id('dispatch-short-rounds').value = mp.short_retention_rounds || 20;
            if (id('dispatch-short-days')) id('dispatch-short-days').value = mp.short_retention_days || 1;
            if (id('dispatch-long-days')) id('dispatch-long-days').value = mp.long_retention_days || 365;
            if (id('dispatch-whitelist')) id('dispatch-whitelist').value = (c.navigate_whitelist || []).join('\n');
            setSelectValue('dispatch-api-config', (c.api_config_id || '').trim());
            var llm = c.llm_params || {};
            if (id('dispatch-llm-temperature')) id('dispatch-llm-temperature').value = String(llm.temperature !== undefined ? llm.temperature : 0.7);
            if (id('dispatch-llm-max-tokens')) id('dispatch-llm-max-tokens').value = String(llm.max_tokens !== undefined ? llm.max_tokens : 2048);
            if (id('dispatch-llm-top-p')) id('dispatch-llm-top-p').value = String(llm.top_p !== undefined ? llm.top_p : 0.9);
            if (id('dispatch-llm-reasoning')) id('dispatch-llm-reasoning').value = String(llm.reasoning_effort || '');
            if (id('dispatch-llm-stream')) id('dispatch-llm-stream').value = llm.stream ? 'true' : 'false';
        }).catch(function() {});
    }
    function onDispatchTab() {
        loadApiConfigSelect('dispatch-api-config').then(function() { loadDispatchConfig(); });
    }
    var tabs = document.getElementById('property-tabs');
    if (tabs) {
        tabs.querySelectorAll('.property-tab').forEach(function(tab) {
            if (tab.getAttribute('data-tab') === 'dispatch') tab.addEventListener('click', onDispatchTab);
        });
    }
    var dispatchSave = document.getElementById('dispatch-save-btn');
    if (dispatchSave) {
        dispatchSave.addEventListener('click', function() {
            var id = function(x) { return document.getElementById(x); };
            var payload = {
                persona: (id('dispatch-persona') || {}).value || '',
                template_prompt: (id('dispatch-template-prompt') || {}).value || '',
                skills: getDispatchSkillsFromDom(),
                memory_policy: {
                    short_retention_rounds: parseInt((id('dispatch-short-rounds') || {}).value, 10) || 20,
                    short_retention_days: parseInt((id('dispatch-short-days') || {}).value, 10) || 1,
                    long_retention_days: parseInt((id('dispatch-long-days') || {}).value, 10) || 365
                },
                navigate_whitelist: (id('dispatch-whitelist') && id('dispatch-whitelist').value) ? id('dispatch-whitelist').value.split('\n').map(function(s) { return s.trim(); }).filter(Boolean) : [],
                api_config_id: (id('dispatch-api-config') && id('dispatch-api-config').value) ? id('dispatch-api-config').value.trim() : '',
                llm_params: {
                    temperature: parseFloat((id('dispatch-llm-temperature') || {}).value || 0.7) || 0.7,
                    max_tokens: parseInt((id('dispatch-llm-max-tokens') || {}).value, 10) || 2048,
                    top_p: parseFloat((id('dispatch-llm-top-p') || {}).value || 0.9) || 0.9,
                    reasoning_effort: (id('dispatch-llm-reasoning') && id('dispatch-llm-reasoning').value) ? id('dispatch-llm-reasoning').value : '',
                    stream: (id('dispatch-llm-stream') && id('dispatch-llm-stream').value === 'true')
                }
            };
            fetch('/api/dazhi/dispatch/config', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) })
                .then(function(r) { if (r.ok) wuyeAlert('塔台配置已保存'); else wuyeAlert('保存失败', 'error'); })
                .catch(function() { wuyeAlert('保存失败', 'error'); });
        });
    }

    // --- 导演：Skill 开关（与大致一致）---
    var DIRECTOR_SKILL_IDS = ['persona_chitchat','persona_artistic_defense','persona_direct_command','persona_agent_evaluation','persona_agent_bicker','persona_agent_gossip'];
    var DIRECTOR_SKILL_LABELS = { persona_chitchat: '闲聊', persona_artistic_defense: '艺术狡辩', persona_direct_command: '直接指令', persona_agent_evaluation: '评价他智能体', persona_agent_bicker: '拌嘴', persona_agent_gossip: '八卦' };
    function renderDirectorSkills(skills) {
        var el = document.getElementById('director-skills');
        if (!el) return;
        el.innerHTML = '';
        DIRECTOR_SKILL_IDS.forEach(function(sid) {
            var enabled = (skills && skills[sid] !== undefined) ? !!skills[sid] : true;
            var row = document.createElement('div');
            row.className = 'dazhi-skill-row';
            row.innerHTML = '<span>' + (DIRECTOR_SKILL_LABELS[sid] || sid) + '</span><div class="dazhi-toggle' + (enabled ? ' on' : '') + '" data-skill="' + sid + '"></div>';
            el.appendChild(row);
        });
        el.querySelectorAll('.dazhi-toggle').forEach(function(t) {
            t.addEventListener('click', function() {
                var sid = this.dataset.skill;
                if (sid) this.classList.toggle('on');
            });
        });
    }
    function getDirectorSkillsFromDom() {
        var out = {};
        document.querySelectorAll('#director-skills .dazhi-toggle[data-skill]').forEach(function(t) { out[t.dataset.skill] = t.classList.contains('on'); });
        return out;
    }

    // --- 导演：load / save（全字段）---
    function loadDirectorConfig() {
        fetch('/api/director/config').then(function(r) { return r.ok ? r.json() : null; }).then(function(c) {
            if (!c) return;
            var id = function(x) { return document.getElementById(x); };
            if (id('director-persona')) id('director-persona').value = c.persona || '';
            if (id('director-template-prompt')) id('director-template-prompt').value = c.template_prompt || '';
            renderDirectorSkills(c.skills || {});
            var mp = c.memory_policy || {};
            if (id('director-short-rounds')) id('director-short-rounds').value = mp.short_retention_rounds || 20;
            if (id('director-short-days')) id('director-short-days').value = mp.short_retention_days || 1;
            if (id('director-long-days')) id('director-long-days').value = mp.long_retention_days || 365;
            if (id('director-whitelist')) id('director-whitelist').value = (c.navigate_whitelist || []).join('\n');
            setSelectValue('director-api-config', (c.api_config_id || '').trim());
            var wl = c.action_whitelist || {};
            ['query_pipeline_status','query_step_log','trigger_retry','trigger_rollback'].forEach(function(k, i) {
                var el = document.getElementById(['director-wl-query-status','director-wl-query-step-log','director-wl-trigger-retry','director-wl-trigger-rollback'][i]);
                if (el) el.checked = !!wl[k];
            });
            var llm = c.llm_params || {};
            if (id('director-llm-temperature')) id('director-llm-temperature').value = String(llm.temperature !== undefined ? llm.temperature : 0.7);
            if (id('director-llm-max-tokens')) id('director-llm-max-tokens').value = String(llm.max_tokens !== undefined ? llm.max_tokens : 2048);
            if (id('director-llm-top-p')) id('director-llm-top-p').value = String(llm.top_p !== undefined ? llm.top_p : 0.9);
            if (id('director-llm-reasoning')) id('director-llm-reasoning').value = String(llm.reasoning_effort || '');
            if (id('director-llm-stream')) id('director-llm-stream').value = llm.stream ? 'true' : 'false';
        }).catch(function() {});
    }
    function onDirectorTab() {
        loadApiConfigSelect('director-api-config').then(function() { loadDirectorConfig(); });
    }
    if (tabs) {
        tabs.querySelectorAll('.property-tab').forEach(function(tab) {
            if (tab.getAttribute('data-tab') === 'director') tab.addEventListener('click', onDirectorTab);
        });
    }
    var directorSave = document.getElementById('director-save-btn');
    if (directorSave) {
        directorSave.addEventListener('click', function() {
            var id = function(x) { return document.getElementById(x); };
            var payload = {
                persona: (id('director-persona') || {}).value || '',
                template_prompt: (id('director-template-prompt') || {}).value || '',
                skills: getDirectorSkillsFromDom(),
                memory_policy: {
                    short_retention_rounds: parseInt((id('director-short-rounds') || {}).value, 10) || 20,
                    short_retention_days: parseInt((id('director-short-days') || {}).value, 10) || 1,
                    long_retention_days: parseInt((id('director-long-days') || {}).value, 10) || 365
                },
                navigate_whitelist: (id('director-whitelist') && id('director-whitelist').value) ? id('director-whitelist').value.split('\n').map(function(s) { return s.trim(); }).filter(Boolean) : [],
                api_config_id: (id('director-api-config') && id('director-api-config').value) ? id('director-api-config').value.trim() : '',
                action_whitelist: {
                    query_pipeline_status: !!(id('director-wl-query-status') && id('director-wl-query-status').checked),
                    query_step_log: !!(id('director-wl-query-step-log') && id('director-wl-query-step-log').checked),
                    trigger_retry: !!(id('director-wl-trigger-retry') && id('director-wl-trigger-retry').checked),
                    trigger_rollback: !!(id('director-wl-trigger-rollback') && id('director-wl-trigger-rollback').checked)
                },
                llm_params: {
                    temperature: parseFloat((id('director-llm-temperature') || {}).value || 0.7) || 0.7,
                    max_tokens: parseInt((id('director-llm-max-tokens') || {}).value, 10) || 2048,
                    top_p: parseFloat((id('director-llm-top-p') || {}).value || 0.9) || 0.9,
                    reasoning_effort: (id('director-llm-reasoning') && id('director-llm-reasoning').value) ? id('director-llm-reasoning').value : '',
                    stream: (id('director-llm-stream') && id('director-llm-stream').value === 'true')
                }
            };
            fetch('/api/director/config', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) })
                .then(function(r) { if (r.ok) wuyeAlert('导演配置已保存'); else wuyeAlert('保存失败', 'error'); })
                .catch(function() { wuyeAlert('保存失败', 'error'); });
        });
    }
    if (document.getElementById('panel-director') && document.getElementById('panel-director').classList.contains('active')) onDirectorTab();

    // --- 管道工：Skill 开关（与大致一致）---
    var PLUMBER_SKILL_IDS = ['persona_chitchat','persona_error_reaction','persona_agent_evaluation','persona_agent_bicker','persona_agent_gossip'];
    var PLUMBER_SKILL_LABELS = { persona_chitchat: '闲聊', persona_error_reaction: '报错反应', persona_agent_evaluation: '评价他智能体', persona_agent_bicker: '拌嘴', persona_agent_gossip: '八卦' };
    function renderPlumberSkills(skills) {
        var el = document.getElementById('plumber-skills');
        if (!el) return;
        el.innerHTML = '';
        PLUMBER_SKILL_IDS.forEach(function(sid) {
            var enabled = (skills && skills[sid] !== undefined) ? !!skills[sid] : true;
            var row = document.createElement('div');
            row.className = 'dazhi-skill-row';
            row.innerHTML = '<span>' + (PLUMBER_SKILL_LABELS[sid] || sid) + '</span><div class="dazhi-toggle' + (enabled ? ' on' : '') + '" data-skill="' + sid + '"></div>';
            el.appendChild(row);
        });
        el.querySelectorAll('.dazhi-toggle').forEach(function(t) {
            t.addEventListener('click', function() {
                var sid = this.dataset.skill;
                if (sid) this.classList.toggle('on');
            });
        });
    }
    function getPlumberSkillsFromDom() {
        var out = {};
        document.querySelectorAll('#plumber-skills .dazhi-toggle[data-skill]').forEach(function(t) { out[t.dataset.skill] = t.classList.contains('on'); });
        return out;
    }

    // --- 管道工：load / save（全字段）---
    function loadPlumberConfig() {
        fetch('/api/dazhi/plumber/config').then(function(r) { return r.ok ? r.json() : null; }).then(function(c) {
            if (!c) return;
            var id = function(x) { return document.getElementById(x); };
            if (id('plumber-persona')) id('plumber-persona').value = c.persona || '';
            if (id('plumber-template-prompt')) id('plumber-template-prompt').value = c.template_prompt || '';
            renderPlumberSkills(c.skills || {});
            var mp = c.memory_policy || {};
            if (id('plumber-short-rounds')) id('plumber-short-rounds').value = mp.short_retention_rounds || 20;
            if (id('plumber-short-days')) id('plumber-short-days').value = mp.short_retention_days || 1;
            if (id('plumber-long-days')) id('plumber-long-days').value = mp.long_retention_days || 365;
            if (id('plumber-whitelist')) id('plumber-whitelist').value = (c.navigate_whitelist || []).join('\n');
            if (id('plumber-allowlist')) id('plumber-allowlist').value = (c.allowlist_paths || []).join('\n');
            setSelectValue('plumber-api-config', (c.api_config_id || '').trim());
            var llm = c.llm_params || {};
            if (id('plumber-llm-temperature')) id('plumber-llm-temperature').value = String(llm.temperature !== undefined ? llm.temperature : 0.7);
            if (id('plumber-llm-max-tokens')) id('plumber-llm-max-tokens').value = String(llm.max_tokens !== undefined ? llm.max_tokens : 2048);
            if (id('plumber-llm-top-p')) id('plumber-llm-top-p').value = String(llm.top_p !== undefined ? llm.top_p : 0.9);
            if (id('plumber-llm-reasoning')) id('plumber-llm-reasoning').value = String(llm.reasoning_effort || '');
            if (id('plumber-llm-stream')) id('plumber-llm-stream').value = llm.stream ? 'true' : 'false';
        }).catch(function() {});
    }
    function onPlumberTab() {
        loadApiConfigSelect('plumber-api-config').then(function() { loadPlumberConfig(); });
    }
    if (tabs) {
        tabs.querySelectorAll('.property-tab').forEach(function(tab) {
            if (tab.getAttribute('data-tab') === 'plumber') tab.addEventListener('click', onPlumberTab);
        });
    }
    var plumberSave = document.getElementById('plumber-save-btn');
    if (plumberSave) {
        plumberSave.addEventListener('click', function() {
            var id = function(x) { return document.getElementById(x); };
            var paths = (id('plumber-allowlist') && id('plumber-allowlist').value) ? id('plumber-allowlist').value.split('\n').map(function(p) { return p.trim(); }).filter(Boolean) : [];
            var payload = {
                persona: (id('plumber-persona') || {}).value || '',
                template_prompt: (id('plumber-template-prompt') || {}).value || '',
                skills: getPlumberSkillsFromDom(),
                memory_policy: {
                    short_retention_rounds: parseInt((id('plumber-short-rounds') || {}).value, 10) || 20,
                    short_retention_days: parseInt((id('plumber-short-days') || {}).value, 10) || 1,
                    long_retention_days: parseInt((id('plumber-long-days') || {}).value, 10) || 365
                },
                navigate_whitelist: (id('plumber-whitelist') && id('plumber-whitelist').value) ? id('plumber-whitelist').value.split('\n').map(function(s) { return s.trim(); }).filter(Boolean) : [],
                api_config_id: (id('plumber-api-config') && id('plumber-api-config').value) ? id('plumber-api-config').value.trim() : '',
                allowlist_paths: paths,
                llm_params: {
                    temperature: parseFloat((id('plumber-llm-temperature') || {}).value || 0.7) || 0.7,
                    max_tokens: parseInt((id('plumber-llm-max-tokens') || {}).value, 10) || 2048,
                    top_p: parseFloat((id('plumber-llm-top-p') || {}).value || 0.9) || 0.9,
                    reasoning_effort: (id('plumber-llm-reasoning') && id('plumber-llm-reasoning').value) ? id('plumber-llm-reasoning').value : '',
                    stream: (id('plumber-llm-stream') && id('plumber-llm-stream').value === 'true')
                }
            };
            fetch('/api/dazhi/plumber/config', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) })
                .then(function(r) { if (r.ok) wuyeAlert('管道工配置已保存'); else wuyeAlert('保存失败', 'error'); })
                .catch(function() { wuyeAlert('保存失败', 'error'); });
        });
    }
    if (document.getElementById('panel-plumber') && document.getElementById('panel-plumber').classList.contains('active')) onPlumberTab();
})();

// === block 3 ===

/* ====== Onetake VACE 指挥部居中弹窗（替代原生 alert / confirm） ====== */
function wuyeAlert(msg, type) {
    return new Promise(function(resolve) {
        var icon = (type === 'error') ? '❌' : (type === 'warn') ? '⚠️' : '✅';
        var overlay = document.createElement('div');
        overlay.className = 'wuye-toast-overlay';
        overlay.innerHTML = '<div class="wuye-toast-box"><div class="wuye-toast-icon">' + icon + '</div><div class="wuye-toast-msg">' + msg + '</div><div class="wuye-toast-btns"><button class="wuye-toast-btn wuye-toast-btn-ok">好的</button></div></div>';
        document.body.appendChild(overlay);
        overlay.querySelector('.wuye-toast-btn-ok').addEventListener('click', function() { overlay.remove(); resolve(true); });
        overlay.addEventListener('click', function(e) { if (e.target === overlay) { overlay.remove(); resolve(true); } });
    });
}
function wuyeConfirm(msg) {
    return new Promise(function(resolve) {
        var overlay = document.createElement('div');
        overlay.className = 'wuye-toast-overlay';
        overlay.innerHTML = '<div class="wuye-toast-box"><div class="wuye-toast-icon">❓</div><div class="wuye-toast-msg">' + msg + '</div><div class="wuye-toast-btns"><button class="wuye-toast-btn wuye-toast-btn-cancel">取消</button><button class="wuye-toast-btn wuye-toast-btn-ok">确定</button></div></div>';
        document.body.appendChild(overlay);
        overlay.querySelector('.wuye-toast-btn-ok').addEventListener('click', function() { overlay.remove(); resolve(true); });
        overlay.querySelector('.wuye-toast-btn-cancel').addEventListener('click', function() { overlay.remove(); resolve(false); });
    });
}

// === block 4 ===

(function() {
    const SKILL_LABELS = {
        memory_short: '短时记忆',
        memory_long: '长时记忆',
        read_monitor: '读监控数据',
        analyze_monitor: '分析监控数据',
        navigate_page: '页面导航',
        answer_app: '应用层问答与逗闷子',
        forward_message: '转发消息',
        tts_play: '语音播放（预留）',
        asr_listen: '语音识别（预留）'
    };

    function renderSkills(skills) {
        const el = document.getElementById('dazhi-skills');
        el.innerHTML = '';
        for (const [id, enabled] of Object.entries(skills || {})) {
            const row = document.createElement('div');
            row.className = 'dazhi-skill-row';
            const label = SKILL_LABELS[id] || id;
            row.innerHTML = '<span>' + label + '</span><div class="dazhi-toggle' + (enabled ? ' on' : '') + '" data-skill="' + id + '"></div>';
            el.appendChild(row);
        }
        el.querySelectorAll('.dazhi-toggle').forEach(t => {
            t.addEventListener('click', function() {
                const id = this.dataset.skill;
                if (!id) return;
                this.classList.toggle('on');
                window._dazhiSkills = window._dazhiSkills || {};
                window._dazhiSkills[id] = this.classList.contains('on');
            });
        });
    }

    function getSkillsFromDom() {
        const out = {};
        document.querySelectorAll('#dazhi-skills .dazhi-toggle[data-skill]').forEach(t => {
            out[t.dataset.skill] = t.classList.contains('on');
        });
        return out;
    }

    function isLlmServiceType(st) {
        if (!st) return false;
        const s = (st + '').toLowerCase();
        return s === 'llm' || s === 'chat' || s === 'doubao' || s === 'claude' || s === 'gemini' || s === 'openai';
    }

    async function loadApiConfigSelect() {
        const sel = document.getElementById('dazhi-api-config');
        try {
            const r = await fetch('/api/gateway/config/list');
            const data = await r.json();
            const configs = data.configs || data.items || data || [];
            sel.innerHTML = '<option value="">-- 未选择（使用默认） --</option>';
            if (Array.isArray(configs)) {
                configs.forEach(function(cfg) {
                    if (cfg.is_active === false) return;
                    if (!isLlmServiceType(cfg.service_type)) return;
                    const o = document.createElement('option');
                    o.value = cfg.id || cfg.config_id || '';
                    let name = cfg.name || cfg.id || cfg.config_id || '';
                    if (cfg.service_type) name += ' (' + cfg.service_type + ')';
                    o.textContent = name;
                    sel.appendChild(o);
                });
            }
        } catch (e) {
            sel.innerHTML = '<option value="">-- 加载失败 --</option>';
        }
    }

    async function load() {
        const r = await fetch('/api/dazhi/config');
        const cfg = await r.json();
        document.getElementById('dazhi-persona').value = cfg.persona || '';
        document.getElementById('dazhi-template-prompt').value = cfg.template_prompt || '';
        document.getElementById('dazhi-short-rounds').value = (cfg.memory_policy && cfg.memory_policy.short_retention_rounds) || 20;
        document.getElementById('dazhi-short-days').value = (cfg.memory_policy && cfg.memory_policy.short_retention_days) || 1;
        document.getElementById('dazhi-long-days').value = (cfg.memory_policy && cfg.memory_policy.long_retention_days) || 365;
        document.getElementById('dazhi-whitelist').value = (cfg.navigate_whitelist || []).join('\n');
        await loadApiConfigSelect();
        const apiSel = document.getElementById('dazhi-api-config');
        const wantId = (cfg.api_config_id || '').trim() || (cfg.doubao_api_ref || '');
        if (wantId) {
            const found = Array.from(apiSel.options).find(function(opt) { return opt.value === wantId; });
            if (found) apiSel.value = wantId; else apiSel.value = '';
        } else { apiSel.value = ''; }
        const voice = cfg.voice || {};
        const ttsEl = document.getElementById('dazhi-tts-toggle');
        const asrEl = document.getElementById('dazhi-asr-toggle');
        ttsEl.classList.toggle('on', !!voice.tts_enabled);
        asrEl.classList.toggle('on', !!voice.asr_enabled);
        window._dazhiSkills = { ...(cfg.skills || {}) };
        renderSkills(cfg.skills);
        const orbEl = document.getElementById('dazhi-orb-style');
        if (orbEl) {
            var s = (cfg.float_orb_style || 'A').toString().trim().toUpperCase();
            orbEl.value = (['A','B','C','D','E'].indexOf(s) >= 0) ? s : 'A';
        }
        const llm = cfg.llm_params || {};
        const tempEl = document.getElementById('dazhi-llm-temperature');
        if (tempEl && llm.temperature !== undefined) tempEl.value = String(llm.temperature);
        const maxEl = document.getElementById('dazhi-llm-max-tokens');
        if (maxEl && llm.max_tokens !== undefined) maxEl.value = String(llm.max_tokens);
        const topEl = document.getElementById('dazhi-llm-top-p');
        if (topEl && llm.top_p !== undefined) topEl.value = String(llm.top_p);
        const reasonEl = document.getElementById('dazhi-llm-reasoning');
        if (reasonEl && llm.reasoning_effort !== undefined) reasonEl.value = String(llm.reasoning_effort || '');
        const streamEl = document.getElementById('dazhi-llm-stream');
        if (streamEl) streamEl.value = llm.stream ? 'true' : 'false';
    }

    document.getElementById('dazhi-tts-toggle').addEventListener('click', function() { this.classList.toggle('on'); });
    document.getElementById('dazhi-asr-toggle').addEventListener('click', function() { this.classList.toggle('on'); });

    function collectConfigFromForm() {
        const skills = getSkillsFromDom();
        const apiConfigEl = document.getElementById('dazhi-api-config');
        const apiConfigId = (apiConfigEl && apiConfigEl.value) ? apiConfigEl.value.trim() : '';
        const whitelist = document.getElementById('dazhi-whitelist').value.split('\n').map(s => s.trim()).filter(Boolean);
        const orbEl = document.getElementById('dazhi-orb-style');
        const llmTemp = document.getElementById('dazhi-llm-temperature');
        const llmMax = document.getElementById('dazhi-llm-max-tokens');
        const llmTop = document.getElementById('dazhi-llm-top-p');
        const llmReason = document.getElementById('dazhi-llm-reasoning');
        const llmStreamEl = document.getElementById('dazhi-llm-stream');
        const maxVal = (llmMax && llmMax.value) ? llmMax.value : '2048';
        return {
            persona: document.getElementById('dazhi-persona').value,
            template_prompt: (document.getElementById('dazhi-template-prompt') || {}).value || '',
            skills: Object.keys(skills).length ? skills : (window._dazhiSkills || {}),
            memory_policy: {
                short_retention_rounds: parseInt(document.getElementById('dazhi-short-rounds').value, 10) || 20,
                short_retention_days: parseInt(document.getElementById('dazhi-short-days').value, 10) || 1,
                long_retention_days: parseInt(document.getElementById('dazhi-long-days').value, 10) || 365
            },
            navigate_whitelist: whitelist,
            api_config_id: apiConfigId,
            doubao_api_ref: 'doubao',
            voice: {
                tts_enabled: document.getElementById('dazhi-tts-toggle').classList.contains('on'),
                asr_enabled: document.getElementById('dazhi-asr-toggle').classList.contains('on')
            },
            float_orb_style: (orbEl && orbEl.value) ? orbEl.value : 'A',
            llm_params: {
                temperature: parseFloat((llmTemp && llmTemp.value) ? llmTemp.value : 0.7) || 0.7,
                max_tokens: (maxVal === 'unlimited') ? 'unlimited' : (parseInt(maxVal, 10) || 2048),
                top_p: parseFloat((llmTop && llmTop.value) ? llmTop.value : 0.9) || 0.9,
                reasoning_effort: (llmReason && llmReason.value) ? llmReason.value : '',
                stream: !!(llmStreamEl && llmStreamEl.value === 'true')
            }
        };
    }

    function fillFormFromConfig(cfg) {
        if (!cfg) return;
        document.getElementById('dazhi-persona').value = cfg.persona || '';
        document.getElementById('dazhi-template-prompt').value = cfg.template_prompt || '';
        document.getElementById('dazhi-short-rounds').value = (cfg.memory_policy && cfg.memory_policy.short_retention_rounds) || 20;
        document.getElementById('dazhi-short-days').value = (cfg.memory_policy && cfg.memory_policy.short_retention_days) || 1;
        document.getElementById('dazhi-long-days').value = (cfg.memory_policy && cfg.memory_policy.long_retention_days) || 365;
        document.getElementById('dazhi-whitelist').value = (cfg.navigate_whitelist || []).join('\n');
        const apiSel = document.getElementById('dazhi-api-config');
        const wantId = (cfg.api_config_id || '').trim() || (cfg.doubao_api_ref || '');
        if (apiSel && wantId) {
            const found = Array.from(apiSel.options).find(function(opt) { return opt.value === wantId; });
            if (found) apiSel.value = wantId; else apiSel.value = '';
        } else if (apiSel) { apiSel.value = ''; }
        const voice = cfg.voice || {};
        document.getElementById('dazhi-tts-toggle').classList.toggle('on', !!voice.tts_enabled);
        document.getElementById('dazhi-asr-toggle').classList.toggle('on', !!voice.asr_enabled);
        window._dazhiSkills = { ...(cfg.skills || {}) };
        renderSkills(cfg.skills);
        const orbEl = document.getElementById('dazhi-orb-style');
        if (orbEl) {
            var s = (cfg.float_orb_style || 'A').toString().trim().toUpperCase();
            orbEl.value = (['A','B','C','D','E'].indexOf(s) >= 0) ? s : 'A';
        }
        const llm = cfg.llm_params || {};
        const tempEl = document.getElementById('dazhi-llm-temperature');
        if (tempEl && llm.temperature !== undefined) tempEl.value = String(llm.temperature);
        const maxEl = document.getElementById('dazhi-llm-max-tokens');
        if (maxEl && llm.max_tokens !== undefined) maxEl.value = String(llm.max_tokens);
        const topEl = document.getElementById('dazhi-llm-top-p');
        if (topEl && llm.top_p !== undefined) topEl.value = String(llm.top_p);
        const reasonEl = document.getElementById('dazhi-llm-reasoning');
        if (reasonEl && llm.reasoning_effort !== undefined) reasonEl.value = String(llm.reasoning_effort || '');
        const streamEl = document.getElementById('dazhi-llm-stream');
        if (streamEl) streamEl.value = llm.stream ? 'true' : 'false';
    }

    async function loadTemplatesList() {
        const sel = document.getElementById('dazhi-template-select');
        try {
            const r = await fetch('/api/dazhi/templates');
            const list = await r.json();
            sel.innerHTML = '<option value="">-- 选择模板 --</option>';
            (list || []).forEach(function(t) {
                const o = document.createElement('option');
                o.value = t.id;
                o.textContent = (t.name || t.id) + (t.description ? ' - ' + t.description : '');
                o.dataset.templatePrompt = t.template_prompt || '';  // 保存 template_prompt 用于匹配
                sel.appendChild(o);
            });
            // 自动匹配当前配置的 template_prompt
            const currentPrompt = (document.getElementById('dazhi-template-prompt') || {}).value || '';
            if (currentPrompt.trim()) {
                // 遍历选项，找到 template_prompt 匹配的模板
                for (let i = 0; i < sel.options.length; i++) {
                    const opt = sel.options[i];
                    if (opt.value && opt.dataset.templatePrompt && opt.dataset.templatePrompt.trim() === currentPrompt.trim()) {
                        sel.value = opt.value;
                        break;
                    }
                }
            }
        } catch (e) {
            sel.innerHTML = '<option value="">-- 加载失败 --</option>';
        }
    }

    document.getElementById('dazhi-load-template-btn').addEventListener('click', async function() {
        const sel = document.getElementById('dazhi-template-select');
        const id = (sel && sel.value) ? sel.value.trim() : '';
        if (!id) { wuyeAlert('请先选择要加载的模板', 'warn'); return; }
        try {
            const r = await fetch('/api/dazhi/templates/' + encodeURIComponent(id));
            if (!r.ok) { wuyeAlert('加载模板失败', 'error'); return; }
            const data = await r.json();
            fillFormFromConfig(data.config);
            wuyeAlert('模板已填入表单，可修改后点击「保存配置」生效');
        } catch (e) { wuyeAlert('加载模板失败：' + e.message, 'error'); }
    });

    const saveTplModal = document.getElementById('dazhi-save-template-modal');
    const editTplModal = document.getElementById('dazhi-edit-template-modal');
    document.getElementById('dazhi-save-as-template-btn').addEventListener('click', function() {
        document.getElementById('dazhi-save-tpl-name').value = '';
        document.getElementById('dazhi-save-tpl-desc').value = '';
        saveTplModal.style.display = 'flex';
    });
    document.getElementById('dazhi-save-tpl-cancel').addEventListener('click', function() { saveTplModal.style.display = 'none'; });
    document.getElementById('dazhi-save-tpl-confirm').addEventListener('click', async function() {
        const name = document.getElementById('dazhi-save-tpl-name').value.trim();
        if (!name) { wuyeAlert('请填写模板名称', 'warn'); return; }
        const desc = document.getElementById('dazhi-save-tpl-desc').value.trim();
        try {
            const r = await fetch('/api/dazhi/templates', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ name: name, description: desc, config: collectConfigFromForm() })
            });
            if (!r.ok) { const t = await r.text(); wuyeAlert('保存模板失败：' + t, 'error'); return; }
            saveTplModal.style.display = 'none';
            await loadTemplatesList();
            wuyeAlert('已保存为模板');
        } catch (e) { wuyeAlert('保存模板失败：' + e.message, 'error'); }
    });

    document.getElementById('dazhi-edit-template-btn').addEventListener('click', async function() {
        const sel = document.getElementById('dazhi-template-select');
        const id = (sel && sel.value) ? sel.value.trim() : '';
        if (!id) { wuyeAlert('请先选择要编辑的模板', 'warn'); return; }
        try {
            const r = await fetch('/api/dazhi/templates/' + encodeURIComponent(id));
            if (!r.ok) { wuyeAlert('获取模板失败', 'error'); return; }
            const data = await r.json();
            document.getElementById('dazhi-edit-tpl-name').value = data.name || '';
            document.getElementById('dazhi-edit-tpl-desc').value = data.description || '';
            editTplModal.dataset.editId = id;
            editTplModal.style.display = 'flex';
        } catch (e) { wuyeAlert('获取模板失败：' + e.message, 'error'); }
    });
    document.getElementById('dazhi-edit-tpl-cancel').addEventListener('click', function() { editTplModal.style.display = 'none'; });
    document.getElementById('dazhi-edit-tpl-confirm').addEventListener('click', async function() {
        const id = editTplModal.dataset.editId;
        if (!id) return;
        const name = document.getElementById('dazhi-edit-tpl-name').value.trim();
        if (!name) { wuyeAlert('请填写模板名称', 'warn'); return; }
        const desc = document.getElementById('dazhi-edit-tpl-desc').value.trim();
        try {
            const r = await fetch('/api/dazhi/templates/' + encodeURIComponent(id), {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ name: name, description: desc })
            });
            if (!r.ok) { const t = await r.text(); wuyeAlert('更新模板失败：' + t, 'error'); return; }
            editTplModal.style.display = 'none';
            await loadTemplatesList();
            wuyeAlert('模板已更新');
        } catch (e) { wuyeAlert('更新模板失败：' + e.message, 'error'); }
    });

    document.getElementById('dazhi-delete-template-btn').addEventListener('click', async function() {
        const sel = document.getElementById('dazhi-template-select');
        const id = (sel && sel.value) ? sel.value.trim() : '';
        if (!id) { wuyeAlert('请先选择要删除的模板', 'warn'); return; }
        var yes = await wuyeConfirm('确定删除该模板？此操作不可撤销。');
        if (!yes) return;
        try {
            const r = await fetch('/api/dazhi/templates/' + encodeURIComponent(id), { method: 'DELETE' });
            if (!r.ok) { wuyeAlert('删除模板失败', 'error'); return; }
            await loadTemplatesList();
            wuyeAlert('模板已删除');
        } catch (e) { wuyeAlert('删除模板失败：' + e.message, 'error'); }
    });

    document.getElementById('dazhi-save-btn').addEventListener('click', async function() {
        const whitelist = document.getElementById('dazhi-whitelist').value.split('\n').map(s => s.trim()).filter(Boolean);
        const skills = getSkillsFromDom();
        if (Object.keys(skills).length === 0) {
            const r = await fetch('/api/dazhi/config');
            const cfg = await r.json();
            for (const [k, v] of Object.entries(cfg.skills || {})) skills[k] = v;
        }
        const apiConfigEl = document.getElementById('dazhi-api-config');
        const apiConfigId = (apiConfigEl && apiConfigEl.value) ? apiConfigEl.value.trim() : null;
        const body = {
            persona: document.getElementById('dazhi-persona').value,
            template_prompt: (document.getElementById('dazhi-template-prompt') || {}).value || '',
            skills: skills,
            memory_policy: {
                short_retention_rounds: parseInt(document.getElementById('dazhi-short-rounds').value, 10) || 20,
                short_retention_days: parseInt(document.getElementById('dazhi-short-days').value, 10) || 1,
                long_retention_days: parseInt(document.getElementById('dazhi-long-days').value, 10) || 365
            },
            navigate_whitelist: whitelist,
            api_config_id: apiConfigId || '',
            doubao_api_ref: 'doubao',
            voice: {
                tts_enabled: document.getElementById('dazhi-tts-toggle').classList.contains('on'),
                asr_enabled: document.getElementById('dazhi-asr-toggle').classList.contains('on')
            },
            float_orb_style: (document.getElementById('dazhi-orb-style') || {}).value || 'A',
            llm_params: {
                temperature: parseFloat((document.getElementById('dazhi-llm-temperature') || {}).value || 0.7) || 0.7,
                max_tokens: (function(){
                    var v = (document.getElementById('dazhi-llm-max-tokens') || {}).value;
                    return (v === 'unlimited') ? 'unlimited' : (parseInt(v, 10) || 2048);
                })(),
                top_p: parseFloat((document.getElementById('dazhi-llm-top-p') || {}).value || 0.9) || 0.9,
                reasoning_effort: (document.getElementById('dazhi-llm-reasoning') || {}).value || '',
                stream: (document.getElementById('dazhi-llm-stream') || {}).value === 'true'
            }
        };
        const res = await fetch('/api/dazhi/config', {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body)
        });
        if (res.ok) {
            var saved = await res.json().catch(function() { return null; });
            var orbWrap = document.getElementById('dazhi-float-wrap');
            var orbSel = document.getElementById('dazhi-orb-style');
            var style = (saved && saved.float_orb_style) ? String(saved.float_orb_style).trim().toUpperCase() : (orbSel && orbSel.value ? orbSel.value : 'A');
            if (['A','B','C','D','E'].indexOf(style) < 0) style = 'A';
            if (orbSel) orbSel.value = style;
            if (orbWrap) {
              var prev = orbWrap.getAttribute('data-orb-style');
              orbWrap.setAttribute('data-orb-style', style);
              if (prev === 'E' && style !== 'E' && window.DazhiOrbE && window.DazhiOrbE.dispose) window.DazhiOrbE.dispose();
              if (style === 'E' && window.dazhiStartOrbE) window.dazhiStartOrbE();
            }
            wuyeAlert('大致配置保存成功');
        } else {
            const t = await res.text();
            wuyeAlert('大致配置保存失败：' + t, 'error');
        }
    });

    (function() {
        var orbSel = document.getElementById('dazhi-orb-style');
        if (!orbSel) return;
        orbSel.addEventListener('change', function() {
            var orbWrap = document.getElementById('dazhi-float-wrap');
            var sel = document.getElementById('dazhi-orb-style');
            if (!orbWrap || !sel) return;
            var prev = orbWrap.getAttribute('data-orb-style');
            var next = (sel.value || 'A').toString().toUpperCase();
            if (['A','B','C','D','E'].indexOf(next) < 0) next = 'A';
            orbWrap.setAttribute('data-orb-style', next);
            if (prev === 'E' && next !== 'E' && window.DazhiOrbE && window.DazhiOrbE.dispose) window.DazhiOrbE.dispose();
            if (next === 'E' && window.dazhiStartOrbE) window.dazhiStartOrbE();
        });
    })();

    async function init() {
        await load();  // 先加载当前配置
        await loadTemplatesList();  // 再加载模板列表并自动匹配
    }
    init();
})();

// === block 5 ===

(function() {
    var AGENT_IDS = ['dazhi', 'dispatch', 'director', 'plumber', 'creative_assistant'];

    function escapeHtml(value) {
        return String(value || '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#39;');
    }

    function renderCapabilityObservability(agentId, snapshot) {
        var host = document.getElementById('capability-observability-' + agentId);
        if (!host) return;
        if (!snapshot) {
            host.innerHTML = '<div class="property-placeholder" style="padding:20px;">暂无能力包数据</div>';
            return;
        }

        var capabilities = Array.isArray(snapshot.capabilities) ? snapshot.capabilities : [];
        var cards = capabilities.length ? capabilities.map(function(item) {
            var actions = Array.isArray(item.actions) ? item.actions : [];
            var chips = actions.length
                ? actions.map(function(action) { return '<span class="capability-chip">' + escapeHtml(action) + '</span>'; }).join('')
                : '<span class="capability-chip">无动作</span>';
            return (
                '<div class="capability-pack-card">' +
                    '<div class="capability-pack-title">' + escapeHtml(item.capability_id || 'unknown') + '</div>' +
                    '<div class="capability-pack-meta">版本 ' + escapeHtml(item.version || '-') + ' · 风险 ' + escapeHtml(item.risk_level || '-') + '</div>' +
                    '<div>' + chips + '</div>' +
                    '<div class="capability-pack-summary">' + escapeHtml(item.summary || '未提供摘要') + '</div>' +
                '</div>'
            );
        }).join('') : '<div class="property-placeholder" style="padding:20px;">当前未绑定能力包</div>';

        var lastEvent = snapshot.last_event;
        var eventHtml = '<div class="capability-event">最近还没有动作观测事件。</div>';
        if (lastEvent) {
            eventHtml =
                '<div class="capability-event' + (lastEvent.allowed ? '' : ' blocked') + '" data-capability-event="' + escapeHtml(agentId) + '">' +
                    '<div class="capability-event-toggle" data-capability-event-toggle="' + escapeHtml(agentId) + '">' +
                        '<span>' + (lastEvent.allowed ? '最近一次已放行' : '最近一次被拦截') + '</span>' +
                        '<span class="capability-event-chevron">▾</span>' +
                    '</div>' +
                    '<div class="capability-event-details">' +
                        '动作：' + escapeHtml(lastEvent.action || '-') + '<br>' +
                        '能力包：' + escapeHtml(lastEvent.capability_id || '未匹配') + '<br>' +
                        '原因：' + escapeHtml(lastEvent.reason_display || lastEvent.reason_label || lastEvent.reason || '-') + '<br>' +
                        '时间：' + escapeHtml(lastEvent.timestamp || '-') +
                    '</div>' +
                '</div>';
        }

        host.innerHTML =
            '<div class="form-hint" style="margin-bottom:12px;">已绑定能力包 ' + escapeHtml(snapshot.bound_count || 0) + ' 个。这里展示版本、可用动作，以及最近一次放行/拦截原因。</div>' +
            '<div class="capability-observability-grid">' + cards + '</div>' +
            eventHtml;
    }

    async function loadCapabilityObservability() {
        try {
            var res = await fetch('/api/siqqis_core/capabilities/observability?agent_ids=' + encodeURIComponent(AGENT_IDS.join(',')));
            var payload = await res.json();
            var agents = (((payload || {}).data || {}).agents) || {};
            AGENT_IDS.forEach(function(agentId) {
                renderCapabilityObservability(agentId, agents[agentId] || null);
            });
        } catch (error) {
            AGENT_IDS.forEach(function(agentId) {
                var host = document.getElementById('capability-observability-' + agentId);
                if (host) host.innerHTML = '<div class="property-placeholder" style="padding:20px;">能力包观测加载失败：' + escapeHtml(error.message || error) + '</div>';
            });
        }
    }

    var tabs = document.getElementById('property-tabs');
    if (tabs) {
        tabs.querySelectorAll('.property-tab').forEach(function(tab) {
            tab.addEventListener('click', function() {
                loadCapabilityObservability();
            });
        });
    }

    document.addEventListener('click', function(event) {
        var toggle = event.target.closest('[data-capability-event-toggle]');
        if (!toggle) return;
        var eventCard = toggle.closest('.capability-event[data-capability-event]');
        if (!eventCard) return;
        eventCard.classList.toggle('is-expanded');
    });

    loadCapabilityObservability();
})();

// === block 6 ===

(function() {
    function expandCapabilityEvent(tabId) {
        var hostMap = {
            dazhi: 'capability-observability-dazhi',
            dispatch: 'capability-observability-dispatch',
            director: 'capability-observability-director',
            plumber: 'capability-observability-plumber',
            creative: 'capability-observability-creative_assistant'
        };
        var host = document.getElementById(hostMap[tabId] || '');
        if (!host) return;
        var eventCard = host.querySelector('.capability-event[data-capability-event]');
        if (!eventCard) return;
        eventCard.classList.add('is-expanded');
    }

    function applyHashTab() {
        var tabId = (window.location.hash || '').replace(/^#/, '').trim();
        if (!tabId || typeof window.__activateMonitorDazhiTab !== 'function') return;
        window.__activateMonitorDazhiTab(tabId, false);
        if (typeof window.__focusMonitorDazhiCapability === 'function') {
            window.setTimeout(function() {
                window.__focusMonitorDazhiCapability(tabId);
                expandCapabilityEvent(tabId);
            }, 80);
        }
    }

    applyHashTab();
    window.addEventListener('hashchange', applyHashTab);
})();