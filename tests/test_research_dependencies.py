"""Offline regression tests for planning, asynchronous joins and repair propagation."""
from copy import deepcopy
import json
from threading import Barrier, Event
from unittest import TestCase
from unittest.mock import patch

from lumileaf.research_agent.dependencies import affected_tasks, task_layers
from lumileaf.research_agent.execution_path import dependency_view, execution_path
from lumileaf.research_agent.nodes.plan import plan_node
from lumileaf.research_agent.nodes.revise import revise_node
from lumileaf.research_agent.nodes.subtask import subtask_node
from lumileaf.research_agent.operations import RunLimit


def make_tasks(parents):
    return [dict(title=k, question=k, query=k, depends_on=ps, status="待执行",
                 answer="", refs=[], web=False)
            for k, ps in zip("ABCDE", parents)]


class ResearchDependencyTests(TestCase):
    def test_collection_supplement_flows_to_next_assessment_without_revisiting_branch(self):
        tasks = make_tasks([[], [], [], [1, 2]])
        for task in tasks:
            task.update(status="已完成", collect_only=True)
        state = dict(tasks=tasks, path_step="check-3", requirements=[{}],
                     reviews=[dict(id="check-1", batch=[1, 2, 3], next_tasks=[4]),
                              dict(id="check-2", batch=[4], target=4, followup=True, added=6),
                              dict(id="check-3")],
                     path_transitions=[dict(target="extra-2", sources=["check-2"]),
                                       dict(target="check-3", sources=["extra-2"])])
        path = execution_path(dict(status="运行中", workflow=state))
        rows, returns = dependency_view(path)
        self.assertFalse(returns)
        nodes = {n["id"]: n for row in rows for n in row}
        self.assertIn("补查 D", nodes["extra-2"]["title"])
        self.assertEqual(nodes["check-3"]["entered_from"], ["extra-2"])
        self.assertEqual(nodes["draft"]["depends_on"], ["check-3"])
        self.assertEqual(nodes["check-3"]["status"], "执行中")

    def test_cross_batch_inputs_survive_reassignment_and_mixed_supplements(self):
        tasks = make_tasks([[], [], [2], [1, 3], [4]])
        for task in tasks:
            task["status"] = "已完成"
        state = dict(tasks=tasks, path_step="check-4", reviews=[
            dict(id="check-1", batch=[1, 2], next_tasks=[3]),
            dict(id="check-2", batch=[3], target=1, followup=True,
                 inputs={"tasks": {"1": "", "2": "", "3": ""}},
                 added=2, new_refs=[9, 2, 9], reopened_refs=[2]),
            dict(id="check-3", next_tasks=[4], input_tasks=[1, 2, 3]),
            dict(id="check-4", batch=[4], input_tasks=[1, 3, 4], next_tasks=[5])])
        raw = execution_path(dict(status="运行中", workflow=state))
        original = deepcopy(raw)
        columns, returns = dependency_view(raw)
        self.assertEqual(original, raw)
        self.assertFalse(returns)
        cards = {n["id"]: n for layer in columns for n in layer}
        self.assertEqual(cards["task-3"]["data_inputs"], ["task-2"])
        self.assertEqual(cards["task-3"]["depends_on"], ["check-1"])
        self.assertEqual(cards["check-2"]["data_inputs"], ["task-1", "task-2", "task-3"])
        self.assertEqual(cards["check-4"]["data_inputs"], ["task-1", "task-3", "task-4"])
        extra = cards["extra-2"]
        self.assertEqual(extra["data_inputs"], ["task-1"])
        self.assertEqual(extra["detail"], "新增 1 段（E9） · 重读 1 段（E2）")
        self.assertEqual(extra["added_refs"], [9])
        self.assertIn("extra-2", cards["check-3"]["data_inputs"])
        self.assertEqual(cards["task-4"]["data_inputs"], ["task-1", "task-3"])

    def test_dispatch_log_overrides_inferred_order_without_rewriting_data_inputs(self):
        tasks = make_tasks([[], [], [2]])
        state = dict(tasks=tasks, path_step="tasks",
                     reviews=[dict(id="check-1", followup=True, target=1, added=0, next_tasks=[3])],
                     path_transitions=[dict(target="check-1", sources=["task-1", "task-2"]),
                                       dict(target="extra-1", sources=["check-1"]),
                                       dict(target="task-3", sources=["check-1"])])
        columns, returns = dependency_view(execution_path(dict(status="运行中", workflow=state)))
        cards = {n["id"]: n for layer in columns for n in layer}
        self.assertFalse(returns)
        self.assertEqual(cards["check-1"]["data_inputs"], ["task-1", "task-2"])
        self.assertEqual(cards["task-3"]["depends_on"], ["check-1"])
        self.assertEqual(cards["task-3"]["data_inputs"], ["task-2"])

    def test_global_and_repeated_supplements_keep_separate_assessments(self):
        tasks = make_tasks([[], []])
        state = dict(tasks=tasks, path_step="check-3", reviews=[
            dict(id="check-1", batch=[1, 2], followup=True, added_refs=[7]),
            dict(id="check-2", followup=True, target=2, new_refs=[3], reopened_refs=[3]),
            dict(id="check-3")])
        columns, returns = dependency_view(execution_path(dict(status="运行中", workflow=state)))
        self.assertFalse(returns)
        cards = {n["id"]: n for layer in columns for n in layer}
        self.assertEqual(cards["extra-1"]["input_text"], "新增 1 段 · 重读 0 段")
        self.assertEqual(cards["extra-2"]["input_text"], "新增 0 段 · 重读 1 段")
        self.assertEqual(cards["extra-2"]["status"], "已完成")
        self.assertEqual(cards["check-3"]["depends_on"], ["extra-2"])

    def plan(self, tasks):
        state = {}
        plan_node({}, state=state, run=dict(question="ACE", history=""), publish=lambda _: None,
                  emit=lambda *a: None, call=lambda *_: json.dumps(dict(tasks=tasks)))
        return state["tasks"]

    def test_typed_inputs_remove_order_and_context_only(self):
        tasks = make_tasks([[], [1], [1, 2], [2, 3]])
        for kind in ("context", "order", "required", "unknown"):
            tasks[2]["input_needs"] = [dict(task=1, kind="required", output="术语"),
                                       dict(task=2, kind=kind, output="方法步骤")]
            result = self.plan(tasks)
            if kind in ("context", "order"):
                self.assertEqual(task_layers(result), [[0], [1, 2], [3]])
                self.assertEqual(affected_tasks(result, 1), [1, 3])
            else:
                self.assertEqual(result[2]["depends_on"], [1, 2])
        tasks[2]["input_needs"] = [dict(task=2, kind="order", output="阅读次序")]
        self.assertEqual(self.plan(tasks)[2]["depends_on"], [1, 2])

    def test_dedup_remaps_dependencies_and_preserves_independent_checks(self):
        tasks = make_tasks([[], [], [1, 2], [3]])
        tasks[1] = dict(tasks[0])
        self.assertEqual([t["depends_on"] for t in self.plan(tasks)], [[], [1], [2]])
        tasks[1]["independent_check"] = True
        self.assertEqual(len(self.plan(tasks)), 4)

    def test_child_runs_before_unrelated_sibling_finishes(self):
        tasks = make_tasks([[], [], [1], [2, 3]])
        child = Event()
        seen = {}

        def answer(local, sources, config, key, theme, limit, emit, **kwargs):
            name = local["question"]
            seen[name] = {item["id"] for item in local["evidence"]}
            if name == "B":
                self.assertTrue(child.wait(3))
            elif name == "C":
                child.set()
            emit("checkpoint", local["evidence"] + [dict(id=name, text=name)])
            return "已完成", name

        with patch("lumileaf.research_agent.nodes.subtask.answer_question", side_effect=answer):
            subtask_node(dict(cursor=0), state=dict(tasks=tasks), run=dict(plan="", policy=dict(parallelism=2)),
                         limit=RunLimit(), publish=lambda _: None, emit=lambda *a: None, evidence=[],
                         sources=[], model_config={}, key="", theme="dark", model=None, academic=None, call=None)
        self.assertEqual(seen, {"A": set(), "B": set(), "C": {"A"}, "D": {"A", "B", "C"}})
        self.assertEqual([t["attempt"] for t in tasks], [1, 1, 1, 1])

    def repair(self, answer):
        tasks = make_tasks([[], [1], [1], [2, 3], [4]])
        for task in tasks:
            task.update(status="已完成", answer="旧【E1】", refs=[1], cited=[1])
        state = dict(goal="ACE", tasks=tasks, new_refs=[2], pending_revision=affected_tasks(tasks, 0),
                     reviews=[dict(id="check-1", target=1, added=1, followup=True, new_refs=[2])])
        events, snapshots = [], []
        revise_node({}, state=state, evidence=[dict(text="old"), dict(text="new")],
                    emit=lambda *event: events.append(event), call=answer,
                    publish=lambda _: snapshots.append(deepcopy(state)), run={})
        return state["reviews"][0], events, snapshots

    def test_unchanged_or_rejected_result_stops_propagation(self):
        for text in ("KEEP", "旧【E1】", "无出处", "无效【E9】"):
            review, _, _ = self.repair(lambda *a, **kw: text)
            self.assertEqual([r["task"] for r in review["revisions"]], [1])
            self.assertFalse(review["revisions"][0]["changed"])
            self.assertEqual(review["skipped_revisions"], [2, 3, 4, 5])

    def test_recheck_siblings_in_parallel_and_join_once(self):
        barrier = Barrier(2, timeout=3)

        def answer(system, prompt, *, send):
            name = prompt.split("任务：")[1][0]
            send("trace_model", name)
            if name in "BC":
                barrier.wait()
            if name == "D":
                self.assertIn("B【E2】", prompt)
                self.assertIn("C【E2】", prompt)
                return "KEEP"
            return name + "【E2】"

        review, events, snapshots = self.repair(answer)
        self.assertEqual(sorted(r["task"] for r in review["revisions"]), [1, 2, 3, 4])
        self.assertEqual(review["skipped_revisions"], [5])
        for n, name in enumerate("ABCD", 1):
            self.assertEqual(events[events.index(("trace_model", name))-1], ("trace_scope", f"revise-1-{n}"))
        snap = next(s for s in snapshots if s["active_revisions"] == [1, 2])
        path = execution_path(dict(status="运行中", workflow=snap))
        columns, returns = dependency_view(path)
        self.assertEqual([n["id"] for n in columns[2]], ["task-2", "task-3"])
        self.assertEqual([n["status"] for n in columns[2]], ["执行中", "执行中"])
        self.assertEqual(returns[0]["target_id"], "task-1")
        self.assertTrue(any(n["id"] == "revise-1-2" for row in path for n in row))
        self.assertFalse(any(n["id"].startswith("revise-") for row in columns for n in row))

    def test_batch_preview_preserves_parallel_layers_and_raw_task_dependencies(self):
        tasks = make_tasks([[], [], [1], [2], [3, 4]])
        state = dict(tasks=tasks, path_step="tasks", batch=[1, 2])
        layers = execution_path(dict(status="运行中", workflow=state))
        original = deepcopy(layers)
        columns, _ = dependency_view(layers)
        self.assertEqual(layers, original)
        self.assertEqual([[n["label"] for n in row] for row in columns],
                         [["P"], ["A", "B"], ["评"], ["C", "D"], ["E"], ["终"]])
        self.assertEqual([n["depends_on"] for n in columns[3]], [["check-1"], ["check-1"]])
        self.assertEqual(columns[4][0]["depends_on"], ["task-3", "task-4"])
        self.assertEqual(columns[5][0]["depends_on"], ["task-5"])
        self.assertEqual(layers[2][0]["depends_on"], ["task-1"])

    def test_four_siblings_share_one_visual_column(self):
        tasks = make_tasks([[], [], [], [], [1, 2, 3, 4]])
        path = execution_path(dict(status="运行中", workflow=dict(tasks=tasks, path_step="tasks")))
        self.assertEqual([len(layer) for layer in path[:3]], [1, 4, 1])
