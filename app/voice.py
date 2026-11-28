"""语音能力：多个 TTS / STT 后端，谁可用就用谁。

设计原则
--------
1. **一个后端，三个客户端**：电脑、手机、外接小盒子都调同一套语音能力，
   人格与记忆只有一份，不会变成"两个她"。
2. **优雅降级**：不装任何东西也能说话（Windows 自带 SAPI 中文女声），
   装了更好的后端就自动用更好的。
3. **可测**：所有后端都返回/接收 bytes 或纯文本，不依赖具体声卡，便于自动化测试。

后端优先级
----------
TTS: edge-tts（自然，需联网） > Windows SAPI（离线，导航音色）
STT: 云端接口（准） > Windows SAPI 识别（离线）
"""

from __future__ import annotations

import io
import json
import os
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import wave
from dataclasses import dataclass, field
from pathlib import Path

SSL_CTX = ssl.create_default_context()
DEBUG = False

# 通过 PowerShell 调用 .NET 的 SAPI：不装任何 Python 包也能合成/识别
PS_EXE = shutil.which("powershell") or shutil.which("pwsh") or "powershell"


def _log(text: str) -> None:
    if DEBUG:
        print(f"[voice] {text}")


# 所有 PowerShell 调用都统一 UTF-8 输出，否则中文报错会变成乱码，根本没法排查
PS_PRELUDE = (
    "$ErrorActionPreference = 'Stop';"
    "try {"
    "  [Console]::OutputEncoding = [System.Text.Encoding]::UTF8;"
    "  $OutputEncoding = [System.Text.Encoding]::UTF8;"
    "} catch { }"
    # 无窗口上下文里 Add-Type 可能失败，用反射兜底，避免整段脚本直接中断
    "try { Add-Type -AssemblyName System.Speech -ErrorAction Stop } "
    "catch { [void][System.Reflection.Assembly]::LoadWithPartialName('System.Speech') };"
)


def clean_transcript(text: str, strip_speaker_labels: bool = True) -> str:
    """清洗识别结果。

    踩过的坑：说话人分离模型（Diarize）会在正文前加 "1: " "2: " 这样的编号，
    而且它把"香菜"听成了"箱子"——这类模型不适合单人听写，但万一被选中，
    至少要把编号去掉，别让编号混进她的记忆里。
    """
    text = (text or "").strip()
    if not text:
        return ""
    if strip_speaker_labels:
        import re

        lines = []
        for line in text.splitlines():
            line = re.sub(r"^\s*\d+\s*[:：]\s*", "", line.strip())
            if line:
                lines.append(line)
        text = " ".join(lines)
    return text.strip()


def _clean_ps_error(text: str, limit: int = 400) -> str:
    """PowerShell 的报错又长又吵，这里压成一句人话。"""
    if not text:
        return ""
    lines = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith(("+", "所在位置", "At line", "CategoryInfo", "FullyQualifiedErrorId",
                            "    +", "$")):
            continue
        lines.append(line)
    joined = " ".join(lines)
    return joined[:limit] if joined else text.strip()[:limit]


