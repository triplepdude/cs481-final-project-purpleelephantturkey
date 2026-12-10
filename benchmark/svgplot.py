"""svgplot.py -- tiny dependency-free SVG small-multiples line chart.

Used by analyze.py.  Each panel plots, for every series, the individual trial
values (small dots, so variability is visible) and a line through the per-x
medians (larger markers with a surface ring).  Colors follow a validated
categorical palette (slots 1-3; checked with the dataviz validator: all-pairs
CVD dE >= 12.6); text never uses series colors; gridlines are solid hairlines;
a legend is always drawn for >= 2 series.  Every median marker carries a
<title> (native tooltip when the SVG is opened directly).  A
prefers-color-scheme block supplies selected dark-mode colors.
"""
import math

LIGHT = {"surface": "#ffffff", "ink": "#191919", "ink2": "#666666", "grid": "#e7e7e7",
         "axis": "#c2c2c2", "s1": "#257de0", "s2": "#f47230", "s3": "#00b894"}
DARK = {"surface": "#191919", "ink": "#efefef", "ink2": "#9c9c9c", "grid": "#303030",
        "axis": "#474747", "s1": "#338ced", "s2": "#e76624", "s3": "#00a888"}
FONT = 'system-ui, -apple-system, "Segoe UI", Helvetica, Arial, sans-serif'


def _esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def nice_ticks(lo, hi, target=5, cover=False):
    """Round tick values from lo to hi.  cover=True adds ticks until one is at
    or above hi, so an axis built from them contains every data value."""
    if hi <= lo:
        hi = lo + 1
    raw = (hi - lo) / target
    mag = 10 ** math.floor(math.log10(raw))
    step = min((m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= raw), default=10 * mag)
    start = math.floor(lo / step) * step
    ticks, t = [], start
    while t <= hi + step * 1e-9 or (cover and ticks[-1] < hi - step * 1e-9):
        ticks.append(round(t, 10))
        t += step
    return ticks


def log_ticks(lo, hi):
    ticks = []
    for e in range(int(math.floor(math.log10(lo))), int(math.ceil(math.log10(hi))) + 1):
        for m in (1, 2, 5):
            v = m * 10 ** e
            if lo <= v <= hi:
                ticks.append(v)
    return ticks


def fmt_tick(v, compact=False):
    """One style per axis: pass compact=True when the axis reaches 10,000."""
    if v == 0:
        return "0"
    if compact and abs(v) >= 1000:
        return "%gK" % (v / 1000.0)
    if abs(v) >= 1000:
        return "{:,.0f}".format(v)
    return "%g" % v


