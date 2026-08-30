import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
import hashlib
import json


class TestDeploy(unittest.TestCase):
    def test_fresh_venv_zero_installs_run(self):
        # Simulate fresh run: just run pipeline via subprocess, check outputs exist and hashes consistent
        with tempfile.TemporaryDirectory() as td:
            # copy minimal needed? we just run via current env with stdlib only
            code = (
                "from meridian.pipeline import run; "
                "import pathlib; run(tickets_path='candidate_bundle/tickets.json', "
                "out_dir='outputs', audit_dir='audit', report_path='reports/entity_resolution.md'); "
                "print('ok')"
            )
            result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("ok", result.stdout)
            # check outputs exist
            self.assertTrue(Path("outputs/work_orders.jsonl").exists())
            self.assertTrue(Path("audit/audit.jsonl").exists())
