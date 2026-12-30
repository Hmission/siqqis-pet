# 攻性防壁 SOP（单发行包）

> 对应实现：`engine/scripts/firewall/`、`engine/siqqis_core/src/siqqis_core/firewall/`、`engine/config/firewall/`；桌宠左栏「防壁 → 攻性防壁」面板。契约见 [EMBODIMENT_HOME_GUARD_CONTRACT](../ui/EMBODIMENT_HOME_GUARD_CONTRACT.md)。

## 1. 组成

| 部件 | 作用 | 默认 |
|---|---|---|
| 边界盾 Eggshell | ASGI 中间件 + 安全头 | 影子 ON（配置隔离：种子只读 `engine/config/firewall/arsenal.yaml`，运行覆盖 `engine/data/firewall/arsenal.runtime.yaml`） |
| 探测器 detector | 本地只读扫描 → `latest_verdict.json` / `attack_log.jsonl` | `core_scheduler` 每周期 `--scan --json` |
| 攻性 7 武器 | 图谱 + 档位（teardown / deploy / deploy_full） | 出厂全关（合规锁） |
| 瓮城 / 语义守卫 / 伪装层 | 诱饵响应、动态伪装头、假漏洞诱饵页 | 随控制面热切换 |
| 敲门审计 | `stranger_attempts`（by_type / recent_events） | 始终记录 |

## 2. 控制面

- API：`GET /api/siqqis/firewall/situation`、`/api/siqqis/firewall/control/{status,confirm,apply}`（Bearer + 120s 一次性 confirm token）。
- 桌宠：左栏「防壁」→ 图谱开关 / 档位步进 / 二次确认条；写经主进程写闸门。
- 令牌：env `SIQQIS_FIREWALL_ADMIN_TOKEN` 优先，否则本机 0600 文件按需生成（不回显）。

## 3. 巡检与自检

```powershell
python engine/scripts/firewall/detector.py --scan --json
```

- 五态：configured / implemented / mounted / running / observed；`immune_learner` 未挂载，运行确认诚实为 0/7（deploy_full 后 6/7）。
- 只监听 127.0.0.1 时不宣称公网防护；外沿未接代理时标 UNKNOWN。

## 4. 变更纪律

- 默认档位/物种改动走「防壁」面板或 `control/confirm → apply`，不要手改 `arsenal.runtime.yaml` 绕过二次确认。
- 恢复出厂：面板二次确认或控制面 `reset_defaults`（种子只读不被改写）。
