#!/usr/bin/env python3
"""Match pinned session names against composer.composerHeaders (read-only)."""

import json
import os
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
NAMES_FILE = ROOT / "data" / "cursor_user_data_index" / "pinned_composer_names.txt"


def _norm_path(p: str) -> str:
    return p.replace("\\", "/").lower().rstrip("/")


def main() -> None:
    names = {line.strip() for line in NAMES_FILE.read_text(encoding="utf-8").splitlines() if line.strip()}
    db = os.path.expandvars(r"%APPDATA%\Cursor\User\globalStorage\state.vscdb")
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    cur = conn.cursor()
    cur.execute("SELECT value FROM ItemTable WHERE key='composer.composerHeaders'")
    raw = cur.fetchone()[0]
    text = raw if isinstance(raw, str) else raw.decode("utf-8")
    obj = json.loads(text)
    comps = obj.get("allComposers") or []
    conn.close()

    by_name = {c.get("name"): c for c in comps if c.get("name")}
    print(f"Total composers: {len(comps)}  unique names: {len(by_name)}")
    print("\n--- Pinned name matches ---")
    for n in sorted(names):
        c = by_name.get(n)
        if c:
            cid = c.get("composerId", "?")
            ws = (c.get("workspaceIdentifier") or {}).get("uri") or {}
            fspath = ws.get("fsPath") or ws.get("path") or "?"
            print(f"OK  {n}")
            print(f"     composerId={cid}")
            print(f"     workspace={fspath}")
        else:
            # fuzzy: substring
            hits = [nm for nm in by_name if n in nm or nm in n]
            if hits:
                print(f"FUZZY {n} -> candidates: {hits[:5]}")
            else:
                print(f"MISS {n}")

    repo = _norm_path("<业务仓>")
    main = [
        c for c in comps if not c.get("isDraft") and c.get("composerId") and c.get("composerId") != "empty-state-draft"
    ]
    main_sorted = []
    for c in main:
        ws = (c.get("workspaceIdentifier") or {}).get("uri") or {}
        fspath = _norm_path(str(ws.get("fsPath") or ws.get("path") or ""))
        if fspath == repo or fspath.endswith("/onetakemvp"):
            main_sorted.append(c)
    main_sorted.sort(key=lambda x: x.get("lastUpdatedAt") or 0, reverse=True)
    print(f"\n--- Top 20 main repo ({repo}) by lastUpdatedAt ---")
    for i, c in enumerate(main_sorted[:20], 1):
        print(f"{i:2}. {c.get('name','?')[:50]}  | {c.get('composerId')}")


if __name__ == "__main__":
    main()
