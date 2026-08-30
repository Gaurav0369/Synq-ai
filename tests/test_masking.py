import tempfile
import unittest
from pathlib import Path

from meridian.ingest import load_csv
from meridian.masking import find_pii, get_salt, mask_pii_columns, mask_text
from meridian.pipeline import run

BUNDLE = Path("candidate_bundle")
BUNDLE_TICKETS = BUNDLE / "tickets.json"
ROSTER = BUNDLE / "drivers_roster.csv"


class TestPatterns(unittest.TestCase):
    """Each planted PII shape must be caught, and masked stably."""

    def setUp(self):
        self.salt = "unit-test-salt"

    def test_intl_phone_masked(self):
        out = mask_text("call +91 93118 40522 now", self.salt)
        self.assertIn("PII:PHONE:", out)
        self.assertNotIn("93118 40522", out)

    def test_bare_phone_masked(self):
        out = mask_text("number 9311840522 ends here", self.salt)
        self.assertIn("PII:PHONE:", out)
        self.assertNotIn("9311840522", out)

    def test_aadhaar_masked(self):
        out = mask_text("aadhaar 6515 3369 7284 ok", self.salt)
        self.assertIn("PII:AADHAAR:", out)
        self.assertNotIn("6515 3369 7284", out)

    def test_dl_masked(self):
        out = mask_text("licence HR16 20128663605 valid", self.salt)
        self.assertIn("PII:DL:", out)
        self.assertNotIn("20128663605", out)

    def test_same_value_same_pseudonym(self):
        self.assertEqual(mask_text("9311840522", self.salt),
                         mask_text("9311840522", self.salt))

    def test_different_salts_differ(self):
        self.assertNotEqual(mask_text("9311840522", "s1"),
                            mask_text("9311840522", "s2"))

    def test_masked_blob_has_zero_raw_pii(self):
        blob = "HR16 20128663605 +91 93118 40522 6515 3369 7284 9311840522"
        self.assertEqual(find_pii(mask_text(blob, self.salt)), [])

    def test_clean_text_untouched(self):
        clean = "UP40IM3144 clutch slipping 2026-01-15 Gurgaon"
        self.assertEqual(mask_text(clean, self.salt), clean)


class TestRosterColumnMasking(unittest.TestCase):
    def setUp(self):
        if not ROSTER.exists():
            self.skipTest("candidate bundle not present")
        self.raw = load_csv(ROSTER)
        self.masked = mask_pii_columns(self.raw, "unit-test-salt")

    def test_pii_columns_masked(self):
        first = self.masked[0]
        for col in ("name", "phone", "dl_number", "aadhaar"):
            self.assertTrue(first[col].startswith("PII:"), col)

    def test_operational_columns_kept(self):
        first = self.masked[0]
        self.assertEqual(first["driver_id"], "DRV-001")       # internal id, not PII
        self.assertEqual(first["joining_date"], "2019-11-10")  # needed by night-run rule
        self.assertEqual(first["home_hub"], "Ambala")

    def test_column_masking_is_stable(self):
        again = mask_pii_columns(self.raw, "unit-test-salt")
        self.assertEqual(again[0]["phone"], self.masked[0]["phone"])

    def test_raw_values_nowhere_in_masked_roster(self):
        blob = "".join(str(v) for row in self.masked for v in row.values())
        for row in self.raw:
            for col in ("name", "phone", "dl_number", "aadhaar"):
                self.assertNotIn(row[col], blob)


class TestPipelinePiiGate(unittest.TestCase):
    """The permanent gate: no raw PII in any evaluator-visible artifact."""

    def setUp(self):
        if not BUNDLE_TICKETS.exists():
            self.skipTest("candidate bundle not present")

    def _run_and_collect(self, td):
        run(tickets_path=BUNDLE_TICKETS, fleet_path=BUNDLE / "fleet_master.csv",
            drivers_path=ROSTER, out_dir=f"{td}/out", audit_dir=f"{td}/audit",
            report_path=f"{td}/report.md", salt_path=f"{td}/salt")
        blob = ""
        for rel in ("out/work_orders.jsonl", "out/quarantine.jsonl",
                    "audit/audit.jsonl", "report.md"):
            blob += (Path(td) / rel).read_text(encoding="utf-8")
        return blob

    def test_no_raw_pii_in_any_output(self):
        with tempfile.TemporaryDirectory() as td:
            blob = self._run_and_collect(td)
        self.assertEqual(find_pii(blob), [])

    def test_known_raw_roster_values_absent_from_outputs(self):
        raw = load_csv(ROSTER)
        with tempfile.TemporaryDirectory() as td:
            blob = self._run_and_collect(td)
        for row in raw[:5]:
            for col in ("phone", "aadhaar", "dl_number"):
                self.assertNotIn(row[col].replace(" ", ""), blob.replace(" ", ""))

    def test_outputs_stable_across_runs_with_persistent_salt(self):
        with tempfile.TemporaryDirectory() as td:
            self._run_and_collect(td)
            blob1 = (Path(td) / "out" / "work_orders.jsonl").read_bytes()
            self._run_and_collect(td)
            blob2 = (Path(td) / "out" / "work_orders.jsonl").read_bytes()
        self.assertEqual(blob1, blob2)

    def test_salt_persists_and_is_reused(self):
        with tempfile.TemporaryDirectory() as td:
            salt1 = get_salt(f"{td}/pii_salt")
            salt2 = get_salt(f"{td}/pii_salt")
        self.assertEqual(salt1, salt2)
        self.assertEqual(len(salt1), 32)  # token_hex(16)


if __name__ == "__main__":
    unittest.main()
