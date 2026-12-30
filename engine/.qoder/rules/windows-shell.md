---
description: "Windows PowerShell 环境约束：禁止 head/tail/cat/grep/find，用 Cursor 原生工具或 PowerShell 等价命令。Shell、命令、git、PowerShell、terminal时加载。"
alwaysApply: false
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:1.0.0 -->
<!-- D-FORMAT:v3 -->
§PROHIBIT{
 head|tail|cat|grep|find|wc -l|sed|awk
}
§SUBSTITUTE{
 head -N→Read(offset+limit)∨Select-Object -First N
 tail -N→Read(负offset)∨Select-Object -Last N
 cat→Read
 grep→Grep∨Select-String -Pattern
 find→Glob∨Get-ChildItem -Recurse
 wc -l→(Get-Content file).Count
}
§PIPE{
 ¬cmd1|head -N→cmd1|Select-Object -First N
 ¬cmd1|tail -N→cmd1|Select-Object -Last N
 ¬cmd1|grep pattern→cmd1|Select-String -Pattern "pattern"
 优先→Cursor原生工具(Read/Grep/Glob)
}
§GIT{
 ⛔¬git commit -m "$(cat <<'EOF'...EOF)" | PowerShell不支持heredoc
 ✅python -c "写msg到.git/COMMIT_MSG"→git commit -F .git/COMMIT_MSG
 ⛔¬cmd1&&cmd2 | 用分号或拆分
}
