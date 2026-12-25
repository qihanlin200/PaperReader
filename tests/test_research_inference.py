"""Check request routing, streaming payloads, and usage accounting offline."""
from unittest import TestCase
from unittest.mock import patch

from paperreader.research_agent.operations import RunLimit, request_usage, traced_model
from paperreader.research_agent.workflow import stage_config
from paperreader.services.network import complete


FLASH = dict(model="deepseek-flash", endpoint="https://api.deepseek.com/v1")


class InferenceTests(TestCase):
    def test_only_isolated_scope_can_disable_thinking(self):
        state = dict(purpose="apply")
        for stage in ("plan", "decision", "audit", "writing"):
            self.assertEqual(stage_config(FLASH, state, stage), dict(FLASH, reasoning_effort="low"))
        self.assertEqual(stage_config(FLASH, state, "local_scope")["thinking"], {"type": "disabled"})
        self.assertIs(stage_config(FLASH, state, None), FLASH)
        for extra in (dict(purpose="paper_review"), dict(supplement_count=1), dict(missed_query="gap"),
                      dict(conflicts=[dict(id=1)]), dict(questions=[dict(status="冲突")])):
            for stage in ("plan", "decision"):
                self.assertIs(stage_config(FLASH, dict(state, **extra), stage), FLASH)
        for custom in (dict(FLASH, reasoning_effort="max"), dict(FLASH, thinking={"type": "enabled"}),
                       dict(FLASH, endpoint="https://api.deepseek.com.example.org/v1"), dict(FLASH, model="other")):
            for stage in ("local_scope", "plan", "decision", "writing", "audit"):
                self.assertIs(stage_config(custom, state, stage), custom)
        self.assertNotIn("thinking", FLASH)

    def test_provider_payload_and_reported_details(self):
        payloads = []

        async def fake_stream(url, headers, payload, consume, cancel, request_id):
            payloads.append(payload)
            consume('data: {"choices":[{"index":0,"delta":{"content":"ok"},"finish_reason":"stop"}],'
                    '"usage":{"prompt_tokens":19,"completion_tokens":11,"prompt_cache_hit_tokens":7,'
                    '"completion_tokens_details":{"reasoning_tokens":0}}}')

        limit = RunLimit()
        with patch("paperreader.services.network.cancellable_stream", fake_stream):
            local = stage_config(FLASH, {}, "local_scope")
            for cfg in (local, dict(local, endpoint="https://example.com"),
                        dict(FLASH, reasoning_effort="max"), dict(local, reasoning_effort="low")):
                result = traced_model(complete, cfg, "", [], lambda _: None, limit, None)
                self.assertEqual(result, "ok")
        self.assertEqual(payloads[0]["thinking"], dict(type="disabled"))
        self.assertNotIn("thinking", payloads[1])
        self.assertEqual(payloads[2]["reasoning_effort"], "max")
        self.assertNotIn("reasoning_effort", payloads[3])
        req = limit.timing("end")["requests"][0]
        self.assertEqual(req["reasoning_effort"], "disabled")
        self.assertEqual(req["usage"], dict(prompt_tokens=19, completion_tokens=11,
                                             cached_input_tokens=7, reasoning_tokens=0))

    def test_missing_usage_is_unknown_and_never_inferred(self):
        usage = request_usage(dict(output_tokens=9, input_tokens=11,
                                   output_tokens_details={"reasoning_tokens": 3},
                                   input_tokens_details={"cached_tokens": 4}))
        self.assertEqual(usage, dict(prompt_tokens=11, completion_tokens=9, reasoning_tokens=3,
                                     cached_input_tokens=4))
        self.assertEqual(request_usage(dict(completion_tokens=8, prompt_cache_hit_tokens=True,
                                            completion_tokens_details=None, reasoning_tokens=-1)),
                         dict(completion_tokens=8))
        self.assertEqual(request_usage([]), {})
