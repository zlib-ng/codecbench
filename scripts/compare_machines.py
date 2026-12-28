#!/usr/bin/env python3
"""Chart the time change between two builds on several machines as a heatmap SVG.

Every machine is a column. Each corpus gets a panel with a row per level and one for
inflate, and each checksum a panel with a row per buffer size. Synthetic data types
are left out.

Give one directory per machine, holding a JSON per round and build whose file name
ends in the build's name, such as r01-2.3.3.json and r01-2.4.0.json. A round can be
split over several files. Alternate the builds between rounds, so that a slow spell on
the machine reaches both.

A cell compares the fastest round of each file, summed over the corpus. The change is
confirmed when it is at least 1% and the fastest halves of the two builds' rounds do
not overlap. Noise separates them by chance in 1 of 6 cells at 5 rounds and 1 of 13 at
8, so rows with fewer than 8 rounds raise a warning. Windows rows use wall time, its CPU
clock moves in 15.6 ms steps.

Usage:
    uv run scripts/compare_machines.py dir [dir ...] --base name --head name
        [-o out.svg] [--names a,b,group:c,...] [--levels 1-9] [--filter regex]
        [--title text]

The changes are also printed to stdout, with ~ after an unconfirmed one.
"""
import argparse
import glob
import os
import re
import statistics
import sys

from arriba_charts import GRID, INK, Svg, footnote, heat_cell, heat_header, heat_key
from compare_inputs import fmt_size
from compare_levels import parse_levels
from compare_runs import to_seconds
from graph_runs import CHECKSUM_ORDER, REPO_URL, collect, load

# Changes under this many percent are never confirmed
FLOOR = 1
# Fewer rounds than this let noise pass as a change too often
MIN_ROUNDS = 8
# A machine whose typical cell varies by more than this over its fastest rounds is marked
NOISY_CV = 0.03

CHECKSUM_NAMES = {"crc32": "CRC-32", "adler32": "Adler-32"}
CELL_W, ROW_H, NAME_W, SIZE_W = 88, 26, 104, 100


def read_rounds(directory, build, corpus_filter):
    """{(panel, row): {file: [(seconds, compressed size) per round]}}, codecs, versions, dates."""
    cells, codecs, versions, dates = {}, set(), set(), set()
    for path in sorted(glob.glob(os.path.join(glob.escape(directory), f"*-{build}.json"))):
        codec, version, benchmarks, context = load(path)
        failed = [n for n, b in benchmarks.items() if b.get("error_occurred")]
        if failed:
            sys.exit(f"{path}: {failed[0]} failed")
        codecs.add(codec)
        versions.add(version)
        dates.add(context.get("date", "").split("T")[0])
        clock = "real_time" if context.get("executable", "").endswith(".exe") else "cpu_time"
        deflate, inflate, _, _, _, checksum, _, _ = collect(benchmarks, corpus_filter)
        rows = [((label.split("/")[0], level), label, b)
                for (level, strategy), files in deflate.items() if not strategy
                for label, b in files.items()]
        rows += [((label.split("/")[0], "inflate"), label, b) for label, b in inflate.items()]
        rows += [((kind, size), "", b) for (kind, size), b in checksum.items()]
        for key, label, b in rows:
            cells.setdefault(key, {}).setdefault(label, []).append(
                (to_seconds(b, clock), b.get("compressed", 0)))
    if not cells:
        sys.exit(f"{directory}: no corpus or checksum rows in *-{build}.json")
    return cells, codecs, versions, dates


