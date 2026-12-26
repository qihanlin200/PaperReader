"""Offline acceptance tests for the V3 decision and publication boundaries."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from lumileaf.research_agent import agent_skills, capabilities
from lumileaf.research_agent.decisions import valid_plan
from lumileaf.research_agent.execution_path import dependency_view, execution_path, trace_payload
from lumileaf.research_agent.interactions import receive, snapshot_question, quick_reply, accept_reply
from lumileaf.research_agent.nodes.review import validate
from lumileaf.research_agent.operations import RunLimit
from lumileaf.research_agent.policy import Allowance, Exhausted, read_policy, resolve
from lumileaf.research_agent.presentation import REPORT_VOICE
from lumileaf.research_agent.service import prepare_run, execute_run
from lumileaf.research_agent.storage import ResearchStore, session_history
from lumileaf.research_agent.workflow import execute
from lumileaf.services.analysis import AnalysisStopped
from lumileaf.services.persona import assistant_name


class ResearchLoopTests(unittest.TestCase):
    def setUp(self):
        self.space = {"id": "p", "runs": []}
        self.sources = [dict(id="a", kind="text", title="Document", text="alpha result and limitations")]
        self.config = {"model": "fake"}
        self.run = prepare_run(self.space, self.sources, "教我实现 alpha", self.config,
                               paper_search=True, history="private conversation")
        self.limit = RunLimit()
        self.events, self.calls, self.audits = [], [], []
        self.external = Mock(return_value=[])
        self.intent = dict(action="research", subject="alpha")
        self.scope = dict(source="mixed")
        self.plan = dict(goal="解释机制与落地", goals=[
            dict(text="原理", verify="核对机制", kind="mechanism"),
            dict(text="落地", verify="核对调用", kind="implementation")],
            tasks=[dict(title="核对 alpha", question="alpha", query="alpha",
                        goals=[1, 2], depends_on=[], web=True)])
        self.check = dict(verdict="PASS", covers_request=True, checks=[
            dict(goal=i, status="met", refs=[1]) for i in (1, 2)])
        self.drafts = ["原理【E1】\n\n接入【E1】"]
        self.evaluations = []
        self.verdicts = []
        self.local = "LOCAL_SUFFICIENT\n原文足够"

    def model(self, config, key, messages, **kwargs):
        system, user = [m["content"] for m in messages]
        self.calls.append((system, user))
        if "判断用户当前的意图" in system:
            return json.dumps(self.intent)
        if "仅定位用户" in system:
            return json.dumps(self.scope)
        if "制定研究计划" in system:
            return json.dumps(self.plan)
        if "根据本地摘录给出初步判断" in system:
            return self.local
        if "你是研究与通用对话助手" in system:
            return "finding【E1】"
        if "评估关键主张" in system:
            if self.evaluations:
                return json.dumps(self.evaluations.pop(0))
            return json.dumps(dict(claims=[dict(task=1, claim="alpha", refs=[1], support="直接支持")]))
        if "综合子任务" in system:
            kwargs["on_chunk"]("secret draft")
            return self.drafts.pop(0)
        if "独立审查最终草稿" in system:
            self.audits.append(json.loads(user))
            result = self.verdicts.pop(0) if self.verdicts else self.check
            if isinstance(result, Exception):
                raise result
            return json.dumps(result)
        if "仅补正独立审查" in system:
            return json.dumps(getattr(self, "repair", {}))
        return "{}"

    def execute(self, theme="dark"):
        return execute(self.run, self.sources, self.config, "", theme, self.limit,
                       lambda k, v: self.events.append((k, v)), model=self.model, academic=self.external)

    def test_theme_stops_when_conversation_routes_to_research(self):
        self.assertEqual(self.execute("cat")[0], "已完成")
        self.assertIn(assistant_name("cat"), self.calls[0][0])
        self.assertIn("仅定位用户", self.calls[1][0])
        self.assertTrue(any("根据本地摘录给出初步判断" in s for s, _ in self.calls))
        for system, _ in self.calls[1:]:
            self.assertNotIn(assistant_name("cat"), system)
            self.assertNotIn("本喵大人", system)

    def test_forced_research_draft_and_edit_are_identical_across_themes(self):
        # The opening from R07 may legitimately be in an earlier conversation.
        opening = "老夫刚打了个盹，梦里见人把“代码检索不用向量”的告示，贴到了所有记忆库门口。"
        requests = []
        for theme in ("dark", "naruto", "cat"):
            with self.subTest(theme=theme):
                self.calls.clear()
                self.limit = RunLimit()
                self.run = prepare_run(self.space, self.sources, "解释 alpha", self.config,
                                       history=opening, force_research=True, preferences="先给出例子")
                self.verdicts = [dict(verdict="REWORK", issues=[
                    dict(block=2, goal=2, reason="步骤顺序错误", suggestion="回读 E1")])]
                self.drafts = ["原理【E1】\n\n有误【E1】", json.dumps(dict(replacements=["接入【E1】"]))]
                self.assertEqual(self.execute(theme), ("已完成", "原理【E1】\n\n接入【E1】"))
                self.assertIn(opening, self.calls[0][1])
                for system, _ in self.calls:
                    self.assertNotIn(assistant_name(theme), system)
                authors = [(s, u) for s, u in self.calls if "综合子任务" in s]
                self.assertEqual(len(authors), 2)
                self.assertIn("先给出例子", authors[0][0])
                for system, prompt in authors:
                    self.assertIn(REPORT_VOICE, system)
                    self.assertNotIn(opening, prompt)
                requests.append(authors)
        self.assertEqual(requests[0], requests[1])
        self.assertEqual(requests[0], requests[2])

    def test_report_introduction_and_headings_are_reviewed_and_revised(self):
        self.plan["delivery"] = dict(kind="implementation", outcome="实现 alpha")
        self.drafts = ["下面是步骤。\n\n## 接下来怎么做\n\n接入【E1】",
                       json.dumps(dict(replacements=["alpha 通过索引定位文档【E1】。", "## 文档索引的构建与检索"]))]
        self.verdicts = [dict(verdict="REWORK", issues=[
            dict(block=1, goal=1, reason="缺少结论", suggestion="说明 alpha 的作用机制"),
            dict(block=2, goal=2, reason="标题没有概括本节", suggestion="提炼实现机制")])]
        self.assertEqual(self.execute(), ("已完成", "alpha 通过索引定位文档【E1】。\n\n## 文档索引的构建与检索\n\n接入【E1】"))
        draft, edit = [s for s, _ in self.calls if "综合子任务" in s]
        for prompt in (draft, edit):
            self.assertIn("首句点明原问的研究对象", prompt)
            self.assertIn("小标题从本节正文提炼", prompt)
        self.assertIn("通过什么核心机制", draft)
        self.assertIn("保留 Markdown 层级", edit)
        audit = next(s for s, _ in self.calls if "独立审查最终草稿" in s)
        self.assertIn("只读原问和首段", audit)
        self.assertIn("对照各节正文检查小标题", audit)

    def test_large_skill_only_reaches_coordinator_with_relevant_reference(self):
        key = "method.creator"
        config = {"custom": {}, "layers": {"global": {key: {"enabled": True, "preferred": True}}}}
        self.limit.capabilities = capabilities.runtime_settings(config, "p")
        self.run["policy"] = capabilities.authorize_run(
            self.limit.capabilities, resolve(), self.sources, True, False, self.fail)
        self.run["question"] = "教我实现 alpha 技能，设计评分规则"
        self.scope["domain_skills"] = [key]
        self.assertEqual(self.execute()[0], "已完成")
        body = agent_skills.read(capabilities.method_folder(key)).body
        self.assertGreater(len(body.encode()), 16384)
        for stage in ("制定研究计划", "综合子任务"):
            prompt = next(s for s, _ in self.calls if stage in s)
            self.assertIn(body, prompt)
            self.assertIn("[agents/grader.md]", prompt)
        worker, evidence = next((s, u) for s, u in self.calls if "你是研究与通用对话助手" in s)
        self.assertIn(capabilities.CATALOG[key].steps.split("|")[0], worker)
        self.assertIn("alpha result and limitations", evidence)
        self.assertNotIn("[agents/grader.md]", worker)
        self.assertEqual(sum(body in s for s, _ in self.calls), 2)
        self.external.assert_not_called()

    def test_reviewed_delivery_no_private_history_or_unnecessary_search(self):
        expected = self.drafts[0]
        self.assertEqual(self.execute(), ("已完成", expected))
        state = self.run["workflow"]
        self.assertEqual(state["publication"]["verdict"], "PASS")
        self.assertEqual(len(self.audits[0]["goals"]), 2)
        self.assertEqual(state["usage"]["model_calls"], len(self.calls))
        self.assertEqual(state["tasks"][0]["owner"], "主 Agent")
        self.assertNotIn("private conversation", json.dumps(self.audits))
        worker = next(u for s, u in self.calls if "你是研究与通用对话助手" in s)
        self.assertNotIn("private conversation", worker)
        self.external.assert_not_called()
        self.assertNotIn("chunk", [k for k, _ in self.events])
        self.assertNotIn("secret draft", json.dumps(trace_payload(self.run)))

    def test_forced_research_runs_to_publication_with_merged_search_policy(self):
        self.run = prepare_run(self.space, self.sources, "解释 alpha", self.config, force_research=True,
                               paper_search=True, web_search=True, policy={"tools": ["library", "crossref"]})
        self.intent = dict(action="chat")
        self.scope["subject"] = "alpha 机制"
        self.assertEqual(self.execute()[0], "已完成")
        self.assertIn("仅定位用户", self.calls[0][0])
        self.assertEqual(self.audits[0]["subject"], "alpha 机制")
        self.assertTrue(self.run["paper_search"])
        self.assertFalse(self.run["web_search"])
        self.assertEqual(self.run["workflow"]["publication"]["verdict"], "PASS")
        retry = prepare_run(self.space, self.sources, "解释 alpha", self.config, old=self.run)
        self.assertTrue(retry["force_research"])

    def test_followup_research_resolves_context_without_copying_turns_to_workers(self):
        self.space["runs"].append(dict(id="last", status="已完成", question="先讨论 alpha",
                                       answer="private conversation"))
        self.run = prepare_run(self.space, self.sources, "按刚才的方向查证", self.config)
        self.intent["subject"] = "alpha 的原理和接入"
        self.check["checks"][0]["refs"] = ["E1"]
        calls = []

        def record(config, key, messages, **kwargs):
            calls.append(messages)
            return self.model(config, key, [messages[0], messages[-1]], **kwargs)

        status, _ = execute(self.run, self.sources, self.config, "", "dark", self.limit,
                            lambda *_: None, model=record, academic=self.external)
        self.assertEqual(status, "已完成")
        for messages in calls[:3]:
            self.assertIn("private conversation", str(messages))
        self.assertNotIn("private conversation", str(calls[3:]))
        self.assertIn("alpha 的原理和接入", calls[2][-1]["content"])
        self.assertEqual(self.audits[0]["subject"], "alpha 的原理和接入")

    def test_rework_only_repeats_author(self):
        self.verdicts = [dict(verdict="REWORK", reason="补上接入步骤")]
        self.drafts.insert(0, "有遗漏【E1】")
        self.assertEqual(self.execute()[0], "已完成")
        self.assertEqual(len(self.audits), 1)
        self.assertEqual(sum("综合子任务" in s for s, _ in self.calls), 2)
        self.assertEqual(self.run["workflow"]["publication"]["verdict"], "REVISED")
        self.assertEqual(sum("制定研究计划" in s for s, _ in self.calls), 1)
        self.assertEqual(self.run["workflow"]["revision_count"], 1)
        self.assertEqual(trace_payload(self.run)["transitions"][-4:], [
            dict(target="draft", sources=["check-1"]), dict(target="audit", sources=["draft"]),
            dict(target="draft", sources=["audit"]), dict(target="result", sources=["draft"])])
        # Validate the live snapshots too. A completed run alone cannot prove
        # which arrow animated while the author was revising.
        steps = []
        for kind, data in self.events:
            if kind != "workflow" or data[0].get("path_step") not in ("draft", "audit", "result"):
                continue
            state = data[0]
            cards, returns = dependency_view(execution_path(dict(self.run, workflow=state)))
            node = next(n for row in cards for n in row if n["id"] == state["path_step"])
            step = node["id"], node["entered_from"], len(returns)
            if not steps or steps[-1] != step:
                steps.append(step)
        self.assertEqual(steps, [("draft", ["check-1"], 0), ("audit", ["draft"], 0),
                                 ("draft", ["audit"], 1), ("result", ["draft"], 1)])

    def test_disabled_edit_and_legacy_limit_preserve_one_review_per_run(self):
        for cap in (0, 1, 2, 10):
            with self.subTest(cap=cap):
                run = prepare_run(self.space, self.sources, "教我实现 alpha", self.config,
                                  paper_search=True, history="private conversation", policy=dict(max_revisions=cap))
                self.run, self.limit = run, RunLimit()
                self.verdicts = [dict(verdict="REWORK", reason="初稿缺少依据")]
                self.drafts = ["旧稿【E1】", "改稿【E1】"]
                self.assertEqual(self.execute()[0], "已完成" if cap else "未发布")
                state = run["workflow"]
                self.assertEqual(run["policy"]["max_revisions"], min(cap, 1))
                self.assertEqual(len(state["final_reviews"]), 1)
                self.assertEqual(len(state.get("revision_history", [])), min(cap, 1))
                self.assertEqual(len(self.drafts), 0 if cap else 1)
                resumed = prepare_run(self.space, self.sources, run["question"], self.config, old=run,
                                      paper_search=True, history="private conversation")
                for key in ("path_transitions", "revision_count", "final_reviews", "revision_history"):
                    self.assertNotIn(key, resumed["workflow"])

    def test_review_patches_only_flagged_block_and_preserves_contract(self):
        self.verdicts = [dict(verdict="REWORK", issues=[
            dict(block=2, goal=2, reason="步骤顺序错误", suggestion="回读 E1")])]
        self.drafts = ["保留内容【E1】\n\n有误【E1】",
                       json.dumps(dict(patches=[dict(block=2, text="已修正【E1】")]))]
        status, answer = self.execute()
        self.assertEqual((status, answer), ("已完成", "保留内容【E1】\n\n已修正【E1】"))
        edit, = [json.loads(u) for s, u in self.calls if "局部修订" in s]
        self.assertEqual(edit["contract"]["request"], self.run["question"])
        self.assertEqual(edit["editable"], ["B2"])
        self.assertEqual(len(self.audits), 1)
        self.assertEqual(self.run["workflow"]["issue_ledger"][0]["status"], "已修改，未复审")

    def test_repeated_issue_is_consolidated_and_revised_output_is_labeled(self):
        from lumileaf.research_agent.outcome import outcome_sections
        self.verdicts = [dict(verdict="REWORK", issues=[dict(block=2, goal=2, reason="顺序错误")]*2),
                         dict(verdict="REWORK", issues=[dict(id="I01", block=2, goal=2,
                                                              reason="执行次序颠倒", suggestion="核对原文")])]
        self.drafts.append(json.dumps(dict(patches=[dict(block=2, text="改后仍有误【E1】")])))
        status, answer = self.execute()
        self.assertEqual(status, "已完成")
        self.assertEqual(len(self.verdicts), 1)
        self.assertEqual(self.run["workflow"]["revision_count"], 1)
        ledger = self.run["workflow"]["issue_ledger"]
        self.assertEqual([i["rounds"] for i in ledger], [[1]])
        sections = outcome_sections(dict(self.run, status=status, answer=answer))
        self.assertTrue(any("未复审" in s["title"] and s["area"] == "answer" for s in sections))
        self.assertNotIn("已核实结论", str(sections))

    def test_reject_edit_outside_review_scope(self):
        self.verdicts = [dict(verdict="REWORK", issues=[dict(block=1, goal=1, reason="数字错误")])]
        self.drafts.append(json.dumps(dict(patches=[dict(block=2, text="越界【E1】")])))
        status, answer = self.execute()
        self.assertEqual(status, "未发布")
        self.assertIn("保留原稿", answer)
        self.assertEqual(self.run["workflow"]["draft_blocks"], ["原理【E1】", "接入【E1】"])

    def test_limited_only_approved_text_reaches_maps(self):
        self.check.update(verdict="LIMITED", covers_request=False, approved_blocks=[1])
        self.check["checks"][1].update(status="missing", refs=[])
        status, answer = self.execute()
        self.assertEqual(status, "部分完成")
        self.assertNotIn("接入", answer)
        self.assertIn("原理【E1】", answer)
        self.assertEqual(self.run["workflow"]["gap"], "落地")
        self.assertFalse(any("接入【E1】" in u for s, u in self.calls if "脑图" in s))

    def test_limited_cannot_approve_a_block_still_in_dispute(self):
        self.check.update(verdict="LIMITED", covers_request=False, approved_blocks=[1],
                          issues=[dict(block=1, goal=1, reason="原理存疑")], resolved=["I01"])
        self.check["checks"][1].update(status="missing", refs=[])
        status, _ = self.execute()
        self.assertEqual(status, "未发布")
        self.assertNotIn("publication", self.run["workflow"])

    def test_failed_review_cannot_publish_or_stream(self):
        self.verdicts = [ValueError("review went offline")]
        status, message = self.execute()
        self.assertEqual(status, "未发布")
        self.assertNotIn("原理【E1】", message)
        self.assertNotIn("publication", self.run["workflow"])
        self.assertFalse({"answer_layout", "chunk", "full_mindmap"} & {k for k, _ in self.events})

    def test_pass_does_not_override_omissions_or_unread_evidence(self):
        goals = [dict(id=1), dict(id=2)]
        for mutate in ("missing", "unread", "uncovered", "duplicate", "conflict"):
            case = deepcopy(self.check)
            if mutate == "missing":
                case["checks"].pop()
            elif mutate == "unread":
                case["checks"][0]["refs"] = [99]
            elif mutate == "duplicate":
                case["checks"].append(case["checks"][0])
            elif mutate == "uncovered":
                case["covers_request"] = False
            self.assertIsNone(validate(case, goals, ["alpha【E1】"], {1}, [1] if mutate == "conflict" else []))

    def test_legacy_partition_requires_separate_conflict_check_without_rewriting(self):
        from lumileaf.research_agent.evidence_context import quality_text
        from lumileaf.research_agent.outcome import outcome_sections
        self.evaluations = [dict(claims=[dict(task=1, claim="上下游表述冲突", refs=[1], support="冲突")])]
        self.check.update(approved_blocks=[1, 2])
        self.check["checks"][1]["refs"] = [2]
        self.check.update(resolutions=[dict(id="C01", blocks=["B2"], reason="按 E1 限定范围")])
        expected = self.drafts[0]
        status, answer = self.execute()
        self.assertEqual((status, answer), ("已完成", expected))
        state = self.run["workflow"]
        audit = state["final_reviews"][0]
        self.assertNotIn("corrected", audit)
        self.assertEqual(audit["normalized"], "完整段落分组")
        self.assertEqual(audit["checks"][1]["refs"], [1])
        self.assertEqual(audit["checks"][1]["blocks"], ["B2"])
        self.assertEqual(self.audits[0]["conflicts"][0]["id"], "C01")
        self.assertFalse(state["conflicts"])
        self.assertEqual(state["issue_ledger"][0]["status"], "已解决")
        self.assertIn("2/2 项验收目标已满足", quality_text(state))
        self.assertEqual(state.get("revision_count", 0), 0)
        self.assertEqual(sum("仅补正独立审查" in s for s, u in self.calls), 0)
        report = outcome_sections(dict(self.run, status=status, answer=answer))
        self.assertIn("C01 · 已核对", str(report))
        self.assertNotIn("不宜采信", str(report))

    def test_pass_never_closes_an_unresolved_conflict_by_itself(self):
        self.evaluations = [dict(claims=[dict(task=1, claim="冲突", refs=[1], support="冲突")])]
        self.check["resolutions"] = []
        status, _ = self.execute()
        state = self.run["workflow"]
        self.assertEqual(status, "未发布")
        self.assertEqual(state["final_reviews"][0]["failure"], "内容核验")
        self.assertEqual(state["issue_ledger"][0]["status"], "待核对")
        self.assertFalse(any("仅补正独立审查" in s for s, u in self.calls))

    def test_resolution_must_reference_a_related_visible_source_and_approved_block(self):
        goals = [dict(id=1), dict(id=2)]
        blocks = ["A【E1】", "B【E2】"]
        self.check["checks"] = [dict(goal=i, status="met", blocks=[f"B{i}"]) for i in (1, 2)]
        conflict = dict(id="C01", refs=[2])
        for key, block, reason in (("C01", "B1", "无关"), ("C01", "E2", "混用"),
                                   ("C02", "B2", "未知"), ("C01", "B2", "")):
            self.check["resolutions"] = [dict(id=key, blocks=[block], reason=reason)]
            self.assertIsNone(validate(self.check, goals, blocks, {1, 2}, [conflict]))
        self.check["resolutions"] = [dict(id="C01", blocks=["B2"], reason="核对了 E2")]
        self.assertIsNone(validate(self.check, goals, blocks, {1, 2}, [dict(conflict, refs=[2, 3])]))
        self.assertIsNotNone(validate(self.check, goals, blocks, {1, 2}, [conflict]))

    def test_invalid_mapping_does_not_dispatch_another_review(self):
        self.check["checks"] = [dict(goal=i, status="met", blocks=[f"E{i}"]) for i in (1, 2)]
        self.assertEqual(self.execute()[0], "未发布")
        self.assertEqual(self.audits[0]["citations"], {"B1": ["E1"], "B2": ["E1"]})
        self.assertNotIn("publication", self.run["workflow"])
        self.assertFalse(any("仅补正独立审查" in s for s, _ in self.calls))
        self.assertEqual(len(self.audits), 1)

    def test_review_form_binds_revisions_and_inputs_without_copying_ids(self):
        self.verdicts = [dict(verdict="REWORK", issues=[dict(block="2", goal=2, reason="改正步骤")])]
        self.drafts.append(json.dumps(dict(replacements=["修订后的步骤【E1】"])))
        self.check = dict(verdict="PASS", covers_request=True, coverage=[[1], ["2"]])
        self.assertEqual(self.execute(), ("已完成", "原理【E1】\n\n修订后的步骤【E1】"))
        self.assertEqual(self.audits[-1]["form"], dict(verdict=None, covers_request=None, coverage=[[], []]))
        state = self.run["workflow"]
        self.assertEqual(state["revision_history"][0]["blocks"], [2])
        self.assertEqual(state["issue_ledger"][0]["status"], "已修改，未复审")
        audit, = state["final_reviews"]
        self.assertEqual(audit["verdict"], "REWORK")
        self.assertNotIn("checks", audit)
        self.assertEqual(state["publication"]["verdict"], "REVISED")

    def test_invalid_form_is_rejected_without_metadata_call(self):
        self.check = dict(verdict="PASS", covers_request=True, coverage=[[1], ["E2"]])
        self.assertEqual(self.execute()[0], "未发布")
        self.assertFalse(any("仅补正独立审查" in s for s, _ in self.calls))
        self.assertNotIn("publication", self.run["workflow"])

    def test_form_conflict_uses_local_id_and_requires_related_sources(self):
        self.evaluations = [dict(claims=[dict(task=1, claim="口径冲突", refs=[1], support="冲突")])]
        self.check = dict(verdict="PASS", covers_request=True, coverage=[[1], [2]],
                          conflict_checks=[dict(blocks=["2"], reason="已限定范围")])
        self.assertEqual(self.execute()[0], "已完成")
        self.assertEqual(self.audits[0]["form"]["conflict_checks"], [None])
        audit = self.run["workflow"]["final_reviews"][-1]
        self.assertEqual(audit["resolutions"]["C01"]["refs"], [1])
        self.assertNotIn("correction", audit)

    def test_form_limited_approval_is_not_expanded(self):
        self.check = dict(verdict="LIMITED", covers_request=False, approved_blocks=["1"], coverage=[[1], []])
        status, text = self.execute()
        self.assertEqual(status, "部分完成")
        self.assertNotIn("接入", text)
        self.assertEqual(self.run["workflow"]["requirements"][1]["status"], "缺证")

    def test_incomplete_form_never_silently_shifts_goal_positions(self):
        self.check = dict(verdict="PASS", covers_request=True, coverage=[[2]])
        self.assertEqual(self.execute()[0], "未发布")
        state = self.run["workflow"]
        self.assertNotIn("publication", state)
        self.assertIn("2 项", state["withheld"])
        self.assertEqual(state["draft"], "原理【E1】\n\n接入【E1】")

    def test_mapping_repair_cannot_turn_an_edit_into_a_conflict(self):
        self.verdicts = [dict(verdict="REWORK", issues=[dict(block="B2", goal=2, reason="范围过宽")])]
        self.drafts.append(json.dumps(dict(patches=[dict(block="B2", text="修正范围【E1】")])))
        self.check.update(checks=[dict(goal=1, status="met", blocks=["B1"]),
                                  dict(goal=2, status="met", blocks=["E2"])], resolved=["I01"], resolutions=[])
        self.repair = dict(mapping=[dict(goal=1, blocks=["B1"]), dict(goal=2, blocks=["2"])],
                           resolutions=[dict(id="I01", blocks=["B2"], reason="已修正")])
        self.assertEqual(self.execute(), ("已完成", "原理【E1】\n\n修正范围【E1】"))
        state = self.run["workflow"]
        self.assertEqual(len(state["final_reviews"]), 1)
        self.assertNotIn("corrected", state["final_reviews"][0])
        self.assertEqual(state["issue_ledger"][0]["status"], "已修改，未复审")
        self.assertFalse(any("仅补正独立审查" in s for s, _ in self.calls))

    def test_only_registered_conflicts_can_be_closed(self):
        goals = [dict(id=1), dict(id=2)]
        entry = dict(id="I01", blocks=["B1"], reason="已修正")
        self.check.update(resolved=["I01"], resolutions=[entry])
        args = self.check, goals, ["原理【E1】", "步骤【E1】"], {1}
        self.assertIsNotNone(validate(*args, []))
        conflict = [dict(id="C01", refs=[1])]
        self.assertIsNone(validate(*args, conflict))
        self.check["resolutions"] = [dict(entry, id="C01")] * 2
        self.assertIsNone(validate(*args, conflict))

    def test_full_delivery_cannot_expand_explicit_approval_or_skip_a_goal(self):
        self.check["approved_blocks"] = ["B1"]
        goals = [dict(id=1), dict(id=2)]
        self.assertIsNone(validate(self.check, goals, ["原理【E1】", "步骤【E1】"], {1}, []))
        self.check.pop("approved_blocks")
        self.check["checks"].pop()
        self.assertEqual(self.execute()[0], "未发布")
        self.assertFalse(any("仅补正独立审查" in s for s, u in self.calls))

    def test_metadata_repair_cannot_author_or_expand_scope(self):
        self.check["checks"][1]["refs"] = [99]
        self.repair = dict(verdict="PASS", approved_blocks=["B1", "B2"], text="替换正文",
                           mapping=[dict(goal=i, blocks=[f"B{i}"]) for i in (1, 2)])
        status, answer = self.execute()
        self.assertEqual(status, "未发布")
        self.assertNotIn("替换正文", answer)
        self.assertEqual(sum("仅补正独立审查" in s for s, u in self.calls), 0)
        self.assertEqual(execution_path(dict(self.run, status=status))[-2][0]["status"], "记录异常")
        self.assertNotIn("publication", self.run["workflow"])

    def test_bad_reference_can_only_leave_explicit_standalone_blocks(self):
        self.drafts = ["保留【E1】\n\n不应泄漏【E99】"]
        self.check["checks"] = [dict(goal=i, status="met", blocks=[f"B{i}"]) for i in (1, 2)]
        self.assertIsNone(validate(self.check, [dict(id=1), dict(id=2)], self.drafts[0].split("\n\n"), {1}, []))
        self.check["independent_blocks"] = ["B1"]
        status, answer = self.execute()
        self.assertEqual(status, "部分完成")
        self.assertIn("保留【E1】", answer)
        self.assertNotIn("不应泄漏", answer)
        self.assertFalse(any("不应泄漏" in u for s, u in self.calls if "脑图" in s))
        state = self.run["workflow"]
        self.assertEqual(state["final_reviews"][0]["excluded"], [2])
        self.assertEqual(state["requirements"][1]["status"], "缺证")
        self.assertEqual(state["publication"]["verdict"], "LIMITED")

    def test_revision_accepts_prefixed_block_numbers(self):
        self.verdicts = [dict(verdict="REWORK", issues=[dict(block="B2", goal=2, reason="范围过宽")])]
        self.drafts.append(json.dumps(dict(patches=[dict(block="B2", text="修正范围【E1】")])))
        self.assertEqual(self.execute(), ("已完成", "原理【E1】\n\n修正范围【E1】"))
        self.assertEqual(self.run["workflow"]["draft_blocks"][1], "修正范围【E1】")

    def test_late_scope_change_invalidates_pass_and_discards_layout(self):
        self.limit.current_scope = lambda: False
        status, _ = self.execute()
        self.assertEqual(status, "未发布")
        self.assertFalse({"publication", "mindmap", "approval"} & set(self.run["workflow"]))
        self.assertFalse({"answer_layout", "full_mindmap"} & {k for k, _ in self.events})

    def test_counterexample_is_triggered_after_review_and_runs_once(self):
        self.evaluations = [dict(query="limitations", gap="例外", target=1, action="counterexample")]
        self.execute()
        state = self.run["workflow"]
        self.assertEqual([t["attempt"] for t in state["tasks"]], [1, 1])
        self.assertEqual(state["plan_version"], 2)
        path = [n for layer in execution_path(self.run) for n in layer]
        self.assertEqual([n["id"] for n in path[:5]], ["plan", "task-1", "check-1", "task-2", "check-2"])
        self.assertEqual(path[3]["depends_on"], ["check-1"])

    def test_budget_blocks_before_dispatch(self):
        self.run["policy"]["max_model_calls"] = 1
        self.assertEqual(self.execute()[0], "达到调用上限")
        self.assertEqual(len(self.calls), 1)
        self.external.assert_not_called()

    def test_broken_plan_is_bounded(self):
        self.plan["tasks"][0]["goals"] = [1]
        self.assertFalse(valid_plan(self.plan, self.sources, 4))
        self.plan["tasks"][0].update(goals=[1, 2], depends_on=[1])
        self.assertEqual(self.execute()[0], "失败")
        self.assertEqual(sum("制定研究计划" in s for s, _ in self.calls), 3)
        self.external.assert_not_called()

    def test_clarification_only_when_requested(self):
        self.intent = dict(action="clarify", question="希望到哪一步？", options=["研究原理", "运行示例"])
        status, message = self.execute()
        self.assertEqual(status, "等待补充")
        self.assertIn("运行示例", message)
        self.assertEqual(len(self.calls), 1)

    def test_no_library_permission_is_not_an_empty_library(self):
        self.run["policy"]["tools"] = []
        self.run["question"] = "当前我的知识库有哪些资料？"
        self.assertIn("权限", self.execute()[1])
        self.assertFalse(self.calls)

    def test_execution_cannot_be_attested_by_a_read_only_worker(self):
        self.plan["goals"][1]["kind"] = "execution"
        self.assertEqual(self.execute()[0], "未发布")
        self.assertNotIn("publication", self.run["workflow"])

    def test_disallowed_skills_and_search_stay_disabled(self):
        self.scope.update(domain_skills=["medicine"])
        self.run["policy"].update(skills=[], tools=["library"])
        self.local = "need external results"
        self.assertEqual(self.execute()[0], "已完成")
        self.external.assert_not_called()
        self.assertEqual(self.run["domain_skill_ids"], [])
        self.assertNotIn("answer_layout", [k for k, _ in self.events])

    def test_finish_skips_new_investigations_and_still_reviews(self):
        self.plan["tasks"].append(dict(title="核对", question="alpha", query="alpha",
                                       goals=[1], depends_on=[1]))
        self.evaluations = [dict(query="limitations", gap="例外", target=1, action="counterexample")]
        def emit(kind, value):
            if kind == "workflow" and value[0].get("tasks") and value[0]["tasks"][0]["status"] == "已完成":
                self.limit.finish.set()
        execute(self.run, self.sources, self.config, "", "dark", self.limit, emit,
                model=self.model, academic=self.external)
        self.assertEqual([t["status"] for t in self.run["workflow"]["tasks"]], ["已完成", "未执行"])
        self.assertEqual(len(self.audits), 1)

    def test_worker_round_trip_has_tagged_events(self):
        def mock_execute(*args):
            return execute(*args, model=self.model, academic=self.external)
        with patch("lumileaf.research_agent.service.execute", side_effect=mock_execute):
            execute_run(self.run, self.sources, self.config, "", "dark", self.limit,
                        lambda _, v: self.events.append(v))
        self.assertEqual(self.events[-1]["value"][0], "已完成")
        self.assertEqual(self.events[-2]["value"][0]["publication"]["verdict"], "PASS")
        self.assertTrue(all(e["epoch"] == 1 and e["session_id"] == "default" for e in self.events))
        self.assertFalse(any(e["kind"] == "trace_model" for e in self.events))


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.space = dict(id="p", runs=[])
        self.run = prepare_run(self.space, [], "test", {})
        self.limit = RunLimit()
        self.limit.allowance = Allowance(resolve(), {})
        self.limit.reserve_review = True

    def test_policy_intersection_including_explicit_empty_and_invalid(self):
        from lumileaf.research_agent.policy import policy_guard
        with TemporaryDirectory() as root:
            path = Path(root) / "research-policy.json"
            path.write_text(json.dumps(dict(
                **{"global": dict(tools=["library", "web"], skills=["medicine"], max_searches=3)},
                projects=dict(p=dict(tools=["library", "crossref"], skills=[], max_searches=9)))))
            policy = read_policy(root, "p")
            self.assertEqual(policy["tools"], ["library"])
            self.assertEqual(policy["max_searches"], 3)
            self.assertEqual(policy["skills"], [])
            self.limit.authorized = policy_guard(root, "p", policy)
            self.limit.before_dispatch()
            path.write_text('{"global":{"tools":[]}}')
            with self.assertRaises(AnalysisStopped):
                self.limit.before_dispatch()
            self.assertTrue(self.limit.revoked)
            for malformed in ({"tools": ["unknown"]}, {"max_model_calls": True}, {"skills": "text"},
                              {"tools": None}, {"mcp": True}):
                with self.assertRaises(ValueError):
                    resolve(malformed)

    def test_sibling_cache_is_atomic_and_scoped(self):
        budget = Allowance(resolve(dict(max_searches=1)), {})
        def request():
            budget.charge("searches")
            return [dict(text="original")]

        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(lambda _: budget.search("X", ["web"], request), range(10)))
        results[0][0]["text"] = "changed"
        self.assertEqual(results[-1][0]["text"], "original")
        self.assertEqual(budget.snapshot()["searches"], 1)
        with self.assertRaises(Exhausted):
            budget.search("X", ["other"], request)

    def test_migration_titles_use_each_sessions_first_question(self):
        from lumileaf.research_agent.storage import ensure_session
        space = dict(sessions=[dict(id=str(i), name="默认会话") for i in range(3)],
                     runs=[dict(question="请问，怎么用 ACE？"), dict(session_id="1", question="如何评估？"),
                           dict(session_id="0", question="后续问题")])
        ensure_session(space)
        self.assertEqual([s["name"] for s in space["sessions"]], ["怎么用 ACE", "如何评估", "新会话"])

    def test_migration_history_and_handoff(self):
        with TemporaryDirectory() as root:
            path = Path(root) / "research-spaces.json"
            payload = json.dumps([dict(id="p", schema_version=2, runs=[
                dict(id="a", status="已完成", answer="original", question="Q", sources=["allowed"])])])
            path.write_text(payload)
            space = ResearchStore(path).load()[0]
            self.assertEqual(path.with_suffix(".v2.bak").read_text(), payload)
            self.assertEqual(space["runs"][0]["session_id"], "default")
            self.assertEqual(space["sessions"][0]["name"], "Q")
            self.assertEqual(session_history(space, space["runs"], set()), "")
            self.assertIn("original", session_history(space, space["runs"], {"allowed"}))
            space["sessions"].append(dict(id="b", name="新会话"))
            space["session_id"] = "b"
            self.assertEqual(session_history(space, space["runs"], {"allowed"}), "")
            with self.assertRaises(ValueError):
                prepare_run(space, [], "test", {}, old=space["runs"][0])
        run = self.run
        run["workflow"]["usage"] = dict(model_calls=4)
        self.space["runs"].append(run)
        resumed = prepare_run(self.space, [], "test", {}, old=run)
        self.assertEqual(resumed["epoch"], 2)
        self.assertEqual(resumed["usage_before"]["model_calls"], 4)
        self.space["runs"].append(resumed)
        with self.assertRaises(ValueError):
            prepare_run(self.space, [], "test", {}, old=run)

    def test_side_question_never_receives_unpublished_draft_or_overwrites_goal(self):
        self.run["workflow"].update(draft="not public", plan_version=2)
        self.run["evidence"] = [dict(level="原文", text="verified excerpt"), dict(level="题录", text="metadata")]
        message = receive(self.run, "什么是策略？", self.limit)
        snapshot = snapshot_question(self.run, message)
        self.assertNotIn("not public", str(snapshot))
        self.assertNotIn("metadata", str(snapshot))
        reply = quick_reply(snapshot, {}, "", self.limit, model=Mock(return_value="策略【E1】【E2】"))
        self.assertIn("【E1】", reply)
        self.assertNotIn("【E2】", reply)
        self.assertFalse(accept_reply(self.run, message["id"], 0, reply))
        self.assertTrue(accept_reply(self.run, message["id"], 1, reply))
        self.assertFalse(accept_reply(self.run, message["id"], 1, "duplicate"))
        self.assertEqual(self.run["workflow"]["plan_version"], 2)
        self.assertEqual(self.limit.allowance.snapshot()["model_calls"], 1)

    def test_explicit_controls_do_not_invoke_model(self):
        receive(self.run, "暂停研究", self.limit)
        self.assertTrue(self.limit.paused.is_set())
        self.assertIn("暂停", receive(self.run, "查看进度", self.limit)["reply"])
        receive(self.run, "继续研究", self.limit)
        self.assertFalse(self.limit.paused.is_set())
        receive(self.run, "结束并总结", self.limit)
        self.assertTrue(self.limit.finish.is_set())
        self.assertFalse(self.limit.stop.is_set())
        receive(self.run, "停止研究", self.limit)
        with self.assertRaises(AnalysisStopped):
            self.limit.check()
        self.assertEqual(self.limit.allowance.snapshot()["model_calls"], 0)