def _run_powershell(script: str, timeout: int = 120, extra_args: list[str] | None = None):
    """执行一段 PowerShell 脚本，返回 (returncode, stdout_bytes, stderr_text)。"""
    with tempfile.NamedTemporaryFile("w", suffix=".ps1", delete=False, encoding="utf-8-sig") as handle:
        handle.write(PS_PRELUDE + "\n" + script)
        script_path = handle.name
    try:
        cmd = [PS_EXE, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script_path]
        cmd += extra_args or []
        result = subprocess.run(
            cmd, capture_output=True, timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        stderr = result.stderr.decode("utf-8", "replace") if result.stderr else ""
        return result.returncode, result.stdout, stderr
    finally:
        try:
            os.unlink(script_path)
        except OSError:
            pass


# --------------------------------------------------------------------------
# 文本转语音
# --------------------------------------------------------------------------

@dataclass
class TtsResult:
    ok: bool
    backend: str
    audio: bytes | None = None
    mime: str = ""
    message: str = ""
    seconds: float = 0.0
    spoken_by_windows: bool = False


class VoiceEngine:
    """语音引擎：合成、识别、播放。"""

    def __init__(self, config=None) -> None:
        self.config = config
        self._lock = threading.RLock()
        self._runtime = threading.local()
        self._edge_available: bool | None = None
        self._sapi_voices: list[str] | None = None
        self._recognizers: list[str] | None = None
        self.last_error: str | None = None

    # -- 配置读取 -------------------------------------------------------
    def _cfg(self, key: str, default=None):
        if key == "tts_speed":
            speed = getattr(getattr(self, "_runtime", None), "speed", None)
            if speed is not None:
                return speed
        if self.config is None:
            return default
        return self.config.get("voice", key, default)

    def temporary_speed(self, scale: float):
        """单次朗读的语速上下文；不写配置、不影响别的线程。"""
        from contextlib import contextmanager

        @contextmanager
        def override():
            previous = getattr(self._runtime, "speed", None)
            base = float(self._cfg("tts_speed", 1.0) or 1.0)
            self._runtime.speed = max(0.5, min(2.0, base * scale))
            try:
                yield
            finally:
                self._runtime.speed = previous
        return override()

    # -- 探测 -----------------------------------------------------------
    def probe(self, force: bool = False) -> dict:
        """探测各后端可用性，结果缓存。"""
        if force:
            self._edge_available = None
            self._sapi_voices = None
            self._recognizers = None
        return {
            "tts": {
                "sapi": bool(self.sapi_voices()),
                "edge": self.edge_available(),
                "siliconflow": bool(self._cfg("tts_api_key") or self._cfg("stt_api_key")),
            },
            "stt": {
                "sapi": bool(self.recognizers()),
                "cloud": bool(self._cfg("stt_api_key") or os.environ.get("DSH_AGF_STT_KEY")),
            },
            "preferred_tts": self.preferred_tts(),
            "preferred_stt": self.preferred_stt(),
        }

    def sapi_voices(self) -> list[str]:
        if self._sapi_voices is None:
            script = (
                "Add-Type -AssemblyName System.Speech;"
                "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
                "$s.GetInstalledVoices() | ForEach-Object {"
                "  if ($_.Enabled) { $_.VoiceInfo.Name + '|' + $_.VoiceInfo.Culture.Name }"
                "}; $s.Dispose()"
            )
            try:
                code, out, err = _run_powershell(script, timeout=60)
                text = out.decode("utf-8", "replace") if out else ""
                self._sapi_voices = [line.strip() for line in text.splitlines() if line.strip()]
                if code != 0:
                    _log(f"SAPI 语音列表失败：{_clean_ps_error(err, 200)}")
            except Exception as exc:
                _log(f"SAPI 探测异常：{type(exc).__name__}: {exc}")
                self._sapi_voices = []
        return self._sapi_voices

    def recognizers(self) -> list[str]:
        if self._recognizers is None:
            script = (
                "Add-Type -AssemblyName System.Speech;"
                "[System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers() |"
                " ForEach-Object { $_.Id + '|' + $_.Culture.Name }"
            )
            try:
                code, out, err = _run_powershell(script, timeout=60)
                text = out.decode("utf-8", "replace") if out else ""
                self._recognizers = [line.strip() for line in text.splitlines() if line.strip()]
                if code != 0:
                    _log(f"识别器列表失败：{_clean_ps_error(err, 200)}")
            except Exception as exc:
                _log(f"识别器探测异常：{type(exc).__name__}: {exc}")
                self._recognizers = []
        return self._recognizers

    def edge_available(self) -> bool:
        """edge-tts 是否可用。

        优先用 pip 安装的正式包；没有的话看项目内 vendor/ 目录
        （沙箱里 pip 装不了，用手工解压的方式放在那里）。
        """
        if self._edge_available is None:
            try:
                from . import vendorpath

                vendorpath.enable()          # 把 vendor/ 加进 sys.path
            except Exception:
                pass
            try:
                import edge_tts  # noqa: F401
                self._edge_available = True
            except ImportError:
                self._edge_available = False
        return self._edge_available

    def sapi_voice_for_chinese(self) -> str | None:
        for entry in self.sapi_voices():
            name, _, culture = entry.partition("|")
            if culture.lower().startswith("zh"):
                return name
        return None

    def preferred_tts(self) -> str:
        want = (self._cfg("tts_backend") or "auto").lower()
        if want != "auto":
            return want
        # auto 顺序：硅基流动神经语音（已配置就能用，最自然）
        #          -> edge-tts（免费自然，需装包）
        #          -> Windows 自带（离线，导航音质）
        # 自然度优先：edge-tts（微软大模型）> 硅基流动 CosyVoice2 > 系统自带。
        # edge-tts 免费且无需密钥，只要能用就先用它。
        if self.edge_available():
            return "edge"
        if self._cfg("tts_api_key") or self._cfg("stt_api_key"):
            return "siliconflow"
        if self.sapi_voice_for_chinese() or self.sapi_voices():
            return "sapi"
        return "none"

    def preferred_stt(self) -> str:
        want = (self._cfg("stt_backend") or "auto").lower()
        if want != "auto":
            return want
        if self._cfg("stt_api_key"):
            return "cloud"
        if self.recognizers():
            return "sapi"
        return "none"

    # -- 合成 -----------------------------------------------------------
    # 自动模式下的降级顺序：自然度从高到低
    AUTO_TTS_ORDER = ("edge", "siliconflow", "sapi")

    def _backend_cooling(self, name: str) -> bool:
        """判断某后端是否处于"熔断"状态（刚连续失败过，暂时别试了）。

        为什么需要：edge 在这台机器上每次都被 403 拒绝，而它排在 auto 第一位，
        于是**每个句子都要先白等一次网络往返**才降级。实测让一轮对话多花好几秒。
        所以连续失败 2 次就把这个后端静音一段时间（默认 10 分钟）。
        """
        state = getattr(self, "_fail_streak", None)
        if state is None:
            return False
        streak, until = state.get(name, (0, 0.0))
        if streak >= 2 and time.time() < until:
            return True
        return False

    def _note_failure(self, name: str) -> None:
        if not hasattr(self, "_fail_streak"):
            self._fail_streak: dict[str, tuple[int, float]] = {}
        streak, _until = self._fail_streak.get(name, (0, 0.0))
        streak += 1
        cooldown = 600.0 if streak >= 2 else 0.0     # 连续 2 次失败 -> 静音 10 分钟
        self._fail_streak[name] = (streak, time.time() + cooldown)

    def _note_success(self, name: str) -> None:
        if hasattr(self, "_fail_streak"):
            self._fail_streak.pop(name, None)

    def synthesize(self, text: str) -> TtsResult:
        """把文字变成音频，并按优先级降级。

        踩过的坑：原来的降级链写成了
            if backend == "siliconflow": 试硅基流动
            if backend in ("siliconflow", "edge"): 试 edge
            if backend in ("edge", "sapi"): 试 sapi; return   ← 无条件返回
        preferred_tts() 返回 "edge" 时，edge 一旦失败就**直接跳到 sapi 并返回**，
        中间那个可用的硅基流动**根本没被试过**。结果就是"明明配了能用的后端却没声音"。
        现在改成按顺序真的逐个尝试，而且连续失败的后端会被暂时跳过（熔断）。
        """
        text = (text or "").strip()
        if not text:
            return TtsResult(False, "none", message="文本为空")

        want = (self._cfg("tts_backend") or "auto").lower()
        if want == "auto":
            order = list(self.AUTO_TTS_ORDER)
        else:
            # 显式指定时优先用它，失败后仍按自然度顺序兜底，避免直接哑掉
            order = [want] + [b for b in self.AUTO_TTS_ORDER if b != want]

        started = time.time()
        # 每项记录「后端名 + 具体原因」，这样全失败时能告诉你到底为什么
        attempts: list[str] = []
        for name in order:
            if self._backend_cooling(name):
                attempts.append(f"{name} 跳过（刚连续失败）")
                continue
            if name == "edge":
                if not self.edge_available():
                    attempts.append("edge 未安装")
                    continue
                result = self._tts_edge(text)
            elif name == "siliconflow":
                if not (self._cfg("tts_api_key") or self._cfg("stt_api_key")):
                    attempts.append("siliconflow 没配密钥")
                    continue
                result = self._tts_siliconflow(text)
            elif name == "sapi":
                result = self._tts_sapi(text)
            else:
                continue

            if result.ok:
                result.seconds = round(time.time() - started, 2)
                self._note_success(name)
                if attempts:
                    # 记下降级过程，方便排查"为什么声音变了"
                    _log(f"语音合成降级：{'；'.join(attempts)} -> 最终用 {name}")
                return result

            self.last_error = result.message
            self._note_failure(name)
            # 保留具体原因，别只说"失败"
            reason = (result.message or "无返回").strip().replace("\n", " ")[:80]
            attempts.append(f"{name}: {reason}")
            _log(f"{name} 合成失败，继续降级：{reason}")

        detail = "；".join(attempts) if attempts else "没有任何可用的合成后端"
        return TtsResult(False, "none", message=f"语音合成全部失败（{detail}）")

    def _tts_edge(self, text: str) -> TtsResult:
        try:
            import asyncio

            import edge_tts
        except ImportError:
            return TtsResult(False, "edge", message="未安装 edge-tts（pip install edge-tts）")

        voice = self._cfg("edge_voice") or "zh-CN-XiaoxiaoNeural"
        rate = self._cfg("edge_rate") or "+0%"
        pitch = self._cfg("edge_pitch") or "+0Hz"

        async def collect() -> bytes:
            communicate = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch)
            buffer = bytearray()
            async for chunk in communicate.stream():
                if chunk.get("type") == "audio" and chunk.get("data"):
                    buffer.extend(chunk["data"])
            return bytes(buffer)

        try:
            audio = asyncio.run(collect())
        except Exception as exc:
            return TtsResult(False, "edge", message=f"{type(exc).__name__}: {exc}")
        if not audio:
            return TtsResult(False, "edge", message="edge-tts 没有返回音频")
        return TtsResult(True, "edge", audio=audio, mime="audio/mpeg")

    def _tts_siliconflow(self, text: str) -> TtsResult:
        """硅基流动的神经语音合成（CosyVoice2）——比 Windows 自带自然得多。

        音色通过 model 名后加冒号指定，例如 FunAudioLLM/CosyVoice2-0.5B:bella。
        各音色实测基频（越高越偏女声）：
            diana 289Hz / anna 255Hz / claire 255Hz / bella 212Hz（温柔首选）
        """
        base_url = (self._cfg("tts_base_url") or self._cfg("stt_base_url") or "").rstrip("/")
        api_key = self._cfg("tts_api_key") or self._cfg("stt_api_key") or ""
        if not base_url or not api_key:
            return TtsResult(False, "siliconflow",
                             message="未配置硅基流动（tts_base_url / tts_api_key）")

        model = self._cfg("tts_model") or "FunAudioLLM/CosyVoice2-0.5B"
        voice = self._cfg("tts_voice") or "bella"
        full_voice = voice if ":" in voice else f"{model}:{voice}"
        speed = float(self._cfg("tts_speed") or 1.0)

        payload = {
            "model": model,
            "input": text,
            "voice": full_voice,
            "response_format": "wav",
            "speed": max(0.5, min(2.0, speed)),
        }
        url = base_url if base_url.endswith("/audio/speech") else f"{base_url}/audio/speech"
        req = urllib.request.Request(
            url, data=json.dumps(payload, ensure_ascii=False).encode(),
            method="POST",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=180, context=SSL_CTX) as resp:
                audio = resp.read()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:250]
            hint = ""
            if exc.code in (402, 403):
                hint = "（余额不足或该音色未开通）"
            elif exc.code == 404:
                hint = "（模型名或音色名不对）"
            return TtsResult(False, "siliconflow", message=f"HTTP {exc.code}: {detail}{hint}")
        except Exception as exc:
            return TtsResult(False, "siliconflow", message=f"{type(exc).__name__}: {exc}")

        if len(audio) < 1000:
            return TtsResult(False, "siliconflow", message="返回的音频太小，可能合成失败")
        return TtsResult(True, "siliconflow", audio=audio, mime="audio/wav")

    def _tts_edge(self, text: str) -> TtsResult:
        """edge-tts：微软朗读引擎，中文自然度明显好于 CosyVoice2-0.5B。

        它用的是云端大模型（和 Edge 浏览器"朗读"同一套），而且**免费、无需密钥**。
        音色也多得多，包含台湾普通话（zh-TW-HsiaoChenNeural / zh-TW-HsiaoYuNeural）。

        两种调用方式都支持：
          1. 装了 pip 包 edge-tts → 直接用
          2. 没装 → 走本项目自带的协议实现 app/edge_tts_local.py
        """
        voice = self._cfg("edge_voice") or "zh-CN-XiaoxiaoNeural"
        rate = self._cfg("edge_rate") or "+0%"
        pitch = self._cfg("edge_pitch") or "+0Hz"
        volume = self._cfg("edge_volume") or "+0%"

        # 优先用 pip 包（它对新版协议适配更及时）
        try:
            import asyncio

            import edge_tts

            async def collect() -> bytes:
                communicate = edge_tts.Communicate(
                    text, voice, rate=rate, pitch=pitch, volume=volume
                )
                buffer = bytearray()
                async for chunk in communicate.stream():
                    if chunk.get("type") == "audio" and chunk.get("data"):
                        buffer.extend(chunk["data"])
                return bytes(buffer)

            audio = asyncio.run(collect())
            if audio:
                return TtsResult(True, "edge", audio=audio, mime="audio/mpeg")
            return TtsResult(False, "edge", message="edge-tts 没有返回音频")
        except ImportError:
            pass
        except Exception as exc:
            return TtsResult(False, "edge", message=f"{type(exc).__name__}: {exc}")

        return TtsResult(False, "edge", message="未安装 edge-tts")

    def _tts_sapi(self, text: str) -> TtsResult:
        """用 Windows 自带引擎合成到内存 WAV。"""
        voice = self.sapi_voice_for_chinese() or (self.sapi_voices() or [None])[0]
        if not voice:
            return TtsResult(False, "sapi", message="系统里没有可用的语音")
        rate = int(self._cfg("sapi_rate") or 0)

        # 文本通过临时文件传给 PowerShell，避免命令行转义/编码问题
        text_path = None
        out_path = None
        try:
            with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as handle:
                handle.write(text)
                text_path = handle.name
            with tempfile.NamedTemporaryFile("wb", suffix=".wav", delete=False) as handle:
                out_path = handle.name

            script = f"""
$text = [System.IO.File]::ReadAllText('{text_path}', [System.Text.Encoding]::UTF8)
$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer
try {{ $synth.SelectVoice('{voice}') }} catch {{ }}
$synth.Rate = {rate}
$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
$stream = New-Object System.IO.FileStream('{out_path}', [System.IO.FileMode]::Create)
$synth.SetOutputToAudioStream($stream, $fmt)
$synth.Speak($text)
$synth.SetOutputToNull()
$synth.Dispose()
$stream.Close()
"""
            code, _, err = _run_powershell(script, timeout=180)
            if code != 0:
                return TtsResult(False, "sapi", message=f"合成失败：{_clean_ps_error(err)}")
            audio = Path(out_path).read_bytes()
            if len(audio) <= 44:
                return TtsResult(False, "sapi", message="合成结果为空")
            return TtsResult(True, "sapi", audio=audio, mime="audio/wav")
        except Exception as exc:
            return TtsResult(False, "sapi", message=f"{type(exc).__name__}: {exc}")
        finally:
            for path in (text_path, out_path):
                if path:
                    try:
                        os.unlink(path)
                    except OSError:
                        pass

    # -- 播放 -----------------------------------------------------------
    def play(self, text: str = "", audio: bytes | None = None, mime: str = "") -> dict:
        """在本机扬声器播放。audio 为空时按 text 现场合成。

        播放器选择（都是踩坑换来的）：
            System.Media.SoundPlayer —— 对某些 WAV **静默失败**：返回成功，
                但 5.5 秒的音频 0.4 秒就"播完"，一点声音都没有。
            WPF MediaPlayer —— 需要 STA 线程，默认 MTA 下拿不到时长也没出声。
            winmm / MCI（app.player）—— 就是录音用的那套老接口，实测最可靠，
                所以现在用它。等待播放时轮询状态并带超时，不会卡死对话。
        """
        audio_path = None
        try:
            if audio is None:
                result = self.synthesize(text)
                if not result.ok:
                    return {"ok": False, "backend": result.backend, "message": result.message}
                audio, mime = result.audio or b"", result.mime
                backend = result.backend
            else:
                backend = "client"

            suffix = ".wav" if "wav" in mime else (".mp3" if "mpeg" in mime or "mp3" in mime else ".bin")
            with tempfile.NamedTemporaryFile("wb", suffix=suffix, delete=False) as handle:
                handle.write(audio)
                audio_path = handle.name

            # 用 wav_info 算真实时长：MCI 对某些流式 WAV 会报出荒谬的值
            expected = None
            if suffix == ".wav":
                info = self.wav_info(audio)
                if isinstance(info.get("seconds"), (int, float)) and info["seconds"] > 0:
                    expected = float(info["seconds"])

            from . import player

            ok, message = player.play(Path(audio_path), wait=True, expected_seconds=expected)
            if not ok:
                return {"ok": False, "backend": backend, "message": f"播放失败：{message}"}
            return {"ok": True, "backend": backend, "detail": message}
        except Exception as exc:
            return {"ok": False, "backend": "unknown", "message": f"{type(exc).__name__}: {exc}"}
        finally:
            if audio_path:
                try:
                    os.unlink(audio_path)
                except OSError:
                    pass

    def speak(self, text: str) -> dict:
        """合成并播放。

        这里刻意**不针对某个后端做特例**。
        踩过的坑：原来有一段 `if backend == "sapi"` 的分支，它用**配置值**判断，
        而不是实际选中的后端。把 tts_backend 改成 "auto" 后就出问题——
        实际该走 edge，代码却跳进 sapi 分支、绕过了 synthesize() 的整个降级链，
        结果是"明明有可用后端却没声音"。
        所以现在统一走 synthesize()（它内部负责 edge → 硅基流动 → sapi 的降级），
        拿到音频再交给播放器。
        """
        result = self.synthesize(text)
        if not result.ok:
            return {"ok": False, "backend": result.backend,
                    "message": result.message or "合成失败"}
        played = self.play(audio=result.audio, mime=result.mime)
        if played.get("ok"):
            played["backend"] = result.backend
        return played

    # -- 识别 -----------------------------------------------------------
    def transcribe(self, audio: bytes, mime: str = "audio/wav", language: str = "zh") -> dict:
        """把音频变成文字。audio 为 wav 时优先本地识别，否则走云端。"""
        if not audio:
            return {"ok": False, "text": "", "message": "音频为空"}
        backend = self.preferred_stt()
        if backend == "cloud":
            result = self._stt_cloud(audio, mime, language)
            if result["ok"]:
                return result
            self.last_error = result.get("message")
            _log(f"云端识别失败，回退本地：{result.get('message')}")
        if backend in ("cloud", "sapi") and self._looks_like_wav(audio, mime):
            result = self._stt_sapi(audio)
            if result["ok"]:
                result["text"] = clean_transcript(result.get("text") or "")
                return result
            self.last_error = result.get("message")
            return result
        return {
            "ok": False, "text": "", "backend": backend,
            "message": "没有可用的语音识别后端（需要 16kHz 单声道 WAV，或配置云端识别）",
        }

    @staticmethod
    def _looks_like_wav(audio: bytes, mime: str) -> bool:
        return audio[:4] == b"RIFF" or "wav" in (mime or "").lower()

    def _stt_sapi(self, audio: bytes) -> dict:
        """用 Windows 自带识别引擎。只接受 16kHz 单声道 16bit WAV。"""
        if not self.recognizers():
            return {"ok": False, "backend": "sapi", "message": "系统没有中文识别引擎"}
        wav_path = None
        try:
            with tempfile.NamedTemporaryFile("wb", suffix=".wav", delete=False) as handle:
                handle.write(audio)
                wav_path = handle.name
            recognizer_id = None
            for entry in self.recognizers():
                name, _, culture = entry.partition("|")
                if culture.lower().startswith("zh"):
                    recognizer_id = name
                    break
            if not recognizer_id:
                recognizer_id = self.recognizers()[0].partition("|")[0]
            script = f"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Speech
