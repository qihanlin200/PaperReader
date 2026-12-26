"""Offline regression coverage for full passages, local repair and dependency scheduling."""
from copy import deepcopy
import json
from unittest import TestCase
from unittest.mock import Mock

from lumileaf.research_agent.dependencies import dependencies, task_layers
from lumileaf.research_agent.evidence_context import evidence_view, review_claims
from lumileaf.research_agent.execution_path import dependency_view, execution_path
from lumileaf.research_agent.nodes.evaluate import evaluate_node
from lumileaf.research_agent.nodes.summarize import summarize_node
from lumileaf.research_agent.operations import RunLimit
from lumileaf.research_agent.service import prepare_run
from lumileaf.research_agent.workflow import execute


def task(name, parents):
    return dict(title=name, role="资料研究", question=name, query=name, depends_on=parents,
                answer="", refs=[], status="待执行")


class ResearchReviewTests(TestCase):
    def setUp(self):
        self.run = prepare_run({"id": "project"}, [], "research", {"model": "mock"})
        self.state = self.run["workflow"]
        self.state.update(mode="research", source="library", path_step="tasks", goal="research",
                          tasks=[task("alpha", []), task("compare", [1]), task("beta", [])])
        self.events = []
        self.emit = lambda *args: self.events.append(deepcopy(args))

    def test_dependency_layers_and_skip_edges(self):
        tasks = self.state["tasks"]
        self.assertEqual(task_layers(tasks), [[0, 2], [1]])
        graph = {n["id"]: n for layer in execution_path(self.run) for n in layer}
        self.assertEqual(graph["task-2"]["depends_on"], ["task-1"])
        self.assertEqual(graph["check-1"]["depends_on"], ["task-2", "task-3"])
        self.assertFalse(graph["task-2"]["grouped"])
        for invalid in ([2], [3], [-1], ["1"], [True], None):
            tasks[1]["depends_on"] = invalid
            self.assertEqual(task_layers(tasks), [[0], [1], [2]])
        four = [task(str(i), []) for i in range(4)]
        self.assertEqual(task_layers(four), [[0, 1, 2], [3]])
        self.assertEqual(dependencies(four), [[], [], [], []])

    def test_whole_passages_and_budget(self):
        evidence = [dict(text=str(i) + "x"*580) for i in range(1, 28)]
        evidence[7]["text"] += " critical detail after the first 250 characters."
        self.state["tasks"][0].update(answer="finding【E8】", status="已完成")
        self.state.update(new_refs=[26, 27], reviews=[{}])
        prompts = []
        def call(system, user, *args):
            prompts.append(user)
            return "{}" if len(prompts) == 1 else "正文【E8】【E26】【E27】【E28】"
        args = dict(state=self.state, evidence=evidence, emit=self.emit, call=call, run=self.run)
        evaluate_node({}, **args)
        result = summarize_node({}, publish=lambda _: None, **args)
        for prompt in prompts:
            for n in (8, 26, 27):
                self.assertIn(evidence[n-1]["text"], prompt)
        self.assertEqual(result["summary"], "正文【E8】【E26】【E27】〔引用待验证〕")
        excerpts, view = evidence_view(self.state, evidence, self.emit, budget=1850)
        self.assertEqual(view["visible"], [26, 27, 8])
        self.assertNotIn("【E1】", excerpts)
        evidence[7]["text"] = "unseen" * 5000
        result = summarize_node({}, publish=lambda _: None, **args)
        self.assertIn("【E8】", result["summary"])
        self.assertIn(evidence[7]["text"], prompts[-1])
        args["model_config"] = dict(max_input_tokens=9000)
        result = summarize_node({}, publish=lambda _: None, **args)
        self.assertNotIn("【E8】", result["summary"])
        self.assertIn(8, self.state["delivery_view"]["skipped"])

    def test_claim_validation(self):
        entries = [dict(task=1, claim="claim", support="直接支持", refs=refs)
                   for refs in ([1], [2], [3], [True], [], [1, 4])]
        claims = review_claims(entries, {1, 2}, [dict(level="原文"), dict(level="题录")], 1)
        self.assertEqual([c["support"] for c in claims], ["直接支持"] + ["待核验"]*5)

    def test_two_document_comparison_and_targeted_revision(self):
        docs = [dict(id="a", kind="text", title="alpha", text="alpha result\n" + "\n"*5 + "omega extra"),
                dict(id="b", kind="text", title="beta", text="beta result\n" + "\n"*5 + "omega unrelated")]
        run = prepare_run({"id": "project"}, docs, "比较 alpha 和 beta", {"model": "mock"}, paper_search=True)
        reviews, revisions, workers = [], [], []
        def model(config, key, messages, **kwargs):
            system, user = [m["content"] for m in messages]
            if "判断用户当前的意图" in system:
                return '{"intent":"research","mode":"research","source":"library"}'
            if "制定研究计划" in system:
                return '{"goal":"alpha beta","tasks":[]}'
            if "评估关键主张" in system:
                reviews.append(user)
                if len(reviews) == 1:
                    return '{"query":"omega","target":1,"gap":"缺少条件"}'
                beta = 1 if "【E1】beta" in user else 2
                return json.dumps(dict(claims=[dict(task=i, claim="claim", refs=[beta if i == 2 else 3],
                                                     support="直接支持") for i in (1, 2, 3)]))
            if "独立审查最终草稿" in system:
                return json.dumps(dict(verdict="PASS", covers_request=True,
                                       checks=[dict(goal=1, status="met", refs=[1])]))
            if "针对补查缺口" in system:
                revisions.append(user)
                return "更新判断【E3】"
            if "你是研究与通用对话助手" in system:
                workers.append(user)
            return "有依据【E1】"
        external = Mock(return_value=[])
        status, _ = execute(run, docs, {"model": "mock"}, "", "dark", RunLimit(),
                            self.emit, model=model, academic=external)
        self.assertEqual(status, "已完成")
        external.assert_not_called()
        self.assertEqual(len(workers), 3)
        self.assertEqual(sum("alpha result" in s and "beta result" in s for s in workers), 1)
        self.assertIn("有依据", workers[-1])
        self.assertEqual(len(revisions), 2)
        self.assertIn("omega extra", revisions[0])
        self.assertNotIn("beta result", revisions[0])
        self.assertIn("更新判断", revisions[1])
        self.assertIn("更新判断", reviews[-1])
        self.assertNotIn("omega unrelated", reviews[-1])
        state, evidence = [v for k, v in self.events if k == "workflow"][-1]
        self.assertEqual(state["reviews"][0]["new_refs"], [3])
        self.assertEqual([r["task"] for r in state["reviews"][0]["revisions"]], [1, 3])
        routes = {t["target"]: t["sources"] for t in state["path_transitions"]}
        self.assertEqual(routes["extra-1"], ["check-1"])
        self.assertEqual(routes["revise-1-1"], ["extra-1"])
        self.assertEqual(routes["revise-1-3"], ["revise-1-1"])
        self.assertEqual(routes["check-2"], ["revise-1-3"])
        columns, _ = dependency_view(execution_path(dict(run, workflow=state)))
        cards = {n["id"]: n for layer in columns for n in layer}
        self.assertEqual(cards["task-3"]["entered_from"], ["task-1"])
        self.assertEqual(cards["check-1"]["entered_from"], ["task-3"])
        self.assertEqual(cards["draft"]["entered_from"], ["check-1"])
        self.assertEqual(state["tasks"][0]["cited"], [3])
        self.assertNotIn(3, state["tasks"][1]["refs"])
        self.assertEqual(state["quality"], "主张已核实")
        graph = {n["id"] for layer in execution_path(dict(run, workflow=state)) for n in layer}
        self.assertTrue({"revise-1-1", "revise-1-3", "check-2"} <= graph)
        self.assertTrue({value for kind, value in self.events if kind == "trace_scope"} <= graph)
        # Resume a checkpoint after the first revision. The original searches must not repeat.
        checkpoint = next(v for k, v in self.events if k == "workflow" and v[0].get("pending_revision") == [2])
        run.update(workflow=checkpoint[0], evidence=checkpoint[1])
        resumed = prepare_run({"id": "project"}, docs, run["question"], {"model": "mock"}, old=run, paper_search=True)
        self.events.clear()
        execute(resumed, docs, {"model": "mock"}, "", "dark", RunLimit(), self.emit, model=model)
        self.assertEqual(len(revisions), 3)
        self.assertEqual(len(workers), 3)
        self.assertFalse(any(k == "trace" and v.startswith("定向补查") for k, v in self.events))

    def test_no_increment_and_exhausted_budget_keep_gap(self):
        for t in self.state["tasks"]:
            t.update(answer="已有发现", status="已完成")
        self.run["evidence"] = [dict(id="a", title="doc", text="alpha", kind="text")]
        def model(config, key, messages, **kwargs):
            return '{"query":"alpha","target":1,"gap":"仍缺原文"}' if "评估关键主张" in messages[0]["content"] else "回答"
        status, _ = execute(self.run, self.run["evidence"], {"model": "mock"}, "", "dark", RunLimit(),
                            self.emit, model=model)
        self.assertEqual(status, "未发布")
        self.assertEqual(self.state["stop_reason"], "补查无新增依据")
        self.assertEqual(self.state["quality"], "待核验")
        self.assertEqual(self.state["gap"], "仍缺原文")
        result = evaluate_node({}, state=self.state, evidence=self.run["evidence"], emit=self.emit,
                               call=lambda *args: '{"query":"again"}')
        self.assertEqual(result["route"], "summarize")
        self.assertEqual(self.state["stop_reason"], "已达补查上限")
