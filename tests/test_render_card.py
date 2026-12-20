"""The lock timeline card."""

import json
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from tests import ROOT

import render_card
import scan

EXAMPLE = json.loads((ROOT / "docs" / "example-scan.json").read_text(encoding="utf-8"))


def fake(*effects_and_times, mid="20270101000000_Test"):
    steps = [{"file": "M.cs", "line": 10 + i, "migration": mid, "call": "AddColumn",
              "target": f"Orders.C{i}", "rule": "LS05", "title": "", "effects": list(effects),
              "time": time, "notes": [], "ask": None}
             for i, (effects, time) in enumerate(effects_and_times)]
    return {"migrations": [{"id": mid, "file": "M.cs", "steps": steps,
                            "risky": sum(1 for s in steps if s["effects"] != ["SAFE"])}],
            "context": {"sizes_from": None, "edition": None, "rolling_deploy": None}}


class CardTests(unittest.TestCase):
    def test_example_card_is_valid_svg(self):
        svg = render_card.render_card(EXAMPLE)
        root = ET.fromstring(svg)
        self.assertEqual(root.get("width"), "1200")
        self.assertIn("Locks Invoices completely", svg)

    def test_example_card_in_docs_is_up_to_date(self):
        on_disk = (ROOT / "docs" / "example-card.svg").read_text(encoding="utf-8")
        self.assertEqual(on_disk, render_card.render_card(EXAMPLE))

    def test_example_scan_in_docs_is_up_to_date(self):
        base = ROOT / "docs" / "example"
        ctx = scan.load_context(folder=base)
        fresh = scan.scan([base], ctx, base=ROOT)
        fresh["context"]["sizes_from"] = EXAMPLE["context"]["sizes_from"]
        self.assertEqual(json.loads(json.dumps(fresh)), EXAMPLE)

    def test_headline_names_the_worst_step(self):
        data = fake((["SAFE"], "milliseconds"), (["BLOCKS WRITES"], "minutes, sometimes"))
        first, second = render_card.headline(data["migrations"][0]["steps"])
        self.assertEqual(first, "Blocks writes to Orders for minutes or longer.")
        self.assertEqual(second, "1 of 2 steps is risky.")

    def test_all_safe(self):
        first, _ = render_card.headline(fake((["SAFE"], "milliseconds"))["migrations"][0]["steps"])
        self.assertEqual(first, "Safe to run: no long locks.")

    def test_long_migrations_keep_the_risky_steps(self):
        steps = [(["SAFE"], "milliseconds")] * 8 + [(["LOSES DATA"], "milliseconds")]
        data = fake(*steps)
        shown = render_card.pick_rows(data["migrations"][0]["steps"])
        self.assertEqual(len(shown), render_card.MAX_ROWS)
        self.assertEqual(render_card.worst(shown[-1]["effects"]), "LOSES DATA")
        svg = render_card.render_card(data)
        self.assertIn("3 safe steps not shown", svg)

    def test_unknown_time_is_drawn_dashed(self):
        svg = render_card.render_card(fake((["BLOCKS READS AND WRITES"], "grows with the size")))
        self.assertIn("time not known", svg)
        self.assertIn("stroke-dasharray", svg)

    def test_text_is_escaped(self):
        data = fake((["SAFE"], "milliseconds"), mid="<script>")
        svg = render_card.render_card(data)
        self.assertNotIn("<script>", svg)
        ET.fromstring(svg)

    def test_pick_a_migration(self):
        data = fake((["SAFE"], "milliseconds"))
        with self.assertRaises(render_card.CardError):
            render_card.render_card(data, "missing")


class CardCommandTests(unittest.TestCase):
    def test_scan_then_card_from_the_command_line(self):
        folder = Path(tempfile.mkdtemp())
        saved = folder / "scan.json"
        out = subprocess.run([sys.executable, str(ROOT / "lockstep.py"), "scan",
                              str(ROOT / "docs" / "example"), "--json"],
                             capture_output=True, text=True, encoding="utf-8")
        saved.write_text(out.stdout, encoding="utf-8")
        card = folder / "card.svg"
        result = subprocess.run([sys.executable, str(ROOT / "lockstep.py"), "card", str(saved),
                                 "-o", str(card)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        ET.parse(card)

    def test_card_rejects_other_json(self):
        bad = Path(tempfile.mkdtemp()) / "bad.json"
        bad.write_text('{"hello": 1}', encoding="utf-8")
        result = subprocess.run([sys.executable, str(ROOT / "lockstep.py"), "card", str(bad)],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn("not scanner output", result.stderr)


if __name__ == "__main__":
    unittest.main()
