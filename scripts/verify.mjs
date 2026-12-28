import fs from 'node:fs';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import process from 'node:process';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const require = createRequire(import.meta.url);

let failures = 0;
let warnings = 0;

function pass(msg) {
  console.log(`[verify] PASS ${msg}`);
}

function fail(msg) {
  failures += 1;
  console.log(`[verify] FAIL ${msg}`);
}

function warn(msg) {
  warnings += 1;
  console.log(`[verify] WARN ${msg}`);
}

function rel(p) {
  return path.relative(ROOT, p).split(path.sep).join('/');
}

// 1) Required files exist（1.0：共振已搬 siqqis，不再随桌宠发布）
const requiredFiles = [
  'package.json',
  '硅炁桌宠.exe',
  'apps/pet/main.js',
  'apps/pet/preload.js',
  'apps/pet/public/index.html',
  'apps/pet/public/pet_skin.js',
  'apps/pet/public/chat_client.js',
  'apps/pet/public/chat.css',
  'apps/pet/public/petpacks/index.json',
  'config/platforms.json',
  'config/status_contract.json',
  'config/workshop.json',
  'apps/pet/status/status_projection.js',
  'scripts/hooks/pet_activity_hook.py',
  'docs/ai/TOOLCHAIN_CONTRACT.md',
  'docs/ai/HOOK_INSTALL_CONTRACT.md',
  'docs/ai/ASSET_IMPORT_CONTRACT.md',
  'config/petpack_import.json',
  'scripts/petpack_import.py',
  'test/petpack_import.check.mjs',
  'scripts/doctor.mjs',
  'scripts/pet_build.py',
  'scripts/moc3_mesh.py',
  'providers/registry.json',
  'docs/ui/PET_IDLE_POWER_CONTRACT.md',
  'docs/ui/AI_WORKSHOP_CONTRACT.md',
  'docs/ui/EMBODIMENT_INBOX_CONTRACT.md',
  'docs/ui/EMBODIMENT_SITUATION_CONTRACT.md',
  'docs/ui/EMBODIMENT_TODOS_CONTRACT.md',
  'docs/ui/EMBODIMENT_MIND_CONTRACT.md',
  'docs/ui/EMBODIMENT_EVOLUTION_CONTRACT.md',
  'docs/ui/EMBODIMENT_CHAT_CONTRACT.md',
  'docs/ui/EMBODIMENT_GROWTH_CONTRACT.md',
  'docs/ui/EMBODIMENT_CAPABILITIES_ROADMAP.md',
  'apps/pet/embodiment/embodiment_bridge.js',
  'test/embodiment_bridge.test.js',
  'test/embodiment_situation.test.js',
  'test/embodiment_todos.test.js',
  'test/embodiment_chat.test.js',
  'test/embodiment_growth.test.js',
  'test/inbox_embodiment.check.mjs',
  'test/situation_embodiment.check.mjs',
  'test/todos_embodiment.check.mjs',
  'test/chat_embodiment.check.mjs',
  'test/growth_embodiment.check.mjs',
  'test/embodiment_home_guard.test.js',
  'test/home_guard_embodiment.check.mjs',
  'docs/ui/EMBODIMENT_HOME_GUARD_CONTRACT.md',
  'docs/INDEX.md',
  'docs/APP_INTRO_COPY.md',
  'docs/distribution/PLUGIN_COMMUNITIES.md',
  'CHANGELOG.md',
  'CONTRIBUTING.md',
  'CODE_OF_CONDUCT.md',
  'SECURITY.md',
  'test/pet_idle_perf.check.mjs',
  'apps/pet/public/icon.png',
  'apps/pet/public/tray.png',
  'apps/pet/pet.ico',
  'tools/brand/siqqis-logo-master.png',
  'tools/gen_brand_icons.py',
  // 单发行包（0.5.0）：内嵌 siqqis 核心，本仓即全部发行内容
  'engine/scripts/ops/siqqis_core_supervisor.py',
  'engine/siqqis_core/src/siqqis_core/api/serve.py',
  'engine/siqqis_core/src/siqqis_core/api/siqqis_core_router.py',
  'engine/siqqis_core/src/siqqis_core/model_config.py',
  'engine/config/repo_registry.json',
  'engine/requirements.txt',
  'engine/LICENSE',
  'ui/index.html',
  'ui/body.js',
  'install.py',
  'launch.py',
  'scan_purity.py',
  'siqqis.plugin.json',
  '.version',
  'NOTICE',
  'apps/pet/embodiment/core_lifecycle.js',
  'apps/pet/embodiment/model_config.js',
  'apps/pet/embodiment/panel_bounds.js',
  'docs/design/CORE_RUNTIME.md',
  'docs/BRAND_NEUTRALITY_CONTRACT.md',
  'tests/test_core_profile.py',
  'engine/scripts/governance/repo_pulse.py',
  'engine/siqqis_core/src/siqqis_core/services/siqqis/projects_body.py',
  'docs/ui/EMBODIMENT_PROJECTS_CONTRACT.md',
  'engine/database/bridges/memory_bridge.py',
  'engine/siqqis_core/src/siqqis_core/services/siqqis/memory_body.py',
  'engine/scripts/agent/memory_cli.py',
  'docs/ui/EMBODIMENT_MEMORY_CONTRACT.md',
  'engine/scripts/search/build_product_kg.py',
  'engine/scripts/search/kg_confidence.py',
  'engine/scripts/search/kg_preflight.py',
  'engine/siqqis_core/src/siqqis_core/services/siqqis/kg_body.py',
  'docs/ui/EMBODIMENT_KNOWLEDGE_GRAPH_CONTRACT.md',
  'docs/ui/PET_INTERACTION_AUDIT.md',
  'test/panel_lifecycle.check.mjs',
  'tests/test_firewall_control.py',
  'engine/siqqis_core/src/siqqis_core/api/firewall_router.py',
  'tests/test_firewall_runtime.py',
  'tests/test_core_digest.py',
  'tests/test_knowledge_overview.py',
  'engine/siqqis_core/src/siqqis_core/services/siqqis/knowledge_overview_body.py',
  'docs/ui/EMBODIMENT_KNOWLEDGE_OVERVIEW_CONTRACT.md',
  'docs/ui/PET_UI_MICROCOPY_AUDIT.md',
  'engine/siqqis_core/src/siqqis_core/firewall/mount.py',
  'engine/siqqis_core/src/siqqis_core/firewall/paths.py',
  'engine/siqqis_core/src/siqqis_core/firewall/deception.py',
  'engine/scripts/firewall/honey_trap_endpoint.py',
  'engine/scripts/firewall/prompt_bomb_middleware.py',
  'engine/scripts/firewall/honey_trap_registry.py',
  'engine/scripts/firewall/deception_banner.py',
  'engine/scripts/firewall/prompt_bomb_templates.py',
  'engine/scripts/firewall/arsenal_toggle.py',
  'engine/config/firewall/arsenal.yaml',
  'engine/config/firewall/eggshell.yaml',
];

