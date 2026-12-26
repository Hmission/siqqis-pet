/**
 * Wenpu KG panorama cube WebGL runtime.
 *
 * This follows the Dazhi Orb E rendering route: Three.js canvas,
 * physical glass materials, real cubelets, lights and raycast hit tests.
 * The DOM/CSS cube in settings_kg.html remains as the fallback contract.
 *
 * 修改前置条件: 先同步 docs/platform/KG_CUBE_RING_TUNER_DESIGN_20260502.md 的可调参数合同。
 * 修改约束: 新增 WebGL 视觉参数必须进入 DEFAULTS，并由 settings_kg.html 调参面板白名单写入。
 */
(function () {
  'use strict';

  var THREE_SRC = window.__KG_THREE_SRC__ || 'three';
  var THREE_FALLBACK_SRC = window.__KG_THREE_FALLBACK_SRC__ || '/static/vendor/three.module.js';
  var DEFAULTS = {
    cubelet_size: 0.49,
    cubelet_gap: 0.045,
    cube_scale: 0.96,
    cube_opacity: 0.90,
    cube_emissive: 0.18,
    cube_active_emissive: 0.46,
    cube_inactive_opacity: 0.58,
    edge_opacity: 0.76,
    face_content_color: '#f4f1ff',
    face_business_color: '#7dd3fc',
    face_technical_color: '#a78bfa',
    face_governance_color: '#f59e0b',
    face_state_color: '#34d399',
    face_time_color: '#f472b6',
    label_char_limit: 4,
    label_font_px: 32,
    label_font_weight: 850,
    label_line_gap: 27,
    label_text_color: '#161615',
    label_box_bg: '#ffffff',
    label_box_alpha: 0.97,
    label_box_border: '#d8d5f4',
    label_box_border_alpha: 0.88,
    label_box_radius: 18,
    label_box_padding: 10,
    label_box_stroke_width: 3,
    pp_saturation: 1,
    pp_contrast: 1.06,
    pp_brightness: 1.03,
    pp_vignette: 0
  };
  var params = {};
  Object.keys(DEFAULTS).forEach(function (key) { params[key] = DEFAULTS[key]; });
  var FACE_ROTATIONS = {
    panorama: { x: -38, y: 42 },
    content: { x: 0, y: 0 },
    business: { x: 0, y: -90 },
    technical: { x: 0, y: 180 },
    governance: { x: 0, y: 90 },
    state: { x: -90, y: 0 },
    time: { x: 90, y: 0 }
  };
  var FACE_BY_MATERIAL_INDEX = ['business', 'governance', 'state', 'time', 'content', 'technical'];
  var instances = new WeakMap();
  var threePromise = null;

  function ensureThree() {
    if (window.THREE) return Promise.resolve(window.THREE);
    if (!threePromise) {
      threePromise = import(THREE_SRC).catch(function () {
        return import(THREE_FALLBACK_SRC);
      }).then(function (mod) {
          window.THREE = mod;
          return mod;
        });
    }
    return threePromise;
  }

  function faceColor(faceId) {
    return params['face_' + faceId + '_color'] || '#f4f1ff';
  }

  function hexToRgba(hex, alpha) {
    var value = String(hex || '#ffffff').replace('#', '');
    if (value.length === 3) value = value.split('').map(function (ch) { return ch + ch; }).join('');
    var intValue = parseInt(value || 'ffffff', 16);
    return 'rgba(' + ((intValue >> 16) & 255) + ',' + ((intValue >> 8) & 255) + ',' + (intValue & 255) + ',' + Math.max(0, Math.min(1, Number(alpha))) + ')';
  }

  function applyParams(next) {
    next = next || {};
    Object.keys(next).forEach(function (key) {
      if (Object.prototype.hasOwnProperty.call(DEFAULTS, key)) params[key] = next[key];
    });
    document.querySelectorAll('.kg-cube').forEach(function (cubeEl) {
      var instance = instances.get(cubeEl);
      if (instance && instance.applyParams) instance.applyParams();
    });
  }

  function mark(stage, state) {
    if (!stage) return;
    stage.setAttribute('data-kg-webgl-state', state);
    stage.classList.toggle('kg-webgl-ready', state === 'ready');
    stage.classList.toggle('kg-webgl-fallback', state === 'fallback');
  }

  function disposeFor(cubeEl) {
    var prev = instances.get(cubeEl);
    if (prev && prev.dispose) prev.dispose();
    instances.delete(cubeEl);
  }

  function faceById(dimensions, faceId) {
    for (var i = 0; i < dimensions.length; i++) {
      if ((dimensions[i].id || '') === faceId) return dimensions[i];
    }
    return dimensions[0] || { id: 'content', slices: [] };
  }

  function chooseSlice(face, ix, iy, iz) {
    var slices = (face && face.slices) || [];
    if (!slices.length) return null;
    var idx = Math.abs(ix + iy * 2 + iz * 3) % slices.length;
    return slices[idx];
  }

  function resizeCanvas(renderer, camera, stage, canvas) {
    var rect = stage.getBoundingClientRect();
    var size = Math.max(96, Math.round(Math.min(rect.width || 220, rect.height || 220)));
    if (canvas.width !== size || canvas.height !== size) {
      canvas.width = size;
      canvas.height = size;
      renderer.setSize(size, size, false);
      camera.aspect = 1;
      camera.updateProjectionMatrix();
    }
  }

  // ADR-0050 P66 · dimensions 不变只调 setActiveFaces/setRotation，不 dispose+rebuild（防滚轮重渲染抖动）
  function buildDimensionsHash(stage, cubeEl, options) {
    try {
      var dims = (options && options.dimensions) || [];
      var rect = stage && stage.getBoundingClientRect ? stage.getBoundingClientRect() : null;
      var w = rect ? Math.round(rect.width) : 0;
      var h = rect ? Math.round(rect.height) : 0;
      var dimIds = dims.map(function (d) { return (d && d.id) || ''; }).join('|');
      return dimIds + '#' + w + 'x' + h + '#' + (options.activeFace || 'panorama');
    } catch (_) { return ''; }
  }

  function mount(stage, cubeEl, options) {
    options = options || {};
    if (!stage || !cubeEl) return;
    var hash = buildDimensionsHash(stage, cubeEl, options);
    var existing = instances.get(cubeEl);
    if (existing && existing.__kgMountHash === hash && !window.KG_WEBGL_FORCE_REBUILD) {
      // 幂等路径：只更新 active faces / rotation / 选项回调（getActiveFace、onSelect、onDrillDown 是闭包）
      try {
        if (existing.setActiveFaces) {
          existing.setActiveFaces(options.activeFace === 'panorama' ? (options.highlightFaces || []) : [options.activeFace || 'content']);
        }
        if (existing.setRotation && options.rotation) existing.setRotation(options.rotation);
        existing.__kgMountOptions = options;
      } catch (_) {}
      mark(stage, 'ready');
      return;
    }
    disposeFor(cubeEl);
    mark(stage, 'loading');

    ensureThree().then(function (THREE) {
      var canvas = document.createElement('canvas');
      canvas.className = 'kg-webgl-cube-canvas';
      canvas.setAttribute('aria-label', 'WebGL 六维知识魔方');
      canvas.setAttribute('data-kg-webgl-canvas', 'true');
      stage.insertBefore(canvas, stage.firstChild);
      var vignette = document.createElement('div');
      vignette.setAttribute('data-kg-webgl-vignette', 'true');
      vignette.setAttribute('aria-hidden', 'true');
      vignette.style.cssText = 'position:absolute;inset:0;z-index:9;border-radius:50%;pointer-events:none;opacity:0;background:radial-gradient(circle at 50% 46%,rgba(0,0,0,0) 42%,rgba(31,31,29,.22) 72%,rgba(31,31,29,.46) 100%);transition:opacity .12s ease;';
      stage.insertBefore(vignette, canvas.nextSibling);

      var renderer;
      try {
        renderer = new THREE.WebGLRenderer({ canvas: canvas, alpha: true, antialias: true });
      } catch (err) {
        mark(stage, 'fallback');
        return;
      }
      renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
      renderer.setClearColor(0x000000, 0);

      var scene = new THREE.Scene();
      var camera = new THREE.PerspectiveCamera(46, 1, 0.1, 100);
      camera.position.z = 4.2;

      scene.add(new THREE.AmbientLight(0xffffff, 0.82));
      var key = new THREE.DirectionalLight(0xffffff, 1.25);
      key.position.set(2, 3, 5);
      scene.add(key);
      var rim = new THREE.DirectionalLight(0x7dd3fc, 0.55);
      rim.position.set(-3, 1, -2);
      scene.add(rim);
      var purple = new THREE.DirectionalLight(0xc4b5fd, 0.55);
      purple.position.set(0, -3, 2);
      scene.add(purple);

      var group = new THREE.Group();
      scene.add(group);
      var raycaster = new THREE.Raycaster();
      var pointer = new THREE.Vector2();
      var meshes = [];
      var dims = (options.dimensions || []).slice(0, 6);
      var targetRotation = {
        x: ((options.rotation && options.rotation.x) || FACE_ROTATIONS.panorama.x) * Math.PI / 180,
        y: ((options.rotation && options.rotation.y) || FACE_ROTATIONS.panorama.y) * Math.PI / 180
      };
      var currentRotation = { x: targetRotation.x, y: targetRotation.y };
      var activeFaces = (options.highlightFaces || []).slice();
      var labelledMats = [];

      function mat(color, emissive, opacity) {
        return new THREE.MeshPhysicalMaterial({
          color: color,
          transparent: true,
          opacity: opacity,
          depthWrite: true,
          roughness: 0.05,
          metalness: 0.04,
          clearcoat: 1,
          clearcoatRoughness: 0,
          emissive: emissive,
          emissiveIntensity: 0.22,
          side: THREE.DoubleSide
        });
      }

      var faceMats = {};
      ['content', 'business', 'technical', 'governance', 'state', 'time'].forEach(function (faceId) {
        faceMats[faceId] = mat(faceColor(faceId), faceColor(faceId), params.cube_opacity);
        faceMats[faceId].userData.faceId = faceId;
      });
      var innerMat = mat(0xf7f7fb, 0xffffff, 0.22);
      var edgeMat = new THREE.LineBasicMaterial({ color: 0xd4c4ff, transparent: true, opacity: params.edge_opacity });
      var baseCubeletSize = DEFAULTS.cubelet_size;
      var box = new THREE.BoxGeometry(baseCubeletSize, baseCubeletSize, baseCubeletSize);
      var edge = new THREE.EdgesGeometry(box);

      function textTexture(label) {
        var c = document.createElement('canvas');
        c.width = 128;
        c.height = 128;
        var ctx = c.getContext('2d');
        var limit = Math.max(1, Math.min(6, Number(params.label_char_limit) || 4));
        var text = String(label || '').slice(0, limit);
        var lines = text.length > 2 ? [text.slice(0, 2), text.slice(2)] : [text];
        var padding = Math.max(4, Math.min(20, Number(params.label_box_padding) || 10));
        var boxSize = 128 - padding * 2;
        var radius = Math.max(4, Math.min(34, Number(params.label_box_radius) || 18));
        var fontPx = Math.max(14, Math.min(48, Number(params.label_font_px) || 30));
        var lineGap = Math.max(16, Math.min(42, Number(params.label_line_gap) || 27));
        ctx.clearRect(0, 0, c.width, c.height);
        ctx.fillStyle = hexToRgba(params.label_box_bg, params.label_box_alpha);
        ctx.beginPath();
        ctx.roundRect(padding, padding, boxSize, boxSize, radius);
        ctx.fill();
        ctx.strokeStyle = hexToRgba(params.label_box_border, params.label_box_border_alpha);
        ctx.lineWidth = Math.max(1, Math.min(8, Number(params.label_box_stroke_width) || 3));
        ctx.stroke();
        ctx.fillStyle = params.label_text_color || '#161615';
        ctx.font = String(params.label_font_weight || 850) + ' ' + fontPx + 'px sans-serif';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        if (lines.length > 1) {
          ctx.fillText(lines[0], 64, 64 - lineGap / 2);
          ctx.fillText(lines[1], 64, 64 + lineGap / 2);
        } else {
          ctx.fillText(lines[0], 64, 64);
        }
        var texture = new THREE.CanvasTexture(c);
        texture.needsUpdate = true;
        return texture;
      }

      function labelFor(faceId, ix, iy, iz) {
        var face = faceById(dims, faceId);
        var slice = chooseSlice(face, ix, iy, iz);
        return (slice && (slice.short_label || slice.title)) || (face && (face.dynamic_label || face.title)) || faceId;
      }

      function labelledMat(faceId, ix, iy, iz) {
        var material = mat(faceColor(faceId), faceColor(faceId), params.cube_opacity);
        material.userData.faceId = faceId;
        material.userData.label = labelFor(faceId, ix, iy, iz);
        material.map = textTexture(material.userData.label);
        labelledMats.push(material);
        return material;
      }

      function materialFor(ix, iy, iz) {
        return [
          ix === 2 ? labelledMat('business', ix, iy, iz) : innerMat,
          ix === 0 ? labelledMat('governance', ix, iy, iz) : innerMat,
          iy === 2 ? labelledMat('state', ix, iy, iz) : innerMat,
          iy === 0 ? labelledMat('time', ix, iy, iz) : innerMat,
          iz === 2 ? labelledMat('content', ix, iy, iz) : innerMat,
          iz === 0 ? labelledMat('technical', ix, iy, iz) : innerMat
        ];
      }

      function buildCubelets() {
        for (var ix = 0; ix < 3; ix++) {
          for (var iy = 0; iy < 3; iy++) {
            for (var iz = 0; iz < 3; iz++) {
              var mesh = new THREE.Mesh(box, materialFor(ix, iy, iz));
              mesh.userData.grid = { ix: ix, iy: iy, iz: iz };
              var lines = new THREE.LineSegments(edge, edgeMat);
              mesh.add(lines);
              group.add(mesh);
              meshes.push(mesh);
            }
          }
        }
      }
      buildCubelets();

      function updateCubeletLayout() {
        var size = Math.max(0.28, Math.min(0.86, Number(params.cubelet_size) || DEFAULTS.cubelet_size));
        var gap = Math.max(0, Math.min(0.24, Number(params.cubelet_gap) || DEFAULTS.cubelet_gap));
        var spacing = size + gap;
        var scale = size / baseCubeletSize;
        meshes.forEach(function (mesh) {
          var grid = mesh.userData.grid || { ix: 1, iy: 1, iz: 1 };
          mesh.position.set((grid.ix - 1) * spacing, (grid.iy - 1) * spacing, (grid.iz - 1) * spacing);
          mesh.scale.setScalar(scale);
          mesh.updateMatrix();
        });
      }

      function updateFaceMaterials(refreshLabels) {
        Object.keys(faceMats).forEach(function (faceId) {
          var material = faceMats[faceId];
          var highlighted = !activeFaces.length || activeFaces.indexOf(faceId) >= 0;
          material.color.set(faceColor(faceId));
          material.emissive.set(faceColor(faceId));
          material.opacity = highlighted ? params.cube_opacity : params.cube_inactive_opacity;
          material.emissiveIntensity = highlighted ? params.cube_active_emissive : params.cube_emissive * 0.35;
          material.needsUpdate = true;
        });
        labelledMats.forEach(function (material) {
          var faceId = material.userData.faceId;
          var highlighted = !activeFaces.length || activeFaces.indexOf(faceId) >= 0;
          if (refreshLabels && material.userData.label) {
            if (material.map && material.map.dispose) material.map.dispose();
            material.map = textTexture(material.userData.label);
          }
          material.color.set(faceColor(faceId));
          material.emissive.set(faceColor(faceId));
          material.opacity = highlighted ? params.cube_opacity : params.cube_inactive_opacity;
          material.emissiveIntensity = highlighted ? params.cube_active_emissive : params.cube_emissive * 0.35;
          material.needsUpdate = true;
        });
        edgeMat.opacity = params.edge_opacity;
        edgeMat.needsUpdate = true;
      }

      function updatePostEffects() {
        var saturation = Math.max(0, Math.min(3, Number(params.pp_saturation) || 1));
        var contrast = Math.max(0.5, Math.min(2.4, Number(params.pp_contrast) || 1));
        var brightness = Math.max(0.45, Math.min(2.2, Number(params.pp_brightness) || 1));
        var vignetteOpacity = Math.max(0, Math.min(1, Number(params.pp_vignette) || 0));
        canvas.style.filter = 'saturate(' + saturation.toFixed(2) + ') contrast(' + contrast.toFixed(2) + ') brightness(' + brightness.toFixed(2) + ')';
        vignette.style.opacity = String(vignetteOpacity);
      }
      updateFaceMaterials();
      updateCubeletLayout();
      updatePostEffects();

      function render() {
        if (disposed) return;
        resizeCanvas(renderer, camera, stage, canvas);
        currentRotation.x += (targetRotation.x - currentRotation.x) * 0.18;
        currentRotation.y += (targetRotation.y - currentRotation.y) * 0.18;
        group.rotation.x = currentRotation.x;
        group.rotation.y = currentRotation.y;
        group.rotation.z = 0;
        group.scale.setScalar((stage.classList.contains('kg-webgl-small') ? 0.82 : 1) * params.cube_scale);
        renderer.render(scene, camera);
        raf = window.requestAnimationFrame(render);
      }

      function sliceFromPointer(event) {
        var rect = canvas.getBoundingClientRect();
        pointer.x = ((event.clientX - rect.left) / rect.width) * 2 - 1;
        pointer.y = -((event.clientY - rect.top) / rect.height) * 2 + 1;
        raycaster.setFromCamera(pointer, camera);
        var hits = raycaster.intersectObjects(meshes, false);
        if (!hits.length) return null;
        var grid = hits[0].object.userData.grid || {};
        var active = options.getActiveFace ? options.getActiveFace() : options.activeFace;
        var hitFace = FACE_BY_MATERIAL_INDEX[hits[0].face && hits[0].face.materialIndex] || active;
        var face = faceById(dims, active === 'panorama' ? hitFace : (active || hitFace || 'content'));
        return chooseSlice(face, grid.ix || 0, grid.iy || 0, grid.iz || 0);
      }

      var down = null;
      canvas.addEventListener('pointerdown', function (event) {
        down = { x: event.clientX, y: event.clientY };
      });
      // ADR-0050 P66 · panorama 态彻底 inert；face 态单击 = onSelect（不下钻）；双击 = onDrillDown（唯一下钻入口）
      canvas.addEventListener('click', function (event) {
        var active = options.getActiveFace ? options.getActiveFace() : options.activeFace;
        if (active === 'panorama') return; // ADR-0050: panorama click 早退
        if (down && Math.abs(event.clientX - down.x) + Math.abs(event.clientY - down.y) > 6) return;
        var slice = sliceFromPointer(event);
        var ctrl = window.KgInteractionController;
        if (!slice && ctrl && typeof ctrl.cubePointerHitTest === 'function') {
          var rect = canvas.getBoundingClientRect();
          var hit = ctrl.cubePointerHitTest({
            pos: { x: event.clientX, y: event.clientY },
            rect: { left: rect.left, top: rect.top, width: rect.width, height: rect.height }
          });
          if (!hit || !hit.shouldStop) return;
        }
        event.preventDefault();
        event.stopPropagation();
        if (slice && slice.filter && typeof options.onSelect === 'function') options.onSelect(slice.filter);
      });
      canvas.addEventListener('dblclick', function (event) {
        var active = options.getActiveFace ? options.getActiveFace() : options.activeFace;
        if (active === 'panorama') return; // panorama 双击也走 DOM cubelet 路径
        var slice = sliceFromPointer(event);
        if (!slice || !slice.filter) return;
        event.preventDefault();
        event.stopPropagation();
        if (typeof options.onDrillDown === 'function') options.onDrillDown(slice.filter);
      });

      var disposed = false;
      var raf = 0;
      var api = {
        setRotation: function (rotation) {
          if (!rotation) return;
          targetRotation.x = (rotation.x || 0) * Math.PI / 180;
          targetRotation.y = (rotation.y || 0) * Math.PI / 180;
        },
        orient: function (faceId) {
          var rotation = FACE_ROTATIONS[faceId] || FACE_ROTATIONS.panorama;
          this.setRotation(rotation);
        },
        setActiveFaces: function (faces) {
          activeFaces = (faces || []).slice();
          updateFaceMaterials();
        },
        applyParams: function () {
          updateCubeletLayout();
          updateFaceMaterials(true);
          updatePostEffects();
        },
        dispose: function () {
          disposed = true;
          if (raf) window.cancelAnimationFrame(raf);
          try { renderer.dispose(); } catch (e) {}
          box.dispose();
          edge.dispose();
          Object.keys(faceMats).forEach(function (faceId) { faceMats[faceId].dispose(); });
          labelledMats.forEach(function (material) {
            if (material.map) material.map.dispose();
            material.dispose();
          });
          innerMat.dispose();
          edgeMat.dispose();
          if (canvas.parentElement) canvas.parentElement.removeChild(canvas);
          if (vignette.parentElement) vignette.parentElement.removeChild(vignette);
          mark(stage, 'fallback');
        }
      };
      api.__kgMountHash = hash;
      api.__kgMountOptions = options;
      instances.set(cubeEl, api);
      cubeEl.classList.add('kg-webgl-runtime');
      mark(stage, 'ready');
      api.setRotation(options.rotation || FACE_ROTATIONS.panorama);
      render();
    }).catch(function () {
      mark(stage, 'fallback');
    });
  }

  function setRotation(cubeEl, rotation) {
    var instance = instances.get(cubeEl);
    if (instance && instance.setRotation) instance.setRotation(rotation);
  }

  function setActiveFaces(cubeEl, faces) {
    var instance = instances.get(cubeEl);
    if (instance && instance.setActiveFaces) instance.setActiveFaces(faces);
  }

  window.KgPanoramaCubeWebGL = {
    mount: mount,
    setRotation: setRotation,
    setActiveFaces: setActiveFaces,
    disposeFor: disposeFor,
    applyParams: applyParams,
    params: params,
    defaults: function () {
      var copy = {};
      Object.keys(DEFAULTS).forEach(function (key) { copy[key] = DEFAULTS[key]; });
      return copy;
    },
    FACE_ROTATIONS: FACE_ROTATIONS,
    FACE_BY_MATERIAL_INDEX: FACE_BY_MATERIAL_INDEX
  };
})();
