"""Copy text from the research discussion and paste it into the composer."""

import os
import tempfile
import time
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from tests.ui.base import WindowTestCase
from lumileaf.services.library import Library
from lumileaf.ui.research import DiscussionQuestion
from lumileaf.ui.window import Window


class ResearchDiscussionCopyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_question_and_answer_can_be_selected_and_pasted(self):
        with tempfile.TemporaryDirectory() as root:
            library = Library(root)
            window = Window(library=library)
            try:
                window.resize(1400, 850)
                window.show()
                window.toggle_research()
                workspace = window.research_workspace
                run = {"id": "copy-test", "question": "研究问题测试", "answer": "研究答复测试",
                       "status": "已完成", "workflow": {"mode": "answer"}}
                workspace.render_discussion({"runs": [run]})
                self.app.processEvents()

                row, reply, *_ = workspace.turn_rows["copy-test"]
                question = row.findChild(DiscussionQuestion)
                selectable = Qt.TextInteractionFlag.TextSelectableByMouse
                self.assertTrue(question.textInteractionFlags() & selectable)
                self.assertTrue(reply.textInteractionFlags() & selectable)

                question.setFocus()
                question.setSelection(0, len(question.text()))
                self.assertEqual(question.selectedText(), "研究问题测试")
                QTest.keyClick(question, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
                self.assertEqual(self.app.clipboard().text(), "研究问题测试")
                workspace.composer.setFocus()
                QTest.keyClick(workspace.composer, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
                self.assertEqual(workspace.composer.toPlainText(), "研究问题测试")

                reply.setFocus()
                reply.setSelection(0, len("研究答复测试"))
                self.assertIn("研究答复测试", reply.selectedText())
                QTest.keyClick(reply, Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
                self.assertIn("研究答复测试", self.app.clipboard().text())
            finally:
                window.close()
                library.db.close()


if __name__ == "__main__":
    unittest.main()


class ResearchSizingTests(WindowTestCase):
    def test_thinking_title_breathes_only_during_visible_active_research(self):
        self.window.show()
        self.window.toggle_research()
        workspace = self.window.research_workspace
        run = dict(id="thinking", question="研究问题", answer="", status="运行中",
                   evidence=[], trace=[], workflow={"mode": "research"})
        workspace.render_discussion({"runs": [run]})
        self.app.processEvents()
        thinking = workspace.turn_rows[run["id"]][-1].thinking
        pulse = thinking.breath
        self.assertEqual(pulse.state(), pulse.State.Running)
        pulse.setCurrentTime(pulse.duration() // 2)
        dim = thinking.title_opacity.opacity()
        self.assertTrue(0.3 < dim < 0.45)
        self.assertTrue(thinking.glow.isEnabled())
        self.assertLess(thinking.glow.color().alphaF(), 0.1)
        thinking.bind(run, {}, "运行中")
        self.assertEqual(thinking.title_opacity.opacity(), dim)
        pulse.setCurrentTime(pulse.duration())
        self.assertAlmostEqual(thinking.title_opacity.opacity(), 1.0)

        thinking.hide()
        self.assertEqual(pulse.state(), pulse.State.Stopped)
        thinking.show()
        self.assertEqual(pulse.state(), pulse.State.Running)
        for status in ("已暂停", "正在停止", "已完成"):
            thinking.bind(run, {}, "运行中")
            pulse.setCurrentTime(pulse.duration() // 2)
            if status == "已完成":
                run["status"] = status
            thinking.bind(run, {}, status)
            self.assertEqual(pulse.state(), pulse.State.Stopped)
            self.assertEqual(thinking.title_opacity.opacity(), 1.0)
            self.assertFalse(thinking.glow.isEnabled())

    def test_full_answer_only_for_partial_preview(self):
        from lumileaf.research_agent.answer_layout import layout_blocks, local_layout

        self.window.show()
        self.window.toggle_research()
        workspace = self.window.research_workspace
        answer = "## 原理\n\n" + "上下文更新。" * 65 + "\n\n## 应用\n\n落地示例。"
        run = dict(id="qa", question="如何实现 ACE？", status="已完成", answer=answer, workflow={"mode": "chat"})
        space = {"runs": [run]}
        blocks = layout_blocks(answer)
        self.assertEqual(len(blocks), 2)
        for payload, partial in ((None, False), (local_layout(blocks), False),
                                 (local_layout(blocks[:1]), True), (local_layout([answer]), False),
                                 ({"layout": {}, "blocks": blocks[:1]}, False)):
            run["answer_layout"] = payload
            workspace.render_discussion(space)
            self.app.processEvents()
            card = workspace.turn_rows["qa"][-1]
            self.assertEqual(card.full_answer.isVisible(), partial)
            workspace.render_discussion(space)
            self.assertEqual(card.full_answer.isVisible(), partial)

    def test_catalog_needs_no_credentials_and_displays_literal_titles(self):
        self.window.toggle_research()
        workspace = self.window.research_workspace
        space = dict(id="topic", name="RSI", runs=[], sources=[
            dict(id="a", kind="text", title="SkillRL <test> 【E1】", text="private text")])
        workspace.spaces.append(space)
        workspace.add_space_item(space["name"])
        workspace.space_list.setCurrentRow(len(workspace.spaces) - 1)
        workspace.composer.setPlainText("当前我的知识库有哪些资料？")
        with patch("lumileaf.ui.research.keyring.get_password") as password:
            workspace.start()
            password.assert_not_called()
        deadline = time.monotonic() + 5
        while workspace.active and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(.01)
        self.assertFalse(self.errors)
        run = space["runs"][-1]
        self.assertEqual(run["status"], "已完成")
        reply = workspace.turn_rows[run["id"]][1]
        self.assertIn("1. SkillRL &lt;test&gt; 【E1】", reply.text())
        self.assertNotIn("private text", reply.text())

    def test_finished_research_shrinks_previous_streamed_answer(self):
        self.window.show()
        self.window.toggle_research()
        workspace = self.window.research_workspace
        run = dict(id="stream-height", question="如何实现长程 agent？", answer="",
                   status="运行中", evidence=[], trace=[],
                   workflow={"mode": "research", "goal": "研究长程 Agent", "tasks": []})
        run["trace"] = [["2026-01-01T00:00:00", "调用工具 · 读取"] for _ in range(30)]
        workspace.render_discussion({"runs": [run]})
        row, reply, *_ = workspace.turn_rows[run["id"]]
        thinking = workspace.turn_rows[run["id"]][-1].thinking
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            QTest.qWait(20)
            if thinking.height() > thinking.body.height() and thinking.body.verticalScrollBar().maximum() > 0:
                break
        previous = thinking.height()
        cap = min(thinking.body.MAX_HEIGHT, round(workspace.discussion_space.viewport().height() * .6))
        self.assertEqual(thinking.body.height(), cap)
        self.assertGreater(thinking.body.verticalScrollBar().maximum(), 0)
        self.assertTrue(thinking.toggle.isChecked())
        run.update(status="已完成", answer="最终结论")
        workspace.render_discussion({"runs": [run]})
        QTest.qWait(60)
        self.assertFalse(thinking.toggle.isChecked())
        self.assertIn("最终结论", reply.text())
        self.assertLess(reply.minimumHeight(), 150)
        self.assertLess(row.height(), previous)
        thinking.toggle.click()
        QTest.qWait(60)
        self.assertEqual(thinking.body.verticalScrollBar().value(), 0)
        self.assertGreater(thinking.body.verticalScrollBar().maximum(), 0)

    def test_wrapped_label_shrinks_when_viewport_widens(self):
        from lumileaf.ui.research_overview import WrappedOverviewLabel
        label = WrappedOverviewLabel()
        label.setWordWrap(True)
        label.resize(140, 80)
        label.setText("研究结论和证据需要逐项核对。" * 20)
        label.show()
        self.app.processEvents()
        narrow = label.minimumHeight()
        label.resize(700, label.height())
        self.app.processEvents()
        self.assertLess(label.minimumHeight(), narrow)
        label.close()

    def test_view_controls_only_visible_in_reading_mode(self):
        self.window.show()
        self.app.processEvents()
        self.assertTrue(self.window.reading_view_controls.isVisible())
        self.window.toggle_research()
        self.app.processEvents()
        self.assertTrue(self.window.reading_view_controls.isHidden())
        self.window.show_reader()
        self.app.processEvents()
        self.assertTrue(self.window.reading_view_controls.isVisible())
