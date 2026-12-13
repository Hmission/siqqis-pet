import fs from 'node:fs';
import path from 'node:path';
import dgram from 'node:dgram';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const require = createRequire(import.meta.url);

const REGISTRY_PATH = path.join(ROOT, 'providers', 'registry.json');
const PETPACKS_INDEX = path.join(ROOT, 'apps', 'pet', 'public', 'petpacks', 'index.json');
const UDP_PORT = 41234;
const UDP_HOST = '127.0.0.1';
const MIN_NODE_MAJOR = 20;

let failures = 0;
let warnings = 0;

function pass(id, msg) {
  console.log(`[doctor] PASS ${id} ${msg}`);
}

function warn(id, msg) {
  warnings += 1;
  console.log(`[doctor] WARN ${id} ${msg}`);
}

function fail(id, msg) {
  failures += 1;
  console.log(`[doctor] FAIL ${id} ${msg}`);
}

function skip(id, msg) {
  console.log(`[doctor] SKIP ${id} ${msg}`);
}

function report(required, id, msg, present, missingMsg) {
  if (present) pass(id, msg);
  else if (required) fail(id, missingMsg);
  else warn(id, missingMsg);
}

function loadRegistry() {
  if (!fs.existsSync(REGISTRY_PATH)) {
    fail('registry', `providers/registry.json 缺失（${path.relative(ROOT, REGISTRY_PATH)}）`);
    process.exit(1);
  }
  let raw;
  try {
    raw = JSON.parse(fs.readFileSync(REGISTRY_PATH, 'utf8'));
  } catch (err) {
    fail('registry', `providers/registry.json 解析失败：${err.message}`);
    process.exit(1);
  }
  if (!raw || !Array.isArray(raw.providers) || raw.providers.length === 0) {
    fail('registry', 'providers/registry.json 缺少非空 providers 数组');
    process.exit(1);
  }
  return raw.providers;
}

function resolveModule(name) {
  try {
    require.resolve(name);
    return { ok: true };
  } catch (err) {
    return { ok: false, reason: err.code === 'MODULE_NOT_FOUND' ? '未安装' : err.message };
  }
}

function checkProviders(providers) {
  for (const p of providers) {
    const id = p.id || '<missing-id>';
    const desc = p.description || '';
    const check = p.check || {};
    const required = Boolean(p.required);

    if (check.type === 'file') {
      const present = Boolean(check.path) && fs.existsSync(path.join(ROOT, check.path));
      report(required, id, desc, present, `${desc} — 缺失：${check.path}`);
    } else if (check.type === 'module') {
      const res = resolveModule(check.name);
      report(required, id, desc, res.ok, `${desc} — 不可解析（${res.reason}）：${check.name}`);
    } else if (check.type === 'command') {
      skip(id, `${desc} — command 类不实际执行，可达性/可用性由后续专项探测给出`);
    } else {
      fail(id, `未知 check.type「${check.type}」（仅支持 file/module/command）`);
    }
  }
}

function checkNodeRuntime() {
  const major = Number(process.versions.node.split('.')[0]);
  if (Number.isFinite(major) && major >= MIN_NODE_MAJOR) {
    pass('node-runtime', `Node ${process.versions.node} >= ${MIN_NODE_MAJOR}`);
  } else {
    fail('node-runtime', `Node ${process.versions.node} 低于 ${MIN_NODE_MAJOR}，请升级`);
  }
}

function checkElectronBinary() {
  const exe = process.platform === 'win32'
    ? path.join(ROOT, 'node_modules', 'electron', 'dist', 'electron.exe')
    : path.join(ROOT, 'node_modules', '.bin', 'electron');
  if (fs.existsSync(exe)) {
    pass('electron-binary', `Electron 可执行文件存在：${path.relative(ROOT, exe)}`);
  } else {
    fail('electron-binary', `Electron 可执行文件缺失：${path.relative(ROOT, exe)}`);
  }
}

function checkDefaultPetpackModel() {
  if (!fs.existsSync(PETPACKS_INDEX)) {
    fail('petpack-model', `petpacks 索引缺失：apps/pet/public/petpacks/index.json`);
    return;
  }
  let index;
  try {
    index = JSON.parse(fs.readFileSync(PETPACKS_INDEX, 'utf8'));
  } catch (err) {
    fail('petpack-model', `petpacks 索引解析失败：${err.message}`);
    return;
  }
  const packs = Array.isArray(index.packs) ? index.packs : [];
  if (packs.length === 0) {
    fail('petpack-model', 'petpacks 索引中 packs 为空，无任何可用形象包');
    return;
  }
  const picked = packs.find((p) => p && p.default === true) || packs[0];
  const packId = picked && picked.id;
  if (!packId) {
    fail('petpack-model', 'petpacks 索引首项缺少 id 字段');
    return;
  }
  const modelPath = path.join(ROOT, 'apps', 'pet', 'dist', packId, 'model.model3.json');
  if (fs.existsSync(modelPath)) {
    pass('petpack-model', `默认包 ${packId} 模型产物存在：apps/pet/dist/${packId}/model.model3.json`);
  } else {
    fail('petpack-model', `默认包 ${packId} 模型产物缺失：apps/pet/dist/${packId}/model.model3.json`);
  }
}

async function probeUdpPort() {
  const socket = dgram.createSocket('udp4');
  try {
    await new Promise((resolve, reject) => {
      socket.once('error', reject);
      socket.bind(UDP_PORT, UDP_HOST, () => {
        socket.removeAllListeners('error');
        resolve();
      });
    });
    pass('udp-port', `UDP ${UDP_HOST}:${UDP_PORT} 可绑定，本地共鸣端口空闲`);
  } catch (err) {
    if (err.code === 'EADDRINUSE') {
      warn('udp-port', `UDP ${UDP_HOST}:${UDP_PORT} 已被占用（可能桌宠正在运行）`);
    } else {
      warn('udp-port', `UDP ${UDP_HOST}:${UDP_PORT} 绑定失败：${err.code || err.message}`);
    }
  } finally {
    try {
      socket.close();
    } catch {
      // 已关闭或从未绑定成功，无需处理
    }
  }
}

async function main() {
  const providers = loadRegistry();
  checkProviders(providers);
  checkNodeRuntime();
  checkElectronBinary();
  checkDefaultPetpackModel();
  await probeUdpPort();
}

try {
  await main();
} catch (err) {
  fail('doctor', `自检异常：${err && err.stack ? err.stack : err}`);
}

console.log(`[doctor] RESULT ${failures === 0 ? (warnings > 0 ? 'WARN' : 'PASS') : 'FAIL'} (fails=${failures} warns=${warnings})`);
process.exit(failures === 0 ? 0 : 1);
