import { spawn } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const relays = (process.env.E2E_PUBLIC_RELAYS || "")
  .split(",")
  .map((item) => item.trim())
  .filter(Boolean);

if (relays.length === 0) {
  console.error("[e2e:public] FAIL 必须显式设置 E2E_PUBLIC_RELAYS=wss://relay1,wss://relay2");
  console.error("  公共门不允许回落到本地 relay；本机网络需要代理时同时设置 PET_RESONANCE_PROXY=http://127.0.0.1:7897");
  process.exit(2);
}

const child = spawn(process.execPath, [path.join(ROOT, "test", "e2e_resonance.mjs")], {
  cwd: ROOT,
  stdio: "inherit",
  env: { ...process.env, E2E_FORCE_PUBLIC: "1" },
});
child.on("exit", (code, signal) => {
  if (signal) {
    console.error(`[e2e:public] child terminated by ${signal}`);
    process.exit(1);
  }
  process.exit(code === null ? 1 : code);
});