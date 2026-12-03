"""Generate notification WAV files for the dsh-notify-chime plugin.

Additive synthesis with an exponential envelope: short, clearly audible, pleasant
tones well below clipping. 全部音效由本脚本合成，无任何外部采样素材。

目录约定：
  assets/<kind>.wav          default 套（44.1 kHz，与 1.0 起发布的音效逐字节一致）
  assets/<set>/<kind>.wav    其余预设套（22.05 kHz，体积减半；提示音听不出差别）

用法：
  python tools/make_sounds.py            # 生成全部
  python tools/make_sounds.py chime      # 只生成一套
"""

import math
import os
import struct
import sys
import wave

SR_DEFAULT = 44100
# 预设套统一 44.1 kHz：与 default 一致，避免 22.05 kHz 在 48 kHz 声卡上重采样产生启停瞬态。
SR_PRESET = 44100
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets")
# 每个音符起止的防爆斜坡（秒）：消除采样级硬切造成的爆音，同时不改音高。
EDGE = 0.004


def midi(note: float) -> float:
    """MIDI note -> frequency."""
    return 440.0 * (2.0 ** ((note - 69) / 12.0))


def render_legacy(notes, length, gain=0.42, decay=5.5, sr=SR_DEFAULT, release=0.0):
    """1.0 起的默认音效。浮点运算顺序刻意保持原样，重跑后文件哈希不变。"""
    total = int(sr * length)
    buf = [0.0] * total
    for note, start, dur, scale in notes:
        f0 = midi(note)
        i0 = int(start * sr)
        n = int(dur * sr)
        for i in range(n):
            idx = i0 + i
            if idx >= total:
                break
            t = i / sr
            env = (1.0 - math.exp(-t / 0.006)) * math.exp(-decay * t)
            if t < EDGE:
                x = t / EDGE
                env *= x * x * (3.0 - 2.0 * x)
            tail = release if release > EDGE else EDGE
            if t > dur - tail:
                x = (dur - t) / tail
                env *= x * x * (3.0 - 2.0 * x)
            phase = 2.0 * math.pi * f0 * t
            s = math.sin(phase)
            if 2.0 * f0 < sr * 0.45:
                s += 0.28 * math.sin(2.0 * phase)
            if 3.0 * f0 < sr * 0.45:
                s += 0.10 * math.sin(3.0 * phase)
            if 4.0 * f0 < sr * 0.45:
                s += 0.05 * math.sin(4.0 * phase)
            buf[idx] += s * env * scale
    return normalize(buf, gain)


def render(notes, length, gain, decay, attack, harmonics, sr, release=0.0):
    """通用合成：attack 控制起音软硬，harmonics 是各次谐波权重。"""
    total = int(sr * length)
    buf = [0.0] * total
    for note, start, dur, scale in notes:
        f0 = midi(note)
        i0 = int(start * sr)
        n = int(dur * sr)
        for i in range(n):
            idx = i0 + i
            if idx >= total:
                break
            t = i / sr
            env = (1.0 - math.exp(-t / attack)) * math.exp(-decay * t)
            if t < EDGE:
                x = t / EDGE
                env *= x * x * (3.0 - 2.0 * x)
            tail = release if release > EDGE else EDGE
            if t > dur - tail:
                x = (dur - t) / tail
                env *= x * x * (3.0 - 2.0 * x)
            phase = 2.0 * math.pi * f0 * t
            s = 0.0
            max_k = int((sr * 0.45) / f0)
            for k, weight in enumerate(harmonics, start=1):
                if k > max_k:
                    break
                if weight:
                    s += weight * math.sin(k * phase)
            buf[idx] += s * env * scale
    return normalize(buf, gain)


def normalize(buf, gain):
    peak = max((abs(v) for v in buf), default=0.0) or 1.0
    norm = gain / peak
    frames = bytearray()
    for v in buf:
        x = max(-1.0, min(1.0, v * norm))
        frames += struct.pack("<h", int(x * 32767))
    return bytes(frames)


def pad(data, sr, ms=12):
    """前后补静音：让播放器在静音中启停，避免首尾缓冲切换的爆音。"""
    silence = b"\x00\x00" * max(1, int(sr * ms / 1000))
    return silence + data + silence


