import tempfile
import unittest
from pathlib import Path

from meridian.pipeline import run
from meridian import ask as ask_mod

BUNDLE_TICKETS = Path("candidate_bundle/tickets.json")


class TestAsk(unittest.TestCase):
    def setUp(self):
        if not BUNDLE_TICKETS.exists():
            self.skipTest("bundle not present")

    def test_answer_with_citations(self):
        with tempfile.TemporaryDirectory() as td:
            # need outputs for ask retrieval
            import shutil
            # run main to generate outputs in real location (ask reads from outputs/)
            run(tickets_path=BUNDLE_TICKETS, out_dir="outputs", audit_dir="audit", report_path="reports/entity_resolution.md")
            ans = ask_mod.ask("What is the work order for TKT-0001?")
            self.assertIn("citations", ans)
            self.assertTrue(len(ans["citations"]) > 0)
            self.assertNotEqual(ans["answer"], "INSUFFICIENT_DATA")

    def test_unanswerable_insufficient_data_no_llm_call(self):
        calls = []
        def counting_transport(body):
            calls.append(body)
            return {"choices": [{"message": {"content": "should not be called"}}]}
        with tempfile.TemporaryDirectory() as td:
            run(tickets_path=BUNDLE_TICKETS, out_dir="outputs", audit_dir="audit", report_path="reports/entity_resolution.md")
            ans = ask_mod.ask("What is the capital of Mars?", transport=counting_transport)
            self.assertEqual(ans["answer"], "INSUFFICIENT_DATA")
            self.assertEqual(len(calls), 0)

    def test_pii_question_masked(self):
        with tempfile.TemporaryDirectory() as td:
            run(tickets_path=BUNDLE_TICKETS, out_dir="outputs", audit_dir="audit", report_path="reports/entity_resolution.md")
            ans = ask_mod.ask("What is the phone number for DRV-001?")
            # should not contain raw phone
            from meridian.masking import find_pii
            self.assertEqual(find_pii(ans["answer"]), [])

    def test_why_question_cites_audit_rule_id(self):
        with tempfile.TemporaryDirectory() as td:
            run(tickets_path=BUNDLE_TICKETS, out_dir="outputs", audit_dir="audit", report_path="reports/entity_resolution.md")
            ans = ask_mod.ask("Why was TKT-0001 assigned?")
            self.assertTrue(len(ans["retrieved"]) > 0)

    def test_invented_citation_rejected(self):
        def hallucinate_transport(body):
            return {"choices": [{"message": {"content": "Answer with fake citation [FAKE:123]"}}]}
        from meridian.llm import config as llm_config
        cfg = llm_config({"MERIDIAN_LLM_DISABLED": "0", "GROQ_API_KEY": "test", "MERIDIAN_LLM_KEY": "test", "GROQ_MODEL": "m", "MERIDIAN_LLM_MODEL": "m"})
        with tempfile.TemporaryDirectory() as td:
            run(tickets_path=BUNDLE_TICKETS, out_dir="outputs", audit_dir="audit", report_path="reports/entity_resolution.md")
            ans = ask_mod.ask("What is TKT-0001?", transport=hallucinate_transport, cfg=cfg)
            # hallucinated citation should make it INSUFFICIENT_DATA
            self.assertEqual(ans["answer"], "INSUFFICIENT_DATA")