def fastest_half(times):
    return sorted(times)[:(len(times) + 1) // 2]


def compare(base, head):
    """Change of one cell, from the {file: rounds} of each build."""
    old, new = (sum(min(t for t, _ in rounds) for rounds in files.values())
                for files in (base, head))
    # Whole rounds, the change has to hold for the corpus rather than file by file
    a, b = ([sum(t for t, _ in r) for r in zip(*files.values())] for files in (base, head))
    p, q = fastest_half(a), fastest_half(b)
    change = (new / old - 1) * 100
    apart = max(q) < min(p) or max(p) < min(q)
    rounds = min(len(a), len(b))
    cv = max(statistics.stdev(h) / statistics.mean(h) if len(h) > 1 else 0.0 for h in (p, q))
    return {"change": change, "real": rounds > 2 and apart and abs(change) >= FLOOR,
            "apart": apart, "old": old, "new": new, "rounds": rounds, "cv": cv}


def fmt_time(seconds):
    for unit, scale in (("s", 1), ("ms", 1e3), ("µs", 1e6)):
        if seconds * scale >= 1:
            return f"{seconds * scale:.2f} {unit}"
    return f"{seconds * 1e9:.1f} ns"


def order_panels(machines, levels):
    """[(title, [(row name, key)])], the corpora by name and then the checksums."""
    keys = {key for base, head in machines for key in set(base) & set(head)}
    panels = []
    for corpus in sorted({panel for panel, _ in keys} - set(CHECKSUM_ORDER)):
        found = sorted(r for p, r in keys if p == corpus and r != "inflate"
                       and (levels is None or r in levels))
        rows = [(f"level {level}", (corpus, level)) for level in found]
        if (corpus, "inflate") in keys:
            rows.append(("inflate", (corpus, "inflate")))
        files = {label for m in machines for build in m for _, key in rows
                 for label in build.get(key, {})}
        over = f" over the {len(files)} files" if len(files) > 1 else ""
        if rows:
            panels.append((f"{corpus}, time{over}", rows))
    for kind in CHECKSUM_ORDER:
        rows = [(fmt_size(size), (kind, size)) for size in sorted(r for p, r in keys if p == kind)]
        if rows:
            panels.append((f"{CHECKSUM_NAMES[kind]}, time by buffer size", rows))
    return panels


def check_files(names, machines, panels):
    """Stop when a row covers different files somewhere, its times would not compare."""
    for _, rows in panels:
        for name, key in rows:
            seen = {}
            for machine, builds in zip(names, machines):
                for build in builds:
                    if key in build:
                        seen.setdefault(frozenset(build[key]), machine)
            if len(seen) > 1:
                sys.exit(f"{key[0]} {name}: {' and '.join(seen.values())} ran different files")


def output_sizes(machines, key):
    """Compressed bytes of a level in both builds, None when the machines differ."""
    sizes = {tuple(sum(rounds[0][1] for rounds in build[key].values()) for build in builds)
             for builds in machines if all(key in build for build in builds)}
    return sizes.pop() if len(sizes) == 1 else None


def render(base, head, columns, noisy, panels, machines, results, sources, warnings, title,
           out_path):
    left = NAME_W + SIZE_W
    width = max(left + CELL_W * len(columns) + 24, 860)
    svg = Svg(width)
    svg.text(16, 28, title, size=15, fill=INK, weight="bold")
    counts = sorted({r["rounds"] for r in results.values()})
    rounds = f"{counts[0]} to {counts[-1]}" if len(counts) > 1 else f"{counts[0]}"
    svg.text(16, 48, f"Change in time, lower is better. Each time is the fastest of {rounds} "
             "rounds.", size=12)
    svg.text(16, 64, "A change is confirmed when the fastest halves of the two builds' rounds "
             "do not overlap.", size=12)
    heat_key(svg, width - 24, 88, better=f"{head} faster", worse=f"{head} slower", floor=FLOOR)

    heads = [(group, name + ("*" if k in noisy else "")) for k, (group, name) in enumerate(columns)]
    y = 112
    for caption, rows in panels:
        svg.text(16, y, caption, size=12, fill=INK, weight="bold")
        y += 22
        heat_header(svg, left, y, heads, CELL_W)
        sizes = {key: output_sizes(machines, key) for _, key in rows
                 if key[0] not in CHECKSUM_ORDER and key[1] != "inflate"}
        if any(sizes.values()):
            heat_header(svg, NAME_W, y, [("All machines", "output size")], SIZE_W - 12)
        y += 24
        for name, key in rows:
            if name == "inflate" and len(rows) > 1:
                svg.line(16, y, left + CELL_W * len(columns), y, GRID)
            svg.text(NAME_W - 10, y + ROW_H / 2 + 4, name, size=11, fill=INK, anchor="end")
            if sizes.get(key):
                old, new = sizes[key]
                change = (new / old - 1) * 100
                heat_cell(svg, NAME_W, y, SIZE_W - 12, ROW_H, change, True,
                          f"{name}: {old:,.0f} to {new:,.0f} bytes, {change:+.2f}%", floor=FLOOR)
            for k, (_, machine) in enumerate(columns):
                r = results.get((k, key))
                if r is None:
                    continue
                halves = "apart" if r["apart"] else "overlap"
                heat_cell(svg, left + k * CELL_W, y, CELL_W, ROW_H, r["change"], r["real"],
                          f"{machine} {name}: {fmt_time(r['old'])} to {fmt_time(r['new'])}, "
                          f"{r['change']:+.1f}%, fastest halves of {r['rounds']} rounds {halves}",
                          floor=FLOOR)
            y += ROW_H
        y += 26

    height = footnote(svg, sources, "", warnings, y - 8, REPO_URL)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(svg.finish(height))


def print_table(columns, panels, results):
    for caption, rows in panels:
        print(f"\n{caption}")
        print(f"{'':<12}" + "".join(f"{name:>15}" for _, name in columns))
        for name, key in rows:
            line = f"{name:<12}"
            for k in range(len(columns)):
                r = results.get((k, key))
                cell = f"{r['change']:+.1f}%" + (" " if r["real"] else "~") if r else "- "
                line += cell.rjust(15)
            print(line)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dirs", nargs="+", help="one directory of rounds per machine")
    ap.add_argument("--base", required=True, help="name ending the reference build's files")
    ap.add_argument("--head", required=True, help="name ending the other build's files")
    ap.add_argument("-o", "--output", default=None, help="output SVG path")
    ap.add_argument("--names", default=None,
                    help="comma-separated machine names, group:name puts a heading over a "
                         "run of columns")
    ap.add_argument("--levels", default=None,
                    help="levels to keep, such as 2-6 or 1,6,9, all found by default")
    ap.add_argument("--filter", default=None, help="regex applied to corpus file names")
    ap.add_argument("--title", default=None, help="chart title")
    args = ap.parse_args()
    # Windows consoles default to cp1252
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    names = [os.path.basename(os.path.normpath(d)) for d in args.dirs]
    if args.names:
        names = args.names.split(",")
        if len(names) != len(args.dirs):
            ap.error(f"{len(names)} names for {len(args.dirs)} directories")
    ungrouped = "" if any(":" in n for n in names) else "time change"
    columns = [tuple(n.split(":", 1)) if ":" in n else (ungrouped, n) for n in names]
    levels = None
    if args.levels is not None:
        try:
            levels = parse_levels(args.levels)
        except ValueError:
            ap.error(f"cannot read levels from {args.levels!r}, expected a form like 2-6 or 1,6,9")
    corpus_filter = re.compile(args.filter) if args.filter else None

    machines, codecs, versions, dates = [], set(), [set(), set()], set()
    for d in args.dirs:
        builds = []
        for k, build in enumerate((args.base, args.head)):
            cells, names_found, found, days = read_rounds(d, build, corpus_filter)
            builds.append(cells)
            codecs |= names_found
            versions[k] |= found
            dates |= days
        machines.append(builds)
    panels = order_panels(machines, levels)
    if not panels:
        sys.exit("No corpus levels or checksum sizes in common.")
    plain = [name for _, name in columns]
    check_files(plain, machines, panels)
    results = {(k, key): compare(base[key], head[key])
               for k, (base, head) in enumerate(machines)
               for _, rows in panels for _, key in rows if key in base and key in head}

    noisy = {k for k in range(len(columns))
             if statistics.median([r["cv"] for (m, _), r in results.items() if m == k] or [0])
             > NOISY_CV}
    warnings = []
    if noisy:
        warnings.append("* rounds varied by more than "
                        f"{NOISY_CV:.0%}, read the direction more than the figure")
    if any(r["rounds"] < MIN_ROUNDS for r in results.values()):
        warnings.append(f"some rows have fewer than {MIN_ROUNDS} rounds, noise can pass as a "
                        "small change there")
    codec = codecs.pop() + " " if len(codecs) == 1 else ""
    sources = []
    for build, found in zip((args.base, args.head), versions):
        built = ", ".join(sorted(v for v in found if v and v != build))
        sources.append(f"{codec}{build}" + (f" ({built})" if built else ""))
    days = sorted(d for d in dates if d)
    if days:
        sources.append(days[0] if len(days) == 1 else f"{days[0]} to {days[-1]}")
    count = f"{len(columns)} machines" if len(columns) > 1 else plain[0]
    title = args.title or f"{codec}{args.head} against {args.base} on {count}"
    out = args.output or re.sub(r"[^\w.-]+", "_", f"{args.head}_vs_{args.base}") + "_machines.svg"

    print_table(columns, panels, results)
    render(args.base, args.head, columns, noisy, panels, machines, results, sources, warnings,
           title, out)
    print(f"\nWrote {out}")


if __name__ == "__main__":
    main()
