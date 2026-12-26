"""End-to-end session, model diagnostics and failed request recovery in a temporary library."""
import json
import time
from unittest.mock import patch

import httpx
from PySide6.QtCore import QPoint, Qt, QTimer, QUrl
from PySide6.QtGui import QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractSlider
from PySide6.QtWidgets import QPushButton, QPlainTextEdit, QDialog
from tests.ui.base import WindowTestCase
from lumileaf.research_agent.execution_path import trace_payload
from lumileaf.research_agent.storage import current_session, session_history
from lumileaf.research_agent.service import prepare_run
from lumileaf.research_agent.workflow import execute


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
        with patch("lumileaf.research_agent.service.execute", side_effect=workflow):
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

    def delete_from_menu(self, item, *, confirm=True, enabled=True):
        tree = self.w.space_list
        point = tree.visualItemRect(item).center()
        actions = []

        def choose():
            menu = self.app.activePopupWidget()
            menu.close()
            actions.extend((a.text(), a.isEnabled()) for a in menu.actions())
            remove = menu.actions()[-1]
            if enabled and remove.text() == "删除会话":
                QTimer.singleShot(0, respond)
                remove.trigger()

        def respond():
            dialog = self.app.activeModalWidget()
            actions.append((dialog.defaultButton().text(), item.text(0) in dialog.text()))
            next(b for b in dialog.buttons() if b.text() == ("删除" if confirm else "取消")).click()

        QTimer.singleShot(0, choose)
        self.app.sendEvent(tree.viewport(), QContextMenuEvent(
            QContextMenuEvent.Reason.Mouse, point, tree.viewport().mapToGlobal(point)))
        self.assertEqual(actions, [("修改会话名称", True), ("删除会话", enabled)] +
                         ([("取消", True)] if enabled else []))
        self.app.processEvents()

    def test_delete_session_clears_context_and_selects_neighbor(self):
        w = self.w
        retained = self.submit("保留的问题", self.chat)
        w.composer.setPlainText("保留的草稿")
        self.space["memory"] = "课题备忘"
        self.create("ignored")
        current_session(self.space)["memory"] = "私有备忘"
        removed = self.submit("不再需要的问题", self.chat)
        self.submit("不再需要的追问", self.chat)
        w.composer.setPlainText("待删除草稿")
        key = self.space["id"], removed["session_id"]
        w.drafts[key + (removed["id"],)] = (0, "补充草稿")
        w.work_tabs.setCurrentIndex(3)
        self.delete_from_menu(w.space_list.currentItem())
        self.assertEqual(self.space["runs"], [retained])
        self.assertEqual(w.space_list.currentItem().parent().childCount(), 1)
        self.assertEqual(w.visible_session, retained["session_id"])
        self.assertEqual(w.composer.toPlainText(), "保留的草稿")
        self.assertFalse(any(k[:2] == key for k in w.drafts))
        self.assertNotIn(removed["id"], w.turn_rows)
        self.assertIs(w.detail_run[0], retained)
        saved = w.store.load()[0]
        self.assertEqual(saved["sources"], self.space["sources"])
        self.assertEqual(saved["memory"], "课题备忘")
        self.assertNotIn("私有备忘", str(saved))
        self.assertNotIn("不再需要", str(saved))
        self.assertIn("保留的问题", self.submit("继续", self.chat)["history"])

    def test_delete_session_from_open_report_clears_report_and_evidence(self):
        w = self.w
        run = self.submit("删除这份报告", self.chat)
        run.update(status="未发布", workflow=dict(mode="research", requirements=[dict(text="方案")],
                                            draft="草稿", issue_ledger=[]))
        w.work_tabs.setCurrentIndex(1)
        w.open_detail(QUrl("research-report:0"))
        self.assertIsNotNone(w.report_scroll.widget())
        self.delete_from_menu(w.space_list.currentItem())
        self.assertIsNone(w.report_scroll.widget())
        self.assertFalse(w.evidence_matrix.groups)
        self.assertIsNone(w.report_turn)
        self.assertEqual(w.work_tabs.currentIndex(), 0)
        self.assertNotIn("删除这份报告", w.path.read_text())

    def test_last_session_deletion_is_cancelable_and_starts_empty(self):
        w = self.w
        old = self.submit("旧问题", self.chat)
        w.composer.setPlainText("未发送")
        item = w.space_list.currentItem()
        self.delete_from_menu(item, confirm=False)
        with patch.object(w, "save", return_value=False):
            self.delete_from_menu(item)
        self.assertIs(w.space_list.currentItem(), item)
        self.assertEqual(w.composer.toPlainText(), "未发送")
        self.assertEqual(self.space["runs"], [old])
        self.delete_from_menu(item)
        self.assertEqual(w.space_list.currentItem().text(0), "新会话")
        self.assertNotEqual(current_session(self.space)["id"], old["session_id"])
        self.assertEqual(w.store.load()[0]["runs"], [])
        self.assertFalse(w.turn_rows or w.detail_run or w.composer.toPlainText())
        self.assertFalse(self.submit("下一个问题", self.chat)["conversation"])

    def test_delete_sibling_keeps_active_run_and_reindexes_links(self):
        from lumileaf.research_agent.operations import RunLimit
        w = self.w
        old = self.submit("历史问题", self.chat)
        self.create("ignored")
        run = self.submit("保留任务", self.chat)
        run.update(status="运行中", workflow=dict(mode="research", tasks=[]))
        w.active = self.space, run, RunLimit()
        self.addCleanup(setattr, w, "active", None)
        w.refresh_sessions()
        w.render()
        self.assertTrue(w.save())
        checkpoint = w.store.checkpoint(run)
        selected = w.space_list.currentItem()
        self.delete_from_menu(selected, enabled=False)
        self.delete_from_menu(selected.parent().child(0))
        checkpoint()
        self.assertIs(w.space_list.currentItem(), selected)
        self.assertTrue(w.active_here())
        self.assertNotIn(old["id"], w.path.read_text())
        with patch.object(w, "open_detail") as open_detail:
            w.turn_rows[run["id"]][3].click()
            open_detail.assert_called_once_with(QUrl("research-trace:0"))
        w.active = None

    def test_knowledge_tab_belongs_to_topic_and_preserves_discussion_draft(self):
        w = self.w
        self.create("第二个会话")
        w.composer.setPlainText("还没发送的问题")
        height = w.space_list.height()
        self.assertFalse(w.knowledge.isVisible())
        QTest.mouseClick(w.work_tabs, Qt.MouseButton.LeftButton, pos=w.work_tabs.tabRect(4).center())
        QTest.qWait(40)
        self.assertTrue(w.sources.isVisible())
        self.assertTrue(w.knowledge.isAncestorOf(w.sources))
        self.assertFalse(w.composer.isVisible() or w.discussion_space.isVisible())
        self.assertEqual(w.space_list.height(), height)
        self.assertEqual(w.sources.item(0).text(), "References")
        w.work_tabs.setCurrentIndex(0)
        self.assertTrue(w.composer.isVisible())
        self.assertEqual(w.composer.toPlainText(), "还没发送的问题")
        w.work_tabs.setCurrentIndex(4)
        w.knowledge.search.setText("ref")
        w.space_list.setCurrentItem(w.space_list.currentItem().parent().child(0))
        self.assertTrue(w.sources.isVisible())
        self.assertEqual(w.knowledge.search.text(), "ref")
        self.assertEqual(w.sources.item(0).text(), "References")
        with patch.object(w, "ask_topic_name", return_value="另一个课题"):
            w.create_space()
        self.assertEqual(w.knowledge.search.text(), "")
        self.assertTrue(w.knowledge.empty.isVisible())
        self.assertEqual(w.sources.count(), 0)
        self.assertTrue(w.knowledge.from_local.isVisible())

    def test_topic_navigation_search_includes_sessions_and_restores_expansion(self):
        w = self.w
        tree = w.space_list
        first = tree.topLevelItem(0)
        with patch.object(w, "ask_topic_name", return_value="改进 ACE 算法"):
            w.rename_session(tree.currentItem())
        self.create("ignored")
        with patch.object(w, "ask_topic_name", return_value="对照课题"):
            w.create_space()
        other = tree.currentItem()
        first.setExpanded(False)
        w.composer.setPlainText("未发送的问题")
        w.topic_search.setText("rsi ace")
        self.assertTrue(first.isExpanded())
        self.assertFalse(first.child(0).isHidden())
        self.assertTrue(first.child(1).isHidden())
        self.assertTrue(other.parent().isHidden())
        self.assertIs(tree.currentItem(), other)
        w.topic_search.setText("不存在的搜索结果")
        self.assertTrue(w.topic_empty.isVisible())
        w.topic_search.clear()
        self.assertFalse(w.topic_empty.isVisible())
        self.assertFalse(first.isExpanded())
        self.assertFalse(first.child(1).isHidden())
        self.assertEqual(w.composer.toPlainText(), "未发送的问题")
        w.topic_search.setText("ace")
        self.app.processEvents()
        QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton,
                         pos=tree.visualItemRect(first.child(0)).center())
        self.assertIs(tree.currentItem(), first.child(0))
        w.topic_search.clear()
        self.assertTrue(first.isExpanded())
        self.assertIs(w.selected(), self.space)

    def test_topic_arrow_and_title_preserve_active_session(self):
        w = self.w
        self.create("ignored")
        tree = w.space_list
        current = tree.currentItem()
        topic = current.parent()
        w.composer.setPlainText("草稿")
        point = tree.visualItemRect(topic).center()
        QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton, pos=point)
        self.assertIs(tree.currentItem(), current)
        self.assertTrue(current.isSelected())
        arrow = QPoint(tree.indentation() // 2, point.y())
        QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton, pos=arrow)
        self.assertFalse(topic.isExpanded())
        QTest.mouseClick(tree.viewport(), Qt.MouseButton.LeftButton, pos=arrow)
        self.assertTrue(topic.isExpanded())
        self.assertIs(tree.currentItem(), current)
        self.assertEqual(w.composer.toPlainText(), "草稿")
        self.assertEqual([action.text() for action in w.memory.menu().actions()],
                         ["会话记忆", "课题记忆", "个人偏好"])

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
        with patch("lumileaf.ui.research.QMessageBox") as dialog:
            confirm = object()
            dialog.return_value.addButton.side_effect = [confirm, object()]
            dialog.return_value.clickedButton.return_value = confirm
            self.w.clear_analysis(self.space)
        self.assertEqual([s["name"] for s in self.space["sessions"]], ["新会话", "自定义"])

    def test_send_reveals_new_question_and_preserves_manual_scroll(self):
        from lumileaf.ui.research import DiscussionQuestion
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
        w.work_tabs.setCurrentIndex(3)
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

    def test_worker_removes_stale_derived_answers_from_saved_history(self):
        sources = self.space["sources"]
        original = prepare_run(self.space, sources, "查询原文", self.window.config)
        original.update(status="已完成", answer="旧原文", evidence=[dict(id="doc", text="private article")])
        self.space["runs"].append(original)
        summary = self.submit("概括一下", self.chat)
        self.assertEqual(summary["scope"]["history_sources"], ["doc"])
        self.assertFalse(summary["evidence"])
        sources[0]["text"] = "revised"
        current = self.submit("继续", self.chat)
        self.assertEqual(current["conversation"], [])
        self.assertEqual(current["scope"]["history_sources"], [])
        saved = self.w.store.load()[0]["runs"][-1]
        self.assertEqual(saved["conversation"], [])
        self.assertNotIn("旧原文", saved["history"])
        self.assertNotIn(summary["answer"], saved["history"])

    def test_new_session_scopes_tabs_memory_and_drafts(self):
        w = self.w
        old = self.submit("old private", self.chat)
        w.composer.setPlainText("old draft")
        def write_memory(dialog):
            dialog.findChild(QPlainTextEdit).setPlainText(dialog.windowTitle() + "信息" * 900 + "末尾")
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
        w.work_tabs.setCurrentIndex(3)
        self.assertFalse(w.chat.snapshot[1])
        w.work_tabs.setCurrentIndex(0)
        new = self.submit("new private", self.chat)
        self.assertIn("课题记忆信息", new["history"])
        self.assertNotIn("会话记忆信息", new["history"])
        self.assertNotIn("old private", new["history"])
        self.assertEqual(new["preferences"], "个人偏好" + "信息" * 900 + "末尾")
        self.assertIn("课题记忆" + "信息" * 900 + "末尾", new["history"])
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

    def test_query_mindmap_uses_one_call_and_survives_switching_tabs(self):
        from lumileaf.ui.research_mindmap import MindmapCanvas
        w = self.w
        prior = self.submit("解释上下文自进化", self.chat)
        self.assertFalse(w.findChildren(MindmapCanvas))
        original = prior["answer"]
        w.research_mode.setChecked(True)
        w.deep_search.setChecked(True)
        requests = []

        def model(config, key, messages, **options):
            requests.append(messages)
            return '{"label":"反馈","children":[{"label":"更新","children":[{"label":"规则"}]}]}'

        run = self.submit("把上面的回答整理成一张思维导图", model)
        self.assertEqual(run["status"], "已完成")
        self.assertEqual(len(requests), 1)
        self.assertEqual(requests[0][-1]["content"], original)
        self.assertNotIn("mindmap", prior["workflow"])
        self.assertEqual(run["workflow"]["usage"]["model_calls"], 1)
        self.assertFalse(run["academic"] or w.has_report(run))
        card = w.turn_rows[run["id"]][-1]
        canvas = card.findChild(MindmapCanvas)
        self.assertTrue(canvas.isVisible())
        self.assertEqual(canvas.root["label"], "反馈")
        self.assertEqual(w.work_tabs.currentIndex(), 0)
        w.work_tabs.setCurrentIndex(3)
        w.work_tabs.setCurrentIndex(0)
        self.assertEqual(card.findChildren(MindmapCanvas), [canvas])
        self.create("新会话")
        self.assertNotIn(run["id"], w.turn_rows)
        w.space_list.setCurrentItem(w.space_list.currentItem().parent().child(0))
        self.app.processEvents()
        reopened = w.turn_rows[run["id"]][-1].findChild(MindmapCanvas)
        self.assertEqual(reopened.root, run["workflow"]["mindmap"])
        self.assertEqual(len(requests), 1)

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

    def test_research_stream_via_sse_to_reviewed_report(self):
        """Exercise Qt worker, real graph, local retrieval, SSE decoder and publication."""
        from threading import Event
        w = self.w
        self.space["sources"][0].update(title="Alpha", text="Alpha uses incremental updates.")
        w.research_mode.setChecked(True)
        w.composer.setPlainText("如何实现 Alpha？")
        proceed = Event()
        draft = Event()

        async def transport(url, headers, payload, consume, cancel, request_id):
            system = payload["messages"][0]["content"]

            def delta(text):
                consume("data: " + json.dumps(dict(choices=[dict(delta=dict(content=text))])))

            if "仅定位用户" in system:
                delta('{"source":"library","purpose":"apply"}')
            elif "制定研究计划" in system:
                delta(json.dumps(dict(tasks=[dict(title="解析机制", question="Alpha", independent_check=True)])))
            elif "你是研究与通用对话助手" in system:
                delta("第一段")
                proceed.wait(4)
                delta("第二段【E1】")
            elif "评估关键主张" in system:
                delta(json.dumps(dict(action="finish", updates=[
                    dict(id=1, finding="增量更新", status="足够", refs=[1])])))
            elif "综合子任务结果" in system:
                delta("增量更新")
                draft.wait(4)
                delta("【E1】")
            elif "独立审查最终草稿" in system:
                delta(json.dumps(dict(verdict="PASS", covers_request=True,
                                      checks=[dict(goal=1, status="met", blocks=["B1"])])))
            else:
                raise AssertionError(system[:80])
            consume("data: [DONE]")

        def wait_for(test):
            deadline = time.monotonic() + 5
            while w.active and not test() and time.monotonic() < deadline:
                self.app.processEvents()
                time.sleep(.01)
            self.assertTrue(test(), run["trace"])

        with patch("lumileaf.services.network.cancellable_stream", new=transport):
            w.start()
            run = self.space["runs"][-1]
            _, reply, _, _, card = w.turn_rows[run["id"]]
            thinking = card.thinking
            try:
                self.assertEqual([w.tabs.tabText(i) for i in range(3)], ["工作流", "执行追踪", "引用"])
                self.assertTrue(w.workflow_panel.isVisible())
                wait_for(lambda: any(r.body.text() == "第一段 ▍" for r in thinking.rows))
                self.assertEqual(w.graph.buttons["task-1"].node["status"], "执行中")
                self.assertTrue(any(r.title.text() == "调用能力库" and "知识库检索" in r.tag.text()
                                    for r in thinking.rows))
                self.assertTrue(any(r.title.text() == "调用结果" and "Alpha" in r.body.text()
                                    for r in thinking.rows))
                proceed.set()
                wait_for(lambda: any("已生成 4 字" in r.body.text() for r in thinking.rows))
                self.assertTrue(any(r.title.text() == "子任务结果" and "第一段第二段" in r.body.text()
                                    for r in thinking.rows))
                self.assertFalse(reply.isVisible())
                self.assertNotIn("stream_answer", run)
            finally:
                proceed.set()
                draft.set()
                wait_for(lambda: not w.active)
        self.assertEqual(run["status"], "已完成", run["trace"])
        self.assertFalse(thinking.toggle.isChecked())
        self.assertIn("结论报告", reply.text())
        self.assertEqual(run["answer"], "增量更新【E1】")
        self.assertFalse(w.activity_streams)
        thinking.toggle.click()
        self.assertTrue(any("第一段第二段" in r.body.text() for r in thinking.rows))
        self.assertFalse(any("独立审查最终草稿" in r.body.text() for r in thinking.rows))
        self.assertTrue(reply.isVisible())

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
        from lumileaf.research_agent.operations import RunLimit
        from lumileaf.research_agent.service import prepare_run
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
        self.assertNotEqual(w.path_view.run_id, run["id"])
        w.on_event("done", ("失败", "network"))
        self.assertEqual(w.composer.toPlainText(), "unsent")
        self.assertNotIn(run["id"], w.turn_rows)
        self.assertIsNone(w.detail_run)
        self.assertTrue(w.send.isEnabled())
        w.space_list.setCurrentItem(w.space_list.currentItem().parent().child(0))
        self.assertIs(w.detail_run[0], run)
        self.assertIn("network", w.turn_rows[run["id"]][1].text())

    def test_interleaved_model_calls_belong_to_their_trace_rows(self):
        from lumileaf.research_agent.operations import RunLimit
        from lumileaf.research_agent.service import prepare_run, execute_run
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
        with patch("lumileaf.research_agent.service.execute", side_effect=flow):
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
