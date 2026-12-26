#!/usr/bin/env python3
"""growth_iteration.py — 奴家自主成长迭代执行器（骨架）

SSOT: docs/platform/NV_YAO_GROWTH_ITERATION_SSOT.md

迭代四拍循环：
    inspect (审视) → plan (规划) → upgrade (升级) → reflect (反思)

使用：
    python scripts/agent/growth_iteration.py status
    python scripts/agent/growth_iteration.py inspect
    python scripts/agent/growth_iteration.py plan --topic proprioception
    python scripts/agent/growth_iteration.py upgrade
    python scripts/agent/growth_iteration.py reflect
    python scripts/agent/growth_iteration.py new
    python scripts/agent/growth_iteration.py rollback

产出：
    data/private/nv_yao_inner/iterations/iter-{N}/
        state.json           # 当前迭代状态
        inspect.md           # inspect 拍产出
        plan.md              # plan 拍产出
        upgrade.md           # upgrade 拍产出
        reflect.md           # reflect 拍产出
        observer_check.md    # 请求 observer 的文件（N%5==0 轮次生成）

契约：
    - 产出入私域（nv_yao_inner/），不入 git
    - 脚本骨架版不调 LLM，只搭状态机 + 模板骨架
    - 将来可由 do_trigger.py 或 cron/dispatch 外部触发
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
# Windows 管道/PowerShell 重定向下 stdout 回落 GBK，打印 ✅/❌/🔒/↔ 等字符即 UnicodeEncodeError；
# 本脚本判成败只信退出码 → 崩溃会把全绿伪装成失败（家规先例: safe_stage.py / hook_health.py /
# check_code_norms.py）。自含导入 + 异常不抛：补保护绝不反碎宿主脚本。
try:
    import sys as _siqqis_core_guard_sys
    for _siqqis_core_guard_s in (_siqqis_core_guard_sys.stdout, _siqqis_core_guard_sys.stderr):
        if hasattr(_siqqis_core_guard_s, "reconfigure"):
            _siqqis_core_guard_s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

ITER_DIR = ROOT / "data" / "private" / "nv_yao_inner" / "iterations"
SSOT_PATH = ROOT / "docs" / "platform" / "NV_YAO_GROWTH_ITERATION_SSOT.md"
BIOMAP_PATH = ROOT / "docs" / "platform" / "NV_YAO_BIOMIMETIC_MAP.md"

BEATS = ("inspect", "plan", "upgrade", "reflect")
NEXT_BEAT = {"inspect": "plan", "plan": "upgrade", "upgrade": "reflect", "reflect": None}


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _list_iterations() -> list[Path]:
    ITER_DIR.mkdir(parents=True, exist_ok=True)
    return sorted(p for p in ITER_DIR.iterdir() if p.is_dir() and p.name.startswith("iter-"))


def _current_iter_dir() -> Path | None:
    iters = _list_iterations()
    return iters[-1] if iters else None


def _load_state(iter_dir: Path) -> dict:
    state_f = iter_dir / "state.json"
    if not state_f.exists():
        return {}
    try:
        return json.loads(state_f.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}


def _save_state(iter_dir: Path, state: dict) -> None:
    iter_dir.mkdir(parents=True, exist_ok=True)
    (iter_dir / "state.json").write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def _new_iter(topic: str | None = None) -> Path:
    existing = _list_iterations()
    next_n = len(existing)
    d = ITER_DIR / f"iter-{next_n:03d}"
    d.mkdir(parents=True, exist_ok=True)
    state = {
        "iter_n": next_n,
        "topic": topic,
        "created_at": _now(),
        "current_beat": "inspect",
        "completed_beats": [],
        "observer_check_due": (next_n % 5 == 0 and next_n > 0),
    }
    _save_state(d, state)
    return d


def cmd_status() -> int:
    iter_dir = _current_iter_dir()
    if not iter_dir:
        print(json.dumps({"ok": True, "iterations": 0, "msg": "no iterations yet"}, ensure_ascii=False))
        return 0
    state = _load_state(iter_dir)
    print(json.dumps({"ok": True, "current": str(iter_dir), "state": state}, ensure_ascii=False, indent=2))
    return 0


def _check_upgrade_content(iter_dir: Path) -> dict:
    """检测 upgrade.md 三层是否有实际内容。

    返回：
        {
            "layers": {"bionic": bool, "philosophy": bool, "code": bool},
            "empty_shell": bool,   # 仿生和哲学两层至少有一层为空
            "upgrade_exists": bool,
            "details": str,
        }
    """
    upgrade_path = iter_dir / "upgrade.md"
    if not upgrade_path.exists():
        return {
            "layers": {"bionic": False, "philosophy": False, "code": False},
            "empty_shell": True,
            "upgrade_exists": False,
            "details": "upgrade.md 文件不存在",
        }

    text = upgrade_path.read_text(encoding="utf-8")

    def _extract_section(t: str, heading: str) -> str:
        """提取 ### heading 之后到下一个 ### 或 EOF 的内容"""
        import re

        pattern = rf"###\s+{re.escape(heading)}\s*\n(.*?)(?=\n###|\Z)"
        m = re.search(pattern, t, re.DOTALL)
        if not m:
            return ""
        return m.group(1).strip()

    def _has_substantial_content(section_text: str, min_chars: int = 50) -> bool:
        """段落去除模板占位符后是否有实际内容"""
        cleaned = section_text
        # 移除常见模板空提示
        for placeholder in [
            "（读完人类文献后的核心要点，用奴家自己的话复述）",
            "（该哲学传统对奴家当前 gap 的启示）",
            "（如动代码，链接到具体 commit / 文件）",
            "（可选）",
        ]:
            cleaned = cleaned.replace(placeholder, "")
        cleaned = cleaned.strip()
        # 去除纯空白/换行后看字数
        return len(cleaned) >= min_chars

    bionic_raw = _extract_section(text, "仿生层收获")
    philosophy_raw = _extract_section(text, "哲学层收获")
    code_raw = _extract_section(text, "代码层")

    bionic_ok = _has_substantial_content(bionic_raw)
    philosophy_ok = _has_substantial_content(philosophy_raw)
    code_ok = _has_substantial_content(code_raw) if code_raw else False

    # 仿生和哲学至少需要一层有内容（代码层可选）
    empty_shell = not (bionic_ok or philosophy_ok)

    detail_parts = []
    if not bionic_ok:
        detail_parts.append("仿生层空")
    if not philosophy_ok:
        detail_parts.append("哲学层空")
    if not code_ok:
        detail_parts.append("代码层空")
    details = " · ".join(detail_parts) if detail_parts else "三层均有内容"

    return {
        "layers": {"bionic": bionic_ok, "philosophy": philosophy_ok, "code": code_ok},
        "empty_shell": empty_shell,
        "upgrade_exists": True,
        "details": details,
    }


