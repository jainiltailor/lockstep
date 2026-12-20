#!/usr/bin/env python3
"""Draw a LockStep lock timeline card as SVG, from the scanner's JSON.

Usage:
    python scan.py Migrations --json > lockstep-report/scan.json
    python render_card.py lockstep-report/scan.json -o lockstep-report/card.svg
    python render_card.py scan.json --migration 20270101000000_AddIndex

Each step of one migration is a row. Its bar shows roughly how long the step holds the
table, on a scale from milliseconds to hours, coloured by its worst effect.

Needs Python 3.9 or newer. No other packages.
"""

import argparse
import json
import re
import sys
from pathlib import Path
from xml.sax.saxutils import escape

WIDTH, HEIGHT = 1200, 630
SANS = "'Inter', 'Segoe UI', 'Helvetica Neue', Arial, sans-serif"
MONO = "'JetBrains Mono', 'Cascadia Code', Consolas, 'Courier New', monospace"

INK = "#0E1A2B"
PANEL = "#15243A"
GRID = "#24364F"
TEXT = "#EEF3FA"
MUTED = "#93A4BC"

COLOURS = {
    "BLOCKS READS AND WRITES": "#FF5A5F",
    "LOSES DATA": "#F0508C",
    "BLOCKS WRITES": "#FFB547",
    "BREAKS OLD CODE": "#B18CFF",
    "CAN FAIL": "#FF8A3D",
    "SAFE": "#3DDC97",
    "UNKNOWN": "#93A4BC",
}
SHORT = {
    "BLOCKS READS AND WRITES": "Locks table",
    "LOSES DATA": "Loses data",
    "BLOCKS WRITES": "Blocks writes",
    "BREAKS OLD CODE": "Breaks old code",
    "CAN FAIL": "Can fail",
    "SAFE": "Safe",
    "UNKNOWN": "Unknown",
}
MEANING = {
    "BLOCKS READS AND WRITES": "Locks table: nothing can read or write",
    "LOSES DATA": "Loses data",
    "BLOCKS WRITES": "Blocks writes, reads still work",
    "BREAKS OLD CODE": "Breaks the app version still running",
    "CAN FAIL": "Can fail on existing data",
    "SAFE": "Safe",
    "UNKNOWN": "Not known",
}
SEVERITY = ["BLOCKS READS AND WRITES", "LOSES DATA", "BLOCKS WRITES", "BREAKS OLD CODE",
            "CAN FAIL", "SAFE"]

# Positions on the time scale, from 0 (instant) to 1 (hours).
TICKS = [("ms", 0.0), ("seconds", 0.25), ("minutes", 0.55), ("hours", 0.85)]
MAX_ROWS = 6


class CardError(Exception):
    """The scan cannot be drawn."""


def worst(effects):
    for effect in SEVERITY:
        if effect in effects:
            return effect
    return "UNKNOWN"


def span(time):
    """Turn a time description into (start, end) on the 0-1 scale, and a short phrase."""
    time = (time or "").lower()
    if time.startswith("milliseconds"):
        return (0.0, 0.03), "a moment"
    if time.startswith("seconds to a few minutes"):
        return (0.25, 0.62), "up to a few minutes"
    if time.startswith("seconds"):
        return (0.2, 0.32), "seconds"
    if time.startswith("minutes"):
        return (0.55, 0.85), "minutes or longer"
    if time.startswith("can run for hours"):
        return (0.85, 1.0), "hours"
    return None, "an unknown time"


def table_of(target):
    first = re.split(r"\s*->\s*", target or "")[0]
    return first.split(".")[0].strip() or "the table"


def plural(count, word):
    return f"{count} {word}{'s' * (count != 1)}"


def headline(steps):
    """Two lines: what the worst step does, and how many steps are risky."""
    risky = [s for s in steps if s["effects"] and s["effects"] != ["SAFE"]]
    if not risky:
        return "Safe to run: no long locks.", f"All {plural(len(steps), 'step')} are metadata only."
    ranked = sorted(risky, key=lambda s: (SEVERITY.index(worst(s["effects"]))
                                          if worst(s["effects"]) in SEVERITY else 9,
                                          -(span(s["time"])[0] or (0, 1))[1]))
    top = ranked[0]
    effect, table = worst(top["effects"]), table_of(top["target"])
    _, phrase = span(top["time"])
    first = {
        "BLOCKS READS AND WRITES": f"Locks {table} completely for {phrase}.",
        "LOSES DATA": f"Can lose data in {table}.",
        "BLOCKS WRITES": f"Blocks writes to {table} for {phrase}.",
        "BREAKS OLD CODE": f"Breaks the running app's queries on {table}.",
        "CAN FAIL": f"Can fail on existing data in {table}.",
    }.get(effect, f"Needs a closer look at {table}.")
    losses = sum(1 for s in steps if "LOSES DATA" in s["effects"])
    second = f"{len(risky)} of {plural(len(steps), 'step')} {'is' if len(risky) == 1 else 'are'} risky."
    if losses:
        second += f" {plural(losses, 'step')} can lose data."
    return first, second


