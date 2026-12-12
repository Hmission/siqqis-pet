"""生成桌宠 UI 音效（8 槽）—— 纯合成，无外部素材、无许可负担。

为什么合成而不是抓包：
  ① 二次元「可爱」的 UI 提示其实就三件事——软起音、亮音色、尾音短；合成完全可控
  ② 抓来的包要么许可要署名、要么体积大、要么风格不齐（点一下像机械键盘）
  ③ 8 个槽只要音高关系对（大调五声），听起来就是一套

换素材契约：本脚本产出的文件名 = 前端契约（public/sfx/<slot>.wav）。
拿到 BOOTH「かわいい効果音パック40種」之类更二次元的包，直接同名覆盖即可，代码不用改。

用法： python tools/gen_sfx.py [--out apps/pet/public/sfx]
"""
from __future__ import annotations

import argparse
import math
import wave
from pathlib import Path

import numpy as np

SR = 44100
PEAK = 0.5  # ≈ -6 dBFS

# 音名 → 频率（十二平均律，A4=440）
NOTES = {
    "F3": 174.61, "A3": 220.00, "C4": 261.63, "E4": 329.63, "G4": 392.00,
    "A4": 440.00, "C5": 523.25, "D5": 587.33, "E5": 659.25, "F5": 698.46,
    "G5": 783.99, "A5": 880.00, "B5": 987.77, "C6": 1046.50, "D6": 1174.66,
    "E6": 1318.51, "G6": 1567.98, "A6": 1760.00,
}


def tone(
    freq: float,
    dur: float,
    amp: float = 0.5,
    bend: float = 0.008,
    decay: float = 7.0,
    attack: float = 0.004,
    harmonics=((1, 1.0), (2, 0.30), (3, 0.10), (4, 0.035)),
) -> np.ndarray:
    """软起音 + 指数衰减的铃音；bend 给一点点上扬，听感更「俏」。"""
    n = max(1, int(SR * dur))
    t = np.arange(n) / SR
    freq_track = freq * (1.0 + bend * np.clip(t / max(dur, 1e-6), 0, 1))
    phase = 2 * np.pi * np.cumsum(freq_track) / SR
    signal = np.zeros(n, dtype=np.float64)
    for mult, gain in harmonics:
        signal += gain * np.sin(mult * phase)
    env = np.exp(-decay * t)
    a = max(1, int(attack * SR))
    env[:a] *= np.linspace(0.0, 1.0, a)
    r = max(1, int(0.012 * SR))
    env[-r:] *= np.linspace(1.0, 0.0, r)
    return amp * signal * env


def noise(dur: float, amp: float = 0.25, decay: float = 48.0) -> np.ndarray:
    """纸片/气泡的短噪声，只用来做「摩擦感」。"""
    n = max(1, int(SR * dur))
    t = np.arange(n) / SR
    rng = np.random.default_rng(7)
    return amp * rng.standard_normal(n) * np.exp(-decay * t)


def air(signal: np.ndarray, delay_ms: float = 30.0, feedback: float = 0.22) -> np.ndarray:
    """一条极短的梳状混响，让声音「有空气」，不闷。"""
    d = max(1, int(SR * delay_ms / 1000.0))
    out = np.array(signal, dtype=np.float64, copy=True)
    for i in range(d, len(out)):
        out[i] += feedback * out[i - d]
    return out


def seq(*parts: tuple[np.ndarray, float]) -> np.ndarray:
    """把 (片段, 之后静音) 依次拼起来。"""
    chunks = []
    for chunk, gap in parts:
        chunks.append(chunk)
        if gap > 0:
            chunks.append(np.zeros(int(SR * gap), dtype=np.float64))
    return np.concatenate(chunks) if chunks else np.zeros(0)


def normalize(signal: np.ndarray) -> np.ndarray:
    peak = float(np.max(np.abs(signal))) if len(signal) else 0.0
    if peak <= 1e-9:
        return signal
    return signal * (PEAK / peak)


def write_wav(path: Path, signal: np.ndarray) -> None:
    data = np.clip(normalize(signal), -1.0, 1.0)
    pcm = (data * 32767.0).astype("<i2")
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as fh:
        fh.setnchannels(1)
        fh.setsampwidth(2)
        fh.setframerate(SR)
        fh.writeframes(pcm.tobytes())


def build() -> dict[str, np.ndarray]:
    cues: dict[str, np.ndarray] = {}

    # 1) 任务进入：双音「嗒嗒」上行
    cues["task"] = air(seq(
        (tone(NOTES["E6"], 0.085, amp=0.5, decay=9), 0.05),
        (tone(NOTES["B5"], 0.10, amp=0.45, decay=8), 0.04),
    ))

    # 2) 任务完成：三音「哆啦♪」大调上行（C6-E6-G6）
    cues["done"] = air(seq(
        (tone(NOTES["C6"], 0.12, amp=0.42, decay=6), 0.015),
        (tone(NOTES["E6"], 0.12, amp=0.45, decay=6), 0.015),
        (tone(NOTES["G6"], 0.26, amp=0.5, decay=4.2), 0.06),
    ), delay_ms=38, feedback=0.26)

    # 3) 等大王确认：单音「啾」轻轻挑一下
    cues["waiting"] = air(seq(
        (tone(NOTES["A5"], 0.07, amp=0.42, decay=10, bend=0.02), 0.03),
        (tone(NOTES["D6"], 0.13, amp=0.46, decay=8, bend=0.015), 0.05),
    ))

    # 4) 告警 / 断流：两声低音下行（不刺耳，但一定听得见）
    cues["alert"] = air(seq(
        (tone(NOTES["A3"], 0.17, amp=0.55, decay=3.8, harmonics=((1, 1.0), (2, 0.45), (3, 0.2))), 0.06),
        (tone(NOTES["F3"], 0.26, amp=0.6, decay=3.2, harmonics=((1, 1.0), (2, 0.5), (3, 0.22))), 0.06),
    ), delay_ms=24, feedback=0.2)

    # 5) 新通知 / 大王消息：一颗柔铃
    cues["info"] = air(seq((tone(NOTES["D6"], 0.20, amp=0.5, decay=6.5), 0.05)))

    # 6) 来信 / 好友：气泡「啵嘤」
    cues["social"] = air(seq(
        (tone(NOTES["B5"], 0.055, amp=0.45, decay=14, bend=0.03), 0.02),
        (tone(NOTES["E6"], 0.12, amp=0.42, decay=9, bend=0.02), 0.05),
    ), delay_ms=18, feedback=0.16)

    # 7) 小宠上下线：极轻一声
    cues["system"] = air(seq((tone(NOTES["G6"], 0.055, amp=0.28, decay=16), 0.02)))

    # 8) 面板开合（默认关）：纸片「嗞」
    cues["ui"] = air(seq((noise(0.045, amp=0.22, decay=60), 0.01)), delay_ms=10, feedback=0.08)

    return cues


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="apps/pet/public/sfx")
    args = parser.parse_args()
    out = Path(args.out)
    cues = build()
    total = 0
    for name, signal in cues.items():
        path = out / f"{name}.wav"
        write_wav(path, signal)
        size = path.stat().st_size
        total += size
        ms = int(1000 * len(signal) / SR)
        print(f"{name:8s} {ms:4d}ms {size/1024:6.1f}KB  {path}")
    print(f"total {total/1024:.1f}KB -> {out.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())