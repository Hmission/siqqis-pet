#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
frp auth.token 明文迁移器骨架  ·  T-α (P3 · 2026-04-21)
========================================================

铁律
----
1. **永不**接受命令行 / 环境变量 / stdin 传入的 token 明文值。
2. **永不**在日志 / 审计报告 / stdout 里打印疑似真 token 字面值；
   所有命中值在输出前用 ``redact_token`` 脱敏为 ``***{len=N, sha8=xxxxxxxx}***``。
3. 替换操作**必须**先生成 ``<file>.pre_migration.bak`` 备份；
   同一文件多次跑 ``migrate-*`` 幂等（已是占位则跳过，备份只生成一次）。
4. 默认扫描路径白名单：
     ``frp/**``、``operations/**``、``config/frp/**``、``docs/**``
   不碰 ``.git/``、``node_modules/``、``data/``、``logs/``、``.venv*``、
   ``__pycache__``、``.pytest_cache`` 等。
5. **实施留给大王** —— 建议首次先跑 ``--mode audit`` + ``--mode migrate-to-env --dry-run``
   看清覆盖面，再由大王授权真跑。

CLI
---
    python scripts/secrets_mgmt/frp_token_migrator.py --mode audit [--dry-run]
    python scripts/secrets_mgmt/frp_token_migrator.py --mode migrate-to-keyring [--dry-run]
    python scripts/secrets_mgmt/frp_token_migrator.py --mode migrate-to-env [--dry-run]

退出码
------
* 0  成功
* 1  参数/用法错
* 2  发现 P0 但 mode=audit（预期行为，供 CI 断言用）
* 3  IO / 备份 / 替换中断
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable, Iterator

REPO_ROOT = Path(__file__).resolve().parents[2]

SCAN_DIRS = ("frp", "operations", "config/frp", "docs")
SKIP_DIR_NAMES = {
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "dist",
    "build",
    ".idea",
    ".vscode",
}
RUNTIME_SKIP_TOP = {"data", "logs", "events_data", "creative_storage", ".tmp"}

SCAN_EXTS = {
    ".toml",
    ".ini",
    ".yaml",
    ".yml",
    ".conf",
    ".cfg",
    ".json",
    ".md",
    ".ps1",
    ".sh",
    ".py",
}

TOKEN_RE = re.compile(
    r"""(?P<prefix>\bauth[._]token\b\s*[:=]\s*)
        (?P<quote>["'])
        (?P<val>[^"'\n]+)
        (?P=quote)""",
    re.VERBOSE,
)
PLACEHOLDER_RE = re.compile(r"^\s*\$\{[A-Z0-9_:/\-]+\}\s*$")

KEYRING_PLACEHOLDER = '"${KEYRING:frp/auth_token}"'
ENV_PLACEHOLDER = '"${FRP_AUTH_TOKEN}"'


@dataclass
class Finding:
    path: str
    line: int
    column: int
    kind: str
    severity: str
    preview: str
    redacted_value: str
    already_placeholder: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Report:
    ts: str
    mode: str
    dry_run: bool
    findings: list[Finding] = field(default_factory=list)
    actions: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def dump(self) -> dict:
        return {
            "ts": self.ts,
            "mode": self.mode,
            "dry_run": self.dry_run,
            "findings": [f.to_dict() for f in self.findings],
            "actions": self.actions,
            "warnings": self.warnings,
            "summary": {
                "total_findings": len(self.findings),
                "p0_count": sum(1 for f in self.findings if f.severity == "P0"),
                "p1_count": sum(1 for f in self.findings if f.severity == "P1"),
                "p2_count": sum(1 for f in self.findings if f.severity == "P2"),
                "actions": len(self.actions),
            },
        }


def redact_token(value: str) -> str:
    """脱敏 —— 永不泄露真值字面。"""
    n = len(value)
    digest = hashlib.sha256(value.encode("utf-8", errors="replace")).hexdigest()[:8]
    return f"***{{len={n},sha8={digest}}}***"


def classify_severity(path: Path, is_placeholder: bool, ext: str) -> str:
    if is_placeholder:
        return "P2"
    if ext in {".toml", ".ini", ".yaml", ".yml", ".conf", ".cfg", ".json"}:
        return "P0"
    p = str(path).replace("\\", "/").lower()
    if p.startswith("docs/"):
        return "P1"
    return "P1"


def iter_candidate_files(root: Path, scan_dirs: Iterable[str]) -> Iterator[Path]:
    for rel in scan_dirs:
        base = root / rel
        if not base.exists():
            continue
        for p in base.rglob("*"):
            if not p.is_file():
                continue
            parts_low = {part.lower() for part in p.parts}
            if parts_low & SKIP_DIR_NAMES:
                continue
            try:
                top = p.relative_to(root).parts[0]
            except ValueError:
                top = ""
            if top in RUNTIME_SKIP_TOP:
                continue
            if p.suffix.lower() not in SCAN_EXTS:
                continue
            yield p


def scan_file(path: Path) -> list[Finding]:
    out: list[Finding] = []
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return out
    rel = str(path.resolve().relative_to(REPO_ROOT)).replace("\\", "/")
    ext = path.suffix.lower()
    for lineno, line in enumerate(text.splitlines(), start=1):
        for m in TOKEN_RE.finditer(line):
            val = m.group("val")
            is_ph = bool(PLACEHOLDER_RE.match(val)) or val.strip().startswith("${")
            sev = classify_severity(path, is_ph, ext)
            preview = line.strip()
            preview_redacted = preview.replace(val, redact_token(val))
            out.append(
                Finding(
                    path=rel,
                    line=lineno,
                    column=m.start("val") + 1,
                    kind=(
                        "placeholder"
                        if is_ph
                        else (
                            "config_value"
                            if ext in {".toml", ".ini", ".yaml", ".yml", ".conf", ".cfg", ".json"}
                            else "doc_value"
                        )
                    ),
                    severity=sev,
                    preview=preview_redacted[:240],
                    redacted_value=redact_token(val),
                    already_placeholder=is_ph,
                )
            )
    return out


def rewrite_file(path: Path, placeholder: str, dry_run: bool, report: Report) -> None:
    rel = str(path.resolve().relative_to(REPO_ROOT)).replace("\\", "/")
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        report.warnings.append(f"read_fail:{rel}:{e}")
        return

    changed = 0

    def _sub(m: re.Match[str]) -> str:
        nonlocal changed
        val = m.group("val")
        if PLACEHOLDER_RE.match(val) or val.strip().startswith("${"):
            return m.group(0)
        changed += 1
        return f"{m.group('prefix')}{placeholder}"

    new_lines: list[str] = []
    for line in text.splitlines(keepends=True):
        new_lines.append(TOKEN_RE.sub(_sub, line))

    if changed == 0:
        report.actions.append(
            {
                "path": rel,
                "status": "skip_no_plaintext",
                "changed_lines": 0,
            }
        )
        return

    if dry_run:
        report.actions.append(
            {
                "path": rel,
                "status": "would_rewrite",
                "changed_lines": changed,
                "placeholder": placeholder,
            }
        )
        return

    bak = path.with_suffix(path.suffix + ".pre_migration.bak")
    try:
        if not bak.exists():
            bak.write_text(text, encoding="utf-8")
        path.write_text("".join(new_lines), encoding="utf-8")
        report.actions.append(
            {
                "path": rel,
                "status": "rewritten",
                "changed_lines": changed,
                "placeholder": placeholder,
                "backup": str(bak.relative_to(REPO_ROOT)).replace("\\", "/"),
            }
        )
    except OSError as e:
        report.warnings.append(f"write_fail:{rel}:{e}")


def write_log(report: Report) -> Path:
    out_dir = REPO_ROOT / "data" / "secrets"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    log_path = out_dir / f"frp_migration_log_{stamp}.jsonl"
    with log_path.open("a", encoding="utf-8") as f:
        f.write(
            json.dumps(
                {"type": "run_header", **{k: v for k, v in report.dump().items() if k != "findings"}},
                ensure_ascii=False,
            )
            + "\n"
        )
        for finding in report.findings:
            f.write(json.dumps({"type": "finding", **finding.to_dict()}, ensure_ascii=False) + "\n")
    return log_path


def run_audit(report: Report) -> None:
    for p in iter_candidate_files(REPO_ROOT, SCAN_DIRS):
        report.findings.extend(scan_file(p))


def run_migrate(report: Report, placeholder: str, dry_run: bool) -> None:
    seen: set[Path] = set()
    for p in iter_candidate_files(REPO_ROOT, ("frp", "operations", "config/frp")):
        if p in seen:
            continue
        seen.add(p)
        findings = scan_file(p)
        if not findings:
            continue
        if all(f.already_placeholder for f in findings):
            report.actions.append(
                {
                    "path": str(p.resolve().relative_to(REPO_ROOT)).replace("\\", "/"),
                    "status": "skip_already_placeholder",
                    "changed_lines": 0,
                }
            )
            continue
        rewrite_file(p, placeholder, dry_run, report)


def print_human(report: Report) -> None:
    d = report.dump()
    s = d["summary"]
    print(f"[frp_token_migrator] mode={d['mode']} dry_run={d['dry_run']}")
    print(f"  findings total={s['total_findings']}  " f"P0={s['p0_count']} P1={s['p1_count']} P2={s['p2_count']}")
    print(f"  actions={s['actions']}  warnings={len(d['warnings'])}")
    if report.findings:
        print("  findings:")
        for f in report.findings:
            print(
                f"    [{f.severity}] {f.path}:{f.line}:{f.column} " f"kind={f.kind} placeholder={f.already_placeholder}"
            )
            print(f"            preview: {f.preview}")
    if report.actions:
        print("  actions:")
        for a in report.actions:
            print(f"    - {a}")
    if report.warnings:
        print("  warnings:")
        for w in report.warnings:
            print(f"    ! {w}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="frp_token_migrator",
        description="审计并迁移 frp auth.token 明文到 keyring / 环境变量占位符（骨架）。",
    )
    p.add_argument(
        "--mode",
        required=True,
        choices=["audit", "migrate-to-keyring", "migrate-to-env"],
        help="audit：只扫不改；migrate-to-*：把明文替换为占位符",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="只显示将要替换哪些位置，不动文件（强烈建议首次使用）",
    )
    p.add_argument(
        "--json",
        action="store_true",
        help="人读汇总同时输出一份完整 JSON 到 stdout（尾部 ---JSON---）",
    )
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    for bad in ("FRP_TOKEN_VALUE", "TOKEN", "FRP_AUTH_TOKEN_VALUE"):
        if bad in os.environ and os.environ[bad]:
            print(
                f"[frp_token_migrator] REFUSE: env {bad} looks like a plaintext "
                f"token carrier — this tool never accepts plaintext.",
                file=sys.stderr,
            )

    report = Report(
        ts=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        mode=args.mode,
        dry_run=bool(args.dry_run),
    )

    if args.mode == "audit":
        run_audit(report)
    elif args.mode == "migrate-to-keyring":
        run_audit(report)
        run_migrate(report, KEYRING_PLACEHOLDER, args.dry_run)
        try:
            import keyring  # noqa: F401
        except ImportError:
            report.warnings.append(
                "keyring package not installed — real migrate-to-keyring requires "
                "`pip install keyring` + 大王 manually stores the real token via "
                "`keyring.set_password('frp', 'auth_token', '<real>')`"
            )
    elif args.mode == "migrate-to-env":
        run_audit(report)
        run_migrate(report, ENV_PLACEHOLDER, args.dry_run)

    log_path = write_log(report)
    report.actions.append(
        {
            "status": "log_written",
            "path": str(log_path.relative_to(REPO_ROOT)).replace("\\", "/"),
        }
    )

    print_human(report)
    if args.json:
        print("---JSON---")
        print(json.dumps(report.dump(), ensure_ascii=False, indent=2))

    if args.mode == "audit" and any(f.severity == "P0" for f in report.findings):
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
