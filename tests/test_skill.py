"""SKILL.md is valid and agrees with the references and the scanner."""

import re
import unittest

from tests import SKILL

import scan

SKILL_MD = (SKILL / "SKILL.md").read_text(encoding="utf-8")
LOCKS = (SKILL / "references" / "sqlserver-locks.md").read_text(encoding="utf-8")
EF = (SKILL / "references" / "ef-core-patterns.md").read_text(encoding="utf-8")


def frontmatter():
    match = re.match(r"^---\n(.*?)\n---\n", SKILL_MD, re.S)
    if not match:
        raise AssertionError("SKILL.md must start with a --- frontmatter block")
    fields = {}
    for line in match.group(1).splitlines():
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()
    return fields


class SkillTests(unittest.TestCase):
    def test_name_matches_folder(self):
        name = frontmatter().get("name")
        self.assertEqual(name, SKILL.name)
        self.assertRegex(name, r"^[a-z0-9-]{1,64}$")

    def test_description_length(self):
        description = frontmatter().get("description", "")
        self.assertGreater(len(description), 50)
        self.assertLessEqual(len(description), 1024)

    def test_every_referenced_file_exists(self):
        paths = set(re.findall(r"`((?:references|scripts)/[\w./-]+)`", SKILL_MD))
        paths |= set(re.findall(r"SKILL_DIR/((?:references|scripts)/[\w.-]+)", SKILL_MD))
        self.assertIn("scripts/scan.py", paths)
        for path in sorted(paths):
            self.assertTrue((SKILL / path).exists(), path)

    def test_report_folder_is_the_one_the_scanner_skips(self):
        self.assertIn("lockstep-report", scan.SKIP_DIRS)
        self.assertIn("`lockstep-report/report.md`", SKILL_MD)

    def test_every_operation_is_documented(self):
        for rule, title in scan.TITLES.items():
            self.assertIn(f"### {rule}:", LOCKS, rule)

    def test_effects_match_the_reference(self):
        for effect in scan.SEVERITY:
            self.assertIn(f"| {effect} |", LOCKS, effect)

    def test_size_files_match(self):
        for name in scan.SIZE_FILES:
            self.assertIn(name, SKILL_MD)

    def test_references_link_to_each_other(self):
        self.assertIn("(sqlserver-locks.md)", EF)

    def test_safety_rules_are_present(self):
        self.assertIn("Never connect to a database", SKILL_MD)
        self.assertIn("database update", SKILL_MD)


if __name__ == "__main__":
    unittest.main()
