"""让 vendor/ 目录里的第三方包可以被导入。

为什么有 vendor/
----------------
本项目的原则是零依赖（只用 Python 标准库）。
但 **edge-tts**（微软自然语音）需要 aiohttp 等第三方库，而沙箱里 pip 装不了，
所以把它手工解压到 vendor/，运行时把这个目录加进 sys.path。

不影响零依赖原则：vendor 是可选的，没有它程序照样跑（自动退回硅基流动/系统语音）。
"""

from __future__ import annotations

import sys
from pathlib import Path

VENDOR = Path(__file__).resolve().parent.parent / "vendor"
_LOADED = False


def enable() -> bool:
    """把 vendor/ 加入模块搜索路径。返回是否成功。"""
    global _LOADED
    if _LOADED:
        return True
    if not VENDOR.is_dir():
        return False
    path = str(VENDOR)
    if path not in sys.path:
        sys.path.insert(0, path)
    _LOADED = True
    return True


def available_packages() -> list[str]:
    """列出 vendor 里装了什么（只看顶层目录/模块名）。"""
    if not VENDOR.is_dir():
        return []
    names = []
    for item in sorted(VENDOR.iterdir()):
        name = item.name
        if name.endswith(".dist-info") or name.endswith(".whl") or name.startswith("_"):
            continue
        if item.is_dir() or name.endswith(".py"):
            names.append(name[:-3] if name.endswith(".py") else name)
    return names


if __name__ == "__main__":
    print(f"vendor 目录：{VENDOR}")
    print(f"存在：{VENDOR.is_dir()}")
    ok = enable()
    print(f"已加入 sys.path：{ok}")
    print("包含的包：")
    for name in available_packages():
        print(f"  {name}")
