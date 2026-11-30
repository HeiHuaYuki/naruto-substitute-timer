"""界面主题：浅色拟态（neumorphism）设计令牌 + 全局 QSS。

集中管理配色、圆角、字号。想换配色只改这里的常量即可，
所有界面组件都从这里取色，避免散落的硬编码。
"""

from __future__ import annotations

# ---------------------------------------------------------------- 配色
BG_TOP = "#EFF2F8"
BG_BOT = "#E3E8F2"
SURFACE = "#F7F9FC"
SURFACE_2 = "#FDFEFF"
INSET = "#E9EDF5"

LINE = "#DDE3EE"
LINE_SOFT = "#E8EDF5"

INK = "#2A3140"
INK_SOFT = "#58627A"
MUTED = "#8B93A6"

ACCENT = "#FF6B2C"
ACCENT_DK = "#E4581B"
ACCENT_SOFT = "#FFEFE6"

ALLY = "#2AA4DB"
ALLY_SOFT = "#E7F4FB"

GREEN = "#17B26A"
GREEN_SOFT = "#E7F8F0"
RED = "#E5484D"
RED_SOFT = "#FDECEC"

# ---------------------------------------------------------------- 尺寸
RADIUS_CARD = 16
RADIUS_CTRL = 10
RADIUS_PILL = 999