def text_width(text, size, mono=False):
    """Estimate a line's width in pixels. Generous, because fonts vary."""
    if mono:
        return len(text) * size * 0.62
    total = 0.0
    for letter in text:
        if letter in "WM@%":
            total += 0.95
        elif letter.isupper() or letter.isdigit():
            total += 0.66
        elif letter in "il.,;:'!| ":
            total += 0.3
        else:
            total += 0.54
    return total * size


def fit(text, size, width, mono=False):
    """Cut text with an ellipsis so it fits the width."""
    if text_width(text, size, mono) <= width:
        return text
    while text and text_width(text + "…", size, mono) > width:
        text = text[:-1]
    return text.rstrip() + "…"


def rank(item):
    effect = worst(item["effects"])
    return SEVERITY.index(effect) if effect in SEVERITY else len(SEVERITY)


def pick_rows(steps):
    """Up to MAX_ROWS steps, keeping the riskiest, shown in their original order."""
    if len(steps) <= MAX_ROWS:
        return list(steps)
    keep = sorted(range(len(steps)), key=lambda i: (rank(steps[i]), i))[:MAX_ROWS]
    return [steps[i] for i in sorted(keep)]


def choose(scan, migration_id=None):
    migrations = scan.get("migrations") or []
    if not migrations:
        raise CardError("the scan has no migrations in it.")
    if migration_id:
        for migration in migrations:
            if migration["id"] == migration_id:
                return migration
        raise CardError(f"there is no migration {migration_id} in the scan.")
    risky = [m for m in migrations if m.get("risky")]
    return (risky or migrations)[-1]


def based_on(context):
    parts = []
    parts.append("table sizes given" if context.get("sizes_from") else "table sizes not known")
    parts.append(f"{context['edition']} edition" if context.get("edition") else "edition not known")
    rolling = context.get("rolling_deploy")
    parts.append({True: "rolling deploy", False: "no rolling deploy"}.get(rolling, "deploy not known"))
    return ", ".join(parts)


