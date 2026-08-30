import os
import unittest

from meridian import llm
from meridian.notes import classify_note, infer_labels


class TestNoteLexicon(unittest.TestCase):
    def test_jugaad_note(self):
        labels = classify_note("AC compressor smoke aa raha tha, band kiya "
                               "jugaad se, permanent fix baaki hai")
        self.assertIn("jugaad_open", labels)

    def test_brake_jugaad_note_has_both(self):
        labels = classify_note("brake pad start hone me dikkat thi, "
                               "band kiya jugaad se, permanent fix baaki hai")
        self.assertIn("jugaad_open", labels)
        self.assertIn("brake_work", labels)

    def test_routine_note(self):
        self.assertEqual(classify_note("battery issue reported by driver, "
                                       "replaced. Road test OK."), ["routine"])

    def test_empty_and_unknown(self):
        self.assertEqual(classify_note(""), [])
        self.assertEqual(classify_note("some unrelated chatter here"), [])

    def test_lexicon_is_deterministic(self):
        note = "front tyre gear slip kar raha tha, repair kiya"
        self.assertEqual(classify_note(note), classify_note(note))


class TestInferLabels(unittest.TestCase):
    def test_offline_mode_labels_unknown(self):
        old = os.environ.get("MERIDIAN_LLM_DISABLED")
        os.environ["MERIDIAN_LLM_DISABLED"] = "1"
        try:
            cfg = llm.config()
            out = infer_labels(["mystery text"], cfg)
        finally:
            if old is None:
                os.environ.pop("MERIDIAN_LLM_DISABLED", None)
            else:
                os.environ["MERIDIAN_LLM_DISABLED"] = old
        self.assertEqual(out["mystery text"], ("unknown",))

    def test_lexicon_rows_never_need_llm(self):
        out = infer_labels(["battery replaced. road test ok."], None)
        self.assertEqual(out["battery replaced. road test ok."], ("routine",))


if __name__ == "__main__":
    unittest.main()