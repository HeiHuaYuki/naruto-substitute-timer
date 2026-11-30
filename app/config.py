"""配置模型与持久化。

坐标一律使用「屏幕物理像素」，与 Qt 逻辑坐标通过 dpr 换算。
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(APP_DIR, "config.json")


@dataclass
class Region:
    """屏幕上的矩形区域（物理像素）。"""

    x: int = 0
    y: int = 0
    w: int = 0
    h: int = 0

    @property
    def valid(self) -> bool:
        return self.w >= 6 and self.h >= 4

    def box(self) -> tuple[int, int, int, int]:
        """返回 (left, top, right, bottom)，供 PIL 的 bbox 使用。"""
        return self.x, self.y, self.x + self.w, self.y + self.h

    def rect(self) -> tuple[int, int, int, int]:
        """返回抓屏接口需要的 (x, y, w, h)。

        注意别和 box() 混用：抓屏接口的第 3、4 个参数是宽高，
        传成 right/bottom 会截出远超区域的大图（表现为大片纯黑）。
        """
        return self.x, self.y, self.w, self.h

    def text(self) -> str:
        if not self.valid:
            return "未标定"
        return f"{self.w}×{self.h} @ ({self.x}, {self.y})"

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict | None) -> "Region":
        d = d or {}
        return Region(*(int(d.get(k, 0) or 0) for k in ("x", "y", "w", "h")))


@dataclass
class Config:
    # ---- 身份判定 ----
    username: str = ""
    # auto: 敌方在右（默认）；left: 敌方在左
    side_mode: str = "auto"

    # ---- 标定区域（物理像素）----
    enemy_chakra: Region = field(default_factory=Region)
    enemy_name: Region = field(default_factory=Region)
    ally_chakra: Region = field(default_factory=Region)
    hint_region: Region = field(default_factory=Region)
    record_region: Region = field(default_factory=Region)
    ally_name: Region = field(default_factory=Region)

    # ---- 窗口跟随 ----
    # 开启后，区域坐标会随游戏窗口移动自动平移，避免换位置后失效
    bind_window: bool = True
    window_keyword: str = "MuMu"
    bind_x: int = -99999  # 标定时的窗口客户区原点（-99999 表示未绑定）
    bind_y: int = -99999
    bind_w: int = 0  # 标定时的客户区尺寸，用于窗口缩放时按比例映射
    bind_h: int = 0

    # ---- 查克拉识别 ----
    slot_count: int = 4
    rgb_tol: int = 4  # RGB 区间容差（原项目默认 4）
    sample_points: list = field(default_factory=list)       # 敌方(右)每槽取色点，相对坐标 0~1
    sample_points_ally: list = field(default_factory=list)  # 我方(左)每槽取色点
    color_ranges: dict = field(default_factory=dict)        # 敌方(右)学到的 RGB 区间，空=用默认
    color_ranges_ally: dict = field(default_factory=dict)   # 我方(左)学到的 RGB 区间
    confirm_frames: int = 2  # 点数变化需连续多少帧确认，滤掉瞬间闪光
    # ---- 辅助提示（只提示，不代打）----
    hint_enabled: bool = False
    hint_threshold: int = 200

    # ---- 通灵/秘卷记录（只截图，不操作游戏）----
    record_enabled: bool = False
    record_interval: float = 0.6

    match_only: bool = False  # 自动按画面静止暂停（默认关，交给悬浮窗手动控制）
    idle_seconds: float = 4.0 # 画面静止超过此时长视为不在对局
    start_chakra: int = 2    # 开局双方默认查克拉点数
    warmup: float = 0.9      # 开局采样时长（秒），用于确定基准点数

    # ---- 替身判定 ----
    cd_seconds: float = 15.0
    min_delta: int = 1
    max_delta: int = 1  # 按规则替身固定掉 1 点，收紧可避免误判
    sound: bool = True
    auto_hide: bool = True

    # ---- 采集 ----
    fps: int = 15

    # ---- 悬浮窗 ----
    overlay_enabled: bool = True
    overlay_x: int = -1
    overlay_y: int = -1
    overlay_click_through: bool = False
    overlay_scale: int = 100
    overlay_opacity: int = 60
    overlay_radius: int = 16
    overlay_show_label: bool = True
    overlay_show_dots: bool = True
    overlay_show_count: bool = True
    overlay_show_bar: bool = True
    overlay_compact: bool = False
    overlay_auto_fade: bool = True
    overlay_enemy_color: str = "#FF6B2C"
    overlay_ally_color: str = "#2AA4DB"

    # ---- 全局快捷键 ----
    hotkey_enabled: bool = True
    hotkey_toggle: str = "F8"   # 开始/暂停监控
    hotkey_overlay: str = "F9"  # 显示/隐藏悬浮窗

    # ---------------------------------------------------------------
    def to_dict(self) -> dict:
        d = asdict(self)
        return d

    @staticmethod
    def from_dict(d: dict) -> "Config":
        cfg = Config()
        region_fields = (
            "enemy_chakra", "enemy_name", "ally_chakra", "ally_name",
            "hint_region", "record_region",
        )
        for f in region_fields:
            setattr(cfg, f, Region.from_dict(d.get(f)))
        for key, value in d.items():
            if key in region_fields:
                continue
            if not hasattr(cfg, key):
                continue
            cur = getattr(cfg, key)
            try:
                if isinstance(cur, bool):
                    setattr(cfg, key, bool(value))
                elif isinstance(cur, int):
                    setattr(cfg, key, int(value))
                elif isinstance(cur, float):
                    setattr(cfg, key, float(value))
                elif isinstance(cur, dict):
                    if isinstance(value, dict):
                        setattr(cfg, key, {str(k): [list(v[0]), list(v[1])] for k, v in value.items()
                                           if isinstance(v, (list, tuple)) and len(v) == 2})
                elif isinstance(cur, list):
                    if isinstance(value, (list, tuple)):
                        setattr(cfg, key, [v if isinstance(v, list) else list(v) if isinstance(v, tuple) else v for v in value])
                elif isinstance(cur, str):
                    setattr(cfg, key, str(value))
            except (TypeError, ValueError):
                pass
        return cfg

    def save(self, path: str = CONFIG_PATH) -> None:
        try:
            with open(path, "w", encoding="utf-8") as fp:
                json.dump(self.to_dict(), fp, ensure_ascii=False, indent=2)
        except OSError:
            pass

    @staticmethod
    def load(path: str = CONFIG_PATH) -> "Config":
        if not os.path.exists(path):
            return Config()
        try:
            with open(path, "r", encoding="utf-8") as fp:
                return Config.from_dict(json.load(fp))
        except (OSError, ValueError):
            return Config()