for (const f of requiredFiles) {
  if (fs.existsSync(path.join(ROOT, f))) {
    pass(`required file exists: ${f}`);
  } else {
    fail(`required file missing: ${f}`);
  }
}

// 2) package.json scripts and dependencies
const pkgPath = path.join(ROOT, 'package.json');
if (fs.existsSync(pkgPath)) {
  let pkg = null;
  try {
    pkg = JSON.parse(fs.readFileSync(pkgPath, 'utf8'));
  } catch (err) {
    fail(`package.json is not valid JSON: ${err.message}`);
  }
  if (pkg) {
    const scripts = pkg.scripts || {};
    if (typeof scripts.test === 'string' && scripts.test.length > 0) {
      if (scripts.test.includes('workshop/test')) {
        fail('package.json test script still references workshop/test');
      } else {
        pass('package.json test script exists and excludes workshop/test');
      }
    } else {
      fail('package.json test script missing');
    }
    if (typeof scripts.verify === 'string' && scripts.verify.length > 0) {
      pass('package.json verify script exists');
    } else {
      fail('package.json verify script missing');
    }
    for (const name of ['doctor', 'build', 'build:verify', 'package', 'e2e:clean-boot', 'test:status', 'test:core', 'verify:engine', 'verify:core', 'release:check']) {
      if (typeof scripts[name] === 'string' && scripts[name].length > 0) {
        pass(`package.json script exists: ${name}`);
      } else {
        fail(`package.json script missing: ${name}`);
      }
    }
    if (pkg.devDependencies && typeof pkg.devDependencies.electron === 'string') {
      pass(`devDependencies.electron present (${pkg.devDependencies.electron})`);
    } else {
      fail('devDependencies.electron missing');
    }
  }
} else {
  fail('package.json missing — cannot check scripts/dependencies');
}

