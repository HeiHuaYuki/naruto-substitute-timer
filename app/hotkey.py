"""全局快捷键（Win32 RegisterHotKey）。

不依赖第三方库：注册到当前线程的消息队列，通过 Qt 的原生事件过滤接收 WM_HOTKEY。
（WM_HOTKEY 没有窗口句柄，会被 Qt 的事件循环先取走，所以必须走事件过滤，
用 PeekMessage 轮询是拿不到的。）
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QApplication

WM_HOTKEY = 0x0312

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

_NAMED = {
    "SPACE": 0x20,
    "TAB": 0x09,
    "ENTER": 0x0D,
    "ESC": 0x1B,
    "ESCAPE": 0x1B,
    "INSERT": 0x2D,
    "DELETE": 0x2E,
    "HOME": 0x24,
    "END": 0x23,
    "PAGEUP": 0x21,
    "PAGEDOWN": 0x22,
    "UP": 0x26,
    "DOWN": 0x28,
    "LEFT": 0x25,
    "RIGHT": 0x27,
}


def parse_sequence(seq: str):
    """把 "CTRL+ALT+S" / "F8" 解析成 (modifiers, vk)，失败返回 None。"""
    if not seq:
        return None
    parts = [p.strip().upper() for p in str(seq).split("+") if p.strip()]
    mods = 0
    vk = 0
    for part in parts:
        if part in ("CTRL", "CONTROL"):
            mods |= MOD_CONTROL
        elif part == "ALT":
            mods |= MOD_ALT
        elif part == "SHIFT":
            mods |= MOD_SHIFT
        elif part in ("WIN", "META"):
            mods |= MOD_WIN
        else:
            vk = _vk_of(part)
    if not vk:
        return None
    return mods | MOD_NOREPEAT, vk


def _vk_of(name: str) -> int:
    if len(name) == 1 and name.isalnum():
        return ord(name)
    if name.startswith("F") and name[1:].isdigit():
        n = int(name[1:])
        if 1 <= n <= 24:
            return 0x70 + n - 1
    return _NAMED.get(name, 0)


def _make_filter(callback):
    from PySide6.QtCore import QAbstractNativeEventFilter

    class _NativeFilter(QAbstractNativeEventFilter):
        def nativeEventFilter(self, eventType, message):  # noqa: N802
            return callback(eventType, message)

    return _NativeFilter()


class HotkeyManager(QObject):
    """注册若干全局快捷键，按下时发出 activated(action)。"""

    activated = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._map: dict[int, str] = {}
        self._seq: dict[int, str] = {}
        self._next_id = 0xB100
        self._filter = _make_filter(self._on_native)
        app = QApplication.instance()
        if app is not None:
            app.installNativeEventFilter(self._filter)

    # ----------------------------------------------------------
    def apply(self, binding: dict[str, str]) -> list[str]:
        """重建绑定。binding: {action: 组合键}，返回注册失败的组合。"""
        self.clear()
        failed: list[str] = []
        for action, seq in binding.items():
            if not seq:
                continue
            parsed = parse_sequence(seq)
            if not parsed:
                failed.append(seq)
                continue
            hid = self._next_id
            mods, vk = parsed
            if not self._user32.RegisterHotKey(None, hid, mods, vk):
                failed.append(seq)
                continue
            self._next_id += 1
            self._map[hid] = action
            self._seq[hid] = seq
        return failed

    def clear(self) -> None:
        for hid in list(self._map):
            try:
                self._user32.UnregisterHotKey(None, hid)
            except Exception:
                pass
        self._map.clear()
        self._seq.clear()

    def describe(self) -> str:
        return " · ".join(f"{k} {v}" for v, k in self._seq.items())

    def shutdown(self) -> None:
        """注销热键并移除事件过滤器（务必在 Qt 退出前调用）。"""
        self.clear()
        app = QApplication.instance()
        if app is not None:
            try:
                app.removeNativeEventFilter(self._filter)
            except Exception:
                pass
        self._filter = None

    # ----------------------------------------------------------
    def _on_native(self, eventType, message):
        if self._filter is None:
            return False, 0
        try:
            label = eventType.decode() if isinstance(eventType, (bytes, bytearray)) else str(eventType)
            if "MSG" not in label:
                return False, 0
            msg = ctypes.cast(int(message), ctypes.POINTER(wintypes.MSG)).contents
            if msg.message == WM_HOTKEY:
                action = self._map.get(int(msg.wParam))
                if action:
                    # 推迟到事件循环，避免在原生回调里做重活
                    QTimer.singleShot(0, lambda a=action: self.activated.emit(a))
                    return True, 0
        except Exception:
            pass
        return False, 0
