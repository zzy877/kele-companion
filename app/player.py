"""音频播放（winmm / MCI），不需要装任何 Python 包。

为什么不用 PowerShell 的 SoundPlayer / MediaPlayer：
    SoundPlayer —— 实测对某些 WAV **静默失败**：返回成功，但 5.5 秒的音频
                   0.4 秒就"播完"，一点声音都没有。
    MediaPlayer —— WPF 的播放器需要 STA 线程模式，默认 MTA 下拿不到时长
                   （等满超时），实际也没出声。
    winmm / MCI  —— 就是录音用的那套老接口，实测在本机可用，最可靠。

MCI 的 play 加 wait 会阻塞到播完，正好符合"说完再继续"的对话节奏。
"""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes
from pathlib import Path

_WINMM = ctypes.WinDLL("winmm.dll")

_MCI_SEND_STRING = _WINMM.mciSendStringW
_MCI_SEND_STRING.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.UINT, wintypes.HWND]
_MCI_SEND_STRING.restype = wintypes.UINT

_MCI_GET_STRING = _WINMM.mciGetErrorStringW
_MCI_GET_STRING.argtypes = [wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]
_MCI_GET_STRING.restype = wintypes.BOOL

_ALIAS = "kola_audio"


def _send(command: str, buffer_size: int = 512) -> tuple[int, str]:
    buffer = ctypes.create_unicode_buffer(buffer_size)
    code = _MCI_SEND_STRING(command, buffer, buffer_size, None)
    return code, buffer.value


def _error_text(code: int) -> str:
    if code == 0:
        return ""
    buffer = ctypes.create_unicode_buffer(512)
    if _MCI_GET_STRING(code, buffer, 512):
        return buffer.value
    return f"MCI 错误码 0x{code:08X}"


def stop() -> None:
    """停止并关闭当前播放（别名固定，重复打开前先关）。"""
    _send(f"stop {_ALIAS}")
    _send(f"close {_ALIAS}")


def duration_ms(path: Path) -> int:
    """读取音频时长（毫秒）。MCI 的 time 格式需先设置为 milliseconds。"""
    code, _ = _send(f'open "{path}" type mpegvideo alias {_ALIAS}')
    if code != 0:
        # 有些 WAV 需要用 waveaudio 打开
        code, _ = _send(f'open "{path}" type waveaudio alias {_ALIAS}')
        if code != 0:
            return 0
    try:
        _send(f"set {_ALIAS} time format milliseconds")
        code, value = _send(f"status {_ALIAS} length")
        if code != 0:
            return 0
        try:
            return int(value)
        except ValueError:
            return 0
    finally:
        _send(f"close {_ALIAS}")


def play(path: Path, wait: bool = True, timeout: int = 120,
         expected_seconds: float | None = None) -> tuple[bool, str]:
    """播放音频文件。返回 (是否成功, 说明)。

    这里用了**两层播放**，原因是试出来的：

    1. `winsound.PlaySound(SND_FILENAME)` 是**真同步** API，播放结束才返回，
       不需要估算时长 —— 这是理想情况。但实测在**没有可用输出设备**的环境里，
       它 1.5 秒就返回了（音频实际 5.6 秒），完全不可信。
    2. `winmm / MCI` 就是录音用的那套老接口，实测可靠，但**它的状态量都不可信**：
         · `status mode` 报 stopped 时，声卡缓冲区还有约 1 秒没放出来 → 切尾音
         · `status position` 走得比实际播放快约 0.6 秒 → 仍然切尾音
       所以只能按音频自身的**真实时长**等满。

    策略：先用 winsound 播；如果它耗时明显短于音频时长（说明设备不可信），
    再补一次 MCI 并按真实时长等满。宁可多等几百毫秒，也不切尾音。
    """
    path = Path(path)
    if not path.is_file():
        return False, f"文件不存在：{path}"

    is_wav = path.suffix.lower() == ".wav"

    # ---- 第一层：winsound（真同步，最理想）----
    if is_wav and wait:
        try:
            import winsound

            started = time.time()
            winsound.PlaySound(str(path), winsound.SND_FILENAME)
            elapsed = time.time() - started
            # 明显短于音频时长 -> 这个设备不可信，交给 MCI
            if expected_seconds and elapsed < float(expected_seconds) - 0.5:
                pass
            else:
                return True, f"winsound，{elapsed:.1f}s"
        except Exception:
            pass

    # ---- 第二层：MCI（按真实时长等满）----
    return _play_mci(path, wait=wait, timeout=timeout,
                     expected_seconds=expected_seconds)


