"""
QoderCN Session Recovery Tool
Rebuilds ChatSessionStore.index in state.vscdb from local.db chat_session data.
"""
import sqlite3, os, json, shutil
from datetime import datetime

APPDATA = os.environ['APPDATA']
QODER = os.path.join(APPDATA, 'QoderCN')

LOCAL_DB = os.path.join(QODER, 'SharedClientCache', 'cache', 'db', 'local.db')
WS_DB = os.path.join(QODER, 'User', 'workspaceStorage', '-2baeaa7', 'state.vscdb')
GLOBAL_DB = os.path.join(QODER, 'User', 'globalStorage', 'state.vscdb')

def backup_db(path, label):
    """Create a timestamped backup"""
    ts = datetime.now().strftime('%Y%m%dT%H%M%S')
    backup_dir = os.path.join(QODER, '_archive', f'recovery_{ts}')
    os.makedirs(backup_dir, exist_ok=True)
    fname = os.path.basename(path)
    dest = os.path.join(backup_dir, f'{label}_{fname}.bak')
    shutil.copy2(path, dest)
    print(f"  Backup: {dest}")
    return dest

print("=" * 60)
print("QODERCN SESSION RECOVERY")
print("=" * 60)

# Step 1: Backup current DBs
print("\n[1/5] Backing up current state.vscdb files...")
backup_db(WS_DB, 'ws')
backup_db(GLOBAL_DB, 'global')

# Step 2: Read sessions from local.db
print("\n[2/5] Reading sessions from local.db...")
conn = sqlite3.connect(LOCAL_DB)
cur = conn.cursor()
cur.execute("""
    SELECT session_id, session_title, session_type, mode, status,
           project_name, gmt_create, gmt_modified, last_user_query_at,
           parent_session_id
    FROM chat_session
    ORDER BY gmt_modified DESC
""")
rows = cur.fetchall()
print(f"  Found {len(rows)} sessions")

# Build all session entries
all_sessions = []
quest_count = 0
sub_count = 0
for r in rows:
    sid, title, stype, mode, status, proj, created, modified, last_query, parent = r
    entry = {
        'session_id': sid,
        'title': title or '(untitled)',
        'type': stype,
        'mode': mode,
        'status': status,
        'project': proj,
        'created': created,
        'modified': modified,
        'last_query': last_query,
        'parent': parent
    }
    all_sessions.append(entry)
    if stype == 'quest':
        quest_count += 1
    else:
        sub_count += 1

print(f"  Quest sessions: {quest_count}")
print(f"  Sub-agent sessions: {sub_count}")
conn.close()

# Step 3: Build ChatSessionStore.index entries
print("\n[3/5] Building ChatSessionStore.index...")

# Format: {"version":1,"entries":{"<sessionId>":{"id":"<id>","label":"<title>","lastMessageDate":<timestamp>}}}
entries = {}
for s in all_sessions:
    raw_sid = s['session_id']
    # Strip .session.execution suffix to match QoderCN's internal ID format
    sid = raw_sid.replace('.session.execution', '')
    ts = s['last_query'] or s['modified'] or s['created']
    label = s['title']
    # Tag sub-agent sessions for clarity
    if s['type'] and s['type'] != 'quest':
        type_tag = s['type'].replace('agent_sub_', '[sub] ')
        label = f"{type_tag}: {label}"
    entries[sid] = {
        "id": sid,
        "label": label,
        "lastMessageDate": ts
    }

index_data = {
    "version": 1,
    "entries": entries
}

print(f"  Total entries: {len(entries)}")
for sid, e in list(entries.items())[:5]:
    ts_str = datetime.fromtimestamp(e['lastMessageDate']/1000).strftime('%Y-%m-%d %H:%M') if e['lastMessageDate'] else '?'
    print(f"    [{sid[:40]}] \"{e['label'][:50]}\" ({ts_str})")

# Step 4: Write to WS state.vscdb
print("\n[4/5] Writing to state.vscdb files...")

index_json = json.dumps(index_data, ensure_ascii=False)

# Write to WS DB
conn = sqlite3.connect(WS_DB)
cur = conn.cursor()
# Check if key exists
cur.execute("SELECT COUNT(*) FROM ItemTable WHERE [key]='chat.ChatSessionStore.index'")
exists = cur.fetchone()[0] > 0
if exists:
    cur.execute("UPDATE ItemTable SET [value]=? WHERE [key]='chat.ChatSessionStore.index'", (index_json,))
    print(f"  WS DB: UPDATED chat.ChatSessionStore.index ({len(index_json)} chars)")
else:
    cur.execute("INSERT INTO ItemTable ([key],[value]) VALUES (?,?)", ('chat.ChatSessionStore.index', index_json))
    print(f"  WS DB: INSERTED chat.ChatSessionStore.index ({len(index_json)} chars)")
conn.commit()
conn.close()

# Write to GLOBAL DB  
conn = sqlite3.connect(GLOBAL_DB)
cur = conn.cursor()
cur.execute("SELECT COUNT(*) FROM ItemTable WHERE [key]='chat.ChatSessionStore.index'")
exists = cur.fetchone()[0] > 0
if exists:
    cur.execute("UPDATE ItemTable SET [value]=? WHERE [key]='chat.ChatSessionStore.index'", (index_json,))
    print(f"  GLOBAL DB: UPDATED chat.ChatSessionStore.index ({len(index_json)} chars)")
else:
    cur.execute("INSERT INTO ItemTable ([key],[value]) VALUES (?,?)", ('chat.ChatSessionStore.index', index_json))
    print(f"  GLOBAL DB: INSERTED chat.ChatSessionStore.index ({len(index_json)} chars)")
conn.commit()
conn.close()

# Step 5: Verify
print("\n[5/5] Verifying...")
for label, db_path in [("WS", WS_DB), ("GLOBAL", GLOBAL_DB)]:
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute("SELECT [value] FROM ItemTable WHERE [key]='chat.ChatSessionStore.index'")
    row = cur.fetchone()
    if row:
        data = json.loads(row[0])
        count = len(data.get('entries', {}))
        print(f"  {label} DB: {count} entries")
    else:
        print(f"  {label} DB: NOT FOUND!")
    conn.close()

print("\n" + "=" * 60)
print("RECOVERY COMPLETE")
print("=" * 60)
print(f"\nAdded {len(entries)} sessions to ChatSessionStore.index")
print("Please RESTART QoderCN to see the restored sessions.")
print("\nIf sessions still don't appear, the issue may be that QoderCN")
print("uses a different ID format. Check the backup at:")
print(f"  {os.path.join(QODER, '_archive')}")
