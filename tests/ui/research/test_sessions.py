"""End-to-end session, model diagnostics and failed request recovery in a temporary library."""
import json
import time
from unittest.mock import patch

import httpx
from PySide6.QtCore import QPoint, Qt, QUrl
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractSlider
from PySide6.QtWidgets import QPushButton, QPlainTextEdit, QDialog
from tests.ui.base import WindowTestCase
from paperreader.research_agent.execution_path import trace_payload
from paperreader.research_agent.storage import current_session, session_history
from paperreader.research_agent.workflow import execute


class SessionTests(WindowTestCase):
    def setUp(self):
        super().setUp()
        self.window.resize(1440, 900)
        self.window.show()
        self.window.toggle_research()
        self.w = w = self.window.research_workspace
        self.space = dict(id="topic", name="RSI", runs=[], sources=[
            dict(id="doc", kind="text", title="References", text="private article")])
        w.spaces.append(self.space)
        w.add_space_item("RSI")
        w.space_list.setCurrentRow(len(w.spaces)-1)
        self.window.config.update(model="test", endpoint="https://test.invalid")
        w.models.clear()
        self.app.processEvents()

    def submit(self, question, model):
        self.w.composer.setPlainText(question)
        return self.run_action(self.w.start, model)

    def run_action(self, action, model):
        w = self.w
        def workflow(*args):
            return execute(*args, model=model)
        with patch("paperreader.research_agent.service.execute", side_effect=workflow):
            action()
            deadline = time.monotonic() + 5
            while w.active and time.monotonic() < deadline:
                self.app.processEvents()
                time.sleep(.01)
        self.assertIsNone(w.active)
        self.assertFalse(self.errors)
        self.app.processEvents()
        return self.space["runs"][-1]

    @staticmethod
    def chat(config, key, messages, on_chunk, cancel, on_usage):
        on_usage({"prompt_tokens": 132, "completion_tokens": 12})
        if "判断用户当前的意图" in messages[0]["content"]:
            return '{"action":"chat","subject":"演化"}'
        return "这是短答"

    def create(self, name):
        with patch.object(self.w, "ask_topic_name", return_value=name):
            tree = self.w.space_list
            tree.itemWidget(tree.topLevelItem(tree.currentRow()), 1).click()
        self.app.processEvents()

    def test_nested_plus_adds_to_its_own_topic_and_preserves_other_draft(self):
        w = self.w
        tree = w.space_list
        self.assertFalse(w.deep_search.isChecked() or w.research_mode.isChecked())
        with patch.object(w, "ask_topic_name", return_value="另一个课题"):
            w.create_space()
        second = w.selected()
        w.composer.setPlainText("别的草稿")
        w.deep_search.click()
        w.research_mode.click()
        first = tree.topLevelItem(0)
        first.setExpanded(False)
        with patch.object(w, "ask_topic_name", side_effect=AssertionError("新会话无需命名")):
            QTest.mouseClick(tree.itemWidget(first, 1), Qt.MouseButton.LeftButton)
        self.app.processEvents()
        self.assertIs(w.selected(), self.space)
        self.assertTrue(first.isExpanded())
        self.assertEqual(first.childCount(), 2)
        self.assertEqual(tree.currentItem().text(0), "新会话")
        self.assertEqual(len(second["sessions"]), 1)
        self.assertFalse(w.deep_search.isChecked() or w.research_mode.isChecked())
        with patch.object(w, "ask_topic_name", return_value="新名称"):
            tree.itemDoubleClicked.emit(tree.currentItem(), 0)
        self.assertEqual(current_session(self.space)["name"], "新名称")
        w.topic_search.setText("另一个")
        self.assertTrue(first.isHidden())
        tree.setCurrentRow(1)
        self.assertEqual(w.composer.toPlainText(), "别的草稿")
        self.assertTrue(w.deep_search.isChecked() and w.research_mode.isChecked())

    def test_title_from_first_question_only_and_manual_override(self):
        self.assertEqual(current_session(self.space)["name"], "新会话")
        self.submit("请帮我分析 ACE 的核心机制？再举一个例子。", self.chat)
        self.assertEqual(current_session(self.space)["name"], "分析 ACE 的核心机制")
        self.submit("第二个问题", self.chat)
        self.assertEqual(current_session(self.space)["name"], "分析 ACE 的核心机制")
        self.create("ignored")
        with patch.object(self.w, "ask_topic_name", return_value="自定义"):
            self.w.rename_session(self.w.space_list.currentItem())
        self.submit("新的问题", self.chat)
        self.assertEqual(current_session(self.space)["name"], "自定义")
        with patch("paperreader.ui.research.QMessageBox") as dialog:
            confirm = object()
            dialog.return_value.addButton.side_effect = [confirm, object()]
            dialog.return_value.clickedButton.return_value = confirm
            self.w.clear_analysis(self.space)
        self.assertEqual([s["name"] for s in self.space["sessions"]], ["新会话", "自定义"])

    def test_send_reveals_new_question_and_preserves_manual_scroll(self):
        from paperreader.ui.research import DiscussionQuestion
        w = self.w
        for i in range(6):
            self.space["runs"].append(dict(id=str(i), question="以前的问题", answer="旧回复\n\n"*18,
                                           status="已完成", workflow={}, sources=[], trace=[], evidence=[]))
        w.switch_space()
        QTest.qWait(140)
        area = w.discussion_space
        bar = area.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        bar.setValue(0)
        w.work_tabs.setCurrentIndex(4)
        def model(config, key, messages, **kwargs):
            if "判断用户当前的意图" in messages[0]["content"]:
                return '{"action":"chat"}'
            return "这是一条长回答\n\n"*70
        run = self.submit("继续解释", model)
        QTest.qWait(60)
        self.assertEqual(w.work_tabs.currentIndex(), 0)
        question = w.turn_rows[run["id"]][0].findChild(DiscussionQuestion)
        y = question.mapTo(area.viewport(), QPoint()).y()
        self.assertGreaterEqual(y, 0)
        self.assertLess(y + question.height(), area.viewport().height())
        self.assertGreater(bar.value(), 0)
        bar.triggerAction(QAbstractSlider.SliderAction.SliderToMinimum)
        w.render()
        QTest.qWait(40)
        self.assertEqual(bar.value(), 0)

    def test_composer_toggles_are_independent_and_force_skips_classification(self):
        w = self.w
        self.assertEqual([b.text() for b in w.composer.findChildren(QPushButton, "ResearchSearchToggle")],
                         ["深度搜索", "研究模式"])
        w.deep_search.click()
        run = self.submit("你好", self.chat)
        self.assertTrue(run["paper_search"] and run["web_search"])
        self.assertFalse(run["force_research"])
        self.assertEqual(run["workflow"]["mode"], "chat")
        w.deep_search.click()
        w.research_mode.click()
        prompts = []
        def model(config, key, messages, **kwargs):
            prompts.append(messages[0]["content"])
            if "仅定位用户" in prompts[-1]:
                return '{"source":"library"}'
            if "制定研究计划" in prompts[-1]:
                return json.dumps(dict(goal="分析材料", goals=[dict(text="材料", kind="analysis", verify="原文")],
                                       tasks=[dict(title="读材料", question="材料", query="private",
                                                   goals=[1], depends_on=[])]))
            return "{}"
        run = self.submit("当前我的知识库有哪些资料？", model)
        self.assertTrue(run["force_research"])
        self.assertFalse(run["paper_search"] or run["web_search"])
        self.assertIn("仅定位用户", prompts[0])
        self.assertIn("制定研究计划", prompts[1])
        self.assertNotIn("判断用户当前的意图", str(prompts))
        self.assertEqual(run["workflow"]["mode"], "research")
        self.assertTrue(w.is_research(run))
        self.assertTrue(w.research_mode.isChecked())

    def test_new_session_scopes_tabs_memory_and_drafts(self):
        w = self.w
        old = self.submit("old private", self.chat)
        w.composer.setPlainText("old draft")
        def write_memory(dialog):
            dialog.findChild(QPlainTextEdit).setPlainText(dialog.windowTitle() + "信息")
            return 1
        with patch.object(QDialog, "exec", write_memory):
            for name in ("会话记忆", "课题记忆", "个人偏好"):
                w.edit_memory(name)
        self.create("新方向")
        self.assertEqual(w.space_list.currentItem().parent().childCount(), 2)
        self.assertEqual(w.sources.count(), 1)
        self.assertEqual(w.composer.toPlainText(), "")
        self.assertNotIn(old["id"], w.turn_rows)
        self.assertIsNone(w.detail_run)
        self.assertFalse(w.evidence_groups(self.space))
        w.open_detail(QUrl("research-trace:0"))
        self.assertIsNone(w.detail_run)
        w.work_tabs.setCurrentIndex(4)
        self.assertFalse(w.chat.snapshot[1])
        w.work_tabs.setCurrentIndex(0)
        new = self.submit("new private", self.chat)
        self.assertIn("课题记忆信息", new["history"])
        self.assertNotIn("会话记忆信息", new["history"])
        self.assertNotIn("old private", new["history"])
        self.assertEqual(new["preferences"], "个人偏好信息")
        self.assertNotEqual(old["session_id"], new["session_id"])
        self.assertEqual(w.store.load()[0]["session_id"], new["session_id"])
        w.composer.setPlainText("new draft")
        w.space_list.setCurrentItem(w.space_list.currentItem().parent().child(0))
        self.assertEqual(w.composer.toPlainText(), "old draft")
        self.assertIs(w.detail_run[0], old)
        self.assertIn("会话记忆信息", current_session(self.space)["memory"])
        self.assertNotIn("new private", session_history(self.space, self.space["runs"], {"doc"}))
        w.space_list.setCurrentItem(w.space_list.currentItem().parent().child(1))
        self.assertEqual(w.composer.toPlainText(), "new draft")

    def test_clarification_choices_and_optional_detail_keep_context_and_drafts(self):
        w = self.w
        options = ["论文里的 ACE 模块（请补充论文名）", "Agentic Context Engineering", "其他领域"]
        prompt = dict(action="clarify", question="你指哪一个 ACE？", options=options)
        first = self.submit("如何实现 ACE", lambda *a, **kw: "@ACT " + json.dumps(prompt))
        card = w.turn_rows[first["id"]][-1]
        choices = card.clarification
        self.assertEqual(len(choices.rows), 3)
        self.assertFalse(choices.send.isEnabled())
        self.assertLess(choices.rows[-1][0].geometry().bottom(), choices.entry.y())
        for index in (1, 0):
            QTest.mouseClick(choices.rows[index][0], Qt.MouseButton.LeftButton)
        self.assertEqual([r.isChecked() for r, _ in choices.rows], [True, False, False])
        self.assertTrue(choices.send.isEnabled())
        choices.entry.setText("论文 A")
        w.composer.setPlainText("另一条草稿")
        self.create("其他会话")
        self.assertNotIn(first["id"], w.turn_rows)
        w.submit_clarification(first["id"], "不能跨会话发送")
        self.assertEqual(len(self.space["runs"]), 1)
        w.space_list.setCurrentItem(w.space_list.currentItem().parent().child(0))
        card = w.turn_rows[first["id"]][-1]
        choices = card.clarification
        self.assertEqual(choices.selected, 0)
        self.assertEqual(choices.entry.text(), "论文 A")
        result = self.run_action(choices.send.click, self.chat)
        self.assertEqual(result["question"], options[0] + "\n论文 A")
        self.assertEqual(result["conversation"][0]["content"], first["question"])
        self.assertIn(prompt["question"], result["conversation"][1]["content"])
        self.assertIsNone(card.clarification)
        self.assertEqual(w.composer.toPlainText(), "另一条草稿")

    def test_clarification_free_input_without_options(self):
        first = self.submit("如何实现 ACE", lambda *a, **kw: '@ACT {"action":"clarify","question":"哪个领域？"}')
        choices = self.w.turn_rows[first["id"]][-1].clarification
        self.assertFalse(choices.rows)
        choices.entry.setText("   ")
        QTest.keyClick(choices.entry, Qt.Key.Key_Return)
        self.assertEqual(len(self.space["runs"]), 1)
        choices.entry.setText(" 如何实现 Agentic Context Engineering？ ")
        self.w.render()
        result = self.run_action(lambda: QTest.keyClick(choices.entry, Qt.Key.Key_Return), self.chat)
        self.assertEqual(result["question"], "如何实现 Agentic Context Engineering？")
        self.assertEqual(len(self.space["runs"]), 2)

    def test_followup_reaches_router_and_answer_with_previous_messages(self):
        self.submit("解释上下文演化", self.chat)
        run = self.submit("换个例子", self.chat)
        self.assertEqual(run["status"], "已完成")
        self.assertEqual(len(run["trace_models"]), 2)
        for call in run["trace_models"].values():
            turns = call["messages"][1:]
            self.assertEqual([m["role"] for m in turns], ["user", "assistant", "user"])
            self.assertEqual(turns[0]["content"], "解释上下文演化")
            self.assertIn("这是短答", turns[1]["content"])
            self.assertEqual(turns[-1]["content"], "换个例子")

    def test_trace_opens_real_prompt_response_and_usage(self):
        w = self.w
        run = self.submit("解释上下文自进化", self.chat)
        self.assertEqual(run["trace_usage"]["1"], dict(prompt_tokens=132, completion_tokens=12))
        self.assertIn("判断用户当前的意图", run["trace_models"]["1"]["messages"][0]["content"])
        w.trace.rows[1].tile.clicked.emit()
        self.app.processEvents()
        link = next(b for b in w.trace.rows[1].findChildren(QPushButton) if "查看模型调用" in b.text())
        link.click()
        pane = w.tabs.currentWidget()
        self.assertIn("132", pane.toPlainText())
        self.assertIn("解释上下文自进化", pane.toPlainText())
        self.assertIn('"action":"chat"', pane.toPlainText())
        self.assertNotIn("判断用户当前的意图", json.dumps(trace_payload(run), ensure_ascii=False))
        self.assertEqual(w.store.load()[0]["runs"][0]["trace_models"], run["trace_models"])
        self.create("另一个会话")
        self.assertEqual(w.tabs.indexOf(pane), -1)

    def test_dns_diagnostics_then_retry_original_question(self):
        def offline(*args, **kwargs):
            raise httpx.ConnectError("[Errno 8] nodename nor servname provided, or not known")
        old = self.submit("如何实现上下文自进化", offline)
        self.assertEqual(old["status"], "失败")
        self.assertIn("DNS", old["answer"])
        self.assertEqual(len(old["trace_models"]), 2)
        self.assertFalse(old.get("trace_usage"))
        self.assertTrue(old["trace_models"]["1"]["error"])
        self.space["runs"].append(dict(old, id="legacy", task_id="legacy", question="重试"))
        new = self.submit("重试", self.chat)
        self.assertEqual(new["status"], "已完成")
        self.assertEqual(new["parent"], old["id"])
        self.assertEqual(new["question"], old["question"])
        self.assertEqual(new["epoch"], 2)

    def test_failed_session_save_rolls_back(self):
        with patch.object(self.w, "save", return_value=False):
            self.create("不保存")
        self.assertEqual(len(self.space["sessions"]), 1)
        self.assertEqual(self.space["session_id"], "default")

    def test_background_run_cannot_replace_current_session_or_trace(self):
        from paperreader.research_agent.operations import RunLimit
        from paperreader.research_agent.service import prepare_run
        w = self.w
        run = prepare_run(self.space, [], "previous session", {})
        self.space["runs"].append(run)
        w.active = self.space, run, RunLimit()
        self.create("new")
        w.composer.setPlainText("unsent")
        self.assertFalse(w.send.isEnabled())
        w.send_or_stop()
        self.assertFalse(w.active[2].stop.is_set())
        w.on_event("workflow", (dict(mode="research", tasks=[], path_step="plan"), []))
        self.assertIsNone(w.expanded_turn)
        w.on_event("done", ("失败", "network"))
        self.assertEqual(w.composer.toPlainText(), "unsent")
        self.assertNotIn(run["id"], w.turn_rows)
        self.assertIsNone(w.detail_run)
        self.assertTrue(w.send.isEnabled())
        w.space_list.setCurrentItem(w.space_list.currentItem().parent().child(0))
        self.assertIs(w.detail_run[0], run)
        self.assertIn("network", w.turn_rows[run["id"]][1].text())

    def test_interleaved_model_calls_belong_to_their_trace_rows(self):
        from paperreader.research_agent.operations import RunLimit
        from paperreader.research_agent.service import prepare_run, execute_run
        w = self.w
        run = prepare_run(self.space, [], "compare", {})
        self.space["runs"].append(run)
        limit = RunLimit()
        w.active = self.space, run, limit
        def flow(*args):
            send = args[-1]
            for key in ("A", "B"):
                send("trace_scope", key)
                send("trace", "模型分析 · " + key)
            w.append_trace(run, "用户查询进度", "B")
            for key in ("B", "A"):
                send("trace_scope", key)
                send("trace_usage", dict(prompt_tokens=ord(key)))
                send("trace_model", dict(messages=[], response=key))
            return "已完成", "done"
        with patch("paperreader.research_agent.service.execute", side_effect=flow):
            execute_run(run, [], {}, "", "", limit, w.on_event, include_model_details=True)
        for i, name in enumerate(("A", "B")):
            self.assertEqual(run["trace_models"][str(i)]["response"], name)
            self.assertEqual(run["trace_usage"][str(i)]["prompt_tokens"], ord(name))
        self.assertNotIn("2", run["trace_models"])

    def test_reconnect_once_without_replaying_partial_output(self):
        attempts = []
        def transient(*args, **kwargs):
            attempts.append(1)
            if len(attempts) == 1:
                raise httpx.ConnectError("DNS")
            return self.chat(*args, **kwargs)
        recovered = self.submit("解释算法", transient)
        self.assertEqual(recovered["status"], "已完成")
        self.assertEqual(len(attempts), 3)
        self.assertEqual(recovered["workflow"]["usage"]["model_calls"], 3)
        self.assertIn("264", self.w.trace.run_note.text())
        def partial(*args, **kwargs):
            kwargs["on_chunk"]("incomplete")
            raise httpx.ConnectError("no retry")
        failed = self.submit("分析算法", partial)
        self.assertEqual(len(failed["trace_models"]), 1)
        self.assertEqual(failed["trace_models"]["1"]["response"], "incomplete")
        self.assertNotIn("incomplete", failed["answer"])