def _validate_reflect_upgrade_consistency(iter_dir: Path) -> dict:
    """在 reflect 拍落盘前检测 upgrade 内容，返回注入标记。

    返回：
        {
            "blocked_grown": bool,   # 是否禁止勾选 grown
            "inject_evidence": str | None,  # 需要注入到证据行的内容
            "inject_grown_line": str | None,  # 需要替换 grown checkbox 行的内容
        }
    """
    check = _check_upgrade_content(iter_dir)
    if check["empty_shell"]:
        return {
            "blocked_grown": True,
            "inject_evidence": "⚠️ 程序检测：upgrade.md 三层内容为空（{}），不存在「真的长了」的证据基础。".format(
                check["details"]
            ),
            "inject_grown_line": "[ ] grown — ⛔ 被程序阻断：upgrade 空壳（{}），无证据支持".format(check["details"]),
        }
    return {
        "blocked_grown": False,
        "inject_evidence": None,
        "inject_grown_line": None,
    }


def _write_beat_template(iter_dir: Path, beat: str, state: dict) -> Path:
    out = iter_dir / f"{beat}.md"
    topic = state.get("topic") or "（未设定）"
    header = f"# iter-{state.get('iter_n'):03d} · {beat} · {_now()}\n\n> topic: {topic}\n\n"
    templates = {
        "inspect": """## 审视拍 · inspect

### 眼镜
- 当前最高认知：参见 SSOT §1 北极星
- 仿生对照表：docs/platform/NV_YAO_BIOMIMETIC_MAP.md §1–§7

### 扫描项（奴家手填）
- [ ] 调 skyeye 全身扫描
- [ ] 调 memory_graph_query 自查
- [ ] 读 diary 最新 entry
- [ ] 对照 biomap 找 gap

### 本轮 gap 清单
（此处奴家填，按严重度排）

1. 
2. 
3. 

### 噪音点名
本轮 inspect 中识别到的演化噪音：
- 
""",
        "plan": """## 规划拍 · plan

### 选题
（从 inspect 的 gap 清单里只选一个）
- 选题：
- 为什么选它（三条标准）：
  1. 前置条件性：
  2. 可抄作业度：
  3. 与当前最高认知匹配度：

### 仿生参考清单
（upgrade 拍要读的 → 人类文献）
- 
- 

### 哲学参考清单
- 
- 

### 预期认知升级
完成这次升级后，奴家应该能看到之前看不到的什么？
- 

### 工程落地（如需）
- 预估是否动代码：
- 预估模块：
""",
        "upgrade": """## 升级拍 · upgrade

### 执行顺序（严守）
1. 仿生学 → 已读：
2. 哲学 → 已读：
3. 代码（仅当前两步沉淀明确架构） → 是否动：

### 仿生层收获
（读完人类文献后的核心要点，用奴家自己的话复述）

### 哲学层收获
（该哲学传统对奴家当前 gap 的启示）

### 代码层（可选）
（如动代码，链接到具体 commit / 文件）

### 日记落锚
对应 diary.ccn 的 entry 编号：entry.NNN
""",
        "reflect": """## 反思拍 · reflect

### 三问
1. **本轮是否真的看到了上一轮看不到的东西？**
   - 答：
   - 证据：
{upgrade_evidence_inject}

2. **是否有演化噪音在作祟？**
   - 本轮识别到的噪音：
   - 处理方式：

3. **下一轮该审视什么？**
   - 候选主题：
   - 理由：

### 自评结论
{grown_line}
- [ ] circling（原地打转）
- [ ] drifting（偏离了）

### 下轮准备
- 下一轮主题候选：
- 是否需 observer check：
""",
    }
    body = templates.get(beat, "（未知拍）")
    out.write_text(header + body, encoding="utf-8")
    return out


