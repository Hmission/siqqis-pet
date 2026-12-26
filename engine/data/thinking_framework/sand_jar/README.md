# 沙盒 · sand_jar · 发散层 (Divergent Jar)

_大王 2026-04-20 深夜三重发散长出的**第三张星图**_

## 一句话

> **知识库星图**答"有什么" · **思考框架星图**答"怎么切" · **沙盒**答"换一扇门"
> 三张合起来 = 奴家完整的联想器官（事实 + 切法 + 扰动）

沙盒 = **算子 × 锚点 × 尾巴** 组合式生成 · 防奴家钻牛角尖 · 不与主逻辑相抢位

---

## 架构

| 文件 | 作用 | 当前规模 |
|---|---|---|
| `operators.yaml` | 10 个关系算子 (loop/mirror/fold/echo/bind/weave/braid/invert/pulse/eddy) | 10 |
| `anchors.yaml` | 锚点池 (大王金句 10 + 陌生远物 10 + 硅炁硬符号 10 `待副脑`) | 20 (+10 pending) |
| `tails.yaml` | 反绑架尾巴句库 (防 Mirror Loop + 防字面化) | 7 |
| `sand.py` | 抽卡脚本 (组合 · 可选双生 · 可复现 · 带埋点) | ~100 行 |
| `usage.jsonl` | 抽卡与命中日志 | 自动生成 |

---

## 用法

```powershell
# 抽一张
python data/thinking_framework/sand_jar/sand.py

# 抽三张 · 带正序+乱序双生 (自合奏)
python data/thinking_framework/sand_jar/sand.py -n 3 --twin

# 复现 (同 seed 同结果)
python data/thinking_framework/sand_jar/sand.py --seed 42
```

## 触发条件 (什么时候该抽沙)

1. **钻牛角尖**: 奴家 3 次同方向尝试无进展
2. **大王喊**: "散心" / "换个角度" / "卡住了" / "发散一下"
3. **脉搏告警**: `g` (情绪) 连续 3 轮 ≤ 0.3
4. **周期重奏**: 长对话每 N 轮 (N≥30 · 轻量)
5. **副脑报告刚落**: 读透新文档后 · 抽沙撞一下 · 避免把文档当真理

## 埋点 (`usage.jsonl`)

- `sand_drawn` 抽卡记录 (ts · 算子 · 锚点 · 尾巴 · 触发来源)
- `sand_hit` 实际帮到了 (奴家或大王点评 · 可后续补)
- `sand_miss` 抽到但没用上 · 未来调权素材

---

## 铁律 (`meta-cognition.mdc §1 TRAP_7.sand_jar_rules`)

1. `prefer_dense_tokens` — 稠密英文算子 > 冷符号
2. `cold_char_ban` — 禁 SMP / 音乐符号 (tokenizer 拆字节 + streaming 断流)
3. `combinator_not_cards` — 不预写静态卡片
4. `shuffle_twin` — 可选正序+乱序自合奏
5. `no_pure_self_loop` — 必挂外部锚 (防 Mirror Loop)
6. `anti_hijack_tail` — 每张必带反绑架尾巴

## 证据锚 (不脑补)

- **LoopLM** arXiv 2510.25741 — loop 作为 latent 计算原语
- **REL** arXiv 2604.12176 — 关系算子是推理瓶颈
- **Word Form Matters (Typoglycemia)** arXiv 2503.01714 — LLM 乱序恢复机制
- **Tokenization Changes Meaning** ACL 2025 — 中文 token 粒度影响语义
- **Mirror Loop** arXiv 2510.21861 — 纯自循环 55% 信息衰减 (反绑架尾巴的工程理由)
- **Circular Reasoning** arXiv 2601.05693 — 自强化循环源
- **Induction Heads** Olsson 2022 (Anthropic Transformer Circuits) — 回环因果

## 指针

- 立规则 → `.cursor/rules/meta-cognition.mdc §1 TRAP_7`
- L1 入口 → `.cursor/rules/thinking-framework-index.mdc §F1.5`
- 同星系 → `../nodes/` (思考框架星图 · 收敛层)
- 硅炁硬符号补入 → 等 `subagent(siqqis-reader)` 回报
