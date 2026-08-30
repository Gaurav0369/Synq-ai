import unittest

from meridian.llm import (LLMDisabledError, LLMError, build_request, complete,
                          config, flush_cache, parse_text, signature)


def fake_config(**overrides):
    base = {"base_url": "https://fake.example/v1", "model": "muse-spark-1.2",
            "key": "sk-test", "disabled": False}
    base.update(overrides)
    return base


def ok_transport(responses):
    """Returns (transport, requests_list) — records every request body it sees."""
    seen = []

    def tx(body):
        seen.append(body)
        payload = responses.pop(0) if isinstance(responses, list) else responses
        return payload

    return tx, seen


OK = {"output": [{"type": "message",
                  "content": [{"type": "output_text", "text": "OK"}]}]}


class TestLlmm(unittest.TestCase):
    def setUp(self):
        flush_cache()

    def test_build_request_is_responses_shape(self):
        req = build_request({"model": "m", "max_tokens": 5,
                             "temperature": 0, "seed": 7},
                            "hello")
        self.assertEqual(req["model"], "m")
        self.assertEqual(req["max_output_tokens"], 5)
        self.assertEqual(req["input"][0]["content"][0]["type"], "input_text")

    def test_parse_text_extracts_message(self):
        self.assertEqual(parse_text(OK), "OK")
        with self.assertRaises(LLMError):
            parse_text({"output": []})

    def test_cache_miss_then_hit_zero_network(self):
        tx, seen = ok_transport([OK])
        _, text, hit = complete("p1", transport=tx, cfg=fake_config())
        self.assertEqual(text, "OK")
        self.assertFalse(hit)
        _, text2, hit2 = complete("p1", transport=tx, cfg=fake_config())
        self.assertEqual(text2, "OK")
        self.assertTrue(hit2)
        self.assertEqual(len(seen), 1)  # only the first call hit the network

    def test_key_binds_model_and_prompt(self):
        self.assertEqual(signature("m", {"a": 1}, "p"),
                         signature("m", {"a": 1}, "p"))
        self.assertNotEqual(signature("m", {"a": 1}, "p"),
                            signature("m2", {"a": 1}, "p"))
        self.assertNotEqual(signature("m", {"a": 1}, "p"),
                            signature("m", {"a": 2}, "p"))

    def test_disabled_env_short_circuits(self):
        with self.assertRaises(LLMDisabledError):
            complete("p", cfg=fake_config(disabled=True))

    def test_missing_key_raises(self):
        with self.assertRaises(LLMError):
            complete("p", cfg=fake_config(key=""))

    def test_secrets_never_in_error_messages(self):
        # A failing transport must not echo the API key into the exception text.
        def failing_tx(body):
            raise LLMError("provider HTTP 500")
        try:
            complete("p", transport=failing_tx, cfg=fake_config())
            self.fail("expected LLMError")
        except LLMError as e:
            self.assertNotIn("sk-test", str(e))


if __name__ == "__main__":
    unittest.main()