"""调试期工具：从 Qoder 会话缓存提取用户 prompt（OneTakeMVP 会话历史，task 映射硬编码）。
"""
import os, json, glob

CACHE = os.path.join(os.environ['USERPROFILE'], '.qoder-cn', 'cache', 'projects', '<project-hash>', 'conversation-history')

# Task ID mapping: short → full
task_map = {
    'task-ec2': ('task-ec21c41f02f34a1daab7', '恢复丢失的会话'),
    'task-996': ('task-99623d40702749a4a6d8', '紧急任务暂停与清理'),
    'task-f29': ('task-f299bf39596c4db5a736', 'EventSink抽象层落地'),
    'task-858': ('task-8586ad704ab54cc68676', '剪辑台功能优化'),
    'task-61f': ('task-61fc8664dae1489e802f', '流水线测试0625'),
    'task-bd0': ('task-bd01c8d40f474c6cb4f2', '全局导航栏修改'),
    'task-a73': ('task-a7384f404e004a32b86f', '调度任务排查'),
    'task-da7': ('task-da71676441e3448e8f71', '政策研究'),
    'task-94b': ('task-94b731eefa1543e2a0c9', '自由画布学习（延后）'),
    'task-419': ('task-41917e970d9d46ef9740', '系统统计重新运行'),
}

def extract_user_query(msg_obj):
    """Extract the user's actual query from a message object"""
    if msg_obj.get('role') != 'user':
        return None
    content = msg_obj.get('message', {}).get('content', [])
    for item in content:
        if item.get('type') == 'text':
            text = item['text']
            if '<user_query>' in text:
                start = text.find('<user_query>') + len('<user_query>')
                end = text.find('</user_query>')
                if end > start:
                    return text[start:end].strip()
    return None

for short_id, (full_id, title) in task_map.items():
    jsonl_path = os.path.join(CACHE, short_id, f'{short_id}.jsonl')
    if not os.path.exists(jsonl_path):
        print(f"\n[{title}] NOT FOUND: {jsonl_path}")
        continue
    
    with open(jsonl_path, 'r', encoding='utf-8') as f:
        lines = f.readlines()
    
    messages = [json.loads(l) for l in lines]
    user_msgs = [m for m in messages if m.get('role') == 'user']
    
    first_query = extract_user_query(user_msgs[0]) if user_msgs else '(空)'
    last_query = extract_user_query(user_msgs[-1]) if user_msgs else '(空)'
    
    # Get last user message and subsequent assistant response
    last_user_idx = None
    for i in range(len(messages)-1, -1, -1):
        if messages[i].get('role') == 'user':
            last_user_idx = i
            break
    
    last_assistant_text = ''
    if last_user_idx and last_user_idx + 1 < len(messages):
        next_msg = messages[last_user_idx + 1]
        if next_msg.get('role') == 'assistant':
            content = next_msg.get('message', {}).get('content', [])
            for item in content:
                if item.get('type') == 'text':
                    last_assistant_text = item['text'][:300]
                    break
    
    print(f"\n{'='*60}")
    print(f"【{title}】")
    print(f"  ID: {full_id}")
    print(f"  消息总数: {len(messages)} (用户消息: {len(user_msgs)})")
    print(f"  首轮提问: {first_query[:150]}")
    if last_query != first_query:
        print(f"  最后提问: {last_query[:200]}")
    if last_assistant_text:
        print(f"  最后回复(首300字): {last_assistant_text}")

print("\nDone.")
