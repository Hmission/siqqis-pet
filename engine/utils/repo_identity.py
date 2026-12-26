"""仓身份单点派生（ADR-0377 W3）。

为什么是"派生"而不是"写入"：chain_logs 条目本来就带 git_worktree_root，再存一份
repo_id 等于把「路径 → 仓」这张映射表抄成第二份真源——两处一旦漂移，就会出现
「同一个仓在两条链上叫两个名字」这类最难查的病。所以本模块只做一件事：
读唯一真源 config/repo_registry.json，把任意路径归一成 repo_id。

不兜底：注册表缺失/非 v2/路径不在表里 → 返回 None。宁可让消费方显示"未知仓"，
也不给一个看着合理的默认仓身份（同 ADR-0376：缺数据不许用常量顶替）。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REGISTRY_PATH = ROOT / "config" / "repo_registry.json"
REGISTRY_SCHEMA = "siqqis_core.repo_registry.v3"

_warned: set[str] = set()


def _warn_once(key: str, msg: str) -> None:
    if key in _warned:
        return
    _warned.add(key)
    try:
        import logging

        logging.getLogger(__name__).warning("repo_identity: %s", msg)
    except Exception:
        pass


def norm_path(p) -> str:
    r"""归一路径用于比对：统一分隔符、去尾分隔符、整串大小写归一。

    两条实测依据：
      • data/chain_logs 里同一个母仓同时存在 `<母仓>`(197 行) 与 `<母仓>`(84 行)；
      • Windows 路径大小写不敏感，只归一盘符会白把 `F:/SiqqisCore` 认成未知仓（初版坑）。

    （本 docstring 必须是 raw：里面写了反斜杠路径，普通字符串会响 SyntaxWarning
    “invalid escape sequence '\A'”—— W3 落地时就踩中，本波才照出来。）
    """
    s = str(p or "").strip().strip('"').strip("'")
    if not s:
        return ""
    s = s.replace("\\", "/").rstrip("/")
    return s.casefold()


def load_registry_with_status() -> tuple:
    """读注册表并交代「为什么读不到」：返回 (data, error)。

    与 load_registry() 分工：只要身份的调用方用后者；需要向大王解释「这一格为什么不亮」
    的视图层用前者。若只回一个空表，「表缺失」「表损坏」「schema 不对」三种病在界面上就
    长成一个样 —— 正是本轮要根治的那类同形。（ADR-0377 W4）
    """
    try:
        raw = REGISTRY_PATH.read_bytes()
    except OSError as e:
        return {}, f"注册表不可读: {type(e).__name__} ({REGISTRY_PATH.name})"
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        return {}, f"注册表解析失败: {type(e).__name__}"
    if str(data.get("schema") or "") != REGISTRY_SCHEMA:
        return {}, f"注册表 schema={data.get('schema')!r} 非 {REGISTRY_SCHEMA} → 拒用"
    if not [r for r in data.get("repos") or [] if isinstance(r, dict) and r.get("id")]:
        return {}, "注册表可读但 repos[] 为空 → 没有仓清单，矩阵不假装健康"
    return data, ""


def load_registry() -> dict:
    """读连仓唯一真源。任何异常都只报不猜，返回空表。"""
    data, err = load_registry_with_status()
    if err:
        _warn_once("registry", f"{err} → repo_id 将为 None")
    return data


def repo_id_for_path(p, registry: dict | None = None) -> str | None:
    """路径 → repo_id；不在表里返回 None（不发明身份）。"""
    target = norm_path(p)
    if not target:
        return None
    reg = registry if registry is not None else load_registry()
    for r in reg.get("repos") or []:
        if norm_path(r.get("path")) == target:
            return str(r.get("id") or "") or None
    return None


def self_repo_id(root=None, registry: dict | None = None) -> str | None:
    """本进程所在仓的身份：用 git toplevel 反查注册表（不硬编 siqqis_core-mother）。"""
    base = str(root or ROOT)
    try:
        out = subprocess.run(
            ["git", "-C", base, "rev-parse", "--show-toplevel"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=15, shell=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        top = (out.stdout or "").strip()
    except Exception as e:
        _warn_once("git", f"git toplevel 探测失败（{type(e).__name__}）→ repo_id 将为 None")
        return None
    if not top:
        return None
    rid = repo_id_for_path(top, registry=registry)
    if rid is None:
        _warn_once("unregistered", f"当前仓 {top!r} 不在注册表里 → 具身面将不带 repo_id")
    return rid


def registry_paths(registry: dict | None = None) -> dict:
    """repo_id → path（面板/巡检按仓取路径用，避免各处再读一遍注册表）。"""
    reg = registry if registry is not None else load_registry()
    out = {}
    for r in reg.get("repos") or []:
        rid = str(r.get("id") or "").strip()
        if rid:
            out[rid] = r.get("path")
    return out


def is_limb(rid: str, registry: dict | None = None) -> bool:
    """该仓是否为肢体（role=limb）；身份未知一律返回 False，不给默认归属。"""
    if not rid:
        return False
    reg = registry if registry is not None else load_registry()
    for r in reg.get("repos") or []:
        if str(r.get("id") or "") == rid:
            return str(r.get("role") or "") == "limb"
    return False


# ──────────────────────────────────────────────────────────────────────────────
# 宿主项目目录名 → 仓身份（W1.5）
#
# Qoder 宿主按项目目录名给会话分桶：CLI 面形如 `f--SIQQIS_CORE`，IDE 面形如 `SIQQIS_CORE-7969a8a7`。
# 名字里含仓名但不等于 repo_id。旧写法用子串 `"siqqis_core" in name.lower()` 判归属，实测把
# `SIQQIS_Manju-4643866d` / `SIQQIS_source-bc8860ce` / `f--SIQQIS_CORE-Manju` 全认成母仓 →
# 他仓会话被当本仓经验蒸馏（同族病灶：thought_sentinel 的 startswith 前缀匹配）。
# 改为**精确 token 匹配**：token 由注册表派生（id / 路径末段 / 路径 slug），
# 只有不规则宿主名才需显式别名，且别名集中此处，禁各脚本各抄一份。
# ──────────────────────────────────────────────────────────────────────────────

_HOST_NAME_ALIASES = {
    "siqqis_core_source": "siqqis_core-mother",  # 宿主侧不规则名，无法从 registry 路径派生
    "leiniao": "leiniao-x3p",      # 宿主用短名，仓目录是 LeiniaoX3p
}


def _norm_host_project(name) -> str:
    s = str(name or "").strip().lower()
    # IDE 面 hash 后缀长度不固定（实测 7 位 `LLM_Local-677c41b` 与 8 位 `SIQQIS_CORE-7969a8a7` 并存），
    # 只认 8 位会把 7 位的判成 unmapped。UUID 形态的工作区名不是仓，剥不掉属正常 unresolved。
    return re.sub(r"-[0-9a-f]{6,32}$", "", s)


def host_project_tokens(registry: dict | None = None) -> dict:
    """token → repo_id。同一 token 先到先得（一 token 两主属注册表病灶，由校验面报）。"""
    reg = registry if registry is not None else load_registry()
    out: dict = {}
    for r in reg.get("repos") or []:
        rid = str(r.get("id") or "").strip()
        p = str(r.get("path") or "").strip().replace("\\", "/").rstrip("/")
        if not rid or not p:
            continue
        slug = p.lower().replace(":/", "--").replace("/", "-")
        # CLI 面宿主名把路径里的下划线也转成连字符（实测 F:/SIQQIS_Manju → f--SIQQIS_CORE-Manju），
        # 故两种形态都要登记，否则他仓会被判 unmapped 而漏过归属过滤。
        for tok in (rid.lower(), p.split("/")[-1].lower(), slug, slug.replace("_", "-")):
            if tok:
                out.setdefault(tok, rid)
    for tok, rid in _HOST_NAME_ALIASES.items():
        out.setdefault(tok, rid)
    return out


def repo_id_for_host_project(name, registry: dict | None = None) -> str | None:
    """宿主项目目录名 → repo_id；认不出返回 None（不发明身份、不用子串近似）。"""
    tok = _norm_host_project(name)
    if not tok:
        return None
    return host_project_tokens(registry).get(tok)


# ──────────────────────────────────────────────────────────────────────────────
# 业务域归属（ADR-0380 W2）
#
# 要解决的问题很具体：母仓巡逻找不到一个脚本时，`if not path.exists(): return`
# 把「这功能从没做过」与「这功能搬到肢体仓了」压成同一个形状，机器无从分辨，
# 于是 15 天里 6 条巡逻每轮静默空转一次、连日志都不留（实测，见审计报告 §10A.5）。
#
# 归属长在 repos[].owns_domains 上而不是另起一张表：§10 不做清单已写明
# 「域归属该长在已有注册表上」，再建一份清单就是第 N 个真源。
# paths 是**仓内相对路径**（不含仓根），因为一个业务域的路径形状在各仓一致，
# 带上仓根就变成了「母仓要去哪找」——那是第二个问题，不该混进归属判定。
# ──────────────────────────────────────────────────────────────────────────────


def _segs(p) -> list[str]:
    s = norm_path(p)
    return [x for x in s.split("/") if x]


def domain_claims(registry: dict | None = None) -> list:
    """展开成 [(repo_id, domain_id, 段元组)]，按前缀长度降序 —— 最长前缀优先。"""
    reg = registry if registry is not None else load_registry()
    out = []
    for r in reg.get("repos") or []:
        rid = str(r.get("id") or "").strip()
        for d in r.get("owns_domains") or []:
            if not isinstance(d, dict):
                continue
            did = str(d.get("id") or "").strip()
            for p in d.get("paths") or []:
                seg = _segs(p)
                if rid and did and seg:
                    out.append((rid, did, tuple(seg)))
    out.sort(key=lambda x: (-len(x[2]), x[2]))
    return out


def _rel_to_mother(p, registry: dict | None = None) -> list[str]:
    """把任意输入路径折成「仓内相对段」：带仓根的剥掉仓根，带盘符的按仓根比对。

    不这么做就会犯本审计最常见的那种错：拿 `<母仓>/scripts/creative/x.py`
    去和 `scripts/creative` 比前缀，永远不相等，于是「已分域」被误判成「没做过」。
    """
    reg = registry if registry is not None else load_registry()
    seg = _segs(p)
    roots = [_segs(r.get("path")) for r in reg.get("repos") or [] if r.get("path")]
    for rs in roots:
        if len(seg) > len(rs) and seg[: len(rs)] == rs:
            return seg[len(rs):]
    if seg and seg[0] == ROOT.name.casefold():
        return seg[1:]
    return seg


def domain_for_path(p, registry: dict | None = None):
    """路径 → (repo_id, domain_id)；没有任何域声明过它则返回 None（不猜归属）。

    匹配按**段边界**而非字符串前缀：`scripts/creative` 命中 `scripts/creative/x.py`，
    但不得命中 `scripts/creative_studio` —— 拿 `str.startswith` 判就是这个坑。
    """
    seg = _rel_to_mother(p, registry=registry)
    if not seg:
        return None
    for rid, did, prefix in domain_claims(registry):
        n = len(prefix)
        if len(seg) >= n and seg[:n] == list(prefix):
            return rid, did
    return None


def foreign_domain_reason(p, self_repo_id_: str | None = None, registry: dict | None = None) -> str:
    """给巡逻用的一行判据串。

    返回 ""  = 不在任何外部域里（母仓自己域 → 文件不在就是事故，调用方必须出声）；
    否则     = "not_owned:<repo>:<domain>"，调用方据此记 skip 而不是静默 return。
    """
    reg = registry if registry is not None else load_registry()
    own = self_repo_id_ if self_repo_id_ is not None else self_repo_id(registry=reg)
    hit = domain_for_path(p, registry=reg)
    if not hit:
        return ""
    rid, did = hit
    if rid == own:
        return ""
    return f"not_owned:{rid}:{did}"


def validate_domain_claims(registry: dict) -> list:
    """纯函数：域声明自身的病灶清单。抽出来是为了能被单测真测（含负对照）。

    查四件事：① 一个路径两主；② 母仓 explicitly_not_owned 悬空（指了个没人声明的域）；
    ③ paths 里混进绝对路径或 `..`（那会让前缀匹配跨仓逃逸）；④ 域 id 在同一仓内重复。
    """
    problems: list[str] = []
    owners: dict[str, list] = {}
    for r in registry.get("repos") or []:
        rid = str(r.get("id") or "?").strip()
        seen_ids: set = set()
        for d in r.get("owns_domains") or []:
            if not isinstance(d, dict):
                problems.append(f"{rid}: owns_domains 条目不是对象")
                continue
            did = str(d.get("id") or "").strip()
            if not did:
                problems.append(f"{rid}: 有一条 owns_domains 缺 id")
                continue
            if did in seen_ids:
                problems.append(f"{rid}: 域 id 重复 {did}")
            seen_ids.add(did)
            paths = d.get("paths") or []
            if not paths:
                problems.append(f"{rid}/{did}: 域没有任何 paths，等于没声明")
            for p in paths:
                s = str(p or "").strip().replace("\\", "/")
                if not s:
                    problems.append(f"{rid}/{did}: paths 含空串")
                    continue
                if re.match(r"^[A-Za-z]:/|^/", s):
                    problems.append(f"{rid}/{did}: paths 用了绝对路径 {s!r} → 域路径必须是仓内相对")
                    continue
                if ".." in _segs(s):
                    problems.append(f"{rid}/{did}: paths 含 .. 越界 {s!r}")
                    continue
                owners.setdefault(norm_path(s), []).append(f"{rid}:{did}")
    for p, who in owners.items():
        if len(who) > 1:
            problems.append(f"一个路径两主: {p} <- {who}")
    defined = {str(d.get("id") or "") for r in registry.get("repos") or [] for d in (r.get("owns_domains") or [])}
    for r in registry.get("repos") or []:
        rid = str(r.get("id") or "?").strip()
        for did in r.get("explicitly_not_owned") or []:
            if str(did) not in defined:
                problems.append(f"{rid}: explicitly_not_owned 指向无人声明的域 {did!r}（悬空声明）")
    return problems


def claim_residence_conflicts(registry: dict, tracked_files) -> list:
    """肢体声明的域路径不得覆盖母仓已入库（tracked）文件——域声明会随母仓生长而失效。

    实测病例：`creative_editing` 于 2026-09-09 登记时母仓确无 `tests/platform`；母仓在
    2026-10-10 建了该目录（6631f44 / e732050，现 18 个 tracked 文件），旧声明就把**母仓自己的
    测试目录**判成"别人的域"——`foreign_domain_reason` 返回 `not_owned:*` 后调用方记 skip，
    等于给母仓装了消音器。归属可变，但必须每次实测重验，不能靠一次性登记长期有效。

    `tracked_files` 由调用方喂（保持本函数纯函数、可被单测用合成集真测）。
    """
    mother_id = str(((registry.get("authority") or {}).get("mother_repo_id")) or "")
    files = [s for s in (_segs(f) for f in (tracked_files or [])) if s]
    problems: list = []
    for r in registry.get("repos") or []:
        rid = str(r.get("id") or "?").strip()
        if not rid or rid == mother_id or str(r.get("role") or "") == "mother":
            continue
        for d in r.get("owns_domains") or []:
            if not isinstance(d, dict):
                continue
            did = str(d.get("id") or "")
            for p in d.get("paths") or []:
                pref = _segs(p)
                if not pref or ".." in pref:
                    continue
                n = sum(1 for s in files if len(s) >= len(pref) and s[: len(pref)] == pref)
                if n:
                    problems.append(
                        f"{rid}/{did}: paths={p} 覆盖母仓已入库文件 {n} 个 → 母仓自有域，肢体不得 claim"
                    )
    return problems


if __name__ == "__main__":  # 自检 CLI：人肉核对「这个路径算出来是谁」
    import argparse

    ap = argparse.ArgumentParser(description="仓身份派生自检")
    ap.add_argument("paths", nargs="*", help="待判定的路径（留空则打印全表）")
    a = ap.parse_args()
    reg = load_registry()
    if not a.paths:
        for rid, pth in sorted(registry_paths(reg).items()):
            print("%-18s %-32s role=%s" % (rid, pth, next(
                (r.get("role") for r in reg.get("repos") or [] if r.get("id") == rid), "?")))
        print("self_repo_id =", self_repo_id(registry=reg))
    for one in a.paths:
        print("%-46s -> %s" % (one, repo_id_for_path(one, registry=reg)))
    print("os.getcwd() =", os.getcwd())
