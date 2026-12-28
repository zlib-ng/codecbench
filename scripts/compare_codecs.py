#!/usr/bin/env python3
"""Chart several codecs against one of them, input by input, as an SVG.

Every input is a row with a dot per codec, its change in time from the base codec, beside a
table of the times. Each corpus gets its own chart, and so do the synthetic data types.

The default is inflate, where every codec reads the same compressed input. With --level it is
deflate at that level, and a second chart per corpus gives the compressed size, since a level
means different work in each codec.

Usage:
    uv run scripts/compare_codecs.py base.json head.json [other.json ...] [-o out.svg]
        [--level 6] [--names a,b,...] [--filter regex] [--title text]

The first codec is the one the others are measured against, the second is the one the chart
follows. A quoted pattern such as 'runs/*-zlibng.json' stands for several rounds of one codec
and takes the fastest of each row. Windows rows use wall time, its CPU clock moves in 15.6 ms
steps. The tables are also printed to stdout.
"""
import argparse
import glob
import os
import re
import statistics
import sys

from arriba_charts import INK, Svg, dot_table, fmt_mem, footnote, pct, text_width
from compare_inputs import order_inputs
from compare_machines import NOISY_CV, fmt_time
from compare_runs import to_seconds
from compare_sizes import SYNTHETIC, group_of, short_name
from graph_runs import NAME_RE, REPO_URL, load, machine_line, run_warnings

PLOT_W = 420


def read_codec(pattern):
    """One codec's rounds as (name, version, [benchmarks per round], [context per round])."""
    paths = sorted(glob.glob(pattern)) if glob.has_magic(pattern) else [pattern]
    if not paths:
        sys.exit(f"{pattern}: no such files")
    rounds = [load(p) for p in paths]
    found = sorted({f"{name} {version}".strip() for name, version, _, _ in rounds})
    if len(found) > 1:
        sys.exit(f"{pattern}: rounds of different codecs, {' and '.join(found)}")
    name, version = rounds[0][:2]
    return name, version, [r[2] for r in rounds], [r[3] for r in rounds]


def input_label(name, level):
    """The input a row measures, None for the rows this chart leaves out."""
    m = NAME_RE.match(name)
    if m is None or m["strategy"] or m["wbits"] or re.search(r"/(chunk|size):|/dist:", m["label"]):
        return None
    wanted = m["kind"] == "inflate" if level is None else (
        m["kind"] == "deflate" and m["level"] == str(level))
    return m["label"] if wanted else None


def read_rows(rounds, contexts, level):
    """{input: (seconds, compressed size, cv)}, with "failed" for a row that failed in any round."""
    found = {}
    for benchmarks, context in zip(rounds, contexts):
        clock = "real_time" if context.get("executable", "").endswith(".exe") else "cpu_time"
        for name, b in benchmarks.items():
            label, seconds = input_label(name, level), to_seconds(b, clock)
            if label and b.get("error_occurred"):
                found.setdefault(label, []).append(None)
            elif label and seconds:
                found.setdefault(label, []).append(
                    (seconds, b.get("compressed", 0), b.get("_cv", 0.0)))
    rows = {}
    for label, values in found.items():
        if None in values:
            rows[label] = "failed"
            continue
        times = [t for t, _, _ in values]
        cv = statistics.stdev(times) / statistics.mean(times) if len(times) > 1 else values[0][2]
        rows[label] = (min(times), values[0][1], cv)
    return rows