def write(name, data, sr, subdir=""):
    outdir = os.path.join(OUT, subdir) if subdir else OUT
    os.makedirs(outdir, exist_ok=True)
    path = os.path.join(outdir, name)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(data)
    label = f"{subdir}/{name}" if subdir else name
    print(f"{label:28} {len(data) // 2 / sr:5.2f}s  {len(data) + 44:>7} bytes")


# ── 各套定义 ────────────────────────────────────────────────────────────────
# 语义保持一致：finished 上行、interrupted 下行、error 低频双响、question 高音催问。

SETS = {
    "default": {
        "sr": SR_DEFAULT,
        "legacy": True,
        "sounds": {
            "finished": dict(notes=[(79, 0.00, 0.30, 0.85), (84, 0.10, 0.30, 0.90), (88, 0.20, 0.30, 0.95), (91, 0.32, 0.75, 0.90)],
                             length=1.10, gain=0.42, decay=5.0, release=0.18),
            "interrupted": dict(notes=[(76, 0.00, 0.30, 1.00), (68, 0.16, 0.55, 0.95)],
                                length=0.72, gain=0.42, decay=6.0),
            "error": dict(notes=[(55, 0.00, 0.26, 1.00), (55, 0.30, 0.42, 0.85)],
                          length=0.78, gain=0.40, decay=6.5),
            "question": dict(notes=[(91, 0.00, 0.22, 0.90), (96, 0.34, 0.70, 0.90)],
                             length=1.05, gain=0.34, decay=7.0, release=0.18),
            "approval": dict(notes=[(81, 0.00, 0.20, 0.90), (88, 0.14, 0.50, 1.00)],
                             length=0.75, gain=0.40, decay=6.0),
            "plan-review": dict(notes=[(84, 0.00, 0.24, 0.90), (88, 0.14, 0.24, 0.95), (91, 0.28, 0.55, 1.00)],
                                length=0.90, gain=0.38, decay=5.5),
            "goal-blocked": dict(notes=[(48, 0.00, 0.30, 1.00), (43, 0.22, 0.55, 0.90)],
                                 length=0.85, gain=0.42, decay=5.0),
            "job-failed": dict(notes=[(72, 0.00, 0.14, 1.00), (71, 0.16, 0.30, 0.90)],
                               length=0.50, gain=0.40, decay=8.0),
        },
    },
    # 柔和：低八度、慢起音、谐波少，适合安静环境
    "soft": {
        "sr": SR_PRESET, "attack": 0.025, "harmonics": (1.0, 0.10, 0.03),
        "sounds": {
            "finished": dict(notes=[(67, 0.00, 0.34, 0.85), (72, 0.12, 0.34, 0.90), (76, 0.24, 0.34, 0.95), (79, 0.38, 0.85, 0.90)],
                             length=1.30, gain=0.30, decay=3.0, release=0.20),
            "interrupted": dict(notes=[(64, 0.00, 0.34, 1.00), (56, 0.18, 0.60, 0.95)],
                                length=0.85, gain=0.30, decay=3.6),
            "error": dict(notes=[(43, 0.00, 0.30, 1.00), (43, 0.34, 0.50, 0.85)],
                          length=0.92, gain=0.30, decay=3.8),
            "question": dict(notes=[(79, 0.00, 0.26, 0.90), (84, 0.38, 0.75, 0.90)],
                             length=1.20, gain=0.30, decay=3.2, release=0.20),
            "approval": dict(notes=[(69, 0.00, 0.30, 0.90), (76, 0.18, 0.60, 1.00)],
                             length=0.95, gain=0.30, decay=3.2),
            "plan-review": dict(notes=[(72, 0.00, 0.34, 0.90), (76, 0.18, 0.34, 0.95), (79, 0.36, 0.65, 1.00)],
                                length=1.15, gain=0.30, decay=3.0),
            "goal-blocked": dict(notes=[(40, 0.00, 0.36, 1.00), (35, 0.26, 0.60, 0.90)],
                                 length=0.95, gain=0.30, decay=3.4),
            "job-failed": dict(notes=[(64, 0.00, 0.20, 1.00), (63, 0.22, 0.40, 0.90)],
                               length=0.65, gain=0.30, decay=4.0),
        },
    },
    # 钟声：长尾、泛音密集、金属感
    "chime": {
        "sr": SR_PRESET, "attack": 0.006, "harmonics": (1.0, 0.40, 0.24, 0.14, 0.06),
        "sounds": {
            "finished": dict(notes=[(84, 0.00, 0.45, 0.90), (88, 0.12, 0.45, 0.95), (91, 0.24, 0.45, 1.00), (96, 0.38, 1.00, 0.90)],
                             length=1.60, gain=0.30, decay=2.0, release=0.22),
            "interrupted": dict(notes=[(79, 0.00, 0.50, 1.00), (72, 0.14, 0.90, 0.95)],
                                length=1.10, gain=0.30, decay=2.2),
            "error": dict(notes=[(52, 0.00, 0.50, 1.00), (52, 0.28, 0.80, 0.85)],
                          length=1.20, gain=0.30, decay=2.4),
            "question": dict(notes=[(91, 0.00, 0.35, 0.90), (96, 0.44, 1.00, 0.90)],
                             length=1.55, gain=0.30, decay=2.0, release=0.22),
            "approval": dict(notes=[(86, 0.00, 0.45, 0.90), (93, 0.16, 0.85, 1.00)],
                             length=1.20, gain=0.30, decay=2.2),
            "plan-review": dict(notes=[(84, 0.00, 0.50, 0.90), (88, 0.16, 0.50, 0.95), (91, 0.32, 0.90, 1.00)],
                                length=1.40, gain=0.30, decay=2.0),
            "goal-blocked": dict(notes=[(50, 0.00, 0.60, 1.00), (45, 0.30, 0.90, 0.90)],
                                 length=1.30, gain=0.30, decay=2.4),
            "job-failed": dict(notes=[(74, 0.00, 0.40, 1.00), (73, 0.24, 0.70, 0.90)],
                               length=1.00, gain=0.30, decay=2.6),
        },
    },
    # 复古：方波（奇次谐波）、短促、8-bit 味
    "retro": {
        "sr": SR_PRESET, "attack": 0.005, "harmonics": (1.0, 0.0, 0.30, 0.0, 0.12),
        "sounds": {
            "finished": dict(notes=[(76, 0.00, 0.10, 0.90), (79, 0.08, 0.10, 0.95), (84, 0.16, 0.10, 0.95), (88, 0.25, 0.28, 0.90)],
                             length=0.60, gain=0.34, decay=9.0, release=0.10),
            "interrupted": dict(notes=[(72, 0.00, 0.12, 1.00), (64, 0.10, 0.20, 0.95)],
                                length=0.38, gain=0.34, decay=9.0),
            "error": dict(notes=[(48, 0.00, 0.12, 1.00), (48, 0.16, 0.16, 0.85)],
                          length=0.38, gain=0.34, decay=10.0),
            "question": dict(notes=[(88, 0.00, 0.10, 0.90), (93, 0.16, 0.28, 0.90)],
                             length=0.52, gain=0.34, decay=9.0, release=0.10),
            "approval": dict(notes=[(79, 0.00, 0.10, 0.90), (84, 0.10, 0.20, 1.00)],
                             length=0.35, gain=0.34, decay=9.0),
            "plan-review": dict(notes=[(76, 0.00, 0.10, 0.90), (79, 0.09, 0.10, 0.95), (84, 0.18, 0.18, 1.00)],
                                length=0.40, gain=0.34, decay=9.0),
            "goal-blocked": dict(notes=[(48, 0.00, 0.12, 1.00), (43, 0.12, 0.20, 0.90)],
                                 length=0.36, gain=0.34, decay=9.0),
            "job-failed": dict(notes=[(72, 0.00, 0.09, 1.00), (71, 0.10, 0.16, 0.90)],
                               length=0.30, gain=0.34, decay=10.0),
        },
    },
    # 电子：极硬起音、极短衰减，像设备提示音
    "digital": {
        "sr": SR_PRESET, "attack": 0.004, "harmonics": (1.0, 0.40, 0.0, 0.10),
        "sounds": {
            "finished": dict(notes=[(81, 0.00, 0.08, 0.90), (85, 0.06, 0.08, 0.95), (88, 0.12, 0.08, 0.95), (93, 0.20, 0.22, 0.90)],
                             length=0.48, gain=0.36, decay=14.0, release=0.08),
            "interrupted": dict(notes=[(77, 0.00, 0.08, 1.00), (72, 0.07, 0.14, 0.95)],
                                length=0.28, gain=0.36, decay=14.0),
            "error": dict(notes=[(57, 0.00, 0.08, 1.00), (57, 0.12, 0.12, 0.85)],
                          length=0.30, gain=0.36, decay=16.0),
            "question": dict(notes=[(93, 0.00, 0.07, 0.90), (98, 0.14, 0.20, 0.90)],
                             length=0.42, gain=0.36, decay=14.0, release=0.08),
            "approval": dict(notes=[(83, 0.00, 0.07, 0.90), (88, 0.08, 0.14, 1.00)],
                             length=0.26, gain=0.36, decay=14.0),
            "plan-review": dict(notes=[(81, 0.00, 0.07, 0.90), (85, 0.07, 0.07, 0.95), (88, 0.14, 0.14, 1.00)],
                                length=0.32, gain=0.36, decay=14.0),
            "goal-blocked": dict(notes=[(53, 0.00, 0.08, 1.00), (48, 0.09, 0.16, 0.90)],
                                 length=0.30, gain=0.36, decay=14.0),
            "job-failed": dict(notes=[(74, 0.00, 0.06, 1.00), (73, 0.07, 0.12, 0.90)],
                               length=0.22, gain=0.36, decay=16.0),
        },
    },
    # 木质：低频、极快衰减，敲击感，不刺耳
    "wood": {
        "sr": SR_PRESET, "attack": 0.003, "harmonics": (1.0, 0.70, 0.35, 0.20),
        "sounds": {
            "finished": dict(notes=[(67, 0.00, 0.09, 0.90), (71, 0.07, 0.09, 0.95), (74, 0.14, 0.09, 0.95), (79, 0.22, 0.24, 0.90)],
                             length=0.52, gain=0.42, decay=20.0, release=0.10),
            "interrupted": dict(notes=[(64, 0.00, 0.10, 1.00), (57, 0.09, 0.16, 0.95)],
                                length=0.32, gain=0.42, decay=20.0),
            "error": dict(notes=[(45, 0.00, 0.10, 1.00), (45, 0.14, 0.12, 0.85)],
                          length=0.34, gain=0.42, decay=22.0),
            "question": dict(notes=[(79, 0.00, 0.09, 0.90), (84, 0.16, 0.24, 0.90)],
                             length=0.46, gain=0.42, decay=20.0, release=0.10),
            "approval": dict(notes=[(69, 0.00, 0.09, 0.90), (74, 0.08, 0.16, 1.00)],
                             length=0.30, gain=0.42, decay=20.0),
            "plan-review": dict(notes=[(67, 0.00, 0.09, 0.90), (71, 0.08, 0.09, 0.95), (74, 0.16, 0.14, 1.00)],
                                length=0.35, gain=0.42, decay=20.0),
            "goal-blocked": dict(notes=[(45, 0.00, 0.10, 1.00), (40, 0.10, 0.16, 0.90)],
                                 length=0.30, gain=0.42, decay=20.0),
            "job-failed": dict(notes=[(64, 0.00, 0.08, 1.00), (63, 0.09, 0.14, 0.90)],
                               length=0.26, gain=0.42, decay=20.0),
        },
    },
}


def build(set_name, spec):
    subdir = "" if set_name == "default" else set_name
    sr = spec["sr"]
    for kind, sound in spec["sounds"].items():
        release = sound.get("release", 0.0)
        if spec.get("legacy"):
            data = render_legacy(sound["notes"], sound["length"], sound["gain"], sound["decay"], sr, release)
        else:
            data = render(sound["notes"], sound["length"], sound["gain"], sound["decay"],
                          spec["attack"], spec["harmonics"], sr, release)
        write(f"{kind}.wav", pad(data, sr), sr, subdir)


def main(argv):
    wanted = [name for name in argv[1:] if name in SETS]
    unknown = [name for name in argv[1:] if name not in SETS]
    if unknown:
        print(f"unknown set: {', '.join(unknown)}（可用：{', '.join(SETS)}）")
        return 2
    for set_name in (wanted or list(SETS)):
        build(set_name, SETS[set_name])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
