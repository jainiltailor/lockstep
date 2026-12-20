#!/usr/bin/env python3
"""LockStep from the command line. No AI needed.

    python lockstep.py scan [paths]      what each migration step locks, breaks or loses
    python lockstep.py scan Migrations --sizes table-sizes.json --edition standard
    python lockstep.py scan Migrations --last 1 --fail-on risky    for CI
    python lockstep.py card [scan.json] [-o card.svg]               draw the lock timeline card
    python lockstep.py prompt [-o prompt.md]                        the skill as one prompt, for any AI chat

Run `python lockstep.py scan --help` for every option. `scan` only reads files: nothing
is built, run or sent anywhere.

Needs Python 3.9 or newer. Nothing to install.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROMPT = ROOT / "PROMPT.md"
sys.path.insert(0, str(ROOT / "skills" / "lockstep" / "scripts"))

COMMANDS = {
    "scan": "what each migration step locks, breaks or loses",
    "card": "draw the lock timeline card from a scan saved with --json",
    "prompt": "print the skill as one prompt for any AI chat (-o FILE to save it)",
}


def usage():
    lines = ["usage: python lockstep.py <command> [options]", "", "commands:"]
    lines += [f"  {name:<8} {text}" for name, text in COMMANDS.items()]
    lines += ["", "Run python lockstep.py <command> --help for its options."]
    return "\n".join(lines)


def prompt(rest):
    try:
        text = PROMPT.read_text(encoding="utf-8")
    except OSError as error:
        print(f"Error: cannot read {PROMPT.name}: {error}", file=sys.stderr)
        return 1
    if rest[:1] in (["-o"], ["--output"]) and len(rest) == 2:
        Path(rest[1]).write_bytes(text.encode("utf-8"))
        print(f"Wrote {rest[1]}. Paste or upload it into any AI chat.")
        return 0
    if rest:
        print("usage: python lockstep.py prompt [-o FILE]", file=sys.stderr)
        return 1
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    sys.stdout.write(text)
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(usage())
        return 0 if argv else 1
    command, rest = argv[0], argv[1:]
    if command == "scan":
        import scan

        return scan.main(rest)
    if command == "prompt":
        return prompt(rest)
    if command == "card":
        import render_card

        return render_card.main(rest)
    print(f"Unknown command: {command}\n\n{usage()}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
