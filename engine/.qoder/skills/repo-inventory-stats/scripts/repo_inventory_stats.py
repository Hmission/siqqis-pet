#!/usr/bin/env python3
"""Git tree size + textual line counts for a revision (git ls-tree + git archive).

Portable: discovers repo root via git (no hardcoded paths). Default ref: develop.
"""
from __future__ import annotations

import argparse
import subprocess
import tarfile
from collections import defaultdict
from pathlib import Path

SKIP_EXT = {
    ".png", ".exe", ".zip", ".jpg", ".jpeg", ".gif", ".woff2", ".ttf", ".otf",
    ".ico", ".pdf", ".wasm", ".mp4", ".webm", ".bin", ".err", ".webp",
}
TEXT_EXT = {
    ".py", ".ts", ".tsx", ".js", ".mjs", ".cjs", ".vue", ".css", ".scss", ".less",
    ".html", ".md", ".mdc", ".rst", ".txt", ".yaml", ".yml", ".toml", ".ini",
    ".cfg", ".ps1", ".bat", ".sh", ".sql",
}
LANG = {
    ".py": "Python",
    ".ts": "TypeScript",
    ".tsx": "TSX",
    ".js": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".vue": "Vue",
    ".css": "CSS",
    ".scss": "SCSS",
    ".html": "HTML",
    ".md": "Markdown",
    ".mdc": "MDC",
    ".yaml": "YAML",
    ".yml": "YAML",
    ".sql": "SQL",
}


