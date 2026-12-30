"""Small read-only envelope previews for FL automation channels (event 234)."""
from __future__ import annotations

import math
import struct

# The second block in an automation event describes a separate envelope.
# Never interpret that block, channel groups or pattern controls as main-curve points.
_RECORDS = (struct.Struct("<ffH2x"), struct.Struct("<fffH2x"),
            struct.Struct("<ddfH2x"), struct.Struct("<ddfH2x"))
Point = tuple[float, float, bool]  # normalized time, value, original control point


def _shape(t: float, tension: float, mode: int) -> float:
    """Approximate FL's segment shapes at thumbnail resolution. Never used for export."""
    if mode == 9:
        return .5 - .5 * math.cos(t * math.pi)
    if mode == 10:
        return t * t * (3 - 2 * t)
    if mode in (3, 4, 5, 6):
        cycles = 2 + round(abs(tension) * 10)
        phase = t * cycles
        if mode == 5:
            return float(phase % 1 >= .5)
        if mode == 6:
            return .5 - .5 * math.cos(math.tau * phase)
        if mode == 4:
            return (int(phase) + .5 - .5 * math.cos((phase % 1) * math.pi)) / cycles
        return int(phase) / cycles
    if mode in (1, 8, 12):
        half = min(t, 1 - t) * 2
        u = half ** (2 ** (3 * tension)) * .5
        return u if t < .5 else 1 - u
    power = 1 + 6 * abs(tension)
    return t ** power if tension < 0 else 1 - (1 - t) ** power


def preview(raw: bytes) -> tuple[int, tuple[Point, ...]]:
    """Bound WebView data even for recorded automation with thousands of points."""
    if len(raw) < 21:
        return 0, ()
    kind, version, count = struct.unpack_from("<III", raw, 9)
    if kind != 4 or version >= len(_RECORDS) or not count:
        return 0, ()
    record = _RECORDS[version]
    if count > (len(raw) - 21) // record.size:
        return 0, ()
    points = []
    position = 0.0
    # For dense curves retain each bucket's extrema in chronological order, plus the endpoints.
    stride = (count + 191) // 192 if count > 512 else 1
    low = high = None
    for i in range(count):
        item = record.unpack_from(raw, 21 + record.size * i)
        dt, value, tension, mode = item if version else (item[0], item[1], 0., item[2])
        position += dt
        if dt < 0 or not all(math.isfinite(v) for v in (position, value, tension)):
            return 0, ()
        at = (i, position, max(0., min(1., value)), max(-1., min(1., tension)), mode)
        if stride == 1:
            points.append(at)
            continue
        if i == 0:
            points.append(at)
            continue
        if low is None or at[2] < low[2]:
            low = at
        if high is None or at[2] > high[2]:
            high = at
        if i % stride == 0 or i == count - 1:
            points.extend(sorted({low, high}))
            low = high = None
    if points[-1][0] != count - 1:
        points.append(at)

    line: list[Point] = []

    def add(x, y, control=False):
        line.append((round(x, 6), round(y, 6), control))

    t0, y0 = 0., points[0][2]
    if points[0][1] > 0:
        add(0., y0)
    for i, (_, beat, y1, tension, mode) in enumerate(points):
        t1 = beat / position if position else 0.
        if i and t1 > t0 and y0 != y1 and stride == 1:
            # The point describes the segment leading into it. Preserve vertical steps.
            if mode == 2:
                add(t1, y0)
            elif tension or mode in (3, 4, 5, 6, 9, 10):
                steps = min(120, round((t1 - t0) * 280))
                for n in range(1, steps):
                    u = n / steps
                    add(t0 + (t1 - t0) * u, y0 + (y1 - y0) * _shape(u, tension, mode))
        add(t1, y1, True)
        t0, y0 = t1, y1
    if not position:
        add(1., y0)
    return count, tuple(line)
