/**
 * 大致悬浮球动效 E：有机水波球 + 内层水晶魔方（Three.js）
 * v8 — 44 项可调参数（含辉光呼吸 + 圆形衬底 + 后处理），全量调试面板支持
 */
(function () {
  'use strict';

  // debug 守卫：仅在 URL 含 ?dazhi_debug 或 window.DAZHI_DEBUG=true 时输出日志
  var _debug = /[?&]dazhi_debug/.test(location.search) || window.DAZHI_DEBUG;

  var DEFAULTS = {
    /* ── Module enable switches (总开关，可单独关闭某一模块) ── */
    enable_sphere:        true,
    enable_glow:          true,
    enable_cube:          true,
    enable_post:          true,
    enable_backdrop:      true,

    /* ── Twist choreography (魔方拧转编排) ── */
    twist_choreography:   'alt_corners',

    /* ── Hit area (悬浮球点击响应范围) ── */
    hit_area_scale:       0.20,
    hit_area_show:        false,

    /* ── Sphere deformation (vertex shader) ── */
    sphere_deform_broad:  0.06,
    sphere_deform_medium: 0.03,
    sphere_deform_fine:   0.015,

    /* ── Sphere structure ── */
    sphere_scale:         0.29,

    /* ── Sphere color (fragment shader) ── */
    sphere_brightness:    1.47,
    sphere_saturation:    0.80,
    sphere_edge_alpha:    0.76,

    /* ── Glow sphere ── */
    glow_intensity:       0.30,
    glow_falloff:         1.2,
    glow_scale:           0.24,

    /* ── Cube glass material ── */
    cube_opacity_top:     0.72,
    cube_opacity_mid:     0.68,
    cube_opacity_bot:     0.72,
    cube_emissive_top:    0.28,
    cube_emissive_mid:    0.25,
    cube_emissive_bot:    0.28,
    cube_env_intensity:   0.80,

    /* ── Cube colors ── */
    cube_color_top:           '#4d11c8',
    cube_color_mid:           '#ce4cdf',
    cube_color_bot:           '#39aca7',
    cube_glow_color_top:      '#FFFFFF',
    cube_glow_color_mid:      '#FFFFFF',
    cube_glow_color_bot:      '#FFFFFF',

    /* ── Cube structure ── */
    cube_scale:           0.43,
    cube_size:            3,

    /* ── Edge glow ── */
    edge_opacity:         0.50,
    edge_color:           '#d4c4ff',

    /* ── Global ── */
    camera_distance:      5.0,
    camera_fov:           34,
    light_ambient:        0.80,
    light_key:            1.20,
    anim_speed:           1.0,
    color_drift:          0.18,

    /* ── Glow breathing ── */
    glow_breathe_speed:   2.15,
    glow_breathe_scale:   0.02,
    glow_breathe_glow:    0.39,

    /* ── Backdrop (圆形衬底) ── */
    bg_color_center:      '#beb5d8',
    bg_color_edge:        '#eee5ff',
    bg_opacity:           0.85,
    bg_size:              0.85,
    bg_scale:             0.18,
    bg_center_x:          50,
    bg_center_y:          50,

    /* ── Post-processing ── */
    pp_saturation:        1.52,
    pp_contrast:          1.0,
    pp_brightness:        1.8,
    pp_vignette:          0.0
  };

  /* ════════════════════════════════════════════════════════════════════
     拧转编排（Twist Choreography）定义
     ────────────────────────────────────────────────────────────────────
     每个编排 = 一个"动作步序列" + 时长倍率。
     动作步类型：
       { kind:'whole', axis:'x'|'y'|'z', dir:+1|-1 }   整体 90° 旋转
       { kind:'layer', axis:'x'|'y'|'z', slice:0|1|2,  单层 90° 拧转
         dir:+1|-1 }
     步序列会被 state machine 按顺序消费，溢出后 modulo 循环；
     对于 random 编排，regenerate=true 会在每轮循环时重新生成序列。
     时长倍率应用于全局 WHOLE_DUR/LAYER_DUR/PAUSE_DUR。
     ════════════════════════════════════════════════════════════════════ */
  var _CLASSIC_LAYER_SEQ = [
    { axis: 'y', slice: 2 }, { axis: 'x', slice: 2 },
    { axis: 'z', slice: 0 }, { axis: 'y', slice: 0 },
    { axis: 'x', slice: 0 }, { axis: 'z', slice: 2 },
    { axis: 'y', slice: 1 }, { axis: 'x', slice: 1 },
    { axis: 'z', slice: 1 }
  ];
  /* 2×2×2 的 6 个"面"层（U/R/F/D/L/B）· slice 直接取 2 格坐标表索引 {0,1}
     U = y=1 顶、D = y=0 底、R = x=1 右、L = x=0 左、F = z=0 前、B = z=1 后 */
  var _FACES_2 = [
    { name: 'U', axis: 'y', slice: 1 },
    { name: 'R', axis: 'x', slice: 1 },
    { name: 'F', axis: 'z', slice: 0 },
    { name: 'D', axis: 'y', slice: 0 },
    { name: 'L', axis: 'x', slice: 0 },
    { name: 'B', axis: 'z', slice: 1 }
  ];
  function _pick(arr) { return arr[Math.floor(Math.random() * arr.length)]; }

  /* 编排定义协议：
       build()  ——  3 格 (3×3×3) 原生步序列，slice∈{0,1,2}
       build2() ——  2 格 (2×2×2) 原生步序列，slice∈{0,1}；未定义 → 走 auto fallback
     auto fallback（见 ensureChoreoSteps）：对 build() 做 slice 变换
       layer slice=0 → 保留 · layer slice=2 → slice=1 · layer slice=1 → 丢弃
       whole 步原样保留。这个兜底只对没有独立 build2 的编排生效。 */
  var CHOREOS = {
    classic: {
      label: '经典 · 整体+单层交替',
      wholeMul: 1.0, layerMul: 1.0, pauseMul: 1.0,
      build: function () {
        var out = [];
        for (var i = 0; i < _CLASSIC_LAYER_SEQ.length; i++) {
          out.push({ kind: 'whole', axis: 'y', dir: -1 });
          out.push({ kind: 'layer', axis: _CLASSIC_LAYER_SEQ[i].axis,
                     slice: _CLASSIC_LAYER_SEQ[i].slice, dir: 1 });
        }
        return out;
      },
      build2: function () {
        /* 2 格 "经典"：绕 Y 整体旋转 + 依次拧 6 个面（U → R → F → D → L → B） */
        var out = [];
        for (var i = 0; i < _FACES_2.length; i++) {
          out.push({ kind: 'whole', axis: 'y', dir: -1 });
          out.push({ kind: 'layer', axis: _FACES_2[i].axis,
                     slice: _FACES_2[i].slice, dir: (i % 2 === 0) ? 1 : -1 });
        }
        return out;
      }
    },
    whole_only: {
      label: '整体自旋 · 只绕 Y',
      wholeMul: 1.2, layerMul: 1.0, pauseMul: 0.5,
      build: function () {
        return [{ kind: 'whole', axis: 'y', dir: -1 }];
      }
      /* whole_only 无 layer → 2 格 无需独立 build2 */
    },
    layers_only: {
      label: '单层机械 · 只拧不转',
      wholeMul: 1.0, layerMul: 0.9, pauseMul: 0.55,
      build: function () {
        return _CLASSIC_LAYER_SEQ.map(function (s, i) {
          return { kind: 'layer', axis: s.axis, slice: s.slice,
                   dir: (i % 2 === 0) ? 1 : -1 };
        });
      },
      build2: function () {
        /* 2 格 "只拧不转"：循环拧 6 个面，交替正反 */
        return _FACES_2.map(function (f, i) {
          return { kind: 'layer', axis: f.axis, slice: f.slice,
                   dir: (i % 2 === 0) ? 1 : -1 };
        });
      }
    },
    triaxis: {
      label: '三轴巡礼 · xyz 循环',
      wholeMul: 1.15, layerMul: 1.0, pauseMul: 0.8,
      build: function () {
        return [
          { kind: 'whole', axis: 'x', dir: 1 },
          { kind: 'layer', axis: 'x', slice: 1, dir: 1 },
          { kind: 'whole', axis: 'y', dir: -1 },
          { kind: 'layer', axis: 'y', slice: 1, dir: 1 },
          { kind: 'whole', axis: 'z', dir: 1 },
          { kind: 'layer', axis: 'z', slice: 1, dir: -1 }
        ];
      },
      build2: function () {
        /* 2 格 "三轴巡礼"：每轴一次整体旋转 + 一次外侧面转（右/顶/后）*/
        return [
          { kind: 'whole', axis: 'x', dir: 1 },
          { kind: 'layer', axis: 'x', slice: 1, dir: 1 },  /* R */
          { kind: 'whole', axis: 'y', dir: -1 },
          { kind: 'layer', axis: 'y', slice: 1, dir: 1 },  /* U */
          { kind: 'whole', axis: 'z', dir: 1 },
          { kind: 'layer', axis: 'z', slice: 1, dir: -1 }  /* B */
        ];
      }
    },
    alt_corners: {
      label: '对角反转 · 顶底交替',
      wholeMul: 1.0, layerMul: 0.85, pauseMul: 0.7,
      build: function () {
        return [
          { kind: 'layer', axis: 'y', slice: 2, dir: 1 },
          { kind: 'layer', axis: 'y', slice: 0, dir: -1 },
          { kind: 'whole', axis: 'y', dir: -1 },
          { kind: 'layer', axis: 'x', slice: 2, dir: 1 },
          { kind: 'layer', axis: 'x', slice: 0, dir: -1 },
          { kind: 'whole', axis: 'x', dir: 1 },
          { kind: 'layer', axis: 'z', slice: 2, dir: 1 },
          { kind: 'layer', axis: 'z', slice: 0, dir: -1 },
          { kind: 'whole', axis: 'z', dir: -1 }
        ];
      },
      build2: function () {
        /* 2 格 "对角反转"：顶/底、右/左、后/前 分别反向拧 + 夹整体翻滚 */
        return [
          { kind: 'layer', axis: 'y', slice: 1, dir: 1 },   /* U */
          { kind: 'layer', axis: 'y', slice: 0, dir: -1 },  /* D */
          { kind: 'whole', axis: 'y', dir: -1 },
          { kind: 'layer', axis: 'x', slice: 1, dir: 1 },   /* R */
          { kind: 'layer', axis: 'x', slice: 0, dir: -1 },  /* L */
          { kind: 'whole', axis: 'x', dir: 1 },
          { kind: 'layer', axis: 'z', slice: 1, dir: 1 },   /* B */
          { kind: 'layer', axis: 'z', slice: 0, dir: -1 },  /* F */
          { kind: 'whole', axis: 'z', dir: -1 }
        ];
      }
    },
    random: {
      label: '随机 · 每轮不同',
      wholeMul: 0.9, layerMul: 0.9, pauseMul: 0.65,
      regenerate: true,
      build: function () {
        var axes = ['x', 'y', 'z'], slices = [0, 1, 2], out = [];
        for (var i = 0; i < 16; i++) {
          if (Math.random() < 0.35) {
            out.push({ kind: 'whole', axis: _pick(axes),
                       dir: Math.random() < 0.5 ? 1 : -1 });
          } else {
            out.push({ kind: 'layer', axis: _pick(axes), slice: _pick(slices),
                       dir: Math.random() < 0.5 ? 1 : -1 });
          }
        }
        return out;
      },
      build2: function () {
        /* 2 格 "随机"：slice 只在 {0,1} 取（2 格真实面），其他概率保持 3 格一致 */
        var axes = ['x', 'y', 'z'], slices = [0, 1], out = [];
        for (var i = 0; i < 16; i++) {
          if (Math.random() < 0.35) {
            out.push({ kind: 'whole', axis: _pick(axes),
                       dir: Math.random() < 0.5 ? 1 : -1 });
          } else {
            out.push({ kind: 'layer', axis: _pick(axes), slice: _pick(slices),
                       dir: Math.random() < 0.5 ? 1 : -1 });
          }
        }
        return out;
      }
    },
    idle_breath: {
      label: '禅意呼吸 · 超慢整体',
      wholeMul: 3.0, layerMul: 1.0, pauseMul: 2.0,
      build: function () {
        return [
          { kind: 'whole', axis: 'x', dir: 1 },
          { kind: 'whole', axis: 'y', dir: -1 },
          { kind: 'whole', axis: 'z', dir: 1 },
          { kind: 'whole', axis: 'y', dir: 1 }
        ];
      }
      /* 纯整体旋转，2 格无需独立 build2 */
    }
  };

  /* 3 格步序列 → 2 格自动转换（兜底，仅当某 choreo 没定义 build2 时使用）
       whole  → 保留
       layer slice=0 → 保留（前/左/下等外侧面）
       layer slice=2 → slice=1（对侧外面）
       layer slice=1 → 丢弃（2×2×2 无中层，不注水） */
  function _auto3to2(steps) {
    var out = [];
    for (var i = 0; i < steps.length; i++) {
      var s = steps[i];
      if (s.kind === 'whole') { out.push(s); continue; }
      if (s.slice === 0) { out.push(s); continue; }
      if (s.slice === 2) {
        out.push({ kind: 'layer', axis: s.axis, slice: 1, dir: s.dir });
        continue;
      }
      /* slice === 1 → 丢弃 */
    }
    /* 全被筛空 → 兜一个整体 Y 旋转，避免死循环 */
    if (out.length === 0) out.push({ kind: 'whole', axis: 'y', dir: -1 });
    return out;
  }
  function _resolveChoreo() {
    return CHOREOS[params.twist_choreography] || CHOREOS.classic;
  }

  var params = {};
  function resetParams() { for (var k in DEFAULTS) params[k] = DEFAULTS[k]; }
  resetParams();

  var _refs = {
    sphereUniforms: null, glowUniforms: null,
    topMat: null, midMat: null, botMat: null,
    edgeMat: null, cubeGroup: null,
    camera: null, glowSphere: null, sphereMesh: null,
    ambientLight: null, keyLight: null,
    bgEl: null,                      // 圆形衬底 DOM 元素
    ppUniforms: null,                // 后处理 shader uniforms
    renderTarget: null,              // 后处理 RenderTarget
    onChoreographyChange: null       // 切换拧转编排时的回调（init 中赋值）
  };

  /* ── Backdrop helpers (圆形衬底) ── */
  function _hexToRgba(hex, a) {
    var r = parseInt(hex.slice(1, 3), 16);
    var g = parseInt(hex.slice(3, 5), 16);
    var b = parseInt(hex.slice(5, 7), 16);
    return 'rgba(' + r + ',' + g + ',' + b + ',' + a + ')';
  }
  /* ── Hit area (点击热区) helpers ──
     E 款 wrap 固定 156×156。调整 --dazhi-hit-size CSS 变量即可让 button（热区）
     独立缩放，不影响 canvas 视觉大小。data-hit-show 控制虚线描边可见性。
     调试面板预览没有真实的 wrap，所以 document 里找不到时直接跳过。 */
  function _applyHitArea() {
    var wrap = document.getElementById('dazhi-float-wrap');
    if (!wrap) return;
    var WRAP_PX = 156; /* 与 _partial_dazhi_float.html 的 E 款尺寸一致 */
    var scale = Math.max(0.2, Math.min(1.0, params.hit_area_scale || 1.0));
    var px = Math.round(WRAP_PX * scale);
    wrap.style.setProperty('--dazhi-hit-size', px + 'px');
    wrap.setAttribute('data-hit-show', params.hit_area_show ? '1' : '0');
  }

  function _updateBg() {
    var el = _refs.bgEl;
    if (!el) return;
    var cc = _hexToRgba(params.bg_color_center, params.bg_opacity);
    var ce = _hexToRgba(params.bg_color_edge, params.bg_opacity * 0.55);
    var sz = Math.round(params.bg_size * 100);
    var cx = Math.round(params.bg_center_x);
    var cy = Math.round(params.bg_center_y);
    el.style.background =
      'radial-gradient(circle at ' + cx + '% ' + cy + '%, ' + cc + ' 0%, ' + ce + ' ' + sz + '%, transparent 100%)';
    el.style.transform = 'scale(' + params.bg_scale + ')';
  }

  function applyParam(key, value) {
    params[key] = value;

    /* 点击热区纯 DOM 操作，不依赖 WebGL 初始化；必须走在 early-return 之前 */
    if (key === 'hit_area_scale' || key === 'hit_area_show') {
      _applyHitArea();
      return;
    }

    if (!_refs.sphereUniforms) return;

    switch (key) {
      case 'sphere_deform_broad':  _refs.sphereUniforms.uDeformBroad.value  = value; break;
      case 'sphere_deform_medium': _refs.sphereUniforms.uDeformMedium.value = value; break;
      case 'sphere_deform_fine':   _refs.sphereUniforms.uDeformFine.value   = value; break;
      case 'sphere_brightness':    _refs.sphereUniforms.uBrightness.value   = value; break;
      case 'sphere_saturation':    _refs.sphereUniforms.uSaturation.value   = value; break;
      case 'sphere_edge_alpha':    _refs.sphereUniforms.uEdgeAlpha.value    = value; break;
      case 'sphere_scale':
        if (_refs.sphereMesh) _refs.sphereMesh.scale.set(value, value, value);
        break;

      case 'glow_intensity':  _refs.glowUniforms.uGlowIntensity.value = value; break;
      case 'glow_falloff':    _refs.glowUniforms.uGlowFalloff.value   = value; break;
      case 'glow_scale':
        if (_refs.glowSphere) _refs.glowSphere.scale.set(value, value, value);
        break;

      case 'cube_opacity_top':  if (_refs.topMat) _refs.topMat.opacity = value; break;
      case 'cube_opacity_mid':  if (_refs.midMat) _refs.midMat.opacity = value; break;
      case 'cube_opacity_bot':  if (_refs.botMat) _refs.botMat.opacity = value; break;
      case 'cube_emissive_top': if (_refs.topMat) _refs.topMat.emissiveIntensity = value; break;
      case 'cube_emissive_mid': if (_refs.midMat) _refs.midMat.emissiveIntensity = value; break;
      case 'cube_emissive_bot': if (_refs.botMat) _refs.botMat.emissiveIntensity = value; break;
      case 'cube_env_intensity':
        if (_refs.topMat) _refs.topMat.envMapIntensity = value;
        if (_refs.midMat) _refs.midMat.envMapIntensity = value;
        if (_refs.botMat) _refs.botMat.envMapIntensity = value;
        break;

      case 'cube_color_top':      if (_refs.topMat) _refs.topMat.color.set(value); break;
      case 'cube_color_mid':      if (_refs.midMat) _refs.midMat.color.set(value); break;
      case 'cube_color_bot':      if (_refs.botMat) _refs.botMat.color.set(value); break;
      case 'cube_glow_color_top': if (_refs.topMat) _refs.topMat.emissive.set(value); break;
      case 'cube_glow_color_mid': if (_refs.midMat) _refs.midMat.emissive.set(value); break;
      case 'cube_glow_color_bot': if (_refs.botMat) _refs.botMat.emissive.set(value); break;

      case 'cube_scale':
        if (_refs.cubeGroup) _refs.cubeGroup.scale.set(value, value, value);
        break;

      /* 切换魔方类型（3 格 / 2 格）：重建子方块 · 保留全部材质与编排参数 */
      case 'cube_size':
        if (typeof _refs.onCubeSizeChange === 'function') {
          _refs.onCubeSizeChange();
        }
        break;

      case 'edge_opacity': if (_refs.edgeMat) _refs.edgeMat.opacity = value; break;
      case 'edge_color':   if (_refs.edgeMat) _refs.edgeMat.color.set(value); break;

      case 'camera_distance':
        if (_refs.camera) _refs.camera.position.z = value;
        break;
      case 'camera_fov':
        /* 改 fov 后必须 updateProjectionMatrix，否则投影矩阵不更新、画面不变 */
        if (_refs.camera) {
          _refs.camera.fov = value;
          _refs.camera.updateProjectionMatrix();
        }
        break;
      case 'light_ambient':
        if (_refs.ambientLight) _refs.ambientLight.intensity = value;
        break;
      case 'light_key':
        if (_refs.keyLight) _refs.keyLight.intensity = value;
        break;

      /* anim_speed and color_drift are read in the animate loop — no direct ref needed */

      case 'bg_color_center':
      case 'bg_color_edge':
      case 'bg_opacity':
      case 'bg_size':
      case 'bg_scale':
      case 'bg_center_x':
      case 'bg_center_y':
        _updateBg();
        break;

      case 'pp_saturation':  if (_refs.ppUniforms) _refs.ppUniforms.uSaturation.value = value; break;
      case 'pp_contrast':    if (_refs.ppUniforms) _refs.ppUniforms.uContrast.value   = value; break;
      case 'pp_brightness':  if (_refs.ppUniforms) _refs.ppUniforms.uBrightness.value = value; break;
      case 'pp_vignette':    if (_refs.ppUniforms) _refs.ppUniforms.uVignette.value   = value; break;

      /* ── 模块总开关：可见性由 animate loop 每帧应用，这里仅处理衬底 DOM ── */
      case 'enable_sphere':
      case 'enable_glow':
      case 'enable_cube':
      case 'enable_post':
        /* 由 animate loop 读 params.* 决定 visible/pass,无需在此直接操作 */
        break;
      case 'enable_backdrop':
        if (_refs.bgEl) _refs.bgEl.style.display = value ? 'block' : 'none';
        break;

      /* 切换拧转编排：立即中止当前动作并从新序列开头开始 */
      case 'twist_choreography':
        if (typeof _refs.onChoreographyChange === 'function') {
          _refs.onChoreographyChange();
        }
        break;
    }
  }

  function applyParams(obj) {
    for (var k in obj) {
      if (obj.hasOwnProperty(k) && DEFAULTS.hasOwnProperty(k)) applyParam(k, obj[k]);
    }
  }

  /* ==================================================================== */
  var NOISE_GLSL = [
    'vec3 mod289v3(vec3 x){return x-floor(x*(1.0/289.0))*289.0;}',
    'vec4 mod289v4(vec4 x){return x-floor(x*(1.0/289.0))*289.0;}',
    'vec4 permute(vec4 x){return mod289v4(((x*34.0)+10.0)*x);}',
    'vec4 taylorInvSqrt(vec4 r){return 1.79284291400159-0.85373472095314*r;}',
    '',
    'float snoise(vec3 v){',
    '  const vec2 C=vec2(1.0/6.0,1.0/3.0);',
    '  const vec4 D=vec4(0.0,0.5,1.0,2.0);',
    '  vec3 i=floor(v+dot(v,C.yyy));',
    '  vec3 x0=v-i+dot(i,C.xxx);',
    '  vec3 g=step(x0.yzx,x0.xyz);',
    '  vec3 l=1.0-g;',
    '  vec3 i1=min(g.xyz,l.zxy);',
    '  vec3 i2=max(g.xyz,l.zxy);',
    '  vec3 x1=x0-i1+C.xxx;',
    '  vec3 x2=x0-i2+C.yyy;',
    '  vec3 x3=x0-D.yyy;',
    '  i=mod289v3(i);',
    '  vec4 p=permute(permute(permute(',
    '    i.z+vec4(0.0,i1.z,i2.z,1.0))',
    '    +i.y+vec4(0.0,i1.y,i2.y,1.0))',
    '    +i.x+vec4(0.0,i1.x,i2.x,1.0));',
    '  float n_=0.142857142857;',
    '  vec3 ns=n_*D.wyz-D.xzx;',
    '  vec4 j=p-49.0*floor(p*ns.z*ns.z);',
    '  vec4 x_=floor(j*ns.z);',
    '  vec4 y_=floor(j-7.0*x_);',
    '  vec4 x=x_*ns.x+ns.yyyy;',
    '  vec4 y=y_*ns.x+ns.yyyy;',
    '  vec4 h=1.0-abs(x)-abs(y);',
    '  vec4 b0=vec4(x.xy,y.xy);',
    '  vec4 b1=vec4(x.zw,y.zw);',
    '  vec4 s0=floor(b0)*2.0+1.0;',
    '  vec4 s1=floor(b1)*2.0+1.0;',
    '  vec4 sh=-step(h,vec4(0.0));',
    '  vec4 a0=b0.xzyw+s0.xzyw*sh.xxyy;',
    '  vec4 a1=b1.xzyw+s1.xzyw*sh.zzww;',
    '  vec3 p0=vec3(a0.xy,h.x);',
    '  vec3 p1=vec3(a0.zw,h.y);',
    '  vec3 p2=vec3(a1.xy,h.z);',
    '  vec3 p3=vec3(a1.zw,h.w);',
    '  vec4 norm=taylorInvSqrt(vec4(dot(p0,p0),dot(p1,p1),dot(p2,p2),dot(p3,p3)));',
    '  p0*=norm.x;p1*=norm.y;p2*=norm.z;p3*=norm.w;',
    '  vec4 m=max(0.6-vec4(dot(x0,x0),dot(x1,x1),dot(x2,x2),dot(x3,x3)),0.0);',
    '  m=m*m;',
    '  return 42.0*dot(m*m,vec4(dot(p0,x0),dot(p1,x1),dot(p2,x2),dot(p3,x3)));',
    '}',
    '',
    'float fbm(vec3 p){',
    '  float f=0.0;',
    '  f+=0.5000*snoise(p); p*=2.01;',
    '  f+=0.2500*snoise(p); p*=2.02;',
    '  f+=0.1250*snoise(p);',
    '  return f;',
    '}'
  ].join('\n');

  var SPHERE_VS = [
    'uniform float uTime;',
    'uniform float uDeformBroad;',
    'uniform float uDeformMedium;',
    'uniform float uDeformFine;',
    'varying vec3 vNormal;',
    'varying vec3 vPos;',
    'varying float vDisp;',
    '', NOISE_GLSL, '',
    'void main(){',
    '  vNormal = normal;',
    '  vPos   = position;',
    '  vec3 np = position * 1.6 + uTime * 0.25;',
    '  float d = fbm(np) * uDeformBroad;',
    '  d += snoise(position * 3.5 + uTime * 0.45) * uDeformMedium;',
    '  d += snoise(position * 7.0 - uTime * 0.60) * uDeformFine;',
    '  vDisp = d;',
    '  vec3 pos = position + normal * d;',
    '  gl_Position = projectionMatrix * modelViewMatrix * vec4(pos, 1.0);',
    '}'
  ].join('\n');

  var SPHERE_FS = [
    'uniform float uTime;',
    'uniform float uBrightness;',
    'uniform float uSaturation;',
    'uniform float uEdgeAlpha;',
    'varying vec3 vNormal;',
    'varying vec3 vPos;',
    'varying float vDisp;',
    '', NOISE_GLSL, '',
    'void main(){',
    '  float f = dot(normalize(vNormal), vec3(0.0, 0.0, 1.0)) * 0.5 + 0.5;',
    '  float fl1 = fbm(vPos * 2.2 + vec3(uTime * 0.13, uTime * 0.09, 0.0));',
    '  float fl2 = snoise(vPos * 1.8 + vec3(0.0, uTime * 0.11, uTime * 0.07));',
    '  float fl3 = snoise(vPos * 3.2 - vec3(uTime * 0.08, 0.0, uTime * 0.12));',
    '  float t1 = fl1 * 0.5 + 0.5;',
    '  float t2 = fl2 * 0.5 + 0.5;',
    '  float t3 = fl3 * 0.5 + 0.5;',
    '  vec3 pink     = vec3(0.95, 0.75, 0.92);',
    '  vec3 lavender = vec3(0.74, 0.62, 1.00);',
    '  vec3 violet   = vec3(0.55, 0.38, 0.88);',
    '  vec3 cyan     = vec3(0.42, 0.78, 0.98);',
    '  vec3 blue     = vec3(0.42, 0.55, 0.95);',
    '  vec3 plum     = vec3(0.65, 0.45, 0.90);',
    '  vec3 c = mix(pink, lavender, smoothstep(0.25, 0.75, t1));',
    '  c = mix(c, violet, smoothstep(0.35, 0.80, t2) * 0.55);',
    '  c = mix(c, cyan,   smoothstep(0.30, 0.65, t3) * 0.45);',
    '  c = mix(c, mix(plum, blue, t1), (1.0 - f) * 0.40);',
    '  float swirl = snoise(vPos * 4.5 + vec3(uTime * 0.18, -uTime * 0.13, uTime * 0.08));',
    '  c = mix(c, lavender, smoothstep(0.15, 0.85, swirl) * 0.25);',
    '  float gP = max(0.0, c.g - max(c.r, c.b));',
    '  float rP = max(0.0, c.r - max(c.g, c.b));',
    '  c.g -= gP * 0.7;',
    '  c.r -= rP * 0.5;',
    '  c += vec3(0.10, 0.08, 0.14) * vDisp * 7.0;',
    '  float cGlow = f * f;',
    '  c = c * (0.82 + 0.48 * cGlow);',
    '  float rim = 1.0 - abs(f * 2.0 - 1.0);',
    '  c += vec3(0.07, 0.05, 0.11) * rim;',
    '  float gray = dot(c, vec3(0.299, 0.587, 0.114));',
    '  c += (c - gray) * uSaturation;',
    '  c *= uBrightness;',
    '  c = clamp(c, 0.0, 1.0);',
    '  float en = snoise(vPos * 4.0 + uTime * 0.15) * 0.12;',
    '  float ct = smoothstep(0.35, 0.92, f + en) * 0.30;',
    '  float alpha = (uEdgeAlpha - ct) * smoothstep(0.0, 0.42, f + en * 0.5);',
    '  gl_FragColor = vec4(c, clamp(alpha, 0.0, 1.0));',
    '}'
  ].join('\n');

  var GLOW_VS = [
    'varying vec3 vGN;',
    'void main(){',
    '  vGN = normalize(normalMatrix * normal);',
    '  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);',
    '}'
  ].join('\n');

  var GLOW_FS = [
    'uniform float uTime;',
    'uniform float uGlowIntensity;',
    'uniform float uGlowFalloff;',
    'varying vec3 vGN;',
    'void main(){',
    '  float d = dot(vGN, vec3(0.0, 0.0, 1.0));',
    '  float rim = clamp(1.0 - d, 0.0, 1.0);',
    '  float intensity = pow(rim, uGlowFalloff);',
    '  vec3 gc = mix(vec3(0.72, 0.55, 0.98), vec3(0.50, 0.68, 1.0), d * 0.5 + 0.5);',
    '  gc += vec3(0.10, 0.06, 0.15) * sin(uTime * 0.3) * 0.5;',
    '  gl_FragColor = vec4(gc, intensity * uGlowIntensity);',
    '}'
  ].join('\n');

  /* ── Post-processing shaders ── */
  var PP_VS = [
    'varying vec2 vUv;',
    'void main(){',
    '  vUv = uv;',
    '  gl_Position = vec4(position.xy, 0.0, 1.0);',
    '}'
  ].join('\n');

  var PP_FS = [
    'uniform sampler2D tDiffuse;',
    'uniform float uSaturation;',
    'uniform float uContrast;',
    'uniform float uBrightness;',
    'uniform float uVignette;',
    'varying vec2 vUv;',
    'void main(){',
    '  vec4 tex = texture2D(tDiffuse, vUv);',
    '  tex.rgb *= uBrightness;',
    '  tex.rgb = (tex.rgb - 0.5) * uContrast + 0.5;',
    '  float luma = dot(tex.rgb, vec3(0.299, 0.587, 0.114));',
    '  tex.rgb = mix(vec3(luma), tex.rgb, uSaturation);',
    '  float d = distance(vUv, vec2(0.5));',
    '  tex.rgb *= 1.0 - uVignette * d * d * 2.0;',
    '  tex.rgb = max(tex.rgb, 0.0);',
    '  gl_FragColor = tex;',
    '}'
  ].join('\n');

  /* ==================================================================== */

  var instance = null;

  function init(canvas, overrideSize) {
    if (typeof THREE === 'undefined') return;
    dispose();

    var wrap = document.getElementById('dazhi-float-wrap');
    var isLarge = wrap && wrap.getAttribute('data-orb-style') === 'E';
    var size = overrideSize || (isLarge ? 156 : 52);
    canvas.width = size; canvas.height = size;

    var scene  = new THREE.Scene();
    var camera = new THREE.PerspectiveCamera(params.camera_fov || 50, 1, 0.1, 100);
    camera.position.z = params.camera_distance;

    var renderer = new THREE.WebGLRenderer({
      canvas: canvas, alpha: true, antialias: true,
      /* 必须开启才能可靠地 toBlob/toDataURL 读回 WebGL 帧（用于 PNG 序列导出）；
         320px 画布下性能开销可忽略 */
      preserveDrawingBuffer: true
    });
    renderer.setSize(size, size);
    renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
    renderer.setClearColor(0x000000, 0);
    renderer.autoClear = false;  /* 多 pass 渲染需手动 clear */

    /* Lighting */
    var ambientLight = new THREE.AmbientLight(0xffffff, params.light_ambient);
    scene.add(ambientLight);
    var keyLight = new THREE.DirectionalLight(0xffffff, params.light_key);
    keyLight.position.set(1, 2, 5); scene.add(keyLight);
    var fillL = new THREE.DirectionalLight(0xc4b5fd, 0.65);
    fillL.position.set(-2, -1, 3); scene.add(fillL);
    var rimL = new THREE.DirectionalLight(0x7dd3fc, 0.50);
    rimL.position.set(2, 0, -3); scene.add(rimL);
    var botL = new THREE.DirectionalLight(0xe879f9, 0.30);
    botL.position.set(0, -3, 1); scene.add(botL);

    /* Environment map */
    var pmrem = new THREE.PMREMGenerator(renderer);
    var envScene = new THREE.Scene();
    envScene.background = new THREE.Color(0x1a0a2e);
    var el1 = new THREE.PointLight(0xc084fc, 3); el1.position.set(3, 3, 3); envScene.add(el1);
    var el2 = new THREE.PointLight(0x7dd3fc, 2); el2.position.set(-3, -1, 3); envScene.add(el2);
    var el3 = new THREE.PointLight(0xe879f9, 1.5); el3.position.set(0, -3, -2); envScene.add(el3);
    scene.environment = pmrem.fromScene(envScene).texture;
    pmrem.dispose();

    var clock = new THREE.Clock();
    var timeUniform = { value: 0 };

    var sphereUniforms = {
      uTime: timeUniform,
      uDeformBroad:  { value: params.sphere_deform_broad },
      uDeformMedium: { value: params.sphere_deform_medium },
      uDeformFine:   { value: params.sphere_deform_fine },
      uBrightness:   { value: params.sphere_brightness },
      uSaturation:   { value: params.sphere_saturation },
      uEdgeAlpha:    { value: params.sphere_edge_alpha }
    };
    var glowUniforms = {
      uTime: timeUniform,
      uGlowIntensity: { value: params.glow_intensity },
      uGlowFalloff:   { value: params.glow_falloff }
    };

    /* Glow sphere */
    var glowSphere = new THREE.Mesh(
      new THREE.SphereGeometry(1.25, 32, 32),
      new THREE.ShaderMaterial({
        uniforms: glowUniforms,
        vertexShader: GLOW_VS, fragmentShader: GLOW_FS,
        transparent: true, side: THREE.FrontSide, depthWrite: false
      })
    );
    glowSphere.renderOrder = -1;
    glowSphere.scale.set(params.glow_scale, params.glow_scale, params.glow_scale);
    scene.add(glowSphere);

    /* Organic sphere — renderOrder 0, behind cubes */
    var sphere = new THREE.Mesh(
      new THREE.SphereGeometry(0.92, 64, 64),
      new THREE.ShaderMaterial({
        uniforms: sphereUniforms,
        vertexShader: SPHERE_VS, fragmentShader: SPHERE_FS,
        transparent: true, side: THREE.DoubleSide, depthWrite: false
      })
    );
    sphere.renderOrder = 0;
    sphere.scale.set(params.sphere_scale, params.sphere_scale, params.sphere_scale);
    scene.add(sphere);

    /* Crystal Rubik's Cube */
    var cubeGroup = new THREE.Group();
    cubeGroup.rotation.x = 28 * Math.PI / 180;
    cubeGroup.rotation.y = Math.PI / 4;
    scene.add(cubeGroup);

    var innerGroup = new THREE.Group();
    cubeGroup.add(innerGroup);
    var slicePivot = new THREE.Group();
    innerGroup.add(slicePivot);

    var SP = 0.24;
    var POSITIONS_3 = [-SP, 0, SP];
    var POSITIONS_2 = [-SP / 2, SP / 2];
    /* 当前激活的坐标表（3 格 = POSITIONS_3，2 格 = POSITIONS_2）——
       buildSubCubes 每次切换时更新；state machine / 吸附函数全部读这一份。 */
    var POSITIONS = POSITIONS_3;
    var cubeGeom = new THREE.BoxGeometry(0.19, 0.19, 0.19);
    var edgesGeom = new THREE.EdgesGeometry(cubeGeom);

    var topMat = new THREE.MeshPhysicalMaterial({
      color: params.cube_color_top, transparent: true, opacity: params.cube_opacity_top,
      depthWrite: true,
      roughness: 0.05, metalness: 0.05,
      clearcoat: 1.0, clearcoatRoughness: 0.0,
      emissive: params.cube_glow_color_top, emissiveIntensity: params.cube_emissive_top,
      envMapIntensity: params.cube_env_intensity, side: THREE.DoubleSide
    });
    var midMat = new THREE.MeshPhysicalMaterial({
      color: params.cube_color_mid, transparent: true, opacity: params.cube_opacity_mid,
      depthWrite: true,
      roughness: 0.05, metalness: 0.05,
      clearcoat: 1.0, clearcoatRoughness: 0.0,
      emissive: params.cube_glow_color_mid, emissiveIntensity: params.cube_emissive_mid,
      envMapIntensity: params.cube_env_intensity, side: THREE.DoubleSide
    });
    var botMat = new THREE.MeshPhysicalMaterial({
      color: params.cube_color_bot, transparent: true, opacity: params.cube_opacity_bot,
      depthWrite: true,
      roughness: 0.05, metalness: 0.05,
      clearcoat: 1.0, clearcoatRoughness: 0.0,
      emissive: params.cube_glow_color_bot, emissiveIntensity: params.cube_emissive_bot,
      envMapIntensity: params.cube_env_intensity, side: THREE.DoubleSide
    });
    var edgeMat = new THREE.LineBasicMaterial({
      color: params.edge_color, transparent: true, opacity: params.edge_opacity
    });

    /* Store refs */
    _refs.sphereUniforms = sphereUniforms;
    _refs.glowUniforms = glowUniforms;
    _refs.topMat = topMat; _refs.midMat = midMat; _refs.botMat = botMat;
    _refs.edgeMat = edgeMat; _refs.cubeGroup = cubeGroup;
    _refs.camera = camera; _refs.glowSphere = glowSphere; _refs.sphereMesh = sphere;
    _refs.ambientLight = ambientLight; _refs.keyLight = keyLight;

    /* ── Post-processing pipeline ── */
    var pixelRatio = Math.min(2, window.devicePixelRatio || 1);
    var rtW = Math.round(size * pixelRatio);
    var rtH = Math.round(size * pixelRatio);
    var renderTarget = new THREE.WebGLRenderTarget(rtW, rtH, {
      minFilter: THREE.LinearFilter,
      magFilter: THREE.LinearFilter,
      format: THREE.RGBAFormat
    });
    _refs.renderTarget = renderTarget;

    var ppUniforms = {
      tDiffuse:     { value: renderTarget.texture },
      uSaturation:  { value: params.pp_saturation },
      uContrast:    { value: params.pp_contrast },
      uBrightness:  { value: params.pp_brightness },
      uVignette:    { value: params.pp_vignette }
    };
    _refs.ppUniforms = ppUniforms;

    var ppMat = new THREE.ShaderMaterial({
      uniforms: ppUniforms,
      vertexShader: PP_VS,
      fragmentShader: PP_FS,
      transparent: true,
      depthWrite: false,
      depthTest: false
    });
    var ppQuad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), ppMat);
    var ppScene = new THREE.Scene();
    ppScene.add(ppQuad);
    var ppCamera = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);

    /* Backdrop — 圆形衬底 (CSS radial-gradient behind canvas) */
    var bgDiv = document.createElement('div');
    bgDiv.className = 'dazhi-orb-e-backdrop';
    bgDiv.style.cssText = 'position:absolute;inset:0;border-radius:50%;pointer-events:none;z-index:0;';
    var parentEl = canvas.parentElement;
    if (parentEl) {
      /* 确保 canvas 在衬底之上 */
      canvas.style.position = 'relative';
      canvas.style.zIndex = '1';
      parentEl.insertBefore(bgDiv, canvas);
    }
    _refs.bgEl = bgDiv;
    _updateBg();
    if (params.enable_backdrop === false) bgDiv.style.display = 'none';

    /* 同步当前 hit_area_* 参数到 wrap DOM（调试面板无真实 wrap 时为 no-op） */
    _applyHitArea();

    /* 子方块数组（构建/重建时被 buildSubCubes 填充） */
    var allCubes = [];

    /* 根据 params.cube_size 构建子方块：
         3 格 = 27 块 · 坐标表 POSITIONS_3 · 按 iy 分层（iy=2 top、iy=1 mid、iy=0 bot）
         2 格 = 8 块  · 坐标表 POSITIONS_2（居中对称 {-SP/2, +SP/2}）· 上半 top 材质、下半 mid 材质
       参数（颜色/材质/透明度/编排名）100% 继承，但几何布局与 layer 切片都独立。 */
    function buildSubCubes() {
      var size = (params.cube_size === 2) ? 2 : 3;
      POSITIONS = (size === 2) ? POSITIONS_2 : POSITIONS_3;
      var N = POSITIONS.length;  /* 3 或 2 */
      var topIdx = N - 1;        /* 顶层 iy：3 格 = 2，2 格 = 1 */
      for (var iy = 0; iy < N; iy++) {
        for (var ix = 0; ix < N; ix++) {
          for (var iz = 0; iz < N; iz++) {
            var mat;
            if (size === 2) {
              /* 2 格：上半（iy=topIdx=1）top · 下半（iy=0）mid · bot 材质不使用（参数保留） */
              mat = (iy === topIdx) ? topMat : midMat;
            } else {
              /* 3 格：原三层语义 */
              mat = (iy === 2) ? topMat : (iy === 1) ? midMat : botMat;
            }
            var m = new THREE.Mesh(cubeGeom, mat);
            m.renderOrder = 1;
            m.position.set(POSITIONS[ix], POSITIONS[iy], POSITIONS[iz]);
            var edgeSeg = new THREE.LineSegments(edgesGeom, edgeMat);
            edgeSeg.renderOrder = 2;
            m.add(edgeSeg);
            innerGroup.add(m); allCubes.push(m);
          }
        }
      }
    }

    /* 把任意浮点坐标吸附回当前 POSITIONS 表中最近的那个值。
       layer 拧转完成后必须吸附，防止 sin/cos 累积误差让块"偏位"，下次取层就挑不中。
       3 格 grid step = SP；2 格 grid step = SP（但位置集不同），所以必须用"最近点"而不是 round/SP。 */
    function snapToGrid(val) {
      var best = POSITIONS[0], bestDist = Math.abs(val - best);
      for (var i = 1; i < POSITIONS.length; i++) {
        var d = Math.abs(val - POSITIONS[i]);
        if (d < bestDist) { best = POSITIONS[i]; bestDist = d; }
      }
      return best;
    }

    buildSubCubes();
    cubeGroup.scale.set(params.cube_scale, params.cube_scale, params.cube_scale);

    /* ════════════════════════════════════════════════════════════════════
       Animation — 可编排拧转 state machine
       ────────────────────────────────────────────────────────────────────
       状态循环：pause → (whole | layer) → pause → (...) → ...
       下一步类型由 params.twist_choreography 指定的编排决定。
       whole 采用四元数 slerp，支持任意轴；layer 支持 ±90° 方向。
       ════════════════════════════════════════════════════════════════════ */
    var HALF_PI = Math.PI / 2;
    var WHOLE_DUR = 0.76, LAYER_DUR = 0.64, PAUSE_DUR = 0.40;

    /* 当前编排的缓存步序列：编排名或 cube_size 变化都要重建 */
    var choreoSteps = null, choreoId = null, choreoSizeId = null;
    function ensureChoreoSteps() {
      var choreo = _resolveChoreo();
      var sizeNow = (params.cube_size === 2) ? 2 : 3;
      if (choreoId !== params.twist_choreography || choreoSizeId !== sizeNow || !choreoSteps) {
        var usedBuild2 = false;
        if (sizeNow === 2) {
          if (typeof choreo.build2 === 'function') {
            choreoSteps = choreo.build2(); usedBuild2 = true;
          } else {
            choreoSteps = _auto3to2(choreo.build());
          }
        } else {
          choreoSteps = choreo.build();
        }
        choreoId = params.twist_choreography;
        choreoSizeId = sizeNow;
        try {
          if (_debug) console.log('[dazhi2x2] choreo rebuilt | size=' + sizeNow +
                      ' | id=' + params.twist_choreography +
                      ' | path=' + (sizeNow === 2 ? (usedBuild2 ? 'build2' : 'auto3to2') : 'build3') +
                      ' | steps=' + choreoSteps.length, choreoSteps);
        } catch (e) {}
      }
      return { choreo: choreo, steps: choreoSteps };
    }

    var st = {
      mode: 'pause', phaseTime: 0,
      stepIdx: 0,
      /* whole 阶段状态 */
      wholeQuatStart: null, wholeQuatEnd: null,
      /* layer 阶段状态 */
      activeCubes: null, twistAxis: null, twistDir: 1
    };

    var _tmpQuat = new THREE.Quaternion();
    var _tmpAxis = new THREE.Vector3();

    function getCubesInSlice(axis, sliceIdx) {
      var coord = POSITIONS[sliceIdx], out = [];
      for (var i = 0; i < allCubes.length; i++) {
        var cube = allCubes[i];
        if (cube.parent !== innerGroup) continue;
        var val = (axis === 'x') ? cube.position.x : (axis === 'y') ? cube.position.y : cube.position.z;
        if (Math.abs(val - coord) < 0.05) out.push(cube);
      }
      return out;
    }
    function easeOutCubic(x) { return 1 - Math.pow(1 - x, 3); }

    /* 把 slicePivot 上挂着的层块送回 innerGroup（发生在中途切换编排时） */
    function returnActiveCubes() {
      if (!st.activeCubes) return;
      for (var i = 0; i < st.activeCubes.length; i++) {
        slicePivot.remove(st.activeCubes[i]);
        innerGroup.add(st.activeCubes[i]);
      }
      slicePivot.rotation.set(0, 0, 0);
      st.activeCubes = null;
    }

    /* 供 applyParam('twist_choreography') 调用：即时中止当前动作，重建序列 */
    _refs.onChoreographyChange = function () {
      returnActiveCubes();
      st.mode = 'pause'; st.phaseTime = 0;
      st.stepIdx = 0;
      st.wholeQuatStart = st.wholeQuatEnd = null;
      choreoSteps = null; choreoId = null;  /* 触发 ensureChoreoSteps 重建 */
    };

    /* 供 applyParam('cube_size') 调用：切换 2×2×2 / 3×3×3 时重建子方块 · 复用全部材质/参数
       步骤：1) 归还 slicePivot 上的层块 · 2) 清空 innerGroup 里的所有子方块 · 3) 释放 Mesh 本体（几何体/材质共享不能 dispose）
              4) 重置 innerGroup 姿态 (quaternion) 保证 2/3 切换后观感一致 · 5) buildSubCubes() 重建 */
    _refs.onCubeSizeChange = function () {
      returnActiveCubes();
      st.mode = 'pause'; st.phaseTime = 0;
      st.stepIdx = 0;
      st.wholeQuatStart = st.wholeQuatEnd = null;
      for (var i = allCubes.length - 1; i >= 0; i--) {
        var m = allCubes[i];
        if (m.parent) m.parent.remove(m);
        /* 每块自带的 LineSegments 边缘也要移除；几何体/材质共享 → 不 dispose */
        while (m.children.length) m.remove(m.children[0]);
      }
      allCubes.length = 0;
      innerGroup.quaternion.identity();
      slicePivot.rotation.set(0, 0, 0);
      buildSubCubes();
      /* 清空编排缓存 → ensureChoreoSteps 下一次用对应 size 的 build2/build 重新生成 */
      choreoSteps = null; choreoId = null; choreoSizeId = null;
      try {
        if (_debug) console.log('[dazhi2x2] cube_size switched →', params.cube_size,
                    '| cubes rebuilt:', allCubes.length,
                    '| POSITIONS now:', POSITIONS.slice());
      } catch (e) {}
    };

    /* 开始下一步：从编排里取出 step 并设置对应 mode 初始状态。
       注意：ensureChoreoSteps 已经按当前 cube_size 生成了正确 slice 的步序列
             （2 格走 build2 或 _auto3to2，slice∈{0,1}；3 格走 build，slice∈{0,1,2}），
             所以这里不需要再做任何 slice 映射。 */
    function beginNextStep() {
      var ctx = ensureChoreoSteps();
      var choreo = ctx.choreo, steps = ctx.steps;

      /* 序列用完：回到开头；random 编排重新生成（按当前 size 重新选 build2/build） */
      if (st.stepIdx >= steps.length) {
        if (choreo.regenerate) {
          var sizeNow = (params.cube_size === 2) ? 2 : 3;
          if (sizeNow === 2) {
            choreoSteps = (typeof choreo.build2 === 'function')
              ? choreo.build2()
              : _auto3to2(choreo.build());
          } else {
            choreoSteps = choreo.build();
          }
          steps = choreoSteps;
        }
        st.stepIdx = 0;
      }
      var step = steps[st.stepIdx];
      st.stepIdx++;

      if (step.kind === 'whole') {
        st.mode = 'whole';
        _tmpAxis.set(
          step.axis === 'x' ? 1 : 0,
          step.axis === 'y' ? 1 : 0,
          step.axis === 'z' ? 1 : 0
        );
        _tmpQuat.setFromAxisAngle(_tmpAxis, HALF_PI * step.dir);
        st.wholeQuatStart = innerGroup.quaternion.clone();
        st.wholeQuatEnd = st.wholeQuatStart.clone().multiply(_tmpQuat);
      } else {
        st.mode = 'layer';
        st.twistAxis = step.axis;
        st.twistDir = step.dir || 1;
        slicePivot.rotation.set(0, 0, 0);
        st.activeCubes = getCubesInSlice(step.axis, step.slice);
        for (var i = 0; i < st.activeCubes.length; i++) {
          innerGroup.remove(st.activeCubes[i]);
          slicePivot.add(st.activeCubes[i]);
        }
        try {
          var _sz = (params.cube_size === 2) ? 2 : 3;
          if (_debug) console.log('[dazhi2x2] step#' + (st.stepIdx - 1) +
                      ' layer axis=' + step.axis + ' slice=' + step.slice +
                      ' dir=' + st.twistDir +
                      ' | size=' + _sz + ' | cubes_rotating=' + st.activeCubes.length +
                      ' / total=' + allCubes.length);
        } catch (e) {}
      }
    }

    /* Color drift targets (fixed hue shift destinations) */
    var driftTopTarget = new THREE.Color(0xe879f9);
    var driftMidTarget = new THREE.Color(0x67e8f9);
    var driftBotTarget = new THREE.Color(0xa78bfa);
    var tmpColor = new THREE.Color();

    /* tick(dt): 推进一帧仿真 + 渲染。可由自动循环调用，也可由 renderSequence 手动驱动。 */
    function tick(rawDt) {
      var dt = rawDt * params.anim_speed;
      instance.time += dt;
      timeUniform.value = instance.time;
      st.phaseTime += dt;

      /* 读取当前编排的时长倍率（每帧便宜） */
      var choreo = _resolveChoreo();
      var wholeDur = WHOLE_DUR * (choreo.wholeMul || 1);
      var layerDur = LAYER_DUR * (choreo.layerMul || 1);
      var pauseDur = PAUSE_DUR * (choreo.pauseMul || 1);

      /* Twist / rotation state machine (choreography-driven) */
      if (st.mode === 'pause') {
        if (st.phaseTime >= pauseDur) {
          st.phaseTime = 0;
          beginNextStep();
        }
      } else if (st.mode === 'whole') {
        var tw = Math.min(1, st.phaseTime / wholeDur);
        innerGroup.quaternion.slerpQuaternions(
          st.wholeQuatStart, st.wholeQuatEnd, easeOutCubic(tw)
        );
        if (tw >= 1) {
          innerGroup.quaternion.copy(st.wholeQuatEnd);
          st.wholeQuatStart = st.wholeQuatEnd = null;
          st.mode = 'pause'; st.phaseTime = 0;
        }
      } else if (st.mode === 'layer') {
        var tl = Math.min(1, st.phaseTime / layerDur);
        var angle = HALF_PI * st.twistDir * easeOutCubic(tl);
        if (st.twistAxis === 'x') slicePivot.rotation.x = angle;
        else if (st.twistAxis === 'y') slicePivot.rotation.y = angle;
        else slicePivot.rotation.z = angle;
        if (tl >= 1) {
          var axisVec = new THREE.Vector3(
            st.twistAxis === 'x' ? 1 : 0,
            st.twistAxis === 'y' ? 1 : 0,
            st.twistAxis === 'z' ? 1 : 0
          );
          var bakeAngle = HALF_PI * st.twistDir;
          for (var i = 0; i < st.activeCubes.length; i++) {
            var cm = st.activeCubes[i];
            var pos = cm.position.clone().applyAxisAngle(axisVec, bakeAngle);
            slicePivot.remove(cm); innerGroup.add(cm);
            /* 按当前 POSITIONS 表吸附（3 格与 2 格的坐标集不同：
               3 格 {-SP,0,SP}、2 格 {-SP/2,+SP/2}），旋转后仍落在该集合里。 */
            cm.position.set(snapToGrid(pos.x), snapToGrid(pos.y), snapToGrid(pos.z));
          }
          slicePivot.rotation.set(0, 0, 0);
          st.activeCubes = null;
          st.mode = 'pause'; st.phaseTime = 0;
        }
      }

      /* Color drift — uses param base color + param drift amount */
      var dAmt = Math.sin(instance.time * 0.25) * 0.5 + 0.5;
      var drift = params.color_drift;
      tmpColor.set(params.cube_color_top);  tmpColor.lerp(driftTopTarget, dAmt * drift); topMat.color.copy(tmpColor);
      tmpColor.set(params.cube_color_mid);  tmpColor.lerp(driftMidTarget, dAmt * drift); midMat.color.copy(tmpColor);
      tmpColor.set(params.cube_color_bot);  tmpColor.lerp(driftBotTarget, dAmt * drift); botMat.color.copy(tmpColor);

      edgeMat.opacity = params.edge_opacity + Math.sin(instance.time * 0.5) * 0.10;

      /* Glow breathing — 辉光呼吸扩散 */
      var breathT = Math.sin(instance.time * params.glow_breathe_speed) * 0.5 + 0.5;
      var bScale = params.glow_scale + breathT * params.glow_breathe_scale;
      glowSphere.scale.set(bScale, bScale, bScale);
      glowUniforms.uGlowIntensity.value = params.glow_intensity + breathT * params.glow_breathe_glow;

      /* ── 按模块开关决定渲染路径 ── */
      var pSphere = params.enable_sphere !== false;
      var pGlow   = params.enable_glow   !== false;
      var pCube   = params.enable_cube   !== false;
      var pPost   = params.enable_post   !== false;

      if (pCube && pPost) {
        /* Three-pass: 球体+辉光直出屏幕，魔方单独后处理再叠加 */
        /* Pass 1 — 球体 + 辉光 → 屏幕（原始效果，不经后处理） */
        cubeGroup.visible = false;
        sphere.visible = pSphere;
        glowSphere.visible = pGlow;
        renderer.setRenderTarget(null);
        renderer.clear();
        renderer.render(scene, camera);

        /* Pass 2 — 魔方 → RenderTarget（隐藏球体和辉光） */
        cubeGroup.visible = true;
        sphere.visible = false;
        glowSphere.visible = false;
        renderer.setRenderTarget(renderTarget);
        renderer.clear();
        renderer.render(scene, camera);

        /* Pass 3 — 后处理魔方 → 叠加到屏幕（不 clear，blend 在球体上面） */
        sphere.visible = pSphere;
        glowSphere.visible = pGlow;
        renderer.setRenderTarget(null);
        renderer.render(ppScene, ppCamera);
      } else {
        /* 单 pass：魔方关闭或后处理关闭时，所有启用模块直接渲染 */
        sphere.visible = pSphere;
        glowSphere.visible = pGlow;
        cubeGroup.visible = pCube;
        renderer.setRenderTarget(null);
        renderer.clear();
        renderer.render(scene, camera);
      }
    }

    function animate() {
      if (!instance || instance.canvas !== canvas) return;
      if (!canvas.isConnected) { dispose(); return; }
      requestAnimationFrame(animate);
      if (instance.manual) return;  /* 手动步进模式下自动循环停摆 */
      tick(clock.getDelta());
    }

    instance = {
      canvas: canvas, scene: scene, camera: camera, renderer: renderer,
      time: 0, clock: clock, tick: tick, manual: false
    };
    animate();
  }

  function dispose() {
    if (!instance) return;
    try {
      if (_refs.renderTarget) _refs.renderTarget.dispose();
      if (instance.scene && instance.scene.environment) instance.scene.environment.dispose();
      if (instance.renderer) instance.renderer.dispose();
      if (instance.scene) {
        instance.scene.traverse(function (o) {
          if (o.geometry) o.geometry.dispose();
          if (o.material) {
            if (Array.isArray(o.material)) o.material.forEach(function (m) { m.dispose(); });
            else o.material.dispose();
          }
        });
      }
    } catch (e) {}
    /* 移除衬底 DOM */
    if (_refs.bgEl && _refs.bgEl.parentElement) {
      _refs.bgEl.parentElement.removeChild(_refs.bgEl);
    }
    for (var k in _refs) _refs[k] = null;
    instance = null;
  }

  /* Fetch Active Params */
  function fetchActiveParams(callback) {
    fetch(window._apiOrigin() + '/debug/active-params', { cache: 'no-store' })
      .then(function (r) { return r.json(); })
      .then(function (data) {
        if (data && data.params) applyParams(data.params);
        if (typeof callback === 'function') callback(data && data.params || null);
      })
      .catch(function () {
        if (typeof callback === 'function') callback(null);
      });
  }

  /* Debug WebSocket
     W13-C-2：加失败计数 + 指数退避 + 放弃阈值。
     若后端未注册 /debug/ws（打开路由失败或非调试模式），浏览器会循环输出
     `WebSocket connection to ws://.../debug/ws failed` 污染 console；
     历史实现每 3s 无条件重连，二十分钟内可产生几百条无效报错。
     现在：前 2 次 3s/6s 重连；失败超过 3 次 → 放弃重连（需 live-tune 时刷新页面即可）。

     Bug-fix 2026-04-22 · 远端部署（非 loopback）根本不该尝试握手：
     - 后端 `/debug/ws` 路由的 localhost-only 闸门（api/debug_ui_endpoints.py:174）
       会立即 `close(code=4003, reason="仅限本机访问")`，远端用户只会看到 WSS
       握手失败的一串报错，对排障/UX 都是纯噪音。
     - 因此在 connect 前做 host guard；并在 onclose 里识别 4003 code → 立即停摆
       （不等 3 次指数退避阈值）。 */
  var _debugWS = null;
  var _debugWsFailCount = 0;
  var _debugWsMaxRetries = 3;
  var _debugWsGaveUp = false;
  function _isLoopbackOrigin() {
    try {
      var h = (location && location.hostname ? String(location.hostname) : '').toLowerCase();
      if (!h) return false;
      return h === 'localhost' || h === '127.0.0.1' || h === '::1' || h === '[::1]';
    } catch (e) { return false; }
  }
  function connectDebugWS() {
    if (_debugWsGaveUp) return;
    // Bug-fix 2026-04-22 · 远端（非回环 host）直接放弃握手，避免 console 被 4003 噪音污染。
    // 调参面板是本机独占，远端用户永远拿不到 `/debug/ws`；SOP: DEV_LOCAL_ONLY_ENDPOINTS_SOP.md
    if (!_isLoopbackOrigin()) { _debugWsGaveUp = true; return; }
    if (_debugWS && _debugWS.readyState <= 1) return;
    var proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
    try {
      _debugWS = new WebSocket(proto + '//' + location.host + '/debug/ws');
    } catch (e) {
      _debugWsGaveUp = true;
      return;
    }
    _debugWS.onopen = function () { _debugWsFailCount = 0; };
    _debugWS.onmessage = function (ev) {
      try {
        var msg = JSON.parse(ev.data);
        if (msg.type === 'param_change' && DEFAULTS.hasOwnProperty(msg.key)) applyParam(msg.key, msg.value);
        else if (msg.type === 'params_bulk') applyParams(msg.params || {});
        else if (msg.type === 'reset') { resetParams(); applyParams(params); }
        if (window && window.dispatchEvent) {
          window.dispatchEvent(new CustomEvent('dazhi-debug-ws-message', { detail: msg }));
        }
      } catch (e) {}
    };
    _debugWS.onerror = function () { /* 吞噬 error，避免 console 污染；真实重连由 onclose 接管 */ };
    _debugWS.onclose = function (ev) {
      // Bug-fix 2026-04-22 · 读 close code：4003 = 后端明确拒绝（仅本机访问）→ 立即停摆。
      //   后端路由：api/debug_ui_endpoints.py::debug_ws_endpoint (close code=4003)
      if (ev && ev.code === 4003) { _debugWsGaveUp = true; return; }
      _debugWsFailCount += 1;
      if (_debugWsFailCount >= _debugWsMaxRetries) {
        _debugWsGaveUp = true;
        return;
      }
      var delay = 3000 * Math.pow(2, Math.max(0, _debugWsFailCount - 1));
      setTimeout(connectDebugWS, delay);
    };
  }

  /* ================================================================== */
  /*  PNG 序列导出 — 手动步进 tick，逐帧 canvas.toBlob                    */
  /* ================================================================== */
  /**
   * 录制一段 PNG 序列。
   * @param {Object} opts
   * @param {number} opts.fps              帧率，如 30
   * @param {number} opts.durationSec      时长（秒）
   * @param {boolean} [opts.includeBackdrop=false]  是否保留 CSS 圆形衬底（不保留则纯 alpha 透明底）
   * @param {boolean} [opts.resetTime=true]         重置动画起点到 t=0，保证序列可循环
   * @param {(frameIdx:number,total:number,blob:Blob)=>void} [opts.onFrame]  每帧回调
   * @returns {Promise<Blob[]>}             全部帧 PNG blob 数组（按序）
   */
  function renderSequence(opts) {
    opts = opts || {};
    if (!instance) return Promise.reject(new Error('DazhiOrbE 未初始化'));
    /* fps / durationSec 仅保留一个最低下限（防止 0/负数），不再限制上限。
       超长序列的内存压力由调用方（UI + JSZip）自己把关。 */
    var fps = Math.max(1, opts.fps || 30);
    var durationSec = Math.max(0.1, opts.durationSec || 4);
    var includeBackdrop = !!opts.includeBackdrop;
    var resetTime = opts.resetTime !== false;
    var totalFrames = Math.round(fps * durationSec);
    var dt = 1 / fps;

    /* 保存原状态，结束后恢复 */
    var prevBgDisplay = _refs.bgEl ? _refs.bgEl.style.display : '';
    var prevManual = instance.manual;

    /* 进入手动步进模式：暂停衬底/动画循环 */
    instance.manual = true;
    if (_refs.bgEl) _refs.bgEl.style.display = includeBackdrop ? 'block' : 'none';
    if (resetTime) {
      instance.time = 0;
      instance.clock.getDelta();  /* 消耗累积时间 */
    }

    var frames = new Array(totalFrames);

    function stepOne(i) {
      return new Promise(function (resolve) {
        instance.tick(dt);
        /* 等一次 rAF 确保 GPU 完成合成，toBlob 拿到真实像素 */
        requestAnimationFrame(function () {
          instance.canvas.toBlob(function (blob) {
            frames[i] = blob;
            if (typeof opts.onFrame === 'function') {
              try { opts.onFrame(i, totalFrames, blob); } catch (e) {}
            }
            resolve();
          }, 'image/png');
        });
      });
    }

    var chain = Promise.resolve();
    for (var i = 0; i < totalFrames; i++) {
      (function (idx) { chain = chain.then(function () { return stepOne(idx); }); })(i);
    }
    return chain.then(function () {
      /* 恢复 */
      instance.manual = prevManual;
      if (_refs.bgEl) _refs.bgEl.style.display = prevBgDisplay;
      instance.clock.getDelta();  /* 跳过恢复期间累积的真实时间，防止下一帧突变 */
      return frames;
    }).catch(function (err) {
      instance.manual = prevManual;
      if (_refs.bgEl) _refs.bgEl.style.display = prevBgDisplay;
      instance.clock.getDelta();
      throw err;
    });
  }

  /** 重新以指定尺寸初始化（导出高分辨率时用）。参数会保留。 */
  function reinitAt(canvas, size) {
    dispose();
    init(canvas, size);
  }

  window.DazhiOrbE = {
    init: init, dispose: dispose, params: params,
    defaults: function () { var d = {}; for (var k in DEFAULTS) d[k] = DEFAULTS[k]; return d; },
    applyParam: applyParam, applyParams: applyParams,
    fetchActiveParams: fetchActiveParams, connectDebugWS: connectDebugWS,
    renderSequence: renderSequence, reinitAt: reinitAt,
    getInstance: function () { return instance; }
  };
})();
