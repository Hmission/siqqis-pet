---
name: data-migration
description: "模板/数据迁移全流程（迁移·数据结构变更）"
disable-model-invocation: true
version: "1.0.0"
---

<!-- D-FORMAT:v3 | 鏈枃妗ｅ凡涓篋鏍煎紡銆傛湭鏍囪鏂囨。搴旀寜governance_policy.json#doc_format鍘嬬缉鍚庢爣璁?-->

# Skill: 模板/数据迁移（全流程）

**触发词**：「迁移」「数据结构变更」「模板更新」「批量替换」「migrate」「migration」

## 用途

封装"数据结构变更后的批量迁移"全流程。当节点重命名、字段变更、模板格式升级时，确保旧数据正确迁移到新格式。

## 前置

- 必须先明确：什么变了（旧格式 vs 新格式）、影响范围（哪些目录/文件）
- 必须先备份（或确认有版本控制可回滚）

## 步骤（按顺序执行）

### 1. 影响分析

1. **明确变更内容**：
   - 旧值 → 新值（如 `task_monitor_node` → `task_dispatch_node`）
   - 旧结构 → 新结构（如字段重命名、新增必填字段）

2. **扫描影响范围**：
   ```bash
   # 搜索所有引用旧值的文件
   rg "旧值" --type json data/workflows/
   rg "旧值" --type json data/workflows/templates/
   rg "旧值" --type json data/workflows/instances/
   ```

3. **列出受影响文件清单**（记录到短记忆或回复中）

### 2. 编写迁移脚本

- 文件：`scripts/migrate_xxx.py`（一次性脚本，放 scripts 目录）
- 必须包含：
  - `--dry-run` 模式：只扫描不修改，输出将要变更的文件和内容
  - `--execute` 模式：实际执行迁移
  - 变更前自动备份（或依赖 git）
  - 每个文件的变更日志
  - 执行后统计：扫描 N 个文件，变更 N 个，跳过 N 个

```python
#!/usr/bin/env python3
"""迁移脚本模板"""
import json
import argparse
from pathlib import Path

def migrate_file(filepath: Path, dry_run: bool) -> bool:
    """迁移单个文件。返回是否有变更。"""
    data = json.loads(filepath.read_text(encoding='utf-8'))
    changed = False
    
    # === 迁移逻辑 ===
    # 例：替换节点类型
    # for node in data.get('nodes', []):
    #     if node.get('type') == 'old_type':
    #         node['type'] = 'new_type'
    #         changed = True
    
    if changed and not dry_run:
        filepath.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    
    return changed

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--dry-run', action='store_true', help='只扫描不修改')
    parser.add_argument('--execute', action='store_true', help='执行迁移')
    args = parser.parse_args()
    
    if not args.dry_run and not args.execute:
        print("请指定 --dry-run 或 --execute")
        return
    
    # 扫描目标目录
    targets = list(Path('data/workflows').rglob('*.json'))
    
    scanned = changed = skipped = 0
    for f in targets:
        scanned += 1
        if migrate_file(f, dry_run=args.dry_run):
            changed += 1
            print(f"  {'[DRY] ' if args.dry_run else ''}变更: {f}")
        else:
            skipped += 1
    
    print(f"\n统计: 扫描 {scanned}, 变更 {changed}, 跳过 {skipped}")

if __name__ == '__main__':
    main()
```

### 3. 执行迁移

```bash
# 第一步：dry-run 确认影响范围
python scripts/migrate_xxx.py --dry-run

# 第二步：确认无误后执行
python scripts/migrate_xxx.py --execute

# 第三步：验证
# - 打开画布检查节点是否正常
# - 运行相关测试
python scripts/governance/check_node_fullstack.py --node <新节点类型>
```

### 4. 清理

- 迁移后的旧代码兼容层：如果之前为兼容加了旧名注册（如 `task_monitor_node` 兼容注册），迁移完成后**删除兼容代码**
- 更新文档：如有节点/字段重命名，更新 CANVAS_NODE_PIN_INDEX 等文档
- 运行 `python scripts/governance/doc_governance_sync.py`

### 5. 验证闭环

- [ ] dry-run 输出符合预期
- [ ] 实际执行后文件内容正确
- [ ] 画布可正常加载
- [ ] 节点可正常执行
- [ ] 旧兼容代码已清理
- [ ] 文档已更新

## 常见坑

1. **忘记 instances 目录**：模板在 `templates/` 但实例在 `instances/`，两处都要迁移
2. **JSON 编码问题**：写回时用 `ensure_ascii=False` 保留中文
3. **边的引用未更新**：改了节点 type 但 edges 里的 source/target 没对应更新
4. **兼容层残留**：迁移完了但忘删旧名注册，导致同一节点有两个注册，行为不可预测
