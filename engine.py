"""CSV profiling, chart recommendations, and server-side SVG charts.

Everything here is deterministic and uses only the standard library.
No pandas, no model calls: types are inferred from the values, chart
recommendations follow fixed rules, and charts are drawn as SVG strings.
"""

import csv
import html
import io
import math
import re
import statistics
from collections import Counter
from datetime import datetime

MAX_BYTES = 1024 * 1024  # 1 MB of CSV text
MAX_ROWS = 5000
MAX_COLS = 40
CHART_TYPES = ("bar", "line", "scatter", "histogram")
AGGREGATIONS = ("sum", "mean", "count")

DATE_FORMATS = ("%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y", "%d/%m/%Y",
                "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%b %d, %Y",
                "%B %d, %Y", "%Y-%m", "%m-%d-%Y")
_NUM_RE = re.compile(r"^-?\$?[\d,]*\.?\d+%?$")


def _is_number(value):
    v = value.strip().replace(",", "").replace("$", "").rstrip("%")
    if not v:
        return False
    try:
        float(v)
        return True
    except ValueError:
        return False


def _to_number(value):
    v = value.strip().replace(",", "").replace("$", "").rstrip("%")
    return float(v)


def _parse_date(value):
    v = value.strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(v, fmt)
        except ValueError:
            continue
    return None


def _is_date(value):
    return _parse_date(value) is not None


def parse_csv(text):
    """Parse CSV text into (headers, rows). Rows are dicts of strings.

    BOM-safe. Rejects oversized input, too many rows/columns, and
    ragged rows (a row whose field count differs from the header).
    Raises ValueError with a plain message on any problem.
    """
    if text is None:
        raise ValueError("No CSV data was provided.")
    if isinstance(text, bytes):
        if len(text) > MAX_BYTES:
            raise ValueError("File is over the 1 MB limit.")
        text = text.decode("utf-8-sig")
    else:
        text = text.lstrip("\ufeff")
        if len(text.encode("utf-8")) > MAX_BYTES:
            raise ValueError("CSV data is over the 1 MB limit.")
    if not text.strip():
        raise ValueError("The CSV is empty.")
    reader = csv.reader(io.StringIO(text))
    try:
        raw = [row for row in reader if any(cell.strip() for cell in row)]
    except csv.Error as exc:
        raise ValueError(f"Could not parse CSV: {exc}") from exc
    if not raw:
        raise ValueError("The CSV is empty.")
    headers = [h.strip() for h in raw[0]]
    if not headers or any(not h for h in headers):
        raise ValueError("The header row has an empty column name.")
    if len(headers) != len(set(headers)):
        raise ValueError("The header row has duplicate column names.")
    if len(headers) > MAX_COLS:
        raise ValueError(f"Too many columns (limit is {MAX_COLS}).")
    data = raw[1:]
    if not data:
        raise ValueError("The CSV has a header but no data rows.")
    if len(data) > MAX_ROWS:
        raise ValueError(f"Too many rows (limit is {MAX_ROWS}).")
    for i, row in enumerate(data, start=2):
        if len(row) != len(headers):
            raise ValueError(
                f"Row {i} has {len(row)} fields but the header has "
                f"{len(headers)}. Ragged rows are not supported.")
    rows = [{h: (row[j].strip() if j < len(row) else "")
             for j, h in enumerate(headers)} for row in data]
    return headers, rows


def infer_type(values):
    """Infer a column type from its non-empty string values."""
    vals = [v for v in values if v != ""]
    if not vals:
        return "text"
    n = len(vals)
    if sum(1 for v in vals if _is_number(v)) / n >= 0.8:
        return "numeric"
    if sum(1 for v in vals if _is_date(v)) / n >= 0.8:
        return "date"
    distinct = len(set(vals))
    if distinct <= 20 or distinct / n <= 0.5:
        return "category"
    return "text"


