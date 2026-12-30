---
description: "Debug性能/超时专用路径(自治理)：ReadTimeout、响应慢、内存高、队列积压。由debug-recon.md导航进入，不独立触发。"
alwaysApply: false
version: "1.0"
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

<!-- RULE_VERSION:1.0.0 -->
<!-- D-FORMAT:v3 -->
§TRIGGER: debug-recon.md导航进入 ∨ ReadTimeout∨超时∨响应慢∨内存高∨队列积压

§DISTINCT: 超时≠功能错误, 修法完全不同

§FLOW{
 1. 确认超时vs功能错误
 2. 测实际耗时→瓶颈(网络/推理/后处理/DB)
 3. 超时配置链: httpx timeout→API Gateway→LLM reasoning→嵌套超时
 4. 资源竞争: 并发/锁/队列
 5. 修复: 配置→动态超时→配额隔离→重试+熔断
}

§KNOWN{
 豆包reasoning effort=high→output数组多元素,须遍历找type=message
 str(httpx.ReadTimeout())返回空→须用类名+耗时组装
}

§NAV: 性能根因定位完成→debug-fix.md
