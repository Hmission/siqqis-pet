---
name: service-restart
version: "1.0.0"
description: 专工重启服务标准流程 — Restart Intent Protocol 执行指南
---

<!-- D-FORMAT:v3 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->

﻿# Service Restart Skill - 专工重启服务标准流程

> 本 skill 是 Restart Intent Protocol 的专工执行指南。
> SSOT: ide/rules/restart-intent-protocol.mdc
> 设计：docs/adr/ADR-0090_SERVICE_RESTART_INTENT_PROTOCOL.md
> 操作：docs/sop/SERVICE_RESTART_INTENT_PROTOCOL_SOP.md

## 核心原则

**重启前写 intent，保活探针认 intent，禁裸 taskkill。**

专工需要重启 NSSM 托管的 FastAPI 服务时，优先使用 /__admin/restart 端点，而非 	askkill /F /PID 或 Stop-Process。

## 标准操作流程

### 服务端口在线时

`ash
curl -X POST http://127.0.0.1:<PORT>/__admin/restart -H "Content-Type: application/json" -d '{"agent_id":"<ID>","ttl_seconds":120}'
curl http://127.0.0.1:<PORT>/__admin/health
`

### 服务端口不通时

`python
python -c "from scripts.service.pid_registry import write_intent; write_intent(<PORT>,'restart',agent_id='<ID>')"
`

### 停服维护

`ash
curl -X POST http://127.0.0.1:<PORT>/__admin/stop -H "Content-Type: application/json" -d '{"agent_id":"<ID>"}'
`

## 禁止事项

- 	askkill /F /PID - 裸硬杀（绕开 intent）
- Stop-Process - 同上
- 
ssm restart 前不写 intent - 保活探针误判为崩溃

## 端口映射

| 服务 | 端口 | NSSM 服务名 | 启动器 | 备注 |
|------|------|-------------|---------|------|
| ~~review-server~~ | ~~8000~~ | ~~旧项目-review-server~~ | ~~start_review_server.py~~ | **已退役 2026-06-04，迁移到 8001** |
| prod-api | 8001 | 旧项目-prod-api | start_production_server.py | 主线 |
| archive-server | 8010 | 旧项目-archive-server | start_archive_server.py | 史料工坊 |
| pipeline-server | 8020 | 旧项目-pipeline-server | start_pipeline_server.py | 工厂 |
| kg-server | 8030 | 旧项目-kg-server | start_kg_server.py | 工厂 |
| creative-server | 8040 | 旧项目-creative-server | start_creative_server.py | 工厂 |
| edu-server | 8050 | 旧项目-edu-server | start_edu_server.py | 工厂 |
| **editing-server** | **8051** | **旧项目-editing-server** | start_editing_server.py | 剪辑工坊 |
| **course-server** | **8052** | **旧项目-course-server** | start_course_server.py | 课程市场 |
| **meiyu-server** | **8053** | **旧项目-meiyu-server** | start_meiyu_server.py | 美育创学 |
| **review-board-server** | **8054** | **旧项目-review-board-server** | start_review_board_server.py | 审校台 |
| **lab-server** | **8055** | **旧项目-lab-server** | start_lab_server.py | 实验室 |
| billing-server | 8060 | 旧项目-billing-server | start_billing_server.py | 工厂 |
| **dashboard-server** | **8070** | **旧项目-dashboard-server** | start_dashboard_server.py | 仪表盘 |
| **settings-server** | **8080** | **旧项目-settings-server** | start_settings_server.py | 设置中心 |
| **gov-gw-server** | **8091** | **旧项目-gov-gw-server** | start_gov_gw_server.py | 治理+网关+调度 |
| king-daemon | 8099 | -（无 NSSM） | scripts/king_daemon/* | 守护进程 |
| execution-worker | -（无端口） | 旧项目-execution-worker | scripts/execution_worker.py | 执行 worker |

> 端口 SSOT：`config/port_service_registry.json`（经 `scripts/governance/port_registry.py` 读取；`data/port_service_map.json` 已废弃） · 拓扑设计：`docs/platform/SERVICE_PORT_TOPOLOGY_SSOT.md`

## NSSM 注册红线（首次安装/迁移必读）

1. **`Application` 必须是 python.exe 绝对路径**，不可用裸 `python`：
   - ✓ `C:\Users\<user>\AppData\Local\Programs\Python\Python312\python.exe`
   - ✗ `python`（SYSTEM 身份找不到，CreateProcess() 失败 → SERVICE_EXIT_CODE=3）
   - 验证：`nssm get <svc> Application`，输出必须含完整路径
2. **`AppExit Default=Restart`** 已对齐（W6 收口）
3. **`AppEnvironmentExtra`** 建议至少包含：`PYTHONUNBUFFERED=1`、`SIQQIS_COMPANION_SERVICES=off`、`PORT=<端口>`
4. **`ObjectName=LocalSystem`**（默认即可）

排查 NSSM 启动失败的事件日志：
```powershell
Get-WinEvent -ProviderName "nssm" -MaxEvents 20 | Where-Object { $_.Message -match '<svc>' }
```
关注 Event ID 1010（启动失败）的 Message 字段，CreateProcess() 失败时会有清晰错误码。