def profile_column(name, values):
    total = len(values)
    non_null = [v for v in values if v != ""]
    null_count = total - len(non_null)
    col = {
        "name": name,
        "type": infer_type(values),
        "count": len(non_null),
        "null_count": null_count,
        "null_pct": round(100.0 * null_count / total, 1) if total else 0.0,
        "distinct": len(set(non_null)),
    }
    if col["type"] == "numeric" and non_null:
        nums = sorted(_to_number(v) for v in non_null if _is_number(v))
        col["min"] = nums[0]
        col["max"] = nums[-1]
        col["mean"] = round(statistics.fmean(nums), 4)
        col["median"] = round(statistics.median(nums), 4)
    elif col["type"] == "date" and non_null:
        dates = sorted(d for v in non_null if (d := _parse_date(v)))
        if dates:
            col["min"] = dates[0].strftime("%Y-%m-%d")
            col["max"] = dates[-1].strftime("%Y-%m-%d")
    if col["type"] in ("category", "text"):
        col["top_values"] = [
            {"value": v, "count": c}
            for v, c in Counter(non_null).most_common(5)]
    return col


def profile_dataset(headers, rows):
    columns = []
    for h in headers:
        columns.append(profile_column(h, [r.get(h, "") for r in rows]))
    return {"row_count": len(rows), "column_count": len(headers),
            "columns": columns}


def profile_csv(text):
    headers, rows = parse_csv(text)
    return headers, rows, profile_dataset(headers, rows)


def _col(profile, name):
    for c in profile["columns"]:
        if c["name"] == name:
            return c
    return None


def recommend_charts(profile):
    """Fixed rules, each with a plain-English reason."""
    cols = profile["columns"]
    dates = [c for c in cols if c["type"] == "date"]
    nums = [c for c in cols if c["type"] == "numeric"]
    cats = [c for c in cols if c["type"] == "category"]
    recs = []
    if dates and nums:
        recs.append({
            "chart_type": "line", "x": dates[0]["name"], "y": nums[0]["name"],
            "agg": "sum",
            "title": f"{nums[0]['name']} over time",
            "reason": f"'{dates[0]['name']}' is a date and '{nums[0]['name']}' "
                      "is numeric, so a line shows how it changes over time."})
    if cats and nums:
        recs.append({
            "chart_type": "bar", "x": cats[0]["name"], "y": nums[0]["name"],
            "agg": "sum",
            "title": f"{nums[0]['name']} by {cats[0]['name']}",
            "reason": f"'{cats[0]['name']}' groups the rows and "
                      f"'{nums[0]['name']}' is numeric, so a bar chart "
                      "compares totals per group (top 8)." })
    if len(nums) >= 2:
        recs.append({
            "chart_type": "scatter", "x": nums[0]["name"], "y": nums[1]["name"],
            "agg": "sum",
            "title": f"{nums[1]['name']} vs {nums[0]['name']}",
            "reason": f"'{nums[0]['name']}' and '{nums[1]['name']}' are both "
                      "numeric, so a scatter shows whether they move together."})
    if nums:
        recs.append({
            "chart_type": "histogram", "x": nums[0]["name"], "y": "",
            "agg": "count",
            "title": f"Distribution of {nums[0]['name']}",
            "reason": f"'{nums[0]['name']}' is numeric, so a histogram shows "
                      "how its values are spread across 10 bins."})
    if cats and not nums:
        recs.append({
            "chart_type": "bar", "x": cats[0]["name"], "y": "",
            "agg": "count",
            "title": f"Rows by {cats[0]['name']}",
            "reason": f"'{cats[0]['name']}' is a category, so a bar chart of "
                      "row counts compares group sizes."})
    return recs


def _aggregate(values, agg):
    if agg == "count":
        return float(len(values))
    nums = [v for v in values if v is not None]
    if not nums:
        return 0.0
    if agg == "mean":
        return sum(nums) / len(nums)
    return sum(nums)