def median(vals):
    s = sorted(vals)
    n = len(s)
    return s[n // 2] if n % 2 else 0.5 * (s[n // 2 - 1] + s[n // 2])


def small_multiples(path, panels, series_style, xlabel, ylabel, title, subtitle,
                    caption="", ylog=False, shared_y=True, panel_w=300, panel_h=230,
                    x_tick_values=None, x_tick_labels=None, y_min=None, break_gap=None):
    """panels: [{"title": str, "series": {name: [(x, [trial values]), ...]}}]
    series_style: ordered [(name, slot)] where slot in {"s1","s2","s3"}."""
    ml, mr, mt, mb, gap = 58, 64, 108, 52, 66
    width = ml + len(panels) * panel_w + (len(panels) - 1) * gap + mr
    height = mt + panel_h + mb + (18 if caption else 0)
    allx = [x for p in panels for pts in p["series"].values() for x, _ in pts]
    xmin, xmax = min(allx), max(allx)
    if x_tick_values:
        xmin, xmax = min(xmin, min(x_tick_values)), max(xmax, max(x_tick_values))

    def yrange(ps):
        vals = [v for p in ps for pts in p["series"].values() for _, vs in pts for v in vs]
        lo, hi = min(vals), max(vals)
        if ylog:
            return 10 ** math.floor(math.log10(lo)), 10 ** math.ceil(math.log10(hi))
        lo = 0 if y_min is None else y_min
        ticks = nice_ticks(lo, hi, cover=True)
        return ticks[0], ticks[-1]

    shared = yrange(panels) if shared_y else None
    out = []
    w = out.append
    w('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" '
      'role="img" aria-labelledby="t d">' % (width, height, width, height))
    css_vars = lambda pal: ";".join("--%s:%s" % (k, v) for k, v in pal.items())
    w("<style>svg{%s} @media (prefers-color-scheme: dark){svg{%s}} "
      "text{font-family:%s} .ink{fill:var(--ink)} .ink2{fill:var(--ink2)}</style>"
      % (css_vars(LIGHT), css_vars(DARK), FONT))
    w('<title id="t">%s</title><desc id="d">%s</desc>' % (_esc(title), _esc(subtitle)))
    w('<rect width="100%" height="100%" fill="var(--surface)"/>')
    w('<text x="%d" y="24" class="ink" font-size="15" font-weight="600">%s</text>' % (ml - 40, _esc(title)))
    w('<text x="%d" y="42" class="ink2" font-size="12">%s</text>' % (ml - 40, _esc(subtitle)))
    # legend (always for >= 2 series): swatch line + marker, text in ink
    lx = ml - 40
    for name, slot in series_style:
        w('<line x1="%d" y1="64" x2="%d" y2="64" stroke="var(--%s)" stroke-width="2" stroke-linecap="round"/>'
          % (lx, lx + 18, slot))
        w('<circle cx="%d" cy="64" r="4" fill="var(--%s)" stroke="var(--surface)" stroke-width="2"/>' % (lx + 9, slot))
        w('<text x="%d" y="68" class="ink" font-size="12">%s</text>' % (lx + 24, _esc(name)))
        lx += 24 + 7.2 * len(name) + 22
    for pi, panel in enumerate(panels):
        x0 = ml + pi * (panel_w + gap)
        y0 = mt
        ylo, yhi = shared if shared_y else yrange([panel])

        def sx(x):
            return x0 + (x - xmin) / float(xmax - xmin or 1) * panel_w

        def sy(y):
            if ylog:
                return y0 + panel_h - (math.log10(y) - math.log10(ylo)) / (math.log10(yhi) - math.log10(ylo)) * panel_h
            return y0 + panel_h - (y - ylo) / float(yhi - ylo or 1) * panel_h
        w('<text x="%d" y="%d" class="ink" font-size="13" font-weight="600">%s</text>' % (x0, y0 - 14, _esc(panel["title"])))
        yt = log_ticks(ylo, yhi) if ylog else nice_ticks(ylo, yhi)
        for t in yt:
            if t < ylo - 1e-12 or t > yhi + 1e-9:
                continue
            yy = sy(t)
            w('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="var(--grid)" stroke-width="1"/>' % (x0, yy, x0 + panel_w, yy))
            if pi == 0 or not shared_y:
                w('<text x="%d" y="%.1f" class="ink2" font-size="11" text-anchor="end" '
                  'style="font-variant-numeric:tabular-nums">%s</text>'
                  % (x0 - 6, yy + 4, fmt_tick(t, compact=max(abs(v) for v in yt) >= 10000)))
        w('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="var(--axis)" stroke-width="1"/>'
          % (x0, y0 + panel_h, x0 + panel_w, y0 + panel_h))
        xt = x_tick_values or nice_ticks(xmin, xmax, 4)
        for i, t in enumerate(xt):
            if t < xmin or t > xmax:
                continue
            label = x_tick_labels[i] if x_tick_labels else fmt_tick(t, compact=max(abs(v) for v in xt) >= 10000)
            w('<line x1="%.1f" y1="%d" x2="%.1f" y2="%d" stroke="var(--axis)" stroke-width="1"/>'
              % (sx(t), y0 + panel_h, sx(t), y0 + panel_h + 4))
            w('<text x="%.1f" y="%d" class="ink2" font-size="11" text-anchor="middle" '
              'style="font-variant-numeric:tabular-nums">%s</text>' % (sx(t), y0 + panel_h + 17, _esc(label)))
        ends = []
        for name, slot in series_style:
            pts = sorted(panel["series"].get(name, []))
            if not pts:
                continue
            for x, vs in pts:   # every raw trial value
                for v in vs:
                    w('<circle cx="%.1f" cy="%.1f" r="2.5" fill="var(--%s)" fill-opacity="0.45"/>' % (sx(x), sy(v), slot))
            meds = [(x, median(vs), vs) for x, vs in pts]
            # one polyline per run of points; never draw across a gap with no data
            runs = [[meds[0]]]
            for prev, cur in zip(meds, meds[1:]):
                if break_gap is not None and cur[0] - prev[0] > break_gap:
                    runs.append([])
                runs[-1].append(cur)
            for run in runs:
                w('<polyline fill="none" stroke="var(--%s)" stroke-width="2" stroke-linejoin="round" '
                  'stroke-linecap="round" points="%s"/>'
                  % (slot, " ".join("%.1f,%.1f" % (sx(x), sy(m)) for x, m, _ in run)))
            for x, m, vs in meds:
                w('<circle cx="%.1f" cy="%.1f" r="4" fill="var(--%s)" stroke="var(--surface)" stroke-width="2">'
                  '<title>%s, x=%s: median %.3g us (min %.3g, max %.3g; %d trials)</title></circle>'
                  % (sx(x), sy(m), slot, _esc(name), fmt_tick(x), m, min(vs), max(vs), len(vs)))
            ends.append([sy(meds[-1][1]), name, sx(meds[-1][0])])
        # direct end labels; skip any that would collide (the legend still names them)
        ends.sort()
        last = -1e9
        for yy, name, xx in ends:
            if yy - last >= 13:
                w('<text x="%.1f" y="%.1f" class="ink" font-size="11">%s</text>' % (xx + 7, yy + 4, _esc(name)))
                last = yy
    w('<text x="%d" y="%d" class="ink2" font-size="12" text-anchor="middle">%s</text>'
      % (ml + (width - ml - mr) / 2, mt + panel_h + 38, _esc(xlabel)))
    w('<text transform="translate(%d,%d) rotate(-90)" class="ink2" font-size="12" text-anchor="middle">%s</text>'
      % (14, mt + panel_h / 2, _esc(ylabel)))
    if caption:
        w('<text x="%d" y="%d" class="ink2" font-size="11">%s</text>' % (ml - 40, height - 8, _esc(caption)))
    w("</svg>")
    with open(path, "w") as fh:
        fh.write("\n".join(out) + "\n")