QSS = f"""
/* ---------------------------------------------------------- 基础 */
* {{
    font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", sans-serif;
    font-size: 13px;
    color: {INK};
}}
QWidget#root {{
    background: qlineargradient(x1:0, y1:0, x2:0.6, y2:1,
        stop:0 {BG_TOP}, stop:1 {BG_BOT});
}}
QToolTip {{
    background: {SURFACE_2};
    color: {INK};
    border: 1px solid {LINE};
    border-radius: 6px;
    padding: 5px 8px;
}}

/* ---------------------------------------------------------- 卡片 */
QFrame#card {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 {SURFACE_2}, stop:1 {SURFACE});
    border: 1px solid {LINE};
    border-radius: {RADIUS_CARD}px;
}}
QFrame#cardRaised {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 {SURFACE_2}, stop:1 {SURFACE});
    border: 1px solid {LINE};
    border-radius: {RADIUS_CARD + 2}px;
}}
QLabel#cardTitle {{
    color: {INK};
    font-size: 14px;
    font-weight: 600;
}}
QLabel#sectionLabel {{
    color: {MUTED};
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 1px;
}}
QLabel#hint {{ color: {MUTED}; font-size: 12px; }}
QLabel#pattern {{
    color: {INK_SOFT};
    font-family: "Consolas", monospace;
    font-size: 18px;
    font-weight: 700;
    letter-spacing: 4px;
}}
QLabel#value {{ color: {INK_SOFT}; font-size: 12px; }}
QLabel#metric {{
    color: {INK};
    font-size: 22px;
    font-weight: 700;
}}
QLabel#bigTimer {{ font-size: 44px; font-weight: 700; color: {ACCENT}; }}
QLabel#bigTimerReady {{ font-size: 38px; font-weight: 700; color: {GREEN}; }}
QLabel#bigTimerIdle {{ font-size: 28px; font-weight: 600; color: #B4BCCC; }}

/* ---------------------------------------------------------- 按钮 */
QPushButton {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 {SURFACE_2}, stop:1 {INSET});
    border: 1px solid {LINE};
    border-radius: {RADIUS_CTRL}px;
    padding: 7px 14px;
    color: {INK_SOFT};
    font-weight: 500;
}}
QPushButton:hover {{
    border-color: #F2B79B;
    color: {ACCENT_DK};
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #FFFFFF, stop:1 {ACCENT_SOFT});
}}
QPushButton:pressed {{
    background: {INSET};
    padding-top: 8px;
    padding-bottom: 6px;
}}
QPushButton:disabled {{
    color: #B8BFCD;
    border-color: {LINE_SOFT};
    background: #F4F6FA;
}}

QPushButton#primary {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #FF8A54, stop:1 {ACCENT});
    border: 1px solid {ACCENT_DK};
    color: #FFFFFF;
    font-weight: 700;
    font-size: 14px;
    padding: 11px 28px;
    border-radius: 12px;
}}
QPushButton#primary:hover {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #FF9B6B, stop:1 #FF7A3E);
    border-color: {ACCENT};
}}
QPushButton#primary:pressed {{ background: {ACCENT_DK}; padding-top: 12px; padding-bottom: 10px; }}
QPushButton#primary:disabled {{
    background: #F3D9CB; border-color: #EBC9B7; color: #FFFFFF;
}}

QPushButton#ghost {{
    background: {SURFACE_2};
    border: 1px solid {LINE};
    border-radius: 8px;
    padding: 5px 10px;
    font-size: 12px;
    font-weight: 500;
}}
QPushButton#ghost:hover {{ border-color: {ACCENT}; color: {ACCENT_DK}; background: {ACCENT_SOFT}; }}

QPushButton#danger {{
    background: {SURFACE_2};
    border: 1px solid #F0C9CB;
    color: {RED};
    border-radius: {RADIUS_CTRL}px;
    padding: 7px 16px;
}}
QPushButton#danger:hover {{ background: {RED_SOFT}; border-color: {RED}; }}
QPushButton#danger:disabled {{ color: #D9B5B7; border-color: {LINE_SOFT}; background: #F7F9FC; }}

/* 左侧导航 */
QPushButton#tab {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 12px;
    padding: 9px 12px;
    text-align: left;
    color: {MUTED};
    font-size: 13px;
    font-weight: 500;
}}
QPushButton#tab:hover {{ background: rgba(255,255,255,0.55); color: {INK_SOFT}; }}
QPushButton#tab:checked {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 rgba(255,107,44,0.14), stop:1 rgba(255,107,44,0.04));
    border: 1px solid rgba(255,107,44,0.28);
    color: {ACCENT_DK};
    font-weight: 700;
}}

/* ---------------------------------------------------------- 输入 */
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox {{
    background: {INSET};
    border: 1px solid {LINE};
    border-radius: 9px;
    padding: 6px 9px;
    selection-background-color: {ACCENT};
    selection-color: #FFFFFF;
}}
QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover, QComboBox:hover {{
    border-color: #C9D2E2;
}}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{
    border-color: {ACCENT};
    background: {SURFACE_2};
}}
QComboBox::drop-down {{ border: none; width: 20px; }}
QComboBox::down-arrow {{
    image: none;
    border-left: 4px solid transparent;
    border-right: 4px solid transparent;
    border-top: 5px solid {MUTED};
    margin-right: 8px;
}}
QComboBox QAbstractItemView {{
    border: 1px solid {LINE};
    border-radius: 10px;
    background: {SURFACE_2};
    padding: 4px;
    selection-background-color: {ACCENT_SOFT};
    selection-color: {ACCENT_DK};
    outline: none;
}}

QSpinBox::up-button, QDoubleSpinBox::up-button {{
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: 18px;
    border: none;
    background: transparent;
}}
QSpinBox::down-button, QDoubleSpinBox::down-button {{
    subcontrol-origin: border;
    subcontrol-position: bottom right;
    width: 18px;
    border: none;
    background: transparent;
}}
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover,
QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {{
    background: #DCE2EE;
    border-radius: 4px;
}}

/* ---------------------------------------------------------- 滑块 */
QSlider::groove:horizontal {{
    height: 6px;
    background: {INSET};
    border: 1px solid {LINE_SOFT};
    border-radius: 3px;
}}
QSlider::sub-page:horizontal {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 #FFB088, stop:1 {ACCENT});
    border-radius: 3px;
}}
QSlider::handle:horizontal {{
    width: 16px; height: 16px; margin: -6px 0;
    border-radius: 8px;
    background: {SURFACE_2};
    border: 2px solid {ACCENT};
}}
QSlider::handle:horizontal:hover {{ background: {ACCENT_SOFT}; }}

/* ---------------------------------------------------------- 日志 */
QPlainTextEdit#log {{
    background: {INSET};
    border: 1px solid {LINE};
    border-radius: 12px;
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 12px;
    color: {INK_SOFT};
    padding: 8px;
}}

/* ---------------------------------------------------------- 滚动条 */
QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{
    background: transparent; width: 10px; margin: 2px 0;
}}
QScrollBar::handle:vertical {{
    background: #C4CCDC; border-radius: 4px; min-height: 42px;
}}
QScrollBar::handle:vertical:hover {{ background: #A9B3C7; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QFrame#divider {{ background: {LINE}; max-height: 1px; border: none; }}
"""
