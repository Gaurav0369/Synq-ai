import json
import tempfile
import unittest
from pathlib import Path

from meridian.pipeline import run
from meridian import comms as comms_mod
from meridian.masking import find_pii

BUNDLE_TICKETS = Path("candidate_bundle/tickets.json")


def read_jsonl(p):
    return [json.loads(l) for l in Path(p).read_text(encoding="utf-8").splitlines() if l.strip()]


class TestComms(unittest.TestCase):
    def setUp(self):
        if not BUNDLE_TICKETS.exists():
            self.skipTest("candidate bundle not present")

    def test_pending_shows_context_and_citations(self):
        with tempfile.TemporaryDirectory() as td:
            run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out", audit_dir=f"{td}/audit",
                report_path=f"{td}/report.md", ledger_path=f"{td}/state.db")
            pending = read_jsonl(Path(td)/"out"/"comms_pending.jsonl")
        self.assertEqual(len(pending), 30)
        for msg in pending:
            self.assertIn("citations", msg)
            self.assertTrue(msg["citations"])
            self.assertIn("ticket_id", msg)

    def test_approve_sends_exactly_once(self):
        with tempfile.TemporaryDirectory() as td:
            run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out", audit_dir=f"{td}/audit",
                report_path=f"{td}/report.md", ledger_path=f"{td}/state.db")
            # approve all
            res = comms_mod.approve_pending(pending_path=f"{td}/out/comms_pending.jsonl",
                                            sent_path=f"{td}/out/comms_sent.jsonl",
                                            db_path=f"{td}/state.db", approved_by="tester")
            self.assertEqual(res["approved"], 30)
            pending = read_jsonl(Path(td)/"out"/"comms_pending.jsonl")
            sent = read_jsonl(Path(td)/"out"/"comms_sent.jsonl")
            self.assertEqual(len(pending), 0)
            self.assertEqual(len(sent), 30)
            # approve again should not resend
            res2 = comms_mod.approve_pending(pending_path=f"{td}/out/comms_pending.jsonl",
                                             sent_path=f"{td}/out/comms_sent.jsonl",
                                             db_path=f"{td}/state.db", approved_by="tester")
            self.assertEqual(res2["approved"], 0)

    def test_rerun_never_resends(self):
        with tempfile.TemporaryDirectory() as td:
            run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out", audit_dir=f"{td}/audit",
                report_path=f"{td}/report.md", ledger_path=f"{td}/state.db")
            comms_mod.approve_pending(pending_path=f"{td}/out/comms_pending.jsonl",
                                      sent_path=f"{td}/out/comms_sent.jsonl",
                                      db_path=f"{td}/state.db", approved_by="tester")
            # rerun pipeline — pending should stay 0, sent still 30
            run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out", audit_dir=f"{td}/audit",
                report_path=f"{td}/report.md", ledger_path=f"{td}/state.db")
            pending = read_jsonl(Path(td)/"out"/"comms_pending.jsonl")
            sent = read_jsonl(Path(td)/"out"/"comms_sent.jsonl")
            self.assertEqual(len(pending), 0)
            self.assertEqual(len(sent), 30)

    def test_decline_stays_pending(self):
        with tempfile.TemporaryDirectory() as td:
            run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out", audit_dir=f"{td}/audit",
                report_path=f"{td}/report.md", ledger_path=f"{td}/state.db")
            # approve only one ticket, decline rest
            res = comms_mod.approve_pending(pending_path=f"{td}/out/comms_pending.jsonl",
                                            sent_path=f"{td}/out/comms_sent.jsonl",
                                            db_path=f"{td}/state.db", approved_by="tester",
                                            approve_ids=["TKT-0001"])
            self.assertEqual(res["approved"], 1)
            pending = read_jsonl(Path(td)/"out"/"comms_pending.jsonl")
            self.assertEqual(len(pending), 29)
            self.assertNotIn("TKT-0001", {p["ticket_id"] for p in pending})

    def test_body_pii_free_scan(self):
        with tempfile.TemporaryDirectory() as td:
            run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out", audit_dir=f"{td}/audit",
                report_path=f"{td}/report.md", ledger_path=f"{td}/state.db")
            pending = read_jsonl(Path(td)/"out"/"comms_pending.jsonl")
            for msg in pending:
                self.assertEqual(find_pii(msg["body"]), [])

    def test_llm_polish_cached(self):
        # use fake transport via comms polish
        from meridian import llm as llm_mod
        with tempfile.TemporaryDirectory() as td:
            # first run with fake transport that counts calls
            calls = []
            def fake_transport(body):
                calls.append(body)
                return {"choices": [{"message": {"content": "Polished body"}}]}
            # need to monkey patch via comms polish directly
            # we test llm cache: first call miss, second hit
            llm_mod.flush_cache()
            # call polish twice with same body
            body = "Hello client"
            cfg = {"groq_key": "test", "zen_key": "", "provider": "groq", "groq_model": "m", "groq_base_url": "http://fake", "zen_model": "m", "zen_base_url": "http://fake", "disabled": False}
            # use llm complete directly
            from meridian.comms import polish_body
            # we can't inject transport via polish_body, so test llm directly
            llm_mod.flush_cache()
            p1, t1, h1 = llm_mod.complete("test polish", transport=fake_transport, cfg=cfg)
            self.assertFalse(h1)
            self.assertEqual(len(calls), 1)
            p2, t2, h2 = llm_mod.complete("test polish", transport=fake_transport, cfg=cfg)
            self.assertTrue(h2)
            self.assertEqual(len(calls), 1)

    def test_template_fallback_when_disabled(self):
        import os
        old = os.environ.get("MERIDIAN_LLM_DISABLED")
        os.environ["MERIDIAN_LLM_DISABLED"] = "1"
        try:
            with tempfile.TemporaryDirectory() as td:
                run(tickets_path=BUNDLE_TICKETS, out_dir=f"{td}/out", audit_dir=f"{td}/audit",
                    report_path=f"{td}/report.md", ledger_path=f"{td}/state.db")
                pending = read_jsonl(Path(td)/"out"/"comms_pending.jsonl")
                self.assertEqual(len(pending), 30)
                # body should be template (contains work_order_id)
                self.assertIn("WO-TKT-0001", pending[0]["body"])
        finally:
            if old is None:
                os.environ.pop("MERIDIAN_LLM_DISABLED", None)
            else:
                os.environ["MERIDIAN_LLM_DISABLED"] = old