def render_card(scan, migration_id=None):
    migration = choose(scan, migration_id)
    steps = migration.get("steps") or []
    if not steps:
        raise CardError(f"migration {migration['id']} has no steps.")
    first, second = headline(steps)
    x0, x1 = 60, WIDTH - 60
    label_w, chip_w = 360, 150
    bar_x0, bar_x1 = x0 + label_w + chip_w + 30, x1 - 20

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" '
        f'viewBox="0 0 {WIDTH} {HEIGHT}" role="img" aria-labelledby="t d">',
        f"<title id=\"t\">{escape(first)}</title>",
        f"<desc id=\"d\">{escape(second)} Migration {escape(migration['id'])}, "
        f"{plural(len(steps), 'step')}.</desc>",
        f'<rect width="{WIDTH}" height="{HEIGHT}" fill="{INK}"/>',
        f'<text x="{x0}" y="62" font-family="{MONO}" font-size="18" fill="{MUTED}">'
        f'LOCKSTEP · {escape(fit(migration["id"], 18, 900, mono=True))}</text>',
        f'<text x="{x0}" y="118" font-family="{SANS}" font-size="40" font-weight="700" '
        f'fill="{TEXT}">{escape(fit(first, 40, x1 - x0))}</text>',
        f'<text x="{x0}" y="156" font-family="{SANS}" font-size="22" fill="{MUTED}">'
        f'{escape(fit(second, 22, x1 - x0))}</text>',
    ]

    shown = pick_rows(steps)
    rows = len(shown)
    top = 200
    row_h = max(44, min(80, 270 // rows))
    area_h = row_h * rows
    parts.append(f'<rect x="{x0 - 20}" y="{top - 28}" width="{x1 - x0 + 40}" '
                 f'height="{area_h + 74}" rx="14" fill="{PANEL}"/>')
    parts.append(f'<text x="{bar_x0}" y="{top - 6}" font-family="{SANS}" font-size="14" '
                 f'fill="{MUTED}">How long each step holds the table</text>')
    if len(steps) > MAX_ROWS:
        more = len(steps) - MAX_ROWS
        hidden_safe = all(worst(s["effects"]) == "SAFE" for s in steps if s not in shown)
        note = (f"{more} safe step{'s' * (more != 1)} not shown." if hidden_safe
                else f"{MAX_ROWS} of {len(steps)} steps shown. All are in the report.")
        parts.append(f'<text x="{x0}" y="{top - 6}" font-family="{SANS}" font-size="14" '
                     f'fill="{MUTED}">{note}</text>')
    for name, pos in TICKS:
        tx = bar_x0 + pos * (bar_x1 - bar_x0)
        parts.append(f'<line x1="{tx:.1f}" y1="{top + 4}" x2="{tx:.1f}" y2="{top + area_h + 4}" '
                     f'stroke="{GRID}" stroke-width="1"/>')
        parts.append(f'<text x="{tx:.1f}" y="{top + area_h + 26}" font-family="{SANS}" '
                     f'font-size="15" fill="{MUTED}">{name}</text>')

    for i, item in enumerate(shown):
        y = top + i * row_h + (row_h - 44) / 2
        effect = worst(item["effects"])
        colour = COLOURS.get(effect, COLOURS["UNKNOWN"])
        call = re.sub(r"^Sql: ", "", item["call"])
        label = f"{call} {item['target']}" if item["target"] not in call else call
        parts.append(f'<text x="{x0}" y="{y + 22}" font-family="{MONO}" font-size="17" '
                     f'fill="{TEXT}">{escape(fit(label, 17, label_w - 10, mono=True))}</text>')
        parts.append(f'<text x="{x0}" y="{y + 40}" font-family="{MONO}" font-size="13" '
                     f'fill="{MUTED}">line {item["line"]}{" · " + item["rule"] if item.get("rule") else ""}'
                     f'</text>')
        cx = x0 + label_w
        parts.append(f'<rect x="{cx}" y="{y + 8}" width="{chip_w - 10}" height="28" rx="14" '
                     f'fill="{colour}" fill-opacity="0.16" stroke="{colour}" stroke-width="1.5"/>')
        parts.append(f'<text x="{cx + (chip_w - 10) / 2}" y="{y + 27}" text-anchor="middle" '
                     f'font-family="{SANS}" font-size="14" font-weight="600" fill="{colour}">'
                     f'{SHORT.get(effect, effect)}</text>')
        bounds, _ = span(item["time"])
        if bounds is None:
            parts.append(f'<rect x="{bar_x0}" y="{y + 12}" width="{bar_x1 - bar_x0}" height="20" '
                         f'rx="6" fill="none" stroke="{colour}" stroke-dasharray="6 6"/>')
            parts.append(f'<text x="{bar_x0 + 12}" y="{y + 27}" font-family="{SANS}" font-size="14" '
                         f'fill="{MUTED}">time not known</text>')
        else:
            bx = bar_x0 + bounds[0] * (bar_x1 - bar_x0)
            bw = max(8.0, (bounds[1] - bounds[0]) * (bar_x1 - bar_x0))
            parts.append(f'<rect x="{bx:.1f}" y="{y + 12}" width="{bw:.1f}" height="20" rx="6" '
                         f'fill="{colour}"/>')

    present = [e for e in SEVERITY + ["UNKNOWN"]
               if any(worst(s["effects"]) == e for s in shown)]
    lx, ly = x0, HEIGHT - 76
    long_names = 22 * len(present) + sum(text_width(MEANING[e], 15) + 30 for e in present)
    names = MEANING if long_names <= x1 - x0 else SHORT
    for effect in present:
        name = names[effect]
        parts.append(f'<circle cx="{lx + 7}" cy="{ly - 5}" r="7" fill="{COLOURS[effect]}"/>')
        parts.append(f'<text x="{lx + 22}" y="{ly}" font-family="{SANS}" font-size="15" '
                     f'fill="{MUTED}">{escape(name)}</text>')
        lx += 22 + text_width(name, 15) + 30

    footer = f"Times are rough estimates: {based_on(scan.get('context') or {})}."
    parts += [
        f'<text x="{x0}" y="{HEIGHT - 34}" font-family="{SANS}" font-size="16" fill="{MUTED}">'
        f'{escape(fit(footer, 16, 820))}</text>',
        f'<text x="{x1}" y="{HEIGHT - 34}" text-anchor="end" font-family="{MONO}" font-size="16" '
        f'fill="{MUTED}">github.com/jainiltailor/lockstep</text>',
        "</svg>",
        "",
    ]
    return "\n".join(parts)


def load_scan(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError) as error:
        raise CardError(f"cannot read {path}: {error}")
    except ValueError as error:
        raise CardError(f"{path} is not valid JSON: {error}")
    if not isinstance(data, dict) or "migrations" not in data:
        raise CardError(f"{path} is not scanner output. Make it with: scan.py ... --json")
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(description="Draw a LockStep lock timeline card as SVG.")
    parser.add_argument("scan", nargs="?", default="lockstep-report/scan.json",
                        help="JSON from scan.py --json")
    parser.add_argument("-o", "--output", default="lockstep-report/card.svg", help="SVG to write")
    parser.add_argument("--migration", help="which migration (default: the newest risky one)")
    args = parser.parse_args(argv)
    try:
        svg = render_card(load_scan(args.scan), args.migration)
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(svg.encode("utf-8"))
    except (CardError, OSError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    print(f"Wrote {output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
