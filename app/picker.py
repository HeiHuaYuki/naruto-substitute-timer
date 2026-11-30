"""全屏区域框选器。"""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QWidget

from .capture import grab_fullscreen
from .config import Region
from .theme import ACCENT


def ndarray_to_qimage(rgb: np.ndarray) -> QImage:
    h, w = rgb.shape[:2]
    rgb = np.ascontiguousarray(rgb)
    img = QImage(rgb.data, w, h, w * 3, QImage.Format.Format_RGB888)
    return img.copy()


class RegionPicker(QWidget):
    """铺满主屏的半透明框选层，返回物理像素坐标。"""

    picked = Signal(object)  # Region
    cancelled = Signal()

    def __init__(self, title: str = "拖拽框选区域") -> None:
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        scr = QGuiApplication.primaryScreen()
        self._dpr = float(scr.devicePixelRatio()) if scr else 1.0
        self._geo = scr.geometry() if scr else QRect(0, 0, 1920, 1080)
        self.setGeometry(self._geo)

        self._title = title
        self._bg = QPixmap.fromImage(ndarray_to_qimage(grab_fullscreen()))
        self._origin: QPoint | None = None
        self._cursor = QPoint(0, 0)
        self._sel: QRect | None = None

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.activateWindow()
        self.setFocus(Qt.FocusReason.OtherFocusReason)

    # ----------------------------------------------------------
    def _sel_rect(self) -> QRect | None:
        if self._origin is None:
            return None
        return QRect(self._origin, self._cursor).normalized()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        # 背景：整屏截图 + 暗化
        p.drawPixmap(self.rect(), self._bg)
        p.fillRect(self.rect(), QColor(10, 14, 22, 125))

        sel = self._sel or self._sel_rect()

        if sel and sel.width() > 2 and sel.height() > 2:
            # 还原选区亮度
            src = QRect(
                int(sel.x() * self._dpr),
                int(sel.y() * self._dpr),
                max(1, int(sel.width() * self._dpr)),
                max(1, int(sel.height() * self._dpr)),
            )
            p.drawPixmap(sel, self._bg, src)

            pen = QPen(QColor(ACCENT), 2)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(sel)

            # 四角标记
            p.setPen(QPen(QColor("#FFFFFF"), 3))
            L = 14
            for cx, cy, dx, dy in (
                (sel.left(), sel.top(), 1, 1),
                (sel.right(), sel.top(), -1, 1),
                (sel.left(), sel.bottom(), 1, -1),
                (sel.right(), sel.bottom(), -1, -1),
            ):
                p.drawLine(cx, cy, cx + dx * L, cy)
                p.drawLine(cx, cy, cx, cy + dy * L)

            # 尺寸标签
            label = f"{int(sel.width() * self._dpr)} × {int(sel.height() * self._dpr)}"
            f = QFont("Microsoft YaHei UI", 10)
            f.setBold(True)
            p.setFont(f)
            tw = p.fontMetrics().horizontalAdvance(label) + 16
            ty = sel.top() - 12 if sel.top() > 34 else sel.bottom() + 12
            p.setBrush(QColor(ACCENT))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(QRect(sel.left(), ty - 12, tw, 24), 6, 6)
            p.setPen(QColor("#FFFFFF"))
            p.drawText(QRect(sel.left(), ty - 12, tw, 24), Qt.AlignmentFlag.AlignCenter, label)

        # 顶部提示条
        self._draw_hint(p, sel)

    def _draw_hint(self, p: QPainter, sel: QRect | None) -> None:
        text = self._title + "  |  拖拽鼠标选择，Enter 确认，Esc 取消"
        if sel and sel.width() > 2:
            text = "Enter 确认 · Esc 取消 · 继续拖拽可重画"
        f = QFont("Microsoft YaHei UI", 11)
        f.setBold(True)
        p.setFont(f)
        w = p.fontMetrics().horizontalAdvance(text) + 40
        bar = QRect(int((self.width() - w) / 2), 26, w, 40)
        p.setBrush(QColor(20, 24, 34, 225))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(bar, 10, 10)
        p.setPen(QColor("#FFFFFF"))
        p.drawText(bar, Qt.AlignmentFlag.AlignCenter, text)

    # ----------------------------------------------------------
    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._origin = event.position().toPoint()
            self._cursor = self._origin
            self._sel = None
            self.update()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        self._cursor = event.position().toPoint()
        if self._origin is not None:
            self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            return
        rect = self._sel_rect()
        if rect and rect.width() > 4 and rect.height() > 4:
            self._sel = rect
        self.update()

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        self._confirm()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        key = event.key()
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._confirm()
        elif key == Qt.Key.Key_Escape:
            self.cancelled.emit()
            self.close()

    # ----------------------------------------------------------
    def _confirm(self) -> None:
        sel = self._sel or self._sel_rect()
        if not sel or sel.width() < 4 or sel.height() < 4:
            return
        x = int(self._geo.x() + sel.x() * self._dpr)
        y = int(self._geo.y() + sel.y() * self._dpr)
        w = int(sel.width() * self._dpr)
        h = int(sel.height() * self._dpr)
        self.picked.emit(Region(x, y, w, h))
        self.close()
