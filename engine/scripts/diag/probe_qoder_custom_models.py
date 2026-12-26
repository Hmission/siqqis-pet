"""List custom-model (BYOK) cards in Qoder state.vscdb."""
import json
import re
import shutil
import sqlite3

src = r"C:/Users/<USER>\AppData\Roaming\QoderCN\User\globalStorage\state.vscdb"
tmp = r"C:/Users/<USER>\AppData\Local\Temp\qoder_state_ro.vscdb"
shutil.copy(src, tmp)

con = sqlite3.connect(tmp)
cur = con.cursor()
v = cur.execute("SELECT value FROM ItemTable WHERE key='aicoding.customModels'").fetchone()[0]
arr = json.loads(v if isinstance(v, str) else v.decode("utf-8", "ignore"))
print(f"total custom models: {len(arr)}")
for m in arr:
    print(f"- {m['displayName']:24s} provider={m['provider']:10s} model={m['model']:28s} byokType={m.get('byokTypeKey')} max_input={m.get('max_input_tokens')}")
# 当前各窗口选择器状态
rows = cur.execute("SELECT key, value FROM ItemTable WHERE key LIKE 'aicoding.modelSelector.runtimeConfig%'").fetchall()
print("\n--- selector runtimeConfig (非custom全局) ---")
for k, val in rows:
    s = val.decode("utf-8", "ignore") if isinstance(val, bytes) else str(val)
    s = re.sub(r"sk-[A-Za-z0-9]{4,}", "sk-***", s)
    if len(s) < 400:
        print(k.replace("aicoding.modelSelector.runtimeConfig.", ""), "=>", s)
con.close()
