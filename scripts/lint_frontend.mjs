/**
 * 前端死代码门（2026-12-12 审计新增）
 *
 * 只查三件"不用跑浏览器就能抓"的腐化：
 *   ① CSS 里出现、DOM 里没有的 id（样式写给了不存在的元素）
 *   ② JS 里 $("id") 取不到（拿不到就是死块，或拼错）
 *   ③ public 下没有任何 <script>/引用加载的 .js（随包发布却永不执行）
 *
 * 为什么它要进 verify：这些东西不会报错、不会被测试发现，只会一直变大。
 * 零依赖、零误报优先；任何读不到文件的情形直接报错退出（不许静默 PASS）。
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const PUBLIC = path.join(ROOT, "apps", "pet", "public");
const INDEX = path.join(PUBLIC, "index.html");

const html = fs.readFileSync(INDEX, "utf8");
const styleEnd = html.indexOf("</style>");
if (styleEnd < 0) {
  console.error("[lint] index.html 里找不到 </style>，布局变了？先修这个门");
  process.exit(2);
}
const css = html.slice(0, styleEnd);
const dom = html.slice(styleEnd);

const HEX = /^#([0-9a-f]{3}|[0-9a-f]{4}|[0-9a-f]{6}|[0-9a-f]{8})$/i;
const unique = (list) => [...new Set(list)];

const domIds = new Set(unique([...dom.matchAll(/\bid="([A-Za-z0-9_-]+)"/g)].map((m) => m[1])));
const cssIds = unique([...css.matchAll(/#([A-Za-z][A-Za-z0-9_-]*)/g)].map((m) => `#${m[1]}`)).filter((one) => !HEX.test(one)).map((one) => one.slice(1));
const jsIds = unique([...html.matchAll(/\$\("([A-Za-z0-9_-]+)"\)/g)].map((m) => m[1]));

const deadCss = cssIds.filter((id) => !domIds.has(id));
const deadJs = jsIds.filter((id) => !domIds.has(id));

// ③ 未被加载的 js（vendor/ 是第三方库，不算）
// 加载方式有三种：<script src>、模块 import、动态 import()
const scriptSrc = new Set([
  ...[...html.matchAll(/<script[^>]+src="([^"]+)"/g)].map((m) => m[1].replace(/^\//, "")),
  ...[...html.matchAll(/from\s+"(\/[^"]+\.js)"/g)].map((m) => m[1].replace(/^\//, "")),
  ...[...html.matchAll(/import\(\s*"(\/[^"]+\.js)"/g)].map((m) => m[1].replace(/^\//, "")),
]);
const publicJs = fs
  .readdirSync(PUBLIC, { withFileTypes: true })
  .filter((e) => e.isFile() && e.name.endsWith(".js") && e.name !== "index.html")
  .map((e) => e.name);
const unloaded = publicJs.filter((name) => !scriptSrc.has(name));

const problems = [];
for (const id of deadCss) problems.push(`CSS 有、DOM 无：#${id}`);
for (const id of deadJs) problems.push(`JS $("${id}") 取不到`);
for (const name of unloaded) problems.push(`public/${name} 没有被任何 <script> 加载`);

// ④ 结构：普通规则体内不许再出现普通规则（CSS 嵌套）。本次事故：删规则时漏删右括号，
//   后面整段 CSS 被浏览器当嵌套吞进 body.chat-open #chat-panel，小宠容器因此丢掉 position:fixed。
//   @keyframes / @media 里的花括号是合法的，用栈区分父级是不是 @ 规则。
{
  const stack = [];
  let segStart = 0;
  for (let i = 0; i < css.length; i++) {
    const ch = css[i];
    if (ch === "{") {
      const raw = css.slice(segStart, i);
      const sel = raw.replace(/\/\*[\s\S]*?\*\//g, "").trim().replace(/\s+/g, " ").slice(0, 60);
      const isAt = sel.startsWith("@");
      const parentIsPlainRule = stack.length > 0 && stack[stack.length - 1] === false;
      if (parentIsPlainRule && !isAt) {
        problems.push(`CSS 结构损坏：普通规则里嵌套了规则（内层 ${sel}）`);
      }
      stack.push(isAt);
      segStart = i + 1;
    } else if (ch === "}") {
      stack.pop();
      segStart = i + 1;
    }
  }
}

console.log(`[lint] DOM id ${domIds.size} / CSS id ${cssIds.length} / JS $() ${jsIds.length} / public js ${publicJs.length}`);
if (problems.length) {
  console.log(`[lint] 发现 ${problems.length} 处死代码：`);
  for (const one of problems) console.log(`  - ${one}`);
  process.exit(1);
}
console.log("[lint] PASS 没有死样式 / 死 $() / 未加载脚本");