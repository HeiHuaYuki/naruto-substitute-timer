"""主窗口。"""

from __future__ import annotations

import html
import threading
import time
import winsound

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QGuiApplication,
    QFont,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QIcon,
)
from PySide6.QtWidgets import (
    QGridLayout,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .analyzer import (
    ChakraResult,
    analyze_chakra,
    classify_pixel,
    detect_slot_count,
    health_check,
    learn_ranges,
)
from .capture import (
    PrintWindowGrabber,
    find_window,
    grab_fullscreen,
    make_grabber,
    window_client_origin,
    window_client_size,
)
from .config import APP_DIR, Config, Region
from .engine import Monitor, map_region
from .hotkey import HotkeyManager
from .overlay import Overlay
from .picker import RegionPicker, ndarray_to_qimage
from .theme import ACCENT, GREEN, MUTED
from .ui import theme as T
from .ui.widgets import (
    Card,
    ChakraDots,
    HotkeyField,
    LabeledSlider,
    PreviewArea,
    TabRail,
    Toggle,
    WheelGuard,
    apply_shadow,
    field,
)

REGION_FIELDS = {
    "enemy_chakra": ("敌方查克拉条(右)", True),
    "ally_chakra": ("我方查克拉条(左)", False),
    "hint_region": ("点穴提示点", False),
    "record_region": ("通灵/秘卷区", False),
}

SIDE_OPTIONS = [
    ("auto", "敌方在右侧（默认）"),
    ("left", "敌方在左侧"),
]


# ---------------------------------------------------------------------------
# 主窗口
# ---------------------------------------------------------------------------

class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.cfg = Config.load()
        self.monitor: Monitor | None = None
        self.overlay: Overlay | None = None
        self._picker: RegionPicker | None = None
        self._region_labels: dict[str, QLabel] = {}
        self._hit_r = False
        self._hit_l = False
        self._enemy_name = ""
        self._running = False
        self._syncing = False
        self._learn_busy = False
        self._learn_grab = None
        self._learn_side = "right"
        self._learn_samples: list = []
        self._learn_last: list = []
        self._learn_tick_n = 0
        self._learn_pw = None
        self._learn_bad = 0
        self._hotkeys = HotkeyManager(self)
        self._hotkeys.activated.connect(self._on_hotkey)
        app = QGuiApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self._hotkeys.shutdown)
        self._ui_cache: dict[str, str] = {}
        self._perf_tick = 0

        self.setWindowTitle("火影忍者 · 替身计时器")
        self.setMinimumSize(1150, 700)
        avail = QGuiApplication.primaryScreen().availableGeometry()
        self.resize(min(1280, max(1150, avail.width() - 80)),
                    min(900, max(700, avail.height() - 60)))
        self.setWindowIcon(self._make_icon())

        self._build_ui()
        self._install_wheel_guard()
        self._sync_from_cfg()
        self._connect_ui()
        self._apply_overlay_style()
        self._apply_hotkeys()
        # 上次勾了「显示悬浮窗」就直接还原出来，保持开关状态一致
        if self.cfg.overlay_enabled:
            QTimer.singleShot(0, self._show_overlay_on_start)
        self._log("info", "就绪。先标定查克拉条区域，再点开始监控。")

    # ------------------------------------------------------------ icon
    @staticmethod
    def _make_icon() -> QIcon:
        pm = QPixmap(64, 64)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(ACCENT))
        p.drawRoundedRect(QRectF(4, 4, 56, 56), 14, 14)
        p.setBrush(QColor("#FFFFFF"))
        path = QPainterPath()
        path.moveTo(32, 16)
        path.lineTo(48, 32)
        path.lineTo(32, 48)
        path.lineTo(16, 32)
        path.closeSubpath()
        p.drawPath(path)
        p.end()
        return QIcon(pm)

    # ------------------------------------------------------------ layout
    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(20, 18, 20, 16)
        outer.setSpacing(14)

        outer.addWidget(self._build_header())

        body = QHBoxLayout()
        body.setSpacing(16)
        body.addWidget(self._build_left(), 0)
        body.addWidget(self._build_right(), 1)
        outer.addLayout(body, 1)

    # ------------------------------------------------------------ header
    def _build_header(self) -> QWidget:
        bar = QFrame()
        bar.setObjectName("cardRaised")
        bar.setFixedHeight(76)
        apply_shadow(bar, 36, 9, 34)

        row = QHBoxLayout(bar)
        row.setContentsMargins(20, 0, 20, 0)
        row.setSpacing(14)

        logo = QLabel()
        logo.setPixmap(self._make_icon().pixmap(42, 42))
        row.addWidget(logo)

        col = QVBoxLayout()
        col.setSpacing(1)
        title = QLabel("火影忍者 · 替身计时器")
        tf = QFont("Microsoft YaHei UI", 16)
        tf.setBold(True)
        title.setFont(tf)
        sub = QLabel("查克拉下降即判定替身 · 左右两栏独立计时")
        sub.setObjectName("hint")
        col.addWidget(title)
        col.addWidget(sub)
        row.addLayout(col)
        row.addStretch(1)

        self.hotkey_hint = QLabel("")
        self.hotkey_hint.setObjectName("hint")
        row.addWidget(self.hotkey_hint)

        self.status_chip = QLabel("待机")
        self.status_chip.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_chip.setFixedHeight(30)
        self.status_chip.setMinimumWidth(94)
        self._style_chip(False)
        row.addWidget(self.status_chip)
        return bar

    def _style_chip(self, running: bool) -> None:
        if running:
            self.status_chip.setText("● 监控中")
            self.status_chip.setStyleSheet(
                f"background:{T.GREEN_SOFT};color:{T.GREEN};border:1px solid #BBE9D2;"
                "border-radius:15px;font-size:12px;font-weight:700;padding:0 14px;"
            )
        else:
            self.status_chip.setText("○ 待机")
            self.status_chip.setStyleSheet(
                f"background:{T.INSET};color:{T.MUTED};border:1px solid {T.LINE};"
                "border-radius:15px;font-size:12px;font-weight:700;padding:0 14px;"
            )

    # ------------------------------------------------------------ left
    def _build_left(self) -> QWidget:
        wrap = QWidget()
        lay = QHBoxLayout(wrap)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        self.rail = TabRail()
        for name in ("基础", "识别", "辅助", "悬浮窗"):
            self.rail.add(name)
        lay.addWidget(self.rail, 0, Qt.AlignmentFlag.AlignTop)

        self.stack = QStackedWidget()
        self.stack.setFixedWidth(428)
        self.stack.addWidget(self._page_basic())
        self.stack.addWidget(self._page_detect())
        self.stack.addWidget(self._page_assist())
        self.stack.addWidget(self._page_overlay())
        self.rail.changed.connect(self.stack.setCurrentIndex)
        lay.addWidget(self.stack, 0)
        return wrap

    @staticmethod
    def _page(*cards) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        col = QVBoxLayout(inner)
        col.setContentsMargins(2, 2, 6, 8)
        col.setSpacing(12)
        for c in cards:
            col.addWidget(c)
        col.addStretch(1)
        scroll.setWidget(inner)
        return scroll

    # ---- 基础
    def _page_basic(self) -> QWidget:
        card = Card("对局识别", "火影 1v1 视角固定：自己在左下、对方在右上，一般不用改。")
        self.combo_side = QComboBox()
        for key, label in SIDE_OPTIONS:
            self.combo_side.addItem(label, key)
        self.combo_side.setMinimumWidth(120)
        card.body.addLayout(field("敌方边位", self.combo_side))

        card2 = Card("区域标定", "点『标定』后全屏拖拽框选，查克拉条要框住全部勾玉。")
        for key, (name, required) in REGION_FIELDS.items():
            row = QHBoxLayout()
            row.setSpacing(6)
            lab = QLabel(name + (" *" if required else ""))
            lab.setObjectName("hint")
            lab.setFixedWidth(112)
            val = QLabel("未标定")
            val.setObjectName("value")
            btn = QPushButton("标定")
            btn.setObjectName("ghost")
            btn.setFixedWidth(48)
            btn.clicked.connect(lambda _=False, k=key: self._pick(k))
            row.addWidget(lab)
            row.addWidget(val, 1)
            row.addWidget(btn)
            if key == "ally_chakra":
                mbtn = QPushButton("⇄")
                mbtn.setObjectName("ghost")
                mbtn.setFixedWidth(26)
                mbtn.setToolTip("按右侧查克拉条镜像出左侧位置")
                mbtn.clicked.connect(self._mirror_chakra)
                row.addWidget(mbtn)
            self._region_labels[key] = val
            card2.body.addLayout(row)

        card2.body.addSpacing(2)
        bind_row = QHBoxLayout()
        bind_row.setSpacing(8)
        self.chk_bind = Toggle("跟随窗口")
        self.chk_bind.setToolTip("游戏窗口移动后，标定区域自动跟着平移")
        self.edit_keyword = QLineEdit()
        self.edit_keyword.setPlaceholderText("窗口标题关键字")
        self.edit_keyword.setMinimumWidth(88)
        bind_row.addWidget(self.chk_bind)
        bind_row.addWidget(self.edit_keyword, 1)
        card2.body.addLayout(bind_row)

        card3 = Card("使用顺序")
        for i, (step, desc) in enumerate((
            ("1", "标定敌方查克拉条（右上角那排勾玉）"),
            ("2", "点『抓一帧测试』，看点数是否和画面一致"),
            ("3", "对不上就点『学习颜色』，或挪一下取色点"),
            ("4", "开始监控，悬浮窗可拖到顺手的位置"),
        ), start=1):
            row = QHBoxLayout()
            row.setSpacing(8)
            badge = QLabel(step)
            badge.setFixedSize(20, 20)
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setStyleSheet(
                f"background:{T.ACCENT_SOFT};color:{T.ACCENT_DK};border-radius:10px;"
                "font-size:11px;font-weight:700;"
            )
            text = QLabel(desc)
            text.setObjectName("value")
            text.setWordWrap(True)
            row.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)
            row.addWidget(text, 1)
            card3.body.addLayout(row)
        return self._page(card, card2, card3)

    # ---- 识别
    def _page_detect(self) -> QWidget:
        card = Card(
            "识别参数",
            "按色判豆：暗青=空，亮蓝/赤金=有豆；出现「未知」该帧不更新。",
        )

        slots_row = QHBoxLayout()
        slots_row.setSpacing(8)
        lab_slot = QLabel("槽位数量")
        lab_slot.setObjectName("hint")
        lab_slot.setFixedWidth(84)
        self.spin_slots = QSpinBox()
        self.spin_slots.setRange(1, 8)
        self.spin_slots.setToolTip("必须和游戏里勾玉的实际个数一致：多数忍者 4 个，部分 6 个")
        btn_detect = QPushButton("检测")
        btn_detect.setObjectName("ghost")
        btn_detect.setFixedWidth(48)
        btn_detect.setToolTip("按当前画面自动识别勾玉个数")
        btn_detect.clicked.connect(self._detect_slots)
        slots_row.addWidget(lab_slot)
        slots_row.addWidget(self.spin_slots, 1)
        slots_row.addWidget(btn_detect)
        card.body.addLayout(slots_row)

        self.slider_tol = LabeledSlider("RGB 容差", 0, 60, 10)
        self.slider_tol.setToolTip(
            "颜色区间的上下放宽量。大量出现「未知」时调大，但太大会把空豆也算成有"
        )
        self.slider_tol.valueChanged.connect(lambda _: self._refresh_preview())
        card.body.addWidget(self.slider_tol)

        learn_row = QHBoxLayout()
        learn_row.setSpacing(8)
        self.btn_learn = QPushButton("学习颜色")
        self.btn_learn.setObjectName("primary")
        self.btn_learn.setFixedHeight(34)
        self.btn_learn.setToolTip(
            "按当前画面自动量出「空豆 / 有豆」两套 RGB 区间。采样约 2 秒，"
            "期间请让查克拉有变化（放替身或被打），否则只能采到一种状态"
        )
        self.btn_learn.clicked.connect(self._learn_colors)
        self.btn_reset_range = QPushButton("重置")
        self.btn_reset_range.setObjectName("ghost")
        self.btn_reset_range.setFixedWidth(60)
        self.btn_reset_range.setToolTip("本侧恢复默认区间，并把取色点清空（回到槽位中心）")
        self.btn_reset_range.clicked.connect(self._reset_ranges)
        learn_row.addWidget(self.btn_learn, 1)
        learn_row.addWidget(self.btn_reset_range)
        card.body.addLayout(learn_row)

        self.lbl_ranges = QLabel("颜色区间　敌方 默认 · 我方 默认")
        self.lbl_ranges.setObjectName("hint")
        self.lbl_ranges.setWordWrap(True)
        card.body.addWidget(self.lbl_ranges)

        self.lbl_values = QLabel("分类：—")
        self.lbl_values.setObjectName("hint")
        self.lbl_values.setWordWrap(True)
        card.body.addWidget(self.lbl_values)

        card2 = Card("替身判定", "掉点数量要落在区间内；按规则替身固定掉 1 点。")
        self.spin_cd = QDoubleSpinBox()
        self.spin_cd.setRange(1.0, 120.0)
        self.spin_cd.setSingleStep(0.5)
        self.spin_cd.setDecimals(1)
        self.spin_cd.setSuffix(" 秒")
        card2.body.addLayout(field("替身冷却", self.spin_cd))

        self.spin_start = QSpinBox()
        self.spin_start.setRange(0, 8)
        self.spin_start.setToolTip("开局双方默认的查克拉点数，用于开局确定基准")
        card2.body.addLayout(field("开局点数", self.spin_start))

        self.spin_min = QSpinBox()
        self.spin_min.setRange(1, 8)
        self.spin_max = QSpinBox()
        self.spin_max.setRange(1, 8)
        self.spin_max.setToolTip("替身固定掉 1 点，保持 1 最精确")
        delta = QHBoxLayout()
        delta.setSpacing(10)
        delta.addLayout(field("最少掉点", self.spin_min, 62))
        delta.addLayout(field("最多掉点", self.spin_max, 62))
        card2.body.addLayout(delta)

        self.spin_confirm = QSpinBox()
        self.spin_confirm.setRange(1, 4)
        self.spin_confirm.setSuffix(" 帧")
        self.spin_confirm.setToolTip("点数变化需要连续多少帧保持一致才生效")
        card2.body.addLayout(field("连续确认", self.spin_confirm))

        self.chk_match = Toggle("仅在对局中判定")
        self.chk_match.setToolTip("画面静止或不在对局时自动暂停判定")
        card2.body.addWidget(self.chk_match)
        self.chk_sound = Toggle("判定时播放提示音")
        card2.body.addWidget(self.chk_sound)
        return self._page(card, card2)

    # ---- 辅助
    def _page_assist(self) -> QWidget:
        card = Card("辅助提示", "检测到时机只做闪烁提醒，不会替你操作。")
        self.chk_hint = Toggle("点穴提示")
        self.chk_hint.setToolTip("框选点穴圈出现的位置，亮起时悬浮窗闪黄并提示")
        card.body.addWidget(self.chk_hint)
        self.slider_hint = LabeledSlider("触发亮度", 80, 255, 200)
        card.body.addWidget(self.slider_hint)

        card2 = Card("通灵秘卷记录", "框选图标区，画面变化时自动存档（只截图）。")
        self.chk_record = Toggle("自动记录")
        card2.body.addWidget(self.chk_record)

        grid = QGridLayout()
        grid.setSpacing(6)
        self._thumbs: list[QLabel] = []
        for i in range(6):
            lbl = QLabel()
            lbl.setFixedSize(100, 56)
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl.setStyleSheet(
                f"background:{T.INSET};border:1px solid {T.LINE};border-radius:8px;"
                f"color:#AEB6C6;font-size:11px;"
            )
            lbl.setText("—")
            grid.addWidget(lbl, i // 3, i % 3)
            self._thumbs.append(lbl)
        card2.body.addLayout(grid)

        card3 = Card("性能", "画面没变化时不重复分析，静止场景 CPU 占用更低。")
        self.spin_fps = QSpinBox()
        self.spin_fps.setRange(3, 60)
        self.spin_fps.setSuffix(" fps")
        self.spin_fps.setToolTip("采样频率。15 帧足够；想更灵敏可提到 20，但更吃 CPU")
        card3.body.addLayout(field("采样频率", self.spin_fps))
        self.chk_autohide = Toggle("遮挡时自动最小化")
        self.chk_autohide.setToolTip("本窗口盖住监测区域时，开始监控会自动最小化")
        card3.body.addWidget(self.chk_autohide)
        self.perf_label = QLabel("单帧耗时 — ms")
        self.perf_label.setObjectName("hint")
        card3.body.addWidget(self.perf_label)
        return self._page(card, card2, card3)

    # ---- 悬浮窗
    def _page_overlay(self) -> QWidget:
        card = Card("悬浮窗外观", "调完立即生效，位置和参数都会记住。")
        self.chk_overlay = Toggle("显示悬浮窗")
        card.body.addWidget(self.chk_overlay)

        self.spin_oscale = LabeledSlider("窗口大小", 60, 200, 100, "%")
        card.body.addWidget(self.spin_oscale)
        self.slider_opacity = LabeledSlider("背景不透明度", 10, 100, 60, "%")
        card.body.addWidget(self.slider_opacity)
        self.slider_radius = LabeledSlider("圆角", 0, 30, 16)
        card.body.addWidget(self.slider_radius)

        card.body.addSpacing(2)
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(4)
        self.chk_show_label = Toggle("栏位标题")
        self.chk_show_dots = Toggle("点阵")
        self.chk_show_count = Toggle("点数")
        self.chk_show_bar = Toggle("进度条")
        grid.addWidget(self.chk_show_label, 0, 0)
        grid.addWidget(self.chk_show_dots, 0, 1)
        grid.addWidget(self.chk_show_count, 1, 0)
        grid.addWidget(self.chk_show_bar, 1, 1)
        card.body.addLayout(grid)

        self.chk_compact = Toggle("紧凑模式（只显示数字）")
        card.body.addWidget(self.chk_compact)
        self.chk_autofade = Toggle("空闲时自动变淡")
        self.chk_autofade.setToolTip("没有倒计时在跑时降低背景不透明度，少挡视线")
        card.body.addWidget(self.chk_autofade)
        self.chk_clickthrough = Toggle("锁定位置（鼠标穿透）")
        card.body.addWidget(self.chk_clickthrough)

        color_row = QHBoxLayout()
        color_row.setSpacing(8)
        lab_c = QLabel("左右配色")
        lab_c.setObjectName("hint")
        lab_c.setFixedWidth(84)
        self.btn_ally_color = self._color_button("overlay_ally_color")
        self.btn_enemy_color = self._color_button("overlay_enemy_color")
        color_row.addWidget(lab_c)
        color_row.addWidget(self.btn_ally_color)
        color_row.addWidget(self.btn_enemy_color)
        color_row.addStretch(1)
        card.body.addLayout(color_row)

        card2 = Card("全局快捷键", "在游戏里也能用，不用切回本窗口。")
        self.chk_hotkey = Toggle("启用快捷键")
        card2.body.addWidget(self.chk_hotkey)

        self.hk_toggle = HotkeyField("F8")
        card2.body.addLayout(field("开始/暂停监控", self.hk_toggle, 108))
        self.hk_overlay = HotkeyField("F9")
        card2.body.addLayout(field("显示/隐藏悬浮窗", self.hk_overlay, 108))

        self.hotkey_status = QLabel("—")
        self.hotkey_status.setObjectName("hint")
        self.hotkey_status.setWordWrap(True)
        card2.body.addWidget(self.hotkey_status)
        return self._page(card, card2)

    def _color_button(self, cfg_field: str) -> QPushButton:
        btn = QPushButton()
        btn.setFixedSize(34, 22)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setProperty("cfgField", cfg_field)
        self._paint_color_button(btn, getattr(self.cfg, cfg_field))
        btn.clicked.connect(lambda _=False, f=cfg_field: self._pick_color(f))
        return btn

    @staticmethod
    def _paint_color_button(btn: QPushButton, color: str) -> None:
        btn.setStyleSheet(
            f"background:{color};border:1px solid rgba(0,0,0,0.12);border-radius:7px;"
        )

    def _pick_color(self, cfg_field: str) -> None:
        from PySide6.QtWidgets import QColorDialog

        cur = QColor(getattr(self.cfg, cfg_field))
        col = QColorDialog.getColor(cur, self, "选择颜色")
        if not col.isValid():
            return
        setattr(self.cfg, cfg_field, col.name())
        btn = self.btn_ally_color if cfg_field == "overlay_ally_color" else self.btn_enemy_color
        self._paint_color_button(btn, col.name())
        self._apply_overlay_style()
        self.cfg.save()

    # ------------------------------------------------------------ right
    def _build_right(self) -> QWidget:
        panel = QWidget()
        col = QVBoxLayout(panel)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(12)

        # 实时画面
        card = Card("实时画面", "顶部色条表示各槽位点亮状态；点画面可把该槽取色点挪过去。")
        self.combo_preview = QComboBox()
        self.combo_preview.addItem("敌方（右）", "right")
        self.combo_preview.addItem("我方（左）", "left")
        self.combo_preview.currentIndexChanged.connect(self._on_preview_side)
        self.combo_preview.setFixedWidth(104)
        if card.head is not None:
            card.head.addWidget(self.combo_preview)

        row = QHBoxLayout()
        row.setSpacing(14)
        self.preview = PreviewArea()
        self.preview.setMinimumWidth(180)
        self.preview.point_set.connect(self._on_point_set)
        row.addWidget(self.preview, 1)

        stat = QVBoxLayout()
        stat.setSpacing(2)
        self.dots = ChakraDots()
        self.dots.setFixedHeight(54)
        stat.addWidget(self.dots)
        self.lbl_count = QLabel("—")
        self.lbl_count.setObjectName("metric")
        self.lbl_count.setAlignment(Qt.AlignmentFlag.AlignCenter)
        stat.addWidget(self.lbl_count)
        self.lbl_pattern = QLabel("等待采样")
        self.lbl_pattern.setObjectName("pattern")
        self.lbl_pattern.setAlignment(Qt.AlignmentFlag.AlignCenter)
        stat.addWidget(self.lbl_pattern)
        stat.addStretch(1)

        stat_wrap = QWidget()
        stat_wrap.setLayout(stat)
        stat_wrap.setFixedWidth(170)
        row.addWidget(stat_wrap)
        card.body.addLayout(row)

        self.lbl_values = QLabel("分类：—")
        self.lbl_values.setObjectName("hint")
        self.lbl_values.setWordWrap(True)
        card.body.addWidget(self.lbl_values)
        col.addWidget(card, 3)

        # 计时
        card2 = Card("替身冷却")
        card2.setMinimumHeight(132)
        trow = QHBoxLayout()
        trow.setSpacing(14)
        self.timer_label = QLabel("待机")
        self.timer_label.setObjectName("bigTimerIdle")
        self.timer_label.setMinimumWidth(150)
        self.timer_label.setMinimumHeight(70)
        self.timer_label.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        trow.addWidget(self.timer_label)
        self.timer_hint = QLabel("检测到查克拉下降后开始计时")
        self.timer_hint.setObjectName("hint")
        self.timer_hint.setWordWrap(True)
        trow.addWidget(self.timer_hint, 1)
        card2.body.addLayout(trow)
        col.addWidget(card2, 1)

        # 日志
        card3 = Card("事件日志")
        self.log = QPlainTextEdit()
        self.log.setObjectName("log")
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(300)
        card3.body.addWidget(self.log)
        col.addWidget(card3, 4)

        # 操作条
        bar = QHBoxLayout()
        bar.setSpacing(10)
        self.btn_start = QPushButton("开始监控")
        self.btn_start.setObjectName("primary")
        self.btn_start.setMinimumWidth(148)
        self.btn_start.clicked.connect(self._start)
        self.btn_stop = QPushButton("停止")
        self.btn_stop.setObjectName("danger")
        self.btn_stop.setFixedWidth(92)
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self._stop)
        self.btn_check = QPushButton("核对标定")
        self.btn_check.setObjectName("ghost")
        self.btn_check.setFixedWidth(88)
        self.btn_check.setToolTip("把标定的框画在截图上并打开，用来确认框的位置")
        self.btn_check.clicked.connect(self._dump_regions)
        self.btn_test = QPushButton("抓一帧测试")
        self.btn_test.setObjectName("ghost")
        self.btn_test.setFixedWidth(104)
        self.btn_test.clicked.connect(self._test_frame)
        self.btn_overlay = QPushButton("悬浮窗")
        self.btn_overlay.setObjectName("ghost")
        self.btn_overlay.setFixedWidth(80)
        self.btn_overlay.clicked.connect(self._toggle_overlay)

        bar.addWidget(self.btn_start)
        bar.addWidget(self.btn_stop)
        bar.addStretch(1)
        bar.addWidget(self.btn_check)
        bar.addWidget(self.btn_test)
        bar.addWidget(self.btn_overlay)
        col.addLayout(bar)
        return panel

    def _install_wheel_guard(self) -> None:
        self._wheel_guard = WheelGuard(self)
        for cls in (QSpinBox, QDoubleSpinBox):
            for box in self.findChildren(cls):
                box.installEventFilter(self._wheel_guard)

    # ------------------------------------------------------------ cfg <-> ui
    def _sync_from_cfg(self) -> None:
        self._syncing = True
        try:
            self._apply_cfg_to_ui()
        finally:
            self._syncing = False

    def _apply_cfg_to_ui(self) -> None:
        c = self.cfg
        idx = self.combo_side.findData(c.side_mode)
        self.combo_side.setCurrentIndex(idx if idx >= 0 else 0)
        self.spin_slots.setValue(c.slot_count)
        self.slider_tol.setValue(c.rgb_tol)
        self._update_range_label()
        self.spin_confirm.setValue(c.confirm_frames)
        self.spin_cd.setValue(c.cd_seconds)
        self.spin_start.setValue(c.start_chakra)
        self.spin_min.setValue(c.min_delta)
        self.spin_max.setValue(c.max_delta)
        self.chk_sound.setChecked(c.sound)
        self.spin_fps.setValue(c.fps)

        self.chk_overlay.setChecked(c.overlay_enabled)
        self.spin_oscale.setValue(c.overlay_scale)
        self.slider_opacity.setValue(c.overlay_opacity)
        self.slider_radius.setValue(c.overlay_radius)
        self.chk_show_label.setChecked(c.overlay_show_label)
        self.chk_show_dots.setChecked(c.overlay_show_dots)
        self.chk_show_count.setChecked(c.overlay_show_count)
        self.chk_show_bar.setChecked(c.overlay_show_bar)
        self.chk_compact.setChecked(c.overlay_compact)
        self.chk_autofade.setChecked(c.overlay_auto_fade)
        self.chk_clickthrough.setChecked(c.overlay_click_through)
        self._paint_color_button(self.btn_ally_color, c.overlay_ally_color)
        self._paint_color_button(self.btn_enemy_color, c.overlay_enemy_color)

        self.chk_hotkey.setChecked(c.hotkey_enabled)
        self.hk_toggle.setKey(c.hotkey_toggle)
        self.hk_overlay.setKey(c.hotkey_overlay)

        self.chk_bind.setChecked(c.bind_window)
        self.edit_keyword.setText(c.window_keyword)
        self.chk_autohide.setChecked(c.auto_hide)
        self.chk_match.setChecked(c.match_only)
        self.chk_hint.setChecked(c.hint_enabled)
        self.chk_record.setChecked(c.record_enabled)
        self.slider_hint.setValue(c.hint_threshold)
        for key in REGION_FIELDS:
            self._region_labels[key].setText(getattr(c, key).text())

    def _collect_cfg(self) -> None:
        c = self.cfg
        c.side_mode = self.combo_side.currentData() or "auto"
        c.slot_count = self.spin_slots.value()
        c.rgb_tol = self.slider_tol.value()
        c.confirm_frames = self.spin_confirm.value()
        c.cd_seconds = self.spin_cd.value()
        c.start_chakra = self.spin_start.value()
        c.min_delta = self.spin_min.value()
        c.max_delta = max(self.spin_min.value(), self.spin_max.value())
        c.sound = self.chk_sound.isChecked()
        c.fps = self.spin_fps.value()

        c.overlay_enabled = self.chk_overlay.isChecked()
        c.overlay_scale = self.spin_oscale.value()
        c.overlay_opacity = self.slider_opacity.value()
        c.overlay_radius = self.slider_radius.value()
        c.overlay_show_label = self.chk_show_label.isChecked()
        c.overlay_show_dots = self.chk_show_dots.isChecked()
        c.overlay_show_count = self.chk_show_count.isChecked()
        c.overlay_show_bar = self.chk_show_bar.isChecked()
        c.overlay_compact = self.chk_compact.isChecked()
        c.overlay_auto_fade = self.chk_autofade.isChecked()
        c.overlay_click_through = self.chk_clickthrough.isChecked()
        c.hotkey_enabled = self.chk_hotkey.isChecked()
        c.hotkey_toggle = self.hk_toggle.key()
        c.hotkey_overlay = self.hk_overlay.key()

        c.bind_window = self.chk_bind.isChecked()
        c.window_keyword = self.edit_keyword.text().strip() or "MuMu"
        c.auto_hide = self.chk_autohide.isChecked()
        c.match_only = self.chk_match.isChecked()
        c.hint_enabled = self.chk_hint.isChecked()
        c.record_enabled = self.chk_record.isChecked()
        c.hint_threshold = self.slider_hint.value()

    # ------------------------------------------------------------ 交互接线
    def _connect_ui(self) -> None:
        self.slider_opacity.valueChanged.connect(self._on_opacity)
        for w in (
            self.slider_radius, self.chk_show_label, self.chk_show_dots,
            self.chk_show_count, self.chk_show_bar, self.chk_compact,
            self.chk_autofade,
        ):
            sig = w.valueChanged if hasattr(w, "slider") else w.toggled
            sig.connect(lambda *_: self._on_overlay_style())
        self.spin_oscale.valueChanged.connect(lambda *_: self._on_overlay_style())
        self.chk_overlay.toggled.connect(self._on_overlay_enabled)
        self.chk_clickthrough.toggled.connect(self._on_click_through)
        self.hk_toggle.changed.connect(lambda *_: self._on_hotkey_changed())
        self.hk_overlay.changed.connect(lambda *_: self._on_hotkey_changed())
        self.chk_hotkey.toggled.connect(lambda *_: self._on_hotkey_changed())

    def _on_overlay_style(self) -> None:
        if self._syncing:
            return
        self._collect_cfg()
        self._apply_overlay_style()
        self.cfg.save()

    def _apply_overlay_style(self) -> None:
        if not self.overlay:
            return
        c = self.cfg
        self.overlay.configure(
            scale=c.overlay_scale,
            opacity=c.overlay_opacity,
            radius=c.overlay_radius,
            show_label=c.overlay_show_label,
            show_dots=c.overlay_show_dots,
            show_count=c.overlay_show_count,
            show_bar=c.overlay_show_bar,
            compact=c.overlay_compact,
            auto_fade=c.overlay_auto_fade,
            enemy_color=c.overlay_enemy_color,
            ally_color=c.overlay_ally_color,
        )
        self.overlay.set_click_through(c.overlay_click_through)

    def _show_overlay_on_start(self) -> None:
        self._ensure_overlay()
        self._apply_overlay_style()
        if self.overlay:
            self.overlay.show()

    def _on_overlay_enabled(self, on: bool) -> None:
        if self._syncing:
            return
        self.cfg.overlay_enabled = on
        self.cfg.save()
        if on:
            self._ensure_overlay()
            self._apply_overlay_style()
            self.overlay.show()
        elif self.overlay:
            self.overlay.hide()

    def _on_click_through(self, on: bool) -> None:
        if self._syncing:
            return
        self.cfg.overlay_click_through = on
        if self.overlay:
            self.overlay.set_click_through(on)
        self.cfg.save()

    def _on_hotkey_changed(self) -> None:
        if self._syncing:
            return
        self._collect_cfg()
        self._apply_hotkeys()
        self.cfg.save()

    def _apply_hotkeys(self) -> None:
        if not self.cfg.hotkey_enabled:
            self._hotkeys.clear()
            self.hotkey_status.setText("已关闭")
            self.hotkey_hint.setText("")
            return
        failed = self._hotkeys.apply({
            "toggle": self.cfg.hotkey_toggle,
            "overlay": self.cfg.hotkey_overlay,
        })
        if failed:
            self.hotkey_status.setText(f"未生效：{'、'.join(failed)}（可能被其它程序占用）")
            self._log("warn", f"快捷键注册失败：{'、'.join(failed)}")
        else:
            self.hotkey_status.setText(
                f"{self.cfg.hotkey_toggle or '—'} 开关监控 · "
                f"{self.cfg.hotkey_overlay or '—'} 悬浮窗"
            )
        self.hotkey_hint.setText(
            f"{self.cfg.hotkey_toggle} 开关监控　{self.cfg.hotkey_overlay} 悬浮窗"
        )

    def _on_hotkey(self, action: str) -> None:
        if action == "toggle":
            if self._running:
                self._stop()
            else:
                self._start()
        elif action == "overlay":
            self._toggle_overlay()

    def _dump_context(self, grab, region: Region) -> None:
        """截图异常时，把区域周边一起截下来并标出取样框，便于判断偏到哪去了。"""
        import os

        from PIL import Image, ImageDraw

        try:
            pad_x = max(80, region.w)
            pad_y = max(50, region.h * 2)
            bx = max(0, region.x - pad_x)
            by = max(0, region.y - pad_y)
            bw = min(1920 - bx, region.w + pad_x * 2)
            bh = min(1080 - by, region.h + pad_y * 2)
            if bw < 20 or bh < 20:
                return
            ctx = grab.grab(bx, by, bw, bh)
            im = Image.fromarray(ctx)
            d = ImageDraw.Draw(im)
            x0, y0 = region.x - bx, region.y - by
            d.rectangle([x0, y0, x0 + region.w, y0 + region.h], outline=(255, 60, 40), width=2)
            d.text((max(0, x0 + 2), max(0, y0 - 12)), "程序取样区", fill=(255, 60, 40))
            out = os.path.join(APP_DIR, "诊断_实际截取范围.png")
            im.save(out)
            os.startfile(out)
            self._log("info", f"已保存周边诊断图：{out}")
        except Exception as exc:
            self._log("warn", f"生成诊断图失败：{exc}")

    def _region_blocked(self) -> bool:
        """监测区域是否被本窗口盖住（盖住就截不到游戏画面）。"""
        region = self._mapped(self.cfg.enemy_chakra)
        if not region.valid:
            return False
        dpr = self.devicePixelRatio() or 1.0
        g = self.frameGeometry()
        wx, wy = g.x() * dpr, g.y() * dpr
        ww, wh = g.width() * dpr, g.height() * dpr
        return not (
            region.x >= wx + ww
            or region.x + region.w <= wx
            or region.y >= wy + wh
            or region.y + region.h <= wy
        )

    def _mapped(self, region: Region) -> Region:
        """按游戏窗口当前状态映射标定坐标（与监控线程同一套逻辑）。"""
        if not self.cfg.bind_window:
            return region
        hwnd = find_window(self.cfg.window_keyword)
        return map_region(
            region,
            self.cfg,
            window_client_origin(hwnd),
            window_client_size(hwnd),
        )

    # ------------------------------------------------------------ 标定
    def _pick(self, key: str) -> None:
        if self._running:
            self._log("warn", "请先停止监控再标定区域")
            return
        self.hide()
        if self.overlay:
            self.overlay.hide()
        QTimer.singleShot(200, lambda: self._open_picker(key))

    def _open_picker(self, key: str) -> None:
        name = REGION_FIELDS[key][0]
        picker = RegionPicker(f"标定：{name}")
        self._picker = picker
        picker.picked.connect(lambda r, k=key: self._on_picked(k, r))
        picker.cancelled.connect(self._after_pick)
        picker.showFullScreen()
        picker.raise_()
        picker.activateWindow()
        picker.setFocus()

    def _after_pick(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()
        self._picker = None

    def _on_picked(self, key: str, region) -> None:
        setattr(self.cfg, key, region)
        self._region_labels[key].setText(region.text())
        if self.cfg.bind_window:
            hwnd = find_window(self.cfg.window_keyword)
            org = window_client_origin(hwnd)
            size = window_client_size(hwnd) if hwnd else None
            if org:
                self.cfg.bind_x, self.cfg.bind_y = org
                if size:
                    self.cfg.bind_w, self.cfg.bind_h = size
                    self._log(
                        "info",
                        f"已关联游戏窗口：原点({org[0]},{org[1]}) 尺寸{size[0]}×{size[1]}，"
                        "之后窗口移动或缩放会自动跟随",
                    )
            else:
                self._log(
                    "warn",
                    f"没找到标题含「{self.cfg.window_keyword}」的窗口，本次标定不会跟随移动",
                )
        self.cfg.save()
        self._after_pick()
        self._log("info", f"已标定 {REGION_FIELDS[key][0]}：{region.text()}")
        self._test_frame(silent=True)

    def _detect_slots(self) -> None:
        """按当前画面自动识别勾玉个数并应用。"""
        self._collect_cfg()
        if not self.cfg.enemy_chakra.valid:
            self._log("warn", "还没有标定查克拉条区域")
            return
        grab = None
        try:
            grab = make_grabber()
            region = self._mapped(self.cfg.enemy_chakra)
            rgb = grab.grab(*region.rect())
            n = detect_slot_count(rgb)
            self.spin_slots.setValue(n)
            self.cfg.slot_count = n
            self._log("info", f"检测到 {n} 个勾玉，槽位数量已设为 {n}")
            self._test_frame(silent=True)
        except Exception as exc:
            self._log("error", f"检测失败：{exc}")
        finally:
            if grab:
                grab.close()

    def _mirror_chakra(self) -> None:
        """按右侧查克拉条，镜像出左侧位置。"""
        src = self.cfg.enemy_chakra
        if not src.valid:
            self._log("warn", "还没有标定敌方查克拉条，无法镜像")
            return
        hwnd = find_window(self.cfg.window_keyword)
        size = window_client_size(hwnd) if hwnd else None
        origin = window_client_origin(hwnd) if hwnd else None
        if size and origin:
            cw, cx = size[0], origin[0]
        else:
            scr = QGuiApplication.primaryScreen().geometry()
            cw, cx = scr.width(), 0
            self._log("warn", "未找到游戏窗口，按屏幕宽度镜像，可能有偏差")
        new_x = cx + cw - (src.x - cx) - src.w
        self.cfg.ally_chakra = Region(new_x, src.y, src.w, src.h)
        self._region_labels["ally_chakra"].setText(self.cfg.ally_chakra.text())
        self.cfg.save()
        self._log("info", f"已镜像出我方查克拉条：{self.cfg.ally_chakra.text()}")
        self._test_frame(silent=True)

    # ------------------------------------------------------------ 运行
    def _start(self) -> None:
        if self._running:
            return
        self._collect_cfg()
        if not self.cfg.enemy_chakra.valid:
            self._log("warn", "还没有标定『敌方查克拉条』区域，请先点『标定』。")
            return
        if self.cfg.max_delta < self.cfg.min_delta:
            self._log("warn", "最多掉点小于最少掉点，已自动修正。")
            self.spin_max.setValue(self.cfg.min_delta)
            self._collect_cfg()

        self.cfg.save()
        self._hit_r = False
        self._hit_l = False

        self.monitor = Monitor(self.cfg)
        self.monitor.frame.connect(self._on_frame)
        self.monitor.logline.connect(self._log)
        self.monitor.triggered.connect(self._on_trigger)
        self.monitor.hint.connect(self._on_hint)
        self.monitor.record.connect(self._on_record)
        self.monitor.failed.connect(self._on_failed)
        self.monitor.start()

        if self.cfg.overlay_enabled:
            self._ensure_overlay()
            self._apply_overlay_style()
            if self.overlay:
                self.overlay.set_active(True)
                self.overlay.show()
                self.overlay.update_state(
                    -1, self.cfg.cd_seconds, True, self._enemy_name,
                    ally_remaining=-1, ally_hit=False,
                )

        if self.chk_autohide.isChecked() and self._region_blocked():
            self.showMinimized()
            self._log("info", "监测区域被本窗口遮挡，已自动最小化主窗口")

        self._set_running(True)

    def _stop(self) -> None:
        if self.monitor:
            self.monitor.stop()
            self.monitor = None
        if self.overlay:
            self.cfg.overlay_x = self.overlay.x()
            self.cfg.overlay_y = self.overlay.y()
            self.overlay.hide()
        self._hit_r = False
        self._hit_l = False
        self._set_running(False)
        self.timer_label.setObjectName("bigTimerIdle")
        self.timer_label.setText("待机")
        self.timer_label.style().unpolish(self.timer_label)
        self.timer_label.style().polish(self.timer_label)
        self.timer_hint.setText("检测到敌方查克拉下降后开始计时")
        self.cfg.save()

    def _set_running(self, running: bool) -> None:
        self._running = running
        self.btn_start.setEnabled(not running)
        self.btn_stop.setEnabled(running)
        self.btn_test.setEnabled(not running)
        self._style_chip(running)

    def _on_failed(self, msg: str) -> None:
        self._log("error", msg)
        self._stop()

    def _on_trigger(self, side: str, ts: float) -> None:
        if side == "left":
            self._hit_l = True
        else:
            self._hit_r = True
        self.timer_hint.setText("替身冷却中，倒计时结束即可再次替身")

    # ------------------------------------------------------------ 每帧
    @staticmethod
    def _side_html(remaining: float, hit: bool, color: str) -> str:
        if remaining > 0:
            return f'<span style="color:{color};font-size:26px;font-weight:700">{remaining:.1f}</span>'
        if hit:
            return '<span style="color:#17B26A;font-size:20px;font-weight:700">可替身</span>'
        return '<span style="color:#B9BFCC;font-size:17px">监视中</span>'

    def _on_frame(self, state) -> None:
        if not state.ok:
            if state.error:
                self.timer_hint.setText(f"采集异常：{state.error}")
            return

        if getattr(state, "paused", False):
            if state.rgb is not None:
                self.preview.set_frame(state.rgb, state.chakra)
            self.timer_label.setText('<span style="color:#B9BFCC;font-size:20px">已暂停</span>')
            self.timer_hint.setText("已暂停判定")
            if self.overlay and self.overlay.isVisible():
                ec = getattr(state, "chakra", None)
                ac = getattr(state, "ally_chakra", None)
                self.overlay.update_state(
                    -1, state.total, True, "",
                    ally_remaining=-1, ally_hit=False,
                    enemy_count=ec.count if ec else -1,
                    enemy_slots=ec.total if ec else 0,
                    ally_count=ac.count if ac else -1,
                    ally_slots=ac.total if ac else 0,
                )
            return

        side = self.combo_preview.currentData() or "right"
        res = state.chakra if side == "right" else getattr(state, "ally_chakra", None)
        rgb = state.rgb if side == "right" else getattr(state, "ally_rgb", None)
        if res is not None and rgb is not None:
            self.preview.set_points(self._points_for(side), True)
            self.preview.set_frame(rgb, res)
            self.dots.set_result(res)
            self._set_text("count", self.lbl_count, f"{res.count} / {res.total}")
            self._set_text("pattern", self.lbl_pattern, res.pattern())
            self._set_text("values", self.lbl_values, "分类　" + " / ".join(res.states))
        else:
            self.preview.clear("该侧尚未标定")
            self.dots.set_result(None)
            self._set_text("count", self.lbl_count, "—")
            self._set_text("pattern", self.lbl_pattern, "未标定")
            self._set_text("values", self.lbl_values, "分类 —")

        self._perf_tick += 1
        if self._perf_tick % 15 == 0 and getattr(state, "latency_ms", 0) > 0:
            ms = state.latency_ms
            self.perf_label.setText(
                f"单帧耗时 {ms:.1f} ms · 理论上限 {1000 / max(ms, 0.1):.0f} fps"
            )

        ally = getattr(state, "ally_chakra", None)
        ec = state.chakra
        e_html = self._side_html(state.remaining, self._hit_r, "#FF6B2C")
        if ally is not None:
            a_html = self._side_html(state.ally_remaining, self._hit_l, "#2AA4DB")
        else:
            a_html = '<span style="color:#C9CFDB;font-size:15px">未标定</span>'
        self.timer_label.setText(
            f'<div style="line-height:1.15">'
            f'<span style="color:#8A91A3;font-size:12px">敌方 </span>{e_html}'
            f'</div>'
            f'<div style="line-height:1.15">'
            f'<span style="color:#8A91A3;font-size:12px">我方 </span>{a_html}'
            f'</div>'
        )

        if self.overlay and self.overlay.isVisible():
            self.overlay.update_state(
                state.remaining if self._hit_r else -1,
                state.total,
                True,
                self._enemy_name,
                ally_remaining=state.ally_remaining if self._hit_l else -1,
                ally_hit=self._hit_l,
                enemy_count=ec.count if ec is not None else -1,
                enemy_slots=ec.total if ec is not None else 0,
                ally_count=ally.count if ally is not None else -1,
                ally_slots=ally.total if ally is not None else 0,
            )

    # ------------------------------------------------------------ 测试帧
    def _test_frame(self, silent: bool = False) -> None:
        self._collect_cfg()
        side = self.combo_preview.currentData() or "right"
        src = self.cfg.enemy_chakra if side == "right" else self.cfg.ally_chakra
        if not src.valid:
            if not silent:
                self._log("warn", "这一侧还没有标定查克拉区域。")
            return
        grab = None
        try:
            grab = make_grabber()
            region = self._mapped(src)
            rgb = grab.grab(*region.rect())
            res = analyze_chakra(
                rgb,
                slot_count=self.cfg.slot_count,
                points=self._points_for(side),
                tol=self.cfg.rgb_tol,
                ranges=self._ranges_for(side),
            )
            guess = detect_slot_count(rgb)
            if abs(guess - self.cfg.slot_count) >= 1:
                self._log(
                    "warn",
                    f"当前槽位数设为 {self.cfg.slot_count}，但这块区域看起来有 {guess} 个勾玉，"
                    "槽位数不匹配会导致等分错位、点数乱跳",
                )
            raw = res
            self.preview.set_points(self._points_for(self.combo_preview.currentData() or "right"), True)
            self.preview.set_frame(rgb, res)
            self.dots.set_result(res)
            self.lbl_count.setText(f"{res.count} / {res.total}")
            self.lbl_pattern.setText(res.pattern())
            self.lbl_values.setText("分类　" + " / ".join(res.states))
            if not silent:
                self._log(
                    "info",
                    f"测试帧 {res.pattern()}（{res.count}/{res.total}）"
                    f" · 截取 {region.w}×{region.h} @ ({region.x}, {region.y})",
                )
                if res.rgbs:
                    self._log(
                        "muted",
                        "　".join(
                            f"槽{i + 1}({','.join(str(v) for v in px)}){st}"
                            for i, (px, st) in enumerate(zip(res.rgbs, res.states))
                        ),
                    )
                if not res.valid:
                    self._log(
                        "warn",
                        "颜色分类出现「未知」："
                        + "/".join(res.states)
                        + "　（该帧不更新，可调大 RGB 容差或重新标取色点）",
                    )
                warn = health_check(rgb)
                if warn:
                    # 只有画面本身异常时才提示遮挡，避免仅凭窗口位置误报
                    if self._region_blocked():
                        self._log(
                            "error",
                            "监测区域被本窗口挡住了，截到的是窗口自己的画面。"
                            "请把窗口移开，或直接点『开始监控』（会自动最小化）",
                        )
                    else:
                        self._log("error", f"{warn} —— 请重新标定这一区域")
                    self._dump_context(grab, region)
                elif all(v >= 250 for v in res.values):
                    self._log("warn", "四个槽位亮度都接近满值，可能框到了血条，建议只框勾玉那一行")
                elif all(v <= 30 for v in res.values):
                    self._log("warn", "四个槽位都很暗，可能没框到勾玉，建议重新框选")
        except Exception as exc:
            self._log("error", f"测试帧失败：{exc}")
        finally:
            if grab:
                grab.close()

    def _refresh_preview(self) -> None:
        if self._syncing or self._running:
            return
        if not self.cfg.enemy_chakra.valid:
            return
        self._test_frame(silent=True)

    # ------------------------------------------------------------ 核对
    def _dump_regions(self) -> None:
        """把标定区域画在全屏截图上并打开，用于核对框的位置是否正确。"""
        import os

        from PIL import Image, ImageDraw

        self._collect_cfg()
        try:
            rgb = grab_fullscreen()
        except Exception as exc:
            self._log("error", f"截图失败：{exc}")
            return
        img = Image.fromarray(rgb)
        d = ImageDraw.Draw(img)
        colors = {
            "enemy_chakra": (255, 80, 40),
            "enemy_name": (255, 170, 0),
            "ally_chakra": (40, 160, 255),
            "ally_name": (120, 200, 120),
        }
        found = False
        for key, color in colors.items():
            r = getattr(self.cfg, key)
            if not r.valid:
                continue
            found = True
            # 细线=标定时的原始坐标；粗线=按当前窗口换算后真正截取的位置
            d.rectangle([r.x, r.y, r.x + r.w, r.y + r.h], outline=color, width=1)
            m = self._mapped(r)
            d.rectangle([m.x, m.y, m.x + m.w, m.y + m.h], outline=color, width=3)
            label = REGION_FIELDS[key][0]
            if (m.x, m.y, m.w, m.h) != (r.x, r.y, r.w, r.h):
                label += f" → 实际({m.x},{m.y})"
            d.text((m.x + 2, max(0, m.y - 14)), label, fill=color)
        # 游戏窗口客户区
        hwnd = find_window(self.cfg.window_keyword)
        org = window_client_origin(hwnd)
        size = window_client_size(hwnd)
        if org and size:
            d.rectangle(
                [org[0], org[1], org[0] + size[0], org[1] + size[1]],
                outline=(0, 220, 120),
                width=2,
            )
            d.text((org[0] + 4, org[1] + 4), "游戏窗口", fill=(0, 220, 120))
        if not found:
            self._log("warn", "还没有标定任何区域")
            return
        out = os.path.join(APP_DIR, "标定核对.png")
        try:
            img.save(out)
            os.startfile(out)
            self._log("info", f"已生成核对图：{out}（红框=敌方查克拉条）")
        except Exception as exc:
            self._log("error", f"保存核对图失败：{exc}")

    # ------------------------------------------------------------ 悬浮窗
    def _on_hint(self) -> None:
        """点穴时机：只做视觉/听觉提示，不模拟任何输入。"""
        if self.overlay and self.overlay.isVisible():
            self.overlay.flash()
        if self.cfg.sound:
            threading.Thread(
                target=lambda: winsound.Beep(1500, 60), daemon=True
            ).start()
        self._log("info", "点穴时机（仅提示）")

    def _ranges_for(self, side: str):
        r = self.cfg.color_ranges if side == "right" else self.cfg.color_ranges_ally
        return r or None

    def _update_range_label(self) -> None:
        def desc(r) -> str:
            return "默认" if not r else " + ".join(r.keys())

        self.lbl_ranges.setText(
            f"颜色区间　敌方 {desc(self.cfg.color_ranges)} · 我方 {desc(self.cfg.color_ranges_ally)}"
        )

    def _learn_colors(self) -> None:
        """采样 2 秒，按实际像素学出「空豆 / 有豆」两套 RGB 区间。"""
        self._collect_cfg()
        side = self.combo_preview.currentData() or "right"
        src = self.cfg.enemy_chakra if side == "right" else self.cfg.ally_chakra
        if not src.valid:
            self._log("warn", "这一侧还没有标定查克拉区域，无法学习颜色")
            return
        if self._learn_busy:
            return
        self._learn_side = side
        self._learn_samples = []
        self._learn_last = []
        self._learn_tick_n = 0
        self._learn_bad = 0
        try:
            self._learn_grab = make_grabber()
        except Exception as exc:
            self._log("error", f"抓屏初始化失败：{exc}")
            return
        self._learn_busy = True
        self.btn_learn.setEnabled(False)
        self.btn_learn.setText("采集中…")
        name = "敌方(右)" if side == "right" else "我方(左)"
        self._log(
            "info",
            f"开始学习 {name} 的颜色：采样 2 秒，期间请让查克拉有变化（放替身或被打）",
        )
        QTimer.singleShot(0, self._learn_tick)

    def _learn_tick(self) -> None:
        side = self._learn_side
        src = self.cfg.enemy_chakra if side == "right" else self.cfg.ally_chakra
        try:
            region = self._mapped(src)
            rgb = self._learn_grab.grab(*region.rect())
            # 被遮挡时普通截屏拿不到游戏画面，改用 PrintWindow 直接抓窗口
            if health_check(rgb):
                hwnd = find_window(self.cfg.window_keyword)
                if hwnd:
                    if self._learn_pw is None:
                        self._learn_pw = PrintWindowGrabber()
                    try:
                        alt = self._learn_pw.grab_region(
                            hwnd, region.x, region.y, region.w, region.h
                        )
                        if not health_check(alt):
                            rgb = alt
                    except Exception:
                        pass
            if health_check(rgb):
                self._learn_bad += 1
                self._learn_tick_n += 1
                if self._learn_bad == 1:
                    self._log("warn", "采样时区域没截到画面（被遮挡或位置偏了），已跳过这一帧")
                if self._learn_tick_n >= 12:
                    self._finish_learn()
                else:
                    QTimer.singleShot(120, self._learn_tick)
                return
            h, w = rgb.shape[:2]
            pts = self._points_for(side)
            n = max(1, self.cfg.slot_count)
            last = []
            for i in range(n):
                pt = pts[i] if pts and i < len(pts) and pts[i] else None
                if pt and len(pt) >= 2:
                    cx = int(round(float(pt[0]) * w))
                    cy = int(round(float(pt[1]) * h))
                else:
                    cx = int(round(w * (i + 0.5) / n))
                    cy = h // 2
                cx = max(0, min(cx, w - 1))
                cy = max(0, min(cy, h - 1))
                px = tuple(int(v) for v in rgb[cy, cx])
                last.append(px)
                # 只采这一个像素：判定时也是只看这一点，
                # 采样口径必须一致，否则边缘/暗部会把区间拉宽
                self._learn_samples.append(px)
            self._learn_last = last
        except Exception as exc:
            self._log("warn", f"采样出错：{exc}")
        self._learn_tick_n += 1
        if self._learn_tick_n >= 12:
            self._finish_learn()
        else:
            QTimer.singleShot(120, self._learn_tick)

    def _finish_learn(self) -> None:
        try:
            if self._learn_grab:
                self._learn_grab.close()
        except Exception:
            pass
        self._learn_grab = None
        if self._learn_pw:
            try:
                self._learn_pw.close()
            except Exception:
                pass
            self._learn_pw = None
        if self._learn_bad:
            self._log("warn", f"本次有 {self._learn_bad} 帧没截到画面，已跳过")
            self._learn_bad = 0
        self._learn_busy = False
        self.btn_learn.setEnabled(True)
        self.btn_learn.setText("学习颜色")

        side = self._learn_side
        name = "敌方(右)" if side == "right" else "我方(左)"
        ranges, note = learn_ranges(self._learn_samples)
        if not ranges:
            self._log("error", f"{name} 颜色学习失败：{note}")
            return
        # 按颜色族合并：只覆盖这一次采到的族，其余保留，
        # 这样「满查克拉学一次（金）+ 非满学一次（蓝）」能逐步补全
        old = (self.cfg.color_ranges if side == "right" else self.cfg.color_ranges_ally) or {}
        merged = dict(old)
        merged.update(ranges)
        if side == "right":
            self.cfg.color_ranges = merged
        else:
            self.cfg.color_ranges_ally = merged
        self.cfg.save()
        self._log("info", f"{name} 颜色区间已更新：{note}")
        missing = [n for n in ("亮蓝", "赤金") if n not in merged]
        if missing:
            self._log(
                "warn",
                f"{name} 本次没采到「{'/'.join(missing)}」——这种颜色会回退默认区间判定。"
                "等查克拉变成那种颜色时再点一次学习，就能一起学进来",
            )
        if self._learn_last:
            self._log(
                "muted",
                "　".join(
                    f"槽{i + 1}({','.join(str(v) for v in px)})"
                    f"{classify_pixel(px, self.cfg.rgb_tol, ranges)}"
                    for i, px in enumerate(self._learn_last)
                ),
            )
            if any(
                classify_pixel(px, self.cfg.rgb_tol, ranges) == "未知"
                for px in self._learn_last
            ):
                self._log(
                    "warn",
                    "有槽位的颜色不在任何区间内：说明该取色点位置不稳定，"
                    "点「实时画面」把它挪到勾玉上更实的位置再学一次",
                )
        self._update_range_label()
        self._test_frame(silent=True)

    def _reset_ranges(self) -> None:
        side = self.combo_preview.currentData() or "right"
        if side == "right":
            self.cfg.color_ranges = {}
            self.cfg.sample_points = []
        else:
            self.cfg.color_ranges_ally = {}
            self.cfg.sample_points_ally = []
        self.cfg.save()
        name = "敌方(右)" if side == "right" else "我方(左)"
        self._log("info", f"{name} 已重置：区间回到默认，取色点回到槽位中心")
        self._update_range_label()
        self.preview.set_points(self._points_for(side), True)
        self._test_frame(silent=True)

    def _points_for(self, side: str) -> list:
        return list(
            (self.cfg.sample_points if side == "right" else self.cfg.sample_points_ally) or []
        )

    def _set_points_for(self, side: str, pts: list) -> None:
        if side == "right":
            self.cfg.sample_points = pts
        else:
            self.cfg.sample_points_ally = pts

    def _on_preview_side(self) -> None:
        side = self.combo_preview.currentData() or "right"
        self.preview.set_points(self._points_for(side), True)
        self._test_frame(silent=True)

    def _on_point_set(self, slot: int, rx: float, ry: float) -> None:
        """在预览画面上点一下，把该槽的取色点定到这个位置（按当前预览侧保存）。"""
        side = self.combo_preview.currentData() or "right"
        pts = self._points_for(side)
        while len(pts) < self.cfg.slot_count:
            pts.append(None)
        pts[slot] = [round(rx, 5), round(ry, 5)]
        self._set_points_for(side, pts)
        self.cfg.save()
        name = "敌方" if side == "right" else "我方"
        self._log(
            "info",
            f"{name} 槽 {slot + 1} 取色点已设为 ({rx * 100:.0f}%, {ry * 100:.0f}%)",
        )
        self._test_frame(silent=True)

    def _on_record(self, rgb) -> None:
        """存档一张通灵/秘卷截图，并刷新缩略图。"""
        import os

        from PIL import Image

        try:
            d = os.path.join(APP_DIR, "记录")
            os.makedirs(d, exist_ok=True)
            name = f"{time.strftime('%m%d_%H%M%S')}_{int(time.time() * 1000) % 1000:03d}.png"
            Image.fromarray(rgb).save(os.path.join(d, name))
            pm = QPixmap.fromImage(ndarray_to_qimage(rgb)).scaled(
                104, 58,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            # 先进先出：整体右移一格
            for i in range(len(self._thumbs) - 1, 0, -1):
                self._thumbs[i].setPixmap(self._thumbs[i - 1].pixmap())
            self._thumbs[0].setPixmap(pm)
            self._log("info", f"记录：{name}")
        except Exception as exc:
            self._log("warn", f"记录失败：{exc}")

    def _on_overlay_toggle(self, active: bool) -> None:
        """悬浮窗右上角按钮：手动暂停/恢复判定。"""
        if self.monitor:
            self.monitor.set_paused(not active)
        self._log("info", "已恢复判定" if active else "已暂停判定（悬浮窗按钮）")
        if not active:
            self.timer_label.setText("已暂停")
            self.timer_hint.setText("已通过悬浮窗暂停判定，再点一次恢复")
            self.timer_label.style().unpolish(self.timer_label)
            self.timer_label.style().polish(self.timer_label)

    def _on_opacity(self, v: int) -> None:
        self.cfg.overlay_opacity = v
        if self.overlay:
            self.overlay.apply_opacity(v)

    def _ensure_overlay(self) -> None:
        if self.overlay is None:
            self.overlay = Overlay(self.cfg.overlay_scale, self.cfg.overlay_opacity)
            self.overlay.toggled.connect(self._on_overlay_toggle)
            self._apply_overlay_style()
            if self.cfg.overlay_x >= 0 and self.cfg.overlay_y >= 0:
                self.overlay.move(self.cfg.overlay_x, self.cfg.overlay_y)
            else:
                scr = self.screen().availableGeometry() if self.screen() else None
                if scr:
                    self.overlay.move(scr.right() - self.overlay.width() - 40, scr.top() + 80)

    def _toggle_overlay(self) -> None:
        self._ensure_overlay()
        showing = not self.overlay.isVisible()
        if showing:
            self._apply_overlay_style()
            self.overlay.show()
            self.overlay.update_state(-1, self.cfg.cd_seconds, self._running, "",
                                      ally_remaining=-1, ally_hit=False)
        else:
            self.overlay.hide()
        self._syncing = True
        self.chk_overlay.setChecked(showing)
        self._syncing = False
        self.cfg.overlay_enabled = showing
        self.cfg.save()

    # ------------------------------------------------------------ 日志
    def _set_text(self, key: str, label: QLabel, text: str) -> None:
        """同样的文字不重复 setText，省掉无谓的重排。"""
        if self._ui_cache.get(key) == text:
            return
        self._ui_cache[key] = text
        label.setText(text)

    def _log(self, level: str, text: str) -> None:
        if not hasattr(self, "log"):
            return
        palette = {
            "hit": "#E5484D",
            "warn": "#D9822B",
            "error": "#E5484D",
            "info": "#4A5162",
            "muted": "#A2A9B8",
        }
        color = palette.get(level, "#4A5162")
        ts = time.strftime("%H:%M:%S")
        self.log.appendHtml(
            f'<span style="color:#B7BDCA">{ts}</span> '
            f'<span style="color:{color}">{html.escape(text)}</span>'
        )

    # ------------------------------------------------------------ 关闭
    def closeEvent(self, event) -> None:  # noqa: N802
        self._collect_cfg()
        self.cfg.save()
        self._stop()
        self._hotkeys.shutdown()
        if self._picker:
            self._picker.close()
        event.accept()
