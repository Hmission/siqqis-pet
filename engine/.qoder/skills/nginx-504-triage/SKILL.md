---
name: nginx-504-triage
version: "1.0.0"
description: Diagnose and fix HTTP 504 / Gateway Timeout on the 旧项目 link chain (Browser → Remote Nginx → frpc tunnel → Local Nginx → upstream). Run scripts/diagnostics/probe_504.ps1 to layer-probe L1/L2/L3/L4 and pinpoint where latency or status degrades, then apply config rules R-NGINX-REMOTE-1 / R-NGINX-LOCAL-1 / R-FRPC-1 from the SSOT, and use scripts/diagnostics/reload_after_504_fix.ps1 (admin) to one-click apply local nginx + frpc. Use when user reports 504, Gateway Timeout, agent-console 504, "Failed to load resource", 远端慢, 接口偶发卡, frpc 抖动, nginx timeout, proxy_read_timeout, 504 排查, 504 抓证, 504 闭环, 链路诊断.
D-FORMAT: v3
---

<!-- D-FORMAT:v1 | 本文档已为D格式。未标记文档应按config/governance_policy.json#doc_format压缩后标记 -->





<!-- D-FORMAT:v3 -->

# Nginx 504 Triage — 三件套：抓证 · 修复 · 闭环

> 链路：Browser → 远端 Nginx :443 → frps :7000 → frpc → 本机 Nginx :80 → upstream
> 三件套：
> - **设计 SSOT**：docs/platform/NGINX_TIMEOUT_AND_504_SSOT.md（原母仓文档未随包）
> - **操作 SOP**：docs/sop/SOP_504_DIAGNOSIS.md（原母仓文档未随包）
> - **抓证脚本**：`scripts/diagnostics/probe_504.ps1`（无副作用）
> - **修复脚本**：`scripts/diagnostics/reload_after_504_fix.ps1`（需管理员）

---

## 决策树

```
用户报：504 / Gateway Timeout / agent-console 卡
  │
  ├─ 第一步：抓证（30 秒，纯只读）
  │     powershell -ExecutionPolicy Bypass -File scripts\diagnostics\probe_504.ps1
  │     看脚本最后一行 "Diagnosis" 输出 R1/R2/R3/R4 命中哪一层
  │
  ├─ R1（远端 Nginx p95 慢 / 504）→ 改远端 nginx.conf（阿里云 BT 面板）
  │     按 SSOT §R-NGINX-REMOTE-1：
  │       proxy_connect_timeout 10s; proxy_send_timeout 60s;
  │       proxy_read_timeout 300s;  send_timeout 60s; keepalive_timeout 65s;
  │       client_max_body_size 512M;
  │
  ├─ R2（frpc 隧道抖 / TCP 断）→ 改本机 frp/frpc.toml + 重启服务
  │     按 SSOT §R-FRPC-1：
  │       transport.heartbeatInterval = 30
  │       transport.heartbeatTimeout = 90
  │       transport.poolCount = 5
  │
  ├─ R3（本机 Nginx p95 慢）→ 改本机 nginx/nginx.conf 全局 timeout
  │     按 SSOT §R-NGINX-LOCAL-1（http {} 块全局生效）
  │
  └─ R4（upstream 直连慢 :8001）→ 进 debug-recon 走应用层 · 8000 已于 2026-06-04 退役
        触发 ide/rules/debug-recon.mdc + debug-performance.mdc
```

---

## 一键自查（probe，无副作用）

不带登录态（公开页 / 302）：
```powershell
powershell -ExecutionPolicy Bypass -File scripts\diagnostics\probe_504.ps1
```

带登录态（测内页，cookie 从浏览器 DevTools 复制）：
```powershell
powershell -ExecutionPolicy Bypass -File scripts\diagnostics\probe_504.ps1 `
  -Path "/api/lab/workflows/?scope=all" `
  -Cookie "session=eyJ...; csrf=..."
```

报告自动写入 `data/diagnostics/probe_504_<ts>.json`。

输出四层：

| 层 | 含义 | 探针 URL |
|----|------|---------|
| L1_Remote_HTTPS | 远端 Nginx :443 公网入口 | `https://<远端域名><Path>` |
| L2_Remote_Frpc_80 | 远端 frps → 本机 frpc → 本机 nginx | `http://<远端主机>:9780<Path>` |
| L3_Local_Nginx_80 | 本机 Nginx :80 直连 | `http://127.0.0.1:80<Path>` |
| L4_Upstream_Direct | upstream 直连（绕过 nginx） | `http://127.0.0.1:8001<Path>` |