def build_chart_data(rows, spec):
    """Turn rows + a chart spec into plottable data.

    spec: {chart_type, x, y, agg, title}. Returns a dict with labels /
    points / bins depending on the type.
    """
    ctype = spec.get("chart_type", "bar")
    x, y = spec.get("x", ""), spec.get("y", "")
    agg = spec.get("agg", "sum")
    if agg not in AGGREGATIONS:
        agg = "sum"
    title = spec.get("title") or f"{y} by {x}".strip()
    base = {"chart_type": ctype, "title": title, "x": x, "y": y, "agg": agg,
            "x_label": x, "y_label": y or "Count"}

    if ctype == "histogram":
        nums = [_to_number(r[x]) for r in rows if r.get(x, "") != "" and _is_number(r[x])]
        if not nums:
            return {**base, "bins": [], "labels": [], "values": []}
        lo, hi = min(nums), max(nums)
        if hi == lo:
            hi = lo + 1
        width = (hi - lo) / 10
        counts = [0] * 10
        for v in nums:
            idx = min(int((v - lo) / width), 9)
            counts[idx] += 1
        bins = [{"lo": round(lo + i * width, 2), "hi": round(lo + (i + 1) * width, 2),
                 "count": counts[i]} for i in range(10)]
        return {**base, "bins": bins,
                "labels": [f"{b['lo']:g}-{b['hi']:g}" for b in bins],
                "values": counts}

    if ctype == "scatter":
        points = []
        for r in rows:
            xv, yv = r.get(x, ""), r.get(y, "")
            if xv != "" and yv != "" and _is_number(xv) and _is_number(yv):
                points.append({"x": _to_number(xv), "y": _to_number(yv)})
        return {**base, "points": points}

    # bar / line: group by x, aggregate y (or count rows).
    groups = {}
    order = []
    for r in rows:
        key = r.get(x, "")
        if key == "":
            continue
        if key not in groups:
            groups[key] = []
            order.append(key)
        if agg == "count" or not y:
            groups[key].append(1.0)
        else:
            v = r.get(y, "")
            groups[key].append(_to_number(v) if v != "" and _is_number(v) else None)
    pairs = [(k, _aggregate(groups[k], agg)) for k in order]
    if ctype == "line":
        def sort_key(pair):
            d = _parse_date(pair[0])
            return (0, d) if d else (1, pair[0])
        pairs.sort(key=sort_key)
    else:
        pairs.sort(key=lambda p: p[1], reverse=True)
        pairs = pairs[:8]
    return {**base, "labels": [p[0] for p in pairs],
            "values": [round(p[1], 4) for p in pairs]}


# -- SVG rendering -------------------------------------------------------

_COLORS = "#2563eb"


def _fmt(v):
    if isinstance(v, float) and v == int(v):
        return str(int(v))
    return f"{v:g}" if isinstance(v, (int, float)) else str(v)