// 3) index.html: resonance panel wired, friend panel not loaded
const htmlPath = path.join(ROOT, 'apps/pet/public/index.html');
if (fs.existsSync(htmlPath)) {
  const html = fs.readFileSync(htmlPath, 'utf8');
  if (html.includes('friend_panel.js') || html.includes('friend_panel.css')) {
    fail('index.html still loads friend_panel.js / friend_panel.css');
  } else {
    pass('index.html does not load friend_panel.js / friend_panel.css');
  }
  // 共振面板已搬 siqqis（2026-12-13）：壳内不得回流。
  const resonanceBackflow = ['resonance_panel', 'rail-resonance'].filter((n) => html.includes(n));
  if (resonanceBackflow.length > 0) {
    fail(`index.html 回流共振接线：${resonanceBackflow.join(', ')}（已迁 siqqis/social，不得再随桌宠发布）`);
  } else {
    pass('index.html 无共振接线回流');
  }
  if (html.includes('pet-local-token')) {
    pass('index.html has pet-local-token meta for local API auth');
  } else {
    fail('index.html missing pet-local-token meta');
  }
  for (const [needle, label] of [
    ['id="rail-inbox"', '左栏邮件入口'],
    ['id="inbox-panel"', '收件箱面板 DOM'],
    ['/api/pet/inbox?view=', '收件箱读取接线'],
    ['id="rail-todos"', '左栏待办入口'],
    ['id="todos-panel"', '待办面板 DOM'],
    ['/api/pet/todos/decide', '待办写入接线'],
    ['id="rail-chat"', '左栏对话入口'],
    ['id="chat-panel"', '对话面板 DOM'],
    ['id="dws-chat-panel"', '对话客户端 DOM'],
    ['/chat_client.js', '对话客户端脚本加载'],
    ['/chat.css', '对话样式加载'],
    ['id="rail-growth"', '左栏成长入口'],
    ['id="growth-panel"', '成长面板 DOM'],
    ['/api/pet/growth', '成长读取接线'],
    ['id="rail-homeguard"', '左栏防壁入口'],
    ['id="homeguard-panel"', '攻性防壁面板 DOM'],
    ['id="homeguard-confirm"', '攻性防壁二次确认条 DOM'],
    ['/api/pet/home-guard', '攻性防壁读取接线'],
    ['/api/pet/firewall/control', '攻性防壁控制写接线'],
    ['reset_defaults', '攻性防壁恢复出厂动作'],
    ['边界盾', '防壁边界盾分组'],
    ['homeguard-boundary', '边界盾卡片'],
    ['homeguard-levels', '防护档位'],
    ['防护控制', '防壁控制卡片'],
    ['访问记录', '访问记录卡片'],
    ['id="chat-model-settings"', '对话内嵌模型设置 DOM'],
    ['id="chat-model-toggle"', '对话模型设置开关'],
    ['id="model-state-chip"', '对话模型状态芯片'],
    ['/api/pet/model-config', '模型配置读写接线'],
    ['id="model-api-key"', '模型 API Key 输入框'],
    ['id="chat-workbench-toggle"', '对话工作台开关'],
    ['id="chat-session-list"', '会话侧栏列表'],
    ['id="chat-side-drawer"', '会话治理抽屉'],
    ['id="chat-todo-list"', '会话计划待办容器'],
    ['id="rail-projects"', '左栏项目入口'],
    ['id="projects-panel"', '项目面板 DOM'],
    ['/api/pet/projects', '项目读取接线'],
    ['id="projects-refresh"', '项目脉动刷新按钮'],
    ['id="projects-add"', '项目登记按钮'],
    ['/api/pet/projects/add', '项目登记写接线'],
    ['/api/pet/projects/remove', '项目移除写接线'],
    ['id="rail-knowledge"', '左栏知识入口'],
    ['id="knowledge-panel"', '知识合并面板 DOM'],
    ['id="knowledge-tab-overview"', '知识总览 tab'],
    ['id="knowledge-tab-memory"', '知识记忆 tab'],
    ['id="knowledge-tab-kg"', '知识图谱 tab'],
    ['id="knowledge-overview"', '知识生命周期总览容器'],
    ['id="memory-pane"', '记忆分栏 DOM'],
    ['id="memory-query"', '记忆检索输入框'],
    ['id="memory-add"', '记忆新增按钮'],
    ['id="memory-ingest"', '宿主记忆导入按钮'],
    ['/api/pet/memory', '记忆读取接线'],
    ['/api/pet/memory/update', '记忆更新写接线'],
    ['/api/pet/memory/delete', '记忆删除写接线'],
    ['id="memory-edit-cancel"', '记忆编辑取消按钮'],
    ['id="kg-pane"', '知识图谱分栏 DOM'],
    ['id="kg-query"', '知识检索输入框'],
    ['id="kg-rebuild"', '知识图谱重建按钮'],
    ['/api/pet/kg', '知识图谱读取接线'],
    ['/api/pet/kg/node', '知识节点详情接线'],
    ['/api/pet/knowledge/overview', '知识生命周期总览接线'],
    ['id="kg-detail"', '知识节点详情容器'],
    ['>工坊<', '左栏工坊命名'],
    ['id="dw-capsule"', '状态胶囊 DOM'],
  ]) {
    if (html.includes(needle)) pass(`index.html has ${label}`);
    else fail(`index.html missing ${label} (${needle})`);
  }
  for (const [needle, label] of [
    ['id="rail-mind"', '记忆入口'],
    ['id="mind-panel"', '记忆面板'],
    ['id="rail-evolution"', '复盘入口'],
    ['id="evolution-panel"', '复盘面板'],
    ['id="rail-situation"', '态势入口'],
    ['id="situation-panel"', '态势面板'],
    ['id="rail-model"', '旧模型独立入口（已合并入对话）'],
    ['id="model-panel"', '旧模型独立面板（已合并入对话）'],
    ['id="rail-memory"', '旧记忆独立入口（已合并入知识）'],
    ['id="rail-kg"', '旧知识独立入口（已合并入知识）'],
  ]) {
    if (html.includes(needle)) fail(`index.html 出现已撤下治理面入口（应收在 8899 控制台）：${label} (${needle})`);
    else pass(`index.html 无已撤下治理面：${label}`);
  }
  // 对话客户端接线（W9：原 chat_client.js 复用，经本机写闸门 /api/pet/chat/*）
  const chatClientPath = path.join(ROOT, 'apps/pet/public/chat_client.js');
  if (fs.existsSync(chatClientPath)) {
    const cc = fs.readFileSync(chatClientPath, 'utf8');
    for (const [needle, label] of [
      ['/api/pet/chat/stream', '对话流式接线'],
      ['/messages?limit=30', '对话历史分页接线'],
      ['/api/pet/chat/sessions', '会话管理接线'],
      ['/api/pet/memory/add', '画布记忆候选接线'],
      ['x-pet-token', '对话写闸门令牌'],
    ]) {
      if (cc.includes(needle)) pass(`chat_client.js has ${label}`);
      else fail(`chat_client.js missing ${label} (${needle})`);
    }
    if (cc.includes('/api/siqqis/chat') || cc.includes('/api/chat/history')) {
      fail('chat_client.js 仍直连旧上游（应走 /api/pet/chat/* 本机闸门）');
    } else {
      pass('chat_client.js 无旧上游直连');
    }
  } else {
    fail('apps/pet/public/chat_client.js missing');
  }
  // 3b) 静息功耗契约静态门（docs/ui/PET_IDLE_POWER_CONTRACT.md）
  for (const [needle, label] of [
    ['const PERF_FPS = 30;', '静息契约 30fps 上限'],
    ['const PERF_IDLE_MS_DEFAULT = 2500;', '静息契约 2500ms 阈值'],
    ['const PERF_MAX_PIXEL_RATIO = 1.5;', '静息契约主画布像素比上限'],
    ['autoStart: false', 'Stage 不由模型视图自启 rAF'],
    ['body.perf-idle', '静息态 CSS 动画停表规则'],
    ['perf: perfDiag', '静息功耗诊断口'],
  ]) {
    if (html.includes(needle)) pass(`index.html has ${label}`);
    else fail(`index.html missing ${label} (${needle})`);
  }
} else {
  fail('apps/pet/public/index.html missing — cannot check panel wiring');
}

