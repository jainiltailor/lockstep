#!/usr/bin/env python3
"""Build PROMPT.md: the whole skill in one file, for any AI chat.

Usage:
    python tools/build_prompt.py           # rewrite PROMPT.md
    python tools/build_prompt.py --check   # fail if PROMPT.md is out of date

PROMPT.md is made from skills/lockstep/SKILL.md and its references. Edit those files,
then run this script. The tests fail if PROMPT.md is out of date.
"""

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "skills" / "lockstep"
OUTPUT = ROOT / "PROMPT.md"

HEADER = """\
# LockStep: instructions for any AI chat

<!-- Built from skills/lockstep/ by tools/build_prompt.py. Edit those files, not this one. -->

Paste this whole file into ChatGPT, Gemini, Copilot, Claude or any other AI chat, or
upload it as a file. Then paste or upload your migration and ask: "Is this migration safe
to run in production?"

## Using these instructions in a chat

You are following the LockStep skill below. It was written for coding agents that can read
a project and run commands. In a chat, adapt it like this:

- Work from what the user has shared: the migration file, and the generated SQL if they
  have it. If you need the current type of a column, a table's size or the startup code,
  ask for it.
- You cannot run the scanner. Go through the operations in the references by hand, step by
  step, and say that you did. If the user can run Python, they can get the scanner's view
  on their own computer and paste it back: `python lockstep.py scan path/to/Migrations`.
  They get `lockstep.py` by downloading https://github.com/jainiltailor/lockstep (Code,
  then Download ZIP). It needs Python 3.9 or newer and nothing else.
- Instead of writing files in `lockstep-report/`, give the report in your reply, and give
  any safer migration as code blocks with the file names to save them under.
- The card needs the scanner's JSON: `python lockstep.py scan Migrations --json > scan.json`,
  then `python lockstep.py card scan.json`.
- Never say you ran a scan, a command or a check that you did not run.
"""


def read(path):
    return path.read_text(encoding="utf-8").replace("\r\n", "\n")


def body(text):
    """Drop the --- frontmatter block at the top of a SKILL.md."""
    return re.sub(r"\A---\n.*?\n---\n", "", text, count=1, flags=re.S).strip()


def relink(text, folder=SKILL):
    """Make relative links work from the repository root, where PROMPT.md lives."""
    base = folder.relative_to(ROOT).as_posix()
    return re.sub(r"\]\((?!https?:|#|/)", f"]({base}/", text)


def build():
    parts = [HEADER.strip(), "---", relink(body(read(SKILL / "SKILL.md")))]
    for reference in sorted((SKILL / "references").glob("*.md")):
        parts += ["---", f"*The rest of this section is `references/{reference.name}`.*",
                  relink(read(reference).strip(), reference.parent)]
    return "\n\n".join(parts) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build PROMPT.md from the skill files.")
    parser.add_argument("--check", action="store_true", help="only check it is up to date")
    args = parser.parse_args(argv)

    text = build()
    current = read(OUTPUT) if OUTPUT.exists() else ""
    if args.check:
        if current != text:
            print("PROMPT.md is out of date. Run: python tools/build_prompt.py", file=sys.stderr)
            return 1
        print("PROMPT.md is up to date.")
        return 0
    OUTPUT.write_bytes(text.encode("utf-8"))
    print(f"Wrote {OUTPUT.name} ({len(text):,} characters)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
