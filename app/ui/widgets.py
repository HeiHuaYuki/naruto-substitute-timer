"""界面基础组件：卡片、拟态开关、导航、取色预览等。

这里只放「外观与交互」，不掺业务逻辑，主窗口通过属性/信号驱动。
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from ..analyzer import ChakraResult
from . import theme as T


# ---------------------------------------------------------------- 工具
def apply_shadow(widget: QWidget, blur: int = 28, dy: int = 6, alpha: int = 26) -> None:
    """给控件加柔和投影，营造拟态的层次感。"""
    eff = QGraphicsDropShadowEffect(widget)
    eff.setBlurRadius(blur)
    eff.setOffset(0, dy)
    eff.setColor(QColor(54, 66, 92, alpha))
    widget.setGraphicsEffect(eff)


def field(label: str, widget: QWidget, width: int = 84) -> QHBoxLayout:
    """一行「标签 + 控件」。"""
    row = QHBoxLayout()
    row.setSpacing(10)
    lab = QLabel(label)
    lab.setObjectName("hint")
    lab.setFixedWidth(width)
    row.addWidget(lab)
    row.addWidget(widget, 1)
    return row


# ---------------------------------------------------------------- 卡片
class Card(QFrame):
    """拟态卡片：标题 + 副标题 + 内容区。"""

    def __init__(self, title: str = "", subtitle: str = "", parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 15)
        lay.setSpacing(8)
        self._lay = lay
        self.body = lay

        if title:
            head = QHBoxLayout()
            head.setSpacing(8)
            lab = QLabel(title)
            lab.setObjectName("cardTitle")
            head.addWidget(lab)
            head.addStretch(1)
            self.head = head
            lay.addLayout(head)
        else:
            self.head = None

        if subtitle:
            hint = QLabel(subtitle)
            hint.setObjectName("hint")
            hint.setWordWrap(True)
            lay.addWidget(hint)


class Hint(QLabel):
    def __init__(self, text: str = "", parent=None) -> None:
        super().__init__(text, parent)
        self.setObjectName("hint")
        self.setWordWrap(True)


# ---------------------------------------------------------------- 拟态开关
class Toggle(QAbstractButton):
    """拟态滑动开关，带文字标签。

    API 与 QCheckBox 对齐（isChecked / setChecked / toggled），
    方便替换而不动业务代码。
    """

    def __init__(self, text: str = "", parent=None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setText(text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._offset = 0.0
        self._anim = None

    # -- 尺寸
    def sizeHint(self) -> QSize:  # noqa: N802
        fm = QFontMetricsF(self.font())
        w = 40 + 10 + (fm.horizontalAdvance(self.text()) + 4 if self.text() else 0)
        return QSize(int(w) + 4, 26)

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return self.sizeHint()

    # -- 动画
    def nextCheckState(self) -> None:  # noqa: N802
        super().nextCheckState()
        self._start_anim()

    def setChecked(self, checked: bool) -> None:  # noqa: N802
        super().setChecked(checked)
        self._offset = 1.0 if checked else 0.0
        self.update()

    def _start_anim(self) -> None:
        from PySide6.QtCore import QPropertyAnimation

        anim = QPropertyAnimation(self, b"offset", self)
        anim.setDuration(140)
        anim.setStartValue(self._offset)
        anim.setEndValue(1.0 if self.isChecked() else 0.0)
        anim.start()
        self._anim = anim

    # 供动画驱动
    def _get_offset(self) -> float:
        return self._offset

    def _set_offset(self, v: float) -> None:
        self._offset = float(v)
        self.update()

    from PySide6.QtCore import Property as _Property

    offset = _Property(float, _get_offset, _set_offset)

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        h = self.height()
        track = QRectF(0, (h - 22) / 2, 40, 22)
        on = self.isChecked()

        # 轨道
        p.setPen(Qt.PenStyle.NoPen)
        if on:
            p.setBrush(QColor(T.ACCENT))
        else:
            p.setBrush(QColor(T.INSET))
            p.setPen(QPen(QColor(T.LINE), 1))
        p.drawRoundedRect(track, 11, 11)

        # 滑块
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#FFFFFF"))
        kx = track.x() + 3 + (track.width() - 22) * self._offset
        p.drawEllipse(QRectF(kx, track.y() + 3, 16, 16))

        # 文字
        if self.text():
            p.setPen(QColor(T.INK_SOFT if self.isEnabled() else "#B8BFCD"))
            p.setFont(self.font())
            p.drawText(
                QRectF(track.right() + 10, 0, self.width() - track.width() - 10, h),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                self.text(),
            )


# ---------------------------------------------------------------- 数值滑块
class LabeledSlider(QWidget):
    """标签 + 滑块 + 数值，三件套。"""

    valueChanged = Signal(int)

    def __init__(self, label: str, lo: int, hi: int, value: int,
                 suffix: str = "", width: int = 84, parent=None) -> None:
        super().__init__(parent)
        self._suffix = suffix
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        lab = QLabel(label)
        lab.setObjectName("hint")
        lab.setFixedWidth(width)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(lo, hi)
        self.slider.setValue(value)
        self.value_label = QLabel(f"{value}{suffix}")
        self.value_label.setFixedWidth(42)
        self.value_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        self.value_label.setObjectName("value")
        row.addWidget(lab)
        row.addWidget(self.slider, 1)
        row.addWidget(self.value_label)
        self.slider.valueChanged.connect(self._on_change)

    def _on_change(self, v: int) -> None:
        self.value_label.setText(f"{v}{self._suffix}")
        self.valueChanged.emit(v)

    def value(self) -> int:
        return self.slider.value()

    def setValue(self, v: int) -> None:  # noqa: N802
        self.slider.setValue(v)

    def setToolTip(self, text: str) -> None:  # noqa: N802
        super().setToolTip(text)
        self.slider.setToolTip(text)


# ---------------------------------------------------------------- 导航
class TabRail(QWidget):
    """左侧竖向导航，配套 QStackedWidget。"""

    changed = Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setFixedWidth(104)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 4, 0, 4)
        lay.setSpacing(6)
        self._btns: list[QPushButton] = []
        self._lay = lay
        lay.addStretch(1)

    def add(self, text: str) -> None:
        btn = QPushButton(text)
        btn.setObjectName("tab")
        btn.setCheckable(True)
        btn.setAutoExclusive(True)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(lambda _=False, b=btn: self.changed.emit(self._btns.index(b)))
        self._lay.insertWidget(self._lay.count() - 1, btn)
        self._btns.append(btn)
        if len(self._btns) == 1:
            btn.setChecked(True)

    def setCurrent(self, index: int) -> None:  # noqa: N802
        if 0 <= index < len(self._btns):
            self._btns[index].setChecked(True)


# ---------------------------------------------------------------- 快捷键输入
class HotkeyField(QPushButton):
    """点一下，然后按下组合键即可录制。"""

    changed = Signal(str)

    _MODS = ("CTRL", "ALT", "SHIFT", "WIN")

    def __init__(self, key: str = "", parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("ghost")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._key = key
        self._capturing = False
        self._refresh()
        self.clicked.connect(self._begin)

    def key(self) -> str:
        return self._key

    def setKey(self, key: str) -> None:  # noqa: N802
        self._key = key or ""
        self._refresh()

    def _refresh(self) -> None:
        self.setText(self._key if self._key else "未设置")

    def _begin(self) -> None:
        self._capturing = True
        self.setText("按下组合键…")
        self.grabKeyboard()
        self.setFocus(Qt.FocusReason.OtherFocusReason)

    def _end(self) -> None:
        self._capturing = False
        self.releaseKeyboard()
        self._refresh()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if not self._capturing:
            super().keyPressEvent(event)
            return
        k = event.key()
        if k in (Qt.Key.Key_Escape,):
            self._end()
            return
        if k in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete):
            self._key = ""
            self.changed.emit("")
            self._end()
            return
        if k in (
            Qt.Key.Key_Control, Qt.Key.Key_Shift, Qt.Key.Key_Alt, Qt.Key.Key_Meta,
        ):
            return

        mods = event.modifiers()
        parts = []
        if mods & Qt.KeyboardModifier.ControlModifier:
            parts.append("CTRL")
        if mods & Qt.KeyboardModifier.AltModifier:
            parts.append("ALT")
        if mods & Qt.KeyboardModifier.ShiftModifier:
            parts.append("SHIFT")
        if mods & Qt.KeyboardModifier.MetaModifier:
            parts.append("WIN")

        name = self._key_name(k)
        if not name:
            return
        # 单字母/数字必须带修饰键，否则会抢走正常输入
        if not parts and len(name) == 1:
            self.setText("需要 Ctrl/Alt/Shift 组合")
            return
        self._key = "+".join(parts + [name])
        self.changed.emit(self._key)
        self._end()

    @staticmethod
    def _key_name(k: int) -> str:
        if Qt.Key.Key_F1 <= k <= Qt.Key.Key_F24:
            return f"F{k - Qt.Key.Key_F1 + 1}"
        if Qt.Key.Key_A <= k <= Qt.Key.Key_Z:
            return chr(k)
        if Qt.Key.Key_0 <= k <= Qt.Key.Key_9:
            return chr(k)
        special = {
            Qt.Key.Key_Space: "SPACE",
            Qt.Key.Key_Tab: "TAB",
            Qt.Key.Key_Return: "ENTER",
            Qt.Key.Key_Enter: "ENTER",
            Qt.Key.Key_Insert: "INSERT",
            Qt.Key.Key_Home: "HOME",
            Qt.Key.Key_End: "END",
            Qt.Key.Key_PageUp: "PAGEUP",
            Qt.Key.Key_PageDown: "PAGEDOWN",
        }
        return special.get(k, "")


# ---------------------------------------------------------------- 点阵
class ChakraDots(QWidget):
    """菱形点阵，显示当前查克拉点数。"""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._res: ChakraResult | None = None
        self._key = None
        self.setMinimumHeight(52)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_result(self, res: ChakraResult | None) -> None:
        key = (res.pattern(), res.count) if res else None
        if key == self._key:
            return
        self._key = key
        self._res = res
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        n = len(self._res.slots) if self._res and self._res.slots else 4
        w, h = self.width(), self.height()
        gap = 9
        size = min(28.0, max(13.0, (w - gap * (n - 1)) / n))
        total = size * n + gap * (n - 1)
        x0 = (w - total) / 2
        cy = h / 2
        for i in range(n):
            cx = x0 + i * (size + gap) + size / 2
            r = size / 2
            path = QPainterPath()
            path.moveTo(cx, cy - r)
            path.lineTo(cx + r * 0.74, cy)
            path.lineTo(cx, cy + r)
            path.lineTo(cx - r * 0.74, cy)
            path.closeSubpath()
            lit = bool(self._res and i < len(self._res.slots) and self._res.slots[i])
            if lit:
                p.setBrush(QColor("#FF8A3D"))
                p.setPen(QPen(QColor("#FFC9A3"), 1.4))
            else:
                p.setBrush(QColor("#E7EBF3"))
                p.setPen(QPen(QColor("#D2D8E4"), 1.4))
            p.drawPath(path)


# ---------------------------------------------------------------- 取色预览
def ndarray_to_qimage(rgb) -> QImage:
    import numpy as np

    arr = np.ascontiguousarray(rgb)
    h, w = arr.shape[:2]
    return QImage(arr.data, w, h, w * 3, QImage.Format.Format_RGB888).copy()


class PreviewArea(QWidget):
    """显示框选区域的实际像素，叠加槽位分割线；点击可指定该槽的取色点。"""

    point_set = Signal(int, float, float)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._img: QImage | None = None
        self._res: ChakraResult | None = None
        self._empty = "尚未取到画面"
        self._points: list | None = None
        self._allow_point = False
        self._pix_key = None
        self.setMinimumHeight(120)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def set_points(self, points, allow: bool) -> None:
        self._points = points
        self._allow_point = allow
        self.update()

    def _image_pos(self, pos):
        if not self._img:
            return None
        target = QRectF(1, 1, self.width() - 2, self.height() - 2)
        iw, ih = self._img.width(), self._img.height()
        if iw <= 0 or ih <= 0:
            return None
        scale = min(target.width() / iw, target.height() / ih)
        dw, dh = iw * scale, ih * scale
        dx = target.x() + (target.width() - dw) / 2
        dy = target.y() + (target.height() - dh) / 2
        if not (dx <= pos.x() <= dx + dw and dy <= pos.y() <= dy + dh):
            return None
        return (pos.x() - dx) / scale, (pos.y() - dy) / scale

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if not self._allow_point or not self._img:
            return
        hit = self._image_pos(event.position())
        if not hit:
            return
        ix, iy = hit
        n = len(self._res.slots) if self._res and self._res.slots else 4
        iw, ih = self._img.width(), self._img.height()
        slot = max(0, min(n - 1, int(ix / iw * n)))
        self.point_set.emit(slot, ix / iw, iy / ih)

    def set_frame(self, rgb, res: ChakraResult | None) -> None:
        # 像素没变就不重建 QImage，省掉每帧的转换开销
        key = None
        if rgb is not None:
            try:
                key = (rgb.shape, hash(rgb.tobytes()))
            except Exception:
                key = None
        if key is not None and key == self._pix_key and res is self._res:
            return
        self._pix_key = key
        self._img = ndarray_to_qimage(rgb) if rgb is not None else None
        self._res = res
        self.update()

    def clear(self, text: str = "尚未取到画面") -> None:
        if self._img is None and self._empty == text:
            return
        self._img = None
        self._res = None
        self._empty = text
        self._pix_key = None
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0, 0, self.width(), self.height())

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#171B24"))
        p.drawRoundedRect(rect, 12, 12)

        if not self._img:
            p.setPen(QColor(120, 128, 145))
            p.setFont(QFont("Microsoft YaHei UI", 10))
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._empty)
            return

        target = rect.adjusted(1, 1, -1, -1)
        iw, ih = self._img.width(), self._img.height()
        scale = min(target.width() / iw, target.height() / ih)
        dw, dh = iw * scale, ih * scale
        dx = target.x() + (target.width() - dw) / 2
        dy = target.y() + (target.height() - dh) / 2
        draw_rect = QRectF(dx, dy, dw, dh)

        p.drawImage(draw_rect, self._img)

        n = len(self._res.slots) if self._res and self._res.slots else 0
        if n > 1:
            p.setPen(QPen(QColor(255, 255, 255, 70), 1, Qt.PenStyle.DashLine))
            for i in range(1, n):
                x = dx + dw * i / n
                p.drawLine(int(x), int(dy), int(x), int(dy + dh))

        if n:
            for i in range(n):
                lit = self._res.slots[i]
                x = dx + dw * i / n
                wseg = dw / n
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(T.GREEN) if lit else QColor(110, 118, 136))
                p.drawRoundedRect(QRectF(x + 2, dy - 5, max(1.0, wseg - 4), 3.5), 1.6, 1.6)

        if self._allow_point and self._points:
            for i, pt in enumerate(self._points):
                if not pt or len(pt) < 2:
                    continue
                px = dx + float(pt[0]) * dw
                py = dy + float(pt[1]) * dh
                R = 7
                p.setPen(QPen(QColor(0, 0, 0, 190), 3.6))
                p.drawLine(int(px - R), int(py), int(px + R), int(py))
                p.drawLine(int(px), int(py - R), int(px), int(py + R))
                p.setPen(QPen(QColor(255, 235, 70, 255), 1.7))
                p.drawLine(int(px - R), int(py), int(px + R), int(py))
                p.drawLine(int(px), int(py - R), int(px), int(py + R))
                p.setFont(QFont("Consolas", 7, QFont.Weight.Bold))
                p.setPen(QColor(0, 0, 0, 200))
                p.drawText(int(px + 7), int(py - 4), str(i + 1))
                p.setPen(QColor(255, 235, 70, 255))
                p.drawText(int(px + 6), int(py - 5), str(i + 1))

        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 26), 1))
        p.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 12, 12)


# ---------------------------------------------------------------- 滚轮守卫
class WheelGuard(QObject):
    """让无焦点的数值框忽略滚轮，避免滚动页面时误改参数。"""

    def eventFilter(self, obj, event):  # noqa: N802
        if event.type() == QEvent.Type.Wheel and not obj.hasFocus():
            event.ignore()
            return True
        return super().eventFilter(obj, event)
