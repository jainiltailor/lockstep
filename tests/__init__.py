"""Tests for LockStep. Run them all with: python -m unittest"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "skills" / "lockstep"
SCRIPTS = SKILL / "scripts"

sys.path.insert(0, str(SCRIPTS))
