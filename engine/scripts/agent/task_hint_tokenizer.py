#!/usr/bin/env python3
"""task_hint_tokenizer.py — task_hint 分词·主词提取（GAP-D iter-014）

handoff_v2 GAP-D: "task_hint 分词 / 主词提取 · 当前长 query 整句进 substring 匹配必然 fallback"
    可做简单分词取 2-3 个主词 OR

handoff_v2 §5.4 D6 激活的两道门:
    门二（语义门 · 未修 · GAP-D）：task_hint 必须是 substring 能命中
    by-concept/by-file/by-module 里某个 label 的**短词**。整句进去必 fallback。

实现:
    纯规则·零LLM token
    1. 提取 task_hint 中的主词（2-4个）
    2. 主词优先级排序
    3. 提供 memory_bus / startup_memory_fetch 直接调用的接口

使用:
    python scripts/agent/task_hint_tokenizer.py "修复人审唤醒链路：review_manager新增方法"
    python scripts/agent/task_hint_tokenizer.py --report
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
# Windows 管道/PowerShell 重定向下 stdout 回落 GBK，打印 ✅/❌/🔒/↔ 等字符即 UnicodeEncodeError；
# 本脚本判成败只信退出码 → 崩溃会把全绿伪装成失败（家规先例: safe_stage.py / hook_health.py /
# check_code_norms.py）。自含导入 + 异常不抛：补保护绝不反碎宿主脚本。
try:
    import sys as _siqqis_core_guard_sys
    for _siqqis_core_guard_s in (_siqqis_core_guard_sys.stdout, _siqqis_core_guard_sys.stderr):
        if hasattr(_siqqis_core_guard_s, "reconfigure"):
            _siqqis_core_guard_s.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# ── 中文通用停用词 ─────────────────────────────────────────────────────────

STOP_WORDS_CN = {
    "的",
    "了",
    "在",
    "是",
    "我",
    "他",
    "她",
    "它",
    "这",
    "那",
    "你",
    "们",
    "和",
    "与",
    "或",
    "但",
    "不",
    "也",
    "就",
    "都",
    "很",
    "更",
    "把",
    "被",
    "从",
    "到",
    "对",
    "向",
    "以",
    "为",
    "而",
    "且",
    "及",
    "其",
    "如",
    "若",
    "让",
    "比",
    "将",
    "所",
    "要",
    "则",
    "又",
    "之",
    "中",
    "上",
    "下",
    "后",
    "前",
    "能",
    "会",
    "可",
    "已",
    "还",
    "用",
    "来",
    "去",
    "做",
    "有",
    "没",
    "该",
    "呢",
    "吧",
    "吗",
    "啊",
    "哦",
    "嗯",
    "哈",
    "哪",
    "嘛",
    "哇",
    "呀",
    "么",
    "给",
    "出",
    "进",
    "走",
    "回",
    "过",
    "发",
    "开",
    "关",
    "连",
    "并",
    "等",
    "请",
    "应",
    "使",
    "再",
    "多",
    "少",
    "只",
    "先",
    "新",
    "整",
    "各",
    "共",
    "与",
    "仅",
    "需",
    "需的",
    "是否",
    "什么",
    "怎么",
    "为什么",
    "因为",
    "所以",
    "虽然",
    "然后",
    "什么",
    "如何",
    "当前",
    "本次",
    "本",
    "个",
    "次",
    "条",
    "款",
    "项",
    "种",
    "类",
    "位",
    "名",
    "只",
    "点",
    "份",
    "进行",
    "实现",
    "完成",
    "执行",
    "处理",
    "操作",
    "管理",
    "控制",
    "修改",
    "新增",
    "修复",
    "优化",
    "改进",
    "推出",
    "移除",
    "调整",
}

# 中文分隔符
CN_SEPARATORS = re.compile(r"[，。；！？、：（）【】《》\u201c\u201d\u2018\u2019\s,;!?.:()\[\]{}<>&|/\\#]+")


def tokenize(task_hint: str, max_tokens: int = 4) -> list[str]:
    """从 task_hint 中提取主词（2-4个）。

    策略:
    1. 按分隔符分词
    2. 去停用词
    3. 去纯英文/数字/标点单字
    4. 按词长排序取 top-N
    5. 对英文CamelCase/snake_case进一步拆词
    """

    raw_tokens = CN_SEPARATORS.split(task_hint.strip())
    meaningful = []

    for t in raw_tokens:
        t = t.strip()
        if len(t) < 2:
            continue
        if t in STOP_WORDS_CN:
            continue
        # 纯数字/单字符英文跳过
        if re.match(r"^[\d\W]+$", t):
            continue

        # 英文复合词（CamelCase/snake_case/kebab-case）拆分
        if re.search(r"[a-zA-Z]", t) and len(t) > 4:
            sub_tokens = re.split(r"[_\-]", t)
            for st in sub_tokens:
                # CamelCase 拆分
                camel_parts = re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?=[A-Z]|$)", st)
                if len(camel_parts) >= 2:
                    meaningful.extend(p for p in camel_parts if len(p) >= 2 and p.lower() not in STOP_WORDS_CN)
                elif len(st) >= 2:
                    meaningful.append(st)
        else:
            meaningful.append(t)

    # 去重保持有序
    seen = set()
    unique = []
    for t in meaningful:
        t_lower = t.lower()
        if t_lower not in seen:
            seen.add(t_lower)
            unique.append(t)

    # 打分排序（长度优先 + 英文优先 > 中文优先，因 label 多为英文/CamelCase）
    def score(token: str) -> tuple:
        is_eng = 1 if re.match(r"^[a-zA-Z]", token) else 0
        # 更长的词更可能有语义区分度
        return (-is_eng, -len(token), token.lower())

    ranked = sorted(unique, key=score)

    return ranked[:max_tokens]


def tokenize_for_search(task_hint: str, max_tokens: int = 4) -> list[str]:
    """返回用于 D6 检索的搜索词（已去重、排序）。

    与 tokenize 相同但额外过滤纯英文字母长度 <2 的 token。
    """
    tokens = tokenize(task_hint, max_tokens=max(max_tokens * 2, 8))
    search_terms = []
    seen = set()
    for t in tokens:
        t_lower = t.lower()
        if t_lower in seen:
            continue
        if len(t) < 2:
            continue
        seen.add(t_lower)
        search_terms.append(t_lower)
    return search_terms[:max_tokens]


def main():
    parser = argparse.ArgumentParser(description="task_hint 分词·主词提取")
    parser.add_argument("hint", nargs="*", default=[], help="task_hint 文本")
    parser.add_argument("--report", action="store_true", help="输出演示报告")
    parser.add_argument("--json", action="store_true", help="输出JSON格式")
    args = parser.parse_args()

    if args.report:
        # 预置测试用例
        test_cases = [
            "修复人审唤醒链路：review_manager 新增 notify_canvas_review 方法直通 bridge/engine",
            "迭代引擎升级·假成长检测·upgrade空壳阻断",
            "昼节律 overnight 验证·circadian三件套接线确认",
            "REM·做梦机制·反事实模拟+情绪处理 仿生文献阅读",
            "肠脑轴架构·第二神经中枢·独立决策通道",
            "D6 性能优化·memory_graph 查询耗时优化",
            "startup_memory_fetch 渲染增强·scoring bar 友好时间",
            "党支部首次大会主题视觉设计·配色方案·徽标·排版",
        ]
        results = []
        for tc in test_cases:
            tokens = tokenize(tc)
            search = tokenize_for_search(tc)
            results.append(
                {
                    "hint": tc[:60],
                    "tokens": tokens,
                    "search_terms": search,
                }
            )

        if args.json:
            print(json.dumps(results, ensure_ascii=False, indent=2))
        else:
            for r in results:
                print(f"\n📝 {r['hint']}")
                print(f"   主词: {r['tokens']}")
                print(f"   检索: {r['search_terms']}")
        return

    hint = " ".join(args.hint) if args.hint else ""
    if not hint:
        hint = input("输入 task_hint: ").strip()
        if not hint:
            print("{}" if args.json else "空输入")
            return

    tokens = tokenize(hint)
    search = tokenize_for_search(hint)

    if args.json:
        print(json.dumps({"hint": hint, "tokens": tokens, "search_terms": search}, ensure_ascii=False))
    else:
        print(f"主词: {tokens}")
        print(f"检索: {search}")


if __name__ == "__main__":
    main()
