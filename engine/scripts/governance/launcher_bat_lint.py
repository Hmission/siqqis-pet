#!/usr/bin/env python3
"""launcher_bat_lint — scan *.bat for inline PS continuation blocks > 5 lines
and scan scripts/ops/*.ps1 helpers for G8 auto-variable misuse + .exe param errors.

Evidence: G3 series blood cases #1-#6 (see ADR-0094).
Rule: any powershell -Command ... ^ multiline block > 5 continuation lines is a
violation; must be extracted to a standalone .ps1 helper and called with -File.

G8 Sentinel (ADR-0094 §G8):
- PS auto-variable blacklist: `foreach ($PID in ...)` / `$PID = ...` 等误用
- Native .exe param misuse: `taskkill -ErrorAction ...` / `nssm -Verbose ...`

Usage:
    python scripts/governance/launcher_bat_lint.py          # scan repo root *.bat + scripts/ops/*.ps1
    python scripts/governance/launcher_bat_lint.py --path <file>  # scan single file
    python scripts/governance/launcher_bat_lint.py --quiet  # only exit code
    python scripts/governance/launcher_bat_lint.py --json   # JSON output for CI
    python scripts/governance/launcher_bat_lint.py --ps1-only  # only scan .ps1 helpers
    python scripts/governance/launcher_bat_lint.py --bat-only  # only scan .bat files

Exit codes:
    0 — no violations
    1 — at least one violation found
"""

import argparse
import json
import re
import sys
from pathlib import Path

MAX_INLINE_LINES = 5
LINE_CONT_PATTERN = re.compile(r'powershell.*-Command\s*\^')

# ── G8 Sentinel: PowerShell 自动变量黑名单 ──
# 这些变量是 PS 只读/自动变量，不可用作 foreach 迭代变量名或赋值目标
# ADR-0094 §G8, 血案: stale_tcp_cleanup_helper.ps1 foreach ($PID in $pids)
PS_AUTO_VARS_BLACKLIST = {
    '$PID', '$HOST', '$HOME', '$PWD', '$PSItem', '$_',
    '$args', '$input', '$null', '$true', '$false',
    '$error', '$matches', '$myInvocation', '$MyInvocation',
    '$psISE', '$psEditor', '$ExecutionContext', '$PROFILE',
}

# ── G8 Sentinel: 原生 .exe 命令（不接受 PS 通用参数）──
# 这些是原生 Windows 二进制，不是 PowerShell cmdlet，不认 -ErrorAction 等
# ADR-0094 §G8, 血案: taskkill -ErrorAction SilentlyContinue
NATIVE_EXE_COMMANDS = {
    'taskkill', 'tasklist', 'netstat', 'sc', 'nssm',
    'curl.exe', 'wget.exe', 'findstr', 'reg', 'icacls',
    'schtasks', 'whoami', 'cmd',
}

# PS 通用参数 — 原生 .exe 不接受
PS_COMMON_PARAMS = {
    '-ErrorAction', '-ErrorVariable', '-WarningAction', '-WarningVariable',
    '-InformationAction', '-InformationVariable', '-Verbose', '-Debug',
    '-WhatIf', '-Confirm', '-OutVariable', '-OutBuffer', '-PipelineVariable',
}

# G8: 检测 auto-var 作为 foreach 循环变量
AUTO_VAR_FOREACH_PAT = re.compile(
    r'foreach\s*\(\s*\$([A-Za-z_][A-Za-z0-9_]*)\s+in\b', re.IGNORECASE
)
# G8: 检测 auto-var 出现在赋值左侧
AUTO_VAR_ASSIGN_PAT = re.compile(
    r'\$([A-Za-z_][A-Za-z0-9_]*)\s*=\s*',
)

# G8: 检测原生 .exe 命令名（按长度降序，避免短名误截长名）
NATIVE_EXE_PS_PARAM_PAT = re.compile(
    r'\b(' + '|'.join(re.escape(cmd) for cmd in sorted(NATIVE_EXE_COMMANDS, key=len, reverse=True)) + r')\b',
    re.IGNORECASE
)


def scan_file(path: Path) -> list[dict]:
    """Return list of violating blocks in a .bat file."""
    try:
        lines = path.read_text(encoding='utf-8', errors='replace').splitlines()
    except OSError:
        return []

    violations = []
    i = 0
    while i < len(lines):
        if LINE_CONT_PATTERN.search(lines[i]):
            span_start = i
            while i < len(lines) and lines[i].rstrip().endswith('^'):
                i += 1
            span_end = i
            inline_count = span_end - span_start
            if inline_count > MAX_INLINE_LINES:
                violations.append({
                    'file': str(path),
                    'line_start': span_start + 1,
                    'line_end': span_end,
                    'inline_lines': inline_count,
                    'limit': MAX_INLINE_LINES,
                    'rule': 'bat-inline-ps-lines',
                    'suggestion': (
                        f'Extract lines {span_start + 1}-{span_end} to a standalone '
                        f'.ps1 helper under scripts/ops/ and call with -File '
                        f'(see ADR-0094, nssm_start_helper.ps1 as template)'
                    ),
                })
        i += 1

    return violations


