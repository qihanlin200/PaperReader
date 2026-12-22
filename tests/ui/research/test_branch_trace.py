"""Integration coverage for the native diagram and trace using real workspace events."""
from copy import deepcopy
from PySide6.QtCore import QPoint, QPointF, QRect, Qt, QUrl
from PySide6.QtGui import QPainterPathStroker, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QPushButton

from paperreader.research_agent.operations import RunLimit
from paperreader.research_agent.service import prepare_run
from paperreader.ui.theme import apply_theme, current_theme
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

    def event(self, kind, value, node="plan"):
        self.w.on_event("run_event", dict(project_id=self.space["id"], run_id=self.run["id"],
                                          sequence=self.run.get("event_sequence", 0)+1,
                                          node_id=node, kind=kind, value=value))

    def test_burst_updates_graph_immediately_and_reuses_surrounding_rows(self):
        from unittest.mock import patch
        w = self.w
        first = w.subtask_overview.body.itemAt(0).widget()
        row = w.trace.rows[0]
        with patch.object(w, "render", wraps=w.render) as render, \
                patch.object(w, "update_task_header", wraps=w.update_task_header) as header:
            self.event("trace_usage", {"prompt_tokens": 17}, "task-1")
            for status in ("已完成", "执行中", "已完成"):
                self.state["tasks"][0]["status"] = status
                self.event("workflow", (deepcopy(self.state), []))
                self.assertEqual(w.graph.buttons["task-1"].node["status"], status)
            render.assert_not_called()
            header.assert_not_called()
            QTest.qWait(60)
            header.assert_called_once()
        self.assertIs(w.subtask_overview.body.itemAt(0).widget(), first)
        self.assertIs(w.trace.rows[0], row)

    def test_siblings_usage_selection_and_themes(self):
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
        self.assertEqual(w.evidence_overview.count.text(), "分支 C")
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

    def test_fold_batch_reopen_from_graph_and_switch_timeline(self):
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
        self.assertEqual(w.expanded_turn, self.run["id"])
        self.assertFalse(w.path_view.isHidden())

    def test_compact_delivery_expand_claims_and_export(self):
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
        self.assertTrue(w.path_view.isHidden())
        self.assertTrue(w.discussion_summary_card.isVisible())
        self.assertIn("部分核实", w.review_info.text())
        self.assertIn("实验条件待核验", w.review_info.text())
        w.open_detail(QUrl("research-claims:0"))
        self.assertIn("research-content:0-1", w.review_info.text())
        self.assertTrue(w.path_view.isHidden())
        w.open_detail(QUrl("research-fold:0"))
        self.assertFalse(w.path_view.isHidden())
        self.assertFalse(w.trace.headers["task-3"].node["grouped"])
        self.assertEqual(w.graph.buttons["task-3"].node["depends_on"], ["task-1", "task-2"])
        w.open_detail(QUrl("research-fold:0"))
        w.trace.headers["task-3"].click()
        self.assertFalse(w.path_view.isHidden())
        self.assertTrue(w.graph.buttons["task-3"].selected)
        self.assertIn("回答引用 1 段", w.evidence_groups(self.space)[0]["subtitle"])
        target = Path(self.temp.name) / "export.md"
        with patch("paperreader.ui.research.QFileDialog.getSaveFileName", return_value=(str(target), "")):
            w.export_report(self.run)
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
            return graph.grab(QRect(rect.right()+1, 0, graph.COLUMN_GAP, graph.height())).toImage()

        self.assertNotEqual(connector_frame(300, "task-1"), connector_frame(900, "task-1"))
        self.assertEqual(connector_frame(300, "plan"), connector_frame(900, "plan"))
        self.assertEqual(connector_frame(300, "task-4"), connector_frame(900, "task-4"))
        graph.buttons["task-4"].click()
        self.assertGreaterEqual(graph.flow.currentTime(), 900)
        self.w.work_tabs.setCurrentIndex(1)
        self.assertEqual(graph.flow.state(), stopped)
        self.w.work_tabs.setCurrentIndex(0)
        self.assertEqual(graph.flow.state(), running)
        self.event("done", ("已停止", ""), "task-4")
        self.assertFalse(graph.flow_paths)
        self.assertEqual(graph.flow.state(), stopped)

    def test_horizontal_columns_scroll_and_preserve_dependencies(self):
        graph = self.w.graph
        view = self.w.path_view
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
        self.assertEqual(rect["task-2"].left(), rect["task-3"].left())
        self.assertLess(rect["task-2"].bottom(), rect["task-3"].top())
        self.assertGreaterEqual(min(r.top() for r in rect.values()), 16)
        self.assertGreaterEqual(view.viewport().height() - max(r.bottom()+1 for r in rect.values()), 16)
        self.assertTrue(all(rect[parent].right() < rect[child].left() for parent, child in edges))
        self.assertEqual(view.verticalScrollBar().maximum(), 0)
        bar = view.horizontalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        self.assertEqual(bar.value(), 0)
        plan = graph.buttons["plan"]
        QTest.mousePress(plan, Qt.MouseButton.LeftButton, pos=QPoint(112, 20))
        QTest.mouseMove(plan, QPoint(24, 20))
        QTest.mouseRelease(plan, Qt.MouseButton.LeftButton, pos=QPoint(24, 20))
        self.assertGreater(bar.value(), 0)
        self.assertFalse(plan.selected)
        position = bar.value()
        pointer = QPointF(18, 18)
        for pixels, expected in ((QPoint(-54, 0), position+54), (QPoint(2, -65), position+54)):
            wheel = QWheelEvent(pointer, view.viewport().mapToGlobal(pointer), pixels, QPoint(),
                                Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                                Qt.ScrollPhase.ScrollUpdate, False)
            self.app.sendEvent(view.viewport(), wheel)
            self.assertTrue(wheel.isAccepted())
            self.assertEqual(bar.value(), expected)
        self.w.trace.headers["result"].click()
        self.app.processEvents()
        result = graph.buttons["result"]
        self.assertTrue(result.selected)
        self.assertTrue(view.viewport().rect().contains(result.mapTo(view.viewport(), result.rect().center())))
        original_height = view.height()
        view.setFixedWidth(340)
        self.app.processEvents()
        self.assertEqual(view.height(), original_height)
        self.assertEqual(rect, {key: b.geometry() for key, b in graph.buttons.items()})

    def test_state_changes_reuse_geometry_and_manual_scroll_interrupts_follow(self):
        from unittest.mock import patch
        w, graph = self.w, self.w.graph
        view = w.path_view
        bar = view.horizontalScrollBar()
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
        self.assertGreater(path.currentPosition().x(), path.pointAtPercent(0).x())
        self.assertIn(path, [p for p, _ in graph.flow_paths])
        self.assertIn(("task-1", "task-5"), graph.connectors)
        self.assertGreaterEqual(graph.connectors["task-1", "task-5"][0].boundingRect().top(), 16)
        # Intersect the drawn stroke, since Qt implicitly closes open paths for fill tests.
        stroker = QPainterPathStroker()
        stroker.setWidth(1.5)
        for edge, (line, _) in graph.connectors.items():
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
        self.assertEqual(w.work_tabs.tabText(3), "研究报告")
        self.assertNotIn("最终结论", w.discussion_summary.text())
        self.assertEqual(w.discussion_summary.text().count("research-report:0"), 1)
        w.discussion_summary.linkActivated.emit("research-report:0")
        self.app.processEvents()
        page = w.report_scroll.widget()
        self.assertTrue(page.isVisible())
        self.assertTrue(any(x.text() == "核心判断" and x.isVisible() for x in page.findChildren(QLabel)))
        self.assertEqual(sum("原理说明" in x.text() for x in page.findChildren(QLabel)), 1)
        self.assertFalse(any("证据与可信度" in x.text() or "原理核验" in x.text()
                             for x in page.findChildren(QLabel)))
        self.assertIs(page.layout().itemAt(page.layout().count() - 1).widget(), page.questions)
        self.assertGreater(page.questions.y(), page.semantic_layout.geometry().bottom())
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
        w.work_tabs.setCurrentIndex(3)
        self.assertFalse(page.questions.content.isVisible())
        page.questions.toggle.click()
        w.render_chat()
        self.assertTrue(page.questions.content.isVisible())
        self.assertTrue(any("仍需环境复测" in x.text() and "research-followup:0-" in x.text()
                            for x in page.questions.content.findChildren(QLabel)))
        w.reset_turn_tab(3)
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

    def test_sidebar_toggle_and_report_wheel_keep_table_in_view(self):
        from paperreader.ui.research_report import ResearchReportBrowser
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
        first, second = page.findChildren(ResearchReportBrowser)
        outer = w.report_scroll.verticalScrollBar()
        outer.setValue(second.mapTo(page, QPoint()).y() + 36)
        start = outer.value()
        pointer = QPoint(80, 100)
        event = QWheelEvent(pointer, second.viewport().mapToGlobal(pointer), QPoint(0, -70), QPoint(),
                            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                            Qt.ScrollPhase.ScrollUpdate, False)
        self.app.sendEvent(second.viewport(), event)
        self.assertEqual(outer.value(), start + 70)
        self.assertEqual(second.verticalScrollBar().value(), 0)
        height = first.height()
        QTest.mouseClick(w.sidebar_toggle, Qt.MouseButton.LeftButton)
        QTest.qWait(100)
        self.assertTrue(w.detail_slot.isHidden())
        self.assertEqual(w.sidebar_toggle.toolTip(), "展开右侧栏")
        self.assertGreater(w.split.sizes()[1], sizes[1])
        self.assertLess(first.height(), height)
        self.assertIs(w.report_scroll.widget(), page)
        self.assertLess(abs(outer.value() - second.mapTo(page, QPoint()).y()), 180)
        w.sidebar_toggle.click()
        QTest.qWait(100)
        self.assertEqual(w.split.sizes(), sizes)
        self.assertEqual(w.work_tabs.currentIndex(), 3)
        w.sidebar_toggle.click()
        w.open_detail(QUrl("research-content:0"))
        self.assertTrue(w.detail_slot.isVisible())
        self.assertFalse(w.sidebar_toggle.isChecked())
        self.assertIs(w.tabs.currentWidget(), w.content)

    def test_report_falls_back_to_markdown_for_invalid_layout(self):
        from paperreader.ui.research_cards import ResearchConclusions
        self.event("answer_layout", dict(blocks=["错误排版"], layout=dict(groups=[])))
        self.event("done", ("已完成", "历史结果\n\n|甲|乙|\n|---|---|\n|A|B|"))
        self.w.open_detail(QUrl("research-report:0"))
        page = self.w.report_scroll.widget()
        body = page.findChild(ResearchConclusions)
        self.assertIn("历史结果", body.toPlainText())
        self.assertNotIn("错误排版", body.toPlainText())
        self.assertNotIn("|", body.toPlainText())
        self.assertIs(page.layout().itemAt(page.layout().count() - 1).widget(), page.questions)
        self.assertIn("暂无", [x.text() for x in page.questions.findChildren(QLabel)])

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
        self.assertEqual(w.work_tabs.currentIndex(), 3)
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
        with patch("paperreader.ui.research.QFileDialog.getSaveFileName", return_value=(str(target), "")):
            next(b for b in w.report_panel.findChildren(QPushButton) if b.text() == "导出报告").click()
        self.assertIn("I01", target.read_text())
        self.assertNotIn("未审草稿", target.read_text())
        w.composer.setPlainText("保留原话")
        page.questions.toggle.click()
        issue.linkActivated.emit("research-followup:0-3")
        self.assertIn("顺序相反", w.composer.toPlainText())
        self.assertTrue(w.composer.toPlainText().startswith("保留原话"))
        self.assertIsNone(w.active)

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
        from paperreader.ui.research_cards import ResearchConclusions
        self.assertIn("原理", page.findChild(ResearchConclusions).toPlainText())
        self.assertFalse(any("secret draft" in x.text() for x in page.findChildren(QLabel)))
        with TemporaryDirectory() as root:
            path = Path(root) / "report.md"
            with patch("paperreader.ui.research.QFileDialog.getSaveFileName", return_value=(str(path), "")):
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
        self.assertLess(path.currentPosition().x(), path.pointAtPercent(0).x())
        self.assertEqual([p for p, _ in graph.flow_paths], [path])
        self.assertLess(graph.buttons["task-2"].geometry().bottom(), graph.buttons["extra-1"].y())
        graph.buttons["task-1"].click()
        self.assertEqual(w.trace.path_focus, "revise-1-1")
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
            self.assertLess(path.currentPosition().x(), path.pointAtPercent(0).x())
            self.assertEqual(path.currentPosition().x(), graph.buttons["draft"].geometry().center().x())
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
