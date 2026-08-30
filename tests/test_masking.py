import subprocess
import tempfile
import unittest
from pathlib import Path

from meridian.ingest import load_csv
from meridian.masking import find_pii, get_salt, mask_pii_columns, mask_text
from meridian.pipeline import run

BUNDLE = Path("candidate_bundle")
BUNDLE_TICKETS = BUNDLE / "tickets.json"
ROSTER = BUNDLE / "drivers_roster.csv"

# Synthetic specimens only — bundle PII values are NEVER hardcoded in git;
# ground-truth tests derive real values from the bundle at runtime (I7b).


class TestPatterns(unittest.TestCase):
    """Every known PII shape must be caught, and masked stably."""

    def setUp(self):
        self.salt = "unit-test-salt"

    def test_intl_phone_masked(self):
        out = mask_text("call +91 99999 12345 now", self.salt)
        self.assertIn("PII:PHONE:", out)
        self.assertNotIn("99999 12345", out)

    def test_bare_phone_masked(self):
        out = mask_text("number 9999912345 ends here", self.salt)
        self.assertIn("PII:PHONE:", out)
        self.assertNotIn("9999912345", out)

    def test_leading_zero_phone_masked(self):
        self.assertIn("PII:PHONE:", mask_text("ph 09876543210", self.salt))

    def test_landline_masked(self):
        self.assertIn("PII:PHONE:", mask_text("office 011 23456789", self.salt))

    def test_aadhaar_spaced_and_compact_masked(self):
        for text in ("aadhaar 1111 2222 3333 ok", "aadhaar 111122223333 ok"):
            out = mask_text(text, self.salt)
            self.assertIn("PII:AADHAAR:", out)
            self.assertNotIn("111122223333", out)

    def test_dl_spaced_and_compact_masked(self):
        for text in ("licence DL01 1234567890 valid", "licence DL011234567890 valid"):
            out = mask_text(text, self.salt)
            self.assertIn("PII:DL:", out)
            self.assertNotIn("1234567890", out)

    def test_pan_masked(self):
        out = mask_text("pan ABCDE1234F on file", self.salt)
        self.assertIn("PII:PAN:", out)
        self.assertNotIn("ABCDE1234F", out)

    def test_email_masked(self):
        out = mask_text("mail driver.personal@example.com now", self.salt)
        self.assertIn("PII:EMAIL:", out)
        self.assertNotIn("driver.personal@example.com", out)

    def test_same_value_same_pseudonym(self):
        self.assertEqual(mask_text("9999912345", self.salt),
                         mask_text("9999912345", self.salt))

    def test_different_salts_differ(self):
        self.assertNotEqual(mask_text("9999912345", "s1"),
                            mask_text("9999912345", "s2"))

    def test_masked_blob_has_zero_raw_pii(self):
        blob = ("DL01 1234567890 +91 99999 12345 1111 2222 3333 "
                "9999912345 09876543210 ABCDE1234F a@b.co.in")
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


def bundle_pii_ground_truth():
    """Every raw PII value we can enumerate from the bundle, at runtime.

    Roster PII columns + any shape our detectors find in the raw email
    threads and the interview transcript. No value is ever hardcoded here.
    """
    values = set()
    if ROSTER.exists():
        for row in load_csv(ROSTER):
            for col in ("name", "phone", "dl_number", "aadhaar"):
                if row.get(col):
                    values.add(row[col])
    for pattern_file in list((BUNDLE / "emails").glob("*.txt")) + \
            [BUNDLE / "dispatcher_interview.txt"]:
        if pattern_file.exists():
            for _, raw in find_pii(pattern_file.read_text(encoding="utf-8")):
                values.add(raw)
    return {v for v in values if v and len(v) >= 6}


class TestGroundTruth(unittest.TestCase):
    """Pattern-independent gate: the actual planted values must be gone."""

    def setUp(self):
        if not BUNDLE_TICKETS.exists():
            self.skipTest("candidate bundle not present")
        self.values = bundle_pii_ground_truth()
        self.assertGreater(len(self.values), 60)  # roster alone carries 60*4

    @staticmethod
    def _leak(value, text):
        return value in text or value.replace(" ", "") in text

    def test_outputs_contain_no_ground_truth_values(self):
        with tempfile.TemporaryDirectory() as td:
            run(tickets_path=BUNDLE_TICKETS, fleet_path=BUNDLE / "fleet_master.csv",
                drivers_path=ROSTER, out_dir=f"{td}/out", audit_dir=f"{td}/audit",
                report_path=f"{td}/report.md", salt_path=f"{td}/salt")
            blob = ""
            for rel in ("out/work_orders.jsonl", "out/quarantine.jsonl",
                        "audit/audit.jsonl", "report.md"):
                blob += (Path(td) / rel).read_text(encoding="utf-8")
        for value in self.values:
            self.assertFalse(self._leak(value, blob), f"leaked: {value}")

    def test_tracked_files_contain_no_ground_truth_values(self):
        tracked = subprocess.run(["git", "ls-files"], capture_output=True,
                                 text=True, check=True).stdout.splitlines()
        leaked = []
        for path in tracked:
            try:
                text = Path(path).read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            for value in self.values:
                if self._leak(value, text):
                    leaked.append((path, value))
        self.assertEqual(leaked, [])

    def test_former_blind_spots_now_detected(self):
        """Regression proof for the I7b audit: shapes that used to slip through."""
        for shape in ("09876543210", "111122223333", "DL011234567890",
                      "ABCDE1234F", "011 23456789"):
            self.assertTrue(find_pii(shape), shape)


if __name__ == "__main__":
    unittest.main()
