/**
 * build 前 CSS 防丢脚本
 *
 * 功能：把 king_console/static/[styles/ + style.css] 拷回 web_ui/public/
 *       确保任何直接改 static 的热修在 Vite emptyOutDir 销毁前被保留
 *
 * 触发：npm run build 链中 prebuild + postbuild 双方向锁
 *
 * 设计逻辑：
 *   - prebuild: 从 static/ 向 public/ 同步 → 保留直接热修
 *   - postbuild: 从 static/ 向 public/ 同步 → build 后两面一致
 *   双方向 += 无论在哪边改，build 后两边的 CSS 都是最新版
 */

import { copyFileSync, existsSync, mkdirSync, readdirSync } from 'fs';
import { resolve, dirname } from 'path';
import { fileURLToPath } from 'url';

const __dirname = dirname(fileURLToPath(import.meta.url));
const PROJECT_ROOT = resolve(__dirname, '..');
const KING_CONSOLE = resolve(PROJECT_ROOT, '..');

const srcBase = resolve(KING_CONSOLE, 'static');
const dstBase = resolve(PROJECT_ROOT, 'public');

function syncFile(relativePath) {
  const src = resolve(srcBase, relativePath);
  const dst = resolve(dstBase, relativePath);
  if (!existsSync(src)) return false;
  const dstDir = dirname(dst);
  if (!existsSync(dstDir)) mkdirSync(dstDir, { recursive: true });
  copyFileSync(src, dst);
  return true;
}

function syncStyles() {
  let count = 0;

  // Sync style.css in root
  if (syncFile('style.css')) {
    console.log('[sync-css-back] synced style.css');
    count++;
  }

  // Sync all .css files under styles/
  const srcStyles = resolve(srcBase, 'styles');
  if (existsSync(srcStyles)) {
    const files = readdirSync(srcStyles).filter(f => f.endsWith('.css'));
    for (const file of files) {
      syncFile(`styles/${file}`);
      count++;
    }
  }

  console.log(`[sync-css-back] synced ${count} file(s) from static/ → public/`);
}

try {
  syncStyles();
  process.exit(0);
} catch (err) {
  console.error('[sync-css-back] ERROR:', err.message);
  // Non-fatal: don't break the build
  process.exit(0);
}