def discover_repo_root(explicit: Path | None) -> Path:
    if explicit is not None:
        p = explicit.resolve()
        top = subprocess.check_output(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=str(p),
            text=True,
        ).strip()
        return Path(top)
    here = Path(__file__).resolve()
    for base in [Path.cwd(), here.parent, *here.parents]:
        try:
            top = subprocess.check_output(
                ["git", "rev-parse", "--show-toplevel"],
                cwd=str(base),
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
            return Path(top)
        except (subprocess.CalledProcessError, FileNotFoundError, OSError):
            continue
    raise SystemExit(
        "Could not find git repository root. Run from inside the repo or pass --repo <path>."
    )


def ext_of(path: str) -> str:
    base = path.rsplit("/", 1)[-1]
    if "." in base and not base.startswith("."):
        return "." + base.rsplit(".", 1)[-1].lower()
    return ""


def run_tree(ref: str, repo: Path) -> None:
    raw = subprocess.check_output(
        ["git", "ls-tree", "-r", "-l", ref],
        cwd=str(repo),
        text=True,
    )
    rows: list[tuple[str, int]] = []
    for line in raw.splitlines():
        if not line.strip():
            continue
        meta, path = line.split("\t", 1)
        toks = meta.split()
        if len(toks) < 4:
            continue
        try:
            size = int(toks[3])
        except ValueError:
            continue
        rows.append((path.replace("\\", "/"), size))

    bytes_ext: dict[str, int] = defaultdict(int)
    count_ext: dict[str, int] = defaultdict(int)
    pfx: dict[str, int] = defaultdict(int)
    pfx_n: dict[str, int] = defaultdict(int)

    for path, size in rows:
        e = ext_of(path) or "(noext)"
        bytes_ext[e] += size
        count_ext[e] += 1
        root = path.split("/")[0] if "/" in path else path
        pfx[root] += size
        pfx_n[root] += 1

    total_b = sum(s for _, s in rows)
    print("=== GIT_TREE ===")
    print("REF", subprocess.check_output(["git", "rev-parse", ref], cwd=str(repo), text=True).strip())
    print("COMMIT", subprocess.check_output(["git", "log", "-1", "--oneline", ref], cwd=str(repo), text=True).strip())
    print("TOTAL_FILES", len(rows))
    print("TOTAL_BYTES", total_b)
    print("--- TOP_DIR_BYTES ---")
    for k in sorted(pfx, key=lambda x: -pfx[x])[:25]:
        print(k, pfx_n[k], pfx[k])
    print("--- TOP_EXT_BYTES ---")
    for k in sorted(bytes_ext, key=lambda x: -bytes_ext[k])[:25]:
        print(k, count_ext[k], bytes_ext[k])


def run_lines(ref: str, repo: Path, max_blob: int) -> None:
    rev = subprocess.check_output(["git", "rev-parse", ref], cwd=str(repo), text=True).strip()
    subj = subprocess.check_output(
        ["git", "log", "-1", "--oneline", ref], cwd=str(repo), text=True
    ).strip()
    print("=== LINE_COUNTS (git archive) ===")
    print("REF", rev)
    print("COMMIT", subj)

    proc = subprocess.Popen(
        ["git", "-C", str(repo), "archive", ref],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert proc.stdout is not None
    tf = tarfile.open(fileobj=proc.stdout, mode="r|*")

    lines_by_lang: dict[str, int] = defaultdict(int)
    files_by_lang: dict[str, int] = defaultdict(int)
    skipped_bin = 0
    skipped_large = 0

    for m in tf:
        if not m.isfile():
            continue
        name = m.name.replace("\\", "/")
        e = ext_of(name)
        f = tf.extractfile(m)
        if f is None:
            continue
        data = f.read()
        if e in SKIP_EXT:
            skipped_bin += 1
            continue
        if len(data) > max_blob:
            skipped_large += 1
            continue
        if e == ".json":
            lang = "JSON(data)" if name.startswith("data/") else "JSON"
        elif e == ".jsonl":
            lang = "JSONL"
        elif e in TEXT_EXT or e == ".json":
            lang = LANG.get(e, e or "text")
        else:
            skipped_bin += 1
            continue
        if not data:
            lc = 0
        else:
            lc = data.count(b"\n")
            if not data.endswith(b"\n"):
                lc += 1
        lines_by_lang[lang] += lc
        files_by_lang[lang] += 1

    tf.close()
    proc.wait(timeout=300)
    if proc.returncode != 0:
        err = proc.stderr.read() if proc.stderr else b""
        raise SystemExit(err.decode("utf-8", "replace"))

    for lang in sorted(lines_by_lang, key=lambda x: -lines_by_lang[x]):
        print(lang, "files", files_by_lang[lang], "lines", lines_by_lang[lang])
    print("skipped_large", skipped_large, "skipped_non_text", skipped_bin)

    prog_keys = (
        "Python",
        "TypeScript",
        "TSX",
        "JavaScript",
        "CSS",
        "HTML",
    )
    loc_prog = sum(lines_by_lang.get(k, 0) for k in prog_keys)
    loc_docs = lines_by_lang.get("Markdown", 0) + lines_by_lang.get("MDC", 0)
    all_lines = sum(lines_by_lang.values())
    print("--- DERIVED ---")
    print("LOC_program_py_ts_tsx_js_css_html", loc_prog)
    print("LOC_docs_Markdown_plus_MDC", loc_docs)
    print("LOC_all_textual_summed", all_lines)


def main() -> None:
    ap = argparse.ArgumentParser(description="Repo tree bytes + line counts for a git ref.")
    ap.add_argument(
        "--ref",
        default="develop",
        help="Branch, tag, or commit (default: develop)",
    )
    ap.add_argument(
        "--repo",
        type=Path,
        default=None,
        help="Repository root (default: discover via git from cwd)",
    )
    ap.add_argument(
        "mode",
        nargs="?",
        choices=("tree", "lines", "all"),
        default="all",
        help="tree=ls-tree only; lines=archive LOC; all=both (default)",
    )
    ap.add_argument(
        "--max-blob",
        type=int,
        default=4_000_000,
        help="Skip line counting for blobs larger than this many bytes (default 4MB)",
    )
    ap.add_argument(
        "--fetch",
        action="store_true",
        help="Run git fetch origin <ref> before measuring (optional)",
    )
    args = ap.parse_args()

    repo = discover_repo_root(args.repo)
    if args.fetch:
        subprocess.run(
            ["git", "fetch", "origin", args.ref],
            cwd=str(repo),
            check=False,
        )

    if args.mode in ("tree", "all"):
        run_tree(args.ref, repo)
    if args.mode in ("lines", "all"):
        if args.mode == "all":
            print()
        run_lines(args.ref, repo, args.max_blob)


if __name__ == "__main__":
    main()