def scan_ps1(path: Path) -> list[dict]:
    """G8: scan a .ps1 helper for auto-variable misuse + .exe param errors."""
    try:
        lines = path.read_text(encoding='utf-8', errors='replace').splitlines()
    except OSError:
        return []

    violations = []
    raw_text = '\n'.join(lines)

    # ── G8.1: PS auto-variable used as foreach iterator ──
    for match in AUTO_VAR_FOREACH_PAT.finditer(raw_text):
        var_name = f'${match.group(1)}'
        if var_name in PS_AUTO_VARS_BLACKLIST:
            line_no = raw_text[:match.start()].count('\n') + 1
            violations.append({
                'file': str(path),
                'line_start': line_no,
                'rule': 'g8-auto-var-foreach',
                'detail': f'foreach ({var_name} in ...) — PS auto-variable cannot be loop iterator',
                'suggestion': f"Rename loop variable from {var_name} to something else (e.g. $p, $pidVal)",
            })

    # ── G8.1b: PS auto-variable used as assignment target ──
    for match in AUTO_VAR_ASSIGN_PAT.finditer(raw_text):
        var_name = f'${match.group(1)}'
        if var_name in PS_AUTO_VARS_BLACKLIST:
            line_no = raw_text[:match.start()].count('\n') + 1
            violations.append({
                'file': str(path),
                'line_start': line_no,
                'rule': 'g8-auto-var-assign',
                'detail': f'{var_name} = ... — PS auto-variable cannot be assigned',
                'suggestion': f"Rename variable from {var_name} to a non-reserved name",
            })

    # ── G8.2: Native .exe + PS common parameter misuse ──
    for line_no, line in enumerate(lines, 1):
        exe_match = NATIVE_EXE_PS_PARAM_PAT.search(line)
        if exe_match:
            for ps_param in PS_COMMON_PARAMS:
                if ps_param in line:
                    violations.append({
                        'file': str(path),
                        'line_start': line_no,
                        'rule': 'g8-native-exe-ps-param',
                        'detail': (
                            f"{exe_match.group(1)} {ps_param} — "
                            f"native .exe does not accept PowerShell common parameters; "
                            f"use 2>$null or try/catch instead"
                        ),
                        'suggestion': (
                            f"Replace '{ps_param}' with '2>$null' or wrap in try/catch"
                        ),
                    })

    return violations


def main():
    parser = argparse.ArgumentParser(description='lint .bat PS inline blocks + G8 .ps1 sentinel')
    parser.add_argument('--path', help='scan a single file instead of all *.bat + scripts/ops/*.ps1')
    parser.add_argument('--quiet', action='store_true', help='only exit code, no stdout')
    parser.add_argument('--json', action='store_true', help='output JSON for CI')
    parser.add_argument('--ps1-only', action='store_true', help='only scan .ps1 helpers (G8 checks)')
    parser.add_argument('--bat-only', action='store_true', help='only scan .bat files (inline PS block check)')
    args = parser.parse_args()

    repo_root = Path.cwd()
    all_violations = []

    if args.path:
        p = Path(args.path)
        if p.suffix.lower() == '.bat':
            all_violations.extend(scan_file(p))
        elif p.suffix.lower() == '.ps1':
            all_violations.extend(scan_ps1(p))
        else:
            all_violations.extend(scan_file(p))
            all_violations.extend(scan_ps1(p))
    else:
        if not args.ps1_only:
            for t in repo_root.glob('*.bat'):
                if t.is_file():
                    all_violations.extend(scan_file(t))
        if not args.bat_only:
            for t in (repo_root / 'scripts' / 'ops').glob('*.ps1'):
                if t.is_file():
                    all_violations.extend(scan_ps1(t))

    if args.json:
        print(json.dumps({'violations': all_violations, 'count': len(all_violations)}, indent=2))
    elif not args.quiet:
        if not all_violations:
            print('OK: 0 violations (bat inline PS + G8 .ps1 checks)')
        else:
            for v in all_violations:
                rule_tag = v.get('rule', '?')
                if rule_tag == 'bat-inline-ps-lines':
                    print(
                        f'VIOLATION [{rule_tag}] {v["file"]}:{v["line_start"]}-{v["line_end"]} '
                        f'({v["inline_lines"]} inline lines > {v["limit"]})'
                    )
                else:
                    print(
                        f'VIOLATION [{rule_tag}] {v["file"]}:{v["line_start"]}: {v["detail"]}'
                    )
                print(f'  -> {v["suggestion"]}')
            print(f'Total violations: {len(all_violations)}')

    sys.exit(1 if all_violations else 0)


if __name__ == '__main__':
    main()