def _play_mci(path: Path, wait: bool = True, timeout: int = 120,
              expected_seconds: float | None = None) -> tuple[bool, str]:
    """用 winmm / MCI 播放，按音频真实时长等满。"""
    path = Path(path)
    if not path.is_file():
        return False, f"文件不存在：{path}"

    stop()   # 清掉上一次可能的残留

    # mpegvideo 能放 mp3/wav；个别 WAV 需要 waveaudio，两种都试
    code, _ = _send(f'open "{path}" type mpegvideo alias {_ALIAS}')
    opener = "mpegvideo"
    if code != 0:
        code, _ = _send(f'open "{path}" type waveaudio alias {_ALIAS}')
        opener = "waveaudio"
    if code != 0:
        return False, f"打开音频失败（{opener}）：{_error_text(code)}"

    try:
        mci_ms = 0
        if _send(f"set {_ALIAS} time format milliseconds")[0] == 0:
            c, value = _send(f"status {_ALIAS} length")
            if c == 0:
                try:
                    mci_ms = int(value)
                except ValueError:
                    mci_ms = 0

        # 时长取值优先级：调用方给的真实时长 > MCI（仅当数值合理）> 兜底
        if expected_seconds and expected_seconds > 0:
            seconds = float(expected_seconds)
        elif 0 < mci_ms < 30 * 60 * 1000:      # 只信 30 分钟以内的值
            seconds = mci_ms / 1000.0
        else:
            seconds = 10.0                      # 完全不可信时的兜底

        code, _ = _send(f"play {_ALIAS}")
        if code != 0:
            return False, f"播放失败：{_error_text(code)}"

        if not wait:
            return True, f"{opener}，约 {seconds:.1f}s"

        # 等播放结束。
        #
        # 踩过的坑（试了三种判断方式，前两种都不行）：
        #   1) 靠 `status mode`：MCI 一报 stopped 就返回，但声卡缓冲区里还有约
        #      1 秒没放出来，随即被 finally 里的 stop() 掐掉 → 尾音丢失。
        #   2) 靠 `status position`：也不准，position 走得比实际播放快约 0.6 秒，
        #      它到终点了声音还没放完 → 仍然切尾音。
        #
        # 结论：MCI 的状态量都不可信，**唯一可靠的依据是音频自身的真实时长**
        # （调用方用 wav_info 按字节数算出来的）。所以这里就按时长等满，
        # 再多留一点缓冲让声卡排空。
        # position 只用来做一件好事：万一设备中途断了（位置很久不动），提前退出，
        # 免得用户白等。
        expect_ms = int(seconds * 1000)
        started = time.time()
        deadline = started + min(seconds + 6.0, timeout)
        last_position = 0
        stalled_since = None

        while time.time() < deadline:
            c, value = _send(f"status {_ALIAS} position")
            if c == 0:
                try:
                    pos = int(value)
                except ValueError:
                    pos = last_position
                if pos > last_position:
                    last_position = pos
                    stalled_since = time.time()
                elif stalled_since is None:
                    stalled_since = time.time()
                # 位置卡住超过 2.5 秒且还没到结尾 → 设备出问题了，别干等
                if (last_position < expect_ms - 300
                        and stalled_since
                        and time.time() - stalled_since > 2.5):
                    break
            # 已经等满音频时长（+0.35 秒缓冲）就结束
            if time.time() - started >= seconds + 0.35:
                break
            time.sleep(0.1)

        return True, f"{opener}，约 {seconds:.1f}s（位置 {last_position}ms）"
    finally:
        stop()


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 2:
        print("用法: python -m app.player <音频文件>")
        raise SystemExit(1)
    target = Path(sys.argv[1])
    ok, message = play(target)
    print(("✅ " if ok else "❌ ") + message)
    raise SystemExit(0 if ok else 1)