// 4) main.js: 1.0 自持面接线（状态源 + 能力图），必须早于 /api/ catch-all
const mainPath = path.join(ROOT, 'apps/pet/main.js');
if (fs.existsSync(mainPath)) {
  const main = fs.readFileSync(mainPath, 'utf8');
  for (const [needle, label] of [
    ['urlPath === "/api/pet/status"', '状态播报路由'],
    ['urlPath === "/api/pet/capabilities"', '能力图路由'],
    ['buildStatus', '状态投影调用'],
    ['workshop_capabilities', '工坊能力图模块'],
    ['embodiment_bridge.js', '具身桥模块接线'],
    ['model_config.js', '模型配置模块接线'],
    ['/api/pet/projects', '项目面板本机路由'],
    ['/api/pet/projects/add', '项目登记写路由'],
    ['/api/pet/projects/remove', '项目移除写路由'],
    ['/api/pet/memory', '记忆面板本机路由'],
    ['/api/pet/memory/update', '记忆更新写路由'],
    ['/api/pet/memory/delete', '记忆删除写路由'],
    ['/api/pet/kg', '知识图谱面板本机路由'],
    ['/api/pet/kg/node', '知识节点详情读路由'],
    ['/api/pet/knowledge/overview', '知识生命周期总览本机路由'],
    ['getKnowledgeOverview', '知识总览桥接线'],
    ['/api/pet/firewall/control', '攻性防壁控制写路由'],
    ['/api/pet/chat/sessions', '对话会话管理路由'],
    ['proxyChatSessionApi', '对话会话管理代理函数'],
    ['panel_bounds.js', '面板缩放几何模块接线'],
    ['pet-local-token', 'local API token injection'],
    ['x-pet-token', 'local API token enforcement'],
    ['tray.png', '托盘图标接线 tray.png'],
    ['pet.ico', '窗口/启动器图标接线 pet.ico'],
  ]) {
    if (main.includes(needle)) pass(`main.js has ${label}`);
    else fail(`main.js missing ${label} (${needle})`);
  }
  // 共振路由已迁 siqqis/social：壳内不得再挂 /api/pet-social/。
  if (main.includes('/api/pet-social/')) {
    fail('main.js 仍挂 /api/pet-social/ 路由（共振已迁 siqqis/social，不得回流）');
  } else {
    pass('main.js 无 /api/pet-social/ 路由残留');
  }
  const catchAll = main.indexOf('urlPath.startsWith("/api/")');
  for (const [needle, label] of [
    ['urlPath === "/api/pet/status"', '状态播报'],
    ['urlPath === "/api/pet/capabilities"', '能力图'],
    ['urlPath === "/api/pet/embodiment"', '具身桥能力面'],
    ['urlPath === "/api/pet/todos"', '待办读面'],
    ['urlPath === "/api/pet/todos/decide"', '待办写面'],
    ['urlPath === "/api/pet/chat/stream"', '对话写面'],
    ['urlPath === "/api/pet/chat/history"', '对话历史读面'],
    ['urlPath === "/api/pet/chat/sessions"', '对话会话读面'],
    ['urlPath === "/api/pet/growth"', '成长读面'],
    ['urlPath === "/api/pet/home-guard"', '攻性防壁读面'],
    ['urlPath === "/api/pet/firewall/control"', '攻性防壁控制写面'],
    ['urlPath === "/api/pet/model-config"', '模型配置读/写面'],
    ['urlPath === "/api/pet/projects"', '项目读面'],
    ['urlPath === "/api/pet/projects/pulse"', '项目脉动写面'],
    ['urlPath === "/api/pet/projects/add"', '项目登记写面'],
    ['urlPath === "/api/pet/projects/remove"', '项目移除写面'],
    ['urlPath === "/api/pet/memory"', '记忆读面'],
    ['urlPath === "/api/pet/memory/add"', '记忆新增写面'],
    ['urlPath === "/api/pet/memory/ingest"', '记忆导入写面'],
    ['urlPath === "/api/pet/memory/update"', '记忆更新写面'],
    ['urlPath === "/api/pet/memory/delete"', '记忆删除写面'],
    ['urlPath === "/api/pet/knowledge/overview"', '知识生命周期总览读面'],
    ['urlPath === "/api/pet/kg"', '知识图谱读面'],
    ['urlPath === "/api/pet/kg/node"', '知识节点详情读面'],
    ['urlPath === "/api/pet/kg/rebuild"', '知识图谱重建写面'],
    ['urlPath === "/api/pet/inbox"', '收件箱读面'],
    ['urlPath === "/api/pet/inbox/ack-batch"', '收件箱写面'],
    ['urlPath === "/api/pet/inbox/stream"', '收件箱 SSE 面'],
  ]) {
    const at = main.indexOf(needle);
    if (at > 0 && catchAll > 0 && at > catchAll) {
      fail(`${label}路由排在 /api/ catch-all 之后（会被 404 吞掉）`);
    } else {
      pass(`${label}路由排在 catch-all 之前`);
    }
  }
} else {
  fail('apps/pet/main.js missing — cannot check 1.0 wiring');
}

