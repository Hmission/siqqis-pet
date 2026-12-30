#!/usr/bin/env python
import json, os, sys, time, re, hashlib
from pathlib import Path
BASE_DIR = Path(__file__).resolve().parent.parent.parent
CD_FILE = BASE_DIR / "data/session_context/.pitfall_guard_cooldown.json"
COOLDOWN_S = 300
# 2026-09-13 三波 β 方案：接 SSOT (pitfall_matcher)。
# 旧实现 3 条硬编码 PATTERNS 与 SSOT 库解耦 · 导致在 pitfall_matcher 里新增的判型词
# (GT03-R 同仓双根陷阱 · GT04 fact/inference · GT07 声明必附实体) 在 PostToolUse 侧无调用者。
# 现在 SSOT 优先 · 旧 3 条保留作行为型补位（它们卡的是代码行为模式，不在 pitfall_matcher 里）。
# 只对“写类工具”拓内内容 · 不扰 Read/Grep/Bash 等只读工具。
sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from pitfall_matcher import match_pitfalls as _ssot_match
except Exception:
    _ssot_match = None
_WRITE_LIKE = re.compile(r"Write|Edit|SearchReplace|MultiEdit|edit_file", re.I)
PATTERNS = [
  (r"Grep|SearchCodebase", r"resolved.*EMPTY|EMPTY.*resolved",
   "[known_pitfall] resolved=EMPTY root cause is NOT missing nodes"),
  (r"Edit|Write|SearchReplace", r"except.*:.*pass|except.*pass",
   "[known_pitfall] never silently swallow exceptions"),
  (r"Edit|Write|SearchReplace", r"human_qc|HumanQC|add_to_queue",
   "[known_pitfall] HumanQCManager is dead code"),
]
def _load():
 try: return json.loads(CD_FILE.read_text(encoding="utf-8")) if CD_FILE.exists() else {}
 except: return {}
def _save(d):
 try: CD_FILE.parent.mkdir(parents=True,exist_ok=True); CD_FILE.write_text(json.dumps(d),encoding="utf-8")
 except: pass
def _check(tool, params):
 cd = _load(); now = time.time(); ps = json.dumps(params).lower() if params else ""
 # 1) 先跑 SSOT · 命中且未冷却则直接返回（写类工具限定 · 避免 Read/Grep 扰民）
 if _ssot_match is not None and ps and _WRITE_LIKE.search(tool or ""):
  try:
   for msg in (_ssot_match(ps, limit=3) or []):
    k = "ssot_" + hashlib.md5(msg.encode("utf-8", errors="replace")).hexdigest()[:10]
    if k in cd and (now - cd[k]) < COOLDOWN_S: continue
    cd[k] = now; _save(cd); return msg
  except Exception:
   pass  # SSOT 抛错不阻断 · 回退到旧 3 条
 # 2) 旧 3 条硬编码行为模式 PATTERNS 保留
 for i,(tr,pr,msg) in enumerate(PATTERNS):
  if not re.search(tr, tool, re.I): continue
  if not re.search(pr, ps, re.I): continue
  k = f"p_{i}"
  if k in cd and (now-cd[k]) < COOLDOWN_S: continue
  cd[k]=now; _save(cd); return msg
 return ""
def main():
 raw = sys.stdin.read()
 try: ev = json.loads(raw) if raw.strip() else {}
 except: ev = {}
 if not isinstance(ev,dict): sys.stdout.write(json.dumps({"permission":"allow"})); sys.exit(0)
 tn = str(ev.get("tool_name",ev.get("tool","")))
 pr = ev.get("tool_input",ev.get("params",ev.get("arguments",{})))
 if not isinstance(pr,dict): pr = {}
 msg = _check(tn, pr)
 r = {"permission":"allow"}
 if msg: r["agent_message"] = "\n[known_pitfall] "+msg
 sys.stdout.write(json.dumps(r,ensure_ascii=False))
 sys.exit(0)
if __name__=="__main__": main()
