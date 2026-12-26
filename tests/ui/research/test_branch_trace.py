"""Integration coverage for the native diagram and trace using real workspace events."""
from copy import deepcopy
from PySide6.QtCore import QPoint, QPointF, QRect, Qt, QUrl
from PySide6.QtGui import QPainterPathStroker, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QComboBox, QLabel, QPushButton

from lumileaf.research_agent.operations import RunLimit
from lumileaf.research_agent.service import prepare_run
from lumileaf.ui.theme import apply_theme, current_theme, theme_color
from tests.ui.base import WindowTestCase


class BranchTraceTests(WindowTestCase):
    def setUp(self):
        super().setUp()
        self.window.resize(1400, 900)
        self.window.show()
        self.window.toggle_research()
        w = self.w = self.window.research_workspace
        self.space = dict(id="topic", name="研究路径", sources=[], runs=[])
        w.spaces.append(self.space)
        w.add_space_item(self.space["name"])
        w.space_list.setCurrentRow(len(w.spaces)-1)
        self.run = prepare_run(self.space, [], "比较研究", {"model": "fake"})
        self.space["runs"].append(self.run)
        w.active = self.space, self.run, RunLimit()
        w.show_detail((self.run, None, None), w.trace)
        self.state = dict(mode="research", goal="比较研究", phase="执行", path_step="tasks",
                          tasks=[dict(title=title, question=title, parallel=True, status="执行中",
                                      refs=[], answer="") for title in ("资料 A", "资料 B", "资料 C")])
        self.event("workflow", (deepcopy(self.state), []))
        for n in (1, 2, 3):
            self.event("trace", f"读取证据 · 文献 {n}", f"task-{n}")
        w.refresh_pending_trace()
        self.app.processEvents()

    def show_trace(self):
        self.w.select_detail_tab(self.w.trace)
        self.app.processEvents()

    def event(self, kind, value, node="plan"):
        self.w.on_event("run_event", dict(project_id=self.space["id"], run_id=self.run["id"],
                                          sequence=self.run.get("event_sequence", 0)+1,
                                          node_id=node, kind=kind, value=value))

    def test_chronological_trace_keeps_event_identity_across_midnight_and_ties(self):
        for event, stamp in zip(self.run["trace"], ("2026-12-25T00:00:01", "2026-12-24T23:59:59",
                                                    "2026-12-24T23:59:59")):
            event[0] = stamp
        self.show_trace()
        self.w.render_trace(self.run)
        trace = self.w.trace
        self.assertTrue(trace.by_time.isChecked())
        displayed = sorted(range(3), key=lambda i: trace.events_layout.indexOf(trace.rows[i]))
        self.assertEqual(displayed, [1, 2, 0])
        trace.rows[displayed[0]].tile.clicked.emit()
        self.assertIn((self.run["id"], 1), self.w.expanded_trace)
        self.assertEqual(trace.path_focus, "task-2")
        trace.by_branch.click()
        trace.by_time.click()
        self.assertEqual(trace.time_order, (1, 2, 0))

    def test_earlier_branch_reread_stays_distinct_from_a_retry(self):
        for task, parents in zip(self.state["tasks"], [[], [], [1]]):
            task.update(status="已完成", depends_on=parents, collect_only=True)
        self.state.update(path_step="check-3", reviews=[
            dict(id="check-1", batch=[1, 2], next_tasks=[3]),
            dict(id="check-2", batch=[3], followup=True, target=2, added=0,
                 new_refs=[3], reopened_refs=[3]),
            dict(id="check-3")])
        self.event("workflow", (deepcopy(self.state), []))
        self.event("trace", "补查结果 · 重新展开 1 段", "extra-2")
        self.w.refresh_pending_trace()
        self.app.processEvents()
        graph = self.w.graph
        self.assertIn(("task-2", "extra-2"), graph.data_links)
        self.assertIn(("task-1", "task-3"), graph.data_links)
        self.assertIn(("task-2", "check-2"), graph.data_links)
        self.assertNotIn(("extra-2", "task-2"), graph.connectors)
        self.assertIn("新增 0 段 · 重读 1 段", graph.buttons["extra-2"].node["input_text"])
        self.assertIn("重读 1 段（E3）", graph.buttons["extra-2"].toolTip())
        self.check_connections_avoid_cards()
        graph.buttons["extra-2"].click()
        self.assertIn("重读 1 段（E3）", self.w.trace.snapshot[2][-1][3])

    def test_workflow_clock_picks_up_first_event_after_panel_opens(self):
        timer = self.w.workflow_panel.duration
        run = dict(status="运行中", trace=[])
        timer.bind(run)
        self.assertEqual(timer.display.text(), "00:00")
        run["trace"].append(["2020-01-01T00:00:00", "任务规划"])
        timer.tick()
        self.assertNotEqual(timer.display.text(), "00:00")
        run["trace"].append(["2020-01-01T00:01:20", "已完成"])
        run["status"] = "已完成"
        timer.bind(run)
        self.assertEqual(timer.display.text(), "01:20")
        self.assertFalse(timer.clock.isActive())

    def test_burst_updates_graph_immediately_and_reuses_surrounding_rows(self):
        from unittest.mock import patch
        w = self.w
        self.show_trace()
        first = w.turn_rows[self.run["id"]][-1].thinking.rows[0]
        row = w.trace.rows[0]
        with patch.object(w, "render", wraps=w.render) as render, \
                patch.object(w, "render_chat", wraps=w.render_chat) as chat:
            self.event("trace_usage", {"prompt_tokens": 17}, "task-1")
            for status in ("已完成", "执行中", "已完成"):
                self.state["tasks"][0]["status"] = status
                self.event("workflow", (deepcopy(self.state), []))
                self.assertEqual(w.graph.buttons["task-1"].node["status"], status)
            render.assert_not_called()
            QTest.qWait(60)
            chat.assert_not_called()
        self.assertIs(w.turn_rows[self.run["id"]][-1].thinking.rows[0], first)
        self.assertIs(w.trace.rows[0], row)

    def test_siblings_usage_selection_and_themes(self):
        self.show_trace()
        self.w.trace.by_branch.click()
        w = self.w
        self.assertEqual(len(w.trace.running_rows), 3)
        self.event("trace_usage", {"prompt_tokens": 17}, "task-1")
        self.assertEqual(self.run["trace_usage"], {"0": {"prompt_tokens": 17}})
        w.graph.buttons["task-1"].click()
        w.trace.headers["task-2"].click()
        self.assertEqual(w.trace.open_nodes, {"task-1", "task-3"})
        self.assertTrue(w.graph.buttons["task-2"].selected)
        w.trace.by_time.click()
        self.assertTrue(all(not row.isHidden() for row in w.trace.rows))
        w.graph.buttons["task-1"].click()
        self.assertTrue(w.trace.by_time.isChecked())
        w.trace.rows[2].tile.clicked.emit()
        self.assertTrue(w.graph.buttons["task-3"].selected)
        self.assertEqual(w.trace.path_focus, "task-3")
        w.trace.by_branch.click()
        self.addCleanup(apply_theme, current_theme())
        for theme, width in [("cat", 1420), ("dark", 1190), ("naruto", 1050)]:
            apply_theme(theme)
            self.window.resize(width, 850)
            self.app.processEvents()
            buttons = list(w.graph.buttons.values())
            for i, button in enumerate(buttons):
                self.assertTrue(w.graph.rect().contains(button.geometry()))
                self.assertTrue(all(not button.geometry().intersects(b.geometry()) for b in buttons[:i]))
            self.assertFalse(w.graph.grab().isNull())
            self.assertTrue(w.trace.headers["task-3"].selected)

    def test_interleaved_streams_fold_and_resume_without_polluting_report(self):
        w = self.w
        _, reply, _, _, card = w.turn_rows[self.run["id"]]
        thinking = card.thinking
        self.event("task_chunk", "甲", "task-1")
        self.event("task_chunk", "乙", "task-2")
        self.event("task_chunk", "【E1】", "task-1")
        self.event("trace_model", dict(messages=[], response="内部模型记录"), "task-1")
        QTest.qWait(70)
        self.assertEqual([r.body.text() for r in thinking.rows[-2:]], ["甲【E1】 ▍", "乙 ▍"])
        self.assertFalse(reply.isVisible())
        thinking.toggle.click()
        self.event("task_chunk", "继续", "task-2")
        self.event("trace", "子任务结果 · 已完成", "task-1")
        self.state["tasks"][0].update(answer="甲【E2】", status="已完成")
        self.event("workflow", (deepcopy(self.state), []))
        QTest.qWait(70)
        self.assertTrue(thinking.body.isHidden())
        thinking.toggle.click()
        self.assertEqual([r.body.text() for r in thinking.rows[-2:]], ["甲【E2】", "乙继续 ▍"])
        self.assertNotIn("stream_answer", self.run)
        self.event("done", ("已停止", ""))
        self.assertFalse(thinking.toggle.isChecked())
        self.assertNotIn("结论报告", reply.text())
        thinking.toggle.click()
        self.assertTrue(any("甲【E2】" in r.body.text() for r in thinking.rows))
        self.assertFalse(any("乙继续" in r.body.text() or "内部模型记录" in r.body.text()
                             for r in thinking.rows))
        self.assertEqual(self.run["answer"], "")

    def test_live_tool_results_follow_until_reader_scrolls_and_restore_from_history(self):
        from lumileaf.research_agent.execution_path import trace_payload
        w = self.w
        w.show_sent_message(self.run)
        self.event("trace", "调用工具 · GET · 查询文献 · example.org", "task-1")
        self.event("trace", "工具结果 · 查询文献 · 返回 8 字符", "task-1")
        source = dict(kind="web", id="get", title="查询文献", tool="get", text="返回值 <b>原文</b>")
        self.state["tasks"][0].update(checkpoint=dict(evidence=[source]))
        self.event("workflow", (deepcopy(self.state), []))
        for i in range(24):
            self.event("trace", f"读取证据 · 本地文献 {i} · 2 段", "task-2")
        QTest.qWait(120)
        thinking = w.turn_rows[self.run["id"]][-1].thinking
        self.assertTrue(any(source["text"] in row.body.text() for row in thinking.rows))
        self.assertNotIn(source["text"], str(trace_payload(self.run)))
        bar = thinking.body.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        self.assertEqual(bar.value(), bar.maximum())
        bar.triggerAction(bar.SliderAction.SliderPageStepSub)
        position = bar.value()
        self.event("task_chunk", "增量内容" * 150, "task-2")
        QTest.qWait(100)
        self.assertEqual(position, bar.value())
        self.state["tasks"][0].pop("checkpoint")
        self.state["tasks"][0].update(status="已完成", refs=[1], answer="返回结果【E1】")
        self.event("workflow", (deepcopy(self.state), [source]))
        self.event("done", ("已完成", "最终答复【E1】"))
        w.render_discussion(None)
        w.render_discussion(self.space)
        _, reply, _, _, card = w.turn_rows[self.run["id"]]
        self.assertFalse(card.thinking.toggle.isChecked())
        self.assertIn("最终答复", reply.text())
        card.thinking.toggle.click()
        self.assertTrue(any(source["text"] in row.body.text() for row in card.thinking.rows))
        self.assertFalse(any("增量内容" in row.body.text() for row in card.thinking.rows))

    def test_discussion_footer_follows_sidebar_and_the_selected_run(self):
        w = self.w
        _, _, flow, trace, card = w.turn_rows[self.run["id"]]
        self.assertTrue(card.actions.isVisible())
        self.assertTrue(flow.isChecked())
        self.assertEqual((flow.text(), trace.text()), ("工作流", "执行追踪"))
        self.assertFalse(flow.icon().isNull() or trace.icon().isNull())
        trace.click()
        self.assertIs(w.tabs.currentWidget(), w.trace)
        self.assertTrue(trace.isChecked())
        self.assertFalse(flow.isChecked())
        w.sidebar_toggle.click()
        self.assertFalse(trace.isChecked())
        flow.click()
        self.assertTrue(w.detail_slot.isVisible())
        self.assertIs(w.tabs.currentWidget(), w.workflow_panel)
        self.assertTrue(flow.isChecked())
        w.select_detail_tab(w.content)
        self.assertFalse(flow.isChecked() or trace.isChecked())
        other = dict(self.run, id="second", status="已完成", answer="第二轮")
        self.space["runs"].append(other)
        w.render_discussion(self.space)
        other_trace = w.turn_rows[other["id"]][3]
        other_trace.click()
        self.assertIs(w.detail_run[0], other)
        self.assertTrue(other_trace.isChecked())
        self.assertFalse(trace.isChecked())
        trace.click()
        self.assertIs(w.detail_run[0], self.run)
        self.assertFalse(other_trace.isChecked())
        self.assertTrue(trace.isChecked())

    def test_long_stream_ends_at_footer_after_reflow_and_collapse(self):
        w = self.w
        w.show_sent_message(self.run)
        area = w.discussion_space
        bar = area.verticalScrollBar()
        _, _, _, trace, card = w.turn_rows[self.run["id"]]
        paragraph = ("记录历史版本并核验执行反馈，比较更新前后的上下文。"
                     "保留 BaseMemoryProvider 的 Encode / Store / Retrieve / Manage 接口【E43】。\n\n")
        for task in self.state["tasks"][:2]:
            task.update(status="已复用", answer=paragraph*14)
        self.event("workflow", (deepcopy(self.state), []))
        self.event("task_chunk", paragraph*12, "task-3")

        timeline = card.thinking.body
        inner = timeline.verticalScrollBar()

        def check_end():
            QTest.qWait(150)
            self.assertEqual(timeline.height(), min(timeline.MAX_HEIGHT, round(area.viewport().height() * .6)))
            self.assertGreater(inner.maximum(), timeline.height())
            self.assertEqual(inner.value(), inner.maximum())
            self.assertEqual(timeline.horizontalScrollBar().maximum(), 0)
            self.assertEqual(bar.maximum(), 0)
            end = trace.mapTo(area.viewport(), trace.rect().bottomLeft()).y()
            self.assertLess(end, area.viewport().height())
            last = card.thinking.rows[-1]
            bottom = last.mapTo(timeline.viewport(), last.rect().bottomLeft()).y()
            self.assertIn(timeline.viewport().height() - bottom, range(1, 12))
            return inner.maximum()

        narrow = check_end()
        w.sidebar_toggle.click()
        self.assertLess(check_end(), narrow)
        card.thinking.toggle.click()
        QTest.qWait(120)
        self.assertEqual(bar.maximum(), 0)
        card.thinking.toggle.click()
        check_end()
        self.event("done", ("已完成", "最终结论"))
        QTest.qWait(120)
        self.assertEqual(bar.maximum(), 0)
        self.assertTrue(timeline.isHidden())

    def test_thinking_rows_keep_independent_fold_state_across_stream_and_result(self):
        thinking = self.w.turn_rows[self.run["id"]][-1].thinking
        self.event("task_chunk", "第一条内容", "task-1")
        self.event("task_chunk", "第二条内容", "task-2")
        QTest.qWait(100)
        first, second = thinking.rows[-2:]
        initial = thinking.body.height()
        QTest.mouseClick(first.toggle, Qt.MouseButton.LeftButton)
        QTest.qWait(80)
        self.assertTrue(first.body.isHidden())
        self.assertTrue(first.title.isVisible())
        self.assertTrue(second.body.isVisible())
        self.assertLess(thinking.body.height(), initial)
        self.event("trace", "调用工具 · MCP · 文献检索", "task-2")
        self.event("task_chunk", "继续输出" * 200, "task-1")
        QTest.qWait(120)
        first, second = thinking.rows[-2:]
        self.assertTrue(first.body.isHidden())
        self.assertFalse(second.body.isHidden())
        self.assertEqual(thinking.body.verticalScrollBar().maximum(), 0)
        self.state["tasks"][0].update(answer="已完成的第一条", status="已完成")
        self.event("workflow", (deepcopy(self.state), []))
        self.event("trace", "子任务结果 · 已完成", "task-1")
        QTest.qWait(100)
        thinking.toggle.click()
        thinking.toggle.click()
        first = next(r for r in thinking.rows if r.body.text() == "已完成的第一条")
        self.assertTrue(first.body.isHidden())
        QTest.keyClick(first.toggle, Qt.Key.Key_Space)
        self.assertTrue(first.body.isVisible())

    def test_thinking_wheel_pauses_and_resumes_at_bottom(self):
        area = self.w.discussion_space
        thinking = self.w.turn_rows[self.run["id"]][-1].thinking
        timeline = thinking.body
        bar = timeline.verticalScrollBar()
        self.event("task_chunk", "研究资料" * 650, "task-1")
        QTest.qWait(140)
        self.assertGreater(bar.value(), 120)
        start = bar.value()
        outer = area.verticalScrollBar().value()
        def wheel(delta):
            event = QWheelEvent(QPointF(), QPointF(), QPoint(0, delta), QPoint(), Qt.MouseButton.NoButton,
                                Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.ScrollUpdate, False)
            self.app.sendEvent(timeline.viewport(), event)
        wheel(100)
        self.assertEqual(bar.value(), start - 100)
        self.assertEqual(area.verticalScrollBar().value(), outer)
        self.event("task_chunk", "继续" * 120, "task-1")
        QTest.qWait(110)
        self.assertEqual(bar.value(), start - 100)
        self.assertGreater(bar.maximum(), start)
        wheel(-bar.maximum())
        self.event("task_chunk", "继续" * 120, "task-1")
        QTest.qWait(110)
        self.assertEqual(bar.value(), bar.maximum())
        area.setFixedHeight(320)
        QTest.qWait(100)
        self.assertEqual(timeline.height(), round(area.viewport().height() * .6))
        self.assertEqual(bar.value(), bar.maximum())
        area.verticalScrollBar().setValue(0)
        wheel(-40)
        self.assertGreater(area.verticalScrollBar().value(), 0)

    def test_fold_batch_reopen_from_graph_and_switch_timeline(self):
        self.show_trace()
        self.w.trace.by_branch.click()
        w = self.w
        trace = w.trace
        group = trace.batches[("task-1", "task-2", "task-3")]
        self.assertTrue(group.header.opened)
        self.assertTrue(all(row.inline and row.marker.isHidden() for row in trace.rows))
        w.graph.buttons["task-2"].click()
        group.header.click()
        self.app.processEvents()
        self.assertFalse(trace.headers["task-2"].isVisible())
        self.assertFalse(group.header.opened)
        self.assertTrue(trace.headers["plan"].isVisible())
        self.event("trace", "原文回读 · 12 段", "task-2")
        w.refresh_pending_trace()
        self.app.processEvents()
        self.assertFalse(trace.rows[-1].isVisible())
        w.graph.buttons["task-2"].click()
        self.app.processEvents()
        self.assertTrue(group.header.opened)
        self.assertTrue(trace.headers["task-2"].isVisible())
        self.assertTrue(trace.rows[-1].isVisible())
        self.assertIs(trace.rows[-1].parentWidget(), trace.headers["task-2"].parentWidget())
        trace.rows[-1].tile.clicked.emit()
        self.app.processEvents()
        self.assertIn((self.run["id"], 3), w.expanded_trace)
        trace.by_time.click()
        self.app.processEvents()
        self.assertTrue(all(not row.inline and not row.marker.isHidden() for row in trace.rows))
        trace.by_branch.click()
        self.app.processEvents()
        self.assertTrue(trace.rows[-1].inline)
        self.assertTrue(trace.rows[-1].isVisible())

    def test_clicked_branch_and_event_stay_in_place(self):
        self.show_trace()
        self.w.trace.by_branch.click()
        trace = self.w.trace
        for n in (1, 2, 3):
            for i in range(16):
                self.event("trace", f"读取证据 · 文献 {n} 第 {i} 页", f"task-{n}")
        self.w.refresh_pending_trace()
        QTest.qWait(80)
        bar = trace.scroll.verticalScrollBar()
        def top(widget):
            return widget.mapTo(trace.scroll.viewport(), QPoint()).y()
        header = trace.headers["task-2"]
        bar.setValue(bar.value() + top(header) - 100)
        before = top(header)
        self.assertGreater(bar.value(), 0)
        for _ in range(2):
            QTest.mouseClick(header, Qt.MouseButton.LeftButton)
            QTest.qWait(80)
            self.assertAlmostEqual(top(header), before, delta=2)
        index = 19
        before = top(trace.rows[index])
        QTest.mouseClick(trace.rows[index].tile, Qt.MouseButton.LeftButton)
        QTest.qWait(80)
        self.assertAlmostEqual(top(trace.rows[index]), before, delta=2)
        self.assertFalse(trace.jump.isActive() or trace.follow_timer.isActive())
        bar.setValue(bar.value() + top(trace.rows[index]) - 45)
        before = top(trace.rows[index])
        self.event("trace", "读取证据 · 后台追加文献", "task-1")
        self.w.refresh_pending_trace()
        QTest.qWait(80)
        self.assertAlmostEqual(top(trace.rows[index]), before, delta=2)

    def test_terminal_state_and_legacy_timeline(self):
        self.show_trace()
        w = self.w
        self.event("done", ("已停止", ""), "task-2")
        self.assertEqual(w.graph.buttons["task-1"].node["status"], "已停止")
        self.assertEqual(w.graph.buttons["result"].node["status"], "未启动")
        self.assertEqual(w.trace.running_rows, [])
        old = deepcopy(self.run)
        old["id"] = "legacy"
        old["workflow"].pop("path_step")
        old.pop("trace_nodes")
        self.space["runs"].append(old)
        w.open_detail(QUrl("research-trace:1"))
        self.assertTrue(w.path_view.isHidden())
        self.assertTrue(w.trace.controls.isHidden())
        self.assertTrue(all(not row.isHidden() for row in w.trace.rows))
        w.open_detail(QUrl("research-trace:0"))
        self.assertEqual(w.trace.path_run, self.run["id"])
        self.assertEqual(w.path_view.run_id, self.run["id"])
        self.assertFalse(w.path_view.isHidden())

    def test_compact_delivery_workflow_and_export(self):
        from pathlib import Path
        from unittest.mock import patch
        w = self.w
        tasks = self.state["tasks"]
        for t, parents in zip(tasks, [[], [], [1, 2]]):
            t.update(status="已完成", refs=[1], cited=[1], depends_on=parents)
        self.state.update(phase="完成", path_step="result", quality="部分核实", gap="实验条件待核验",
                          claims=[dict(task=1, claim="原文支持", support="直接支持", refs=[1])],
                          reviews=[dict(id="check-1", followup=False)])
        evidence = [dict(kind="text", id="doc", title="本地材料", line=i, text=f"段落 {i}") for i in (1, 2)]
        self.event("workflow", (self.state, evidence))
        self.event("done", ("已完成", "结论【E1】【E1】"), "result")
        self.app.processEvents()
        self.assertIs(w.tabs.currentWidget(), w.workflow_panel)
        self.assertTrue(w.path_view.isVisible())
        _, reply, _, _, card = w.turn_rows[self.run["id"]]
        self.assertFalse(card.thinking.toggle.isChecked())
        self.assertIn("结论", reply.text())
        self.assertIn("research-content:0-1", reply.text())
        self.show_trace()
        self.w.trace.by_branch.click()
        self.assertFalse(w.trace.headers["task-3"].node["grouped"])
        self.assertEqual(w.graph.buttons["task-3"].node["depends_on"], ["task-1", "task-2"])
        w.trace.headers["task-3"].click()
        self.assertFalse(w.path_view.isHidden())
        self.assertTrue(w.graph.buttons["task-3"].selected)
        self.assertIn("回答引用 1 段", w.evidence_groups(self.space)[0]["subtitle"])
        self.run["workflow"]["mindmap"] = dict(title="旧脑图", branches=[])
        self.run["workflow"]["diagram"] = ["旧流程"]
        target = Path(self.temp.name) / "export.md"
        with patch("lumileaf.ui.research.QFileDialog.getSaveFileName", return_value=(str(target), "")):
            w.export_report(self.run)
        self.assertNotIn("脑图", target.read_text())
        for expected in ("主张核验", "部分核实", "直接支持", "实验条件待核验", "【E1】"):
            self.assertIn(expected, target.read_text())

    def test_new_parallel_flow_starts_at_source_without_resetting_siblings(self):
        graph = self.w.graph
        sibling, new = ("plan", "task-1"), ("plan", "task-2")
        origin = graph.flow_starts[sibling]
        self.state["tasks"][1]["status"] = "待执行"
        self.event("workflow", (deepcopy(self.state), []))
        self.assertNotIn(new, graph.flow_starts)
        graph.flow.setCurrentTime(750)
        self.state["tasks"][1]["status"] = "执行中"
        self.event("workflow", (deepcopy(self.state), []))
        self.assertEqual(graph.flow_starts[sibling], origin)
        self.assertEqual(graph.flow_starts[new], graph.flow.currentValue())

    def test_flow_follows_active_dependencies_and_stops_when_hidden(self):
        graph = self.w.graph
        running = graph.flow.State.Running
        stopped = graph.flow.State.Stopped
        self.assertEqual(graph.flow.state(), running)
        self.assertEqual(len(graph.flow_paths), 3)
        for t in self.state["tasks"]:
            t.update(status="已完成", depends_on=[])
        self.state["tasks"].append(dict(title="交叉分析", question="对照", depends_on=[1, 2, 3],
                                        status="执行中", refs=[], answer=""))
        self.event("workflow", (deepcopy(self.state), []))
        self.app.processEvents()
        self.assertEqual([path for path, _ in graph.flow_paths],
                         [graph.connectors[f"task-{n}", "task-4"][0] for n in (1, 2, 3)])

        def connector_frame(ms, key):
            graph.flow.setCurrentTime(ms)
            rect = graph.buttons[key].geometry()
            return graph.grab(QRect(rect.x(), rect.bottom()+1, rect.width(), graph.ROW_GAP)).toImage()

        self.assertNotEqual(connector_frame(300, "task-1"), connector_frame(900, "task-1"))
        self.assertEqual(connector_frame(300, "plan"), connector_frame(900, "plan"))
        self.assertEqual(connector_frame(300, "task-4"), connector_frame(900, "task-4"))
        graph.buttons["task-4"].click()
        self.assertEqual(graph.flow.state(), stopped)
        self.w.select_detail_tab(self.w.workflow_panel)
        self.w.work_tabs.setCurrentIndex(1)
        self.assertTrue(graph.isVisible())
        self.w.work_tabs.setCurrentIndex(0)
        self.assertEqual(graph.flow.state(), running)
        self.event("done", ("已停止", ""), "task-4")
        self.assertFalse(graph.flow_paths)
        self.assertEqual(graph.flow.state(), stopped)

    def test_vertical_workflow_scroll_and_preserve_dependencies(self):
        graph = self.w.graph
        view = self.w.path_view
        view.setFixedHeight(250)
        self.state["tasks"] = [
            dict(title="研究实现路径与可复现证据" * 2, question="测试", depends_on=parents,
                 status=status, refs=[], answer="")
            for parents, status in zip([[], [1], [1], [2, 3], [2, 3]],
                                       ["已完成", "执行中", "执行中", "待执行", "待执行"])
        ]
        self.event("workflow", (self.state, []))
        self.app.processEvents()
        edges = {(p, n["id"]) for layer in graph.layers for n in layer for p in n["depends_on"]}
        rect = {key: b.geometry() for key, b in graph.buttons.items()}
        self.assertEqual(set(graph.connectors), edges)
        self.assertEqual(len(graph.flow_paths), 2)
        # Two tasks sharing both inputs should join and split on one trunk.
        for parent in ("task-2", "task-3"):
            for child in ("task-4", "task-5"):
                line, _ = graph.connectors[parent, child]
                middle = line.pointAtPercent(.5)
                self.assertAlmostEqual(middle.x(), graph.rect().center().x(), delta=1)
        for a, b in (("task-2", "task-3"), ("task-4", "task-5")):
            self.assertEqual(rect[a].top(), rect[b].top())
            self.assertLess(rect[a].right(), rect[b].left())
        self.assertGreaterEqual(min(r.top() for r in rect.values()), 16)
        self.assertGreaterEqual(graph.height() - max(r.bottom()+1 for r in rect.values()), 16)
        self.assertTrue(all(rect[parent].bottom() < rect[child].top() for parent, child in edges))
        self.assertGreater(view.horizontalScrollBar().maximum(), 0)
        bar = view.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        view.pan.stop()
        bar.setValue(0)
        plan = graph.buttons["plan"]
        QTest.mousePress(plan, Qt.MouseButton.LeftButton, pos=QPoint(24, 40))
        QTest.mouseMove(plan, QPoint(24, -30))
        QTest.mouseRelease(plan, Qt.MouseButton.LeftButton, pos=QPoint(24, -30))
        self.assertGreater(bar.value(), 0)
        self.assertFalse(plan.selected)
        position = bar.value()
        pointer = QPointF(18, 18)
        for pixels, expected in ((QPoint(0, -54), position+54), (QPoint(2, -65), position+119)):
            wheel = QWheelEvent(pointer, view.viewport().mapToGlobal(pointer), pixels, QPoint(),
                                Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                                Qt.ScrollPhase.ScrollUpdate, False)
            self.app.sendEvent(view.viewport(), wheel)
            self.assertTrue(wheel.isAccepted())
            self.assertEqual(bar.value(), expected)
        self.show_trace()
        self.w.trace.by_branch.click()
        self.w.trace.headers["result"].click()
        self.w.select_detail_tab(self.w.workflow_panel)
        self.app.processEvents()
        result = graph.buttons["result"]
        self.assertTrue(result.selected)
        self.assertTrue(view.viewport().rect().contains(result.mapTo(view.viewport(), result.rect().center())))
        original_height = view.height()
        view.setFixedWidth(285)
        self.app.processEvents()
        self.assertEqual(view.height(), original_height)
        self.assertGreater(graph.width(), view.viewport().width())
        self.assertEqual(graph.buttons["plan"].width(), rect["plan"].width())

    def test_three_parallel_cards_fit_a_medium_sidebar_after_resize(self):
        view = self.w.path_view
        view.setFixedWidth(535)
        self.app.processEvents()
        self.assertEqual(view.horizontalScrollBar().maximum(), 0)
        row = [self.w.graph.buttons[f"task-{n}"].geometry() for n in (1, 2, 3)]
        self.assertTrue(all(a.right() < b.left() for a, b in zip(row, row[1:])))
        self.assertLess(row[-1].right(), view.viewport().width())
        self.check_connections_avoid_cards()

    def test_four_siblings_share_one_row_and_join_below_even_in_narrow_sidebar(self):
        graph, view = self.w.graph, self.w.path_view
        self.state["tasks"] = [
            dict(title=title, question=title, depends_on=[] if i < 4 else [1, 2, 3, 4],
                 status="已完成" if i < 4 else "执行中", refs=[], answer="")
            for i, title in enumerate(["提取 ACE 的上下文增量更新与压缩机制", "提取 SkillOpt 的候选技能门控",
                                       "核对 Harness² 与 Raven 的可编辑边界", "提取 MUSE-AutoSkill 与 MemEvolve 的记忆管理机制",
                                       "交叉分析"])
        ]
        self.event("workflow", (deepcopy(self.state), []))
        for width in (340, 285, 420):
            view.setFixedWidth(width)
            self.app.processEvents()
            nodes = [graph.buttons[f"task-{n}"] for n in range(1, 6)]
            row, join = nodes[:4], nodes[4]
            self.assertEqual(len({(b.y(), b.height(), b.width()) for b in row}), 1)
            self.assertTrue(all(a.geometry().right() < b.x() for a, b in zip(row, row[1:])))
            self.assertTrue(all(graph.buttons["plan"].geometry().bottom() < b.y() and
                                b.geometry().bottom() < join.y() for b in row))
            self.assertLessEqual(abs(row[0].x()+row[-1].geometry().right()-2*join.geometry().center().x()), 2)
            self.assertGreater(view.horizontalScrollBar().maximum(), 0)
            for button in row:
                self.assertEqual(button.width(), 222)
                self.assertIn(button.node["title"], button.accessibleName())
                self.assertIn(("plan", button.node["id"]), graph.connectors)
                self.assertIn((button.node["id"], "task-5"), graph.moving_edges)
            self.check_connections_avoid_cards()

    def test_pan_moves_all_levels_and_navigation_returns_to_live_task(self):
        w = self.w
        view, graph = w.path_view, w.graph
        nav = w.workflow_panel.navigation
        for task in self.state["tasks"]:
            task.update(status="已完成", depends_on=[])
        self.state["tasks"].append(dict(title="分析", question="分析", depends_on=[1, 2, 3],
                                        status="执行中", refs=[], answer=""))
        self.event("workflow", (deepcopy(self.state), []))
        self.app.processEvents()
        self.assertTrue(nav.isVisible())
        self.assertEqual([b.text() for b in nav.keys if b.isVisible()], list("ABC"))
        bar = view.horizontalScrollBar()
        nav.keys[0].click()
        self.assertEqual(bar.value(), 0)
        def positions():
            return [b.mapTo(view.viewport(), b.rect().center()).x() for b in graph.buttons.values()]
        start = positions()
        for pixels, modifier in [(QPoint(-35, 0), Qt.KeyboardModifier.NoModifier),
                                 (QPoint(0, -35), Qt.KeyboardModifier.ShiftModifier)]:
            wheel = QWheelEvent(QPointF(), QPointF(), pixels, QPoint(), Qt.MouseButton.NoButton,
                                modifier, Qt.ScrollPhase.ScrollUpdate, False)
            self.app.sendEvent(view.viewport(), wheel)
        self.assertEqual([a-b for a,b in zip(start, positions())], [70]*len(start))
        self.event("workflow", (deepcopy(self.state), []))
        self.assertEqual(bar.value(), 70)
        nav.keys[2].click()
        self.assertEqual(bar.value(), bar.maximum())
        nav.locate.click()
        self.assertLessEqual(abs(bar.value()*2-bar.maximum()), 2)
        nav.prev.click()
        self.assertEqual(bar.value(), 0)
        self.assertFalse(nav.prev.isEnabled())
        nav.next.click()
        self.assertGreater(bar.value(), 0)
        self.assertIs(w.tabs.currentWidget(), w.workflow_panel)

    def test_expanding_detail_preserves_canvas_center_and_restores_split(self):
        w = self.w
        sizes = w.split.sizes()
        w.workflow_panel.navigation.keys[1].click()
        bar = w.path_view.horizontalScrollBar()
        w.detail_expand.click()
        self.app.processEvents()
        self.assertGreater(w.split.sizes()[2], sizes[2])
        self.assertLessEqual(abs(bar.value()*2 - bar.maximum()), 2)
        self.assertTrue(w.tabs.rect().contains(w.detail_expand.mapTo(w.tabs, w.detail_expand.rect().center())))
        w.detail_expand.click()
        self.app.processEvents()
        self.assertEqual(w.split.sizes(), sizes)

    def test_wide_level_scrolls_horizontally_and_follows_active_sibling(self):
        view = self.w.path_view
        view.setFixedWidth(320)
        self.state["tasks"] = [
            dict(title=f"研究分支 {i}", question="测试", depends_on=[], status="待执行", refs=[], answer="")
            for i in range(8)]
        self.event("workflow", (deepcopy(self.state), []))
        self.app.processEvents()
        horizontal = view.horizontalScrollBar()
        self.assertGreater(horizontal.maximum(), 0)
        self.state["tasks"][-1]["status"] = "执行中"
        self.event("workflow", (deepcopy(self.state), []))
        self.app.processEvents()
        last = self.w.graph.buttons["task-8"]
        self.assertEqual(last.y(), self.w.graph.buttons["task-1"].y())
        self.assertTrue(view.viewport().rect().contains(last.mapTo(view.viewport(), last.rect().center())))
        start = horizontal.value()
        QTest.mousePress(last, Qt.MouseButton.LeftButton, pos=QPoint(10, 10))
        QTest.mouseMove(last, QPoint(55, 10))
        QTest.mouseRelease(last, Qt.MouseButton.LeftButton, pos=QPoint(55, 10))
        self.assertLess(horizontal.value(), start)
        self.assertFalse(last.selected)

    def test_state_changes_reuse_geometry_and_manual_scroll_interrupts_follow(self):
        from unittest.mock import patch
        w, graph = self.w, self.w.graph
        view = w.path_view
        view.setFixedHeight(220)
        bar = view.verticalScrollBar()
        self.state["tasks"] = [
            dict(title=f"任务 {i}", question="测试", depends_on=[i] if i else [],
                 status="执行中" if i == 0 else "待执行", refs=[], answer="")
            for i in range(5)]
        self.event("workflow", (deepcopy(self.state), []))
        self.app.processEvents()
        geometry = {key: b.geometry() for key, b in graph.buttons.items()}
        with patch.object(graph, "arrange", wraps=graph.arrange) as arrange, patch.object(w.store, "save") as save:
            for task in self.state["tasks"]:
                task["status"] = "已完成"
            self.state["tasks"][-1]["status"] = "执行中"
            self.event("workflow", (deepcopy(self.state), []))
            self.assertEqual(geometry, {key: b.geometry() for key, b in graph.buttons.items()})
            self.assertEqual(graph.flow_paths[0][0], graph.connectors["task-4", "task-5"][0])
            self.assertEqual(view.pan.state(), view.pan.State.Running)
            view.pan.setCurrentTime(60)
            self.assertGreater(bar.value(), 0)
            self.assertLess(bar.value(), view.pan.endValue())
            bar.triggerAction(bar.SliderAction.SliderSingleStepSub)
            self.assertEqual(view.pan.state(), view.pan.State.Stopped)
            before = bar.value()
            self.event("workflow", (deepcopy(self.state), []))
            self.assertEqual(bar.value(), before)
            arrange.assert_not_called()
            save.assert_not_called()
            self.assertTrue(w.trace_save.isActive())
            self.event("done", ("已停止", ""))
            save.assert_called_once()
            self.assertFalse(w.trace_save.isActive())

    def test_batch_reviews_stay_between_inputs_and_unassigned_descendants(self):
        graph = self.w.graph
        self.state.update(tasks=[
            dict(title=f"任务 {i}", question="研究", depends_on=parents, refs=[], answer="",
                 status="已完成" if i <= 2 else "待执行")
            for i, parents in enumerate([[], [], [1, 2], [3]], 1)
        ], requirements=[dict(id=1, text="方案", status="待核对", refs=[])],
            path_step="check-1", reviews=[dict(id="check-1", batch=[1, 2])],
            path_transitions=[dict(target="check-1", sources=["task-1", "task-2"])])
        for step in (1, 2):
            if step == 2:
                self.state["reviews"][0]["next_tasks"] = [3]
                self.state["tasks"][2]["status"] = "部分完成"
                self.state["reviews"].append(dict(id="check-2", batch=[3]))
                self.state["path_step"] = "check-2"
                self.state["path_transitions"].extend([
                    dict(target="task-3", sources=["check-1"]), dict(target="check-2", sources=["task-3"])])
            self.event("workflow", (deepcopy(self.state), []))
            self.app.processEvents()
            chain = ["check-1", "task-3"] + (["check-2"] if step == 2 else []) + ["task-4", "draft", "audit", "result"]
            join = {("task-1", "check-1"), ("task-2", "check-1")}
            self.assertEqual(set(graph.connectors), {("plan", "task-1"), ("plan", "task-2")} |
                             join | set(zip(chain, chain[1:])))
            self.assertEqual(set(graph.moving_edges), join if step == 1 else {("task-3", "check-2")})
            for (src, dst), (line, _) in graph.connectors.items():
                a, b = graph.buttons[src].geometry(), graph.buttons[dst].geometry()
                self.assertLess(a.bottom(), b.top())
                self.assertLessEqual(b.top() - a.bottom() - 1, graph.BRANCH_GAP)
                self.assertLessEqual(line.boundingRect().width(), abs(a.center().x() - b.center().x()))
            self.check_connections_avoid_cards()

    def test_cross_column_connections_avoid_cards(self):
        graph = self.w.graph
        self.state["tasks"] = [
            dict(title="验证", question="验证", depends_on=parents,
                 status="执行中" if i == 2 else "已完成", refs=[], answer="")
            for i, parents in enumerate([[], [1], [2], [3], [1, 4]])
        ]
        self.event("workflow", (self.state, []))
        self.app.processEvents()
        path, pending = graph.connectors["task-2", "task-3"]
        self.assertFalse(pending)
        self.assertGreater(path.currentPosition().y(), path.pointAtPercent(0).y())
        self.assertIn(path, [p for p, _ in graph.flow_paths])
        self.assertIn(("task-1", "task-5"), graph.connectors)
        self.assertGreaterEqual(graph.connectors["task-1", "task-5"][0].boundingRect().top(), 16)
        self.check_connections_avoid_cards()

    def check_connections_avoid_cards(self):
        graph = self.w.graph
        # Intersect the drawn stroke, since Qt implicitly closes open paths for fill tests.
        stroker = QPainterPathStroker()
        stroker.setWidth(1.5)
        paths = {edge: line for edge, (line, _) in graph.connectors.items()}
        paths.update(graph.data_links)
        for edge, line in paths.items():
            stroke = stroker.createStroke(line)
            for key, button in graph.buttons.items():
                if key not in edge:
                    self.assertFalse(stroke.intersects(button.geometry().toRectF()), (edge, key))

    def test_inflight_controls_and_stale_publication(self):
        w = self.w
        limit = w.active[2]
        w.composer.setPlainText("暂停研究")
        QTest.keyClick(w.composer, Qt.Key.Key_Return)
        self.assertTrue(limit.paused.is_set())
        self.assertFalse(w.graph.flow_paths)
        self.assertIn("已暂停", w.turn_rows[self.run["id"]][1].text())
        w.composer.setPlainText("继续研究")
        QTest.keyClick(w.composer, Qt.Key.Key_Return)
        self.assertFalse(limit.paused.is_set())
        self.assertTrue(w.graph.flow_paths)
        w.on_event("run_event", dict(project_id=self.space["id"], run_id=self.run["id"],
                                     epoch=0, sequence=500, kind="done", value=("已完成", "old epoch")))
        self.assertIsNotNone(w.active)
        w.stop_run()
        self.assertFalse(w.graph.flow_paths)
        self.event("answer_layout", ["stale"])
        self.event("full_mindmap", {"label": "stale"})
        self.event("done", ("已完成", "late result"))
        self.assertEqual(self.run["status"], "已停止")
        self.assertEqual(self.run["answer"], "")
        self.assertNotIn("full_mindmap", self.run)
        self.assertNotIn("answer_layout", self.run)

    def await_preview(self):
        preview = self.w.report_scroll.widget().preview
        for _ in range(500):
            if preview.ready or preview.failure:
                break
            QTest.qWait(20)
        self.assertTrue(preview.ready, preview.failure)
        return preview

    def report_js(self, script):
        result = []
        self.await_preview().web.page().runJavaScript(script, result.append)
        for _ in range(100):
            if result:
                return result[0]
            QTest.qWait(10)
        self.fail("报告网页未响应")

    def test_report_reuses_layout_and_keeps_disclosures_independent(self):
        w = self.w
        self.state.update(phase="完成", path_step="result", quality="已核实", gap="仍需环境复测",
                          requirements=[dict(text="原理核验", status="已满足", refs=[1])],
                          publication=dict(verdict="PASS", cited=[1]))
        evidence = [dict(kind="text", id="paper", title="原文", line=1, text="支持材料")]
        self.event("workflow", (deepcopy(self.state), evidence))
        self.event("answer_layout", dict(blocks=["原理说明【E1】"], layout=dict(groups=[
            dict(component="Callout", items=[dict(title="核心判断", blocks=[0])])])))
        self.event("done", ("已完成", "原理说明【E1】"), "result")
        self.assertEqual([w.work_tabs.tabText(i) for i in range(w.work_tabs.count())],
                         ["研究讨论", "引用矩阵", "研究报告", "执行记录", "知识库"])
        _, reply, _, _, card = w.turn_rows[self.run["id"]]
        self.assertFalse(card.thinking.body.isVisible())
        self.assertEqual(reply.text().count("research-report:0"), 1)
        self.assertTrue(any("原理说明" in x.text() for x in card.findChildren(QLabel)))
        reply.linkActivated.emit("research-report:0")
        self.app.processEvents()
        page = w.report_scroll.widget()
        self.assertTrue(page.isVisible())
        body = self.report_js("document.querySelector('article').innerText")
        self.assertIn("核心判断", body)
        self.assertEqual(body.count("原理说明"), 1)
        self.assertNotIn("原理核验", body)
        self.assertIs(page.layout().itemAt(page.layout().count() - 1).widget(), page.questions)
        self.assertGreater(page.questions.y(), page.preview.geometry().bottom())
        self.report_js("document.querySelector('.cite').click()")
        QTest.qWait(60)
        self.assertEqual(w.detail_run[1], 1)
        self.assertFalse(page.questions.content.isVisible())
        w.work_tabs.setCurrentIndex(1)
        self.app.processEvents()
        row = w.evidence_matrix.group_rows[0]
        review = row["review"]
        self.assertTrue(review.isVisible())
        self.assertFalse(review.content.isVisible())
        QTest.mouseClick(review.toggle, Qt.MouseButton.LeftButton)
        self.assertTrue(review.content.isVisible())
        goal = next(x for x in review.content.findChildren(QLabel) if "原理核验" in x.text())
        self.assertIn("research-content:0-1", goal.text())
        opened = []
        w.evidence_matrix.anchorClicked.connect(lambda url: opened.append(url.toString()))
        goal.linkActivated.emit("research-content:0-1")
        self.assertEqual(opened, ["research-content:0-1"])
        row["header"].click()
        self.assertFalse(review.isVisible())
        row["header"].click()
        self.assertTrue(review.content.isVisible())
        w.work_tabs.setCurrentIndex(2)
        self.assertFalse(page.questions.content.isVisible())
        page.questions.toggle.click()
        w.render_chat()
        self.assertTrue(page.questions.content.isVisible())
        self.assertTrue(any("仍需环境复测" in x.text() and "research-followup:0-" in x.text()
                            for x in page.questions.content.findChildren(QLabel)))
        w.reset_turn_tab(2)
        self.assertTrue(w.report_history.isVisible())
        w.report_history.findChild(QPushButton).click()
        for url in ("research-conclusion:0", "research-report:0"):
            page = w.report_scroll.widget()
            self.assertFalse(page.questions.toggle.isChecked())
            page.questions.toggle.click()
            w.open_detail(QUrl(url))
        self.assertFalse(w.report_scroll.widget().questions.content.isVisible())
        next(b for b in w.report_panel.findChildren(QPushButton) if b.text() == "查看 Trace").click()
        self.assertEqual(w.work_tabs.currentIndex(), 0)
        self.assertEqual(w.trace.path_run, self.run["id"])

    def test_report_leads_with_answer_and_flows_across_chapters(self):
        from lumileaf.research_agent.answer_layout import layout_blocks, local_layout
        answer = ("**两种方法的主要差异是检索范围。**\n\n比较条件。\n\n"
                  "## 检索范围与召回率\n\n" + "召回率的变化。" * 26 +
                  "\n\n## 计算成本与适用条件\n\n" + "适用条件的差异。" * 26)
        self.event("answer_layout", local_layout(layout_blocks(answer, force=True)))
        self.event("done", ("已完成", answer))
        card = self.w.turn_rows[self.run["id"]][-1]
        headings = card.findChildren(QLabel, "ReportSectionTitle")
        self.assertEqual([h.parent().objectName() for h in headings], ["ResearchLayoutText"] * 2)
        self.w.open_detail(QUrl("research-report:0"))
        self.assertEqual(self.report_js("document.querySelector('.lead').innerText.trim()"), "两种方法的主要差异是检索范围。")
        self.assertTrue(self.report_js("""
            document.querySelector('.lead').getBoundingClientRect().bottom <=
            document.querySelector('nav').getBoundingClientRect().top
        """))
        self.assertEqual(self.report_js("document.querySelector('.intro').innerText.trim()"), "比较条件。")
        self.assertEqual(self.report_js("document.querySelectorAll('.chapter').length"), 2)
        self.assertTrue(self.report_js("""
            [...document.querySelectorAll('.lead,.chapter')].every(section=>{
                const style=getComputedStyle(section);
                return style.borderTopWidth==='0px' && style.borderRadius==='0px'
                    && style.backgroundColor==='rgba(0, 0, 0, 0)';
            })
        """))
        self.assertTrue(self.report_js("""
            [...document.querySelectorAll('nav a')].every(link=>
                document.querySelector(link.hash).textContent===link.textContent)
        """))

    def test_sidebar_toggle_and_report_wheel_keep_table_in_view(self):
        row = "| 方案 | " + "实验条件" * 26 + " |\n"
        table = "| 方法 | 应用 |\n| --- | --- |\n" + row * 23
        blocks = [table, table]
        groups = [dict(component="Table", items=[dict(title=f"测试 {n}", blocks=[n])]) for n in range(2)]
        self.event("answer_layout", dict(blocks=blocks, layout=dict(groups=groups)))
        self.event("done", ("已完成", "\n\n".join(blocks)))
        w = self.w
        w.open_detail(QUrl("research-report:0"))
        w.split.setSizes([240, 700, 365])
        QTest.qWait(100)
        sizes = w.split.sizes()
        page = w.report_scroll.widget()
        web = self.await_preview().web
        self.assertEqual(self.report_js("document.querySelectorAll('table').length"), 2)
        self.report_js("document.querySelectorAll('table')[1].scrollIntoView()")
        start = self.report_js("window.scrollY")
        self.assertGreater(start, 0)
        pointer = web.mapTo(self.window, QPoint(80, 100))
        QTest.wheelEvent(self.window.windowHandle(), pointer, QPoint(0, -120))
        QTest.qWait(320)
        self.assertGreater(self.report_js("window.scrollY"), start)
        height = self.report_js("document.querySelector('table').offsetHeight")
        QTest.mouseClick(w.sidebar_toggle, Qt.MouseButton.LeftButton)
        QTest.qWait(180)
        self.assertTrue(w.detail_slot.isHidden())
        self.assertEqual(w.sidebar_toggle.toolTip(), "展开右侧栏")
        self.assertGreater(w.split.sizes()[1], sizes[1])
        self.assertLess(self.report_js("document.querySelector('table').offsetHeight"), height)
        self.assertIs(w.report_scroll.widget(), page)
        self.assertTrue(self.report_js("document.querySelectorAll('table')[1].getBoundingClientRect().top < innerHeight"))
        w.sidebar_toggle.click()
        QTest.qWait(100)
        self.assertEqual(w.split.sizes(), sizes)
        self.assertEqual(w.work_tabs.currentIndex(), 2)
        w.sidebar_toggle.click()
        w.open_detail(QUrl("research-content:0"))
        self.assertTrue(w.detail_slot.isVisible())
        self.assertFalse(w.sidebar_toggle.isChecked())
        self.assertIs(w.tabs.currentWidget(), w.content)

    def test_report_falls_back_to_markdown_for_invalid_layout(self):
        self.event("answer_layout", dict(blocks=["错误排版"], layout=dict(groups=[])))
        self.event("done", ("已完成", "历史结果\n\n|甲|乙|\n|---|---|\n|A|B|"))
        self.w.open_detail(QUrl("research-report:0"))
        page = self.w.report_scroll.widget()
        body = self.report_js("document.querySelector('article').innerText")
        self.assertIn("历史结果", body)
        self.assertNotIn("错误排版", body)
        self.assertNotIn("|", body)
        self.assertEqual(self.report_js("document.querySelectorAll('table').length"), 1)
        self.assertIs(page.layout().itemAt(page.layout().count() - 1).widget(), page.questions)
        self.assertFalse(page.questions.isVisible())

    def test_unpublished_report_and_followup_preserve_draft(self):
        from pathlib import Path
        from unittest.mock import patch
        w = self.w
        self.state.update(phase="未发布", path_step="audit", requirements=[dict(text="机制", status="待核对")],
                          draft="未审草稿", withheld="等待核对", issue_ledger=[
                              dict(id="I01", status="待修订", reason="顺序相反", rounds=[1, 2])])
        self.event("workflow", (deepcopy(self.state), []))
        self.event("answer_layout", dict(blocks=["未审草稿"], layout=dict(groups=[
            dict(component="Callout", items=[dict(title="草稿", blocks=[0])])])))
        self.event("done", ("未发布", "等待核对"), "audit")
        w.open_detail(QUrl("research-report:0"))
        self.app.processEvents()
        self.assertEqual(w.work_tabs.currentIndex(), 2)
        page = w.report_scroll.widget()
        self.assertFalse(page.questions.content.isVisible())
        self.assertTrue(any("等待核对" in x.text() and x.isVisible() for x in page.findChildren(QLabel)))
        self.assertFalse(any("未审草稿" in x.text() for x in page.findChildren(QLabel)))
        page.questions.toggle.click()
        self.app.processEvents()
        issue = next(x for x in page.questions.content.findChildren(QLabel) if "顺序相反" in x.text())
        self.assertTrue(issue.isVisible())
        self.assertIn("research-followup:0-3", issue.text())
        target = Path(self.temp.name) / "report.md"
        page.questions.toggle.click()
        with patch("lumileaf.ui.research.QFileDialog.getSaveFileName", return_value=(str(target), "")):
            next(b for b in w.report_panel.findChildren(QPushButton) if b.text() == "导出报告").click()
        self.assertIn("I01", target.read_text())
        self.assertNotIn("未审草稿", target.read_text())
        w.composer.setPlainText("保留原话")
        page.questions.toggle.click()
        issue.linkActivated.emit("research-followup:0-3")
        self.assertIn("顺序相反", w.composer.toPlainText())
        self.assertTrue(w.composer.toPlainText().startswith("保留原话"))
        self.assertIsNone(w.active)

    def test_export_reports_final_path_and_opens_file_or_folder(self):
        from pathlib import Path
        from unittest.mock import patch
        from PySide6.QtWidgets import QMessageBox
        self.run.update(status="已完成", question="报告/路径？", answer="可导出的正式回答")
        self.w.open_detail(QUrl("research-report:0"))
        button = next(b for b in self.w.report_panel.findChildren(QPushButton) if b.text() == "导出报告")
        root = Path(self.temp.name)
        for ext, selected, action in [(".html", "", "打开所在文件夹"), (".md", "Markdown (*.md)", "打开文件")]:
            with patch("lumileaf.ui.research.QFileDialog.getSaveFileName",
                       return_value=(str(root / "研究 结果 v1.2"), selected)) as save:
                button.click()
            suggested = Path(save.call_args.args[2])
            self.assertTrue(suggested.is_absolute())
            self.assertIn("报告 路径", suggested.name)
            self.await_preview()
            self.app.processEvents()
            path = root / ("研究 结果 v1.2" + ext)
            text = path.read_text(encoding="utf-8")
            self.assertIn("可导出的正式回答", text)
            self.assertEqual(text.startswith("<!doctype html>"), ext == ".html")
            box = next(b for b in self.window.findChildren(QMessageBox) if b.isVisible())
            self.assertIn(str(path), box.informativeText())
            with patch("lumileaf.ui.research.QDesktopServices.openUrl") as open_url:
                next(b for b in box.buttons() if b.text() == action).click()
                target = root if action == "打开所在文件夹" else path
                open_url.assert_called_once_with(QUrl.fromLocalFile(str(target)))
            self.app.processEvents()
        self.assertFalse(self.errors)

    def test_preview_export_reuses_document_and_prints_after_diagrams(self):
        import fitz
        from pathlib import Path
        from unittest.mock import patch
        from PySide6.QtWidgets import QMessageBox
        from tests.ui.research.test_report_tools import sample
        self.run.update(sample())
        w = self.w
        w.open_detail(QUrl("research-report:0"))
        root = Path(self.temp.name)
        with patch("lumileaf.ui.research.QFileDialog.getSaveFileName",
                   return_value=(str(root / "paper"), "PDF 文档 (*.pdf)")):
            w.export_report(self.run)
        preview = self.await_preview()
        self.assertEqual(self.report_js("document.querySelectorAll('.figure svg').length"), 1)
        self.assertEqual(self.report_js("document.querySelectorAll('.ve-bars').length"), 2)
        for _ in range(500):
            if not preview.printing:
                break
            QTest.qWait(20)
        self.assertFalse(self.errors)
        with fitz.open(root / "paper.pdf") as pdf:
            self.assertIn("验证方案", "".join(page.get_text() for page in pdf))
        next(b for b in self.window.findChildren(QMessageBox) if b.isVisible()).reject()
        with patch("lumileaf.ui.research.QFileDialog.getSaveFileName",
                   return_value=(str(root / "paper.html"), "")):
            w.export_report(self.run)
        self.assertEqual((root / "paper.html").read_bytes(), preview.path.read_bytes())
        next(b for b in self.window.findChildren(QMessageBox) if b.isVisible()).reject()
        self.assertFalse(w.report_panel.findChildren(QComboBox))
        self.addCleanup(apply_theme, current_theme())
        self.assertTrue(self.window.change_theme("naruto"))
        updated = self.await_preview()
        self.assertIsNot(updated, preview)
        background = "--bg:" + theme_color("#0b1019", "naruto")
        self.assertIn(background, updated.path.read_text(encoding="utf-8"))
        self.assertNotIn(background, (root / "paper.html").read_text(encoding="utf-8"))
        self.space["research_policy"] = {"local_tools": []}
        with patch("lumileaf.ui.research.QFileDialog.getSaveFileName",
                   return_value=(str(root / "restricted.html"), "")):
            w.export_report(self.run)
        restricted = self.await_preview()
        self.assertFalse(restricted.tools)
        self.assertEqual((root / "restricted.html").read_bytes(), restricted.path.read_bytes())

    def test_export_cancel_overwrite_and_write_errors(self):
        from pathlib import Path
        from unittest.mock import patch
        from PySide6.QtWidgets import QMessageBox
        self.run.update(status="已完成", answer="正式回答")
        root = Path(self.temp.name)
        existing = root / "已有报告.html"
        existing.write_text("保留")
        with patch("lumileaf.ui.research.QFileDialog.getSaveFileName",
                   return_value=(str(existing.with_suffix("")), "")), \
                patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
            self.w.export_report(self.run)
        self.assertEqual(existing.read_text(), "保留")
        self.assertFalse(self.errors)
        for ext in (".md", ".html"):
            missing = root / "不存在" / ("报告" + ext)
            with patch("lumileaf.ui.research.QFileDialog.getSaveFileName", return_value=(str(missing), "")):
                self.w.export_report(self.run)
            if ext == ".html":
                self.await_preview()
            self.app.processEvents()
            self.assertIn(str(missing), self.errors.pop())
            self.assertFalse(any(b.isVisible() for b in self.window.findChildren(QMessageBox)))

    def test_limited_report_contains_only_published_evidence(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        self.run.update(status="部分完成", answer="原理【E2】", evidence=[
            dict(kind="text", id="1", line=1, title="未采用", text="excluded"),
            dict(kind="text", id="2", line=1, title="采用", text="original")])
        self.run["workflow"].update(
            requirements=[dict(text="了解原理", status="已满足", refs=[2])],
            draft="secret draft", publication=dict(verdict="LIMITED", cited=[2]))
        self.run["workflow"]["tasks"][0]["answer"] = "unreviewed finding"
        self.run["answer_layout"] = dict(blocks=["secret draft"], layout=dict(groups=[
            dict(component="Callout", items=[dict(title="草稿", blocks=[0])])]))
        self.w.open_detail(QUrl("research-report:0"))
        page = self.w.report_scroll.widget()
        self.assertIn("原理", self.report_js("document.querySelector('article').innerText"))
        self.assertNotIn("secret draft", page.preview.path.read_text(encoding="utf-8"))
        self.assertFalse(any("secret draft" in x.text() for x in page.findChildren(QLabel)))
        with TemporaryDirectory() as root:
            path = Path(root) / "report.md"
            with patch("lumileaf.ui.research.QFileDialog.getSaveFileName", return_value=(str(path), "")):
                self.w.export_report(self.run)
            text = path.read_text(encoding="utf-8")
            self.assertIn("限定交付", text)
            self.assertIn("【E2】", text)
            self.assertIn("original", text)
            for raw in ("excluded", "unreviewed finding", "secret draft"):
                self.assertNotIn(raw, text)

    def test_rechecks_return_to_original_cards_and_keep_trace_attempts(self):
        w, graph = self.w, self.w.graph
        for t, deps in zip(self.state["tasks"], [[], [], [1, 2]]):
            t.update(status="已完成", depends_on=deps)
        review = dict(id="check-1", target=1, added=2, followup=True, new_refs=[1, 2])
        self.state.update(reviews=[review], path_step="revise-1-1", pending_revision=[0, 2])
        self.event("workflow", (deepcopy(self.state), []))
        self.event("trace", "重新分析 · A", "revise-1-1")
        w.refresh_pending_trace()
        self.app.processEvents()
        self.assertNotIn("revise-1-1", graph.buttons)
        self.assertEqual(graph.buttons["task-1"].node["attempt"], 2)
        self.assertIn(("check-1", "extra-1"), graph.connectors)
        path, _ = graph.connectors["extra-1", "task-1"]
        self.check_connections_avoid_cards()
        self.assertLess(path.currentPosition().y(), path.pointAtPercent(0).y())
        self.assertEqual([p for p, _ in graph.flow_paths], [path])
        self.assertLess(graph.buttons["task-2"].geometry().bottom(), graph.buttons["extra-1"].y())
        graph.buttons["task-1"].click()
        self.assertEqual(w.trace.path_focus, "revise-1-1")
        self.w.trace.by_branch.click()
        w.trace.headers["task-1"].click()
        self.assertTrue(graph.buttons["task-1"].selected)
        self.assertEqual(w.trace.path_focus, "task-1")
        w.trace.headers["revise-1-3"].click()
        self.assertTrue(graph.buttons["task-3"].selected)
        review.update(revisions=[dict(task=n, previous=[], cited=[1], accepted=True) for n in (1, 3)])
        self.state["reviews"].append(dict(id="check-2"))
        self.state.update(path_step="check-2", pending_revision=[])
        self.event("workflow", (deepcopy(self.state), []))
        self.app.processEvents()
        self.assertNotIn("check-2", graph.buttons)
        self.assertEqual(graph.buttons["check-1"].node["status"], "执行中")
        self.assertIn(("check-1", "result"), graph.connectors)
        graph.buttons["check-1"].click()
        self.assertEqual(w.trace.path_focus, "check-2")
        graph.buttons["extra-1"].click()
        self.assertEqual(w.trace.path_focus, "extra-1")

    def test_no_gain_supplement_has_no_return_arrow(self):
        self.state.update(reviews=[dict(id="check-1", target=1, added=0, followup=True)],
                          path_step="result")
        self.event("workflow", (deepcopy(self.state), []))
        self.app.processEvents()
        self.assertIn("无新增", self.w.graph.buttons["extra-1"].node["caption"])
        self.assertNotIn(("extra-1", "task-1"), self.w.graph.connectors)
        self.assertIn(("extra-1", "result"), self.w.graph.connectors)

    def test_revised_draft_goes_directly_to_result(self):
        for task in self.state["tasks"]:
            task.update(status="已完成", depends_on=[])
        entries = [dict(target="check-1", sources=["task-1", "task-2", "task-3"])]
        for source, target in (("check-1", "draft"), ("draft", "audit"), ("audit", "draft"), ("draft", "result")):
            entries.append(dict(target=target, sources=[source]))
        self.state.update(path_step="result", requirements=[dict(text="目标", status="未复审", refs=[])],
                          reviews=[dict(id="check-1")], path_transitions=entries, revision_count=1,
                          final_reviews=[dict(verdict="REWORK", reason="修改意见")],
                          approval=dict(verdict="REVISED"))
        self.event("workflow", (deepcopy(self.state), []), "result")
        self.app.processEvents()
        graph = self.w.graph
        path, pending = graph.connectors["draft", "result"]
        self.assertFalse(pending)
        self.assertEqual([p for p, _ in graph.flow_paths], [path])
        self.assertNotIn(("audit", "result"), graph.connectors)
        self.assertEqual(graph.buttons["result"].node["title"], "交付修订稿")

    def test_draft_return_only_animates_real_transition_then_reaudit_and_publish(self):
        graph = self.w.graph
        for t in self.state["tasks"]:
            t.update(status="已完成", depends_on=[])
        entries = [dict(target="check-1", sources=["task-1", "task-2", "task-3"])]
        audits = []
        self.state.update(requirements=[dict(text="目标", status="待核对", refs=[])],
                          reviews=[dict(id="check-1")], final_reviews=audits, path_transitions=entries)

        def move(source, target):
            entries.append(dict(target=target, sources=[source]))
            self.state.update(path_step=target)
            self.event("workflow", (deepcopy(self.state), []), target)
            self.app.processEvents()
            path, pending = graph.connectors[source, target]
            self.assertFalse(pending)
            self.assertEqual([p for p, _ in graph.flow_paths], [path])
            self.assertEqual(graph.connectors["audit", "result"][1], target != "result")

        move("check-1", "draft")
        move("draft", "audit")
        self.assertNotIn(("audit", "draft"), graph.connectors)
        for i in (1, 2):
            audits.append(dict(verdict="REWORK", reason=f"修改意见 {i}"))
            move("audit", "draft")
            path = graph.connectors["audit", "draft"][0]
            self.assertLess(path.currentPosition().y(), path.pointAtPercent(0).y())
            self.assertEqual(path.currentPosition().y(), graph.buttons["draft"].geometry().center().y())
            pill = graph.buttons["return-draft"]
            self.assertGreaterEqual(graph.height() - path.boundingRect().bottom(), 16)
            self.assertIn(f"第 {i} 次", pill.node["caption"])
            self.assertIn(f"修改意见 {i}", pill.toolTip())
            self.assertFalse(QPainterPathStroker().createStroke(path).intersects(pill.geometry().toRectF()))
            pill.click()
            self.assertEqual(self.w.trace.path_focus, "audit")
            move("draft", "audit")
        audits.append(dict(verdict="PASS"))
        move("audit", "result")
        self.state["publication"] = dict(verdict="PASS", cited=[])
        self.event("workflow", (deepcopy(self.state), []))
        self.assertFalse(graph.flow_paths)
        self.assertIn(("audit", "draft"), graph.connectors)