// 4b) 社交/共振能力已迁出本仓（1.0 边界）；旧社交 e2e 与 nostr 依赖已清理移除。

// 5) 1.0 自持面契约测试（node:test）
const testDir = path.join(ROOT, 'test');
if (fs.existsSync(testDir)) {
  const testFiles = fs
    .readdirSync(testDir)
    .filter((n) => n.endsWith('.test.js'))
    .sort()
    .map((n) => path.join(testDir, n));
  if (testFiles.length === 0) {
    fail('no *.test.js found in test/');
  } else {
    const result = spawnSync(process.execPath, ['--test', ...testFiles], {
      stdio: 'pipe',
      cwd: ROOT,
      encoding: 'utf8',
      timeout: 180000,
      killSignal: 'SIGKILL',
    });
    if (result.error || result.signal || result.status !== 0) {
      const tail = (s) =>
        (s || '')
          .split(/\r?\n/)
          .slice(-20)
          .join('\n');
      fail(`status tests failed (exit ${result.status}, signal ${result.signal || '-'}, error ${result.error ? result.error.message : '-'})`);
      if (result.stderr) console.log(`[verify] stderr tail:\n${tail(result.stderr)}`);
      if (result.stdout) console.log(`[verify] stdout tail:\n${tail(result.stdout)}`);
    } else {
      pass(`status tests pass (${testFiles.length} files)`);
    }
  }
} else {
  fail('test/ directory missing');
}