def render_svg(chart, width=640, height=360):
    """Render chart data (from build_chart_data) as an SVG string.

    All text is escaped, so column names and values cannot inject markup.
    """
    ctype = chart.get("chart_type", "bar")
    title = html.escape(str(chart.get("title", "")))
    x_label = html.escape(str(chart.get("x_label", "")))
    y_label = html.escape(str(chart.get("y_label", "")))
    pad_l, pad_r, pad_t, pad_b = 56, 16, 36, 48
    plot_w, plot_h = width - pad_l - pad_r, height - pad_t - pad_b
    parts = [
        f'<svg viewBox="0 0 {width} {height}" role="img" '
        f'aria-label="{title}" class="chart-svg" '
        f'xmlns="http://www.w3.org/2000/svg">',
        f'<text x="{width / 2}" y="22" text-anchor="middle" '
        f'class="chart-title">{title}</text>',
        f'<line x1="{pad_l}" y1="{pad_t + plot_h}" x2="{pad_l + plot_w}" '
        f'y2="{pad_t + plot_h}" class="axis"/>',
        f'<line x1="{pad_l}" y1="{pad_t}" x2="{pad_l}" '
        f'y2="{pad_t + plot_h}" class="axis"/>',
        f'<text x="{pad_l + plot_w / 2}" y="{height - 6}" text-anchor="middle" '
        f'class="axis-label">{x_label}</text>',
        f'<text x="14" y="{pad_t + plot_h / 2}" text-anchor="middle" '
        f'transform="rotate(-90 14 {pad_t + plot_h / 2})" '
        f'class="axis-label">{y_label}</text>',
    ]
    if ctype in ("bar", "histogram"):
        labels = chart.get("labels", [])
        values = chart.get("values", [])
        peak = max(values) if values else 0
        peak = peak or 1
        if labels:
            slot = plot_w / len(labels)
            bar_w = max(slot * 0.62, 2)
            for i, (lab, val) in enumerate(zip(labels, values)):
                h = (val / peak) * plot_h
                bx = pad_l + i * slot + (slot - bar_w) / 2
                by = pad_t + plot_h - h
                parts.append(f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bar_w:.1f}" '
                             f'height="{h:.1f}" fill="{_COLORS}"/>')
                parts.append(f'<text x="{bx + bar_w / 2:.1f}" y="{max(by - 5, 12):.1f}" '
                             f'text-anchor="middle" class="tick">{_fmt(val)}</text>')
                short = str(lab)[:14]
                parts.append(f'<text x="{bx + bar_w / 2:.1f}" y="{pad_t + plot_h + 16}" '
                             f'text-anchor="middle" class="tick">{html.escape(short)}</text>')
    elif ctype == "line":
        labels = chart.get("labels", [])
        values = chart.get("values", [])
        if values:
            peak = max(values) or 1
            low = min(0, min(values))
            span = (peak - low) or 1
            pts = []
            for i, val in enumerate(values):
                px = pad_l + (plot_w * i / max(len(values) - 1, 1))
                py = pad_t + plot_h - ((val - low) / span) * plot_h
                pts.append((px, py))
            poly = " ".join(f"{px:.1f},{py:.1f}" for px, py in pts)
            parts.append(f'<polyline points="{poly}" fill="none" stroke="{_COLORS}" stroke-width="2"/>')
            for (px, py), val in zip(pts, values):
                parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="3" fill="{_COLORS}"/>')
                parts.append(f'<text x="{px:.1f}" y="{max(py - 7, 12):.1f}" '
                             f'text-anchor="middle" class="tick">{_fmt(val)}</text>')
            step = max(1, math.ceil(len(labels) / 6))
            for i in range(0, len(labels), step):
                px = pad_l + (plot_w * i / max(len(labels) - 1, 1))
                parts.append(f'<text x="{px:.1f}" y="{pad_t + plot_h + 16}" '
                             f'text-anchor="middle" class="tick">'
                             f'{html.escape(str(labels[i])[:12])}</text>')
    elif ctype == "scatter":
        points = chart.get("points", [])
        if points:
            xs = [p["x"] for p in points]
            ys = [p["y"] for p in points]
            x_lo, x_hi = min(xs), max(xs)
            y_lo, y_hi = min(ys), max(ys)
            if x_hi == x_lo:
                x_hi = x_lo + 1
            if y_hi == y_lo:
                y_hi = y_lo + 1
            for p in points:
                px = pad_l + (p["x"] - x_lo) / (x_hi - x_lo) * plot_w
                py = pad_t + plot_h - (p["y"] - y_lo) / (y_hi - y_lo) * plot_h
                parts.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="3.5" '
                             f'fill="{_COLORS}" fill-opacity="0.75"/>')
            parts.append(f'<text x="{pad_l}" y="{pad_t + plot_h + 16}" class="tick">{_fmt(x_lo)}</text>')
            parts.append(f'<text x="{pad_l + plot_w}" y="{pad_t + plot_h + 16}" '
                         f'text-anchor="end" class="tick">{_fmt(x_hi)}</text>')
    if not (chart.get("labels") or chart.get("points") or chart.get("bins")):
        parts.append(f'<text x="{width / 2}" y="{height / 2}" text-anchor="middle" '
                     'class="tick">No data to chart</text>')
    parts.append("</svg>")
    return "".join(parts)
