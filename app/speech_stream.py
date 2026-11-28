"""流式朗读：文字一出来就同步开始念，并且保证声音连续不掐断。

两条踩坑记录
------------
1. 一开始是"等整段回复生成完 → 合成 → 播放"，中间干等 2 秒以上。
   改成按句流式后就快了，但又出现新问题 ↓
2. **按句播放会导致断断续续**：每念一句就调一次 play()，而每次 play()
   开头都要 stop() 掐掉上一条，句子之间必然出现静音缝隙。
   所以现在改成**把多句拼成一个音频连续播放**。

拼装策略：
    用两个轮换的临时文件。文件 A 在播放时，新句子合成后拼进下一次的批次，
    A 放完再合成并播放 B；首句优先，后续短句也不会一直等到全文结束。
"""

from __future__ import annotations

import io
import math
import re
import struct
import threading
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path

# 句子边界：中文句末标点 + 换行 + 英文句号
SENTENCE_END = re.compile(r"[。！？!?；;\n]+")
# 这些能断句，但更适合作为"从句"分段
SOFT_END = re.compile(r"[，,、：:…]+")

MIN_CHARS = 3       # 极短片段才攒一攒（比如单独一个"嗯。"）
SOFT_MIN = 20       # 逗号断句要攒到这个长度，避免念起来太碎
MAX_CHARS = 80      # 超过这个长度即使没标点也先念

# 口语停顿：在这些词后面加一个逗号，让 TTS 有自然的呼吸感。
# 书面文字直接喂给 TTS 会念得很平，加了停顿才像人在说话。
PAUSE_AFTER = re.compile(r"(呢|吧|啊|呀|嘛|啦|喔|哦|哈)(?=[^\s，,。！？、；：])")
# 转折词前面加停顿
PAUSE_BEFORE = re.compile(r"(?<=[^\s，,。！？、；：])(但是|不过|其实|所以|因为|然后|而且)")

# -- 停顿压缩 ---------------------------------------------------------------
# 实测：CosyVoice2 在每个标点处都停顿，句内逗号也停 0.3~0.8 秒，
# 听感就是"断着念、连不上"。而且这不是拼接造成的 ——
# 整段一次合成的停顿（11 处）比切段拼接（10 处）还多。
# 既然停顿是音频里的真实静音，唯一有效的办法是把它裁短。
PAUSE_SQUEEZE_KEEP = 0.5      # 过长的停顿保留这个比例
PAUSE_SQUEEZE_MIN = 0.10      # 至少留这么长，否则会变成抢话
PAUSE_SQUEEZE_OVER = 0.18     # 只处理超过这个长度的停顿（短的本来就自然）


