# Changelog

All notable changes to LockStep are listed here. Versions follow [Semantic Versioning](https://semver.org).

## [1.0.0] - 2026-12-24

### Added
- Lock timeline card: `render_card.py` (and `lockstep.py card`) draws a shareable 1200x630 SVG from a scan. Each step is a row on a scale from milliseconds to hours, coloured by its worst effect, under a plain headline. Long migrations keep their riskiest steps
- `PROMPT.md`: the whole skill in one file for ChatGPT, Gemini, Copilot or any other AI chat, built from the skill files by `tools/build_prompt.py`, and `lockstep.py prompt` to print it
- Full README: install for every agent that reads `SKILL.md`, an example report, the command-line tool, a GitHub Actions step, the table sizes file, the 12 operations, safety notes and an FAQ
- A made-up example migration in `docs/example` with its scan and card, checked by the tests so they stay up to date
- CI on Ubuntu (Python 3.9 and 3.13) and Windows, a contributing guide and an issue template for sharing results
- `tools/package_skill.py`, which builds `lockstep-skill.zip` for the Claude apps

### Fixed
- A drop and an add on the same table are flagged as a possible lost rename only when the column names look alike, not for every added column

## [0.1.0] - 2026-12-20

### Added
- `SKILL.md`: learn the context (table sizes, edition, how migrations are applied), scan, ask at most three questions with strict defaults, check each finding in the code, report to `lockstep-report/`, and write a safer migration only when asked. Never connects to a database
- Scanner (`scan.py`, and `lockstep.py scan`): reads EF Core migration `.cs` files and SQL Server scripts as text, and reports each step's operation (LS01 to LS12), effects, rough time and line. Supports `--sizes`, `--edition`, `--last`, `--since`, `--json` and `--fail-on risky` for CI
- References: what each schema change locks on SQL Server, and what each EF Core migration call turns into
- A demo EF Core 8 app with four migrations, the SQL they produce and production table sizes
