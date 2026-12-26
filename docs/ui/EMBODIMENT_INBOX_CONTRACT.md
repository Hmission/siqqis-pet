# 具身桥 · 收件箱 / 邮件契约 v1

> 定位：硅炁桌宠 = siqqis 的具身。收件箱/邮件能力的**真源在母仓**（`siqqis_core/src/siqqis_core/services/siqqis/outbox_body.py`），
> 桌宠只做**本机回环代理 + 呈现 + 交互**，不在壳内复制第二份消息库；连不上就诚实报 `unavailable`，不报 0。
> 引入波次：W0 具身桥地基 + W1 收件箱 V1 一次成型（2026-12-23）。1.0 离线三能力（IDE 状态播报/衣橱/工坊）不受影响。

## 1. 连接与开关

| 环境变量 | 默认 | 语义 |
|---|---|---|
| `PET_EMBODIMENT` | `auto` | `off`/`0`/`false`/`disabled` → 具身桥关闭（`state=disabled`，零请求，行为=1.0）；其余 → 启用 |
| `SIQQIS_CORE_URL` | `http://127.0.0.1:8899` | 母仓 siqqis HTTP 基址（只应指向本机回环） |
| `PET_EMBODIMENT_TIMEOUT_MS` | `1500` | 单次上游请求超时 |

三态：`connected` | `unavailable`（附 `reason`：`unreachable`/`timeout`/`http_<code>`/`invalid_json`/`bad_payload`/上游 `error`）| `disabled`。
**counts 在未知/不可达时恒为 `null`，不得写成 `0`。**

## 2. 桌宠本机端点（主进程 `apps/pet/main.js`，只监听 `127.0.0.1` 随机端口）

写操作走与工坊相同的写闸门：同源 `Origin` + `Content-Type: application/json` + `x-pet-token`（`index.html` meta 注入的每进程一次性令牌）。

| 方法 | 路径 | 请求 | 响应 |
|---|---|---|---|
| GET | `/api/pet/embodiment` | — | `siqqis.pet.embodiment.v1`（见 §3） |
| GET | `/api/pet/inbox?view=inbox\|archived\|all` | `view` 缺省 `inbox`；非法 → 400 `invalid_view` | `siqqis.pet.inbox.v1`（见 §3） |
| POST | `/api/pet/inbox/ack-batch` | `{"ids": ["..."]}` | `{ok, state, reason, count}` |
| POST | `/api/pet/inbox/ack-all` | `{}` | `{ok, state, reason, count}` |
| POST | `/api/pet/inbox/restore-batch` | `{"action_ids": ["..."]}` | `{ok, state, reason, restored}` |
| GET | `/api/pet/inbox/stream` | — | SSE 透传母仓 `/api/siqqis/outbox/stream`（`data: {...}`，心跳 `{"event":"ping"}`）；上游不可达 → 502/503/504 JSON，不挂空流 |

## 3. 冻结结构

### 3.1 `siqqis.pet.embodiment.v1`

> `capabilities` 随波次扩展：W1 为 `inbox`（本文）；W2 增 `situation`（体征/治理态势，见 [EMBODIMENT_SITUATION_CONTRACT](EMBODIMENT_SITUATION_CONTRACT.md)）。顶层 `state` 语义相应放宽为「任一能力可用即 connected，全部不可用才 unavailable」。

```json
{
  "schema": "siqqis.pet.embodiment.v1",
  "generated_at": "2026-12-23T12:00:00Z",
  "mode": "auto",
  "base_url": "http://127.0.0.1:8899",
  "state": "connected",
  "reason": null,
  "capabilities": {
    "inbox": {
      "available": true,
      "reason": null,
      "counts": { "raw_unread": 9, "visible_unread": 9, "archived_unread": 0 },
      "policy_version": "0.2:...",
      "config_enabled": false,
      "config_error": ""
    }
  }
}
```

### 3.2 `siqqis.pet.inbox.v1`

```json
{
  "ok": true,
  "schema": "siqqis.pet.inbox.v1",
  "view": "inbox",
  "state": "connected",
  "reason": null,
  "items": [ { "id": "...", "source": "...", "title": "...", "body": "...", "created_at": "...", "read_at": null, "priority": "normal", "action_url": "", "triage": {} } ],
  "counts": { "raw_unread": 9, "visible_unread": 9, "archived_unread": 0 },
  "policy_version": "0.2:...",
  "config_enabled": false,
  "config_error": "",
  "source": "F:\\SIQQIS_CORE\\_hot_data\\data\\king_evolution\\outbox_to_user.json",
  "base_url": "http://127.0.0.1:8899"
}
```

