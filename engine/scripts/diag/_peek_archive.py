import json
from pathlib import Path

print("=== archive.jsonl ===")
p = Path("data/cursor_user_data_index/archive.jsonl")
if p.is_file():
    for line in p.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        print(
            f"{r['ts'][:19]}  tier={r['tier']:<18}  "
            f"src={round(r['bytes_src']/1048576,1):>8}MB  "
            f"dest={round(r['bytes_dest']/1048576,1):>8}MB  "
            f"del={r.get('deleted')}  id={r['id']}"
        )
else:
    print("MISSING")

print("\n=== main_db_slim.jsonl ===")
p = Path("data/cursor_user_data_index/main_db_slim.jsonl")
if p.is_file():
    for line in p.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        kind = r.get("kind")
        if kind == "snapshot":
            print(
                f"{r['ts'][:19]}  snapshot  dest_mb={round(r['bytes_dest']/1048576,1)}  dur={r.get('duration_s')}s  sha={r.get('sha256','')[:10]}"
            )
        elif kind == "slim_dryrun":
            print(
                f"{r['ts'][:19]}  slim_dryrun  keep={r.get('keep_ratio')}  total_del={r.get('total_delete')}  预估省={round(r.get('total_bytes_rough',0)/1048576,1)}MB"
            )
        elif kind == "slim_commit":
            print(
                f"{r['ts'][:19]}  slim_COMMIT  deleted={r.get('deleted_rows'):,}  {round(r.get('size_before',0)/1048576,1)}->{round(r.get('size_after',0)/1048576,1)}MB  vac={r.get('vacuum_seconds')}s"
            )
        else:
            print(f"{r['ts'][:19]}  {kind}")
else:
    print("MISSING / 从未做过快照或瘦身")

print("\n=== 冷库文件 ===")
for d in Path("<归档>/cursor_user_data").iterdir():
    if d.is_dir():
        files = list(d.glob("*"))
        total = sum(f.stat().st_size for f in files if f.is_file())
        print(f"  {d.name:<22} {len(files):>4} files  {round(total/1048576,1):>10} MB")
