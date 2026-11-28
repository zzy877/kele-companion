"""换声音工具：装 edge-tts、检查连通性、挑音色、写进配置。

全程菜单式，不需要手动编辑 config.json。
用法：python 换声音.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
CONFIG_PATH = ROOT / "config.json"
MIRROR = "https://mirrors.aliyun.com/pypi/simple"

# (音色名, 语言, 性别, 一句话说明)
VOICES = [
    ("zh-CN-XiaoxiaoNeural", "普通话", "女", "晓晓 —— 最自然，公认标杆"),
    ("zh-CN-XiaoyiNeural", "普通话", "女", "晓伊 —— 年轻活泼，偏甜"),
    ("zh-TW-HsiaoChenNeural", "台湾", "女", "晓臻 —— 台湾腔，软软的"),
    ("zh-TW-HsiaoYuNeural", "台湾", "女", "晓雨 —— 台湾腔，温柔"),
    ("zh-CN-liaoning-XiaobeiNeural", "东北", "女", "晓北 —— 东北话"),
    ("zh-CN-shaanxi-XiaoniNeural", "陕西", "女", "晓妮 —— 陕西话"),
    ("zh-CN-YunxiNeural", "普通话", "男", "云希 —— 男声，阳光"),
    ("zh-CN-YunyangNeural", "普通话", "男", "云扬 —— 男声，专业"),
]

# 硅基流动可用的音色（edge 不可用时的备选）
SF_VOICES = [
    ("claire", "音调偏高、语速轻快", "偏甜，推荐"),
    ("diana", "音调最高（约308Hz）", "偏小孩，可能显小"),
    ("bella", "语速最慢、音调最平", "偏成熟，像老师"),
    ("anna", "音调中等", "中性"),
]

SAMPLE = "诶你回来啦，我等你好久了。今天过得怎么样呀？"


def load_config() -> dict:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def save_config(data: dict) -> None:
    # 先备份，出问题能退回
    backup = CONFIG_PATH.with_suffix(".json.bak")
    if CONFIG_PATH.exists():
        backup.write_bytes(CONFIG_PATH.read_bytes())
    CONFIG_PATH.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"  ✅ 已保存（旧配置备份在 {backup.name}）")


def rule(title: str) -> None:
    print()
    print("=" * 60)
    print(f"  {title}")
    print("=" * 60)


def press_enter() -> None:
    try:
        input("\n  按回车继续…")
    except (EOFError, KeyboardInterrupt):
        pass


def install_edge_tts() -> bool:
    rule("第 1 步：安装 edge-tts")
    try:
        import edge_tts  # noqa: F401
        print(f"  ✅ 已经装好了（版本 {getattr(edge_tts, '__version__', '未知')}）")
        return True
    except ImportError:
        pass

    print("  正在安装，可能需要 1~3 分钟，请耐心等…\n")
    for mirror in (MIRROR, "https://mirrors.cloud.tencent.com/pypi/simple", None):
        cmd = [sys.executable, "-m", "pip", "install", "edge-tts"]
        if mirror:
            cmd += ["-i", mirror]
        print(f"  尝试源：{mirror or '官方源'}")
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        except Exception as exc:
            print(f"    失败：{type(exc).__name__}: {exc}")
            continue
        output = (result.stdout or "") + (result.stderr or "")
        if "Successfully installed" in output or result.returncode == 0:
            try:
                import edge_tts  # noqa: F401
                print("  ✅ 安装成功")
                return True
            except ImportError:
                pass
        tail = [line for line in output.splitlines() if line.strip()][-3:]
        for line in tail:
            print(f"    {line[:100]}")
    print("\n  ❌ 安装失败。可以手动执行：")
    print(f"     {sys.executable} -m pip install edge-tts -i {MIRROR}")
    return False


def test_edge() -> bool:
    rule("第 2 步：测试能不能连上微软")
    print("  正在合成一句测试语音…\n")
    try:
        import asyncio

        import edge_tts
    except ImportError:
        print("  ❌ edge-tts 没装好")
        return False

    async def go() -> bytes:
        comm = edge_tts.Communicate(SAMPLE, "zh-CN-XiaoxiaoNeural")
        buffer = bytearray()
        async for chunk in comm.stream():
            if chunk.get("type") == "audio" and chunk.get("data"):
                buffer.extend(chunk["data"])
        return bytes(buffer)

    started = time.time()
    try:
        data = asyncio.run(asyncio.wait_for(go(), timeout=45))
        print(f"  ✅ 可以连上！收到 {len(data)} 字节音频（{time.time() - started:.1f}s）")
        return True
    except Exception as exc:
        print(f"  ❌ 连不上：{type(exc).__name__}")
        print(f"     {str(exc)[:150]}")
        print()
        print("  这说明你的网络到不了微软的语音服务器。")
        print("  · 如果你在用代理软件，让它放行 speech.platform.bing.com")
        print("  · 或者选择继续用硅基流动（第 3 步里有选项）")
        return False


def pick_edge_voice() -> str | None:
    rule("第 3 步：挑一个 edge 音色")
    for index, (name, lang, gender, note) in enumerate(VOICES, 1):
        print(f"  {index}. [{lang}·{gender}] {note}")
        print(f"       {name}")
    print()
    print("  推荐：1（晓晓，最自然）或 3（晓臻，台湾腔）")
    raw = input("\n  输入编号后回车（直接回车用 1）: ").strip() or "1"
    try:
        index = int(raw)
        if 1 <= index <= len(VOICES):
            return VOICES[index - 1][0]
    except ValueError:
        pass
    print("  输入无效，改用 1")
    return VOICES[0][0]


def pick_sf_voice() -> str | None:
    rule("挑一个硅基流动音色")
    for index, (name, note, verdict) in enumerate(SF_VOICES, 1):
        print(f"  {index}. {name:<9} {note:<24} {verdict}")
    print()
    raw = input("  输入编号后回车（直接回车用 1）: ").strip() or "1"
    try:
        index = int(raw)
        if 1 <= index <= len(SF_VOICES):
            return SF_VOICES[index - 1][0]
    except ValueError:
        pass
    print("  输入无效，改用 1")
    return SF_VOICES[0][0]


def apply_and_test(backend: str, voice: str) -> None:
    rule("第 4 步：写入配置并试听")
    data = load_config()
    voice_section = data.setdefault("voice", {})
    voice_section["tts_backend"] = backend
    if backend == "edge":
        voice_section["edge_voice"] = voice
    else:
        voice_section["tts_voice"] = voice
    save_config(data)
    print(f"  tts_backend = {backend}")
    print(f"  音色        = {voice}")

    print("\n  正在试听…")
    try:
        from app.config import Config
        from app.voice import VoiceEngine

        # 重新读一遍刚写好的配置，确保试听用的就是新设置
        engine = VoiceEngine(Config(CONFIG_PATH))
        result = engine.speak("你好呀，我是可乐。以后就用这个声音跟你说话啦。")
        if result.get("ok"):
            print(f"  ✅ 成功出声（用的是 {result.get('backend')}）")
        else:
            print(f"  ❌ 没出声：{result.get('message')}")
            print("     配置已经保存好了，双击「可乐·语音对话」再试一次。")
    except Exception as exc:
        print(f"  ⚠️ 试听出错（配置已保存）：{type(exc).__name__}: {exc}")


def main() -> int:
    print()
    print("  可乐 · 换声音工具")
    print("  全程按编号选择即可，不需要手动改文件。")

    backup = CONFIG_PATH.with_suffix(".json.bak")
    if CONFIG_PATH.exists():
        backup.write_bytes(CONFIG_PATH.read_bytes())
        print(f"  （已备份当前配置到 {backup.name}）")

    edge_ready = install_edge_tts()
    if edge_ready:
        edge_ok = test_edge()
        if edge_ok:
            voice = pick_edge_voice()
            if voice:
                apply_and_test("edge", voice)
                press_enter()
                return 0
        print("\n  >>> edge 用不了，改用硅基流动。")
    else:
        print("\n  >>> edge-tts 没装上，改用硅基流动。")

    voice = pick_sf_voice()
    if voice:
        apply_and_test("siliconflow", voice)
    press_enter()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
