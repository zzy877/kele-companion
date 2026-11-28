#!/usr/bin/env python3
"""启动脚本：python run.py [--port 8721] [--host 127.0.0.1] [--debug] [--log]

首次运行会自动生成 config.json。
--log 会把输出写进 data/server.log（安静后台启动时用，出问题好排查）。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from app.runtime_paths import configure_cli, ensure_profile, PATHS
configure_cli()
# runtime_paths is selected before config imports; refresh after applying CLI arguments.
import importlib
import app.runtime_paths as runtime_paths
importlib.reload(runtime_paths)
PATHS = runtime_paths.PATHS

from app import llm as llm_mod          # noqa: E402
from app.config import CONFIG, CONFIG_PATH, DATA_DIR, EXAMPLE_PATH, LOG_PATH   # noqa: E402


class _Tee:
    """同时写到控制台和日志文件；pythonw 下没有控制台也不会报错。"""

    def __init__(self, *streams) -> None:
        self._streams = [s for s in streams if s is not None]

    def write(self, text: str) -> int:
        for stream in self._streams:
            try:
                stream.write(text)
                stream.flush()
            except (ValueError, OSError):
                pass
        return len(text)

    def flush(self) -> None:
        for stream in self._streams:
            try:
                stream.flush()
            except (ValueError, OSError):
                pass

    def isatty(self) -> bool:
        return False


def enable_logging() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    handle = open(LOG_PATH, "a", encoding="utf-8", buffering=1)
    from datetime import datetime
    handle.write(f"\n{'=' * 62}\n启动时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
    console_out = sys.stdout if sys.stdout is not None else None
    console_err = sys.stderr if sys.stderr is not None else None
    sys.stdout = _Tee(console_out, handle)
    sys.stderr = _Tee(console_err, handle)


def main() -> int:
    parser = argparse.ArgumentParser(description="可乐 · AI 女友原型")
    parser.add_argument("--profile",help="独立个人档案标识")
    parser.add_argument("--data-home",help="个人数据根目录；不放在代码仓库内")
    parser.add_argument("--host", default=None, help="监听地址，默认取 config.json")
    parser.add_argument("--port", type=int, default=None, help="监听端口，默认取 config.json")
    parser.add_argument("--debug", action="store_true", help="打印模型接口错误详情")
    parser.add_argument("--log", action="store_true", help="输出同时写入 data/server.log")
    parser.add_argument("--init-config", action="store_true", help="只生成 config.json 后退出")
    args = parser.parse_args()

    # 控制台按 UTF-8 输出，避免 Windows 上中文乱码
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    # pythonw 启动时没有控制台，自动记日志，否则报错就彻底看不见了
    has_console = sys.stdout is not None and hasattr(sys.stdout, "fileno")
    if args.log or not has_console:
        enable_logging()

    runtime_paths.ensure_profile()
    if not CONFIG_PATH.exists():
        # 必须显式指定 encoding：Windows 默认是 GBK，会把中文写成乱码
        CONFIG.save()
        print(f"[init] 已生成配置文件：{CONFIG_PATH}")
    if args.init_config:
        return 0

    if args.debug:
        llm_mod.DEBUG = True

    if PATHS.managed and (args.host or CONFIG.get("server","host","127.0.0.1")) not in ("127.0.0.1","::1","localhost"):
        print("个人档案服务只监听本机；网络访问请使用经过配对认证的手机入口。")
        return 1
    from app.server import run   # 放在日志就绪之后再导入，报错才留得下痕迹

    try:
        run(host=args.host, port=args.port)
    except OSError as exc:
        print(f"[致命错误] 无法启动服务：{exc}")
        print("端口可能被占用，改用：python run.py --port 8899")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
