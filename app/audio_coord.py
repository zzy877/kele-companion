"""Windows 进程间语音会话互斥：连续聊天期间不插入主动朗读。"""
from __future__ import annotations
import ctypes
from ctypes import wintypes


class AudioLease:
    def __init__(self):
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        kernel.CreateMutexW.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        kernel.ReleaseMutex.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        self.kernel = kernel
        self.handle = kernel.CreateMutexW(None, False, "Local\\KeleHandsFreeAudioSession")
        if not self.handle:
            raise OSError(ctypes.get_last_error(), "无法创建语音会话锁")
        self.owned = False

    def acquire(self):
        result = self.kernel.WaitForSingleObject(self.handle, 0)
        self.owned = result in (0, 0x80)  # 旧进程意外结束时接管 abandoned mutex
        if result == 0xFFFFFFFF:
            raise OSError(ctypes.get_last_error(), "语音会话锁失败")
        return self.owned

    def close(self):
        if self.handle:
            if self.owned: self.kernel.ReleaseMutex(self.handle)
            self.kernel.CloseHandle(self.handle)
            self.handle = None
            self.owned = False
