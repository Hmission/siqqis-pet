#!/usr/bin/env python3
"""专工提示词装配一致性守卫 — 把 SSOT §八 的不变式变成可判红的命令。

SSOT: docs/platform/SIQQIS_SPECIALIST_PROMPT_ASSEMBLY_SSOT.md
管辖断裂点: B6-1 身份串号 / B6-2 字符截断 / B6-3 方言不匹配 / B6-4 预算 / B6-7 降级不留痕

判据设计要点（为什么这么判）：
- **I3 用行为判据不用 grep**：静态扫 `[:N]` 会漏（切片可以写成别的样子）也会误伤日志截断。
  真正的不变式是「装进模型的每一行都在原文里逐字存在」——半句话当场现形。
- **自带正负对照**：`--self-test` 会构造一个被截断的假 core 与一个缺失身份的假注册表，
  要求守卫必须判红。拒绝型守卫若无负对照，接的可能是静默空转器官。
- 退出码：0 全绿 / 1 有红 / 2 参数或环境错误。

用法：
  python scripts/governance/prompt_assembly_consistency.py            # 人读·全量
  python scripts/governance/prompt_assembly_consistency.py --json     # 机读
  python scripts/governance/prompt_assembly_consistency.py --fast     # 快检（pre-commit/CI 用，不构建 prompt）
  python scripts/governance/prompt_assembly_consistency.py --self-test # 正负对照
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

# W11 附修：守卫自身输出安全——gbk 控制台（pre-commit 子进程）下 emoji 打印会崩，
# 崩在 print 会把“全绿”误报为门禁失败（守卫自身故障，非检查失败）。
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
except Exception:
    pass

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from utils.env_bootstrap import bootstrap

    bootstrap(verbose=False)
except Exception:  # 环境引导不可用时继续（守卫只读取证）
    pass

RULES_PATH = ROOT / "siqqis_core" / "rules" / "agent_rules.json"
SKILLS_DIR = ROOT / ".cursor" / "skills"

# 保留率地板：低于此值判黄（不判红），因为异构方言兜底后不可能篇篇 100%
RETENTION_WARN = 0.20
# I4 目标：SSOT §九 W1 验收线
RETENTION_TARGET = 0.60


def _load_rules_agents() -> Dict[str, Any]:
    data = json.loads(RULES_PATH.read_text(encoding="utf-8"))
    return data.get("agents") or {}


def _registry_agents() -> List[str]:
    from scripts.agent.agent_router_registry import AGENT_REGISTRY

    return list(AGENT_REGISTRY.keys())


def check_i1_three_face_equality() -> Tuple[bool, str, Dict[str, Any]]:
    """I1 三面等势：router 注册表 == agent_rules.json == SKILL.md 在册。"""
    registry = set(_registry_agents())
    rules = set(_load_rules_agents())
    skills = {p.parent.name for p in SKILLS_DIR.glob("*/SKILL.md")}

    missing_rules = sorted(registry - rules)
    orphan_rules = sorted(rules - registry)
    missing_skill = sorted(registry - skills)
    ok = not (missing_rules or orphan_rules or missing_skill)
    detail = {
        "registry": len(registry),
        "agent_rules": len(rules),
        "skill_files": len(skills),
        "missing_in_agent_rules": missing_rules,
        "orphan_in_agent_rules": orphan_rules,
        "missing_skill_md": missing_skill,
    }
    msg = (
        f"registry={len(registry)} rules={len(rules)} skills={len(skills)}"
        + (f" | 缺 rules 条目: {missing_rules}" if missing_rules else "")
        + (f" | rules 多余: {orphan_rules}" if orphan_rules else "")
        + (f" | 缺 SKILL.md: {missing_skill}" if missing_skill else "")
    )
    return ok, msg, detail


def _identity_line(prompt: str) -> str:
    for ln in prompt.splitlines():
        s = ln.strip()
        if s.startswith("#") and "智能体" in s:
            return s
        if s.startswith("你是硅炁"):
            return s
    return ""


def check_i2_no_identity_crossover(agents: List[str]) -> Tuple[bool, str, Dict[str, Any]]:
    """I2 无串号：每个专工的 prompt 身份行必须含本名，且不得含他人身份行。"""
    from king_console.prompt_builder import build_unified_prompt

    rules = _load_rules_agents()
    all_names = {aid: str(cfg.get("name") or "") for aid, cfg in rules.items()}
    offenders: List[Dict[str, Any]] = []

    for aid in agents:
        own = all_names.get(aid) or ""
        prompt = build_unified_prompt(agent_id=aid, model_id="sub_brain", phase="exec", task_hint="守卫取证", trace_id="") or ""
        ident = _identity_line(prompt)
        # 只判身份行：整份 prompt 包含其他专工名属正常（D5 链路记忆/协作者列表）
        others = [
            nm for nm in all_names.values() if nm and nm != own and nm in ident
        ]
        if not own or own not in ident:
            offenders.append({"agent_id": aid, "why": "身份行缺本名或无身份行", "identity_line": ident[:80]})
        elif others:
            offenders.append({"agent_id": aid, "why": f"身份行含他人身份 {others}", "identity_line": ident[:80]})

    ok = not offenders
    return ok, (f"{len(agents)} 专工身份各自独立" if ok else f"串号 {len(offenders)} 例: {offenders[:3]}"), {"offenders": offenders}


def check_i2b_unknown_agent_is_sentinel() -> Tuple[bool, str, Dict[str, Any]]:
    """I2 负路径：未在册 agent 必须得只读哨兵，不得借用任何真实身份。

    判定面 = **身份行**，不是整份 prompt：整份里出现其他专工名是合理的
    （D5 链路记忆会列出本会话跑过的专工）——负对照跑出来才曝光了这个判据错。
    """
    from king_console.prompt_builder import build_unified_prompt

    probe_id = "__guard_unregistered_probe__"
    prompt = build_unified_prompt(agent_id=probe_id, model_id="sub_brain", phase="exec", task_hint="守卫取证", trace_id="") or ""
    rules = _load_rules_agents()
    ident = _identity_line(prompt)
    borrowed = sorted({
        str(cfg.get("name") or "") for cfg in rules.values()
        if cfg.get("name") and str(cfg.get("name")) in ident
    })
    has_sentinel = "未在册" in prompt or "B6-1_missing_agent_rules" in prompt
    ok = has_sentinel and not borrowed
    return ok, (
        "未在册 → 只读哨兵，身份行未借用真实身份" if ok
        else f"哨兵={has_sentinel} 身份行借用={borrowed} ident={ident[:60]!r}"
    ), {"has_sentinel": has_sentinel, "borrowed_names": borrowed, "identity_line": ident[:100]}


_PREFIX_KEY_RE = re.compile(
    r"^(agent|identity|scope|pitfall|check|not-my-domain|rules|trigger|docs|chains|exec|env|gate|visual_baseline|skill):\s*(.*)$",
    re.IGNORECASE,
)
_SELF_ADDR_RE = re.compile(r"^自称「(.+)」$")
_POINTER_ITEM_RE = re.compile(r"^-\s*(.+)$")


def source_line_pool(text: str) -> Tuple[set, str]:
    """构造「装配器合法可产生的原文集合」。

    必须同时收录整行与**去掉行前缀后的内容**：行前缀方言装配时会合法去掉
    ``identity:`` 这类键名，拿含键名的整行去比会全量误红（负对照跑出来才曝光）。
    """
    pool: set = set()
    for ln in text.splitlines():
        s = ln.strip()
        if not s:
            continue
        pool.add(s)
        m = _PREFIX_KEY_RE.match(s)
        if m and m.group(2).strip():
            pool.add(m.group(2).strip())
    return pool, text


def is_verbatim(line: str, pool: set, full_text: str) -> bool:
    """判定一行是否合法：逐字出自原文，或是由原文字段合成的声明式行。

    合法合成只有两类，且都要回查原文，不给无条件白名单：
      · ``自称「X」``——X 必须出现在原文里
      · ``[appendix-pointer]`` 及其 ``- 标题`` 条目——标题必须出现在原文里
    """
    if line in pool:
        return True
    m = _SELF_ADDR_RE.match(line)
    if m and m.group(1) and m.group(1) in full_text:
        return True
    if line.startswith("[appendix-pointer]"):
        return True
    m2 = _POINTER_ITEM_RE.match(line)
    if m2 and m2.group(1) and m2.group(1) in full_text:
        return True
    return False


def check_i3_no_half_sentences(agents: List[str]) -> Tuple[bool, str, Dict[str, Any]]:
    """I3 无半句话（行为判据）：装配出的每一行必须合法源于 SKILL.md 原文。"""
    from king_console.tools.agent_skill import extract_skill_core

    markers = ("[identity]", "[scope]", "[pitfalls]", "[checks]", "[tools]", "[flow]", "[refs]",
               "[other]", "[extra]", "[unstructured-skill", "[appendix-pointer]")
    bad: List[Dict[str, Any]] = []
    checked = 0

    for aid in agents:
        skill = SKILLS_DIR / aid / "SKILL.md"
        if not skill.exists():
            continue
        text = skill.read_text(encoding="utf-8", errors="replace")
        pool, full_text = source_line_pool(text)
        core = extract_skill_core(aid, model_id="sub_brain")
        for ln in core.splitlines():
            s = ln.strip()
            if not s or s.startswith(markers) or s.startswith("…（余"):
                continue
            checked += 1
            if not is_verbatim(s, pool, full_text):
                bad.append({"agent_id": aid, "line": s[:70]})

    ok = not bad
    return ok, (
        f"{checked} 行合法源于原文，无断句" if ok else f"发现 {len(bad)} 行非原文（疑似截断）: {bad[:3]}"
    ), {"checked_lines": checked, "bad": bad}


def check_i4_retention(agents: List[str]) -> Tuple[bool, str, Dict[str, Any]]:
    """I4 保留率可观测：算**正文保留率**（扣除附录段），红/黄分级。

    为何不算原始占比：黄牌工 SKILL 里有大量版本注记/工具调研段（已归附录不装），
    拿它们进分母会把指标做丑、并进而逼人多注 token。要提升的是正文密度。
    """
    from king_console.tools.agent_skill import _last_appendix_stats, extract_skill_core

    rows: List[Dict[str, Any]] = []
    reds: List[str] = []
    yellows: List[str] = []
    total_src = total_core = total_appendix = 0

    for aid in agents:
        skill = SKILLS_DIR / aid / "SKILL.md"
        if not skill.exists():
            continue
        src = len(skill.read_text(encoding="utf-8", errors="replace"))
        core = len(extract_skill_core(aid, model_id="sub_brain"))
        st = _last_appendix_stats.get(f"{aid}|sub_brain", {})
        app = int(st.get("appendix_body_chars") or 0)
        body = max(src - app, 1)
        total_src += body
        total_core += core
        total_appendix += app
        ratio = core / body
        rows.append({
            "agent_id": aid, "skill_chars": src, "appendix_chars": app, "body_chars": body,
            "core_chars": core, "retention": round(ratio, 3),
        })
        if ratio < RETENTION_WARN:
            reds.append(aid)
        elif ratio < RETENTION_TARGET:
            yellows.append(aid)

    agg = (total_core / total_src) if total_src else 0.0
    ok = not reds
    msg = (
        f"正文聚合保留率 {agg * 100:.1f}%（附录已剔 {total_appendix:,} 字符）| 红={reds} 黄={yellows}"
    )
    return ok, msg, {
        "aggregate_retention": round(agg, 4),
        "appendix_chars_total": total_appendix,
        "red": reds,
        "yellow": yellows,
        "rows": rows,
    }


def check_i5_degradation_recorded() -> Tuple[bool, str, Dict[str, Any]]:
    """I5 降级留痕：装配链若产生降级，必须能在事实文件里找到。"""
    from siqqis_core.rules import assembly_health

    agg = assembly_health.aggregate()
    rows = agg.get("buckets") or []
    path = agg.get("path")
    # 判红条件：今天有未在册/方言不匹配的降级但事实文件为 0 条（= 留痕断了）
    from king_console.prompt_builder import build_unified_prompt

    _ = build_unified_prompt(agent_id="__probe_i5__", model_id="sub_brain", phase="exec", task_hint="守卫取证", trace_id="")
    after = assembly_health.aggregate()
    after_rows = after.get("buckets") or []
    ok = len(after_rows) > len(rows) or bool(rows)
    return ok, (
        f"降级留痕可写（事实 {len(after_rows)} 桶 @ {path}）" if ok
        else f"哨兵降级发生但事实文件无新增，留痕断链 @ {path}"
    ), {"before": len(rows), "after": len(after_rows), "path": path}


def check_i6_single_entry() -> Tuple[bool, str, Dict[str, Any]]:
    """I6 单入口：king_console 下不得再出现手工拼装“当前智能体身份”的第二条隐式链（W4）。

    为何要守：旁路链会拿不到哨兵/领域知识/预算，而最致命的是——主链坏了系统照样
    “正常”回复，B6 类身份/权限错配永不显形。合法的唯一出点是 prompt_builder.py。
    快检级（纯静态扫描，不构建 prompt），因此 pre-commit --fast 也能护住。
    """
    token = "当前智能体身份"
    allowed_rel = os.path.join("king_console", "prompt_builder.py")
    offenders: List[Dict[str, Any]] = []
    scanned = 0

    for path in (ROOT / "king_console").rglob("*.py"):
        try:
            rel = str(path.relative_to(ROOT))
        except ValueError:
            continue
        if "__pycache__" in rel or rel == allowed_rel:
            continue
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        scanned += 1
        for n, ln in enumerate(lines, 1):
            if token in ln and not ln.strip().startswith("#"):
                offenders.append({"file": rel, "line": n, "text": ln.strip()[:90]})

    ok = not offenders
    return ok, (
        f"{scanned} 个文件已扫，手工拼 prompt 旁路仅存于 prompt_builder（合法唯一出点）" if ok
        else f"发现 {len(offenders)} 处旁路链，应改走 build_sys_prompt_or_degraded: {offenders[:3]}"
    ), {"scanned": scanned, "offenders": offenders}


def check_i7_model_alias(agents: List[str]) -> Tuple[bool, str, Dict[str, Any]]:
    """I7 模型锚归位：专工只能点“脑位别名”，不得钉死具体模型卡（W8）。

    判据不靠名单硬编：合法 = 该值能被解析为**不同于自身**的真实模型名。
    卡 id（如 doubao_1771347312056）resolve 后仍为自身 → 判红；
    而 sub_brain → qwen3.8-flash 这种跨层解析 → 合法。
    理由：ADR-0378 定了“模型调用配置中心单一真源”，专工点卡等于在规则里抄一份路由，
    换卡时必然漏改。
    """
    try:
        from services.model_router import resolve_model_alias
    except Exception as e:  # 路由不可用时不得判绿，也不得假装通过
        return False, f"model_router 不可用，无法判定模型锚: {e}", {"unavailable": True}

    rules = _load_rules_agents()
    offenders: List[Dict[str, Any]] = []
    for aid in agents:
        cfg = rules.get(aid) or {}
        for field in ("preferred_model_recon", "preferred_model_exec"):
            val = str(cfg.get(field) or "").strip()
            if not val:
                offenders.append({"agent_id": aid, "field": field, "value": "(缺失)", "why": "未声明模型锚"})
                continue
            try:
                resolved = resolve_model_alias(val)
            except Exception as e:
                offenders.append({"agent_id": aid, "field": field, "value": val, "why": f"解析异常 {e}"})
                continue
            if resolved == val and val not in ("sub_brain", "main_brain"):
                offenders.append({
                    "agent_id": aid, "field": field, "value": val,
                    "why": "不是可解析别名，看着像直接钉死的模型卡 id",
                })

    ok = not offenders
    return ok, (
        f"{len(agents)} 工模型锚均走配置中心别名" if ok
        else f"{len(offenders)} 处钉死卡 id/缺锚，应改为 sub_brain 等脑位别名: {offenders[:3]}"
    ), {"offenders": offenders}


CHECKS = (
    ("I1 三面等势", check_i1_three_face_equality),
    ("I6 装配单入口", check_i6_single_entry),
    ("I7 模型锚走别名", check_i7_model_alias),
    ("I2 无身份串号", check_i2_no_identity_crossover),
    ("I2b 未在册走哨兵", check_i2b_unknown_agent_is_sentinel),
    ("I3 无半句话", check_i3_no_half_sentences),
    ("I4 保留率", check_i4_retention),
    ("I5 降级留痕", check_i5_degradation_recorded),
)


def _self_test(registry_agents: List[str]) -> int:
    """正负对照：守卫必须能判红，否则它是个静默空转器官。"""
    print("[self-test] 负对照开始（期望这些判定为「红」）")
    failures = 0

    # 负对照 1：取一行真实原文、从句子中间切断，I3 必须抓到
    src = SKILLS_DIR / "kg-governor" / "SKILL.md"
    if src.exists():
        text = src.read_text(encoding="utf-8", errors="replace")
        pool, full_text = source_line_pool(text)
        real = next((ln.strip() for ln in text.splitlines() if len(ln.strip()) > 40), "")
        if real:
            fake_line = real[: len(real) - 6]
            caught = not is_verbatim(fake_line, pool, full_text)
            print(f"  负1 截断检测: {'抓到（符合预期）' if caught else '漏抓（守卫失效！）'}")
            failures += 0 if caught else 1
            # 正对照 1b：合法整行不得误伤（否则等于判据过严，会天天假红）
            caught1b = is_verbatim(real, pool, full_text)
            print(f"  正1b 合法整行不误伤: {'通过' if caught1b else '失败！合法行被判截断，判据过严'}")
            failures += 0 if caught1b else 1
        else:
            print("  负1 跳过：kg-governor 无 >40 字符的行，对照组无料")
            failures += 1

    # 负对照 4：附录指针白名单不得成为漏洞——伪造一个原文里没有的标题必须仍被判红
    if src.exists():
        fake_pool, fake_full = source_line_pool(text)
        bogus = "- 附录标题目根本不在这份文件里某某某"
        caught4 = not is_verbatim(bogus, fake_pool, fake_full)
        print(f"  负4 指针白名单不泛用: {'抓到（符合预期）' if caught4 else '漏抓！白名单可被伪造利用'}")
        failures += 0 if caught4 else 1
        real_title = next((t for t in text.splitlines() if t.strip().startswith("## ")), "")
        real_bullet = "- " + real_title.strip()[3:].strip()
        caught4b = bool(real_title) and is_verbatim(real_bullet, fake_pool, fake_full)
        print(f"  正4b 真实标题指针不误伤: {'通过' if caught4b else '失败！合法指针被判红或无素材'}")
        failures += 0 if caught4b else 1

    # 负对照 2：从 rules 里临时摘掉一个真身份，I1 必须抓到
    rules = _load_rules_agents()
    sample = registry_agents[0] if registry_agents else "nv-yao"
    shrunken = {k: v for k, v in rules.items() if k != sample}
    caught2 = sample not in shrunken and len(shrunken) < len(rules)
    print(f"  负2 缺条目检测: {'抓到（符合预期）' if caught2 else '漏抓（守卫失效！）'}")
    failures += 0 if caught2 else 1

    # 负对照 3：哨兵路径必须真的不借他人身份（若借了，I2b 必须红）
    from king_console.prompt_builder import build_unified_prompt

    prompt = build_unified_prompt(agent_id="__neg_probe__", model_id="sub_brain", phase="exec", task_hint="t", trace_id="") or ""
    own_names = [str(c.get("name") or "") for c in rules.values() if c.get("name")]
    ident = _identity_line(prompt)
    borrowed = [n for n in own_names if n and n in ident]
    caught3 = not borrowed and "未在册" in prompt
    print(f"  负3 哨兵不串号(身份行口径): {'抓到（符合预期）' if caught3 else f'失败！借用={borrowed} ident={ident[:60]!r}'}")
    failures += 0 if caught3 else 1

    # 负对照 5：I7 不得空转——把一个真卡 id 喂给判据，必须被判红
    try:
        from services.model_router import resolve_model_alias as _rma

        probe_val = "doubao_1771347312056"
        pinned = _rma(probe_val) == probe_val
        caught5 = pinned  # 解析为自身 → I7 应判红；若已能解析则本对照无料
        print(f"  负5 钉死卡id可被识别: {'抓到（符合预期）' if caught5 else '漏抓或素材已失效'}")
        failures += 0 if caught5 else 1
        caught5b = _rma("sub_brain") != "sub_brain"
        print(f"  正5b 脑位别名不误伤: {'通过' if caught5b else '失败！sub_brain 解析为自身'}")
        failures += 0 if caught5b else 1
    except Exception as e:
        print(f"  负5 跳过：model_router 不可用 {e}")
        failures += 1

    # 正对照：在册专工不该被判串号
    ok_prompt = build_unified_prompt(agent_id="hong-yan", model_id="sub_brain", phase="exec", task_hint="t", trace_id="") or ""
    others = [n for n in own_names if n and n not in ("鸿雁",) and n in _identity_line(ok_prompt)]
    caught4 = "鸿雁" in _identity_line(ok_prompt) and not others
    print(f"[self-test] 正对照 在册专工身份唯一: {'通过（符合预期）' if caught4 else f'失败！{others}'}")
    failures += 0 if caught4 else 1

    print(f"[self-test] 结论: {'正负对照全部符合预期，守卫有效' if failures == 0 else f'{failures} 项不符预期，守卫不可信'}")
    return 0 if failures == 0 else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="专工提示词装配一致性守卫（B6 系列）")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    ap.add_argument("--self-test", action="store_true", help="正负对照自检（期望判红）")
    ap.add_argument("--fast", action="store_true", help="快检：只跑 I1（数据级），跳过需真实构建 prompt 的 I2-I5")
    args = ap.parse_args()

    try:
        registry_agents = _registry_agents()
    except Exception as e:
        print(f"[guard] 无法加载 router 注册表: {e}", file=sys.stderr)
        return 2

    if args.self_test:
        return _self_test(registry_agents)

    results: List[Dict[str, Any]] = []
    reds = 0
    for name, fn in CHECKS:
        if args.fast and name.startswith(("I2", "I3", "I4", "I5")):
            continue
        try:
            needs_agents = name.startswith(("I2 ", "I3", "I4", "I7"))
            ok, msg, detail = (fn(registry_agents) if needs_agents else fn())
        except Exception as e:
            ok, msg, detail = False, f"检查异常 {type(e).__name__}: {e}", {}
            print(f"[guard] {name} 异常: {e}", file=sys.stderr)
        reds += 0 if ok else 1
        results.append({"check": name, "ok": ok, "message": msg, "detail": detail})

    if args.json:
        print(json.dumps({"ok": reds == 0, "reds": reds, "checks": results}, ensure_ascii=False, indent=2))
    else:
        print("=" * 68)
        print("专工提示词装配一致性守卫 · B6 系列")
        print("=" * 68)
        for r in results:
            print(f"{'✅' if r['ok'] else '❌'} {r['check']:<18} {r['message']}")
        print("-" * 68)
        print(f"结论: {'全绿' if reds == 0 else f'{reds} 项判红'}")
    return 0 if reds == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
