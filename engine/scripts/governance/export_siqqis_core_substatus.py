#!/usr/bin/env python3
"""SIQQIS_SUBSTATUS.json 写侧参考实现（ADR-0377 W5 · schema siqqis_core.substatus.v1）。

契约正文见 docs/platform/SIQQIS_SUBSTATUS_EXPORT_CONTRACT.md。本脚本是母仓提供的**样板**：
  • 只写「本脚本所在 git 仓」的仓根 —— 母仓不替子仓落文件（ADR-0297 禁代修），
    分身要接入就把本文件复制进自己仓内跑；
  • repo_id 必须显式给（或在母仓时由注册表派生），绝不拿目录名猜一个身份；
  • --from-json 合并可选字段时，白名单外的键直接拒绝，不"顺手也写进去"。

用法:
  python scripts/governance/export_siqqis_core_substatus.py --repo-id onetake-mvp
  python scripts/governance/export_siqqis_core_substatus.py --repo-id x --dry-run
  python scripts/governance/export_siqqis_core_substatus.py --check
退出码: 0=成功；1=契约违反/校验不通过；2=环境不可用（无 git / 身份不明）
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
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

SCHEMA = "siqqis_core.substatus.v1"
FILENAME = "SIQQIS_SUBSTATUS.json"
REQUIRED = ("schema", "repo_id", "pulse_at")
WHITELIST = ("schema", "repo_id", "pulse_at", "git", "services", "ports", "tests", "build", "notes", "learning")
# `learning` = 连仓经验证据摘要位（B 案 · 见 ADR-0397 通道一 / 实施方案 W0.2）。
# 为什么需要它：连仓**原始转录不出仓**（隐私红线），但「return 收口把证据交回母仓」需要一个契约槽；
# 旧白名单只有 notes（<=120 字）装不下摘要，于是交回无门。本字段是附加可选项，不改动既有必填与身份防伪。
# 形状：{"patterns_mature": int, "reflections": int, "promoted": int,
#        "evidence_refs": [短引用...], "summary": "一句话"}
# 受 _cap 双重上限约束（MAX_ITEMS=20 / MAX_STR=120）——**禁塞原始对话正文**，只收摘要与指针。
MAX_ITEMS = 20
MAX_STR = 120
MAX_DEPTH = 4
METHOD_KEYS = {
    "method_id", "source_repo_id", "source_commit", "content_sha256", "summary", "evidence_refs"
}
FORBIDDEN_METHOD_KEYS = {
    "transcript", "messages", "source_code", "content", "credentials", "api_key"
}
FORBIDDEN_DATA_KEYS = FORBIDDEN_METHOD_KEYS | {
    "password", "passwd", "token", "secret", "client_secret", "access_key", "authorization",
}


def load_export_contract(root: str | Path | None = None) -> tuple[dict, str]:
    base = Path(root) if root is not None else Path(__file__).resolve().parents[2]
    path = base / "config" / "repo_registry.json"
    try:
        registry = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}, "export_contract_missing"
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}, "export_contract_unreadable"
    contract = registry.get("export_contract") if isinstance(registry, dict) else None
    if not isinstance(contract, dict) or not contract.get("whitelist") or not contract.get("required_fields"):
        return {}, "export_contract_invalid"
    return contract, ""


def _contains_secret(value: str) -> bool:
    text = value.lower()
    return (
        "-----begin" in text and "private key-----" in text
        or re.search(r"\b(?:akia|asia)[a-z0-9]{12,20}\b", text) is not None
        or re.search(r"\b(?:api[_-]?key|access[_-]?key|client[_-]?secret|secret|token|password|passwd|authorization)\b\s*[:=]\s*\S+", text) is not None
        or re.search(r"\bbearer\s+[a-z0-9._~+/=-]{8,}", text) is not None
        or re.search(r"\b(?:sk-[a-z0-9_-]{8,}|gh[pousr]_[a-z0-9]{10,}|github_pat_[a-z0-9_]{10,})", text) is not None
        or re.search(r"\b[a-z][a-z0-9+.-]*://[^/\s:@]+:[^/\s@]+@", text) is not None
    )


def _contains_sensitive_key(value: object) -> bool:
    normalized = re.sub(r"[^a-z0-9]+", "_", str(value).strip().lower()).strip("_")
    compact = normalized.replace("_", "")
    return (
        normalized in FORBIDDEN_DATA_KEYS
        or compact in {"messages", "sourcecode"}
        or any(marker in compact for marker in (
            "password", "passwd", "token", "secret", "authorization",
            "apikey", "accesskey", "clientsecret", "credential", "transcript",
        ))
    )


def validate_learning_privacy(learning: object) -> list[str]:
    if not isinstance(learning, dict):
        return []
    def inspect(value: object) -> bool:
        if isinstance(value, dict):
            return any(
                _contains_sensitive_key(key)
                or _contains_secret(str(key))
                or inspect(item)
                for key, item in value.items()
            )
        if isinstance(value, list):
            return any(inspect(item) for item in value)
        return isinstance(value, str) and _contains_secret(value)

    return ["learning: 含禁止字段或凭据内容"] if inspect(learning) else []


def validate_learning_methods(
    learning: object,
    *,
    repo_id: str,
    registered_repo_ids: set[str] | None = None,
    max_items: int = MAX_ITEMS,
    max_str_len: int = MAX_STR,
) -> tuple[list[dict], list[str]]:
    """Validate untrusted method summaries without echoing their values."""
    if learning is None:
        return [], []
    if not isinstance(learning, dict):
        return [], ["learning: 必须是对象"]
    if "methods" not in learning:
        return [], []
    methods = learning.get("methods")
    if not isinstance(methods, list):
        return [], ["learning.methods: 必须是数组"]
    accepted: list[dict] = []
    errors: list[str] = []
    required = METHOD_KEYS
    for index, method in enumerate(methods[:max_items]):
        label = f"learning.methods[{index}]"
        if not isinstance(method, dict):
            errors.append(f"{label}: 必须是对象")
            continue
        if set(method) - METHOD_KEYS:
            errors.append(f"{label}: 含未知字段")
            continue
        if set(method) & FORBIDDEN_METHOD_KEYS:
            errors.append(f"{label}: 含禁止字段")
            continue
        missing = sorted(required - set(method))
        if missing:
            errors.append(f"{label}: 缺必填字段 {','.join(missing)}")
            continue
        method_id = method.get("method_id")
        source_repo_id = method.get("source_repo_id")
        source_commit = method.get("source_commit")
        content_sha256 = method.get("content_sha256")
        summary = method.get("summary")
        refs = method.get("evidence_refs")
        if not isinstance(method_id, str) or re.fullmatch(r"[a-z0-9._-]{1,80}", method_id) is None:
            errors.append(f"{label}.method_id: 形状非法")
            continue
        if not isinstance(source_repo_id, str) or source_repo_id != repo_id:
            errors.append(f"{label}.source_repo_id: 与 export 身份不符")
            continue
        if registered_repo_ids is not None and source_repo_id not in registered_repo_ids:
            errors.append(f"{label}.source_repo_id: 来源仓未注册")
            continue
        if not isinstance(source_commit, str) or re.fullmatch(r"[0-9a-f]{7,40}", source_commit) is None:
            errors.append(f"{label}.source_commit: 形状非法")
            continue
        if not isinstance(content_sha256, str) or re.fullmatch(r"[0-9a-f]{64}", content_sha256) is None:
            errors.append(f"{label}.content_sha256: 形状非法")
            continue
        if not isinstance(summary, str) or not summary.strip() or len(summary) > max_str_len:
            errors.append(f"{label}.summary: 必须是非空短摘要")
            continue
        if not isinstance(refs, list) or not refs or len(refs) > max_items or any(
            not isinstance(ref, str) or not ref.strip() or len(ref) > max_str_len for ref in refs
        ):
            errors.append(f"{label}.evidence_refs: 必须是非空短引用数组")
            continue
        if _contains_secret(summary) or any(_contains_secret(ref) for ref in refs):
            errors.append(f"{label}: 命中凭据内容禁入规则")
            continue
        accepted.append({
            **method,
            "summary": summary.strip(),
            "evidence_refs": [ref.strip() for ref in refs],
        })
    if len(methods) > max_items:
        errors.append("learning.methods: 超过数量上限")
    return accepted, errors


def _git(root: str, *args) -> str:
    r = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=20, shell=False,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return (r.stdout or "").strip()


def own_root() -> tuple:
    """本脚本所在仓的 toplevel（不接参数：避免手一抖写到别人的仓里）。"""
    here = str(Path(__file__).resolve().parents[2])
    try:
        top = _git(here, "rev-parse", "--show-toplevel")
    except Exception as e:  # noqa: BLE001
        return "", f"git 不可用: {type(e).__name__}: {e}"
    if not top:
        return "", f"{here} 不在 git 仓里，拒绝写"
    return top.replace("\\", "/"), ""


def resolve_repo_id(root: str, cli_id: str) -> tuple:
    """身份只认「显式声明」或「母仓注册表派生」两条路，绝不拿目录名猜。"""
    if cli_id:
        return cli_id, ""
    try:
        sys.path.insert(0, root)
        from utils.repo_identity import self_repo_id  # 母仓内可用；分身仓里没有就走下面的拒

        rid = self_repo_id(root=root)
        if rid:
            return rid, ""
    except Exception:  # noqa: BLE001 — 没有 utils 就是不在母仓，属正常分支
        pass
    return "", "repo_id 未显式给出且无法从连仓注册表派生 → 拒绝生成（拿目录名猜身份 = 把 export 挂到错的仓上）"


def _clip(v, max_str_len: int = MAX_STR):
    if isinstance(v, str) and len(v) > max_str_len:
        return v[:max_str_len] + "…"
    return v


def _cap(obj, *, max_items: int = MAX_ITEMS, max_str_len: int = MAX_STR,
         max_depth: int = MAX_DEPTH, depth: int = 0):
    if depth > max_depth:
        return "<max_depth>"
    if isinstance(obj, list):
        return [_cap(x, max_items=max_items, max_str_len=max_str_len,
                     max_depth=max_depth, depth=depth + 1) for x in obj[:max_items]]
    if isinstance(obj, dict):
        return {_clip(str(k), max_str_len): _cap(v, max_items=max_items, max_str_len=max_str_len,
                                                max_depth=max_depth, depth=depth + 1)
                for k, v in list(obj.items())[:max_items]}
    return _clip(obj, max_str_len)


def build(root: str, repo_id: str, extra_file: str, note: str, *, contract: dict | None = None) -> tuple:
    if contract is None:
        contract, contract_error = load_export_contract(root)
        if contract_error:
            return {}, [contract_error]
    whitelist = [str(item) for item in contract["whitelist"]]
    max_items = max(1, int(contract.get("max_items") or MAX_ITEMS))
    max_str = max(1, int(contract.get("max_str_len") or MAX_STR))
    max_depth = max(1, int(contract.get("max_depth") or MAX_DEPTH))

    def cap(value):
        return _cap(value, max_items=max_items, max_str_len=max_str, max_depth=max_depth)

    doc = {
        "schema": str(contract.get("schema") or SCHEMA),
        "repo_id": repo_id,
        "pulse_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "git": {"branch": _git(root, "branch", "--show-current") or "detached",
                "head": _git(root, "rev-parse", "--short", "HEAD") or "unknown"},
    }
    rejects = []
    if extra_file:
        p = Path(extra_file)
        if not p.is_file():
            return {}, [f"--from-json 指向的文件不存在: {extra_file}"]
        try:
            extra = json.loads(p.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            return {}, [f"--from-json 不是合法 JSON: {type(e).__name__}"]
        if not isinstance(extra, dict):
            return {}, ["--from-json 顶层必须是对象"]
        for k, v in extra.items():
            if k in ("schema", "repo_id", "pulse_at"):
                rejects.append(f"{k}: 身份与时刻由本脚本生成，不接受外部覆盖（防伪造）")
                continue
            if k not in whitelist:
                rejects.append(f"{k}: 不在契约白名单 → 拒写（看得多深由字段说了算，不由分身随手塞）")
                continue
            if k == "learning":
                if not isinstance(v, dict):
                    rejects.append("learning: 必须是对象")
                    continue
                privacy_errors = validate_learning_privacy(v)
                if privacy_errors:
                    rejects.extend(privacy_errors)
                    continue
                methods, method_errors = validate_learning_methods(
                    v, repo_id=repo_id, max_items=max_items, max_str_len=max_str,
                )
                rejects.extend(method_errors)
                metadata = {key: value for key, value in v.items() if key != "methods"}
                doc[k] = {**cap(metadata), "methods": methods}
            else:
                doc[k] = cap(v)
    if note:
        doc["notes"] = _clip(note, max_str)
    return doc, rejects


def check(path: Path, expect_repo_id: str = "", *, contract: dict | None = None) -> list:
    """按契约校验一份已存在的 export（与母仓读侧同一套口径，别让两侧各判一次）。"""
    if contract is None:
        contract, contract_error = load_export_contract()
        if contract_error:
            return [contract_error]
    errs = []
    if not path.is_file():
        return [f"{path.name} 不存在"]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        return [f"不是合法 JSON: {type(e).__name__}: {e}"]
    if not isinstance(data, dict):
        return ["顶层必须是 JSON 对象"]
    for k in contract["required_fields"]:
        if k not in data:
            errs.append(f"缺必填字段 {k}")
    errs.extend(validate_learning_privacy(data.get("learning")))
    _, method_errors = validate_learning_methods(
        data.get("learning"), repo_id=str(data.get("repo_id") or ""),
        max_items=max(1, int(contract.get("max_items") or MAX_ITEMS)),
        max_str_len=max(1, int(contract.get("max_str_len") or MAX_STR)),
    )
    errs.extend(method_errors)
    if str(data.get("schema") or "") != str(contract.get("schema") or SCHEMA):
        errs.append(f"schema={data.get('schema')!r} ≠ {contract.get('schema')!r}")
    if expect_repo_id and str(data.get("repo_id") or "") != expect_repo_id:
        errs.append(f"repo_id={data.get('repo_id')!r} ≠ 本仓 {expect_repo_id!r}")
    for k in data:
        if str(k) not in {str(item) for item in contract["whitelist"]}:
            errs.append(f"字段 {k} 不在白名单")
    pa = str(data.get("pulse_at") or "")
    if pa:
        try:
            datetime.fromisoformat(pa.replace("Z", "+00:00"))
        except ValueError:
            errs.append(f"pulse_at 不是 ISO8601: {pa!r}")
    return errs


def main() -> int:
    ap = argparse.ArgumentParser(description="SIQQIS_SUBSTATUS.json 写侧参考实现")
    ap.add_argument("--repo-id", default="", help="本仓在连仓注册表里的 id（必填，除非在母仓内可派生）")
    ap.add_argument("--from-json", default="", help="可选字段来源（只取白名单内键）")
    ap.add_argument("--note", default="", help="一行备注（会被裁到 %d 字）" % MAX_STR)
    ap.add_argument("--dry-run", action="store_true", help="只打印不写盘")
    ap.add_argument("--check", action="store_true", help="校验仓根已有的 SIQQIS_SUBSTATUS.json")
    ap.add_argument("--out", default="", help="测试用：只允许写到系统临时目录下（写真实仓根以外的一律拒）")
    args = ap.parse_args()

    root, err = own_root()
    if err:
        print("FATAL", err)
        return 2
    rid, err = resolve_repo_id(root, args.repo_id)
    if err:
        print("FATAL", err)
        return 2

    target = Path(args.out) if args.out else (Path(root) / FILENAME)
    # “只写自己仓根”是本脚本对外承诺的边界，光写在 docstring 里拦不住手抖：
    # 除仓根本身外，只接受系统临时目录（供测试验证契约），其余一律拒写。
    tmp_root = Path(tempfile.gettempdir()).resolve()
    resolved = target.resolve()
    if not (str(resolved).startswith(str(Path(root).resolve())) or str(resolved).startswith(str(tmp_root))):
        print(f"FATAL 拒写 {resolved}：既不在本仓仓根也不在临时目录 → 本脚本无权写别的仓（ADR-0297 禁代修）")
        return 2
    print(f"[substatus] repo={root} id={rid} target={target.name}")

    if args.check:
        errs = check(target, expect_repo_id=rid)
        for e in errs:
            print("  FAIL", e)
        print("  =>", "契约符合" if not errs else f"{len(errs)} 项不符")
        return 1 if errs else 0

    doc, rejects = build(root, rid, args.from_json, args.note)
    for r in rejects:
        print("  拒绝字段:", r)
    if not doc:
        return 1
    payload = json.dumps(doc, ensure_ascii=True, indent=2, sort_keys=True) + "\n"
    if len(payload.encode("utf-8")) > 262144:
        print("FATAL 生成的 export 超过 256KB，拒绝写（母仓会直接 export_too_large）")
        return 1
    if args.dry_run:
        print(payload)
        print("  [dry-run] 未写盘")
        return 0
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(payload, encoding="utf-8")
    # 写完自查一遍：自报的门禁比指望读方发现问题干净得多
    bad = check(tmp, expect_repo_id=rid)
    if bad:
        tmp.unlink(missing_ok=True)
        for b in bad:
            print("  FAIL", b)
        print("  => 自检不通过，未落盘")
        return 1
    os.replace(tmp, target)
    print(f"  已写 {target}（{len(payload.encode('utf-8'))} bytes，自检通过）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
