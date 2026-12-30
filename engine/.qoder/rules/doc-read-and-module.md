---
description: 文档读取与模块修改流程。「读文档」「改模块」「读取相关文档」「对某模块修改/更新」时触发。
alwaysApply: false
version: "1.0"
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:1.0.0 -->
<!-- D-FORMAT:v3 -->
§TRIGGER: 读取相关文档|对[模块]修改/更新|读文档|改模块
§QUERY{
project_search.py --docs <关键词>
project_search.py --code <关键词>
project_search.py --graph <模块名>
project_search.py --all <关键词>
}
§RULE{ 查到后精确Read | ¬全量加载 | ¬读docs/INDEX.md全文 | ¬全量grep }
§GATE{
 Read(文档) 前置条件: 已跑完 star-map 定界步骤（starmap_query 或等价手段）
 Read(单文件) 上限: ≤500 行/次 Read。超过必须分块 + 说明理由
 禁: Read(docs/_index/*) 全文。必须先用 project_search.py 缩小到具体 doc_id
 禁: Read(完整 >50KB 的 .md 文件)。只能先 limit=60 读首屏确认是否相关
 违例: 违反上述任一条时，必须暂停并重新定界后再继续
}
§MODULE{
 --docs|--graph <模块名>→模块文档 | docs/<module>/README.md→目录+type/status
 优先design/spec | relates扩散→只读status=active
}
§CODE{ --code→文件/类/函数 | --block→精确代码块 }
§MUST_RUN{
 代码或docs/*.md改后→python scripts/governance/doc_governance_sync.py
}
§MAP{
 读取相关文档→--docs查→精确Read→relates扩散
 对X模块修改→--graph X查关系→Read design/spec→改→doc_governance_sync
}
