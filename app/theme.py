"""兼容层：真正的主题定义在 `app/ui/theme.py`。

保留这个模块是为了让 `main.py` 等旧入口的导入继续有效。
"""

from __future__ import annotations

from .ui.theme import (  # noqa: F401
    ACCENT,
    ACCENT_DK,
    ACCENT_SOFT,
    ALLY,
    ALLY_SOFT,
    BG_BOT,
    BG_TOP,
    GREEN,
    GREEN_SOFT,
    INK,
    INK_SOFT,
    INSET,
    LINE,
    LINE_SOFT,
    MUTED,
    QSS,
    RADIUS_CARD,
    RADIUS_CTRL,
    RED,
    RED_SOFT,
    SURFACE,
    SURFACE_2,
)

# 旧名字
ACCENT_DARK = ACCENT_DK
