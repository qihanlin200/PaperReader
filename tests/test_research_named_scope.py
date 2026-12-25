"""Local scope resolution uses catalog identities, never guessed document numbers."""
import json
import unittest
from unittest.mock import Mock, patch

from paperreader.research_agent.catalog import catalog_window, named_document, title_mentions
from paperreader.research_agent.nodes.intent import intent_node


class NamedScopeTests(unittest.TestCase):
    def setUp(self):
        self.sources = [dict(id="wind", title="Wind Field Analysis: an overview"),
                        dict(id="weather", title="WeatherNet: estimation"),
                        dict(id="grid", title="GridMap：sampling")]

    def resolve(self, question, documents, **options):
        state = {}
        response = json.dumps(dict(source="library", purpose="apply", documents=documents))
        regular, quick = Mock(return_value=response), Mock(return_value=response)
        with patch("paperreader.research_agent.nodes.intent.discover_domain_skills", return_value={}):
            intent_node({}, run=dict(question=question, force_research=True, **options),
                        state=state, sources=self.sources, emit=Mock(), publish=Mock(),
                        call=regular, local_scope=quick)
        self.assertEqual(regular.call_count + quick.call_count, 1)
        return state["documents"], quick.called, (quick if quick.called else regular).call_args.args[1]

    def test_combination_recovers_missed_unique_initials_in_one_call(self):
        question = "把 WFA 的插值方法和 WeatherNet 的误差分析组合起来。仅使用提供的 3 篇 PDF。"
        ids, quick, prompt = self.resolve(question, [2])
        self.assertFalse(quick)
        self.assertEqual(ids, ["wind", "weather"])
        self.assertIn("提问匹配：WFA", prompt)
        ids, quick, _ = self.resolve("对比 GridMap、WFA 和 WeatherNet 的适用范围", [1, 2])
        self.assertEqual(ids, ["grid", "wind", "weather"])
        self.assertFalse(quick)

    def test_conflicting_names_and_embedded_substrings_are_not_recovered(self):
        self.assertEqual(named_document("查 WFA 的定义", self.sources), "wind")
        for word in ("wfa", "WFAx", "pre-WFA", "WFA_v2"):
            self.assertIsNone(named_document(word, self.sources))
        self.sources.append(dict(id="other", title="Water Flow Analysis: results"))
        self.assertIsNone(named_document("WFA", self.sources))
        self.assertEqual(self.resolve("WFA 和 WeatherNet 如何配合", [2])[:2], (["weather"], False))

    def test_restrictions_context_and_unrelated_documents_block_expansion(self):
        for prompt in ("只读 WeatherNet，说明 WFA 和 WeatherNet 的区别",
                       "提到 WFA 和 WeatherNet，但排除 WFA",
                       "WFA 与 WeatherNet 哪个更好？不考虑前者的论文。",
                       "Compare WFA and WeatherNet using only the latter",
                       "WFA 和 WeatherNet 的区别，仅限第2篇"):
            with self.subTest(prompt=prompt):
                self.assertEqual(self.resolve(prompt, [2])[:2], (["weather"], False))
        question = "比较 WFA 与 WeatherNet"
        self.assertEqual(self.resolve(question, [2], history="只取第二篇")[:2], (["weather"], False))
        self.assertEqual(self.resolve(question, [2, 3])[0], ["weather", "grid"])
        self.assertEqual(self.resolve(question, [])[0], [])

    def test_simple_scope_and_large_catalog_keep_ordinals(self):
        self.assertEqual(self.resolve("查 WFA 原文", [1])[:2], (["wind"], True))
        self.assertFalse(self.resolve("查资料解决问题", [2])[1])
        docs = [dict(id=str(i), title=f"Research note {i}") for i in range(72)] + self.sources
        self.assertEqual(catalog_window(docs, "WFA", limit=1)[0][0], 73)
        docs.append(dict(id="energy", title="Energy^3: analysis"))
        self.assertEqual(set(title_mentions("Energy³ 和 GridMap", docs)[0]), {"energy", "grid"})
