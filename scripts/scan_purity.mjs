#!/usr/bin/env node
// Brand-neutrality purity gate for the single release package (tracked text + path names).
// Forbidden tokens: the three brand tokens defined in docs/BRAND_NEUTRALITY_CONTRACT.md
// (case-insensitive; matched in content and path names). Token spellings are assembled
// from fragments so this scanner never flags itself.
// Also fails on plaintext credential URLs (scheme://user:password@host).
import { readdirSync, readFileSync, statSync, mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { execFileSync } from 'node:child_process';
import { join, relative, sep } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { tmpdir } from 'node:os';

const HERE = fileURLToPath(new URL('.', import.meta.url));
const ROOT = join(HERE, '..');
export const TOKENS = ['dawang' + 'shan', 'a' + 'ios', '\u5927\u738b\u5c71'];
const FORBIDDEN_RE = new RegExp(TOKENS.join('|'), 'i');
const CREDENTIAL_URI_RE = /(?:postgres(?:ql)?|mysql|redis|mongodb|amqp):\/\/[^\s"'<>:@/]*:[^\s"'<>@/]{8,}@[^\s"'<>]+/i;
const SKIP_DIRS = new Set([
  '.git', 'node_modules', '__pycache__', '.pytest_cache', '.venv', 'venv',
  'dist', 'logs', 'tmp', 'data', 'htmlcov', '.mypy_cache',
]);
const SKIP_SUFFIX = new Set([
  '.png', '.jpg', '.jpeg', '.webp', '.gif', '.ico', '.woff', '.woff2', '.ttf', '.otf',
  '.zip', '.exe', '.dll', '.so', '.jar', '.moc3', '.psd', '.db', '.sqlite', '.sqlite3',
  '.pdf', '.mp3', '.mp4', '.wav', '.ogg', '.pyc', '.gz', '.bundle',
]);
// repo-relative posix path -> legal necessity reason. Keep empty unless required.
export const ALLOWLIST = {};

function suffixOf(name) {
  const i = name.lastIndexOf('.');
  return i <= 0 ? '' : name.slice(i).toLowerCase();
}

function countTokens(text) {
  const low = text.toLowerCase();
  let total = 0;
  for (const tok of TOKENS) {
    const t = tok.toLowerCase();
    let idx = low.indexOf(t);
    while (idx !== -1) {
      total += 1;
      idx = low.indexOf(t, idx + t.length);
    }
  }
  return total;
}

function walk(dir, out) {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    if (entry.isDirectory()) {
      if (SKIP_DIRS.has(entry.name)) continue;
      walk(join(dir, entry.name), out);
    } else if (entry.isFile()) {
      out.push(join(dir, entry.name));
    }
  }
}

function statSyncSafe(p) {
  return statSync(p).isFile();
}

function trackedPaths(root) {
  try {
    const out = execFileSync('git', ['ls-files', '-z'], { cwd: root, maxBuffer: 64 * 1024 * 1024 });
    return out.toString('utf8').split('\0').filter(Boolean).map((p) => join(root, p));
  } catch {
    return null;
  }
}

export function scan(root = ROOT) {
  const tracked = trackedPaths(root);
  let files;
  if (tracked) {
    files = tracked.filter((f) => {
      try {
        return statSyncSafe(f);
      } catch {
        return false;
      }
    });
  } else {
    files = [];
    walk(root, files);
  }
  const hits = [];
  for (const abs of files.sort()) {
    const rel = relative(root, abs).split(sep).join('/');
    const name = abs.split(/[\\/]/).pop();
    if (FORBIDDEN_RE.test(rel)) {
      hits.push({ path: rel, kind: 'path-name', count: countTokens(rel) });
    }
    if (SKIP_SUFFIX.has(suffixOf(name))) continue;
    if (rel in ALLOWLIST) continue;
    let text;
    try {
      text = readFileSync(abs, 'utf8');
    } catch {
      continue;
    }
    const c = countTokens(text);
    if (c > 0) hits.push({ path: rel, kind: 'content', count: c });
    if (CREDENTIAL_URI_RE.test(text)) hits.push({ path: rel, kind: 'credential-uri', count: 1 });
  }
  return hits;
}

export function burnDown(root = ROOT) {
  const hits = scan(root);
  const files = {};
  let total = 0;
  for (const h of hits) {
    total += h.count;
    files[h.path] = (files[h.path] || 0) + h.count;
  }
  return { scope: 'tracked', total, files: Object.keys(files).length, file_breakdown: files, hits };
}

export function selfTest() {
  const tmp = mkdtempSync(join(tmpdir(), 'siqqis-pet-purity-'));
  try {
    writeFileSync(join(tmp, 'clean.md'), '硅炁 siqqis core /api/siqqis/outbox\n');
    writeFileSync(join(tmp, 'chaos.md'), 'chaos is not a brand token\n');
    if (scan(tmp).length !== 0) throw new Error('clean fixture produced hits');
    for (const tok of TOKENS) {
      const p = join(tmp, 'bad.md');
      writeFileSync(p, `leak ${tok}\n`);
      const hits = scan(tmp);
      if (!hits.some((h) => h.path === 'bad.md' && h.kind === 'content')) {
        throw new Error('forbidden token was not detected');
      }
      rmSync(p);
    }
    writeFileSync(join(tmp, `${TOKENS[0]}_note.md`), 'clean body\n');
    if (!scan(tmp).some((h) => h.kind === 'path-name')) throw new Error('forbidden path name not detected');
    return true;
  } finally {
    rmSync(tmp, { recursive: true, force: true });
  }
}

function main() {
  const args = process.argv.slice(2);
  if (args.includes('--self-test')) {
    selfTest();
    console.log('purity self-test ok: positive/negative control passed');
    return 0;
  }
  if (args.includes('--burn-down')) {
    console.log(JSON.stringify(burnDown(), null, 2));
    return 0;
  }
  const hits = scan();
  if (hits.length) {
    for (const h of hits) console.log(`PURITY FAIL: ${h.path} :: ${h.kind} x${h.count}`);
    return 1;
  }
  console.log('purity ok: tracked text + path names zero forbidden brand token');
  return 0;
}

const invokedHref = process.argv[1] ? pathToFileURL(process.argv[1]).href : '';
if (import.meta.url.toLowerCase() === invokedHref.toLowerCase()) {
  process.exit(main());
}
