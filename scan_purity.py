"""siqqis brand-neutrality purity gate.

Default scope is user-facing surfaces (UI, README, adapters, plugin manifest,
root launchers, docs, scripts, tests). Internal engine source/config under
engine/ and the optional social/ module are audited with --include-engine.

Forbidden tokens: the three brand tokens defined in
docs/BRAND_NEUTRALITY_CONTRACT.md (case-insensitive; matched in content and in
file/directory names). Token spellings are assembled from fragments so this
scanner never flags itself.

Legal exception: any entry in ALLOWLIST must carry a license-necessity reason.
Current state: LICENSE / NOTICE are clean; ALLOWLIST is empty.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

PLUGIN_DIR = Path(__file__).resolve().parent
_DW = "dawang" + "shan"
_AI = "ai" + "os"
_CJK = "\u5927\u738b\u5c71"
FORBIDDEN_TOKENS = (_DW, _AI, _CJK)
# 明文凭据 URL（scheme://user:password@host）——发布面严禁携带真实口令。
# 片段拼接：扫描器自身源码不得命中自己的正则。
_CRED_SCHEMES = "|".join(("postgres" + "(?:ql)?", "my" + "sql", "red" + "is", "mongo" + "db", "am" + "qp"))
CREDENTIAL_URI_RE = re.compile(
    rf"(?:{_CRED_SCHEMES})://[^\s\"'<>:@/]*:[^\s\"'<>@/]{{8,}}@[^\s\"'<>]+",
    re.IGNORECASE,
)

FORBIDDEN_RE = re.compile("|".join(re.escape(t) for t in FORBIDDEN_TOKENS), re.IGNORECASE)
SKIP_SUFFIX = {
    ".gz", ".pyc", ".png", ".ico", ".jpg", ".jpeg", ".webp", ".gif",
    ".woff", ".woff2", ".ttf", ".otf", ".zip", ".exe", ".bundle",
    ".moc3", ".psd", ".db", ".sqlite", ".sqlite3", ".pdf", ".mp3",
    ".mp4", ".wav", ".ogg", ".jar", ".so", ".dll",
}
SECRET_MARKERS = [".env", ".keystore", "google-services.json", "id_rsa", ".pem"]
ALWAYS_SKIP_DIRS = {
    ".git", "node_modules", "__pycache__", ".pytest_cache", ".venv", "venv",
    "logs", "_hot_data", "dist", "data", "tmp", "htmlcov", ".mypy_cache",
    ".ruff_cache",
}
USER_FACING_SKIP_DIRS = {"engine", "social"}
# repo-relative posix path -> legal necessity reason. Keep empty unless required.
ALLOWLIST: dict[str, str] = {}


def _is_secret_name(name: str) -> bool:
    name = name.lower()
    is_example = name.endswith(".example")
    # `.env` 只按「点开头」的密钥文件判定：launcher.env 等配置接线文件不是密钥文件。
    if (name == ".env" or (name.startswith(".env.") and not is_example)):
        return True
    for marker in SECRET_MARKERS:
        if marker == ".env":
            continue
        if marker not in name:
            continue
        if is_example and marker == "google-services.json":
            continue
        return True
    return False


def _tracked_paths(root: Path) -> list[Path] | None:
    """Tracked files via `git ls-files` when root is a git worktree; None otherwise."""
    try:
        res = subprocess.run(
            ["git", "ls-files", "-z"], cwd=str(root), capture_output=True, timeout=60,
        )
        if res.returncode != 0:
            return None
        return [root / p.decode("utf-8") for p in res.stdout.split(b"\0") if p]
    except Exception:
        return None


def _iter_files(root: Path, include_engine: bool):
    tracked = _tracked_paths(root)
    if tracked is not None:
        paths = [p for p in tracked if p.is_file()]
    else:
        paths = [p for p in sorted(root.rglob("*")) if p.is_file()]
    for path in sorted(paths):
        rel_parts = path.relative_to(root).parts
        if any(part in ALWAYS_SKIP_DIRS for part in rel_parts[:-1]):
            continue
        if not include_engine and any(part in USER_FACING_SKIP_DIRS for part in rel_parts[:-1]):
            continue
        yield path, Path(*rel_parts)


def _tokens_in(text: str) -> dict[str, int]:
    low = text.lower()
    return {tok: low.count(tok.lower()) for tok in FORBIDDEN_TOKENS if low.count(tok.lower())}


def scan(include_engine: bool = False, root: Path | None = None) -> list[dict]:
    root = Path(root) if root is not None else PLUGIN_DIR
    hits: list[dict] = []
    for path, rel in _iter_files(root, include_engine):
        rel_posix = rel.as_posix()
        name_low = path.name.lower()
        if _is_secret_name(name_low):
            hits.append({"path": rel_posix, "kind": "secret-file", "token": "secret-file", "count": 1})
        for tok, cnt in _tokens_in(rel_posix).items():
            hits.append({"path": rel_posix, "kind": "path-name", "token": _token_label(tok), "count": cnt})
        if path.suffix.lower() in SKIP_SUFFIX:
            continue
        if rel_posix in ALLOWLIST:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for tok, cnt in _tokens_in(text).items():
            hits.append({"path": rel_posix, "kind": "content", "token": _token_label(tok), "count": cnt})
        if CREDENTIAL_URI_RE.search(text):
            hits.append({"path": rel_posix, "kind": "credential-uri", "token": "credential-uri", "count": 1})
    return hits


def _token_label(tok: str) -> str:
    return f"token#{FORBIDDEN_TOKENS.index(tok) + 1}"


def _token_of_label(label: str) -> str:
    return FORBIDDEN_TOKENS[int(label.split("#")[1]) - 1]


def burn_down(include_engine: bool = False, root: Path | None = None) -> dict:
    root = Path(root) if root is not None else PLUGIN_DIR
    hits = scan(include_engine=include_engine, root=root)
    by_token = {_token_label(tok): 0 for tok in FORBIDDEN_TOKENS}
    by_kind: dict[str, int] = {}
    files: dict[str, dict[str, int]] = {}
    for h in hits:
        if h["kind"] == "secret-file":
            continue
        by_token[h["token"]] = by_token.get(h["token"], 0) + h["count"]
        by_kind[h["kind"]] = by_kind.get(h["kind"], 0) + 1
        entry = files.setdefault(h["path"], {})
        entry[h["token"]] = entry.get(h["token"], 0) + h["count"]
    return {
        "scope": "user-facing + engine" if include_engine else "user-facing",
        "notes": "token#1=forbidden-1, token#2=forbidden-2, token#3=forbidden-3 (see BRAND_NEUTRALITY_CONTRACT.md)",
        "totals": by_token,
        "kind_hits": by_kind,
        "files": len(files),
        "file_breakdown": dict(sorted(files.items(), key=lambda kv: -sum(kv[1].values()))),
        "hits": hits,
    }


def self_test() -> int:
    """Positive/negative control: forbidden token must fail, clean text must pass."""
    with tempfile.TemporaryDirectory(prefix="siqqis-purity-selftest-") as tmp:
        root = Path(tmp)
        (root / "clean.md").write_text("硅炁 siqqis 核心 healthz /api/siqqis/outbox\n", encoding="utf-8")
        assert scan(root=root) == [], "clean fixture must produce zero hits"
        for idx, token in enumerate(FORBIDDEN_TOKENS):
            fixture = root / f"bad_{idx}.md"
            fixture.write_text(f"this line leaks {token} token\n", encoding="utf-8")
            hits = scan(root=root)
            assert any(
                h["path"] == fixture.name and h["kind"] == "content" and _token_of_label(h["token"]) == token
                for h in hits
            ), f"forbidden token #{idx + 1} was not detected"
            fixture.unlink()
        named = root / f"{(FORBIDDEN_TOKENS[0]).upper()}_notes.md"
        named.write_text("clean body\n", encoding="utf-8")
        hits = scan(root=root)
        assert any(h["path"] == named.name and h["kind"] == "path-name" for h in hits), "forbidden path name not detected"
        named.unlink()
        (root / "chaos.md").write_text("chaos theory is not a brand token\n", encoding="utf-8")
        assert scan(root=root) == [], "word 'chaos' must not false-positive"
        cred = root / "cred.py"
        cred.write_text(
            "DSN = 'postgresql://u:" + "superSecretPassw0rd" + "@127.0.0.1:5432/db'\n",
            encoding="utf-8",
        )
        hits = scan(root=root)
        assert any(h["path"] == cred.name and h["kind"] == "credential-uri" for h in hits), "credential URI not detected"
        cred.write_text(
            "DSN = 'postgresql://<user>:<url_encoded_password>@127.0.0.1:5432/<db>'\n",
            encoding="utf-8",
        )
        assert scan(root=root) == [], "placeholder DSN must not false-positive"
        cred.unlink()
    print("purity self-test ok: positive/negative control passed")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="siqqis brand-neutrality purity gate")
    parser.add_argument(
        "--include-engine",
        action="store_true",
        help="also scan engine/ internal source and social/ module (release artifact audit)",
    )
    parser.add_argument("--root", default=None, help="scan root (default: this repo root)")
    parser.add_argument("--self-test", action="store_true", help="run positive/negative control fixtures")
    parser.add_argument("--burn-down", action="store_true", help="print per-file burn-down breakdown json")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args(argv)

    if args.self_test:
        return self_test()

    root = Path(args.root) if args.root else PLUGIN_DIR
    if args.burn_down:
        print(json.dumps(burn_down(include_engine=args.include_engine, root=root), ensure_ascii=False, indent=2))
        return 0

    hits = scan(include_engine=args.include_engine, root=root)
    if args.json:
        print(json.dumps({"hits": hits, "count": len(hits)}, ensure_ascii=False, indent=2))
    if hits:
        for h in hits:
            print(f"PURITY FAIL: {h['path']} :: {h['kind']}:{h['token']} x{h['count']}")
        return 1
    scope = "user-facing + engine" if args.include_engine else "user-facing"
    print(f"purity ok: {scope} zero forbidden brand token / secret residue")
    return 0


if __name__ == "__main__":
    sys.exit(main())
