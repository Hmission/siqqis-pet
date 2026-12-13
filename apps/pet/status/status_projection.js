"use strict";
// siqqis.pet.status.v1 投影：组装 C1 对象 + 派生 activity.state。
// 只产有证据的字段；1.0 不产 task/notification/patrol/vitality/observation/social/agent/session/body（无写方，产了即合成常量）。
// 阈值/映射/优先级一律从 config/status_contract.json 读（C4b），禁硬编码第二份。

const {
  loadContract,
  runtimePaths,
  readRecentEventList,
  readPlatforms,
} = require("./activity_reader.js");

// activity.state 派生（C1 冻结，优先级自上而下）：
// 1 任一 error→alert（reason=label+detail）；2 否则任一 waiting→waiting；3 否则任一 working→working；
// 4 否则全 offline/unknown→unknown；5 否则 idle。
function deriveActivity(entries, contract) {
  for (const state of contract.activity_state_priority) {
    const hit = entries.find((e) => e.state === state);
    if (!hit) continue;
    if (state === "error") return { state: "alert", reason: `${hit.label} ${hit.evidence.detail}` };
    return { state, reason: null };
  }
  if (entries.every((e) => e.state === "offline" || e.state === "unknown")) return { state: "unknown", reason: null };
  return { state: "idle", reason: null };
}

function buildStatus({ root, registry, probe }) {
  const contract = loadContract();
  const platforms = readPlatforms({ root, registry, probe });
  const entries = platforms.platforms;
  const { eventsPath } = runtimePaths(root, contract);
  const recent = readRecentEventList(eventsPath, contract);
  const t0entry = entries.find((e) => e.evidence.tier === "T0_hook");
  return {
    schema: contract.status_schema,
    generated_at: new Date().toISOString().replace(/\.\d{3}Z$/, "Z"),
    activity: deriveActivity(entries, contract),
    freshness: { tier: platforms.status, age_sec: t0entry ? t0entry.freshness.age_sec : null },
    platforms,
    events: { status: recent.length ? "measured" : "missing", recent },
  };
}

module.exports = { buildStatus, deriveActivity };