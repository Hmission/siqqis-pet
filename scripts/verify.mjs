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

// 1) Required files exist
const requiredFiles = [
  'package.json',
  'apps/pet/main.js',
  'apps/pet/preload.js',
  'apps/pet/public/index.html',
  'apps/pet/public/resonance_panel.js',
  'apps/pet/public/resonance_panel.css',
  'apps/pet/social/contracts/index.js',
  'apps/pet/social/contracts/state_v2.js',
  'apps/pet/social/crypto/index.js',
  'apps/pet/social/v1/index.js',
  'apps/pet/social/v1/pow.js',
  'apps/pet/social/v1/resonance_runtime.js',
  'apps/pet/social/v1/transport/index.js',
  'apps/pet/social/v1/transport/composite.js',
  'apps/pet/social/v1/transport/proxy_ws.js',
  'scripts/doctor.mjs',
  'scripts/pet_build.py',
  'providers/registry.json',
  'apps/pet/dist/deepfash2q/model.model3.json',
  'apps/pet/dist/deepfash2q/build.lock.json',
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
    for (const name of ['doctor', 'build', 'build:verify', 'package', 'e2e:manual', 'e2e:public', 'e2e:dom']) {
      if (typeof scripts[name] === 'string' && scripts[name].length > 0) {
        pass(`package.json script exists: ${name}`);
      } else {
        fail(`package.json script missing: ${name}`);
      }
    }
    if (pkg.dependencies && typeof pkg.dependencies.ws === 'string') {
      pass('dependencies.ws present (proxy transport runtime)');
    } else {
      fail('dependencies.ws missing (proxy transport needs ws at runtime)');
    }
    if (pkg.dependencies && typeof pkg.dependencies['nostr-tools'] === 'string') {
      pass(`dependencies.nostr-tools present (${pkg.dependencies['nostr-tools']})`);
    } else {
      fail('dependencies.nostr-tools missing');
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
  if (html.includes('resonance_panel.js') && html.includes('resonance_panel.css')) {
    pass('index.html loads resonance_panel.js and resonance_panel.css');
  } else {
    fail('index.html missing resonance_panel.js or resonance_panel.css reference');
  }
  if (html.includes('rail-resonance') && html.includes('resonance-panel')) {
    pass('index.html has rail-resonance and resonance-panel mount points');
  } else {
    fail('index.html missing rail-resonance or resonance-panel mount point');
  }
  if (html.includes('pet-local-token')) {
    pass('index.html has pet-local-token meta for local API auth');
  } else {
    fail('index.html missing pet-local-token meta');
  }
  for (const id of ['resonance-settings-save', 'resonance-relays', 'resonance-local-enabled', 'resonance-checklist-id', 'resonance-postcard-id']) {
    if (html.includes(`id="${id}"`)) pass(`index.html has #${id}`);
    else fail(`index.html missing #${id}`);
  }
} else {
  fail('apps/pet/public/index.html missing — cannot check panel wiring');
}

// 4) main.js: resonance API route + runtime/transport references
const mainPath = path.join(ROOT, 'apps/pet/main.js');
if (fs.existsSync(mainPath)) {
  const main = fs.readFileSync(mainPath, 'utf8');
  if (main.includes('/api/pet-social/resonance/')) {
    pass('main.js contains /api/pet-social/resonance/ route');
  } else {
    fail('main.js missing /api/pet-social/resonance/ route');
  }
  if (main.includes('ResonanceRuntime') && main.includes('NostrTransport')) {
    pass('main.js references ResonanceRuntime and NostrTransport');
  } else {
    fail('main.js missing ResonanceRuntime or NostrTransport reference');
  }
  if (main.includes('legacy_social_disabled') && main.includes('PET_LEGACY_SOCIAL')) {
    pass('main.js has legacy social API kill switch');
    if (main.indexOf('urlPath.startsWith("/api/pet-social/resonance/")') < main.indexOf('legacy_social_disabled')) {
      pass('resonance route is checked before legacy social guard');
    } else {
      fail('resonance route appears after legacy social guard');
    }
  } else {
    fail('main.js missing legacy social API kill switch');
  }
  if (main.includes('onAccepted') && main.includes('blocked_pulses') && main.includes('migrateState')) {
    pass('main.js wires receive persistence, blocked state and StateV2 migration');
  } else {
    fail('main.js missing receive persistence / blocked state / StateV2 migration');
  }
  for (const [needle, label] of [
    ['pet-local-token', 'local API token injection'],
    ['x-pet-token', 'local API token enforcement'],
    ['CompositeTransport', 'composite transport wiring'],
    ['/resonance/confirm', 'safety-code confirm route'],
    ['/resonance/settings', 'settings route'],
    ['/resonance/focus/cancel', 'focus cancel route'],
    ['/resonance/traces/clear', 'traces clear route'],
  ]) {
    if (main.includes(needle)) pass(`main.js has ${label}`);
    else fail(`main.js missing ${label} (${needle})`);
  }
} else {
  fail('apps/pet/main.js missing — cannot check resonance wiring');
}

// 4b) behavior checks for P0-3/P0-5 (not just string presence)
try {
  const stateV2 = require(path.join(ROOT, 'apps/pet/social/contracts/state_v2.js'));
  const pow = require(path.join(ROOT, 'apps/pet/social/v1/pow.js'));
  const catalog = require(path.join(ROOT, 'apps/pet/social/contracts/catalog.js'));
  const helpPackage = require(path.join(ROOT, 'apps/pet/social/contracts/help_package.js'));
  const defaultState = stateV2.defaultStateV2();
  if (!Array.isArray(defaultState.blocked_pulses) || !Array.isArray(defaultState.blocked_sessions)) {
    throw new Error('default StateV2 missing blocked arrays');
  }
  const migrated = stateV2.migrateState({
    schema: 'siqqis.pet.social.state.v1',
    identity: null,
    relationships: { r1: { relationship_id: 'r1', state: 'active' } },
    pending_invites: { i1: { invite_id: 'i1' } },
    settings: { version: 1 },
  });
  if (migrated.relationships_legacy.length !== 1 || migrated.pending_invites_legacy.length !== 1) {
    throw new Error('StateV2 migration did not preserve legacy data');
  }
  const normalized = stateV2.normalizeStateV2({ ...defaultState, blocked_pulses: undefined, blocked_sessions: undefined });
  stateV2.validateStateV2(normalized);
  const pulse = {
    v: 1,
    kind: 'siqqis.resonance.pulse.v1',
    pulse_id: 'verify-pulse',
    session_key: 'session',
    signing_key: 'signing',
    display_name: 'verify',
    avatar_pack: 'pack',
    status_code: 'working',
    tags: ['aios'],
    intent: 'companion',
    geo_band: 'wx4g0',
    time_bucket: '2026-12-11T10:30',
  };
  const mined = pow.minePow(pulse, { bits: 4, noncePrefix: 'verify' });
  pow.verifyPow(mined, { bits: 4 });
  let tamperRejected = false;
  try {
    pow.verifyPow({ ...mined, status_code: 'break' }, { bits: 4 });
  } catch {
    tamperRejected = true;
  }
  if (!tamperRejected) throw new Error('tampered PoW was accepted');
  if (!Array.isArray(catalog.CHECKLIST_IDS) || catalog.CHECKLIST_IDS.length < 3) {
    throw new Error('formal checklist catalog missing/too small');
  }
  if (!Array.isArray(catalog.POSTCARD_ASSET_IDS) || catalog.POSTCARD_ASSET_IDS.length < 3) {
    throw new Error('formal postcard catalog missing/too small');
  }
  let placeholderRejected = false;
  try {
    helpPackage.validateHelpPackage({
      kind: 'siqqis.help_package.v1',
      package_id: 'verify-help',
      package_type: 'checklist',
      catalog_version: 1,
      payload: { checklist_id: 'default' },
      from_pet: 'ed25519:verify-a',
      to_pet: 'ed25519:verify-b',
      sig: 'x',
    });
  } catch (err) {
    if (err.code !== 'help_package_payload_unknown_id') throw err;
    placeholderRejected = true;
  }
  if (!placeholderRejected) throw new Error("help package accepted 'default' placeholder");
  pass('behavior: StateV2 migration/normalize + PoW mine/verify/tamper + formal help catalog');
} catch (err) {
  fail(`behavior checks failed: ${err.message}`);
}

// 5) social tests run green (recursive, with timeout)
function collectTestFiles(dir) {
  const out = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) out.push(...collectTestFiles(full));
    else if (entry.isFile() && entry.name.endsWith('.test.js')) out.push(full);
  }
  return out;
}

const testDir = path.join(ROOT, 'apps/pet/social/test');
if (fs.existsSync(testDir)) {
  const testFiles = collectTestFiles(testDir).sort();
  if (testFiles.length === 0) {
    fail('no *.test.js found in apps/pet/social/test');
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
      fail(`social tests failed (exit ${result.status}, signal ${result.signal || '-'}, error ${result.error ? result.error.message : '-'})`);
      if (result.stderr) console.log(`[verify] stderr tail:\n${tail(result.stderr)}`);
      if (result.stdout) console.log(`[verify] stdout tail:\n${tail(result.stdout)}`);
    } else {
      pass(`social tests pass (${testFiles.length} files)`);
    }
  }
} else {
  fail('apps/pet/social/test directory missing');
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