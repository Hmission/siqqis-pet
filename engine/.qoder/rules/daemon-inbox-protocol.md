---
description: 守护进程收件箱协议：对话启动时读取 AI 收件箱待处理消息，处理后 ack。当用户说「读收件箱」「检查消息」「inbox」「收件箱」「待处理」「守护进程消息」时触发。
globs: 
alwaysApply: false
version: "1.0"
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:1.0.0 -->
<!-- D-FORMAT:v3 -->
§TRIGGER: 读收件箱|检查消息|inbox|收件箱|待处理|守护进程消息|有什么消息
§STEP_1{
python -c "
import json, sys; sys.path.insert(0,'scripts')
from agent_inbox_utils import read_pending
msgs = read_pending()
if not msgs:
    print('收件箱为空，无待处理消息。')
else:
    print(f'共 {len(msgs)} 条待处理消息：')
    for m in msgs:
        print(f'  [{m.get(\"priority\",\"normal\")}] {m.get(\"title\",\"无标题\")}')
        print(f'    来源: {m.get(\"source\",\"?\")} | 时间: {m.get(\"created_at\",\"?\")}')
        print(f'    内容: {m.get(\"body\",\"\")}')
        if m.get('action_required'):
            print(f'    需要: {m[\"action_required\"]}')
        print(f'    文件: {m.get(\"_file\",\"\")}')
        print()
"
}
§STEP_2{ 摘要→数量|优先级|需立即行动|dispatch_review_longrun.current_todo_label }
§STEP_3{
python -c "
import sys; sys.path.insert(0,'scripts')
from agent_inbox_utils import ack_message
ack_message('<文件名>', reason='processed by 硅炁')
"
}
§STEP_4{
python -c "
import json, sys; sys.path.insert(0,'scripts')
from agent_inbox_utils import read_system_state
state = read_system_state()
print(json.dumps(state, ensure_ascii=False, indent=2))
"
}
§STEP_5{ 读 `system_state.dispatch_review_longrun.guard_summary + resume_entry + long_todo_chain.current_todo_id`，先按当前未完成 todo 段续跑，¬重新规划整条长跑链 }
§NOTE{ pending过期24h | dedup_key→只保留最新 | 最大20条 | 长盯续跑先看 inbox + session bridge + dispatch_review_longrun }
