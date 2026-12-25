"""Offline end-to-end conversation boundaries with a recording model."""
import json
import unittest
from unittest.mock import Mock, patch

from paperreader.research_agent.conversation import recent_messages
from paperreader.research_agent.evidence_context import review_claims
from paperreader.research_agent.interactions import receive, snapshot_question, quick_reply, accept_reply
from paperreader.research_agent.nodes.review import validate
from paperreader.research_agent.operations import RunLimit
from paperreader.research_agent.policy import Allowance
from paperreader.research_agent.service import prepare_run
from paperreader.research_agent.workflow import execute


class ConversationTests(unittest.TestCase):
    def setUp(self):
        self.space = dict(id="p", runs=[])
        self.sources = [dict(id="d", title="ACE", kind="text", text="ACE supports updates.")]
        self.config = dict(model="test")

    def turn(self, question, *responses, theme="dark"):
        run = prepare_run(self.space, self.sources, question, self.config,
                          web_search=True, paper_search=True, preferences="先讲例子")
        calls, events = [], []
        pending = iter(responses)

        def model(config, key, messages, on_chunk, cancel):
            calls.append(messages)
            response = next(pending)
            if isinstance(response, str):
                on_chunk(response)
                return response
            return json.dumps(response, ensure_ascii=False)

        web, academic = Mock(return_value=[]), Mock(return_value=[])
        with patch("paperreader.research_agent.workflow.retrieve_web_evidence", web):
            status, answer = execute(run, self.sources, self.config, "", theme, RunLimit(),
                                     lambda k, v: events.append((k, v)), model=model, academic=academic)
        web.assert_not_called()
        academic.assert_not_called()
        self.assertEqual(len(calls), len(responses))
        self.assertIn(status, ("已完成", "等待补充"), answer)
        run.update(status=status, answer=answer)
        self.space["runs"].append(run)
        return run, calls, events

    def test_chat_keeps_theme_for_immediate_and_routed_replies(self):
        _, calls, _ = self.turn("你是谁", "我是蛤蟆丸。", theme="naruto")
        self.assertIn("蛤蟆丸", calls[0][0]["content"])
        _, calls, _ = self.turn("现在呢", dict(action="chat"), "我是加菲喵。", theme="cat")
        for messages in calls:
            self.assertIn("加菲喵", messages[0]["content"])
            self.assertNotIn("蛤蟆丸", messages[0]["content"])

    def test_chat_correction_topic_change_and_scope_resolution(self):
        with patch("paperreader.research_agent.operations.find_passages") as find:
            self.turn("讲讲 ACE 的更新", dict(action="chat", subject="ACE 更新"), "分为生成和整理。")
            self.turn("我关心的是第二步", dict(action="chat", subject="ACE 整理"), "整理时会去重。")
            run, calls, events = self.turn("不联网，打个比方", dict(action="chat", subject="用比喻说明去重"),
                                           "像把重复的笔记合在一起。")
            find.assert_not_called()
        self.assertEqual(run["workflow"]["mode"], "chat")
        self.assertEqual(run["workflow"]["tasks"], [])
        self.assertIn(("chunk", run["answer"]), events)
        self.assertNotIn("无匹配资料", str(events))
        self.assertIn("先讲例子", calls[-1][0]["content"])
        for messages in calls:
            self.assertEqual([m["role"] for m in messages], ["system", "user", "assistant",
                                                            "user", "assistant", "user"])
            self.assertIn("分为生成和整理", messages[2]["content"])
            self.assertIn("整理时会去重", messages[4]["content"])
            self.assertEqual(messages[-1]["content"], run["question"])
        _, calls, _ = self.turn("换个话题，讲下缓存", dict(action="chat", subject="缓存"), "缓存保存热点数据。")
        self.assertEqual(calls[-1][-1]["content"], "换个话题，讲下缓存")
        with patch("paperreader.research_agent.operations.find_passages", return_value=[]) as search:
            run, calls, _ = self.turn("回到刚才的第二步，查原文", dict(action="lookup", subject="ACE 整理去重"),
                                      dict(source="library", documents=[1]))
            self.assertIn("ACE 整理去重", search.call_args.args[1])
            self.assertIn("整理时会去重", str(calls[1]))
            self.assertIn("未在指定", run["answer"])

    def test_unpublished_turn_explains_legacy_audit_without_forwarding_secrets(self):
        review = dict(verdict="PASS", covers_request=True, checks=[dict(goal=1, status="met", refs=["E2"])])
        state = dict(phase="未发布", subject="上下文自进化", requirements=[dict(id=1)],
                     draft="secret draft【E2】", withheld="审查未通过或核验记录不完整。",
                     claims=[dict(support="直接支持"), dict(support="待核验")],
                     final_reviews=[dict(visible=[2])])
        trace = {"3": dict(messages=[dict(content="独立审查最终草稿 secret prompt")],
                           response=json.dumps(review))}
        self.space["runs"].append(dict(id="1", question="如何实现上下文自进化", status="未发布",
                                       workflow=state, answer="secret partial", trace_models=trace,
                                       evidence=[{}, dict(text="secret source")]))
        _, calls, _ = self.turn("未通过的原因是什么", dict(action="chat", subject="最近一次审查"),
                                "旧版校验器只接受整数编号。")
        for messages in calls:
            self.assertIn("上下文自进化", messages[-3]["content"])
            self.assertIn("带 E 前缀", messages[-2]["content"])
            self.assertIn("1/2", messages[-2]["content"])
            self.assertNotIn("secret", str(messages))
        self.assertNotIn("publication", state)
        self.assertEqual(state["phase"], "未发布")

    def test_retry_clarification_failure_and_source_boundaries(self):
        def record(key, **extra):
            entry = dict(id=key, question=key, answer=key, status="已完成")
            entry.update(extra)
            self.space["runs"].append(entry)
        record("other-project", project_id="b")
        record("other-session", session_id="b")
        record("denied", sources=["x"])
        record("superseded")
        record("网络测试", parent="superseded", status="失败", answer="无法解析模型服务域名 private")
        self.turn("换用那个方案", dict(action="clarify", question="想换哪一种？", options=["甲", "乙"]))
        run, calls, _ = self.turn("选乙", dict(action="chat", subject="用乙方案"), "好，接着说乙。")
        for private in ("other-project", "other-session", "denied", "superseded", "private"):
            self.assertNotIn(private, str(calls))
        self.assertIn("无法解析模型服务域名", run["history"])
        self.assertIn("甲 / 乙", calls[-1][-2]["content"])
        self.assertIn("尚未确认", calls[-1][-2]["content"])
        self.assertEqual(calls[-1][-1]["content"], "选乙")

    def test_bounded_history_does_not_copy_nested_transcripts(self):
        records = [dict(id=str(i), status="已完成", question=str(i), answer="答【E2】",
                        history="old nested history") for i in range(25)]
        messages = recent_messages(self.space, records, set())
        self.assertEqual(len(messages), 16)
        self.assertNotIn("nested", str(messages))
        self.assertNotIn("【E2】", str(messages))
        records[-1]["answer"] = "开头" + "a"*9000 + "末尾"
        messages = recent_messages(self.space, records, set())
        self.assertIn("开头", messages[-1]["content"])
        self.assertIn("末尾", messages[-1]["content"])
        self.assertLess(sum(len(m["content"]) for m in messages), 6100)

    def test_live_chat_before_evidence_continues_after_completion(self):
        run = prepare_run(self.space, [], "研究缓存", self.config)
        limit = RunLimit()
        limit.allowance = Allowance(run["policy"], {})
        run["workflow"].update(tasks=[dict(title="读原文", status="执行中")], draft="private")
        first = receive(run, "现在做什么？", limit)
        snapshot = snapshot_question(run, first)
        self.assertIn("读原文", str(snapshot))
        answer = quick_reply(snapshot, self.config, "", limit, model=Mock(return_value="在读原文【E2】"))
        self.assertNotIn("【E2】", answer)
        self.assertTrue(accept_reply(run, first["id"], run["epoch"], answer))
        second = receive(run, "为什么先做这个？", limit)
        messages, _ = snapshot_question(run, second)
        self.assertIn("在读原文", messages[-2]["content"])
        self.assertNotIn("private", str(messages))
        self.assertEqual(str(messages).count("为什么先做这个"), 1)
        run.update(status="已完成", answer="正式结果")
        self.assertIn("在读原文", str(recent_messages(self.space, [run], set())))

    def test_label_normalization_does_not_relax_original_or_coverage_checks(self):
        check = dict(goal=1, status="met", refs=["E2"])
        audit = dict(verdict="PASS", covers_request=True, checks=[check])
        args = ([dict(id=1)], ["正文【E2】"], {2}, [])
        self.assertEqual(validate(audit, *args)[1][1]["refs"], [2])
        claims = review_claims([dict(task=1, claim="结论", refs=["E2"], support="直接支持")],
                               {2}, [{}, {}], 1)
        self.assertEqual(claims[0]["support"], "直接支持")
        for ref in (False, True, 0, "2", "E0", "E3", "E02", "E2x", None):
            check["refs"] = [ref]
            issues = []
            self.assertIsNone(validate(audit, *args, issues))
            self.assertIn("引用编号", issues[0])
        check["refs"] = [2]
        self.assertIsNone(validate(audit, args[0], ["正文【E1】"], {2}, []))
