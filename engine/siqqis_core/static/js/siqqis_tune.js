import { Pane } from '/static/js/vendor/tweakpane.min.js';

const STORAGE_KEY = 'siqqis_sun_params';
const SPHERE_API = (window.API_BASE || '') + '/api/siqqis/sphere-params';
const DEFAULTS = {
    sphere_deform_broad: 0.12, sphere_deform_medium: 0.05, sphere_deform_fine: 0.025,
    sphere_brightness: 1.35, sphere_saturation: 0.45, sphere_edge_alpha: 0.88,
    sphere_glow_add: 0.35, sphere_alpha_boost: 1.4,
    glow_intensity: 0.30, glow_falloff: 2.6,
    heartbeat_speed: 1.2, heartbeat_scale_amp: 0.12, heartbeat_glow_amp: 0.15,
    bg_opacity: 0.6, bg_scale: 28, bg_color_inner: '#1e0f3c', bg_color_outer: '#050312', bg_softness: 0.6,
    pp_saturation: 1.0, pp_contrast: 1.0, pp_brightness: 1.0, pp_vignette: 0.0,
    cube_scale: 0.82,
    cube_color_top: '#d8ceff', cube_color_mid: '#a8d8ff', cube_color_bot: '#d4c4ff',
    cube_glow_color_top: '#9955dd', cube_glow_color_mid: '#3388cc', cube_glow_color_bot: '#8855bb',
    cube_opacity_top: 0.72, cube_opacity_mid: 0.68, cube_opacity_bot: 0.72,
    cube_emissive_top: 0.28, cube_emissive_mid: 0.25, cube_emissive_bot: 0.28,
    cube_env_intensity: 0.80,
    edge_opacity: 0.50, edge_color: '#d4c4ff',
    planet_size_mult: 1.0, planet_glow_opacity: 0.12, planet_emissive_intensity: 0.4,
    planet_orbit_speed_mult: 1.0, orbit_ring_opacity: 0.15, orbit_ring_thickness: 0.3,
    moon_orbit_radius: 14, moon_speed_mult: 1.0, moon_label_visible: false,
    starfield_opacity: 0.7, starfield_size: 1.2,
    starfield_rot_x: 0.0003, starfield_rot_y: -0.0003, starfield_rot_z: -0.0003,
    asteroid_belt_opacity: 0.2, asteroid_belt_speed: 0.02,
    nebula_opacity: 0.25, nebula_scale: 45,
    cmb_opacity: 0.15, cmb_rotation_speed: 0.0001,
    bridge_opacity: 0.45, bridge_particle_speed: 0.003, bridge_arc_height: 30,
    lagrangian_opacity: 0.18, lagrangian_scale: 12, lagrangian_drift_speed: 0.015,
    camera_auto_rotate_speed: 0.3, camera_fov: 50,
    ambient_light: 0.6, key_light: 1.0, sun_point_light: 5,
    north_star_x: 60, north_star_y: 250, north_star_z: -980,
    dipper_tian_shu_x: -78, dipper_tian_shu_y: 20, dipper_tian_shu_z: 0,
    dipper_tian_xuan_x: -100, dipper_tian_xuan_y: -8, dipper_tian_xuan_z: 0,
    dipper_tian_ji_x: -56, dipper_tian_ji_y: -30, dipper_tian_ji_z: 0,
    dipper_tian_quan_x: -22, dipper_tian_quan_y: -4, dipper_tian_quan_z: 0,
    dipper_yu_heng_x: 10, dipper_yu_heng_y: 12, dipper_yu_heng_z: 0,
    dipper_kai_yang_x: 42, dipper_kai_yang_y: 34, dipper_kai_yang_z: 0,
    dipper_yao_guang_x: 74, dipper_yao_guang_y: 54, dipper_yao_guang_z: 0,
    hyper_enabled: true,
    hyper_view_distance: 7.0,
    hyper_rotation_speed: 0.08,
    hyper_outer_opacity: 0.35,
    hyper_edge_color: '#c4b5fd',
    hyper_pulse_speed: 2.0,
    hyper_explode: 0,
    hyper_cell_shrink: 1.0,
    hyper_cubie_shrink: 1.0,
    hyper_yw_tilt: 0,
    hyper_edge_color_w_inner: '#88ccff',
    hyper_edge_color_w_mid: '#d4c4ff',
    hyper_edge_color_w_outer: '#ffcc88',
    hyper_metalness: 0.1,
    hyper_roughness: 0.25,
    hyper_clearcoat: 1.0,
    hyper_clearcoat_roughness: 0.1,
    hyper_proj_scale_max: 3.5,
    hyper_depth_fade: 0.62,
    /* ── 赛博具身观 (Cyber-Embodiment) 六期 · 值镜像 config.EMBODIED_TUNE ── */
    embodied_enabled: true,
    embodied_theme: 'light',
    embodied_body_opacity: 0.85,
    embodied_breath_amp: 0.0035,
    embodied_neuron_glow: 0.9,
    embodied_scanline_speed: 0.25,
    embodied_glitch_amount: 0.15,
    embodied_auto_rotate_speed: 0.15,
    embodied_holo_gain: 1,
    embodied_dim_dose: 0.35,   // §10.23 暗幕剂量(0=关~1=浓；灯箱屏前景→暗幕亮度差=空间感)
    embodied_cone_h: 260,      // §10.27 W1-c 光锥高度(底不动顶延伸)
    embodied_particle_rainbow: true,   // §10.27 W2-c 粒子七彩
    embodied_particle_hue_span: 240,   // 色相宽度(°)
    embodied_particle_sat: 0.85,       // 饱和度
    embodied_particle_flow_speed: 1,   // 行波流速
    embodied_holo_color: '#06b6d4',    // §10.27 W2-d 全息光幕色（默认=light 基线）
    embodied_veil_color: '#0a1828',    // 暗场颜色
    embodied_scan_intensity: 1,        // 扫描环强度
    embodied_cone_color: '#0891b2',    // §10.27 三轮 光锥颜色
    embodied_veil_h: 255,              // 暗场高度
    embodied_bridge_opacity: 1,        // 跨链桥透明度倍率
    embodied_scan_taper: 0.5,          // 扫描环鸡蛋形收窄
    embodied_card_gap: 24,             // 卡片间距对称宏
    /* §10.27 W4 具身魔方（独立实例；默认=治理面现值快照） */
    embodied_cube_height: 185,
    embodied_cube_ring_r: 0,
    embodied_cube_yaw: 0,
    embodied_cube_light: 1,
    embodied_cube_cube_scale: 0.98,
    embodied_cube_cube_color_top: '#1fbada',
    embodied_cube_cube_color_mid: '#a8f7ff',
    embodied_cube_cube_color_bot: '#ac1cb7',
    embodied_cube_cube_glow_color_top: '#6f24ba',
    embodied_cube_cube_glow_color_mid: '#a04d9c',
    embodied_cube_cube_glow_color_bot: '#5570bb',
    embodied_cube_cube_opacity_top: 0.72,
    embodied_cube_cube_opacity_mid: 0.68,
    embodied_cube_cube_opacity_bot: 0.72,
    embodied_cube_cube_emissive_top: 0.54,
    embodied_cube_cube_emissive_mid: 0.5,
    embodied_cube_cube_emissive_bot: 0.55,
    embodied_cube_cube_env_intensity: 0.7,
    embodied_cube_edge_opacity: 0.62,
    embodied_cube_edge_color: '#d4c4ff',
    embodied_cube_hyper_enabled: true,
    embodied_cube_hyper_view_distance: 5,
    embodied_cube_hyper_rotation_speed: 0.09,
    embodied_cube_hyper_edge_color: '#c4b5fd',
    embodied_cube_hyper_pulse_speed: 2,
    embodied_cube_hyper_explode: 1,
    embodied_cube_hyper_cell_shrink: 0.58,
    embodied_cube_hyper_cubie_shrink: 0.7,
    embodied_cube_hyper_yw_tilt: 0.14,
    embodied_cube_hyper_edge_color_w_inner: '#88ccff',
    embodied_cube_hyper_edge_color_w_mid: '#d4c4ff',
    embodied_cube_hyper_edge_color_w_outer: '#ffcc88',
    embodied_cube_hyper_metalness: 1.0,
    embodied_cube_hyper_roughness: 0.71,
    embodied_cube_hyper_clearcoat: 0.6,
    embodied_cube_hyper_clearcoat_roughness: 0.42,
    embodied_cube_hyper_proj_scale_max: 2.8,
    embodied_cube_hyper_depth_fade: 0.34,
    embodied_card_yaw: 26,     // §10.24 桶面卡偏角(deg)
    embodied_cap_arc: 64,      // §10.24 桶底环张角(deg 半幅)
    embodied_card_track_l: 40, // §v5c 左列卡环方位(deg)：0~360 自由环游（可转到角色背后）
    embodied_card_track_r: 40, // §v5c 右列卡环方位(deg)：同上，左右分调
    embodied_band_spin: 0,     // §v5c 底环旋转(deg)：0~360 底环带整体绕桶转圈
    embodied_band_spin_speed: 0, // §10.27 W2-a 底环自转速度(deg/s)
    embodied_anat_spin_speed: 0, // §10.27 W2-a 解剖环自转速度(deg/s)
    embodied_card_scale: 1,    // §v5d 卡片整体缩放（抵消透视远近感）
    embodied_band_scale: 1,    // §v5d 底环整体缩放
    embodied_card_gap_l: 3,    // §v5e 左列卡上下间距(世界)
    embodied_card_gap_r: 3,    // §v5e 右列卡上下间距(世界)
    embodied_card_top_y: 115,  // §v5g 卡片列位置高度(世界 y)：整列上下移（同 anatY 语义）
    embodied_anat_arc: 64,     // §v5e 解剖环张角(deg 半幅)
    embodied_anat_spin: 0,     // §v5e 解剖环旋转(deg)
    embodied_anat_scale: 1,    // §v5e 解剖环缩放
    embodied_anat_y: 165,      // §v5e 解剖环高度(世界 y)
    embodied_card_spread: 40,  // §v5h 卡片张角(°·左右对称宏)
    /* §三十窗 信息弹窗（popup3d）+ 聚焦取景（镜头四律②） */
    embodied_popup3d: 1,           // 3D 信息弹窗开关（0=关→DOM 抽屉路）
    embodied_popup_follow: 1,      // 1=贴器官浮现 / 0=固定环位
    embodied_popup_az: 55,         // 方位偏角(deg)
    embodied_popup_y: 0,           // 高度偏移(世界 y)
    embodied_popup_radius: 150,    // 圆心半径(世界)
    embodied_popup_scale: 1,       // 整体缩放
    embodied_popup_curve_k: 1,     // 曲率 Rg=半径/K
    embodied_popup_yaw: 0,         // 面偏角(deg)
    embodied_focus_fill: 0.5,      // 聚焦取景占比（镜头四律②；§三十一窗 0.42→0.5）
    embodied_band_y: -24,      // §v5h 底环高度
    embodied_band_yaw: 0,      // §v5h 底环格偏角
    embodied_band_curve_k: 1,  // §v5h 底环格曲率
    embodied_anat_yaw: 0,      // §v5h 解剖环格偏角
    embodied_anat_curve_k: 1,  // §v5h 解剖环格曲率
    embodied_band_gap_x: 0,    // §v5j 底环水平间距(世界)
    embodied_anat_gap_x: 0,    // §v5j 解剖环水平间距(世界)
    embodied_card_ring_r: 162, // §v5f 卡片圆心半径（左右卡组）
    embodied_band_ring_r: 115, // §v5f 底环圆心半径
    embodied_anat_r: 130,      // §v5f 解剖环圆心半径
    embodied_cam_dist: 279,    // §v5f 机位默认距离
    embodied_cam_pitch: 8,     // §v5f 机位默认俯仰角(deg)
    embodied_leader_run: 8,    // §v5f 引线水平段长度
    embodied_curve_k: 1.0,     // §10.24 v4 同心曲率系数(1=与桶轴同心)
    embodied_line_thick: 1.0
};