// 5b) 行为断言门（不依赖 Electron，快速但必须绿）
for (const [script, label] of [
  ['test/status_source.check.mjs', '状态源三档诚实规则'],
  ['test/pet_status_route.check.mjs', '状态面接线与契约形状'],
  ['test/workshop_capabilities.check.mjs', '工坊能力图跨语言对照'],
  ['test/workshop_paths.check.mjs', '工坊路径门'],
  ['test/workshop_graph.check.mjs', '工坊能力图门'],
]) {
  const run = spawnSync(process.execPath, [path.join(ROOT, script)], { cwd: ROOT, encoding: 'utf8', timeout: 120000 });
  if (run.status === 0) pass(`${label}: ${script}`);
  else fail(`${label} failed: ${script} (exit ${run.status})`);
}

// 5c) 单发行包接线（0.5.0）：core 内嵌本仓，默认路径不依赖任何 dev 机绝对路径
{
  const launcherEnvPath = path.join(ROOT, 'launcher.env');
  if (fs.existsSync(launcherEnvPath)) {
    const lines = fs.readFileSync(launcherEnvPath, 'utf8').split(/\r?\n/);
    const active = lines.filter((l) => l.trim() && !l.trim().startsWith('#'));
    const abs = active.filter((l) => /^[A-Za-z]:[\\/]/.test(l.split('=').slice(1).join('=').trim()));
    if (abs.length) fail(`launcher.env 含本机绝对路径（单发行包应留默认值）: ${abs.join(' ; ')}`);
    else pass('launcher.env 无本机绝对路径（默认解析到本仓 engine/）');
  } else {
    fail('launcher.env missing');
  }
  const lifecyclePath = path.join(ROOT, 'apps/pet/embodiment/core_lifecycle.js');
  if (fs.existsSync(lifecyclePath)) {
    const lc = fs.readFileSync(lifecyclePath, 'utf8');
    for (const [needle, label] of [
      ['const REPO_ROOT = path.resolve(__dirname, "..", "..", "..")', 'core_lifecycle 默认 core home = 本仓根'],
      ['|| REPO_ROOT;', 'SIQQIS_CORE_HOME 未设时回落本仓根'],
    ]) {
      if (lc.includes(needle)) pass(label);
      else fail(`core_lifecycle missing: ${label}`);
    }
  } else {
    fail('apps/pet/embodiment/core_lifecycle.js missing');
  }
  const hookPath = path.join(ROOT, 'scripts/hooks/pet_activity_hook.py');
  if (fs.existsSync(hookPath)) {
    const hook = fs.readFileSync(hookPath, 'utf8');
    if (hook.includes('(_REPO_ROOT / "engine")')) pass('活动 hook 默认根 = <repo>/engine（与 core 数据根同源）');
    else fail('活动 hook 未回落 <repo>/engine 数据根');
  } else {
    fail('scripts/hooks/pet_activity_hook.py missing');
  }
  const mainSrc = fs.existsSync(mainPath) ? fs.readFileSync(mainPath, 'utf8') : '';
  if (mainSrc.includes('path.join(repoRoot, "engine")')) pass('main.js 活动根默认 <repo>/engine');
  else fail('main.js 活动根未默认到 <repo>/engine');
}

