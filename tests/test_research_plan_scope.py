"""Exercise narrowing an application plan without another planning or reading call."""
import json
from unittest import TestCase
from unittest.mock import Mock

from paperreader.research_agent.nodes.plan import plan_node


class PlanScopeTests(TestCase):
    def setUp(self):
        self.sources = [dict(id="a", title="GridFlow: Methods", kind="paper"),
                        dict(id="b", title="Practical study", kind="paper"),
                        dict(id="c", title="Other research", kind="paper")]
        self.plan = dict(
            goals=[dict(text="核查论文证据是否充分", verify="核对消融实验"),
                   dict(text="设计试点", verify="说明触发条件", kind="implementation")],
            tasks=[dict(title="审核", question="核查论文证据是否充分", goals=[1], depends_on=[],
                        documents=[1, 3], reads=[dict(document=1, mode="pages", start=6),
                                                dict(document=3, mode="pages", start=2)]),
                   dict(title="研究机制", question="如何应用", query="workflow", goals=[2], depends_on=[1],
                        documents=[2], reads=[dict(document=2, mode="section", query="Method")]),
                   dict(title="落实步骤", question="如何回退", goals=[2], documents=[2], depends_on=[2])])

    def plan_for(self, question, selected=("a", "b", "c")):
        run = dict(question=question, library_only=True, scope=dict(sources=[dict(source_id=s) for s in "abcdefg"]))
        state = dict(purpose="apply", documents=list(selected))
        call = Mock(return_value=json.dumps(self.plan))
        result = plan_node({}, run=run, state=state, emit=Mock(), publish=Mock(), call=call, sources=self.sources)
        call.assert_called_once()
        self.assertEqual(result["route"], "next_task")
        self.assertTrue(state["combined_reading"])
        self.assertEqual([t["depends_on"] for t in state["tasks"]], [[], [1]])
        self.assertEqual([g["text"] for g in state["requirements"]], ["设计试点"])
        self.assertNotIn("消融", json.dumps(state["tasks"], ensure_ascii=False))
        return state["tasks"]

    def test_named_mechanism_reuses_only_its_own_reads(self):
        first, second = self.plan_for("请结合 GridFlow 和关于延时的实证研究设计试点。仅使用当前任务提供的 7 篇 PDF。")
        self.assertEqual(first["documents"], ["b", "a"])
        self.assertEqual(second["documents"], ["b"])
        self.assertEqual(first["reads"], [dict(id="b", mode="section", query="Method"),
                                         dict(id="a", mode="pages", start=6, end=6)])
        self.assertIn("GridFlow", first["query"])
        self.assertIn("机制", first["question"])

    def test_restrictions_or_incidental_names_do_not_expand(self):
        for prompt in ("不参考 GridFlow，借鉴其他研究", "只用实证研究，排除 GridFlow",
                       "结合 GridFlow 设计，但仅看第2页", "GridFlow 是现有系统，参考其他研究"):
            with self.subTest(prompt=prompt):
                self.assertEqual(self.plan_for(prompt)[0]["documents"], ["b"])
        self.assertEqual(self.plan_for("参考 GridFlow", ["b"])[0]["documents"], ["b"])
        self.sources[2]["title"] = "GridFlow: A different method"
        self.assertEqual(self.plan_for("请结合 GridFlow 设计")[0]["documents"], ["b"])

    def test_preserve_existing_coverage_and_no_recovery_without_loss(self):
        self.plan["tasks"][2]["documents"] = [1]
        self.assertEqual(self.plan_for("结合 GridFlow 设计")[0]["documents"], ["b"])
        self.plan["tasks"][2]["documents"] = [2]
        self.plan["tasks"][0].update(documents=[3], reads=[])
        self.assertEqual(self.plan_for("结合 GridFlow 设计")[0]["documents"], ["b"])