function waitForSiqqis(cb, retries) {
    if (retries === undefined) retries = 80;
    var done = false;
    function ready() {
        return window.__siqqis && window.__siqqis.SUN;
    }
    function finish() {
        if (done) return;
        done = true;
        window.removeEventListener('siqqis:ready', onReady);
        cb();
    }
    function onReady() {
        if (ready()) finish();
    }
    function poll(left) {
        if (done) return;
        if (ready()) { finish(); return; }
        if (left <= 0) {
            window.removeEventListener('siqqis:ready', onReady);
            console.warn('[Tune] 等待 __siqqis 超时');
            return;
        }
        setTimeout(function() { poll(left - 1); }, 250);
    }
    window.addEventListener('siqqis:ready', onReady);
    poll(retries);
}

/* ── 面板 DOM + 开关事件 ── */
/* 挂载到 #dws-fullscreen 而非 #genome-container，
   因为 orrery.js 的 initScene() 会 container.innerHTML='' 清空 genome-container */
var fullscreen = document.getElementById('dws-fullscreen');
var genomeWrap = document.getElementById('genome-container');
var panel = null;

if (fullscreen) {
    var hint = document.createElement('div');
    hint.id = 'dws-tune-hint';
    hint.textContent = 'Shift+点击 = 全场景调试面板';
    fullscreen.appendChild(hint);
    setTimeout(function() { hint.style.opacity = '0'; }, 4000);

    panel = document.createElement('div');
    panel.id = 'dws-tune-panel';
    panel.innerHTML = '<div style="display:flex;justify-content:space-between;align-items:center;">' +
        '<h3 style="margin:0;">硅炁 · 全场景调参</h3>' +
        '<button id="dws-tune-close" style="background:none;border:none;color:#888;font-size:18px;cursor:pointer;padding:0 2px;line-height:1;" title="关闭面板">✕</button></div>' +  /* 18px 档外 · tune 面板 ✕ 按钮需偏大以便点击 · 保留 inline · 待 6 档扩档评估 */
        '<div class="subtitle">Shift+点击 或 F2 开关 · 涵盖所有视觉参数</div>' +
        '<div id="dws-tp"></div>' +
        '<div id="dws-tune-actions">' +
            '<button class="save-btn" id="dws-save">💾 保存</button>' +
            '<button class="reset-btn" id="dws-reset">重置默认</button>' +
            '<button class="export-btn" id="dws-export">导出 JSON</button>' +
        '</div>' +
        '<div id="dws-tune-status"></div>';
    fullscreen.appendChild(panel);

    document.getElementById('dws-tune-close').addEventListener('click', function(e) {
        e.stopPropagation();
        panel.classList.remove('open');
    });

    function togglePanel() { panel.classList.toggle('open'); }
    document.addEventListener('keydown', function(e) {
        if (e.key === 'F2') { e.preventDefault(); togglePanel(); }
    });
    document.addEventListener('click', function(e) {
        if (e.shiftKey) { e.preventDefault(); togglePanel(); }
    });
    console.log('[Tune] 面板已创建，Shift+点击 或 F2 可开关');
}

