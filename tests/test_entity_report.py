import tempfile
import unittest
from pathlib import Path

from meridian.pipeline import run

BUNDLE_TICKETS = Path("candidate_bundle/tickets.json")


class TestEntityReport(unittest.TestCase):
    def setUp(self):
        if not BUNDLE_TICKETS.exists():
            self.skipTest("candidate bundle not present")

    def test_report_written_with_all_sections_and_profiled_facts(self):
        with tempfile.TemporaryDirectory() as td:
            run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out",
                audit_dir=f"{td}/audit", report_path=f"{td}/reports/entity_resolution.md")
            text = (Path(td) / "reports" / "entity_resolution.md").read_text(encoding="utf-8")
        self.assertIn("# Entity Resolution Report", text)
        self.assertIn("## Precedence rules", text)
        self.assertIn("## Conflicts", text)
        self.assertIn("## Orphans absorbed", text)
        self.assertIn("## Unknown entities", text)
        # profiled ground truth
        self.assertIn("**100**", text)   # distinct vehicles
        self.assertIn("**18**", text)    # orphans absorbed
        self.assertIn("**3**", text)     # conflicts
        for reg in ("RJ34GX8933", "CH42HD4155", "UP40IM3144"):
            self.assertIn(reg, text)
        self.assertIn("DRV-999", text)
        self.assertIn("hr??unknown", text)

    def test_report_is_deterministic(self):
        texts = []
        for _ in range(2):
            with tempfile.TemporaryDirectory() as td:
                run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out",
                    audit_dir=f"{td}/audit", report_path=f"{td}/report.md")
                texts.append((Path(td) / "report.md").read_text(encoding="utf-8"))
        self.assertEqual(texts[0], texts[1])


if __name__ == "__main__":
    unittest.main()
