"""Check that a selected excerpt reaches both the research decision and the writer."""
from unittest import TestCase
from unittest.mock import Mock

from paperreader.research_agent.evidence_context import evidence_view
from paperreader.research_agent.implementation_sources import review_sources
from paperreader.research_agent.operations import RunLimit
from paperreader.research_agent.paper_reading import Paper
from paperreader.research_agent.synthesis import decision_materials, first_passages
from paperreader.services.retrieval import Passage


class ResearchQualityGuardTests(TestCase):
    def setUp(self):
        self.limit = RunLimit()
        self.emit = Mock()
        self.source = dict(id="a", title="Study", kind="paper")
        self.evidence = [dict(self.source, page=0, text="Unrelated introduction. " * 80)]
        self.task = dict(answer="【E1】", goals=[1], refs=[1], documents=["a"], status="已完成",
                         query="throughput precision sampling window sample rate", question="检查实验设置")
        self.state = dict(purpose="paper_review", tasks=[self.task], requirements=[dict(id=1)])
        self.run = dict(question="核对实验设置和示例")

    def index(self, pages):
        records = {p: [Passage(p, text, ()) for text in blocks] for p, blocks in enumerate(pages)}
        self.limit.papers.cached = Mock(return_value=Paper(None, [], records, len(pages)))

    def locate(self):
        review_sources(self.state, self.run, [self.source], self.evidence, self.limit, self.emit)

    def views(self):
        groups = decision_materials(self.state, self.evidence)
        for first in ([], first_passages(groups)):
            text, view = evidence_view(self.state, self.evidence, self.emit, first=first, budget=680)
            self.assertLessEqual(len(text), 680)
            yield text, view

    def test_caption_measurements_and_configuration_survive_both_windows(self):
        self.index([[], ["Unrelated history. " * 50, "Precision 79.5", "Precision 83.7",
                         "Figure 7: Throughput vs precision.", "Sampling accuracy is measured per session."],
                    ["Table 8: Default configuration for sampling", "Parameter Value Unit",
                     "SAMPLE_RATE 48 kHz", "WINDOW_SIZE 3 seconds", "4 Unrelated", "Ignore this section."],
                    ["Figure 8: Unrelated power.", "Battery loss 53% to 21%"]])
        self.locate()
        self.locate()
        self.limit.papers.cached.assert_called_once_with(self.source)
        self.assertNotIn("supplement_count", self.state)
        self.assertEqual(len(self.evidence), 3)
        for body, view in self.views():
            self.assertEqual(set(view["visible"]), {2, 3})
            for phrase in ("Precision 79.5", "Precision 83.7", "Figure 7", "per session",
                           "Table 8", "Parameter Value Unit", "48 kHz", "3 seconds"):
                self.assertIn(phrase, body)
            self.assertNotIn("Unrelated", body)
        body, view = evidence_view(self.state, self.evidence, self.emit, restrict={1})
        self.assertEqual(view["visible"], [1])
        self.assertNotIn("Figure 7", body)

    def test_partial_task_exception_reuses_original_number_without_a_search(self):
        self.run.update(question="给出适用范围和反例", policy=dict(max_supplements=0))
        self.state.update(purpose="apply")
        self.task.update(status="部分完成", refs=[1, 2, 3], material_view=dict(visible=[1], skipped=[2, 3]))
        self.evidence.extend([dict(self.source, page=4, text="Exception: soil erosion on steep slopes."),
                              dict(self.source, page=7, text="Exceptions include sampling below the window rate.")])
        self.index([])
        self.locate()
        self.limit.papers.cached.assert_not_called()
        self.assertEqual(len(self.evidence), 3)
        self.assertNotIn("supplement_count", self.state)
        for body, view in self.views():
            self.assertEqual(view["visible"][0], 3)
            self.assertIn("【E3】Study p.8", body)
            self.assertIn("below the window rate", body)

    def test_requested_exception_outside_retrieved_pages_uses_only_active_index(self):
        self.run["question"] = "请核对论文的适用范围与反例"
        self.index([[], ["Exception for ocean temperatures."],
                    ["Sampling has a fixed rate.", "Exceptions include the low precision window.",
                     "In that case throughput decreases."]])
        self.locate()
        self.locate()
        self.limit.papers.cached.assert_called_once_with(self.source)
        self.assertEqual([e["page"] for e in self.evidence], [0, 2])
        for body, view in self.views():
            self.assertIn("fixed rate", body)
            self.assertIn("throughput decreases", body)
            self.assertNotIn("temperatures", body)

    def test_no_widening_of_authorized_scope_or_supplement_budget(self):
        self.index([[], ["Figure 9: Sampling window rate", "Measurement change from 10 to 12."]])
        for question in ("仅读第 1 页", "只看第2章", "only pages 1–2", "use p. 7 only"):
            self.run.update(question=question)
            self.locate()
        self.run.update(question="核查结论", policy=dict(max_supplements=0))
        self.locate()
        self.run.pop("policy")
        self.task["documents"] = ["other"]
        self.locate()
        self.limit.papers.cached.assert_not_called()
        self.assertEqual(len(self.evidence), 1)
        self.assertNotIn("source_checks", self.state)
