"""替身检测引擎：独立线程采集 + 状态机 + 倒计时。"""

from __future__ import annotations

import threading
import time
from copy import copy
import winsound
from collections import Counter
from dataclasses import dataclass

import numpy as np
from PySide6.QtCore import QThread, Signal

from .analyzer import ChakraResult, analyze_chakra, health_check
from .capture import PrintWindowGrabber, WindowBinder, find_window, make_grabber, window_client_size
from .config import Config, Region

SIDE_LABEL = {"left": "左侧", "right": "右侧"}


def map_region(region: Region, cfg: Config, origin, size) -> Region:
    """把标定坐标映射到游戏窗口的当前状态。

    窗口会移动也会缩放，所以既要补位移，也要按客户区尺寸等比换算。
    """
    if not cfg.bind_window or cfg.bind_x <= -99999 or cfg.bind_y <= -99999:
        return region
    if not origin:
        return region
    sx = sy = 1.0
    if size and cfg.bind_w > 0 and cfg.bind_h > 0:
        sx = size[0] / cfg.bind_w
        sy = size[1] / cfg.bind_h
    nx = int(round(origin[0] + (region.x - cfg.bind_x) * sx))
    ny = int(round(origin[1] + (region.y - cfg.bind_y) * sy))
    nw = max(4, int(round(region.w * sx)))
    nh = max(4, int(round(region.h * sy)))
    if (nx, ny, nw, nh) == (region.x, region.y, region.w, region.h):
        return region
    return Region(nx, ny, nw, nh)


def looks_broken(rgb) -> bool:
    """判断这一帧是否「没截到东西」。

    注意不能用整块均值：标定框常常一半压在窗口外，
    均值看着还正常，实际上大部分是纯黑。所以看极端像素的占比。
    """
    if rgb is None or getattr(rgb, "size", 0) == 0:
        return True
    v = rgb.max(axis=2)
    total = float(v.size)
    black = float((v < 12).sum()) / total
    white = float((v > 248).sum()) / total
    return black > 0.5 or white > 0.75 or float(v.mean()) < 8.0


class CountStabilizer:
    """抖动抑制：连续在 N / N+1 之间来回跳时，按较高的值处理。

    满查克拉特效会让最右边那格亮度在阈值附近反复横跳，
    表现为 4 和 3 交替；这种高频翻转不是真的掉点。
    """

    def __init__(self, window: int = 10, min_flips: int = 3) -> None:
        from collections import deque

        self._buf = deque(maxlen=max(6, window))
        self.min_flips = max(2, min_flips)
        self.suppressed = False

    def reset(self) -> None:
        self._buf.clear()
        self.suppressed = False

    def push(self, value: int) -> int:
        self._buf.append(value)
        if len(self._buf) < 6:
            self.suppressed = False
            return value
        data = list(self._buf)
        lo, hi = min(data), max(data)
        if hi - lo != 1:
            self.suppressed = False
            return value
        flips = 0
        prev = data[0]
        for cur in data[1:]:
            if cur != prev:
                flips += 1
                prev = cur
        if flips >= self.min_flips:
            self.suppressed = True
            return hi
        self.suppressed = False
        return value


class SubstituteStateMachine:
    """替身判定状态机：敌方查克拉点数下降即开始冷却计时。

    - 掉点数需落在 [min_delta, max_delta] 区间，用于排除奥义等大额消耗
    - 冷却期内不再触发，避免同一动作重复计时
    """

    def __init__(
        self,
        cd_seconds: float,
        min_delta: int,
        max_delta: int,
        confirm_frames: int = 2,
    ) -> None:
        self.cd_seconds = max(0.1, float(cd_seconds))
        self.min_delta = max(1, int(min_delta))
        self.max_delta = max(self.min_delta, int(max_delta))
        self.confirm_frames = max(1, int(confirm_frames))
        self.last_count: int | None = None   # 已确认的点数
        self.ready_at: float = 0.0
        self.prev_count: int | None = None
        self.last_change: int = 0  # 本帧确认的变化量：正=上升，负=下降，0=无
        self._pending: int | None = None
        self._pending_n = 0

    def reset(self) -> None:
        self.last_count = None
        self.ready_at = 0.0
        self._pending = None
        self._pending_n = 0

    def feed(self, count: int, now: float) -> tuple[bool, str]:
        """喂入一帧点数。

        点数需要连续 confirm_frames 帧保持一致才会被采纳，
        这样能量条冒蓝光这类一两帧的瞬时干扰就不会被判成掉点。

        返回 (是否触发, 事件类型)：hit / cooldown / out_of_range / ''。
        """
        if self.confirm_frames <= 1:
            newv = count
        else:
            if self.last_count is not None and count == self.last_count:
                self._pending = None
                self._pending_n = 0
                self.last_change = 0
                return False, ""
            if count == self._pending:
                self._pending_n += 1
            else:
                self._pending = count
                self._pending_n = 1
            if self._pending_n < self.confirm_frames:
                self.last_change = 0  # 还在确认中，不算变化
                return False, ""
            newv = count

        prev = self.last_count
        self.last_count = newv
        self._pending = None
        self._pending_n = 0
        self.prev_count = prev
        self.last_change = (newv - prev) if prev is not None else 0

        fired = False
        note = ""
        if prev is not None and newv < prev:
            delta = prev - newv
            if self.min_delta <= delta <= self.max_delta:
                if now >= self.ready_at:
                    self.ready_at = now + self.cd_seconds
                    fired = True
                    note = "hit"
                else:
                    note = "cooldown"
            else:
                note = "out_of_range"
        return fired, note

    def remaining(self, now: float) -> float:
        return max(0.0, self.ready_at - now)


