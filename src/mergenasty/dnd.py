from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from typing import Callable, List, Optional

WM_DROPFILES = 0x0233
GWLP_WNDPROC = -4
MAX_PATH_LONG = 32768

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT,
                             wintypes.WPARAM, wintypes.LPARAM)


class WindowsDropTarget:
    def __init__(self, root, on_paths: Callable[[List[str]], None]):
        self._root = root
        self._on_paths = on_paths
        self._hwnd: Optional[int] = None
        self._old_proc: Optional[int] = None
        self._new_proc: Optional[WNDPROC] = None
        if sys.platform != "win32":
            return
        try:
            self._attach()
        except Exception:
            self._hwnd = None
            self._old_proc = None
            self._new_proc = None

    @property
    def active(self) -> bool:
        return self._hwnd is not None

    def _attach(self) -> None:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        self._root.update_idletasks()
        child = self._root.winfo_id()
        hwnd = user32.GetParent(child) or child

        shell32.DragQueryFileW.argtypes = [wintypes.HANDLE, wintypes.UINT,
                                           wintypes.LPWSTR, wintypes.UINT]
        shell32.DragQueryFileW.restype = wintypes.UINT
        shell32.DragFinish.argtypes = [wintypes.HANDLE]
        shell32.DragFinish.restype = None
        shell32.DragAcceptFiles.argtypes = [wintypes.HWND, wintypes.BOOL]
        shell32.DragAcceptFiles.restype = None
        user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND,
                                           wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.CallWindowProcW.restype = LRESULT
        setter = getattr(user32, "SetWindowLongPtrW", None) or user32.SetWindowLongW
        setter.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
        setter.restype = ctypes.c_void_p

        def handler(hwnd_value, message, wparam, lparam):
            if message == WM_DROPFILES:
                try:
                    drop = wintypes.HANDLE(wparam)
                    count = shell32.DragQueryFileW(drop, 0xFFFFFFFF, None, 0)
                    paths: List[str] = []
                    for index in range(count):
                        buffer = ctypes.create_unicode_buffer(MAX_PATH_LONG)
                        shell32.DragQueryFileW(drop, index, buffer, MAX_PATH_LONG)
                        if buffer.value:
                            paths.append(buffer.value)
                    shell32.DragFinish(drop)
                    if paths:
                        self._root.after(0, self._on_paths, paths)
                except Exception:
                    return 0
                return 0
            return user32.CallWindowProcW(self._old_proc, hwnd_value, message, wparam, lparam)

        self._new_proc = WNDPROC(handler)
        previous = setter(hwnd, GWLP_WNDPROC, ctypes.cast(self._new_proc, ctypes.c_void_p))
        self._old_proc = previous
        self._hwnd = hwnd
        shell32.DragAcceptFiles(hwnd, True)

    def detach(self) -> None:
        if self._hwnd is None:
            return
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            shell32 = ctypes.WinDLL("shell32", use_last_error=True)
            shell32.DragAcceptFiles(self._hwnd, False)
            setter = getattr(user32, "SetWindowLongPtrW", None) or user32.SetWindowLongW
            setter.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
            setter.restype = ctypes.c_void_p
            if self._old_proc:
                setter(self._hwnd, GWLP_WNDPROC, self._old_proc)
        except Exception:
            pass
        self._hwnd = None
        self._old_proc = None
        self._new_proc = None