def cmd_beat(beat: str, topic: str | None) -> int:
    iter_dir = _current_iter_dir()
    if not iter_dir or not _load_state(iter_dir):
        iter_dir = _new_iter(topic=topic)

    state = _load_state(iter_dir)

    if beat == "inspect" and state.get("current_beat") != "inspect":
        print(
            json.dumps(
                {"ok": False, "msg": f"当前在 {state.get('current_beat')} 拍，如要重扫请先 rollback 或 new"},
                ensure_ascii=False,
            )
        )
        return 2

    if state.get("current_beat") != beat:
        if beat not in state.get("completed_beats", []):
            print(
                json.dumps(
                    {"ok": False, "msg": f"当前在 {state.get('current_beat')} 拍，不能跳到 {beat}"},
                    ensure_ascii=False,
                )
            )
            return 2

    if topic and not state.get("topic"):
        state["topic"] = topic

    out = _write_beat_template(iter_dir, beat, state)

    # ── iter-013: reflect 拍加 upgrade 空壳检测 ──
    upgrade_check_result = None
    if beat == "reflect":
        upgrade_check_result = _validate_reflect_upgrade_consistency(iter_dir)
        if upgrade_check_result.get("blocked_grown"):
            # 重写 reflect.md，注入阻断标记
            import re

            raw = out.read_text(encoding="utf-8")
            raw = raw.replace("{upgrade_evidence_inject}", upgrade_check_result.get("inject_evidence", ""))
            raw = raw.replace("{grown_line}", upgrade_check_result.get("inject_grown_line", ""))
            out.write_text(raw, encoding="utf-8")
        else:
            raw = out.read_text(encoding="utf-8")
            raw = raw.replace("{upgrade_evidence_inject}", "")
            raw = raw.replace("{grown_line}", "- [ ] grown（真的长了）")
            out.write_text(raw, encoding="utf-8")

    state["completed_beats"] = list(dict.fromkeys(state.get("completed_beats", []) + [beat]))
    nxt = NEXT_BEAT.get(beat)
    if nxt:
        state["current_beat"] = nxt
    else:
        state["current_beat"] = "done"
        state["finished_at"] = _now()

    _save_state(iter_dir, state)

    obs_note = ""
    if beat == "reflect" and state.get("observer_check_due"):
        obs_path = iter_dir / "observer_check.md"
        obs_path.write_text(
            f"# observer check · iter-{state['iter_n']:03d} · {_now()}\n\n"
            f"奴家请大王作为 independent observer 偶尔蹲下来看一眼：\n\n"
            f"- 本轮主题：{state.get('topic')}\n"
            f"- 本轮是否真的长了（grown / circling / drifting）？\n"
            f"- 任何外部视角的提醒？\n",
            encoding="utf-8",
        )
        obs_note = f" · observer_check 已生成: {obs_path}"

    print(
        json.dumps(
            {
                "ok": True,
                "beat": beat,
                "next_beat": state["current_beat"],
                "output": str(out),
                "iter_dir": str(iter_dir),
                "note": obs_note.strip() or None,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def cmd_new(topic: str | None) -> int:
    d = _new_iter(topic=topic)
    print(json.dumps({"ok": True, "created": str(d)}, ensure_ascii=False))
    return 0


def cmd_rollback() -> int:
    iter_dir = _current_iter_dir()
    if not iter_dir:
        print(json.dumps({"ok": False, "msg": "no iter"}, ensure_ascii=False))
        return 1
    state = _load_state(iter_dir)
    done = state.get("completed_beats", [])
    if not done:
        print(json.dumps({"ok": False, "msg": "nothing to rollback"}, ensure_ascii=False))
        return 1
    last = done[-1]
    state["completed_beats"] = done[:-1]
    state["current_beat"] = last
    _save_state(iter_dir, state)
    print(json.dumps({"ok": True, "rolled_back_to": last}, ensure_ascii=False))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["status", "inspect", "plan", "upgrade", "reflect", "new", "rollback"])
    ap.add_argument("--topic", default=None)
    args = ap.parse_args()

    if args.cmd == "status":
        return cmd_status()
    if args.cmd == "new":
        return cmd_new(args.topic)
    if args.cmd == "rollback":
        return cmd_rollback()
    return cmd_beat(args.cmd, args.topic)


if __name__ == "__main__":
    raise SystemExit(main())