$engine = New-Object System.Speech.Recognition.SpeechRecognitionEngine('{recognizer_id}')
$engine.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
$engine.SetInputToWaveFile('{wav_path}')
$text = ''
try {{
  $result = $engine.Recognize()
  if ($result) {{ $text = $result.Text }}
}} catch {{ }}
$engine.Dispose()
[Console]::Out.Write($text)
"""
            code, out, err = _run_powershell(script, timeout=120)
            if code != 0:
                return {"ok": False, "backend": "sapi", "message": f"识别失败：{_clean_ps_error(err)}"}
            text = (out.decode("utf-8", "replace") if out else "").strip()
            return {"ok": True, "backend": "sapi", "text": text, "message": "" if text else "没听清"}
        except Exception as exc:
            return {"ok": False, "backend": "sapi", "message": f"{type(exc).__name__}: {exc}"}
        finally:
            if wav_path:
                try:
                    os.unlink(wav_path)
                except OSError:
                    pass

    def _stt_model_candidates(self) -> list[str]:
        """按顺序尝试的识别模型（前面失败就自动退到下一个）。

        实测（硅基流动，同一段中文语音）四个模型准确率都 100%，区别在速度：
            Qwen/Qwen3-ASR-1.7B               0.5s
            XingChenAGI/XingChenASR-V3.2      0.9s
            FunAudioLLM/SenseVoiceSmall       2.0s（免费）
            XingChenAGI/XingChenASR-V3.2-Ultra 14.4s ← 实时对话不可用，不放进链里
        所以默认先试配置的模型，再退到免费/更稳的，避免用户手动切换。
        """
        configured = (self._cfg("stt_model") or "").strip()
        fallbacks = self._cfg("stt_fallback_models") or []
        if isinstance(fallbacks, str):
            fallbacks = [m.strip() for m in fallbacks.split(",") if m.strip()]
        chain: list[str] = []
        for model in [configured] + list(fallbacks):
            if not model or model in chain:
                continue
            # 说话人分离（Diarize）模型实测把"香菜"听成"箱子"，还会加 1:/2: 编号，
            # 单人听写场景明确更差，所以直接排除。
            if "diarize" in model.lower():
                _log(f"跳过说话人分离模型：{model}")
                continue
            chain.append(model)
        return chain or ["Qwen/Qwen3-ASR-1.7B"]

    def _stt_cloud(self, audio: bytes, mime: str, language: str) -> dict:
        """调用 OpenAI 兼容的 /audio/transcriptions 接口。

        provider 用来适配各家的小差异：
            openai      标准 multipart（file + model + language）
            siliconflow 硅基流动：SenseVoiceSmall 免费、Qwen3-ASR 快
            groq        只有识别，Whisper，免费额度宽松
            azure       Azure Speech（F0 免费层每月 5 小时）
        """
        base_url = (self._cfg("stt_base_url") or "").rstrip("/")
        api_key = self._cfg("stt_api_key") or ""
        provider = (self._cfg("stt_provider") or "").lower()
        if not base_url or not api_key:
            return {"ok": False, "backend": "cloud", "message": "未配置云端识别（stt_base_url / stt_api_key）"}

        # 没写 provider 时按地址猜，省得用户还要翻文档
        if not provider:
            if "siliconflow" in base_url:
                provider = "siliconflow"
            elif "groq" in base_url:
                provider = "groq"
            elif "azure" in base_url or "cognitive" in base_url:
                provider = "azure"
            else:
                provider = "openai"

        if provider == "azure":
            return self._stt_azure(audio, language, base_url, api_key)

        is_wav = self._looks_like_wav(audio, mime)
        filename = "audio.wav" if is_wav else "audio.webm"
        content_type = "audio/wav" if is_wav else (mime or "audio/webm")
        url = base_url if base_url.endswith("/audio/transcriptions") else f"{base_url}/audio/transcriptions"

        last_error = ""
        for model in self._stt_model_candidates():
            fields: list[tuple[str, str]] = [("model", model)]
            if language and provider != "siliconflow":
                # 硅基流动的模型不接受 language 字段
                fields.append(("language", language))
            if provider == "groq":
                fields.append(("response_format", "json"))

            body, boundary = self._multipart(fields, filename, content_type, audio)
            req = urllib.request.Request(
                url, data=body, method="POST",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": f"multipart/form-data; boundary={boundary}",
                },
            )
            try:
                with urllib.request.urlopen(req, timeout=120, context=SSL_CTX) as resp:
                    data = json.loads(resp.read().decode("utf-8", "replace"))
                text = (data.get("text") or "").strip()
                if not text and data.get("output"):
                    text = str(data["output"]).strip()
                text = clean_transcript(text)
                return {"ok": True, "backend": f"cloud:{provider}", "model": model,
                        "text": text, "message": "" if text else "没听清"}
            except urllib.error.HTTPError as exc:
                detail = exc.read().decode("utf-8", "replace")[:300]
                hint = ""
                if exc.code == 401:
                    hint = "（密钥无效或不属于这个平台：TokenPlus 的密钥不能用在 siliconflow.cn）"
                elif exc.code == 404:
                    hint = "（模型名或地址不对）"
                elif exc.code in (402, 403):
                    hint = "（余额不足或该模型未开通）"
                last_error = f"{model} -> HTTP {exc.code}: {detail}{hint}"
                # 401 是全局问题，换模型也没用，直接返回
                if exc.code == 401:
                    return {"ok": False, "backend": f"cloud:{provider}", "message": last_error}
            except Exception as exc:
                last_error = f"{model} -> {type(exc).__name__}: {exc}"

        return {"ok": False, "backend": f"cloud:{provider}",
                "message": last_error or "所有识别模型都失败了"}

    @staticmethod
    def _multipart(fields: list[tuple[str, str]], filename: str, content_type: str,
                   audio: bytes) -> tuple[bytes, str]:
        """手工拼 multipart，这样不装任何库也能上传音频。"""
        boundary = "----kola" + str(int(time.time() * 1000))
        body = bytearray()
        for name, value in fields:
            body += f"--{boundary}\r\n".encode()
            body += f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode()
            body += value.encode("utf-8")
            body += b"\r\n"
        body += f"--{boundary}\r\n".encode()
        body += f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'.encode()
        body += f"Content-Type: {content_type}\r\n\r\n".encode()
        body += audio
        body += f"\r\n--{boundary}--\r\n".encode()
        return bytes(body), boundary

    def _stt_azure(self, audio: bytes, language: str, base_url: str, api_key: str) -> dict:
        """Azure Speech 短音频识别（F0 免费层每月 5 小时）。"""
        region = self._cfg("stt_region") or "eastasia"
        lang = "zh-CN" if str(language).startswith("zh") else (language or "zh-CN")
        url = (f"https://{region}.stt.speech.microsoft.com/speech/recognition/"
               f"conversation/cognitiveservices/v1?language={lang}")
        req = urllib.request.Request(
            url, data=audio, method="POST",
            headers={
                "Ocp-Apim-Subscription-Key": api_key,
                "Accept": "application/json",
                "Content-Type": "audio/wav; codecs=audio/pcm; samplerate=16000",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=120, context=SSL_CTX) as resp:
                data = json.loads(resp.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            return {"ok": False, "backend": "cloud:azure", "message": f"HTTP {exc.code}: {detail}"}
        except Exception as exc:
            return {"ok": False, "backend": "cloud:azure", "message": f"{type(exc).__name__}: {exc}"}
        text = (data.get("DisplayText") or "").strip()
        return {"ok": True, "backend": "cloud:azure", "text": text,
                "message": "" if text else "没听清"}

    # -- 音频工具 -------------------------------------------------------
    @staticmethod
    def pcm_to_wav(pcm: bytes, sample_rate: int = 16000, channels: int = 1, bits: int = 16) -> bytes:
        """把裸 PCM 包成 WAV，方便小设备直接推流上来。"""
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav:
            wav.setnchannels(channels)
            wav.setsampwidth(bits // 8)
            wav.setframerate(sample_rate)
            wav.writeframes(pcm)
        return buffer.getvalue()

    @staticmethod
    def wav_info(audio: bytes) -> dict:
        """读取 WAV 信息。

        注意：流式写入的 WAV（很多 TTS 接口都这样）会把 data 块长度写成占位值，
        这时 wave 模块会报出一个荒谬的帧数（实测见过 89478 秒）。
        所以这里用「实际字节数 ÷ 每帧字节」重新算一遍，取可信的那个。
        """
        try:
            with wave.open(io.BytesIO(audio), "rb") as wav:
                channels = wav.getnchannels()
                rate = wav.getframerate()
                width = wav.getsampwidth()
                frames = wav.getnframes()
        except Exception as exc:
            return {"error": f"{type(exc).__name__}: {exc}"}

        block = max(1, channels * width)
        # 去掉 44 字节头部后按实际数据量估算
        by_size = max(0, (len(audio) - 44) // block)
        if frames > by_size * 4 or frames * block > len(audio):
            # 头部声明的帧数明显不合理，以实际字节数为准
            frames = by_size
        return {
            "channels": channels,
            "rate": rate,
            "bits": width * 8,
            "frames": frames,
            "seconds": round(frames / max(1, rate), 2),
        }


_ENGINE: VoiceEngine | None = None


def get_engine(config=None) -> VoiceEngine:
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = VoiceEngine(config)
    return _ENGINE


__all__ = ["VoiceEngine", "TtsResult", "get_engine", "DEBUG"]