@dataclass
class FrameState:
    """一帧的完整状态。右侧=敌方，左侧=我方（与原项目一致，只按屏幕左右区分）。"""

    ok: bool = False
    rgb: object = None            # 敌方区域截图
    chakra: ChakraResult | None = None
    remaining: float = 0.0
    ally_rgb: object = None       # 我方区域截图
    ally_chakra: ChakraResult | None = None
    ally_remaining: float = 0.0
    total: float = 15.0
    enemy_side: str = "right"
    error: str = ""
    triggered: bool = False
    triggered_side: str = ""
    paused: bool = False
    elapsed: float = 0.0
    latency_ms: float = 0.0


class _Side:
    """单侧（左/右）的运行时状态。"""

    __slots__ = (
        "region", "machine", "stab", "prev_slots", "has_hit", "samples",
        "last_bytes", "last_res",
    )

    def __init__(self, cfg: Config, region: Region) -> None:
        self.region = region
        self.machine = SubstituteStateMachine(
            cfg.cd_seconds, cfg.min_delta, cfg.max_delta, cfg.confirm_frames
        )
        self.stab = CountStabilizer()
        self.prev_slots = None
        self.has_hit = False
        self.samples: list[int] = []
        self.last_bytes = None
        self.last_res = None

    def reset(self) -> None:
        self.machine.reset()
        self.stab.reset()
        self.prev_slots = None
        self.last_bytes = None
        self.last_res = None


