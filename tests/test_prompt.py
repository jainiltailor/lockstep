"""PROMPT.md, which lets LockStep work in any AI chat, and the prompt command."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests import ROOT, SKILL


def cli(*args):
    return subprocess.run([sys.executable, str(ROOT / "lockstep.py"), *map(str, args)],
                          capture_output=True, text=True, encoding="utf-8")


class PromptTests(unittest.TestCase):
    def test_prompt_is_up_to_date(self):
        result = subprocess.run([sys.executable, str(ROOT / "tools" / "build_prompt.py"),
                                 "--check"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_prompt_holds_the_skill_and_every_reference(self):
        prompt = (ROOT / "PROMPT.md").read_text(encoding="utf-8")
        self.assertNotIn("\nname: lockstep", prompt)
        self.assertIn("## Step 5: Report", prompt)
        self.assertIn("### LS12:", prompt)
        for reference in (SKILL / "references").glob("*.md"):
            self.assertIn(f"`references/{reference.name}`", prompt)
        self.assertIn("python lockstep.py scan", prompt)

    def test_links_work_from_the_repo_root(self):
        prompt = (ROOT / "PROMPT.md").read_text(encoding="utf-8")
        self.assertIn("](skills/lockstep/references/sqlserver-locks.md)", prompt)

    def test_prompt_command(self):
        self.assertIn("LockStep: instructions for any AI chat", cli("prompt").stdout)
        output = Path(tempfile.mkdtemp()) / "prompt.md"
        self.assertEqual(cli("prompt", "-o", output).returncode, 0)
        self.assertEqual(output.read_text(encoding="utf-8"),
                         (ROOT / "PROMPT.md").read_text(encoding="utf-8"))
        self.assertEqual(cli("prompt", "--nope").returncode, 1)


if __name__ == "__main__":
    unittest.main()