def _load_pcm_simple(audio: bytes) -> tuple[list[int], int]:
    """取出单声道的 16bit 采样点。"""
    with wave.open(io.BytesIO(audio), "rb") as w:
        rate = w.getframerate()
        channels = w.getnchannels()
        width = w.getsampwidth()
        raw = w.readframes(w.getnframes())
    if width != 2:
        return [], 0
    samples = list(struct.unpack("<%dh" % (len(raw) // 2), raw))
    if channels > 1:
        samples = samples[::channels]
    return samples, rate


def squeeze_pauses(audio: bytes, keep: float = PAUSE_SQUEEZE_KEEP,
                   min_keep: float = PAUSE_SQUEEZE_MIN,
                   only_over: float = PAUSE_SQUEEZE_OVER) -> bytes:
    """把音频里过长的停顿裁短，让整句话更连贯。

    做法：按 10ms 窗口算能量，找出低于峰值 6% 的连续区间（静音），
    对超过 only_over 的静音段，从中间裁掉，只保留 keep 比例
    （不低于 min_keep），两端各留一点让过渡自然。

    失败或不需要处理时原样返回，绝不破坏音频。
    """
    if not audio or audio[:4] != b"RIFF":
        return audio
    try:
        samples, rate = _load_pcm_simple(audio)
    except Exception:
        return audio
    if not samples or rate <= 0:
        return audio

    win = max(1, int(rate * 0.01))
    levels = []
    for start in range(0, len(samples) - win, win):
        chunk = samples[start:start + win]
        levels.append(math.sqrt(sum(x * x for x in chunk) / win))
    if not levels:
        return audio
    peak = max(levels)
    if peak <= 0:
        return audio
    limit = peak * 0.06

    # 收集静音段
    runs: list[tuple[int, int]] = []
    run_start = None
    for index, level in enumerate(levels):
        if level <= limit:
            if run_start is None:
                run_start = index
        elif run_start is not None:
            runs.append((run_start, index))
            run_start = None
    if run_start is not None:
        runs.append((run_start, len(levels)))

    cuts: list[tuple[int, int]] = []
    for start_frame, end_frame in runs:
        frames = end_frame - start_frame
        duration = frames * win / rate
        if duration <= only_over:
            continue
        keep_frames = int(max(min_keep, duration * keep) * rate / win)
        drop = frames - keep_frames
        if drop <= 0:
            continue
        # 从静音段中间裁掉
        cut_start = start_frame + keep_frames // 2
        cuts.append((cut_start * win, (cut_start + drop) * win))

    if not cuts:
        return audio

    out: list[int] = []
    cursor = 0
    for cut_start, cut_end in cuts:
        if cut_start > cursor:
            out.extend(samples[cursor:cut_start])
        cursor = max(cursor, cut_end)
    if cursor < len(samples):
        out.extend(samples[cursor:])
    if not out:
        return audio

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(struct.pack("<%dh" % len(out), *out))
    return buffer.getvalue()


def humanize_for_speech(text: str) -> str:
    """把书面文字改得像口语，减少 TTS 的机械感。

    做三件小事：
      1. 语气词后补一个短停顿（"今天很累吧明天再弄" → "今天很累吧，明天再弄"）
      2. 转折词前补停顿
      3. 把连续标点压掉，避免 TTS 读出一串停顿

    注意：只在**明显缺标点**的位置补，不乱加，否则反而更假。
    """
    text = (text or "").strip()
    if not text:
        return ""
    # 语气词后加停顿（原文本就已经有标点的不会被匹配）
    text = PAUSE_AFTER.sub(r"\1，", text)
    # 转折词前加停顿
    text = PAUSE_BEFORE.sub(r"，\1", text)
    # 压掉多余逗号
    text = re.sub(r"，{2,}", "，", text)
    text = re.sub(r"(，[。！？])", r"\1", text)
    return text


def merge_wav(parts: list[bytes]) -> bytes:
    """把多个 WAV 音频拼成一个（只支持同格式 PCM）。

    流式 TTS 返回的 WAV 常把 data 块长度写成占位值（实测见过 89478480ms 这种），
    所以这里**不信头部**，直接按实际字节解析出 PCM，再重新写一个规规矩矩的头部。
    """
    frames = bytearray()
    params: tuple[int, int, int] | None = None

    for data in parts:
        if not data or data[:4] != b"RIFF":
            continue
        raw = b""
        try:
            with wave.open(io.BytesIO(data), "rb") as w:
                if params is None:
                    params = (w.getnchannels(), w.getsampwidth(), w.getframerate())
                raw = w.readframes(w.getnframes())
        except Exception:
            # 头部异常时手工解析：取 "data" 标记之后的内容
            idx = data.find(b"data")
            if idx == -1:
                continue
            raw = data[idx + 8:]
            if params is None:
                fmt = data.find(b"fmt ")
                if fmt != -1 and len(data) >= fmt + 24:
                    channels = struct.unpack_from("<H", data, fmt + 10)[0]
                    rate = struct.unpack_from("<I", data, fmt + 12)[0]
                    bits = struct.unpack_from("<H", data, fmt + 22)[0]
                    params = (channels, max(1, bits // 8), rate)
                else:
                    params = (1, 2, 24000)
        # 按实际长度裁成偶数，避免半个采样
        if len(raw) % 2:
            raw = raw[:-1]
        # 万一 wave 模块按假头部读多了，按文件实际大小兜一下
        frames += raw

    if not frames:
        return b""
    channels, width, rate = params or (1, 2, 24000)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(channels)
        out.setsampwidth(width)
        out.setframerate(rate)
        out.writeframes(bytes(frames))
    return buffer.getvalue()


@dataclass
class SentenceSplitter:
    """把流式文本切成适合朗读的片段。

    核心目标：**第一句凑齐就马上念**，不要等整段回复。
    门槛设得很低——"我在的。"（5 字）就该立刻出声；
    只有像"嗯。"这种一两字的碎片才攒到下一句一起念。
    """

    buffer: str = ""
    pending: list[str] = field(default_factory=list)

    def feed(self, text: str) -> list[str]:
        """喂入新的文字增量，返回本次可以朗读的完整片段。"""
        self.buffer += text
        ready: list[str] = []

        while True:
            match = SENTENCE_END.search(self.buffer)
            if match:
                piece = self.buffer[:match.end()].strip()
                rest = self.buffer[match.end():]
                if len(piece) < MIN_CHARS and rest:
                    break                      # 太短，等更多文字
                self.buffer = rest
                if piece:
                    ready.append(piece)
                continue

            soft = SOFT_END.search(self.buffer)
            if soft and soft.end() >= SOFT_MIN:
                piece = self.buffer[:soft.end()].strip()
                self.buffer = self.buffer[soft.end():]
                if piece:
                    ready.append(piece)
                continue

            if len(self.buffer) >= MAX_CHARS:
                piece = self.buffer[:MAX_CHARS].strip()
                self.buffer = self.buffer[MAX_CHARS:]
                if piece:
                    ready.append(piece)
                continue

            break

        return ready

    def flush(self) -> str:
        """流结束时把剩余的一起返回。"""
        rest = self.buffer.strip()
        self.buffer = ""
        return rest


def _speed_context(synth_func, scale: float):
    from contextlib import nullcontext
    engine = getattr(synth_func, "__self__", None)
    context = getattr(engine, "temporary_speed", None)
    return context(scale) if callable(context) else nullcontext()


class ContinuousSpeaker:
    """边合成边连续播放：句子之间不留缝，也不掐断上一句。

    say(句子) 只是入队；后台线程负责合成并累积拼装，
    攒够一批（或收到 finish）就写成一个 WAV 交给播放器，
    播放期间接收后面的句子，播放完成后合成下一批。
    """

    def __init__(self, synthesize_func, play_func, workdir: Path,
                 batch_chars: int = 26, on_event=None, enabled: bool = True,
                 squeeze: float = PAUSE_SQUEEZE_KEEP,
                 speed_scale: float = 1.0) -> None:
        self._synth = synthesize_func
        self._play = play_func
        self._dir = Path(workdir)
        self._batch_chars = batch_chars
        self._on_event = on_event
        self._enabled = enabled
        # 停顿压缩比例：0 表示不压缩；越小越连贯，太小会像抢话
        self._squeeze = squeeze
        # 情绪对语速的倍率（开心说快点、低落说慢点）。调用方按心情传入。
        self.speed_scale = speed_scale

        self._lock = threading.Lock()
        self._texts: list[str] = []
        self._pending_chars = 0
        self._pending_since = None
        self._finished = threading.Event()
        self._thread: threading.Thread | None = None
        self.spoken: list[str] = []
        self.errors: list[str] = []
        self._played_parts = 0
        self.first_audio_at: float | None = None

    def start(self) -> None:
        if not self._enabled or self._thread:
            return
        self._thread = threading.Thread(target=self._worker, name="speaker", daemon=True)
        self._thread.start()

    def say(self, text: str) -> None:
        text = (text or "").strip()
        if not self._enabled or not text:
            return
        with self._lock:
            if not self._texts:
                self._pending_since = time.monotonic()
            self._texts.append(text)
            self._pending_chars += len(text)

    def finish(self, wait: bool = True) -> None:
        self._finished.set()
        if wait and self._thread:
            self._thread.join(timeout=600)

    # -- 内部 -----------------------------------------------------------
    def _take(self, force: bool) -> list[str]:
        """取出待合成的句子。

        平时攒够 batch_chars 才取（减少拼接次数、保证连续）；
        但**第一段不等**——首句越早出声越好，哪怕短一点也先合成播放。
        """
        with self._lock:
            if not self._texts:
                return []
            if (force or (self._played_parts == 0 and self._pending_chars >= MIN_CHARS)
                    or self._pending_chars >= self._batch_chars
                    or (self._pending_since is not None
                        and time.monotonic() - self._pending_since >= 0.3)):
                batch = list(self._texts)
                self._texts.clear()
                self._pending_chars = 0
                self._pending_since = None
                return batch
            return []

    def _worker(self) -> None:
        index = 0
        while True:
            final = self._finished.is_set()
            batch = self._take(force=final)

            if not batch:
                if final:
                    break
                # 批次还没攒够，稍等一下再看
                self._finished.wait(0.08)
                continue

            parts: list[bytes] = []
            for text in batch:
                # 合成前做口语化：补停顿、去机械感
                text = humanize_for_speech(text) or text
                try:
                    with _speed_context(self._synth, self.speed_scale):
                        result = self._synth(text)
                except Exception as exc:
                    self.errors.append(f"{type(exc).__name__}: {exc}")
                    continue
                if result is None:
                    continue
                # synth 返回 TtsResult 对象（不是 dict），这里两种都兼容
                if isinstance(result, dict):
                    ok = bool(result.get("ok"))
                    audio = result.get("audio")
                    message = result.get("message")
                else:
                    ok = bool(getattr(result, "ok", False))
                    audio = getattr(result, "audio", None)
                    message = getattr(result, "message", "")
                if ok and audio:
                    parts.append(audio)
                    self.spoken.append(text)
                else:
                    self.errors.append(str(message or "合成失败"))
                    if self._on_event:
                        self._on_event(f"朗读失败：{message}")

            merged = merge_wav(parts) if parts else b""
            if not merged:
                if final:
                    break
                continue

            # 裁短句内的长停顿，让整句话连起来（见 squeeze_pauses 的说明）
            if self._squeeze > 0:
                merged = squeeze_pauses(merged, keep=self._squeeze)

            index += 1
            self._played_parts += 1
            target = self._dir / f"speech-part{index % 2}.wav"
            try:
                self._dir.mkdir(parents=True, exist_ok=True)
                target.write_bytes(merged)
            except OSError as exc:
                self.errors.append(f"写音频失败：{exc}")
                continue

            if self.first_audio_at is None:
                self.first_audio_at = __import__("time").time()

            try:
                ok, message = self._play(target)
                if not ok:
                    self.errors.append(str(message))
            except Exception as exc:
                self.errors.append(f"{type(exc).__name__}: {exc}")

            if final and not self._texts:
                break


if __name__ == "__main__":
    print("=== 分句器 ===")
    full = "嗯，我在的。今天过得怎么样呀？要不要聊聊你那个项目，我上次听你说进度有点赶。"
    sp = SentenceSplitter()
    for ch in full:
        for piece in sp.feed(ch):
            print(f"  可朗读 -> {piece!r}")
    rest = sp.flush()
    if rest:
        print(f"  收尾   -> {rest!r}")

    print("\n=== WAV 拼接 ===")
    parts = []
    for seconds in (0.2, 0.3, 0.15):
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(24000)
            w.writeframes(b"\x01\x00" * int(24000 * seconds))
        parts.append(buf.getvalue())
    merged = merge_wav(parts)
    with wave.open(io.BytesIO(merged), "rb") as w:
        total = w.getnframes() / w.getframerate()
        print(f"  拼接 3 段 -> {total:.2f}s（期望 0.65s），"
              f"{w.getnchannels()}ch {w.getframerate()}Hz")

    print("\n=== 拼接含假头部的 WAV（模拟流式 TTS）===")
    good = parts[0]
    fake = bytearray(good)
    # 把 data 块长度改成 0xFFFFFFF0 这种占位值
    idx = fake.find(b"data")
    struct.pack_into("<I", fake, idx + 4, 0xFFFFFFF0)
    merged2 = merge_wav([bytes(fake), parts[1]])
    with wave.open(io.BytesIO(merged2), "rb") as w:
        print(f"  假头部 + 正常 -> {w.getnframes()/w.getframerate():.2f}s（期望 0.50s）")