class Monitor(QThread):
    """按固定频率抓取敌方查克拉条，检测数量下降并计时。"""

    frame = Signal(object)
    triggered = Signal(str, float)  # side, timestamp
    hint = Signal()
    record = Signal(object)  # 通灵/秘卷区域截图（numpy 数组）
    logline = Signal(str, str)
    failed = Signal(str)

    def __init__(self, cfg: Config, parent=None) -> None:
        super().__init__(parent)
        self.cfg = cfg
        self._running = False
        self.side = cfg.side_mode if cfg.side_mode in ("left", "right") else "right"
        self.binder = WindowBinder(cfg.window_keyword) if cfg.bind_window else None
        self._last_warn = 0.0
        self._prev_slots: list[bool] | None = None
        self._pw: PrintWindowGrabber | None = None
        self._pw_noted = False
        self._pw_frames = 0
        self._user_paused = False
        self._hint_on = False
        self._hint_last = 0.0
        self._last_unknown = 0.0
        self._rec_last = 0.0
        self._rec_prev = None

    # ----------------------------------------------------------
    def set_paused(self, paused: bool) -> None:
        """手动暂停/恢复判定（悬浮窗按钮）。"""
        self._user_paused = bool(paused)

    # ----------------------------------------------------------
    def resolve_region(self, region: Region) -> Region:
        """把标定坐标映射到窗口的当前位置与尺寸。

        窗口除了会移动，还可能被缩放（最大化/还原/拖边），
        只做平移会让区域整体错位，所以按客户区尺寸等比换算。
        """
        if not self.binder:
            return region
        return map_region(region, self.cfg, self.binder.origin(), window_client_size(self.binder.hwnd))

    # ----------------------------------------------------------
    def stop(self) -> None:
        self._running = False
        if self.isRunning():
            self.wait(2500)

    def beep(self) -> None:
        if not self.cfg.sound:
            return

        def _run():
            try:
                winsound.Beep(920, 120)
                winsound.Beep(1280, 120)
            except Exception:
                pass

        threading.Thread(target=_run, daemon=True).start()

    def _region(self) -> Region:
        if self.side == "left" and self.cfg.ally_chakra.valid:
            return self.cfg.ally_chakra
        return self.cfg.enemy_chakra

    def _grab_via_window(self, region: Region, fallback):
        """GDI 截到空白（窗口被遮挡）时，改用 PrintWindow 直接抓窗口内容。"""
        hwnd = self.binder.hwnd if self.binder else 0
        if not hwnd:
            hwnd = find_window(self.cfg.window_keyword)
        if not hwnd:
            return fallback
        if self._pw is None:
            self._pw = PrintWindowGrabber()
        try:
            alt = self._pw.grab_region(hwnd, region.x, region.y, region.w, region.h)
        except Exception:
            return fallback
        if looks_broken(alt):
            return fallback
        self._pw_frames += 1
        if not self._pw_noted:
            self._pw_noted = True
            self.logline.emit(
                "info",
                "检测到游戏画面被其他窗口遮挡，已改为直接抓取窗口内容（帧率会略降）",
            )
        return alt

    # ----------------------------------------------------------
    def run(self) -> None:  # noqa: C901
        cfg = self.cfg
        self._running = True

        sides: dict[str, _Side] = {}
        if cfg.enemy_chakra.valid:
            sides["right"] = _Side(cfg, cfg.enemy_chakra)
        if cfg.ally_chakra.valid:
            sides["left"] = _Side(cfg, cfg.ally_chakra)
        if not sides:
            self.failed.emit("还没有标定查克拉条区域，请先点『标定』框选。")
            self._running = False
            return

        try:
            grabber = make_grabber()
        except Exception as exc:
            self.failed.emit(f"抓屏初始化失败：{exc}")
            self._running = False
            return

        labels = {"right": "敌方(右)", "left": "我方(左)"}
        interval = 1.0 / max(1, min(60, cfg.fps))
        prev_rgb = None
        last_motion = time.time()
        was_active = True
        last_switch = 0.0
        warmup_end = time.time() + max(0.0, float(cfg.warmup))
        last_emit = 0.0
        emit_gap = 1.0 / 30.0
        self._active = True

        self.logline.emit(
            "info",
            "开始监控 · "
            + " / ".join(f"{labels[k]} {sides[k].region.w}×{sides[k].region.h}" for k in sides)
            + f" · {cfg.slot_count} 槽 · 颜色区间 "
            + ("默认" if not (cfg.color_ranges or cfg.color_ranges_ally) else "含学习值")
            + f" · CD {cfg.cd_seconds:g}s",
        )

        while self._running:
            t_start = time.perf_counter()
            now = time.time()
            state = FrameState(total=max(0.1, cfg.cd_seconds))

            for key, sd in sides.items():
                region = self.resolve_region(sd.region)
                try:
                    t_side = time.perf_counter()
                    rgb = grabber.grab(*region.rect())
                    if looks_broken(rgb):
                        rgb = self._grab_via_window(region, rgb)

                    # 画面没变就复用上一次的分析结果，省掉一轮 numpy 计算
                    raw = rgb.tobytes()
                    if raw == sd.last_bytes and sd.last_res is not None:
                        res = copy(sd.last_res)
                    else:
                        res = analyze_chakra(
                            rgb,
                            slot_count=cfg.slot_count,
                            points=(
                                cfg.sample_points if key == "right"
                                else cfg.sample_points_ally
                            ),
                            tol=cfg.rgb_tol,
                            ranges=(
                                cfg.color_ranges if key == "right"
                                else cfg.color_ranges_ally
                            ) or None,
                        )
                        sd.last_bytes = raw
                        sd.last_res = res
                    state.latency_ms = max(
                        state.latency_ms, (time.perf_counter() - t_side) * 1000.0
                    )
                    state.ok = True
                    if key == "right":
                        state.chakra, state.rgb = res, rgb
                    else:
                        state.ally_chakra, state.ally_rgb = res, rgb

                    # 对局活跃度只看右侧画面，判一次就够
                    if key == "right" and cfg.match_only:
                        if prev_rgb is not None and prev_rgb.shape == rgb.shape:
                            motion = float(
                                np.abs(rgb.astype(np.int16) - prev_rgb.astype(np.int16)).mean()
                            )
                            if motion >= 2.0:
                                last_motion = now
                        static = (now - last_motion) > max(1.0, cfg.idle_seconds)
                        bad = bool(health_check(rgb)) and self._pw_frames == 0
                        active = (not static) and (not bad)
                        if active != was_active:
                            if now - last_switch < 2.0:
                                active = was_active
                            else:
                                was_active = active
                                last_switch = now
                                self.logline.emit(
                                    "info",
                                    "检测到对局画面，开始判定"
                                    if active
                                    else "画面静止或无对局，已暂停判定",
                                )
                        self._active = active
                    prev_rgb = rgb

                    if self._user_paused or not self._active:
                        sd.reset()
                        state.paused = True
                        continue

                    # 开局采样
                    if now < warmup_end:
                        sd.samples.append(res.count)
                        continue
                    if sd.samples:
                        counts = Counter(sd.samples).most_common()
                        base = counts[0][0] if counts else cfg.start_chakra
                        if base <= 0 or base > cfg.slot_count:
                            base = cfg.start_chakra
                        sd.machine.last_count = base
                        self.logline.emit(
                            "info", f"{labels[key]} 基准 {base} 点（采样 {len(sd.samples)} 帧）"
                        )
                        sd.samples = []

                    if not res.valid:
                        # 出现未知颜色，按原项目做法保持上一次状态
                        if now - self._last_unknown > 4.0:
                            self._last_unknown = now
                            self.logline.emit(
                                "muted",
                                f"{labels[key]} 颜色出现「未知」（{'/'.join(res.states)}），"
                                "该帧跳过；若持续出现请点『学习颜色』",
                            )
                        state.paused = state.paused
                        if key == "right":
                            state.remaining = sd.machine.remaining(now)
                        else:
                            state.ally_remaining = sd.machine.remaining(now)
                        continue

                    stable = sd.stab.push(res.count)
                    if sd.stab.suppressed and stable != res.count:
                        res = ChakraResult(
                            count=stable,
                            slots=[i < stable for i in range(len(res.slots))],
                            values=res.values,
                            states=res.states,
                            valid=res.valid,
                            rgbs=res.rgbs,
                        )
                        if key == "right":
                            state.chakra = res
                        else:
                            state.ally_chakra = res

                    fired, note = sd.machine.feed(stable, now)
                    prev_c = sd.machine.prev_count or 0
                    if fired:
                        sd.has_hit = True
                        state.triggered = True
                        state.triggered_side = key
                        self.triggered.emit(key, now)
                        self.beep()
                        self.logline.emit(
                            "hit",
                            f"{labels[key]} 替身 · 查克拉 {prev_c} → {stable}"
                            f"（-{prev_c - stable}）· 倒计时 {cfg.cd_seconds:g}s",
                        )
                    elif note == "cooldown":
                        self.logline.emit(
                            "warn", f"{labels[key]} 查克拉 {prev_c} → {stable}，冷却未结束，忽略"
                        )
                    elif note == "out_of_range":
                        dlt = prev_c - stable
                        self.logline.emit(
                            "muted",
                            f"{labels[key]} 查克拉 {prev_c} → {stable}（-{dlt} 超出 "
                            f"{sd.machine.min_delta}~{sd.machine.max_delta}），不判定",
                        )
                    elif sd.machine.last_change > 0:
                        self.logline.emit(
                            "muted", f"{labels[key]} 查克拉 +{sd.machine.last_change}（技能命中）"
                        )

                    remain = sd.machine.remaining(now)
                    if key == "right":
                        state.remaining = remain
                    else:
                        state.ally_remaining = remain

                except Exception as exc:
                    state.error = str(exc)
                    if t_start - self._last_warn > 1.0:
                        self._last_warn = t_start
                        self.logline.emit("error", f"{labels[key]} 采集失败：{exc}")

            # 通灵/秘卷记录：区域画面明显变化时存一张
            if cfg.record_enabled and cfg.record_region.valid:
                if now - self._rec_last >= max(0.2, cfg.record_interval):
                    self._rec_last = now
                    try:
                        rregion = self.resolve_region(cfg.record_region)
                        rrgb = grabber.grab(*rregion.rect())
                        if not looks_broken(rrgb):
                            diff = 999.0
                            if self._rec_prev is not None and self._rec_prev.shape == rrgb.shape:
                                diff = float(
                                    np.abs(
                                        rrgb.astype(np.int16) - self._rec_prev.astype(np.int16)
                                    ).mean()
                                )
                            if diff >= 8.0:
                                self._rec_prev = rrgb
                                self.record.emit(rrgb)
                    except Exception:
                        pass

            if t_start - last_emit >= emit_gap:
                last_emit = t_start
                self.frame.emit(state)

            delay = interval - (time.perf_counter() - t_start)
            if delay > 0:
                time.sleep(delay)

        try:
            grabber.close()
        except Exception:
            pass
        if self._pw:
            self._pw.close()
            self._pw = None
        self.logline.emit("info", "监控已停止。")