// 6) release-chain files must be present now (previously I0 warnings)
const releaseItems = [
  'scripts/doctor.mjs',
  'providers/registry.json',
  'scripts/pet_build.py',
];
for (const f of releaseItems) {
  if (fs.existsSync(path.join(ROOT, f))) {
    pass(`release-chain item present: ${f}`);
  } else {
    fail(`release-chain item missing: ${f}`);
  }
}

// 7) 前端死代码门（2026-12-12 审计：死样式/死 $()/未加载脚本不许再无声长大）
{
  const lintFile = path.join(ROOT, 'scripts/lint_frontend.mjs');
  if (!fs.existsSync(lintFile)) {
    fail('scripts/lint_frontend.mjs missing');
  } else {
    const run = spawnSync(process.execPath, [lintFile], { cwd: ROOT, encoding: 'utf8' });
    const tail = String(run.stdout || '').trim().split(/\r?\n/).slice(-1)[0] || '';
    if (run.status === 0) pass(`frontend dead-code lint: ${tail}`);
    else fail(`frontend dead-code lint failed (exit ${run.status})`);
  }
}

if (failures === 0) {
  console.log(`[verify] RESULT PASS${warnings ? ` (with ${warnings} warn${warnings === 1 ? '' : 's'})` : ''}`);
  process.exit(0);
} else {
  console.log(`[verify] RESULT FAIL (${failures} failed check(s), ${warnings} warn(s))`);
  process.exit(1);
}