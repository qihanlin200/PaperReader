"""Offline checks for request-specific inference and selective draft revisions."""
import json
from copy import deepcopy
from unittest import TestCase
from unittest.mock import Mock, patch

from lumileaf.research_agent import capabilities
from lumileaf.research_agent.nodes.summarize import writing_context
from lumileaf.research_agent.operations import RunLimit
from lumileaf.research_agent.revisions import issue_context, patch_draft, review_issues
from lumileaf.research_agent.service import prepare_run
from lumileaf.research_agent.workflow import execute, writing_config
from lumileaf.services.network import complete


FLASH = dict(model="deepseek-flash", endpoint="https://api.deepseek.com/v1")


class WritingTests(TestCase):
    def test_effort_is_scoped_and_preserves_user_options(self):
        state = dict(purpose="apply")
        for config in (dict(FLASH, endpoint="https://api.deepseek.com.example.com"),
                       dict(FLASH, model="custom"), dict(FLASH, thinking={"type": "disabled"}),
                       dict(FLASH, reasoning_effort="max")):
            self.assertIs(writing_config(config, state), config)
        for contested in (dict(conflicts=[{}]), dict(questions=[dict(status="冲突")])):
            self.assertIs(writing_config(FLASH, dict(state, **contested)), FLASH)
        self.assertIs(writing_config(FLASH, dict(purpose="paper_review"), audit=True), FLASH)
        self.assertEqual(writing_config(FLASH, state, audit=True)["reasoning_effort"], "low")
        self.assertNotIn("reasoning_effort", FLASH)

    def test_network_payload_only_uses_supported_effort(self):
        payloads = []
        async def respond(url, headers, payload, consume, cancel, request_id):
            payloads.append(payload)
            consume('data: {"choices":[{"delta":{"content":"ok"},"finish_reason":"stop"}]}')

        with patch("lumileaf.services.network.cancellable_stream", respond):
            for config in (writing_config(FLASH, dict(purpose="apply")), FLASH,
                           dict(FLASH, endpoint="https://example.com", reasoning_effort="low")):
                self.assertEqual(complete(config, "", [], lambda _:None, cancel=RunLimit()), "ok")
        self.assertEqual([p.get("reasoning_effort") for p in payloads], ["low", None, None])

    def test_report_uses_existing_method_steps_and_preserves_templates(self):
        method = capabilities.method_profile(capabilities.CATALOG["method.mem"])
        self.assertGreater(len(method.instructions["plan"]), len(method.instructions["report"]))
        self.assertIn("召回", method.instructions["report"])
        creator = capabilities.method_profile(capabilities.CATALOG["method.creator"])
        self.assertNotIn("report", creator.instructions)

    def test_context_deduplicates_but_preserves_explicit_focus_and_unknowns(self):
        state = dict(frame=dict(documents=["opaque-doc"], decision="排序"), focus="保留回滚",
                     subject="怎么更新", goal="怎么更新",
                     requirements=[dict(id=1, text="方案", kind="implementation", verify="可恢复")],
                     questions=[dict(id=1, goal=1, question="方案", version=7, required=True,
                                     unknown="没有重试上限", finding="细节【E2】")])
        original = deepcopy(state)
        body = writing_context(state, dict(question="怎么更新"), {1})
        self.assertEqual(state, original)
        self.assertEqual(body.count("怎么更新"), 1)
        self.assertEqual(body.count("方案"), 1)
        for field in ("没有重试上限", "保留回滚", "可恢复", "〔引用待验证〕"):
            self.assertIn(field, body)
        self.assertNotIn("opaque-doc", body)


