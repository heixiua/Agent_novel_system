"""隐藏桌面运行 GUI：CreateDesktop + CreateProcess(lpDesktop)，全程不抢用户桌面。

原理（豆包方案）：
- CreateDesktopW 建一个不在当前 desktop 显示的独立 desktop
- CreateProcessW 的 lpDesktop="WinSta0\\<name>" 让子进程在那个 desktop 上跑
- EnumDesktopWindows 枚举它的窗口（跨 desktop 同 window station 可见）
- PrintWindow(PW_RENDERFULLCONTENT) 抓图（不需要切前台）
- PostMessage(WM_CLOSE) 关窗，WaitForSingleObject 等退出

用法：
    python hidden_desktop_runner.py --exe "C:\\path\\MoAn.exe" --shot out.png --wait 20
"""
from __future__ import annotations

import argparse
import ctypes
import ctypes.wintypes as wt
import sys
import time
from pathlib import Path

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

DESKTOP_ALL_ACCESS = 0x01FF
PROCESS_ALL_ACCESS = 0x1F0FFF


class STARTUPINFOW(ctypes.Structure):
    _fields_ = [
        ("cb", wt.DWORD),
        ("lpReserved", wt.LPWSTR),
        ("lpDesktop", wt.LPWSTR),
        ("lpTitle", wt.LPWSTR),
        ("dwX", wt.DWORD), ("dwY", wt.DWORD),
        ("dwXSize", wt.DWORD), ("dwYSize", wt.DWORD),
        ("dwXCountChars", wt.DWORD), ("dwYCountChars", wt.DWORD),
        ("dwFillAttribute", wt.DWORD), ("dwFlags", wt.DWORD),
        ("wShowWindow", wt.WORD), ("cbReserved2", wt.WORD),
        ("lpReserved2", ctypes.POINTER(ctypes.c_byte)),
        ("hStdInput", wt.HANDLE), ("hStdOutput", wt.HANDLE), ("hStdError", wt.HANDLE),
    ]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("hProcess", wt.HANDLE), ("hThread", wt.HANDLE),
        ("dwProcessId", wt.DWORD), ("dwThreadId", wt.DWORD),
    ]


STARTUPINFO_SIZE = ctypes.sizeof(STARTUPINFOW)

user32.CreateDesktopW.restype = wt.HANDLE
user32.CreateDesktopW.argtypes = [wt.LPCWSTR, wt.LPCWSTR, ctypes.c_void_p,
                                 wt.DWORD, wt.DWORD, ctypes.c_void_p]
user32.CloseDesktop.restype = wt.BOOL
user32.CloseDesktop.argtypes = [wt.HANDLE]

EnumDesktopProc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
user32.EnumDesktopWindows.restype = wt.BOOL
user32.EnumDesktopWindows.argtypes = [wt.HANDLE, EnumDesktopProc, wt.LPARAM]


def _title(hwnd: wt.HWND) -> str:
    n = user32.GetWindowTextLengthW(hwnd)
    if n <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def list_windows(desk: wt.HANDLE) -> list[tuple[int, str, bool]]:
    out: list[tuple[int, str, bool]] = []

    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            t = _title(hwnd)
            if t:
                out.append((int(hwnd), t, True))
        return True

    user32.EnumDesktopWindows(desk, EnumDesktopProc(cb), 0)
    return out


def capture(hwnd: int, path: Path) -> bool:
    """PrintWindow 抓图（不切前台，不需要选中窗口）。"""
    PW_RENDERFULLCONTENT = 0x2
    rect = wt.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return False
    w, h = rect.right - rect.left, rect.bottom - rect.top
    if w <= 0 or h <= 0:
        return False
    hdc = user32.GetWindowDC(hwnd)
    if not hdc:
        return False
    mdc = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    gdi32.SelectObject(mdc, bmp)
    ok = user32.PrintWindow(hwnd, mdc, PW_RENDERFULLCONTENT)

    class BMIH(ctypes.Structure):
        _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
                    ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                    ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG),
                    ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]

    bi = BMIH()
    bi.biSize = ctypes.sizeof(BMIH)
    bi.biWidth = w
    bi.biHeight = -h
    bi.biPlanes = 1
    bi.biBitCount = 32
    bi.biCompression = 0
    size = w * h * 4
    buf = ctypes.create_string_buffer(size)
    got = gdi32.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0)

    # 写成 BMP
    if got:
        import struct
        hdr = struct.pack("<2sIHHI", b"BM", 14 + 40 + size, 0, 0, 14 + 40)
        dib = buf.raw[:40]
        ih = struct.pack("<IiiHHIIiiII", 40, w, -h, 1, 32, 0, size, 0, 0, 0, 0)
        path.write_bytes(hdr + ih + buf.raw[:size])

    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mdc)
    user32.ReleaseDC(hwnd, hdc)
    return bool(ok and got)


