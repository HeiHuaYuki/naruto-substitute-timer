"""屏幕采集。

优先使用 Win32 GDI（BitBlt + GetDIBits），单帧约 3~8ms；
失败时回退到 PIL.ImageGrab。
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes

import numpy as np

SRCCOPY = 0x00CC0020
DIB_RGB_COLORS = 0


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


class GDIGrabber:
    """可复用的 GDI 抓屏器（非线程安全，每条线程各建一个）。"""

    def __init__(self) -> None:
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
        self._hdc_screen = self._user32.GetDC(0)
        if not self._hdc_screen:
            raise OSError("GetDC 失败")
        self._hdc_mem = self._gdi32.CreateCompatibleDC(self._hdc_screen)
        self._bmp = None
        self._size: tuple[int, int] = (0, 0)
        self._buf = None
        self._old = None

    def _prepare(self, w: int, h: int) -> None:
        if self._size == (w, h) and self._bmp:
            return
        if self._bmp:
            self._gdi32.SelectObject(self._hdc_mem, self._old)
            self._gdi32.DeleteObject(self._bmp)
        self._bmp = self._gdi32.CreateCompatibleBitmap(self._hdc_screen, w, h)
        self._old = self._gdi32.SelectObject(self._hdc_mem, self._bmp)
        self._size = (w, h)
        self._buf = ctypes.create_string_buffer(w * h * 4)

    def grab(self, x: int, y: int, w: int, h: int) -> np.ndarray:
        """抓取指定区域，返回 (h, w, 3) 的 RGB uint8 数组。"""
        w = max(1, int(w))
        h = max(1, int(h))
        self._prepare(w, h)

        ok = self._gdi32.BitBlt(
            self._hdc_mem, 0, 0, w, h, self._hdc_screen, int(x), int(y), SRCCOPY
        )
        if not ok:
            raise OSError("BitBlt 失败")

        bi = _BITMAPINFO()
        bi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bi.bmiHeader.biWidth = w
        bi.bmiHeader.biHeight = -h  # 负值表示自上而下
        bi.bmiHeader.biPlanes = 1
        bi.bmiHeader.biBitCount = 32
        bi.bmiHeader.biCompression = 0
        got = self._gdi32.GetDIBits(
            self._hdc_mem, self._bmp, 0, h, self._buf, ctypes.byref(bi), DIB_RGB_COLORS
        )
        if not got:
            raise OSError("GetDIBits 失败")

        arr = np.frombuffer(self._buf, dtype=np.uint8, count=w * h * 4).reshape(h, w, 4)
        return arr[:, :, 2::-1].copy()  # BGRA -> RGB

    def close(self) -> None:
        try:
            if self._bmp:
                self._gdi32.SelectObject(self._hdc_mem, self._old)
                self._gdi32.DeleteObject(self._bmp)
                self._bmp = None
            if self._hdc_mem:
                self._gdi32.DeleteDC(self._hdc_mem)
            if self._hdc_screen:
                self._user32.ReleaseDC(0, self._hdc_screen)
        except OSError:
            pass


class PillowGrabber:
    """回退实现。"""

    def grab(self, x: int, y: int, w: int, h: int) -> np.ndarray:
        from PIL import ImageGrab

        img = ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True)
        return np.asarray(img.convert("RGB"))

    def close(self) -> None:
        pass


def make_grabber():
    try:
        g = GDIGrabber()
        g.grab(0, 0, 8, 8)
        return g
    except Exception:
        return PillowGrabber()


def grab_fullscreen() -> np.ndarray:
    """整屏截图（物理像素），用于框选标定。"""
    try:
        import ctypes as _c

        user32 = _c.windll.user32
        w = user32.GetSystemMetrics(78)  # SM_CXVIRTUALSCREEN
        h = user32.GetSystemMetrics(79)  # SM_CYVIRTUALSCREEN
        x = user32.GetSystemMetrics(76)  # SM_XVIRTUALSCREEN
        y = user32.GetSystemMetrics(77)
        if w <= 0 or h <= 0:
            raise OSError("无法获取屏幕尺寸")
        return make_grabber().grab(x, y, w, h)
    except Exception:
        from PIL import ImageGrab

        return np.asarray(ImageGrab.grab(all_screens=True).convert("RGB"))


# ---------------------------------------------------------------------------
# 窗口定位（用于"跟随窗口"）
# ---------------------------------------------------------------------------

class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


def _user32():
    return ctypes.WinDLL("user32", use_last_error=True)


def list_windows() -> list[tuple[int, str]]:
    """列出所有可见的顶层窗口 (hwnd, title)。"""
    u = _user32()
    result: list[tuple[int, str]] = []
    enum_proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    hwnds: list[int] = []

    def _cb(hwnd, _lparam):
        hwnds.append(int(hwnd))
        return True

    try:
        u.EnumWindows(enum_proc(_cb), 0)
    except Exception:
        return result
    for hwnd in hwnds:
        if not u.IsWindowVisible(hwnd):
            continue
        n = u.GetWindowTextLengthW(hwnd)
        if n <= 0:
            continue
        buf = ctypes.create_unicode_buffer(n + 1)
        u.GetWindowTextW(hwnd, buf, n + 1)
        title = buf.value.strip()
        if title:
            result.append((hwnd, title))
    return result


def find_window(keyword: str) -> int:
    """按标题关键字查找窗口，多个命中时取客户区面积最大的那个。"""
    kw = (keyword or "").strip().lower()
    if not kw:
        return 0
    best, best_area = 0, 0
    for hwnd, title in list_windows():
        if kw not in title.lower():
            continue
        size = window_client_size(hwnd)
        area = (size[0] * size[1]) if size else 0
        if area > best_area:
            best, best_area = hwnd, area
    return best


def window_client_origin(hwnd: int) -> tuple[int, int] | None:
    """窗口客户区左上角的屏幕坐标（物理像素）。"""
    if not hwnd:
        return None
    u = _user32()
    try:
        if not u.IsWindow(hwnd) or u.IsIconic(hwnd):
            return None
        pt = _POINT(0, 0)
        if not u.ClientToScreen(wintypes.HWND(hwnd), ctypes.byref(pt)):
            return None
        return int(pt.x), int(pt.y)
    except Exception:
        return None


def window_client_size(hwnd: int) -> tuple[int, int] | None:
    """窗口客户区尺寸（物理像素）。"""
    if not hwnd:
        return None
    u = _user32()
    try:
        rc = wintypes.RECT()
        if not u.GetClientRect(wintypes.HWND(hwnd), ctypes.byref(rc)):
            return None
        w, h = int(rc.right - rc.left), int(rc.bottom - rc.top)
        if w <= 0 or h <= 0:
            return None
        return w, h
    except Exception:
        return None


class WindowBinder:
    """缓存窗口句柄，窗口关闭/失效时自动重新查找。"""

    def __init__(self, keyword: str) -> None:
        self.keyword = keyword
        self.hwnd = 0

    def set_keyword(self, keyword: str) -> None:
        if keyword != self.keyword:
            self.keyword = keyword
            self.hwnd = 0

    def origin(self) -> tuple[int, int] | None:
        u = _user32()
        if not self.hwnd or not u.IsWindow(self.hwnd):
            self.hwnd = find_window(self.keyword)
        if not self.hwnd:
            return None
        return window_client_origin(self.hwnd)

    def alive(self) -> bool:
        return bool(self.hwnd) and bool(_user32().IsWindow(self.hwnd))


class PrintWindowGrabber:
    """用 PrintWindow 直接抓窗口内容。

    GDI 的 BitBlt 只能拿到「屏幕上看得见」的像素，窗口一旦被别的程序盖住就是黑的；
    PrintWindow 让窗口自己重绘一份，因此能拿到被遮挡的内容。代价是慢（约 30~40ms/帧）。
    """

    def __init__(self) -> None:
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
        self._hwnd = 0
        self._hdc = 0
        self._mdc = 0
        self._bmp = None
        self._size = (0, 0)
        self._buf = None

    def _ensure(self, hwnd: int, w: int, h: int) -> None:
        if self._hwnd != hwnd:
            self.close()
            self._hwnd = hwnd
            self._hdc = self._user32.GetDC(wintypes.HWND(hwnd))
            self._mdc = self._gdi32.CreateCompatibleDC(self._hdc)
        if self._size != (w, h) or not self._bmp:
            if self._bmp:
                self._gdi32.DeleteObject(self._bmp)
            self._bmp = self._gdi32.CreateCompatibleBitmap(self._hdc, w, h)
            self._gdi32.SelectObject(self._mdc, self._bmp)
            self._size = (w, h)
            self._buf = ctypes.create_string_buffer(w * h * 4)

    def grab_region(self, hwnd: int, x: int, y: int, w: int, h: int) -> np.ndarray:
        """x/y 为屏幕坐标，返回该区域的 RGB 数组。"""
        rc = wintypes.RECT()
        if not self._user32.GetClientRect(wintypes.HWND(hwnd), ctypes.byref(rc)):
            raise OSError("GetClientRect 失败")
        cw, ch = int(rc.right), int(rc.bottom)
        if cw <= 0 or ch <= 0:
            raise OSError("窗口客户区为空")

        pt = _POINT(0, 0)
        if not self._user32.ClientToScreen(wintypes.HWND(hwnd), ctypes.byref(pt)):
            raise OSError("ClientToScreen 失败")

        self._ensure(hwnd, cw, ch)
        if not self._user32.PrintWindow(wintypes.HWND(hwnd), self._mdc, 2):
            raise OSError("PrintWindow 失败")

        bi = _BITMAPINFO()
        bi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bi.bmiHeader.biWidth = cw
        bi.bmiHeader.biHeight = -ch
        bi.bmiHeader.biPlanes = 1
        bi.bmiHeader.biBitCount = 32
        bi.bmiHeader.biCompression = 0
        if not self._gdi32.GetDIBits(
            self._mdc, self._bmp, 0, ch, self._buf, ctypes.byref(bi), DIB_RGB_COLORS
        ):
            raise OSError("GetDIBits 失败")

        arr = np.frombuffer(self._buf, dtype=np.uint8, count=cw * ch * 4).reshape(ch, cw, 4)
        rx = int(x - pt.x)
        ry = int(y - pt.y)
        rx = max(0, min(rx, cw - 1))
        ry = max(0, min(ry, ch - 1))
        rw = max(1, min(w, cw - rx))
        rh = max(1, min(h, ch - ry))
        return arr[ry:ry + rh, rx:rx + rw, 2::-1].copy()

    def close(self) -> None:
        try:
            if self._bmp:
                self._gdi32.DeleteObject(self._bmp)
                self._bmp = None
            if self._mdc:
                self._gdi32.DeleteDC(self._mdc)
                self._mdc = 0
            if self._hdc:
                self._user32.ReleaseDC(wintypes.HWND(self._hwnd), self._hdc)
                self._hdc = 0
        except OSError:
            pass
        self._hwnd = 0
        self._size = (0, 0)