class GroupedReviewTests(TestCase):
    def setUp(self):
        self.state = dict(purpose="apply", requirements=[], contract={}, final_reviews=[{}],
                          draft_blocks=["失败保留旧版本【E1】", "处理失败则删除旧版本", "未修改"])
        self.issue = dict(reason="失败语义不一致", block=2,
                          reuse=dict(source=1, old="删除旧版本", quote="保留旧版本"))

    def add_issue(self, issue):
        reason = review_issues(self.state, dict(issues=[issue]), self.state["draft_blocks"], {1})
        self.assertEqual(reason, "")

    def test_grouped_edit_uses_one_call_only_for_authorized_targets(self):
        self.add_issue(dict(self.issue, related_blocks=["B3"]))
        call = Mock(return_value=json.dumps(dict(replacements=["处理失败则保留旧版本", "保留旧版本"])))
        summary = patch_draft(self.state, "材料", {1}, call)
        self.assertTrue(summary.startswith("失败保留旧版本【E1】"))
        call.assert_called_once()
        data = json.loads(call.call_args.args[1])
        self.assertEqual(data["editable"], ["B2", "B3"])
        self.assertNotIn("history", data["issues"][0])
        self.assertTrue(self.state["issue_ledger"][0]["history"])
        self.assertEqual(self.state["revision_history"][0]["blocks"], [2, 3])

    def test_out_of_range_related_blocks_never_expand_scope(self):
        self.add_issue(dict(self.issue, related_blocks=[3, 99]))
        self.assertEqual([i["block"] for i in issue_context(self.state)], [2])

    def test_ambiguous_or_generated_text_falls_back_to_editor(self):
        for change in (dict(source=2), dict(quote="保存旧版本"), dict(old="错处"),
                       dict(quote="保留旧版本【E1】"), dict(source=0)):
            with self.subTest(change=change):
                state = deepcopy(self.state)
                issue = dict(self.issue, reuse=dict(self.issue["reuse"], **change))
                review_issues(state, dict(issues=[issue]), state["draft_blocks"], {1})
                original = deepcopy(state)
                call = Mock(return_value="{}")
                self.assertIsNone(patch_draft(state, "", {1}, call))
                call.assert_called_once()
                self.assertEqual(state, original)

    def test_local_copy_skips_editor_and_sends_revised_text_to_layout(self):
        calls, audits, designs = [], [], []
        def model(config, key, messages, **kwargs):
            system, prompt = (m["content"] for m in messages)
            calls.append(config.get("reasoning_effort"))
            if system.startswith("你是 Answer Layout"):
                designs.append(json.loads(prompt))
                return json.dumps(dict(engine="native", groups=[dict(start=1, style="lead")]))
            if "仅定位用户" in system:
                return json.dumps(dict(source="library", purpose="apply"))
            if "制定研究计划" in system:
                return json.dumps(dict(tasks=[dict(title="规则", question="失败", documents=[1])]))
            if "评估关键主张" in system:
                return json.dumps(dict(action="finish", updates=[
                    dict(id=1, finding="保留旧版本", status="足够", refs=[1])]))
            if "综合子任务结果" in system:
                return "\n\n".join(self.state["draft_blocks"])
            if "独立审查最终草稿" in system:
                audits.append(json.loads(prompt))
                if len(audits) == 1:
                    return json.dumps(dict(verdict="REWORK", issues=[self.issue]))
                return json.dumps(dict(verdict="PASS", covers_request=True, coverage=[[1,2]]))
            if "独立的文章编辑" in system:
                self.assertEqual(json.loads(prompt)["paragraphs"]["2"], "处理失败则保留旧版本")
                return json.dumps(dict(verdict="PASS", basis="处理失败", action="保留旧版本",
                                       result="旧版本", consistent=True, comparison="两处均在失败时保留旧版本"))
            self.fail(system[:80])
        sources = [dict(id="a", kind="text", title="更新", text="更新失败保留旧版本")]
        run = prepare_run(dict(id="local-copy"), sources, "失败时如何更新", FLASH, force_research=True)
        events = Mock()
        status, answer = execute(run, sources, FLASH, "", "dark", RunLimit(), events, model=model)
        self.assertEqual(status, "已完成", answer)
        self.assertEqual(calls, [None] + ["low"] * 4 + [None])
        self.assertEqual(len(designs), 1)
        self.assertEqual([b["text"] for part in designs[0]["sections"] for b in part["blocks"]],
                         answer.split("\n\n"))
        saved, = [args[1]["report_design"] for args, _ in events.call_args_list if args[0] == "answer_layout"]
        self.assertEqual(saved["answer_id"], run["workflow"]["publication"]["answer_id"])
        self.assertEqual(saved["plan"]["groups"][0]["style"], "lead")
        self.assertEqual(len(audits), 1)
        self.assertEqual(run["workflow"]["revision_history"][0]["blocks"], [2])
        self.assertEqual(answer.split("\n\n"), [audits[0]["blocks"]["B1"], "处理失败则保留旧版本",
                                                    audits[0]["blocks"]["B3"]])
        self.assertNotEqual(run["workflow"]["publication"]["snapshot"],
                            run["workflow"]["final_reviews"][0]["snapshot"])
        self.assertTrue(run["workflow"]["revision_history"][0]["local"])
        self.assertEqual(run["workflow"]["publication"]["verdict"], "REVISED")
