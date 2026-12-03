"""Turn a failover_probe.py CSV into an SVG timeline: one lane per backend, failures in red.

    python tools/failover_chart.py evidence/aws-failover.csv evidence/aws-failover.svg \
        --title "AWS: terminate one app instance" --event "04:51:10=instance terminated" \
        [--window 04:51:00 04:51:40]

Standard library only.
"""

import argparse
import csv
from datetime import datetime
from html import escape

W, LEFT, RIGHT, LANE = 1200, 300, 30, 34
COLORS = ["#2f8f5b", "#3d6fb6", "#b5762a", "#7a5ccf", "#1f9aa5", "#8a8f2a"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("csv")
    ap.add_argument("svg")
    ap.add_argument("--title", default="Failover drill")
    ap.add_argument("--event", action="append", default=[], help="HH:MM:SS=label (local time)")
    ap.add_argument("--window", nargs=2, metavar=("FROM", "TO"), help="zoom to HH:MM:SS HH:MM:SS")
    args = ap.parse_args()

    rows = []
    with open(args.csv) as f:
        for r in csv.DictReader(f):
            rows.append((float(r["epoch"]), int(r["status"]), r["served_by"], int(r["latency_ms"])))
    day = datetime.fromtimestamp(rows[0][0]).date()

    def at(hhmmss: str) -> float:
        return datetime.combine(day, datetime.strptime(hhmmss, "%H:%M:%S").time()).timestamp()

    if args.window:
        lo, hi = at(args.window[0]), at(args.window[1])
        rows = [r for r in rows if lo <= r[0] <= hi]
    t0, t1 = rows[0][0], rows[-1][0]
    events = [(at(e.split("=", 1)[0]), e.split("=", 1)[1]) for e in args.event]
    events = [(t, label) for t, label in events if t0 <= t <= t1]

    backends = []
    for _, status, who, _ in rows:
        if status == 200 and who not in backends:
            backends.append(who)
    lanes = backends + ["failed request"]
    top = 84 + 18 * len(events)
    plot_h = LANE * len(lanes)
    lat_top = top + plot_h + 30
    lat_h = 110
    height = lat_top + lat_h + 50

    def x(t: float) -> float:
        return LEFT + (t - t0) / max(1e-9, t1 - t0) * (W - LEFT - RIGHT)

    ok = [r for r in rows if r[1] == 200]
    gap, gap_a, gap_b = 0.0, None, None
    for a, b in zip(ok, ok[1:], strict=False):
        if b[0] - a[0] > gap:
            gap, gap_a, gap_b = b[0] - a[0], a[0], b[0]
    failed = len(rows) - len(ok)

    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {height}" width="{W}" height="{height}" '
        'font-family="Segoe UI, Arial, sans-serif" font-size="13">',
        f'<rect width="{W}" height="{height}" fill="#fff"/>',
        f'<text x="20" y="30" font-size="18" font-weight="600">{escape(args.title)}</text>',
        f'<text x="20" y="52" fill="#555">{len(rows)} requests, {failed} failed '
        f"({100 * failed / len(rows):.1f}%) · longest gap between successful answers: "
        f'<tspan font-weight="600" fill="#b22">{gap:.2f} s</tspan></text>',
    ]
    for i, name in enumerate(lanes):
        y = top + i * LANE + LANE / 2
        out.append(f'<line x1="{LEFT}" x2="{W - RIGHT}" y1="{y}" y2="{y}" stroke="#eee"/>')
        out.append(f'<text x="{LEFT - 10}" y="{y + 4}" text-anchor="end">{escape(name)}</text>')
    if gap_a:
        width = max(2, x(gap_b) - x(gap_a))
        out.append(f'<rect x="{x(gap_a)}" y="{top}" width="{width}" height="{plot_h}" fill="#b22" opacity="0.12"/>')
    for t, status, who, _ in rows:
        if status == 200:
            i = backends.index(who)
            y = top + i * LANE + LANE / 2
            out.append(f'<circle cx="{x(t):.1f}" cy="{y}" r="3" fill="{COLORS[i % len(COLORS)]}"/>')
        else:
            y = top + len(backends) * LANE + LANE / 2
            out.append(f'<text x="{x(t):.1f}" y="{y + 4}" text-anchor="middle" fill="#b22" font-weight="700">×</text>')

    # latency sparkline
    max_lat = max(r[3] for r in rows) or 1
    pts = " ".join(f"{x(t):.1f},{lat_top + lat_h - lat / max_lat * lat_h:.1f}" for t, _, _, lat in rows)
    box = f'x="{LEFT}" y="{lat_top}" width="{W - LEFT - RIGHT}" height="{lat_h}"'
    out.append(f'<text x="{LEFT - 10}" y="{lat_top + 12}" text-anchor="end">latency (max {max_lat} ms)</text>')
    out.append(f'<rect {box} fill="#fafafa" stroke="#ddd"/>')
    out.append(f'<polyline points="{pts}" fill="none" stroke="#555" stroke-width="1"/>')

    # time axis with about ten ticks
    axis_y = lat_top + lat_h + 20
    step = next((s for s in (1, 2, 5, 10, 15, 30, 60, 120, 300) if (t1 - t0) / s <= 12), 600)
    for t in range(int(t0) - int(t0) % step + step, int(t1) + 1, step):
        out.append(f'<line x1="{x(t)}" x2="{x(t)}" y1="{top}" y2="{lat_top + lat_h}" stroke="#f0f0f0"/>')
        label = f"{datetime.fromtimestamp(t):%H:%M:%S}"
        out.append(f'<text x="{x(t)}" y="{axis_y}" text-anchor="middle" fill="#777">{label}</text>')

    # one label row per event so labels of close events do not overlap
    for i, (t, label) in enumerate(events):
        y = 80 + 18 * i
        anchor, dx = ("end", -4) if x(t) > W * 0.7 else ("start", 4)
        out.append(
            f'<line x1="{x(t)}" x2="{x(t)}" y1="{y + 4}" y2="{lat_top + lat_h}" stroke="#b22" stroke-dasharray="4 3"/>'
        )
        text = f"{datetime.fromtimestamp(t):%H:%M:%S} {escape(label)}"
        out.append(f'<text x="{x(t) + dx}" y="{y}" text-anchor="{anchor}" fill="#b22" font-weight="600">{text}</text>')
    out.append("</svg>")
    with open(args.svg, "w", encoding="utf-8") as f:
        f.write("\n".join(out))
    print(f"wrote {args.svg}: gap {gap:.2f}s, {failed} failed of {len(rows)}")


if __name__ == "__main__":
    main()