---

## 一键修复（local apply，需管理员）

应用本机 nginx 全局 timeout + frpc heartbeat（已落盘的 R-NGINX-LOCAL-1 / R-FRPC-1）：

```powershell
# 必须用管理员窗口，因为 nginx 主进程由 SYSTEM 起，reload 要 admin
powershell -ExecutionPolicy Bypass -File scripts\diagnostics\reload_after_504_fix.ps1
```

脚本会按顺序：
1. 检查管理员身份（非 admin 直接拒绝）
2. `nginx -t` 校验配置
3. `nginx -s reload`（失败 fallback 到 stop+start）
4. `Restart-Service 旧项目-frpc`
5. 自动跑 30 burst probe 验证 → 若全 200 / -302 即 ✓ hard close

> **远端 Nginx 不能用本脚本**——需登录阿里云 BT 面板手改（详见 SSOT §R-NGINX-REMOTE-1）。

---

## 健康基线（hard close 后 · 2026-05-20）

probe 30 burst 健康参考线（同登录态、同 Path）：

| 层 | p50 | p95 | p99 | status |
|---|---|---|---|---|
| L1_Remote_HTTPS | < 50ms | < 200ms | < 500ms | 200 / -302（已登录态/未登录态） |
| L2_Remote_Frpc_80 | < 2,000ms | < 3,000ms | < 5,000ms | 200 |
| L3_Local_Nginx_80 | < 200ms | < 300ms | < 500ms | 200 |
| L4_Upstream_Direct | < 200ms | < 300ms | < 500ms | 200 |

> 如果 probe 出来明显高于上表，先看是否 R1~R4 退化；若 L2 越界（p99 ≥ 5000ms）但 L3/L4 健康，怀疑跨网络/隧道，进 R2 路径。

---

## 安全提醒

- **probe 脚本无副作用**——任何时候可跑，不写盘以外只生成 JSON 报告
- **reload 脚本必须管理员**——非 admin 直接 abort，不会破坏现场
- **修复前必备份**：远端 nginx.conf 已备份至 `docs/operations/nginx/旧项目.world.conf.before_504_fix.<date>.bak`
- **rollback**：本机回退用 `git checkout HEAD~ -- nginx/nginx.conf frp/frpc.toml`，远端用 BT 面板还原备份
- **PowerShell 5.1 兼容**：probe 已处理 `Invoke-WebRequest -MaximumRedirection 0` 的 3xx 异常 → 转为合成 status `-302` 不当作错误

---

## 何时不要用本 skill

- 应用层 500 / 503 / 业务报错 → 走 `ide/rules/debug-recon.mdc`
- worker / pipeline 卡住 → 走 `.qoder/skills/zhuo-mu-niao/SKILL.md`
- 端口冲突 / 服务起不来 → 走 `.qoder/skills/service-restart/SKILL.md`
- 浏览器前端首屏慢但接口快 → 走 `ide/rules/perf-web-frontend.mdc`

---

## 相关资源

- **设计 SSOT**：NGINX_TIMEOUT_AND_504_SSOT.md（原母仓文档未随包）（含 R1/R2/R3/R4 强制配置规则）
- **操作 SOP**：SOP_504_DIAGNOSIS.md（原母仓文档未随包）（含已知健康基线 / FAQ）
- **端口拓扑 SSOT**：SERVICE_PORT_TOPOLOGY_SSOT.md（原母仓文档未随包）
- **路由 SSOT**：FULLSITE_ROUTING_MAP_SSOT.md（原母仓文档未随包）

## 跨仓回退声明（ADR-0393 锚 · 仅投影到非母仓时生效）

跨仓回退：`NGINX_TIMEOUT_AND_504_SSOT.md`、`SOP_504_DIAGNOSIS.md`、`SERVICE_PORT_TOPOLOGY_SSOT.md`、`FULLSITE_ROUTING_MAP_SSOT.md` 为母仓专属文档，连仓无此件（文档体系属该仓自治面，母仓不投影）；在连仓按「母仓 siqqis-mother + 仓内路径」回母仓查原文，不得视为本地断链、不得在连仓建副本。

本锚在母仓自身投影时不生效（引用本就可解析），故不削弱本仓闭包判据。