def run(exe: str, args: str, wait: int, shot: str | None, keep_open: bool) -> int:
    desk_name = "MoAnAuditDesk"
    desk = user32.CreateDesktopW(desk_name, None, None, 0, DESKTOP_ALL_ACCESS, None)
    if not desk:
        print("CreateDesktop 失败:", ctypes.get_last_error())
        return 1
    print(f"[hidden] desktop created: {desk_name}")

    si = STARTUPINFOW()
    si.cb = STARTUPINFO_SIZE
    si.lpDesktop = f"WinSta0\\{desk_name}"
    pi = PROCESS_INFORMATION()
    cmd = f'"{exe}"' + (f" {args}" if args else "")
    ok = kernel32.CreateProcessW(None, cmd, None, None, False, 0, None, None,
                                 ctypes.byref(si), ctypes.byref(pi))
    if not ok:
        print("CreateProcess 失败:", ctypes.get_last_error())
        user32.CloseDesktop(desk)
        return 1
    print(f"[hidden] process started pid={pi.dwProcessId}（在你的桌面之外）")

    target_hwnd = 0
    deadline = time.time() + wait
    while time.time() < deadline:
        wins = list_windows(desk)
        if wins:
            # 取面积最大的可见窗口作为主窗
            best, best_area = 0, 0
            for hwnd, title, _ in wins:
                r = wt.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(r))
                area = (r.right - r.left) * (r.bottom - r.top)
                if area > best_area:
                    best, best_area = hwnd, area
            target_hwnd = best
            if target_hwnd and best_area > 200000:
                break
        time.sleep(0.6)

    wins = list_windows(desk)
    print(f"[hidden] 该桌面上可见窗口 {len(wins)} 个：")
    for hwnd, title, _ in wins[:8]:
        print(f"   hwnd={hwnd}  {title}")

    if shot and target_hwnd:
        # WebView2 内容在子窗口里，PrintWindow 父窗口抓不到 → 找最大子窗口
        best_child, best_area = 0, 0

        def child_cb(hwnd, _):
            nonlocal best_child, best_area
            r = wt.RECT()
            if user32.GetWindowRect(hwnd, ctypes.byref(r)):
                a = (r.right - r.left) * (r.bottom - r.top)
                if a > best_area:
                    best_child, best_area = int(hwnd), a
            return True

        EnumChildProc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
        user32.EnumChildWindows(target_hwnd, EnumChildProc(child_cb), 0)
        print(f"[hidden] 最大子窗口 hwnd={best_child} 面积={best_area}")

        ok2 = False
        for cand in (best_child, target_hwnd):
            if not cand:
                continue
            ok2 = capture(cand, Path(shot))
            if ok2:
                print(f"[hidden] 截图成功（hwnd={cand}）: {shot}")
                break
        if not ok2:
            print("[hidden] 截图失败（WebView2 GPU 合成窗口可能抓不到）")

    if not keep_open:
        for hwnd, _, _ in wins:
            user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
        r = kernel32.WaitForSingleObject(pi.hProcess, 8000)
        code = wt.DWORD()
        kernel32.GetExitCodeProcess(pi.hProcess, ctypes.byref(code))
        print(f"[hidden] WM_CLOSE 后 Wait={r}（0=已退出） exit={code.value}")
    kernel32.CloseHandle(pi.hProcess)
    kernel32.CloseHandle(pi.hThread)
    user32.CloseDesktop(desk)
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--exe", required=True)
    ap.add_argument("--args", default="")
    ap.add_argument("--wait", type=int, default=20)
    ap.add_argument("--shot", default=None)
    ap.add_argument("--keep-open", action="store_true")
    a = ap.parse_args()
    sys.exit(run(a.exe, a.args, a.wait, a.shot, a.keep_open))