失败形态：`{ok:false, state:"unavailable"|"disabled", reason, items:[], counts:null}` —— 不伪装空收件箱，不产合成计数。

### 3.3 上游契约（母仓 `outbox_body.py`，只读引用不改造）

- `GET /api/siqqis/outbox?view=inbox|archived|all` → `{ok, view, items, counts:{raw_unread,visible_unread,archived_unread}, policy_version, config_enabled, config_error, source}`
- `POST /api/siqqis/outbox/ack-batch` `{ids}` → `{ok, count}`；`POST /api/siqqis/outbox/ack-all` → `{ok, count}`；`POST /api/siqqis/outbox/restore-batch` `{batch_id, action_ids}` → `{ok, restored}`；`GET /api/siqqis/outbox/stream` SSE。
- 仅本机回环可访问（母仓 `_is_local` 判定）。

## 4. 呈现与交互（`apps/pet/public/index.html`）

- **入口**：左栏 rail「邮件」按钮（未读徽章，>99 显示 `99+`，不可达/0 时隐藏）+ 托盘「邮件（收件箱）」。消费入口显式存在。
- **面板**：粉色信纸卡片（口径搬自母仓 `human_review/web_ui/templates/_partial_king_outbox.html`）；头部状态胶囊（已连 siqqis / 未连接 siqqis / 具身模式已关闭）、顶部「全部已读」。
- **视图**：`待查看`（`view=inbox`）/ `自动归档`（`view=archived`）；三项计数行「待查看 N · 已归档 N · 总未读 N」，未知显示「计数未知（未连接）」。
- **读信**：点条目进信纸详情（标题/来源/时间/正文；正文按 marked + DOMPurify 渲染，不可用则回退纯文本）；「已读回信」置灰/隐藏于已读件。
- **写操作**：已读回信（`ack-batch`）/ 全部已读（`ack-all`）/ 恢复归档（`restore-batch`，仅 triage 有效归档件显示）；成功才刷新列表与徽章，失败显式告警不乐观假成功。
- **核心侧生产者（0.6.1 修）**：单发行包没有旧 daemon；`core_scheduler` 每周期（默认 2h）调用 `outbox_body.add_item(source="digest_scheduler", title="核心周期摘要 · <UTC日>", dedup_key="core_digest:<UTC日>")` 写入收件箱摘要（硬不变量/健康 rc/连仓脉动/知识图谱/RSI 五相位），同一日只保留最新一封；写失败记 `entry.core_digest.emitted=false` 不致命（测试隔离：自定义 `state_path` 默认不写真实 outbox，可注入 `outbox_writer`，见 `tests/test_core_digest.py`）。
- **空态**：连上但无来信显示「收件箱已连接，暂无来信。核心调度每周期会自动投递摘要。」（不报断线/不造假信）。
- **新信提醒**：首载静默（不把存量未读报成新信）；仅 `raw_unread` 上升时报「收到 N 封新信」（`notify` kind=social）并尝试播 `Curious` 动作。
- **推送**：连接态订阅本机 `/api/pet/inbox/stream`（SSE 透传），断线关闭由 15s 轮询兜底；`PET_EMBODIMENT=off` 时停止轮询。
- **归属**：`#inbox-panel` 已纳入自动点击穿透交互区、外点保持区与 Esc 关闭（先关详情再关面板）。

## 5. 验收门

| 门 | 命令 | 覆盖 |
|---|---|---|
| 桥契约单测 | `node --test test/embodiment_bridge.test.js` | 连通/不可达/500/坏 JSON/ok=false/disabled 零请求/写转发/空 ids |
| 全量静态+行为门 | `npm run verify` | 含前端死代码 lint、状态三档、工坊门、本文件与模块在册 |
| 真机具身门 | `npm run test:inbox` | 真启 Electron + mock siqqis：徽章/列表/读信/已读回写/SSE/不可达三态 |
| 生产者单测 | `python -m unittest tests.test_core_digest -q` | 摘要内容/按日 dedup/写失败诚实/测试隔离不写真实 outbox |

## 6. 回滚

- 运行期：`PET_EMBODIMENT=off` → 全部端点返回 `disabled` 且零上游请求，页面徽章隐藏、面板诚实写「具身模式已关闭」，1.0 三能力完全不变。
- 代码期：具身桥为新增模块（`apps/pet/embodiment/`）+ 独立端点段；移除不触碰 1.0 状态/衣橱/工坊路径。
