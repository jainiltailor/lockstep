# Contributing to LockStep

Thanks for helping. The most useful contributions are:

- **Results from real migrations,** especially a step LockStep got wrong or missed. Use the
  [result issue template](https://github.com/jainiltailor/lockstep/issues/new?template=result.md).
  Real timings ("an online index on 30 million rows took 4 minutes on Azure SQL S3") make
  the estimates better for everyone.
- **Corrections to the lock reference,** with a link to Microsoft's documentation or a way
  to reproduce it.
- **New operations** the scanner does not know yet.

## How the repo is organised

```text
skills/lockstep/
├── SKILL.md            # the instructions your agent follows
├── references/         # what each operation locks (LS01 to LS12) and the EF Core mapping
└── scripts/            # the scanner and the card (plain Python)
lockstep.py             # the command-line tool: scan, card, prompt
PROMPT.md               # the whole skill in one file for AI chats (built, do not edit)
examples/demo-orders/   # a demo EF Core app with risky migrations
docs/                   # a made-up example and its card
tests/                  # tests for all of it
```

## Making a change

1. Fork the repo and create a branch, for example `feat/alter-index` or `fix/sql-parsing`.
2. Run the tests (Python 3.9 or newer, nothing to install):

   ```bash
   python -m unittest
   ```

3. If you changed `SKILL.md` or a reference, rebuild the chat prompt and commit it with
   your change:

   ```bash
   python tools/build_prompt.py
   ```

4. If you changed the scanner or the card, rebuild the example and check the card still
   looks right in a browser:

   ```bash
   python lockstep.py scan docs/example --json > docs/example-scan.json
   python lockstep.py card docs/example-scan.json -o docs/example-card.svg
   ```

5. Use clear commit messages such as `feat: ...`, `fix: ...` or `docs: ...`.

## Adding an operation

Each operation lives in three places, and the tests check they agree:

1. A `### LSxx:` section in `references/sqlserver-locks.md`: what it locks, its effects,
   the time, and a safer way.
2. A row in `references/ef-core-patterns.md` if EF Core produces it.
3. The scanner (`scripts/scan.py`), with an entry in `TITLES` and a test in
   `tests/test_scan.py` that uses a small made-up migration.

## Ground rules

- **Never connect to a database.** The scanner and the skill only read files.
- Keep the scripts free of third-party packages and network access.
- Never mark a step safer than the evidence shows. When a fact is missing, assume the
  stricter case and ask.
- Do not write down what is wrong with the demo migrations in `examples/demo-orders`, in
  tests, docs or issues. They are a fair test for people trying the skill.
