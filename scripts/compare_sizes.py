#!/usr/bin/env python3
"""Chart the compressed size of two runs by level as an SVG, on average and per input.

The lines are the average compressed size at every level, as a percentage of the input.
Inputs count equally, whatever their size. The table under them is the change per input
and level, with the average of each corpus and of the synthetic data types. Changes are
percentages of the first run's size, so -5% is a 5% smaller file. The strictly periodic
dist inputs are left out, a few bytes would outweigh every other input there.

Made for comparing two libraries at the same levels. compare_inputs.py puts size beside
time for an A/B pair.

Usage:
    uv run scripts/compare_sizes.py base.json head.json [-o out.svg]
        [--names a,b] [--levels 1-9] [--filter regex] [--title text]

Sizes are deterministic, a --benchmark_min_time=0.05s run is enough. The table is also
printed to stdout.
"""
import argparse
import os
import re
import statistics
import sys

from arriba_charts import (GRID, HEAT_STEPS, INK, SERIES, Svg, axes, better_hint, dodge_markers,
                           fmt_pct, footnote, heat_cell, legend, marker, nice_step, text_width)
from arriba_charts.parts import HEAT_BETTER, HEAT_WORSE
from compare_inputs import display, input_rows, order_inputs
from compare_levels import parse_levels
from graph_runs import REPO_URL, load

FLOOR = 1
ROW_H, PLOT_H = 23, 250
SYNTHETIC = "synthetic data"


def group_of(label):
    return SYNTHETIC if label.startswith("data/") else label.split("/")[0]


def short_name(label):
    return display(label) if label.startswith("data/") else label.split("/", 1)[-1]


def average(rows, labels, level):
    """Mean compressed size as a percentage of the input, every input weighted the same."""
    return statistics.mean(100 * rows[l][level]["size"] / rows[l][level]["raw"] for l in labels)


def table_rows(base, head, labels, levels):
    """[(name, group, is average, {level: (change, tip)})], None for a gap between groups."""
    def averages(name, group, members):
        cells = {}
        for level in levels:
            a, b = (average(rows, members, level) for rows in (base, head))
            change = (b / a - 1) * 100
            cells[level] = (change, f"{name} level {level}: {a:.2f}% to {b:.2f}% of the input, "
                                    f"{change:+.2f}%")
        return name, group, True, cells

    out = [averages(f"average of {len(labels)} inputs", "", labels)] if len(labels) > 1 else []
    for group in dict.fromkeys(group_of(l) for l in labels):
        members = [l for l in labels if group_of(l) == group]
        for label in members:
            cells = {}
            for level in levels:
                a, b = base[label][level]["size"], head[label][level]["size"]
                change = (b / a - 1) * 100
                cells[level] = (change, f"{short_name(label)} level {level}: {a:,.0f} to {b:,.0f} "
                                        f"bytes, {change:+.2f}%")
            out.append((short_name(label), group, False, cells))
        if 1 < len(members) < len(labels):
            out.append(averages("average", group, members))
    return out


