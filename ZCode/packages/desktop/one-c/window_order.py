"""Windows fallback for showing an IDE window above a competing application."""

import ctypes
import sys
from ctypes.wintypes import BOOL, DWORD, HWND, INT, UINT

HWND_TOPMOST = -1
HWND_NOTOPMOST = -2
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008


def raise_window(handle, pid):
    user32 = ctypes.WinDLL("user32")
    user32.GetWindowThreadProcessId.argtypes = [HWND, ctypes.POINTER(DWORD)]
    user32.GetWindowThreadProcessId.restype = DWORD
    user32.GetWindowLongW.argtypes = [HWND, INT]
    user32.GetWindowLongW.restype = INT
    user32.SetWindowPos.argtypes = [HWND, HWND, INT, INT, INT, INT, UINT]
    user32.SetWindowPos.restype = BOOL

    def owned():
        owner = DWORD()
        return user32.GetWindowThreadProcessId(handle, ctypes.byref(owner)) and owner.value == pid

    flags = SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE
    if not owned() or user32.GetWindowLongW(handle, GWL_EXSTYLE) & WS_EX_TOPMOST:
        return
    if not user32.SetWindowPos(handle, HWND_TOPMOST, 0, 0, 0, 0, flags):
        return
    try:
        print("raised", flush=True)
        sys.stdin.buffer.read(1)
    finally:
        if owned():
            user32.SetWindowPos(handle, HWND_NOTOPMOST, 0, 0, 0, 0, flags)


if __name__ == "__main__":
    raise_window(int(sys.argv[1]), int(sys.argv[2]))
