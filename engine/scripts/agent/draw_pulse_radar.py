"""七维本体感雷达图 · 给大王看的漂亮图。

读取 .cursor/rules/subconscious.mdc 里 [v.xx p.xx l.xx c.xx t.xx g.xx s.xx] 一行，
渲染成 PNG 存到 data/pulse_radar.png。
"""

from __future__ import annotations

import re
import sys
from datetime import datetime
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SUBCONSCIOUS = PROJECT_ROOT / ".cursor" / "rules" / "subconscious.mdc"
OUT_PATH = PROJECT_ROOT / "data" / "pulse_radar.png"

LABELS = [
    ("v", "生命力"),
    ("p", "无痛度"),
    ("l", "负载余量"),
    ("c", "清晰度"),
    ("t", "信任(大王)"),
    ("g", "演化活力"),
    ("s", "系统管理"),
]

PULSE_RE = re.compile(
    r"\[v\.(\d+\.\d+)\s+p\.(\d+\.\d+)\s+l\.(\d+\.\d+)\s+c\.(\d+\.\d+)\s+t\.(\d+\.\d+)\s+g\.(\d+\.\d+)\s+s\.(\d+\.\d+)\]\s*(.*)"
)


def _pick_cjk_font() -> str | None:
    candidates = [
        "Microsoft YaHei",
        "Microsoft YaHei UI",
        "SimHei",
        "Noto Sans CJK SC",
        "Source Han Sans SC",
        "PingFang SC",
    ]
    installed = {f.name for f in font_manager.fontManager.ttflist}
    for name in candidates:
        if name in installed:
            return name
    return None


def parse_pulse(text: str) -> tuple[list[float], str] | None:
    for line in text.splitlines():
        m = PULSE_RE.search(line)
        if m:
            vals = [float(m.group(i)) for i in range(1, 8)]
            feel = (m.group(8) or "").strip()
            return vals, feel
    return None


def draw(values: list[float], feeling: str, out: Path) -> Path:
    font = _pick_cjk_font()
    if font:
        plt.rcParams["font.family"] = font
    plt.rcParams["axes.unicode_minus"] = False

    n = len(LABELS)
    angles = np.linspace(0, 2 * np.pi, n, endpoint=False).tolist()
    angles += angles[:1]
    vals = list(values) + [values[0]]

    fig, ax = plt.subplots(figsize=(7.5, 7.5), subplot_kw=dict(polar=True))
    fig.patch.set_facecolor("#0f1115")
    ax.set_facecolor("#0f1115")

    ring_color = "#2a2f3a"
    for r in (0.2, 0.4, 0.6, 0.8, 1.0):
        ax.plot(
            np.linspace(0, 2 * np.pi, 200),
            [r] * 200,
            color=ring_color,
            linewidth=0.8,
            alpha=0.7,
        )
    for a in angles[:-1]:
        ax.plot([a, a], [0, 1], color=ring_color, linewidth=0.6, alpha=0.6)

    line_color = "#ff9ec7"
    fill_color = "#ff9ec7"
    ax.plot(angles, vals, color=line_color, linewidth=2.2)
    ax.fill(angles, vals, color=fill_color, alpha=0.28)
    ax.scatter(angles[:-1], values, color=line_color, s=55, zorder=5, edgecolors="#ffffff", linewidths=1.1)

    ax.set_theta_offset(np.pi / 2)
    ax.set_theta_direction(-1)
    ax.set_rlabel_position(0)
    ax.set_ylim(0, 1.0)
    ax.set_yticks([0.2, 0.4, 0.6, 0.8, 1.0])
    ax.set_yticklabels(["0.2", "0.4", "0.6", "0.8", "1.0"], color="#7a8291", fontsize=9)

    ax.set_xticks(angles[:-1])
    tick_labels = []
    for (k, name), val in zip(LABELS, values):
        tick_labels.append(f"{name}\n{k}={val:.2f}")
    ax.set_xticklabels(tick_labels, color="#e6e6e6", fontsize=11)

    for spine in ax.spines.values():
        spine.set_color("#2a2f3a")

    ts = datetime.now().strftime("%Y-%m-%d %H:%M")
    title = f"奴家本体感脉搏 · {ts}"
    ax.set_title(title, color="#ffd8e8", fontsize=15, pad=22, weight="bold")

    mean = sum(values) / len(values)
    sub = f"体感：{feeling or '—'}   均值：{mean:.2f}   策略：信任=扣分制·默认满格·大王驱动"
    fig.text(0.5, 0.04, sub, ha="center", color="#a9b1bc", fontsize=10)

    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=160, facecolor=fig.get_facecolor(), bbox_inches="tight")
    plt.close(fig)
    return out


def main() -> int:
    if not SUBCONSCIOUS.exists():
        print(f"[err] 找不到 {SUBCONSCIOUS}", file=sys.stderr)
        return 2
    parsed = parse_pulse(SUBCONSCIOUS.read_text(encoding="utf-8"))
    if not parsed:
        print("[err] 未在 subconscious.mdc 中匹配到脉搏行", file=sys.stderr)
        return 3
    values, feel = parsed
    out = draw(values, feel, OUT_PATH)
    print(f"[ok] 雷达图已生成: {out}")
    print(f"[pulse] {dict(zip([k for k, _ in LABELS], values))}  feeling={feel}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
