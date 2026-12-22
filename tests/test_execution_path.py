"""Branch scheduling, attribution, interruption and evidence isolation."""
from copy import deepcopy
import json
from threading import Barrier, Event
from unittest import TestCase
from unittest.mock import Mock, patch

import httpx

from paperreader.research_agent.execution_path import execution_path, task_layers, trace_payload
from paperreader.research_agent.nodes.subtask import subtask_node
from paperreader.research_agent.operations import RunLimit
from paperreader.research_agent.service import execute_run, prepare_run
from paperreader.research_agent.workflow import execute


class ExecutionPathTests(TestCase):
    def setUp(self):
        self.tasks = [dict(title=name, question=name, query=name, status="待执行",
                           web=False, parallel=True, answer="", refs=[]) for name in ("alpha", "beta")]
        self.space = dict(id="space")
        self.config = {"model": "fake"}
        self.run = prepare_run(self.space, [], "question", self.config)
        self.run["workflow"].update(mode="research", goal="compare", tasks=self.tasks,
                                    phase="执行", path_step="tasks")

    def test_explicit_layers_only(self):
        tasks = [{"parallel": flag} for flag in (True, True, True, True, False, "true", True, True)]
        self.assertEqual(task_layers(tasks), [[0, 1, 2], [3], [4], [5], [6, 7]])
        self.assertEqual(task_layers([{}, {}]), [[0], [1]])
        self.assertEqual(execution_path({"workflow": {"tasks": self.tasks}}), [])
        layers = execution_path(self.run)
        self.assertEqual(layers[2][0]["depends_on"], ["task-1", "task-2"])

    def test_concurrent_local_citations_and_barrier(self):
        barrier = Barrier(2, timeout=3)
        committed = Event()
        events, evidence = [], []

        def answer(local, sources, config, key, theme, limit, emit, **kwargs):
            name = local["question"]
            self.assertEqual(local["evidence"], [])
            emit("checkpoint", [dict(id=name, text=name)])
            barrier.wait()
            if name == "alpha":
                self.assertTrue(committed.wait(3))
            emit("trace", name)
            return "已完成", name + "【E1】"

        def publish(_):
            if self.tasks[1]["status"] == "已完成":
                committed.set()

        with patch("paperreader.research_agent.nodes.subtask.answer_question", side_effect=answer):
            result = subtask_node({"cursor": 0}, state=self.run["workflow"], run=self.run,
                                  limit=RunLimit(), publish=publish, emit=lambda *args: events.append(args),
                                  evidence=evidence, sources=[], model_config=self.config, key="",
                                  theme="dark", model=None, academic=None, call=None)
        self.assertEqual(result["cursor"], 2)
        self.assertEqual([e["id"] for e in evidence], ["beta", "alpha"])
        self.assertEqual([t["answer"] for t in self.tasks], ["alpha【E2】", "beta【E1】"])
        self.assertEqual([t["refs"] for t in self.tasks], [[2], [1]])
        for i, name in enumerate(("alpha", "beta"), 1):
            self.assertEqual(events[events.index(("trace", name))-1], ("trace_scope", f"task-{i}"))

    def test_end_to_end_supplement_recheck_and_export(self):
        events = []
        documents = [dict(kind="text", id="doc", title="test", text="alpha beta\n" + "\n"*5 + "omega")]
        run = prepare_run(self.space, documents, "compare", self.config, paper_search=True)
        passes = []

        def model(config, key, messages, **kwargs):
            prompt = messages[0]["content"]
            if "判断用户当前的意图" in prompt:
                return '{"intent":"research","mode":"research","source":"library"}'
            if "制定研究计划" in prompt:
                return json.dumps(dict(goal="compare", tasks=self.tasks))
            if "评估关键主张" in prompt:
                passes.append(1)
                return '{"query":"omega"}' if len(passes) == 1 else "{}"
            return "研究结果【E1】"

        external = Mock(return_value=[])
        with patch("paperreader.research_agent.service.execute",
                   side_effect=lambda *args: execute(*args, model=model, academic=external)) as runner:
            execute_run(deepcopy(run), documents, self.config, "", "dark", RunLimit(),
                        lambda kind, event: events.append(event))
            runner.assert_called_once()
            external.assert_not_called()
        self.assertEqual(events[-1]["value"][0], "未发布")
        self.assertEqual([e["sequence"] for e in events], list(range(1, len(events)+1)))
        for event in events:
            if event["kind"] == "workflow":
                run["workflow"], run["evidence"] = event["value"]
            if event["kind"] == "trace":
                run.setdefault("trace_nodes", {})[str(len(run["trace"]))] = event["node_id"]
                run["trace"].append(["2026-12-16T00:00:00", event["value"]])
        run["status"] = events[-1]["value"][0]
        payload = trace_payload(run)
        ids = [n["id"] for n in payload["nodes"]]
        self.assertEqual(ids, ["plan", "task-1", "task-2", "check-1", "extra-1", "check-2", "draft", "audit", "result"])
        self.assertEqual(set(ids) - {"result"}, {e["node_id"] for e in payload["events"]})
        self.assertIsNone(payload["publication"])
        self.assertEqual(payload["nodes"][-2]["status"], "未通过")
        self.assertEqual(payload["nodes"][3]["status"], "需补查")
        self.assertEqual(len(passes), 2)

    def test_timeout_retry_belongs_to_the_only_external_branch(self):
        self.run["paper_search"] = True
        self.tasks[1]["web"] = True
        external = Mock(side_effect=[httpx.TimeoutException("timeout"), []])
        events = []
        with patch("paperreader.research_agent.service.execute",
                   side_effect=lambda *args: execute(*args, model=lambda *args, **kwargs: "{}",
                                                      academic=external)):
            execute_run(self.run, [], self.config, "", "dark", RunLimit(),
                        lambda kind, event: events.append(event))
        self.assertEqual(external.call_count, 2)
        self.assertEqual([e["node_id"] for e in events
                          if e["kind"] == "trace" and "重试" in e["value"]], ["task-2"])
        self.assertEqual(events[-1]["value"][0], "未发布")

    def test_resume_pending_supplement_does_not_repeat_finished_work(self):
        for task in self.tasks:
            task.update(status="已完成", answer="已核对")
        self.run["workflow"].update(path_step="extra-1", followup_query="omega")
        resumed = prepare_run(self.space, [], "question", self.config, old=self.run)
        events = []
        execute(resumed, [], self.config, "", "dark", RunLimit(),
                lambda kind, value: events.append((kind, value)), model=lambda *args, **kw: "{}")
        messages = [message for kind, message in events if kind == "trace"]
        self.assertTrue(any(message.startswith("恢复评估") for message in messages))
        self.assertFalse(any(message.startswith("执行子任务") for message in messages))
        self.assertNotIn("followup_query", resumed["workflow"])

    def test_stop_and_resume_keeps_complete_sibling(self):
        self.tasks[0]["status"] = "已完成"
        self.tasks[1]["status"] = "执行中"
        self.run["status"] = "已中断"
        self.assertEqual(execution_path(self.run)[1][1]["status"], "已中断")
        resumed = prepare_run(self.space, [], "question", self.config, old=self.run)
        resumed["workflow"]["path_step"] = "tasks"
        nodes = execution_path(resumed)[1]
        self.assertEqual(nodes[0]["reused_from"], self.run["id"])
        self.assertEqual(nodes[0]["status"], "已复用")
        self.assertEqual(nodes[1]["status"], "待执行")
        self.assertNotEqual(self.run["id"], resumed["id"])
        self.assertEqual(self.run["status"], "已中断")