def print_table(caption, rows, tools, base, head, fmt):
    pad = max(len(label) for label, _ in rows) + 2
    names = [name for name, _ in tools]
    widths = [max(len(name), 11) + 2 for name in names]
    print(f"\n{caption}")
    print(f"{'':<{pad}}" + "".join(f"{n:>{w}}" for n, w in zip(names, widths)) +
          f"{head + ' vs ' + base:>{len(head + base) + 6}}")
    for label, v in rows:
        cells = "".join(f"{v[n] if isinstance(v[n], str) else fmt(v[n]):>{w}}"
                        for n, w in zip(names, widths))
        both = not isinstance(v[head], str) and not isinstance(v[base], str)
        change = pct(v[head], v[base]) if both else ""
        print(f"{label:<{pad}}{cells}{change:>{len(head + base) + 6}}")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("codecs", nargs="+", metavar="json",
                    help="JSON output or quoted pattern per codec, the base and the head first")
    ap.add_argument("-o", "--output", default=None, help="output SVG path")
    ap.add_argument("--level", type=int, default=None,
                    help="chart deflate at this level instead of inflate")
    ap.add_argument("--names", default=None, help="comma-separated codec names")
    ap.add_argument("--filter", default=None, help="regex applied to input names")
    ap.add_argument("--title", default=None, help="chart title")
    args = ap.parse_args()
    # Windows consoles default to cp1252
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if len(args.codecs) < 2:
        ap.error("needs at least two codecs")

    codecs = [read_codec(p) for p in args.codecs]
    names = args.names.split(",") if args.names else [c[0] for c in codecs]
    if len(names) != len(codecs):
        ap.error(f"expected {len(codecs)} names, got {args.names!r}")
    if len(set(names)) != len(names):
        ap.error("two codecs share a name, tell them apart with --names, or quote the pattern "
                 "that joins the rounds of one")

    keep = re.compile(args.filter) if args.filter else None
    what = "inflate" if args.level is None else f"level {args.level}"
    data, warnings, noisy = {}, [], []
    for name, (_, _, rounds, contexts) in zip(names, codecs):
        rows = {label: v for label, v in read_rows(rounds, contexts, args.level).items()
                if not keep or keep.search(label)}
        if not rows:
            if name in names[:2]:
                sys.exit(f"{name}: no {what} rows" + (" match the filter" if keep else ""))
            warnings.append(f"{name} left out, it has no {what} rows")
            continue
        data[name] = rows
        spread = sum(1 for v in rows.values() if v != "failed" and v[2] > NOISY_CV)
        if spread:
            noisy.append(f"{name} {spread}")
        # Without the benchmarks, whose variation is counted above for the drawn rows only
        warnings += dict.fromkeys(run_warnings([name] * len(contexts),
                                               [(None, None, {}, c) for c in contexts]))
    if noisy:
        warnings.append(f"rows with cv above {NOISY_CV:.0%}: " + ", ".join(noisy))

    base, head = names[:2]
    # The head leads in color and position, the base closes the table
    order = [n for n in [head] + names[2:] + [base] if n in data]
    versions = {name: c[1] for name, c in zip(names, codecs)}
    tools = [(n, versions[n]) for n in order]
    counts = sorted({len(c[2]) for name, c in zip(names, codecs) if name in data})
    counted = f"{counts[0]} to {counts[-1]}" if len(counts) > 1 else f"{counts[0]}"

    def value(label, name, field):
        v = data[name].get(label, "no data")
        return v if isinstance(v, str) else v[field]

    def speed(label):
        a, b = value(label, head, 0), value(label, base, 0)
        return (1, 0.0) if isinstance(a, str) or isinstance(b, str) else (0, a / b)

    labels = order_inputs(set().union(*data.values()))
    action = "Decompression" if args.level is None else "Compression"
    measures = [(f"{action.lower()} time", 0, fmt_time, "faster")]
    if args.level is not None:
        measures.append(("compressed size", 1, fmt_mem, "smaller"))

    title = args.title or f"{action} time against {base}" + (
        "" if args.level is None else f", level {args.level}")
    columns = sum(max(text_width(n, 11) + 20, text_width(v, 10), 56) + 14 for n, v in tools)
    longest = max(text_width(short_name(label), 12) for label in labels)
    svg = Svg(round(32 + max(longest, 90) + 24 + PLOT_W + columns + 100))
    svg.text(16, 28, title, size=15, fill=INK, weight="bold")
    given = ("Every codec reads the same compressed input." if args.level is None else
             "A level means different work in each codec, so read time and size together.")
    if counts[-1] > 1:
        given += f" Each time is the fastest of {counted} rounds."
    svg.text(16, 48, given, size=12)
    if len(labels) > 1:
        svg.text(16, 64, f"Inputs in order of {head}'s change in time. Large inputs weigh the most "
                 "in the row that adds them all up.", size=12)
    y = 98
    try:
        for group in dict.fromkeys(group_of(label) for label in labels):
            members = sorted((l for l in labels if group_of(l) == group), key=speed)
            for measure, field, fmt, better in measures:
                caption = f"{group if group == SYNTHETIC else group + ' files'}, {measure}"
                svg.text(16, y, caption, size=12, fill=INK, weight="bold")
                rows = [(short_name(l), {n: value(l, n, field) for n in order}) for l in members]
                y, rows = dot_table(svg, 16, y + 26, svg.w - 32, rows, tools, base, head, measure,
                                    fmt, better=better)
                print_table(caption, rows, tools, base, head, fmt)
                y += 40
    except ValueError as e:
        sys.exit(str(e))

    sources = [f"{n} {v}".strip() for n, v in tools]
    pattern = "^codec_inflate/" if args.level is None else f"^codec_deflate/.*/level:{args.level}$"
    height = footnote(svg, sources, machine_line([c for x in codecs for c in x[3]]), warnings,
                      y - 28, REPO_URL,
                      f"codecbench_<codec> --benchmark_filter='{pattern}' "
                      "--benchmark_out=<codec>.json")
    out = args.output or re.sub(r"[^\w.-]+", "_", f"{head}_vs_{base}_{what}") + ".svg"
    with open(out, "w", encoding="utf-8") as f:
        f.write(svg.finish(height))
    print(f"\nWrote {out}")


if __name__ == "__main__":
    main()
