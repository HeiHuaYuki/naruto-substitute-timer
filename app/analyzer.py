"""图像识别：查克拉（勾玉）点数统计 + 玩家名比对。"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


@dataclass
class ChakraResult:
    """一次识别结果。

    states 记录每个槽的颜色分类（暗青/亮蓝/赤金/未知），
    valid=False 表示出现"未知"像素——按原项目做法，这一帧不更新状态。
    """

    count: int = 0
    slots: list[bool] = field(default_factory=list)
    values: list[float] = field(default_factory=list)
    states: list[str] = field(default_factory=list)
    valid: bool = True
    rgbs: list = field(default_factory=list)  # 每槽实际取到的像素 RGB

    @property
    def total(self) -> int:
        return len(self.slots)

    def pattern(self) -> str:
        return "".join("●" if s else "○" for s in self.slots)


# 原项目 v4.8 的颜色区间：(最小RGB, 最大RGB)，判定顺序 赤金 > 亮蓝 > 暗青
DEFAULT_RANGES: dict[str, tuple[tuple[int, int, int], tuple[int, int, int]]] = {
    "赤金": ((179, 19, 1), (255, 255, 206)),
    "亮蓝": ((0, 120, 170), (225, 255, 255)),
    "暗青": ((13, 3, 1), (60, 55, 103)),
}
LIT_STATES = ("亮蓝", "赤金")

# 兜底区间：只用于「学到的区间没覆盖这个像素」时。
# 组内实测未点亮的蓝豆会比原项目给的暗青上限亮不少（B 到 160 左右），
# 但 G 仍在 100 以下，靠 G 就能和点亮的蓝豆区分开。
FALLBACK_RANGES: dict[str, tuple[tuple[int, int, int], tuple[int, int, int]]] = {
    "赤金": ((179, 19, 1), (255, 255, 206)),
    "亮蓝": ((0, 120, 170), (225, 255, 255)),
    "暗青": ((0, 0, 1), (75, 115, 190)),
}


def classify_pixel(px, tol: int = 4, ranges=None) -> str:
    """按 RGB 区间给一个像素分类，和原项目一致：赤金 > 亮蓝 > 暗青 > 未知。"""
    table = ranges or DEFAULT_RANGES
    r, g, b = int(px[0]), int(px[1]), int(px[2])
    for name, (lo, hi) in table.items():
        if (
            lo[0] - tol <= r <= hi[0] + tol
            and lo[1] - tol <= g <= hi[1] + tol
            and lo[2] - tol <= b <= hi[2] + tol
        ):
            return name
    return "未知"


def _in_box(px, box) -> bool:
    lo, hi = box
    return all(lo[i] <= int(px[i]) <= hi[i] for i in range(3))


def _box_of(samples, margin: int):
    """取一组颜色的每通道极值，再向外放宽 margin。"""
    lo = [255, 255, 255]
    hi = [0, 0, 0]
    for px in samples:
        for i in range(3):
            v = int(px[i])
            if v < lo[i]:
                lo[i] = v
            if v > hi[i]:
                hi[i] = v
    return (
        (max(0, lo[0] - margin), max(0, lo[1] - margin), max(0, lo[2] - margin)),
        (min(255, hi[0] + margin), min(255, hi[1] + margin), min(255, hi[2] + margin)),
    )


def _mean_ch(samples, i: int) -> float:
    return sum(int(px[i]) for px in samples) / max(1, len(samples))


def _kmeans_rgb(pts, iters: int = 40):
    """按 RGB 距离把样本分两簇。返回 (簇A, 簇B, 中心A, 中心B) 或 None。"""
    order = sorted(pts, key=lambda p: max(p))
    c1 = [float(v) for v in order[0]]
    c2 = [float(v) for v in order[-1]]
    g1: list = []
    g2: list = []
    for _ in range(iters):
        g1, g2 = [], []
        for px in pts:
            d1 = sum((px[i] - c1[i]) ** 2 for i in range(3))
            d2 = sum((px[i] - c2[i]) ** 2 for i in range(3))
            (g1 if d1 <= d2 else g2).append(px)
        if not g1 or not g2:
            return None
        n1 = [sum(p[i] for p in g1) / len(g1) for i in range(3)]
        n2 = [sum(p[i] for p in g2) / len(g2) for i in range(3)]
        settled = all(abs(n1[i] - c1[i]) < 0.5 for i in range(3)) and all(
            abs(n2[i] - c2[i]) < 0.5 for i in range(3)
        )
        c1, c2 = n1, n2
        if settled:
            break
    return g1, g2, c1, c2


def learn_ranges(samples, margin: int = 18):
    """从实际像素学出颜色区间，替代原项目写死的那 6 个数字。

    1) 按 RGB 距离聚类成两簇（不是按亮度，避免把「同色不同亮」硬拆开）；
    2) 亮的一簇视为有豆，暗的一簇视为空豆；
    3) 暗簇必须真的暗（亮度过高说明点位没落在勾玉上），否则拒绝学习；
    4) 有豆那簇若同时包含偏蓝和偏金，拆成 亮蓝 / 赤金 两套；
    5) 每套取通道极值，余量从大到小试，取最大的「零误分」方案。

    返回 (ranges, note)。ranges 为 {名称: [[lo...], [hi...]]}，失败时 (None, 原因)。
    """
    pts = [tuple(int(c) for c in px[:3]) for px in samples if px is not None]
    if len(pts) < 8:
        return None, f"采样太少（{len(pts)} 个点）"

    res = _kmeans_rgb(pts)
    if not res:
        return None, "只采到一种状态，请让查克拉有变化后再学习"
    g1, g2, c1, c2 = res

    if max(c1) >= max(c2):
        lit, dark, cl, cd = g1, g2, c1, c2
    else:
        lit, dark, cl, cd = g2, g1, c2, c1

    if len(dark) < 3 or len(lit) < 3:
        return None, f"某一状态样本不足（暗 {len(dark)} / 亮 {len(lit)}），请在对局中再学一次"

    # 暗簇还这么亮，说明点位没落在空豆上，学出来也是错的
    if max(cd) > 205:
        return None, (
            f"最暗的一簇亮度仍有 {max(cd):.0f}，不像空豆——"
            "请确认取色点落在勾玉上（空豆时也应能看到深色豆体）"
        )
    if max(cl) - max(cd) < 20:
        return None, (
            f"亮暗差异太小（{max(cd):.0f} → {max(cl):.0f}）——大概率整场都是同一种状态。"
            "请等查克拉真的发生变化（放替身 / 被打）后再学"
        )

    # 有豆的一簇里，蓝色和金色分开建区间
    groups: list[tuple[str, list]] = []
    blues = [px for px in lit if px[2] >= px[0]]
    golds = [px for px in lit if px[2] < px[0]]
    if len(blues) >= 3 and len(golds) >= 3:
        groups.append(("亮蓝", blues))
        groups.append(("赤金", golds))
    else:
        groups.append(("赤金" if _mean_ch(lit, 0) - _mean_ch(lit, 2) > 40 else "亮蓝", lit))
    groups.append(("暗青", dark))

    best = None
    for m in range(max(0, margin), -1, -2):
        boxes = [(name, _box_of(grp, m)) for name, grp in groups]
        wrong = 0
        for name, grp in groups:
            others = [b for n2, b in boxes if n2 != name]
            for px in grp:
                if any(_in_box(px, b) for b in others):
                    wrong += 1
        if best is None or wrong < best[0]:
            best = (wrong, boxes, m)
        if wrong == 0:
            break
    wrong, boxes, used_m = best

    ranges = {name: [list(box[0]), list(box[1])] for name, box in boxes}
    detail = "；".join(
        f"{name} {'/'.join(str(v) for v in box[0])}~{'/'.join(str(v) for v in box[1])}"
        for name, box in boxes
    )
    return ranges, f"{detail}（余量 {used_m}，误分 {wrong}）"


def analyze_chakra(
    rgb: np.ndarray,
    slot_count: int = 4,
    points: list | None = None,
    tol: int = 4,
    ranges=None,
    fallback: bool = True,
) -> ChakraResult:
    """完全按原项目的方式：每个豆只采一个像素，按 RGB 区间分类。

    - 取色点是用户标定的相对坐标（0~1）；没标定时退回该槽中心
    - 任一槽出现"未知"颜色，整帧标记为 valid=False，调用方应保持上一次状态
    - 只有"亮蓝/赤金"算作有豆

    fallback=True 时，学到的区间没覆盖的颜色会再按默认区间判一次。
    因为一次学习只能看到当前那一种颜色——满查克拉是金色、非满时是蓝色，
    只学一种就会把另一种判成「未知」，整帧跳过。
    """
    if rgb is None or rgb.size == 0:
        return ChakraResult(0, [False] * slot_count, [0.0] * slot_count, ["未知"] * slot_count, False)

    h, w = rgb.shape[:2]
    states: list[str] = []
    values: list[float] = []
    rgbs: list = []
    for i in range(slot_count):
        pt = points[i] if points and i < len(points) else None
        if pt and len(pt) >= 2:
            cx = int(round(float(pt[0]) * w))
            cy = int(round(float(pt[1]) * h))
        else:
            cx = int(round(w * (i + 0.5) / slot_count))
            cy = h // 2
        cx = max(0, min(cx, w - 1))
        cy = max(0, min(cy, h - 1))
        px = rgb[cy, cx]
        st = classify_pixel(px, tol, ranges)
        if st == "未知" and fallback:
            # 学到的区间只覆盖了部分颜色（比如只学到金色）时，
            # 其余颜色再按兜底区间判一次；没学习时也用它兜住暗态蓝
            st = classify_pixel(px, tol, FALLBACK_RANGES)
        states.append(st)
        values.append(float(max(int(px[0]), int(px[1]), int(px[2]))))
        rgbs.append((int(px[0]), int(px[1]), int(px[2])))

    slots = [s in LIT_STATES for s in states]
    valid = "未知" not in states
    return ChakraResult(sum(slots), slots, values, states, valid, rgbs)


def _looks_like_slots(col: np.ndarray, n: int) -> bool:
    """列亮度曲线是否呈现 n 个左右的峰（勾玉之间的暗缝会造成起伏）。

    血条是一整条均匀亮带，峰数很少，借此把它排除掉。
    """
    if col.size < n * 3:
        return False
    k = max(1, int(col.size // (n * 6)))
    if k > 1:
        sm = np.convolve(col, np.ones(k) / k, mode="same")
    else:
        sm = col
    lo, hi = float(sm.min()), float(sm.max())
    if hi - lo < 8.0:
        return False
    th = lo + (hi - lo) * 0.55
    peaks = 0
    for i in range(1, sm.size - 1):
        if sm[i] >= sm[i - 1] and sm[i] > sm[i + 1] and sm[i] >= th:
            peaks += 1
    return max(1, n - 1) <= peaks <= n + 2


def auto_trim(rgb: np.ndarray, slot_count: int = 4, min_gain: float = 0.22):
    """在框选范围内自动定位勾玉条带，返回相对偏移 (dx, dy, w, h)。

    做法：在框内滑动一个高度可变的条带，用两个条件筛选——
    条带要够亮，且横向起伏呈现约 slot_count 个峰（勾玉之间的暗缝），
    这样即使框里混进了上方均匀的血条，也能挑出勾玉那一行。
    无法可靠判断时返回 None（保持用户原始框选）。
    """
    if rgb is None or rgb.size == 0:
        return None
    V = rgb.max(axis=2).astype(np.float32)
    H, W = V.shape[:2]
    if H < 12 or W < slot_count * 5:
        return None

    # 列方向降采样，降低计算量
    step = max(1, W // 160)
    Vs = V[:, ::step]
    Ws = Vs.shape[1]

    min_h = max(8, int(H * 0.14))
    max_h = min(H, max(min_h + 6, int(H * 0.62)))

    best = None
    for hh in range(min_h, max_h + 1, 3):
        for y in range(0, H - hh + 1, 1):
            band = Vs[y:y + hh]
            col = np.percentile(band, 88, axis=0)
            if not _looks_like_slots(col, slot_count):
                continue
            hi = float(np.percentile(col, 90))
            lo = float(np.percentile(col, 10))
            contrast = hi - lo
            if contrast < 12.0 or hi < 60.0:
                continue
            # 对比度高、条带更厚、更靠上的优先
            score = contrast * (hh ** 0.6)
            if best is None or score > best[0]:
                best = (score, y, hh, col)

    if best is None:
        return None
    _, top, nh, col = best

    # 由选中条带的列曲线定左右边界
    hi = float(np.percentile(col, 90))
    lo = float(np.percentile(col, 10))
    th = lo + (hi - lo) * 0.35
    cols = np.where(col >= th)[0]
    if cols.size < 4:
        return None
    left = int(cols.min()) * step
    right = min(W, (int(cols.max()) + 1) * step)
    nw = right - left
    if nw < slot_count * 4:
        return None

    # 只调整垂直范围：横向由槽位等分决定，本来就容错，乱改反而更糟
    if (H - nh) / max(1, H) < min_gain:
        return None
    return (0, top, W, nh)


def health_check(rgb: np.ndarray) -> str:
    """判断截图内容是否像正常的游戏画面，返回警告文本（空串表示正常）。"""
    if rgb is None or rgb.size == 0:
        return "区域截图为空"
    v = rgb.max(axis=2)
    total = float(v.size)
    black = float((v < 12).sum()) / total
    white = float((v > 248).sum()) / total
    if black > 0.6:
        return "区域大部分是纯黑：游戏窗口可能被遮挡、最小化，或标定位置不在画面上"
    if white > 0.8:
        return "区域大部分是纯白：标定位置可能落在窗口外的空白处"
    if total and float(v.mean()) < 12:
        return "区域几乎全黑"
    if float(v.std()) < 3:
        return "区域颜色单一：可能截到了窗口外的空白处"
    return ""


def detect_slot_count(rgb: np.ndarray, max_slots: int = 8) -> int:
    """估算框内有几个勾玉。

    用列亮度曲线的自相关找水平周期，再用「宽度 / 周期」推算个数。
    比直接数峰稳：勾玉亮度不均、背景有杂物时数峰很容易多算或少算。
    """
    if rgb is None or rgb.size == 0:
        return 4
    V = rgb.max(axis=2).astype(np.float32)
    h, w = V.shape[:2]
    if w < 40:
        return 4
    col = np.percentile(V, 88, axis=0)
    k = max(1, w // 120)
    if k > 1:
        col = np.convolve(col, np.ones(k) / k, mode="same")
    c = col - col.mean()
    if float(c.std()) < 3.0:
        return 4
    ac = np.correlate(c, c, "full")[w - 1:]
    ac = ac / (ac[0] + 1e-6)
    best = None
    for lag in range(max(6, w // max_slots), max(7, w // 2)):
        if ac[lag] > ac[lag - 1] and ac[lag] >= ac[lag + 1] and ac[lag] > 0.25:
            if best is None or ac[lag] > ac[best]:
                best = lag
    if not best:
        return 4
    n = int(round(w / best))
    return n if 2 <= n <= max_slots else 4


def adaptive_cut(values: list[float], fallback: float) -> float:
    """在 N 个槽位的亮度里找「亮 / 暗」的自然分界。

    - 各槽亮度接近（全亮或全暗）：退回固定阈值
    - 有明显两组：取两组之间的中点
    这样不用迁就某个固定数字，换忍者、换特效、换分辨率都能自洽。
    """
    if not values:
        return float(fallback)
    lo, hi = min(values), max(values)
    # 差距太小 → 全亮或全暗，用绝对阈值判断整体
    if hi - lo < 28:
        return float(fallback)
    uniq = sorted(set(values))
    best_gap, best_cut = 0.0, float(fallback)
    for a, b in zip(uniq, uniq[1:]):
        gap = b - a
        if gap > best_gap:
            best_gap, best_cut = gap, (a + b) / 2.0
    # 间隔不够明显时不折腾
    if best_gap < 20:
        return float(fallback)
    return best_cut
