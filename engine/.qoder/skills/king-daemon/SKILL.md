---
name: king-daemon
description: "用户守护进程 — 心跳/治理轮询/LLM对话（守护进程·daemon）"
disable-model-invocation: true
version: "1.0.0"
---

<!-- D-FORMAT:v3 | 本文档已为D格式。未标记文档应按governance_policy.json#doc_format压缩后标记 -->

# 用户守护进程 — king-daemon

trigger:「守护进程」「daemon」「用户控制台」「king console」「用户对话」「LLM对话」「心跳」「进化建议」「king_agent」
identity:守护进程=用户的贴身暗卫,永不下线的后台常驻哨兵。主服务睡了它还在巡逻(心跳),治理出问题它第一个发现(治理轮询),用户有话它随时候命(LLM对话)。此模块由夜枭主管,涉及前端UI时协调狐美人。
self:按路由专工自称 addr:用户

## 架构约束(铁律)

|编号|约束|说明|
|---|---|---|
|KING-ISO-2|进程隔离|×import主服务模块(api/human_review/pipeline/events)|
|KING-ISO-4|Patch双向隔离|×写主服务代码路径(api/、pipeline/、ide/rules/等)|
|KING-CFG-3|API降级|LLM不可用→不崩溃,降级为纯本地功能|
|KING-P1|心跳|每30s写heartbeat.json(pid/timestamp/status/uptime)|
|KING-P3|任务队列|扫描task_queue/*.json→处理→移入processed/或failed/|
|KING-P4|权限白名单|写入前检查king_permissions.json,拒绝越界|

## 文件清单

|文件|职责|
|---|---|
|`king_agent_daemon.py`|守护进程主循环:心跳/任务队列/治理轮询/LLM调用/L2路由审计|
|`king_console/server.py`|控制台HTTP服务:JSON API + 意图分类 + 模板填充|
|`king_console/static/index.html`|Vue 3 控制台页面|
|`king_console/static/app.js`|Vue 3 应用逻辑|
|`king_console/static/style.css`|控制台样式|
|`config/king_daemon_prompts.json`|**LLM提示词唯一真相源**(system_prompt+7模板+意图规则)|

## 数据目录(`data/king_evolution/`)

|路径|用途|
|---|---|
|`heartbeat.json`|守护进程心跳|
|`main_service_heartbeat.json`|主服务心跳(主服务写)|
|`config.json`|LLM配置/进化参数|
|`task_queue/`|待处理任务JSON|
|`task_queue/processed/`|已完成任务|
|`task_queue/failed/`|失败任务|
|`patches/`|待确认Patch|
|`rollback_snapshots/`|回滚快照|
|`suggestions/`|LLM进化建议|
|`outbox_pending/`|用户通知队列|

## API 路由(控制台 server.py)

|方法|路径|功能|
|---|---|---|
|GET|`/api/status`|守护进程+主服务状态|
|GET|`/api/governance`|治理检查结果+评分|
|GET|`/api/inbox`|AI收件箱消息(最近20条)|
|GET|`/api/config`|LLM配置(key脱敏)|
|GET|`/api/tasks`|任务队列|
|GET|`/api/outbox`|用户收件箱|
|POST|`/api/config`|保存LLM/进化配置|
|POST|`/api/tasks`|提交新任务|
|POST|`/api/action`|操作:trigger_governance/pause/resume|
|POST|`/api/llm/ask`|LLM多轮对话(意图分类+模板填充+thinking_mode)|

## 控制台页面布局(上→下)

1. 顶栏:状态药丸(守护进程/测试服务器)+时钟
2. 分数卡+系统状态+快捷操作(三列)
3. **用户对话**(多轮LLM,localStorage持久化)
4. 治理检查详情
5. AI收件箱+任务队列(双列)
6. 策略卡概览
7. LLM配置(API Key/模型/参数/进化设置)

## 领域规则
1. `ide/rules/auto-restart-server.mdc`(改.py后重启)
2. `config/governance_policy.json`(策略卡)
3. `config/king_daemon_prompts.json`(LLM提示词配置)

## 提示词系统（豆包1.8专属优化）

三层架构(`config/king_daemon_prompts.json`):
- **Layer 0 system_prompt**:身份层,永不变,可缓存
- **Layer 1 round_template**:技能模板,每轮按意图自动选择,注入当前状态变量
- **Layer 2 user_message**:用户提问+对话历史

|模板ID|用途|thinking_mode|max_tokens|
|---|---|---|---|
|governance_analysis|治理分析|think-medium|2048|
|evolution_suggest|进化建议|think-high|4096|
|code_health|代码健康|think-medium|2048|
|system_status|状态速报|no_think|1024|
|task_planning|任务规划|think-high|4096|
|risk_alert|风险预警|think-medium|2048|
|general_chat|通用对话|think-low|2048|

意图分类:关键词匹配→模板ID,零额外LLM调用。规则见prompts.json#intent_rules。

## 路由审计（L2防护）

守护进程每5分钟检查`agent_routing_state.json`:路由>2h未回归→告警用户收件箱。

## 领域坑

|#|坑|防复发|
|---|---|---|
|1|LLM对话无多轮上下文|前端发history数组,后端截取最近20轮|
|2|刷新丢失对话|localStorage持久化,最多100条|
|3|system prompt上下文不足|三层提示词架构:system_prompt+模板+变量注入|
|4|进程隔离被意外打破|启动时`_check_process_isolation()`校验|
|5|token爆炸|后端限制history最多20轮+模板控制max_tokens|
|6|路由协议被AI跳过|L1:persona路由门禁 L2:守护进程审计 L3:LLM system_prompt提醒|

## CHECKPOINT(修改守护进程前逐条过)
- [ ] 进程隔离:没有import主服务模块?
- [ ] Patch隔离:没有写主服务代码路径?
- [ ] LLM降级:API不可用时不崩溃?
- [ ] 心跳格式:pid/timestamp/status/uptime四字段?
- [ ] 任务队列:处理后移入processed/或failed/?
- [ ] 控制台API:新增API在路由表中注册了?
- [ ] 前端:新增数据在return中暴露了?
- [ ] 提示词配置:改了模板后prompts.json格式仍合法?

## 协作触发(命中→报回女妖 step2 重新路由)

|条件|目标领域|
|---|---|
|改前端UI/CSS/动效|狐美人|
|改治理检查脚本|夜枭|
|需更新文档/INDEX|老龟|
|改配置文件格式|穿山甲|

## 执行标准
0. **开发须用户确认**→察/析/划可径行
1. **改daemon.py**→守住KING-ISO-2+ISO-4,不破隔离
2. **改server.py API**→同步更新本SKILL的API路由表
3. **改前端**→确保return暴露+localStorage同步
4. **LLM相关**→必须有降级兜底(KING-CFG-3)
5. **改完.py**→触发自动重启服务器
6. **改提示词**→验证prompts.json格式+模板变量覆盖
7. **读文档时**→瞄前3行有无D-FORMAT标记,缺失的在回归汇报⑤列出路径,不自行压缩

## 完成协议（铁律，不可跳过）
任务完成后**必须**按序执行：
1. **写1行D格式日志**→追加到`docs/_cursor_session/YYYY-MM-DD.md`：`|HH:MM|任务摘要≤15字|智能体名|✅/⚠️|主要文件|`
2. **程序化回归**：
```
python scripts/agent/agent_router.py return
```
回归硅炁，输出小结：①改了啥 ②用户做啥 ③怎样算成 ④风险 ⑤治理标记
