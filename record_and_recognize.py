"""麦克风识别：用 Windows 自带的语音识别引擎听默认麦克风。

设计要点（都是踩坑换来的）
--------------------------
1. 构造识别引擎有 4 种途径，不同环境可用的不一样，所以逐个尝试而不是只赌一种。
2. 报错必须说人话：权限被拒、没有引擎、麦克风被占用是三种完全不同的问题。
3. 参数通过环境变量传：`powershell -File` 的位置参数绑定不可靠（实测 $args 为空）。

用法：
    python record_and_recognize.py               # 听 6 秒
    python record_and_recognize.py --seconds 3
    python record_and_recognize.py --diag        # 只诊断，不看麦克风

输出（stdout，UTF-8）：
    REC|ok|<识别到的文字>
    REC|empty|<没听清>
    REC|error|<原因>
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PS = "powershell"

# 诊断：把引擎/麦克风的真实状态列出来，用于判断问题出在哪一层
DIAG_SCRIPT = r"""
$list = [System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers()
Write-Output "DIAG|recognizers=$($list.Count)"
foreach ($r in $list) { Write-Output "DIAG|  id=$($r.Id) culture=$($r.Culture.Name)" }

$made = ''
try {
    $e = New-Object System.Speech.Recognition.SpeechRecognitionEngine
    $e.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
    $made = '默认构造'
    $e.Dispose()
} catch {
    Write-Output "DIAG|默认构造失败: $($_.Exception.Message)"
}
if (-not $made) {
    foreach ($r in $list) {
        try {
            $e = New-Object System.Speech.Recognition.SpeechRecognitionEngine($r.Id)
            $e.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
            $made = "按Id构造($($r.Id))"
            $e.Dispose()
            break
        } catch {
            Write-Output "DIAG|按Id构造失败($($r.Id)): $($_.Exception.Message)"
        }
    }
}
Write-Output "DIAG|可用构造方式=$made"

if ($made) {
    try {
        $e2 = New-Object System.Speech.Recognition.SpeechRecognitionEngine
        $e2.SetInputToDefaultAudioDevice()
        Write-Output "DIAG|麦克风=可用"
        $e2.Dispose()
    } catch {
        Write-Output "DIAG|麦克风=不可用: $($_.Exception.Message)"
    }
}
"""

LISTEN_SCRIPT = r"""
$seconds = 6.0
try { $seconds = [double]$env:AGF_LISTEN_SECONDS } catch { }

$list = [System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers()
if (-not $list -or $list.Count -eq 0) {
    Write-Output "REC|error|系统没有安装语音识别引擎。请在 设置→时间和语言→语音 里添加中文语音，或改用云端识别"
    return
}

# 逐个尝试构造方式：默认构造 → 按 Id → 按 Culture
$engine = $null
$how = ''
try {
    $engine = New-Object System.Speech.Recognition.SpeechRecognitionEngine
    $engine.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
    $how = '默认'
} catch {
    $engine = $null
}
if (-not $engine) {
    foreach ($r in $list) {
        foreach ($mode in @('Id', 'Culture')) {
            try {
                $arg = if ($mode -eq 'Id') { $r.Id } else { $r.Culture }
                $engine = New-Object System.Speech.Recognition.SpeechRecognitionEngine($arg)
                $engine.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
                $how = "$mode=$arg"
                break
            } catch {
                $engine = $null
            }
        }
        if ($engine) { break }
    }
}
if (-not $engine) {
    Write-Output "REC|error|识别引擎无法初始化。最常见的两种原因：① 语音识别组件未启用（设置→隐私和安全性→语音）；② 当前权限不足（以管理员身份运行或换个环境）。可运行 python record_and_recognize.py --diag 看详细原因"
    return
}

$micError = ''
try {
    $engine.SetInputToDefaultAudioDevice()
} catch {
    $micError = $_.Exception.Message
}
if ($micError) {
    Write-Output "REC|error|打不开麦克风（$micError）。可能是：① 没有默认录音设备；② 麦克风被别的程序独占（会议/通话/浏览器正在用）；③ Windows 麦克风权限被关闭"
    $engine.Dispose()
    return
}

$text = ''
try {
    $result = $engine.Recognize([TimeSpan]::FromSeconds($seconds))
    if ($result) { $text = $result.Text.Trim() }
} catch {
    Write-Output "REC|error|识别失败：$($_.Exception.Message)"
    $engine.Dispose()
    return
}
$engine.Dispose()
if ([string]::IsNullOrWhiteSpace($text)) { Write-Output "REC|empty|没听清" }
else { Write-Output "REC|ok|$text" }
"""


def run_ps(script: str, timeout: int = 180, env_extra: dict[str, str] | None = None) -> tuple[int, str, str]:
    prelude = (
        "$ErrorActionPreference = 'Continue';"
        "try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { };"
        "try { Add-Type -AssemblyName System.Speech -ErrorAction Stop } "
        "catch { [void][System.Reflection.Assembly]::LoadWithPartialName('System.Speech') };"
    )
    path = Path(tempfile.gettempdir()) / f"agf_rec_{int(time.time() * 1000)}.ps1"
    path.write_text("\ufeff" + prelude + "\n" + script, encoding="utf-8")
    try:
        env = None
        if env_extra:
            import os
            env = dict(os.environ)
            env.update(env_extra)
        result = subprocess.run(
            [PS, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(path)],
            capture_output=True, timeout=timeout, env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return (
            result.returncode,
            result.stdout.decode("utf-8", "replace") if result.stdout else "",
            result.stderr.decode("utf-8", "replace") if result.stderr else "",
        )
    finally:
        try:
            path.unlink()
        except OSError:
            pass


def main() -> int:
    parser = argparse.ArgumentParser(description="麦克风识别（Windows 自带引擎）")
    parser.add_argument("--seconds", type=int, default=6, help="听多久，默认 6 秒")
    parser.add_argument("--diag", action="store_true", help="只打印引擎/麦克风状态，不录音")
    args = parser.parse_args()

    try:
        if args.diag:
            code, out, err = run_ps(DIAG_SCRIPT, timeout=180)
            for line in out.splitlines():
                if line.startswith("DIAG|"):
                    print(f"  {line[5:]}")
            if not any(l.startswith("DIAG|") for l in out.splitlines()):
                print(f"  诊断无输出：{(err or out).strip()[:300]}")
            return 0

        seconds = max(1, min(60, args.seconds))
        print(f"# 正在听（最多 {seconds} 秒），请说话…", file=sys.stderr, flush=True)
        code, out, err = run_ps(LISTEN_SCRIPT, timeout=seconds + 90,
                                env_extra={"AGF_LISTEN_SECONDS": str(seconds)})
        line = next((l.strip() for l in out.splitlines() if l.startswith("REC|")), "")
        if line:
            print(line)
            return 0 if line.startswith("REC|ok|") else 1
        detail = (err or out).strip()[:300] or "识别脚本没有输出"
        print(f"REC|error|{detail}")
        return 1
    except subprocess.TimeoutExpired:
        print("REC|error|识别超时（麦克风可能被别的程序占用）")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