def draw_lines(svg, names, base, head, labels, levels, x, y, w):
    points = [[average(rows, labels, level) for level in levels] for rows in (base, head)]
    lo, hi = min(map(min, points)), max(map(max, points))
    step = nice_step(max(hi - lo, 0.5), 4)
    lo, hi = (lo // step) * step, (hi // step + 1) * step
    xmap, ymap = axes(svg, x, y, w, PLOT_H, (0.5, len(levels) + 0.5), (lo, hi),
                      "compression level", f"{'average' if len(labels) > 1 else 'compressed'} size "
                      "(% of input)", lambda v: "",
                      lambda v: f"{v:g}%")
    for k, level in enumerate(levels, 1):
        svg.line(xmap(k), y, xmap(k), y + PLOT_H, GRID)
        svg.text(xmap(k), y + PLOT_H + 15, str(level), size=11, anchor="middle", tabular=True)
    # The reference run takes the neutral slot
    colors = (SERIES[-1], SERIES[0])
    placed = {i: {k: (xmap(k), ymap(v)) for k, v in enumerate(values, 1)}
              for i, values in enumerate(points)}
    for i, color in enumerate(colors):
        path = " ".join(f"{px:.1f},{py:.1f}" for px, py in placed[i].values())
        svg.add(f'<polyline points="{path}" fill="none" stroke="{color}" stroke-width="2.5" '
                'stroke-linejoin="round"/>')
    for i, dots in dodge_markers(placed, step=7, tol=9).items():
        for k, (px, py) in dots.items():
            marker(svg, "circle", px, py, colors[i],
                   f"{names[i]} level {levels[k - 1]}: {points[i][k - 1]:.2f}% of the input")
    better_hint(svg, x, y, w, PLOT_H, "right", label="smaller", reverse=True)
    return lo


def render(names, sources, base, head, labels, levels, rows, title, out_path):
    left = max(130.0, max(text_width(name, 11) for name, *_ in rows) + 40)
    cell_w = max(78.0, 560 / len(levels))
    grid_w = cell_w * len(levels)
    width = max(left + grid_w + 44, 760)
    svg = Svg(width)
    svg.text(16, 28, title, size=15, fill=INK, weight="bold")
    y = 100
    lo = draw_lines(svg, names, base, head, labels, levels, left, y, grid_w)
    subject = f"Compressed size of {short_name(labels[0])} at each level"
    if len(labels) > 1:
        subject = (f"Average compressed size at each level, over {len(labels)} inputs that "
                   "count equally")
    svg.text(16, 48, f"{subject}. Lower is better. The axis starts at {lo:g}%.", size=12)
    legend(svg, width - 24, 76, [(names[0], SERIES[-1]), (names[1], SERIES[0])])

    y += PLOT_H + 72
    svg.text(16, y, f"Size change from {names[0]}", size=12, fill=INK, weight="bold")
    # Sizes are exact, so the unconfirmed cells heat_key explains never occur
    legend(svg, width - 24, y, [("smaller", HEAT_BETTER), ("larger", HEAT_WORSE),
                                (f"under {FLOOR}%", GRID)])
    svg.text(width - 24, y + 16, size=10, anchor="end",
             s=f"stronger color: {HEAT_STEPS[1][0]:.0f}% and "
               f"{HEAT_STEPS[0][0]:.0f}% or more")
    y += 42
    for k, level in enumerate(levels):
        svg.text(left + (k + 0.5) * cell_w, y - 6, f"level {level}", size=10, anchor="middle")
    previous = ""
    for name, group, is_average, cells in rows:
        if group != previous:
            y += 24
            svg.text(16, y, group, size=11, fill=INK, weight="bold")
            y += 8
            previous = group
        svg.text(left - 10, y + ROW_H / 2 + 4, name, size=11, fill=INK, anchor="end",
                 weight="bold" if is_average else "normal")
        for k, level in enumerate(levels):
            change, tip = cells[level]
            heat_cell(svg, left + k * cell_w, y, cell_w, ROW_H, change, True, tip, floor=FLOOR)
        y += ROW_H
    height = footnote(svg, sources, "", [], y + 8, REPO_URL)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(svg.finish(height))


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("jsons", nargs=2, help="two benchmark JSON outputs, the reference run first")
    ap.add_argument("-o", "--output", default=None, help="output SVG path")
    ap.add_argument("--names", default=None, help="comma-separated run names")
    ap.add_argument("--levels", default=None,
                    help="levels to keep, such as 2-6 or 1,6,9, all found by default")
    ap.add_argument("--filter", default=None, help="regex applied to input names")
    ap.add_argument("--title", default=None, help="chart title")
    args = ap.parse_args()
    # Windows consoles default to cp1252
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    runs = [load(p) for p in args.jsons]
    names = [f"{name} {version}".strip() for name, version, _, _ in runs]
    if names[0] == names[1]:
        names = [os.path.splitext(os.path.basename(p))[0] for p in args.jsons]
    sources = list(names)
    if args.names:
        given = args.names.split(",")
        if len(given) != 2:
            ap.error(f"expected two names, got {args.names!r}")
        names = given
    base, head = (input_rows(r[2]) for r in runs)
    keep = re.compile(args.filter) if args.filter else None
    labels = [l for l in order_inputs(set(base) & set(head))
              if not l.startswith("data/dist:") and (not keep or keep.search(l))]
    if not labels:
        sys.exit("No codec_deflate inputs in common.")
    levels = sorted(set.intersection(*(set(rows[l]) for l in labels for rows in (base, head))))
    if args.levels is not None:
        try:
            wanted = parse_levels(args.levels)
        except ValueError:
            ap.error(f"cannot read levels from {args.levels!r}, expected a form like 2-6 or 1,6,9")
        levels = [level for level in levels if level in wanted]
    if not levels:
        sys.exit("No levels that every input has in both runs.")
    different = [l for l in labels if base[l][levels[0]]["raw"] != head[l][levels[0]]["raw"]]
    if different:
        sys.exit(f"{different[0]}: the runs compressed different data")

    rows = table_rows(base, head, labels, levels)
    pad = max(len(name) for name, *_ in rows) + 2
    print(f"{'':<{pad}}" + "".join(f"{'L' + str(level):>8}" for level in levels))
    for name, _, _, cells in rows:
        print(f"{name:<{pad}}" + "".join(f"{fmt_pct(cells[level][0]):>8}" for level in levels))

    title = args.title or f"Compressed size, {names[1]} against {names[0]}"
    out = args.output or re.sub(r"[^\w.-]+", "_", "_vs_".join(names)) + "_sizes.svg"
    render(names, sources, base, head, labels, levels, rows, title, out)
    print(f"\nWrote {out}")


if __name__ == "__main__":
    main()