/* ── Tweakpane 控件：等 3D 场景就绪后填充 ── */
waitForSiqqis(function() {
    var dw = window.__siqqis;
    var SUN = dw.SUN;

    function _applyParams(obj) {
        if (!obj) return;
        for (var sk in obj) {
            if (!DEFAULTS.hasOwnProperty(sk)) continue;
            if (sk === 'embodied_card_spread' || sk === 'embodied_card_gap') continue;   // §v5m/三轮：宏不参与恢复（拖时双写，恢复时不抹独立调过的值）
            dw.applyParam(sk, obj[sk]);
        }
    }

    // 同步：先用 localStorage 快速初始化（保证 P/滑块值正确）
    var saved = null;
    try { saved = JSON.parse(localStorage.getItem(STORAGE_KEY)); } catch(e) {}
    _applyParams(saved);

    function _syncPaneIfReady(params) {
        if (typeof pane !== 'undefined' && pane && P) {
            for (var sk in params) {
                if (DEFAULTS.hasOwnProperty(sk)) P[sk] = params[sk];
            }
            pane.refresh();
        }
    }

    // 异步：从后端 API 加载参数。§v5l（大王报障实锤修复：本地 cardTrackL=140 vs 后端=135——某次 PUT 失败
    // 致后端滞后，旧逻辑"后端无条件覆盖"把本地新值打回=刷新变回去）——**本机优先**：
    // localStorage 有值（本机=权威）→ 后端不动引擎/面板；仅当本地无值（换机/清缓存）→ 后端兜底并回填本地。
    fetch(SPHERE_API).then(function(r) { return r.json(); }).then(function(data) {
        if (data && data.ok && data.params) {
            if (!saved) {
                _applyParams(data.params);
                try { localStorage.setItem(STORAGE_KEY, JSON.stringify(data.params)); } catch(e) {}
                _syncPaneIfReady(data.params);
            }
        } else if (saved) {
            // 后端无数据但 localStorage 有 → 自动迁移到后端
            fetch(SPHERE_API, {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ params: saved })
            }).catch(function() {});
        }
    }).catch(function() {});

    if (!fullscreen || !panel) return;

    var P = {};
    for (var k in DEFAULTS) P[k] = (saved && saved[k] !== undefined) ? saved[k] : (SUN[k] !== undefined ? SUN[k] : DEFAULTS[k]);   // §v5j 启动即吃用户已调值（saved 优先——加参数/改默认值不重置用户值）

    var pane = new Pane({ container: document.getElementById('dws-tp') });

    /* §10.27 W3 参数面域独立：声明表（生成规则+例外）+ folder 登记 + 按态过滤 */
    var _folders = [];
    var PARAM_SCOPE_BOTH = { camera_fov: 1, ambient_light: 1, key_light: 1, sun_point_light: 1 };
    function mkFolder(parent, title, scope, expanded) {
        var f = parent.addFolder({ title: title, expanded: !!expanded });
        f._scope = scope;
        _folders.push(f);
        return f;
    }
    function _applyScopeFilter(mode) {
        for (var fi = 0; fi < _folders.length; fi++) {
            var f = _folders[fi];
            var el = f.element || (f.controller && f.controller.view && f.controller.view.element);
            if (!el) continue;
            el.style.display = (f._scope === 'both' || f._scope === mode) ? '' : 'none';
        }
    }
    window.addEventListener('siqqis:mode', function (ev2) {
        _applyScopeFilter(ev2.detail && ev2.detail.mode === 'embodied' ? 'embodied' : 'galaxy');
    });

    /* ── 1. 球体变形 ── */
    var fSphere = mkFolder(pane, '🔮 球体 — 有机变形', 'galaxy', false);
    fSphere.addBinding(P, 'sphere_deform_broad',  { label: '大幅变形', min: 0.03, max: 0.60, step: 0.005 });
    fSphere.addBinding(P, 'sphere_deform_medium', { label: '中幅变形', min: 0.02, max: 0.30, step: 0.005 });
    fSphere.addBinding(P, 'sphere_deform_fine',   { label: '细纹变形', min: 0.01, max: 0.15, step: 0.005 });

    /* ── 2. 球体颜色 ── */
    var fColor = mkFolder(pane, '🎨 球体 — 颜色与亮度', 'galaxy', false);
    fColor.addBinding(P, 'sphere_brightness',   { label: '基础亮度',      min: 0.5, max: 3.0, step: 0.01 });
    fColor.addBinding(P, 'sphere_glow_add',     { label: '✨ 自发光',      min: 0.0, max: 2.0, step: 0.01 });
    fColor.addBinding(P, 'sphere_alpha_boost',  { label: '🔆 不透明倍增',   min: 0.5, max: 3.0, step: 0.05 });
    fColor.addBinding(P, 'sphere_saturation',   { label: '饱和度',        min: 0.0, max: 0.9, step: 0.01 });
    fColor.addBinding(P, 'sphere_edge_alpha',   { label: '边缘透明',      min: 0.2, max: 1.0, step: 0.01 });

    /* ── 3. 心跳呼吸 ── */
    var fHB = mkFolder(pane, '💓 心跳呼吸', 'galaxy', false);
    fHB.addBinding(P, 'glow_intensity',      { label: '光晕基础强度', min: 0.05, max: 1.50, step: 0.01 });
    fHB.addBinding(P, 'glow_falloff',        { label: '光晕衰减指数', min: 0.5,  max: 6.0,  step: 0.1 });
    fHB.addBinding(P, 'heartbeat_speed',     { label: '太阳心跳频率', min: 0.3,  max: 4.0,  step: 0.05 });
    fHB.addBinding(P, 'heartbeat_scale_amp', { label: '太阳缩放幅度', min: 0.0,  max: 0.5,  step: 0.001 });
    fHB.addBinding(P, 'heartbeat_glow_amp',  { label: '太阳亮度波动', min: 0.0,  max: 0.5,  step: 0.01 });

    /* ── 4. 辉光 ── */
    var fBg = mkFolder(pane, '✨ 辉光背景', 'galaxy', false);
    fBg.addBinding(P, 'bg_opacity',     { label: '辉光透明度', min: 0.0, max: 1.0, step: 0.01 });
    fBg.addBinding(P, 'bg_scale',       { label: '辉光大小',   min: 5,   max: 80,  step: 1 });
    fBg.addBinding(P, 'bg_color_inner', { label: '内圈颜色' });
    fBg.addBinding(P, 'bg_color_outer', { label: '外圈颜色' });
    fBg.addBinding(P, 'bg_softness',    { label: '渐变柔和度', min: 0.05, max: 1.0, step: 0.01 });

    /* ── 5. 后处理 ── */
    var fPP = mkFolder(pane, '🎞️ 后处理', 'galaxy', false);
    fPP.addBinding(P, 'pp_saturation',  { label: '饱和度',   min: 0.0, max: 3.0, step: 0.01 });
    fPP.addBinding(P, 'pp_contrast',    { label: '对比度',   min: 0.5, max: 2.0, step: 0.01 });
    fPP.addBinding(P, 'pp_brightness',  { label: '亮度',     min: 0.5, max: 2.0, step: 0.01 });
    fPP.addBinding(P, 'pp_vignette',    { label: '暗角强度', min: 0.0, max: 1.0, step: 0.01 });

    /* ── 6. 魔方几何 ── */
    var fCube = mkFolder(pane, '💎 魔方 — 几何', 'galaxy', false);
    fCube.addBinding(P, 'cube_scale',        { label: '整体缩放',   min: 0.3, max: 1.5, step: 0.01 });
    fCube.addBinding(P, 'cube_env_intensity', { label: '环境反光',   min: 0.0, max: 2.0, step: 0.05 });

    /* ── 7. 魔方颜色 ── */
    var fCubeColor = mkFolder(pane, '🎨 魔方 — 颜色', 'galaxy', false);
    fCubeColor.addBinding(P, 'cube_color_top',      { label: '上层颜色' });
    fCubeColor.addBinding(P, 'cube_color_mid',      { label: '中层颜色' });
    fCubeColor.addBinding(P, 'cube_color_bot',      { label: '下层颜色' });
    fCubeColor.addBinding(P, 'cube_glow_color_top', { label: '上层发光' });
    fCubeColor.addBinding(P, 'cube_glow_color_mid', { label: '中层发光' });
    fCubeColor.addBinding(P, 'cube_glow_color_bot', { label: '下层发光' });

    /* ── 8. 魔方材质 ── */
    var fCubeMat = mkFolder(pane, '✨ 魔方 — 材质', 'galaxy', false);
    fCubeMat.addBinding(P, 'cube_opacity_top',  { label: '上层透明',     min: 0.0, max: 1.0, step: 0.01 });
    fCubeMat.addBinding(P, 'cube_opacity_mid',  { label: '中层透明',     min: 0.0, max: 1.0, step: 0.01 });
    fCubeMat.addBinding(P, 'cube_opacity_bot',  { label: '下层透明',     min: 0.0, max: 1.0, step: 0.01 });
    fCubeMat.addBinding(P, 'cube_emissive_top', { label: '上层发光强度', min: 0.0, max: 1.0, step: 0.01 });
    fCubeMat.addBinding(P, 'cube_emissive_mid', { label: '中层发光强度', min: 0.0, max: 1.0, step: 0.01 });
    fCubeMat.addBinding(P, 'cube_emissive_bot', { label: '下层发光强度', min: 0.0, max: 1.0, step: 0.01 });

    /* ── 9. 魔方边框 ── */
    var fEdge = mkFolder(pane, '📐 魔方 — 边框', 'galaxy', false);
    fEdge.addBinding(P, 'edge_opacity', { label: '边框亮度', min: 0.0, max: 1.0, step: 0.01 });
    fEdge.addBinding(P, 'edge_color',   { label: '边框颜色' });

    /* ── 10. 行星系统 ── */
    var fPlanet = mkFolder(pane, '🪐 行星系统', 'galaxy', false);
    fPlanet.addBinding(P, 'planet_size_mult',         { label: '行星大小倍率', min: 0.3, max: 3.0, step: 0.05 });
    fPlanet.addBinding(P, 'planet_glow_opacity',      { label: '行星光晕透明', min: 0.0, max: 0.5, step: 0.01 });
    fPlanet.addBinding(P, 'planet_emissive_intensity', { label: '行星自发光',   min: 0.0, max: 1.5, step: 0.05 });
    fPlanet.addBinding(P, 'planet_orbit_speed_mult',  { label: '公转速度倍率', min: 0.0, max: 3.0, step: 0.05 });
    fPlanet.addBinding(P, 'orbit_ring_opacity',       { label: '轨道环透明',   min: 0.0, max: 0.8, step: 0.01 });

    /* ── 11. 卫星系统 ── */
    var fMoon = mkFolder(pane, '🌙 卫星系统', 'galaxy', false);
    fMoon.addBinding(P, 'moon_orbit_radius',   { label: '卫星轨道半径', min: 6,   max: 30,  step: 1 });
    fMoon.addBinding(P, 'moon_speed_mult',     { label: '公转速度倍率', min: 0.0, max: 3.0, step: 0.05 });
    fMoon.addBinding(P, 'moon_label_visible',  { label: '标签常显' });

    /* ── 12. 星空 & 背景辐射 ── */
    var fSky = mkFolder(pane, '🌌 星空 & CMB', 'galaxy', false);
    fSky.addBinding(P, 'starfield_opacity',    { label: '星空亮度',      min: 0.0, max: 1.0, step: 0.01 });
    fSky.addBinding(P, 'starfield_size',       { label: '星点大小',      min: 0.3, max: 3.0, step: 0.1 });
    fSky.addBinding(P, 'starfield_rot_x',     { label: '星空旋转X',    min: -0.002, max: 0.002, step: 0.0001 });
    fSky.addBinding(P, 'starfield_rot_y',     { label: '星空旋转Y',    min: -0.002, max: 0.002, step: 0.0001 });
    fSky.addBinding(P, 'starfield_rot_z',     { label: '星空旋转Z',    min: -0.002, max: 0.002, step: 0.0001 });
    fSky.addBinding(P, 'cmb_opacity',          { label: 'CMB亮度',       min: 0.0, max: 0.5, step: 0.01 });
    fSky.addBinding(P, 'cmb_rotation_speed',   { label: 'CMB旋转速度',   min: 0.0, max: 0.001, step: 0.00001 });

    /* ── 13. 小行星带 ── */
    var fAsteroid = mkFolder(pane, '☄️ 小行星带', 'galaxy', false);
    fAsteroid.addBinding(P, 'asteroid_belt_opacity', { label: '透明度',   min: 0.0, max: 0.6, step: 0.01 });
    fAsteroid.addBinding(P, 'asteroid_belt_speed',   { label: '旋转速度', min: 0.0, max: 0.1, step: 0.002 });

    /* ── 14. 星云 ── */
    var fNebula = mkFolder(pane, '🌫️ 星云', 'galaxy', false);
    fNebula.addBinding(P, 'nebula_opacity', { label: '透明度', min: 0.0, max: 0.6, step: 0.01 });
    fNebula.addBinding(P, 'nebula_scale',   { label: '大小',   min: 10,  max: 80,  step: 1 });

    /* ── 15. 跨链桥 ── */
    var fBridge = mkFolder(pane, '🌉 跨链桥', 'galaxy', false);
    fBridge.addBinding(P, 'bridge_opacity',        { label: '线条透明',   min: 0.0, max: 1.0, step: 0.01 });
    fBridge.addBinding(P, 'bridge_particle_speed', { label: '粒子速度',   min: 0.0, max: 0.02, step: 0.001 });
    fBridge.addBinding(P, 'bridge_arc_height',     { label: '弧线高度',   min: 5,   max: 80,   step: 1 });

    /* ── 16. 相机 & 光照 ── */
    var fCamera = mkFolder(pane, '📷 相机 & 光照', 'both', false);
    fCamera.addBinding(P, 'camera_auto_rotate_speed', { label: '自动旋转速度', min: 0.0, max: 2.0, step: 0.05 });
    fCamera.addBinding(P, 'camera_fov',               { label: '视场角 FOV',    min: 20,  max: 90,  step: 1 });
    fCamera.addBinding(P, 'ambient_light',            { label: '环境光强度',     min: 0.0, max: 2.0, step: 0.05 });
    fCamera.addBinding(P, 'key_light',                { label: '主光源强度',     min: 0.0, max: 3.0, step: 0.05 });
    fCamera.addBinding(P, 'sun_point_light',          { label: '太阳点光源',     min: 0.0, max: 15,  step: 0.5 });

    /* ── 17. 拉格朗日点 ── */
    var fLagrange = mkFolder(pane, '⚖️ 拉格朗日点(协作稳定区)', 'galaxy', false);
    fLagrange.addBinding(P, 'lagrangian_opacity',    { label: '不透明度', min: 0.0, max: 0.5, step: 0.01 });
    fLagrange.addBinding(P, 'lagrangian_scale',      { label: '大小',     min: 2,   max: 30,  step: 1 });
    fLagrange.addBinding(P, 'lagrangian_drift_speed', { label: '漂移速度', min: 0.0, max: 0.1, step: 0.005 });

    /* ── 18. 北极星位移 ── */
    var fNorth = mkFolder(pane, '⭐ 北极星 — 位移', 'galaxy', true);
    fNorth.addBinding(P, 'north_star_x', { label: 'X', min: -800, max: 800, step: 1 });
    fNorth.addBinding(P, 'north_star_y', { label: 'Y', min: -800, max: 800, step: 1 });
    fNorth.addBinding(P, 'north_star_z', { label: 'Z', min: -1800, max: -200, step: 1 });

    /* ── 19. 北斗七星位移 ── */
    var fDipper = mkFolder(pane, '🧭 北斗七星 — 单星位移', 'galaxy', true);
    var dipperStars = [
        { key: 'tian_shu', title: '天枢' },
        { key: 'tian_xuan', title: '天璇' },
        { key: 'tian_ji', title: '天玑' },
        { key: 'tian_quan', title: '天权' },
        { key: 'yu_heng', title: '玉衡' },
        { key: 'kai_yang', title: '开阳' },
        { key: 'yao_guang', title: '摇光' }
    ];
    dipperStars.forEach(function(star) {
        var sf = fDipper.addFolder({ title: star.title, expanded: false });
        sf.addBinding(P, 'dipper_' + star.key + '_x', { label: 'X', min: -220, max: 220, step: 1 });
        sf.addBinding(P, 'dipper_' + star.key + '_y', { label: 'Y', min: -220, max: 220, step: 1 });
        sf.addBinding(P, 'dipper_' + star.key + '_z', { label: 'Z', min: -120, max: 120, step: 1 });
    });

    /* ── 20. 超魔方 (4D Tesseract) ── */
    var fHyper = mkFolder(pane, '🔮 超魔方 (4D)', 'galaxy', false);
    fHyper.addBinding(P, 'hyper_enabled',            { label: '启用' });
    fHyper.addBinding(P, 'hyper_view_distance',      { label: '4D投影距离',  min: 3.0,  max: 15.0, step: 0.1 });
    fHyper.addBinding(P, 'hyper_yw_tilt',            { label: 'YW倾斜角',   min: 0.0,  max: 0.8,  step: 0.01 });
    fHyper.addBinding(P, 'hyper_explode',            { label: '层级爆炸',    min: 0.0,  max: 5.0,  step: 0.1 });
    fHyper.addBinding(P, 'hyper_cell_shrink',        { label: '层级收缩',    min: 0.3,  max: 1.0,  step: 0.01 });
    fHyper.addBinding(P, 'hyper_cubie_shrink',       { label: '单元缩小',    min: 0.5,  max: 1.0,  step: 0.01 });
    fHyper.addBinding(P, 'hyper_rotation_speed',     { label: '旋转速度',    min: 0.0,  max: 0.5,  step: 0.01 });
    fHyper.addBinding(P, 'hyper_pulse_speed',        { label: '脉冲频率',    min: 0.5,  max: 5.0,  step: 0.1 });
    fHyper.addBinding(P, 'hyper_edge_color_w_inner', { label: 'W内层边色' });
    fHyper.addBinding(P, 'hyper_edge_color_w_mid',   { label: 'W中层边色' });
    fHyper.addBinding(P, 'hyper_edge_color_w_outer', { label: 'W外层边色' });
    fHyper.addBinding(P, 'hyper_metalness',           { label: '金属感',       min: 0.0, max: 1.0, step: 0.01 });
    fHyper.addBinding(P, 'hyper_roughness',           { label: '粗糙度',       min: 0.0, max: 1.0, step: 0.01 });
    fHyper.addBinding(P, 'hyper_clearcoat',           { label: '清漆强度',     min: 0.0, max: 1.0, step: 0.01 });
    fHyper.addBinding(P, 'hyper_clearcoat_roughness', { label: '清漆粗糙',     min: 0.0, max: 1.0, step: 0.01 });
    fHyper.addBinding(P, 'hyper_proj_scale_max',      { label: '4D变形上限',   min: 1.5, max: 8.0, step: 0.1 });
    fHyper.addBinding(P, 'hyper_depth_fade',          { label: '深度透明衰减', min: 0.0, max: 1.0, step: 0.01 });

    /* ── 20b. 赛博具身观 (Cyber-Embodiment)：§v5g 子分组（大王：不同卡片的参数集中放） ── */
    var fEmb = mkFolder(pane, '🫀 赛博具身观', 'embodied', false);
    fEmb.addBinding(P, 'embodied_enabled',       { label: '启用' });
    fEmb.addBinding(P, 'embodied_theme',         { label: '屏颜', options: { '浅色半反半透': 'light', '暗场全息': 'dark', '全息叠加(灯箱)': 'holo' } });   // §10.23: holo=白透镜箱屏档(亮青发光+装饰三件套)
    fEmb.addBinding(P, 'embodied_holo_gain',      { label: '全息光幕亮度', min: 0.0, max: 2.0, step: 0.05 });
    fEmb.addBinding(P, 'embodied_dim_dose',       { label: '暗场剂量',   min: 0.0, max: 1.0, step: 0.05 });
    /* 🧍 身体（身体系全部性状） */
    var fBody = fEmb.addFolder({ title: '🧍 身体', expanded: false });
    fBody.addBinding(P, 'embodied_body_opacity',  { label: '身体不透明度', min: 0.2, max: 1.0, step: 0.01 });
    fBody.addBinding(P, 'embodied_breath_amp',    { label: '呼吸幅度(群组)', min: 0.0, max: 0.03, step: 0.001 });
    fBody.addBinding(P, 'embodied_neuron_glow',   { label: '神经元辉光',   min: 0.0, max: 2.0, step: 0.05 });
    fBody.addBinding(P, 'embodied_scanline_speed',{ label: '扫描线速度',   min: 0.0, max: 1.0, step: 0.01 });
    fBody.addBinding(P, 'embodied_glitch_amount', { label: 'glitch 幅度',  min: 0.0, max: 0.6, step: 0.01 });
    fBody.addBinding(P, 'embodied_auto_rotate_speed', { label: '自转速度', min: 0.0, max: 1.0, step: 0.01 });
    /* 八期 T4→九轮纠偏 管路加粗（像素语义随视深恒宽；0=单线，1=3px 粗线） */
    fBody.addBinding(P, 'embodied_line_thick',     { label: '管路加粗(px)', min: 0.0, max: 8.0, step: 0.1 });
    /* 🃏 左右卡片（卡组全部性状集中） */
    var fCard = fEmb.addFolder({ title: '🃏 左右卡片', expanded: true });
    fCard.addBinding(P, 'embodied_card_spread',    { label: '卡片张角(°·对称)', min: 0.0, max: 180.0, step: 5 });   // §v5h 左右对称展开宏（拖=同时设 L/R）
    fCard.addBinding(P, 'embodied_card_gap',       { label: '卡片间距(·对称)', min: 0.0, max: 50.0, step: 0.5 });   // §10.27 三轮：左右间距对称宏（拖=同写 L/R）
    fCard.addBinding(P, 'embodied_card_track_l',   { label: '左卡方位(°)', min: 0.0, max: 360.0, step: 5 });
    fCard.addBinding(P, 'embodied_card_track_r',   { label: '右卡方位(°)', min: 0.0, max: 360.0, step: 5 });
    fCard.addBinding(P, 'embodied_card_gap_l',     { label: '左上间距',   min: 0.0, max: 50.0, step: 0.5 });
    fCard.addBinding(P, 'embodied_card_gap_r',     { label: '右上间距',   min: 0.0, max: 50.0, step: 0.5 });
    fCard.addBinding(P, 'embodied_card_top_y',     { label: '卡片高度',   min: -350.0, max: 450.0, step: 5 });   // §v5g 列位置高度（同 anatY 语义）
    fCard.addBinding(P, 'embodied_card_scale',     { label: '卡片缩放',   min: 0.1, max: 4.0, step: 0.05 });
    fCard.addBinding(P, 'embodied_card_ring_r',    { label: '卡片环半径', min: 80.0, max: 400.0, step: 5 });
    fCard.addBinding(P, 'embodied_card_yaw',       { label: '卡面偏角(°)', min: 0.0, max: 90.0, step: 1 });
    fCard.addBinding(P, 'embodied_curve_k',        { label: '同心曲率(1=跟桶)', min: 0.2, max: 4.0, step: 0.1 });
    fCard.addBinding(P, 'embodied_leader_run',     { label: '引线水平段', min: 0.0, max: 40.0, step: 1 });
    /* 💠 底部能力环 */
    var fPopup = fEmb.addFolder({ title: '🪟 信息弹窗', expanded: true });
    /* §三十窗：3D 信息弹窗全参数（popup3d 每帧直读；与卡片同面孔语言） */
    fPopup.addBinding(P, 'embodied_popup3d',        { label: '弹窗开关(1/0)', min: 0, max: 1, step: 1 });
    fPopup.addBinding(P, 'embodied_popup_follow',   { label: '贴器官(1)/环位(0)', min: 0, max: 1, step: 1 });
    fPopup.addBinding(P, 'embodied_popup_az',       { label: '方位偏角(°)', min: -180, max: 180, step: 5 });
    fPopup.addBinding(P, 'embodied_popup_y',        { label: '高度偏移', min: -120, max: 200, step: 5 });
    fPopup.addBinding(P, 'embodied_popup_radius',   { label: '环半径', min: 60, max: 400, step: 5 });
    fPopup.addBinding(P, 'embodied_popup_scale',    { label: '弹窗缩放', min: 0.4, max: 2.5, step: 0.05 });
    fPopup.addBinding(P, 'embodied_popup_curve_k',  { label: '弹窗曲率', min: 0.2, max: 4.0, step: 0.1 });
    fPopup.addBinding(P, 'embodied_popup_yaw',      { label: '弹窗面偏角(°)', min: -45, max: 45, step: 1 });
    fPopup.addBinding(P, 'embodied_focus_fill',     { label: '聚焦取景占比', min: 0.2, max: 0.8, step: 0.02 });
    
    var fBand = fEmb.addFolder({ title: '💠 底部能力环', expanded: false });
    fBand.addBinding(P, 'embodied_cap_arc',        { label: '底环张角(°)', min: 10.0, max: 180.0, step: 2 });
    fBand.addBinding(P, 'embodied_band_spin',      { label: '底环旋转(°)', min: 0.0, max: 360.0, step: 5 });
    fBand.addBinding(P, 'embodied_band_spin_speed', { label: '底环自转速度(°/s)', min: -30.0, max: 30.0, step: 1 });
    fBand.addBinding(P, 'embodied_band_scale',     { label: '底环缩放',   min: 0.1, max: 4.0, step: 0.05 });
    fBand.addBinding(P, 'embodied_band_ring_r',    { label: '底环半径',   min: 60.0, max: 300.0, step: 5 });
    fBand.addBinding(P, 'embodied_band_y',         { label: '底环高度',   min: -350.0, max: 450.0, step: 5 });   // §v5h
    fBand.addBinding(P, 'embodied_band_yaw',       { label: '底环格偏角(°)', min: 0.0, max: 90.0, step: 1 });   // §v5h
    fBand.addBinding(P, 'embodied_band_curve_k',   { label: '底环格曲率', min: 0.2, max: 4.0, step: 0.1 });   // §v5h
    fBand.addBinding(P, 'embodied_band_gap_x',     { label: '底环间距',   min: 0.0, max: 60.0, step: 1 });   // §v5j 水平间距（相邻格拉开的增量）
    /* 🧭 解剖环 */
    var fAnat = fEmb.addFolder({ title: '🧭 解剖环', expanded: false });
    fAnat.addBinding(P, 'embodied_anat_arc',       { label: '解剖环张角(°)', min: 10.0, max: 180.0, step: 2 });
    fAnat.addBinding(P, 'embodied_anat_spin',      { label: '解剖环旋转(°)', min: 0.0, max: 360.0, step: 5 });
    fAnat.addBinding(P, 'embodied_anat_spin_speed', { label: '解剖环自转速度(°/s)', min: -30.0, max: 30.0, step: 1 });
    fAnat.addBinding(P, 'embodied_anat_scale',     { label: '解剖环缩放', min: 0.1, max: 4.0, step: 0.05 });
    fAnat.addBinding(P, 'embodied_anat_y',         { label: '解剖环高度', min: -350.0, max: 450.0, step: 5 });
    fAnat.addBinding(P, 'embodied_anat_r',         { label: '解剖环半径', min: 60.0, max: 350.0, step: 5 });
    fAnat.addBinding(P, 'embodied_anat_yaw',       { label: '解剖环格偏角(°)', min: 0.0, max: 90.0, step: 1 });   // §v5h
    fAnat.addBinding(P, 'embodied_anat_curve_k',   { label: '解剖环格曲率', min: 0.2, max: 4.0, step: 0.1 });   // §v5h
    fAnat.addBinding(P, 'embodied_anat_gap_x',     { label: '解剖环间距', min: 0.0, max: 60.0, step: 1 });   // §v5j 水平间距
    /* 🔆 光效（§10.27 W1-c 起：光锥高度/光幕色/暗场色/扫描环；W2 续加完成） */
    var fFx = fEmb.addFolder({ title: '🔆 光效', expanded: false });
    fFx.addBinding(P, 'embodied_cone_h', { label: '底座光锥高度', min: 50.0, max: 600.0, step: 10 });
    fFx.addBinding(P, 'embodied_holo_color', { label: '全息光幕色' });
    fFx.addBinding(P, 'embodied_veil_color', { label: '暗场颜色' });
    fFx.addBinding(P, 'embodied_scan_intensity', { label: '扫描环强度', min: 0.0, max: 2.0, step: 0.05 });
    fFx.addBinding(P, 'embodied_cone_color', { label: '光锥颜色' });
    fFx.addBinding(P, 'embodied_veil_h', { label: '暗场高度', min: 100.0, max: 800.0, step: 5 });
    fFx.addBinding(P, 'embodied_bridge_opacity', { label: '跨链桥透明度(倍率)', min: 0.0, max: 1.0, step: 0.05 });
    fFx.addBinding(P, 'embodied_scan_taper', { label: '扫描环收窄(鸡蛋形)', min: 0.0, max: 0.8, step: 0.05 });
    /* 🌈 粒子色彩（§10.27 W2-c：光幕柱+升腾粒子七彩） */
    var fRain = fEmb.addFolder({ title: '🌈 粒子色彩', expanded: false });
    fRain.addBinding(P, 'embodied_particle_rainbow', { label: '七彩开启' });
    fRain.addBinding(P, 'embodied_particle_hue_span', { label: '色相宽度(°)', min: 30.0, max: 360.0, step: 10 });
    fRain.addBinding(P, 'embodied_particle_sat', { label: '饱和度', min: 0.0, max: 1.0, step: 0.05 });
    fRain.addBinding(P, 'embodied_particle_flow_speed', { label: '流速', min: 0.0, max: 5.0, step: 0.1 });
    /* 💎 魔方（具身）——§10.27 W4：独立实例；默认=治理面现值快照（改具身不动治理面） */
    var fCb = fEmb.addFolder({ title: '💎 魔方（具身）', expanded: false });
    fCb.addBinding(P, 'embodied_cube_height', { label: '魔方高度', min: -400.0, max: 500.0, step: 5 });
    fCb.addBinding(P, 'embodied_cube_ring_r', { label: '环绕半径', min: 0.0, max: 300.0, step: 5 });
    fCb.addBinding(P, 'embodied_cube_yaw', { label: '方位角(°)', min: 0.0, max: 360.0, step: 5 });
    fCb.addBinding(P, 'embodied_cube_light', { label: '魔方灯强度', min: 0.0, max: 3.0, step: 0.05 });
    var fCbGeo = fCb.addFolder({ title: '几何与缩放', expanded: false });
    fCbGeo.addBinding(P, 'embodied_cube_cube_scale', { label: '整体缩放', min: 0.3, max: 1.5, step: 0.01 });
    fCbGeo.addBinding(P, 'embodied_cube_cube_env_intensity', { label: '环境反光', min: 0.0, max: 2.0, step: 0.05 });
    var fCbColor = fCb.addFolder({ title: '颜色', expanded: false });
    fCbColor.addBinding(P, 'embodied_cube_cube_color_top', { label: '上层颜色' });
    fCbColor.addBinding(P, 'embodied_cube_cube_color_mid', { label: '中层颜色' });
    fCbColor.addBinding(P, 'embodied_cube_cube_color_bot', { label: '下层颜色' });
    fCbColor.addBinding(P, 'embodied_cube_cube_glow_color_top', { label: '上层发光' });
    fCbColor.addBinding(P, 'embodied_cube_cube_glow_color_mid', { label: '中层发光' });
    fCbColor.addBinding(P, 'embodied_cube_cube_glow_color_bot', { label: '下层发光' });
    fCbColor.addBinding(P, 'embodied_cube_edge_color', { label: '边框颜色' });
    fCbColor.addBinding(P, 'embodied_cube_hyper_edge_color', { label: '超魔方边色' });
    fCbColor.addBinding(P, 'embodied_cube_hyper_edge_color_w_inner', { label: 'W内层边色' });
    fCbColor.addBinding(P, 'embodied_cube_hyper_edge_color_w_mid', { label: 'W中层边色' });
    fCbColor.addBinding(P, 'embodied_cube_hyper_edge_color_w_outer', { label: 'W外层边色' });
    var fCbMat = fCb.addFolder({ title: '材质', expanded: false });
    fCbMat.addBinding(P, 'embodied_cube_cube_opacity_top', { label: '上层透明', min: 0.0, max: 1.0, step: 0.01 });
    fCbMat.addBinding(P, 'embodied_cube_cube_opacity_mid', { label: '中层透明', min: 0.0, max: 1.0, step: 0.01 });
    fCbMat.addBinding(P, 'embodied_cube_cube_opacity_bot', { label: '下层透明', min: 0.0, max: 1.0, step: 0.01 });
    fCbMat.addBinding(P, 'embodied_cube_cube_emissive_top', { label: '上层发光强度', min: 0.0, max: 1.0, step: 0.01 });
    fCbMat.addBinding(P, 'embodied_cube_cube_emissive_mid', { label: '中层发光强度', min: 0.0, max: 1.0, step: 0.01 });
    fCbMat.addBinding(P, 'embodied_cube_cube_emissive_bot', { label: '下层发光强度', min: 0.0, max: 1.0, step: 0.01 });
    fCbMat.addBinding(P, 'embodied_cube_edge_opacity', { label: '边框亮度', min: 0.0, max: 1.0, step: 0.01 });
    fCbMat.addBinding(P, 'embodied_cube_hyper_metalness', { label: '金属感', min: 0.0, max: 1.0, step: 0.01 });
    fCbMat.addBinding(P, 'embodied_cube_hyper_roughness', { label: '粗糙度', min: 0.0, max: 1.0, step: 0.01 });
    fCbMat.addBinding(P, 'embodied_cube_hyper_clearcoat', { label: '清漆强度', min: 0.0, max: 1.0, step: 0.01 });
    fCbMat.addBinding(P, 'embodied_cube_hyper_clearcoat_roughness', { label: '清漆粗糙', min: 0.0, max: 1.0, step: 0.01 });
    var fCbHyper = fCb.addFolder({ title: '4D 超魔方', expanded: false });
    fCbHyper.addBinding(P, 'embodied_cube_hyper_enabled', { label: '启用' });
    fCbHyper.addBinding(P, 'embodied_cube_hyper_view_distance', { label: '4D投影距离', min: 3.0, max: 15.0, step: 0.1 });
    fCbHyper.addBinding(P, 'embodied_cube_hyper_rotation_speed', { label: '旋转速度', min: 0.0, max: 0.5, step: 0.01 });
    fCbHyper.addBinding(P, 'embodied_cube_hyper_pulse_speed', { label: '脉冲频率', min: 0.5, max: 5.0, step: 0.1 });
    fCbHyper.addBinding(P, 'embodied_cube_hyper_explode', { label: '层级爆炸', min: 0.0, max: 5.0, step: 0.1 });
    fCbHyper.addBinding(P, 'embodied_cube_hyper_cell_shrink', { label: '层级收缩', min: 0.3, max: 1.0, step: 0.01 });
    fCbHyper.addBinding(P, 'embodied_cube_hyper_cubie_shrink', { label: '单元缩小', min: 0.5, max: 1.0, step: 0.01 });
    fCbHyper.addBinding(P, 'embodied_cube_hyper_yw_tilt', { label: 'YW倾斜角', min: 0.0, max: 0.8, step: 0.01 });
    fCbHyper.addBinding(P, 'embodied_cube_hyper_proj_scale_max', { label: '4D变形上限', min: 1.5, max: 8.0, step: 0.1 });
    fCbHyper.addBinding(P, 'embodied_cube_hyper_depth_fade', { label: '深度透明衰减', min: 0.0, max: 1.0, step: 0.01 });
    /* 🎥 机位 */
    var fCam = fEmb.addFolder({ title: '🎥 机位', expanded: false });
    fCam.addBinding(P, 'embodied_cam_dist',       { label: '机位距离',   min: 150.0, max: 600.0, step: 5 });
    fCam.addBinding(P, 'embodied_cam_pitch',      { label: '机位俯仰(°)', min: -40.0, max: 60.0, step: 1 });

    /* ── 21. 彗星测试 ── */
    var fComet = mkFolder(pane, '☄️ 彗星巡检(测试)', 'galaxy', false);
    var cometBtns = { trigger_retro: '触发复盘彗星', trigger_governance: '触发治理巡检', trigger_evolution: '触发演化评估', complete_all: '完成所有彗星' };
    Object.keys(cometBtns).forEach(function(key) {
        fComet.addButton({ title: cometBtns[key] }).on('click', function() {
            if (key === 'complete_all') {
                if (dw.triggerComet) { dw.triggerComet('retro','outgoing'); dw.triggerComet('governance','outgoing'); dw.triggerComet('evolution','outgoing'); }
            } else {
                var id = key.replace('trigger_', '');
                if (dw.triggerComet) dw.triggerComet(id, 'incoming');
            }
        });
    });

    /* §10.27 W3 初始应用面域过滤（按当前页面态：DOM 类 + API 双查） */
    _applyScopeFilter((document.getElementById('dws-fullscreen') && document.getElementById('dws-fullscreen').classList.contains('embodied-mode')) ? 'embodied'
        : (window.__siqqis && window.__siqqis.isEmbodiedMode && window.__siqqis.isEmbodiedMode() ? 'embodied' : 'galaxy'));

    /* ── Change listener ── §v5k 自动保存（防抖 200ms + 卸页/切页强刷落盘）："调了就记住"——加参数/改默认值永不重置用户已调值 ── */
    var _autoSaveT = 0;
    function _autoSaveNow() {
        var toSave = {};
        for (var sk in DEFAULTS) toSave[sk] = SUN[sk] !== undefined ? SUN[sk] : P[sk];
        try { localStorage.setItem(STORAGE_KEY, JSON.stringify(toSave)); } catch (e) {}
        fetch(SPHERE_API, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ params: toSave })
        }).catch(function() {});
    }
    window.addEventListener('pagehide', _autoSaveNow);      // §v5k 刷新/关页前强制落盘（拖完即刷也不丢）
    document.addEventListener('visibilitychange', function() {
        if (document.visibilityState === 'hidden') _autoSaveNow();
    });
    pane.on('change', function(ev) {
        var key = ev.target.key;
        if (key && P.hasOwnProperty(key)) dw.applyParam(key, P[key]);
        clearTimeout(_autoSaveT);
        _autoSaveT = setTimeout(_autoSaveNow, 200);
    });

    var statusEl = document.getElementById('dws-tune-status');
    function flash(msg) {
        if (!statusEl) return;
        statusEl.textContent = msg;
        statusEl.style.opacity = '1';
        setTimeout(function() { statusEl.style.opacity = '0'; }, 2500);
    }

    var saveBtn = document.getElementById('dws-save');
    var resetBtn = document.getElementById('dws-reset');
    var exportBtn = document.getElementById('dws-export');

    if (saveBtn) saveBtn.addEventListener('click', function() {
        var toSave = {};
        for (var sk in DEFAULTS) toSave[sk] = SUN[sk] !== undefined ? SUN[sk] : P[sk];
        localStorage.setItem(STORAGE_KEY, JSON.stringify(toSave));
        // 同步到后端持久化
        fetch(SPHERE_API, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ params: toSave })
        }).then(function() {
            flash('✓ 已保存（本地+云端）');
        }).catch(function() {
            flash('✓ 已保存（仅本地，云端同步失败）');
        });
    });

    if (resetBtn) resetBtn.addEventListener('click', function() {
        for (var rk in DEFAULTS) {
            P[rk] = DEFAULTS[rk];
            dw.applyParam(rk, DEFAULTS[rk]);
        }
        pane.refresh();
        localStorage.removeItem(STORAGE_KEY);
        // 清除后端存储
        fetch(SPHERE_API, {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ params: null })
        }).catch(function() {});
        flash('↺ 已重置为默认值');
    });

    if (exportBtn) exportBtn.addEventListener('click', function() {
        var exp = {};
        for (var ek in DEFAULTS) exp[ek] = SUN[ek] !== undefined ? SUN[ek] : P[ek];
        var json = JSON.stringify(exp, null, 2);
        navigator.clipboard.writeText(json).then(function() {
            flash('📋 JSON 已复制到剪贴板');
        }).catch(function() {
            prompt('复制以下 JSON：', json);
        });
    });
});
