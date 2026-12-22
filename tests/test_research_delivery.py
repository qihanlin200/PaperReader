"""Regression tests for user-directed delivery and model round trips."""
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

from paperreader.research_agent.delivery import expands_scope, delivery_for
from paperreader.research_agent.nodes.plan import plan_node
from paperreader.research_agent.operations import RunLimit
from paperreader.research_agent.revisions import patch_draft
from paperreader.research_agent.service import prepare_run, execute_run
from paperreader.research_agent.workflow import execute


class DeliveryTests(TestCase):
    def setUp(self):
        self.config = {"model": "offline"}
        self.source = dict(id="d", kind="text", title="ACE", text="ACE uses feedback.")
        self.events = []
        self.calls = []

    def run_turn(self, run, sources, replies):
        sequence = iter(replies)

        def model(config, key, messages, on_chunk, **kwargs):
            self.calls.append(messages)
            parts = next(sequence)
            for part in parts:
                on_chunk(part)
            return "".join(parts)

        with patch("paperreader.research_agent.service.execute",
                   side_effect=lambda *args: execute(*args, model=model)):
            execute_run(run, sources, self.config, "", "dark", RunLimit(),
                        lambda k, event: self.events.append((event["kind"], event["value"])))
        return self.events[-1][1]

    def test_single_call_chat_no_document_read_or_action_after_first_token(self):
        sources = [dict(id="p", kind="paper", path="ignored.pdf", title="论文")]
        space = dict(id="p", runs=[dict(id="r", status="已完成", question="什么是 ACE", answer="先看反馈。")])
        with patch.object(Path, "open", side_effect=AssertionError("unexpected file read")):
            run = prepare_run(space, sources, "再讲简单点", self.config, defer_versions=True,
                              policy=dict(max_model_calls=1), web_search=True, preferences="给例子")
        with patch("paperreader.research_agent.service.snapshot", side_effect=AssertionError("unexpected snapshot")):
            chunks = ["举例", "说明。", '@ACT {"action":"research"}']
            result = self.run_turn(run, sources, [chunks])
        self.assertEqual(result, ("已完成", "".join(chunks)))
        self.assertEqual([v for k, v in self.events if k == "chunk"], chunks)
        self.assertEqual(len(self.calls), 1)
        self.assertIn("给例子", self.calls[0][0]["content"])
        self.assertEqual(self.calls[0][-2]["content"], "先看反馈。")
        self.assertEqual(run["workflow"]["usage"]["model_calls"], 1)

    def test_actions_do_not_leak_into_stream(self):
        run = prepare_run(dict(id="p"), [], "换一个", self.config)
        parts = ["  @", "AC", "T ", '{"action":"clarify","question":"换哪一个？","options":["甲","乙"]}']
        self.assertEqual(self.run_turn(run, [], [parts])[0], "等待补充")
        self.assertEqual(run["workflow"]["ask_user"]["options"], ["甲", "乙"])
        self.assertNotIn("chunk", [k for k, v in self.events])
        invalid = prepare_run(dict(id="p"), [], "换一个", self.config)
        self.assertEqual(self.run_turn(invalid, [], [['@ACT {"action":"research"} trailing']])[0], "失败")
        self.assertNotIn("chunk", [k for k, v in self.events])

    def test_lookup_freezes_versions_before_reading(self):
        sources = [self.source]
        run = prepare_run(dict(id="p"), sources, "查 ACE 原文", self.config, defer_versions=True)
        result = self.run_turn(run, sources, [['@ACT {"action":"lookup","subject":"ACE"}'],
                                               ['{"source":"library","documents":[1]}'], ["反馈【E1】"]])
        self.assertEqual(result, ("已完成", "反馈【E1】"))
        self.assertEqual(len(self.calls), 3)
        events = [k for k, _ in self.events]
        self.assertLess(events.index("source_versions"), events.index("checkpoint"))
        version = run["scope"]["sources"][0]["source_version_id"]
        self.assertTrue(version)
        self.assertEqual(run["evidence"][0]["source_version_id"], version)

    def test_reject_unrequested_inventory_and_keep_explicit_survey(self):
        plan = dict(goal="建立18篇文献的角色图谱", goals=[dict(text="逐篇分析", verify="逐篇统计")],
                    tasks=[dict(title="逐篇梳理", question="核查每篇论文", goals=[1])])
        self.assertFalse(expands_scope(dict(question="请逐篇分析这18篇资料"), plan))
        self.assertTrue(expands_scope(dict(question="只从这18篇取材，无需逐篇分析"), plan))
        self.assertFalse(expands_scope(dict(question="继续", conversation=[
            dict(role="user", content="逐篇归纳这批资料")]), plan))
        focused = dict(delivery=dict(kind="decision", outcome="选出一个方案"),
                       tasks=[dict(title="权衡", question="有哪些限制？")])
        call = Mock(side_effect=[json.dumps(plan), json.dumps(focused)])
        state = {}
        plan_node({}, state=state, run=dict(question="ACE 适合我的项目吗？", history=""),
                  call=call, emit=Mock(), publish=Mock())
        self.assertEqual(len(state["tasks"]), 1)
        self.assertEqual(state["tasks"][0]["title"], "权衡")
        self.assertIn("推荐", state["contract"]["delivery"]["check"])
        self.assertEqual(state["decisions"][0]["action"], "reject_plan")
        self.assertIn("检查", delivery_for(dict(question="原因？"), dict(delivery=dict(kind="diagnosis")))["check"])

    def test_repeated_inventory_does_not_trigger_third_plan_or_drop_execution(self):
        run = dict(question="运行这个实现", history="")
        repeated = dict(goal="逐篇分析", tasks=[dict(title="逐篇取证", question="文献？", goals=[1])])
        first = dict(repeated, goals=[dict(text="运行代码", kind="execution", verify="日志")])
        call = Mock(side_effect=[json.dumps(first), json.dumps(repeated)])
        state = {}
        plan_node({}, state=state, run=run, publish=Mock(), emit=Mock(), call=call)
        self.assertEqual(call.call_count, 2)
        self.assertEqual(state["tasks"][0]["question"], run["question"])
        self.assertEqual(state["requirements"][0]["kind"], "execution")

    def test_explicit_local_scope_cannot_be_widened_by_model(self):
        run = prepare_run(dict(id="p"), [self.source], "只用本地查 ACE", self.config, web_search=True)
        result = self.run_turn(run, [self.source], [['{"source":"web"}'], ["结果【E1】"]])
        self.assertEqual(result, ("已完成", "结果【E1】"))
        self.assertFalse(run["web_search"])
        self.assertEqual(len(self.calls), 2)

    def test_implementation_to_publication_without_postprocessing_calls(self):
        run = prepare_run(dict(id="p"), [self.source], "如何实现上下文自进化", self.config,
                          force_research=True, policy=dict(max_model_calls=6))
        plan = dict(delivery=dict(kind="implementation", outcome="做出可验证的原型"),
                    goals=[dict(text="更新并检验", verify="有例子", kind="implementation")],
                    tasks=[dict(title="查机制", question="ACE", goals=[1])])
        answer = "## 最小实现\n把反馈写成候选规则【E1】，回放失败则保留旧版本。"
        replies = [[json.dumps(obj) if isinstance(obj, dict) else obj] for obj in [
            dict(source="library", compare=False, subject="基于所给 18 篇论文进行研究"),
            plan, "反馈【E1】", dict(claims=[dict(task=1, claim="反馈", refs=[1], support="直接支持")]),
            answer, dict(verdict="PASS", covers_request=True, checks=[dict(goal=1, status="met", blocks=["B1"])])]]
        self.assertEqual(self.run_turn(run, [self.source], replies), ("已完成", answer))
        self.assertEqual(run["workflow"]["subject"], run["question"])
        self.assertEqual(len(self.calls), 6)
        self.assertIn("最小方案", self.calls[4][0]["content"])
        self.assertEqual(json.loads(self.calls[5][-1]["content"])["contract"]["delivery"]["kind"], "implementation")
        self.assertEqual(run["workflow"]["mindmap"]["branches"][0]["label"], "最小实现")
        self.assertTrue(next(v for k, v in self.events if k == "answer_layout"))
        self.assertNotIn("full_mindmap", [k for k, v in self.events])
        self.assertEqual(run["workflow"]["publication"]["verdict"], "PASS")

    def test_revision_only_sends_local_context_and_shared_citations(self):
        state = dict(contract={}, draft_blocks=["一【E1】", "二", "修改【E1】", "四", "无关内容"],
                     issue_ledger=[dict(id="I01", block=3, status="待修订")])
        call = Mock(return_value='{"patches":[{"block":"B3","text":"更正【E1】"}]}')
        result = patch_draft(state, "原文", {1}, call)
        self.assertEqual(result, "一【E1】\n\n二\n\n更正【E1】\n\n四\n\n无关内容")
        self.assertEqual(set(json.loads(call.call_args.args[1])["blocks"]), {"B1", "B2", "B3", "B4"})
