// 诊断脚本（非产品代码）：验证本地 relay 的可寻址事件语义，
// 并证明“无 d tag + 每频道一个事件”会互相覆盖，而“单事件多 t 标签 + 显式 d”不会。
//
// 复跑：node test/relay_slot_check.mjs
import { spawn } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { SimplePool, finalizeEvent, generateSecretKey } from "nostr-tools";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const PORT = Number(process.env.SLOT_RELAY_PORT || 7788);
const RELAY = `ws://127.0.0.1:${PORT}`;
const KIND = 30078;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function waitPort(port, timeout = 8000) {
  const { default: net } = await import("node:net");
  const start = Date.now();
  while (Date.now() - start < timeout) {
    const ok = await new Promise((resolve) => {
      const socket = net.connect({ host: "127.0.0.1", port }, () => {
        socket.end();
        resolve(true);
      });
      socket.on("error", () => resolve(false));
      socket.setTimeout(500, () => {
        socket.destroy();
        resolve(false);
      });
    });
    if (ok) return true;
    await sleep(120);
  }
  throw new Error("relay 未就绪");
}

function collect(pool, filter, windowMs = 900) {
  return new Promise((resolve) => {
    const out = [];
    const sub = pool.subscribeMany([RELAY], filter, { onevent: (e) => out.push(e) });
    setTimeout(() => {
      sub.close();
      resolve(out);
    }, windowMs);
  });
}

let relay = null;
let failed = 0;
const ok = (msg) => console.log(`[slot] PASS ${msg}`);
const fail = (msg) => {
  failed += 1;
  console.log(`[slot] FAIL ${msg}`);
};

try {
  relay = spawn(process.execPath, [path.join(ROOT, "test", "support", "local_nostr_relay.mjs"), String(PORT)], {
    cwd: ROOT,
    stdio: ["ignore", "pipe", "pipe"],
  });
  await waitPort(PORT);

  const pool = new SimplePool();

  // 场景 1：修复前的形态 —— 每频道一个事件、都没有 d tag
  const oldKey = generateSecretKey();
  await pool.publish([RELAY], finalizeEvent({ kind: KIND, created_at: 1, tags: [["t", "ch-aios"]], content: "old-1" }, oldKey));
  await pool.publish([RELAY], finalizeEvent({ kind: KIND, created_at: 1, tags: [["t", "ch-deskpet"]], content: "old-2" }, oldKey));
  const oldAios = await collect(pool, { kinds: [KIND], "#t": ["ch-aios"] });
  const oldDesk = await collect(pool, { kinds: [KIND], "#t": ["ch-deskpet"] });
  if (oldAios.length === 0) ok("旧形态：先发的 aios 频道事件被同槽位覆盖（预期缺陷已复现）");
  else fail(`旧形态：aios 频道仍有 ${oldAios.length} 条，未复现覆盖`);
  if (oldDesk.length === 1) ok("旧形态：只有后发的 deskpet 频道存活");
  else fail(`旧形态：deskpet 频道 ${oldDesk.length} 条，预期 1`);

  // 场景 2：修复后的形态 —— 单事件多 t 标签 + 显式 d 槽位（独立频道名，避免与场景 1 串号）
  const newKey = generateSecretKey();
  const CH_A = "ch2-aios";
  const CH_B = "ch2-deskpet";
  const both = finalizeEvent(
    { kind: KIND, created_at: 2, tags: [["d", "pulse"], ["t", CH_A], ["t", CH_B]], content: "new-1" },
    newKey,
  );
  await pool.publish([RELAY], both);
  const newAios = await collect(pool, { kinds: [KIND], "#t": [CH_A] });
  const newDesk = await collect(pool, { kinds: [KIND], "#t": [CH_B] });
  const sawBoth = (list) => list.length === 1 && list[0].id === both.id;
  if (sawBoth(newAios)) ok("新形态：aios 频道可达同一事件");
  else fail(`新形态：aios 频道 ${newAios.length} 条，预期 1`);
  if (sawBoth(newDesk)) ok("新形态：deskpet 频道可达同一事件（双频道同时可见）");
  else fail(`新形态：deskpet 频道 ${newDesk.length} 条，预期 1`);

  // 场景 3：同 d 槽位的新脉冲覆盖旧脉冲（“只保留最新一条”）
  const newer = finalizeEvent(
    { kind: KIND, created_at: 3, tags: [["d", "pulse"], ["t", CH_A], ["t", CH_B]], content: "new-2" },
    newKey,
  );
  await pool.publish([RELAY], newer);
  const afterReplace = await collect(pool, { kinds: [KIND], "#t": [CH_A] });
  if (afterReplace.length === 1 && afterReplace[0].id === newer.id) ok("新脉冲覆盖旧脉冲，槽位只留最新一条");
  else fail(`槽位覆盖异常：${afterReplace.length} 条`);

  pool.close([RELAY]);
} catch (err) {
  fail(err.message);
} finally {
  if (relay) relay.kill();
  await sleep(200);
  console.log(failed === 0 ? "[slot] RESULT PASS" : `[slot] RESULT FAIL (${failed})`);
  process.exit(failed === 0 ? 0 : 1);
}