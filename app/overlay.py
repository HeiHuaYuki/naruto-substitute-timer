"""置顶悬浮倒计时窗。

左右两栏：左=我方，右=敌方。可配置显示项、圆角、配色、紧凑模式与自动淡出。
"""

from __future__ import annotations

import ctypes

from PySide6.QtCore import QPoint, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetricsF,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import QWidget

ACCENT = QColor("#FF6B2C")
ALLY = QColor("#2AA4DB")
GREEN = QColor("#17B26A")
IDLE = QColor("#5A6274")

GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_NOACTIVATE = 0x08000000


class Overlay(QWidget):
    """无边框半透明计时窗，可拖动、可点击穿透，右上角带开关按钮。"""

    toggled = Signal(bool)

    def __init__(self, scale: int = 100, opacity: int = 60) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setWindowTitle("替身计时")

        # 外观选项
        self._scale = max(60, min(200, scale)) / 100.0
        self._opacity = max(10, min(100, int(opacity)))
        self._radius = 16
        self._show_label = True
        self._show_dots = True
        self._show_count = True
        self._show_bar = True
        self._compact = False
        self._auto_fade = True
        self._enemy_color = QColor(ACCENT)
        self._ally_color = QColor(ALLY)

        self._remaining = -1.0
        self._ally_remaining = -1.0
        self._total = 15.0
        self._enemy = ""
        self._armed = False
        self._hit = False
        self._ally_hit = False

        self._enemy_count = -1
        self._enemy_slots = 0
        self._ally_count = -1
        self._ally_slots = 0

        self._drag_off: QPoint | None = None
        self._click_through = False
        self._active = True
        self._flash = False
        self._last_key = None

        self._relayout()

    # ---------------------------------------------------------- 配置
    def configure(self, **kw) -> None:
        """批量更新外观。未知键会被忽略。"""
        aliases = {
            "scale": "_scale",
            "opacity": "_opacity",
            "radius": "_radius",
            "show_label": "_show_label",
            "show_dots": "_show_dots",
            "show_count": "_show_count",
            "show_bar": "_show_bar",
            "compact": "_compact",
            "auto_fade": "_auto_fade",
        }
        need_relayout = False
        for key, value in kw.items():
            if key in ("enemy_color", "ally_color"):
                setattr(self, f"_{key}", QColor(str(value)))
                continue
            attr = aliases.get(key)
            if not attr:
                continue
            if key == "scale":
                value = max(60, min(200, int(value))) / 100.0
            elif key == "opacity":
                value = max(10, min(100, int(value)))
            elif key == "radius":
                value = max(0, min(30, int(value)))
            else:
                value = bool(value)
            setattr(self, attr, value)
            need_relayout = True
        if need_relayout:
            self._relayout()
        self.update()

    def _relayout(self) -> None:
        s = self._scale
        if self._compact:
            bw, bh = 268, 62
        else:
            bw = 380
            bh = 12
            if self._show_label:
                bh += 18
            bh += 36
            if self._show_dots:
                bh += 22
            if self._show_bar:
                bh += 14
            bh += 12
        self.resize(int(bw * s), int(bh * s))

    def flash(self) -> None:
        from PySide6.QtCore import QTimer

        self._flash = True
        self.update()
        QTimer.singleShot(220, self._end_flash)

    def _end_flash(self) -> None:
        self._flash = False
        self.update()

    def set_active(self, active: bool) -> None:
        if active == self._active:
            return
        self._active = active
        self.update()

    def _button_rect(self) -> QRectF:
        s = self._scale
        r = 11 * s
        return QRectF(self.width() - r * 2 - 8 * s, 8 * s, r * 2, r * 2)

    def apply_opacity(self, opacity: int) -> None:
        self._opacity = max(10, min(100, int(opacity)))
        self.update()

    def apply_scale(self, scale: int) -> None:
        self._scale = max(60, min(200, scale)) / 100.0
        self._relayout()
        self.update()

    def set_click_through(self, on: bool) -> None:
        self._click_through = on
        if not self.isVisible():
            return
        try:
            hwnd = int(self.winId())
            user32 = ctypes.windll.user32
            ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            if on:
                ex |= WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE
            else:
                ex &= ~(WS_EX_TRANSPARENT | WS_EX_NOACTIVATE)
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex)
        except Exception:
            pass

    def update_state(
        self,
        remaining: float,
        total: float,
        armed: bool,
        enemy: str = "",
        ally_remaining: float = -1.0,
        ally_hit: bool = False,
        enemy_count: int = -1,
        enemy_slots: int = 0,
        ally_count: int = -1,
        ally_slots: int = 0,
    ) -> None:
        key = (
            round(remaining, 2), round(ally_remaining, 2), armed, enemy, ally_hit,
            enemy_count, enemy_slots, ally_count, ally_slots, round(total, 2),
        )
        if key == self._last_key:
            return
        self._last_key = key
        self._remaining = remaining
        self._ally_remaining = ally_remaining
        self._total = max(0.1, total)
        self._armed = armed
        self._enemy = enemy
        self._ally_hit = ally_hit
        self._enemy_count = enemy_count
        self._enemy_slots = max(0, enemy_slots)
        self._ally_count = ally_count
        self._ally_slots = max(0, ally_slots)
        if remaining > 0:
            self._hit = True
        if not armed:
            self._hit = False
        self.update()

    # ---------------------------------------------------------- 绘制
    def _accent(self) -> QColor:
        if self._remaining > 0 or self._ally_remaining > 0:
            return self._enemy_color
        ready = self._armed and (
            (self._remaining <= 0 and self._hit)
            or (self._ally_remaining <= 0 and self._ally_hit)
        )
        return GREEN if ready else IDLE

    def _bg_alpha(self) -> int:
        alpha = 255 * self._opacity / 100.0
        if not self._active:
            alpha *= 0.7
        elif self._auto_fade and self._armed and not self._is_counting():
            alpha *= 0.45
        return int(max(18, min(255, alpha)))

    def _is_counting(self) -> bool:
        return self._remaining > 0 or self._ally_remaining > 0

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        w, h = self.width(), self.height()
        s = self._scale
        r = self._radius * s
        body = QRectF(1, 1, w - 2, h - 2)

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(10, 14, 22, self._bg_alpha()))
        p.drawRoundedRect(body, r, r)

        # 顶部渐变条：左我方色 → 右敌方色
        strip = QRectF(1, 1, w - 2, 3 * s)
        grad = QLinearGradient(strip.topLeft(), strip.topRight())
        grad.setColorAt(0.0, self._tint(self._ally_color, 230))
        grad.setColorAt(0.5, QColor(130, 140, 160, 110))
        grad.setColorAt(1.0, self._tint(self._enemy_color, 230))
        p.setBrush(grad)
        p.drawRoundedRect(strip, 1.5, 1.5)

        if self._compact:
            self._paint_compact(p, w, h, s)
        else:
            self._paint_columns(p, w, h, s)

        if self._flash:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(255, 214, 64, 235), 3.0))
            p.drawRoundedRect(body.adjusted(1.5, 1.5, -1.5, -1.5), r, r)

        self._draw_button(p, self._accent())

    @staticmethod
    def _tint(c: QColor, a: int) -> QColor:
        return QColor(c.red(), c.green(), c.blue(), a)

    # ---- 两栏
    def _paint_columns(self, p: QPainter, w: float, h: float, s: float) -> None:
        muted = not self._active
        p.setPen(QPen(QColor(255, 255, 255, 26), 1))
        p.drawLine(
            QRectF(w / 2, 12 * s, 0, h - 24 * s).topLeft(),
            QRectF(w / 2, h - 12 * s, 0, 0).topLeft(),
        )
        p.setPen(Qt.PenStyle.NoPen)

        cw = w / 2
        self._draw_col(
            p, 0, cw, "我方", self._ally_remaining, self._ally_hit,
            self._ally_count, self._ally_slots, self._ally_color, muted,
        )
        self._draw_col(
            p, cw, cw, "敌方", self._remaining, self._hit,
            self._enemy_count, self._enemy_slots, self._enemy_color, muted,
        )

    def _draw_col(
        self, p: QPainter, left: float, width: float,
        label: str, remaining: float, hit: bool,
        count: int, slots: int, color: QColor, muted: bool,
    ) -> None:
        s = self._scale
        counting = remaining > 0 and not muted
        ready = remaining <= 0 and hit and not muted
        y = 12 * s

        if self._show_label:
            p.setPen(QColor(155, 163, 178, 190 if muted else 240))
            f = QFont("Microsoft YaHei UI", max(7, int(9 * s)))
            p.setFont(f)
            p.drawText(
                QRectF(left, y, width, 16 * s),
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
                label,
            )
            y += 18 * s

        if counting:
            text = f"{remaining:.1f}"
            p.setPen(color)
            f2 = QFont("Consolas", max(13, int(21 * s)))
            f2.setBold(True)
        elif ready:
            text = "可替身"
            p.setPen(GREEN)
            f2 = QFont("Microsoft YaHei UI", max(9, int(13 * s)))
            f2.setBold(True)
        elif muted:
            text = "已暂停"
            p.setPen(QColor(132, 140, 158))
            f2 = QFont("Microsoft YaHei UI", max(9, int(12 * s)))
            f2.setBold(True)
        elif not self._armed:
            text = "待机"
            p.setPen(QColor(122, 130, 148))
            f2 = QFont("Microsoft YaHei UI", max(9, int(12 * s)))
            f2.setBold(True)
        else:
            text = "监视中"
            p.setPen(QColor(112, 120, 138))
            f2 = QFont("Microsoft YaHei UI", max(9, int(11 * s)))
            f2.setBold(True)
        p.setFont(f2)
        p.drawText(
            QRectF(left, y, width, 36 * s),
            Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
            text,
        )
        y += 36 * s

        if self._show_dots:
            self._draw_chakra(p, left + width / 2, y + 2 * s, count, slots, color, muted)
            y += 22 * s

        if self._show_bar:
            bar = QRectF(left + 14 * s, y + 3 * s, width - 28 * s, 8 * s)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 26 if self._armed else 14))
            p.drawRoundedRect(bar, 4 * s, 4 * s)
            if self._total > 0 and not muted:
                if counting:
                    ratio = max(0.0, min(1.0, remaining / self._total))
                elif ready:
                    ratio = 1.0
                else:
                    ratio = 0.0
                if ratio > 0.001:
                    fill = QRectF(bar.x(), bar.y(), bar.width() * ratio, bar.height())
                    g = QLinearGradient(fill.topLeft(), fill.topRight())
                    c = color if counting else (GREEN if ready else IDLE)
                    g.setColorAt(0.0, c.lighter(118))
                    g.setColorAt(1.0, c)
                    p.setBrush(g)
                    p.drawRoundedRect(fill, 4 * s, 4 * s)

    # ---- 紧凑：只有数字
    def _paint_compact(self, p: QPainter, w: float, h: float, s: float) -> None:
        muted = not self._active
        cw = w / 2
        for i, (remaining, hit, color) in enumerate((
            (self._ally_remaining, self._ally_hit, self._ally_color),
            (self._remaining, self._hit, self._enemy_color),
        )):
            counting = remaining > 0 and not muted
            ready = remaining <= 0 and hit and not muted
            left = i * cw
            if counting:
                text, pen = f"{remaining:.1f}", color
                f = QFont("Consolas", max(14, int(24 * s)))
            elif ready:
                text, pen = "就绪", GREEN
                f = QFont("Microsoft YaHei UI", max(10, int(15 * s)))
            elif muted:
                text, pen = "—", QColor(132, 140, 158)
                f = QFont("Microsoft YaHei UI", max(10, int(15 * s)))
            else:
                text, pen = "·", QColor(112, 120, 138)
                f = QFont("Microsoft YaHei UI", max(10, int(15 * s)))
            f.setBold(True)
            p.setFont(f)
            p.setPen(pen)
            p.drawText(
                QRectF(left, 4 * s, cw, h - 14 * s),
                Qt.AlignmentFlag.AlignCenter,
                text,
            )

        p.setPen(Qt.PenStyle.NoPen)
        for i, color in enumerate((self._ally_color, self._enemy_color)):
            p.setBrush(self._tint(color, 210))
            p.drawRoundedRect(
                QRectF(i * cw + 14 * s, h - 8 * s, cw - 28 * s, 3 * s), 1.5, 1.5
            )

    def _draw_chakra(
        self, p: QPainter, cx: float, top: float,
        count: int, slots: int, color: QColor, muted: bool,
    ) -> None:
        """一排勾玉点 + 点数文本，如 ●●●○ 3/4。"""
        s = self._scale
        if slots <= 0:
            p.setPen(QColor(112, 120, 138))
            f = QFont("Microsoft YaHei UI", max(7, int(9 * s)))
            p.setFont(f)
            p.drawText(
                QRectF(cx - 60 * s, top - 3 * s, 120 * s, 14 * s),
                Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
                "查克拉 —",
            )
            return

        n = min(slots, 8)
        d = 5.6 * s
        gap = 4.2 * s
        span = n * d + (n - 1) * gap
        label = ""
        tw = 0.0
        if self._show_count:
            label = f"{count}/{n}" if count >= 0 else f"—/{n}"
            f = QFont("Consolas", max(7, int(9 * s)))
            p.setFont(f)
            tw = QFontMetricsF(f).horizontalAdvance(label)
        total_w = span + ((7 * s + tw) if label else 0)
        x = cx - total_w / 2

        for i in range(n):
            filled = 0 <= i < count and not muted
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color if filled else QColor(255, 255, 255, 46))
            p.drawEllipse(QRectF(x + i * (d + gap), top, d, d))

        if label:
            p.setPen(color if not muted else QColor(132, 140, 158))
            p.drawText(
                QRectF(x + span + 7 * s, top - 3 * s, tw + 2, 12 * s),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                label,
            )

    def _draw_button(self, p: QPainter, accent: QColor) -> None:
        btn = self._button_rect()
        if self._click_through:
            p.setBrush(QColor(90, 98, 112, 90))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(btn)
            return
        p.setBrush(accent if self._active else QColor(96, 104, 120, 230))
        p.setPen(QPen(QColor(255, 255, 255, 60), 1))
        p.drawEllipse(btn)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 235))
        cx, cy = btn.center().x(), btn.center().y()
        r = btn.width() / 2
        if self._active:
            bw = r * 0.22
            bh = r * 0.72
            p.drawRoundedRect(QRectF(cx - r * 0.34, cy - bh / 2, bw, bh), bw / 2, bw / 2)
            p.drawRoundedRect(QRectF(cx + r * 0.12, cy - bh / 2, bw, bh), bw / 2, bw / 2)
        else:
            tri = QPainterPath()
            tri.moveTo(cx - r * 0.26, cy - r * 0.42)
            tri.lineTo(cx + r * 0.42, cy)
            tri.lineTo(cx - r * 0.26, cy + r * 0.42)
            tri.closeSubpath()
            p.drawPath(tri)

    # ----------------------------------------------------------
    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton or self._click_through:
            return
        if self._button_rect().contains(event.position()):
            self._active = not self._active
            self.toggled.emit(self._active)
            self.update()
            return
        self._drag_off = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_off is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_off)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag_off = None
