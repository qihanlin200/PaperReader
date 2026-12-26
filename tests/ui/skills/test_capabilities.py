"""Native skill page interactions. Never use live endpoints or real credentials."""
from dataclasses import replace
from unittest.mock import patch

from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QLabel, QLineEdit, QPushButton
from tests.ui.base import WindowTestCase
from lumileaf.research_agent.capabilities import CATALOG, DOMAIN_NAMES, load_profiles, runtime_settings
from lumileaf.ui.capability_labels import LABELS, display_entry, matches, search_key, subtitle
from lumileaf.ui.capability_widgets import Header, ProfileEditor, RelatedTools


class SkillPanelTests(WindowTestCase):
    def setUp(self):
        super().setUp()
        self.window.toggle_research()
        self.research = w = self.window.research_workspace
        self.space = dict(id="topic", name="研究课题", sources=[], runs=[])
        w.spaces.append(self.space)
        w.add_space_item("研究课题")
        w.space_list.setCurrentRow(0)
        self.window.toggle_skills()
        self.panel = self.window.skill_library
        self.window.show()
        self.app.processEvents()

    def test_tool_example_runs_and_is_scoped(self):
        from time import monotonic, sleep

        p = self.panel
        p.open_tab("tool", ("entry", "local.check"))
        self.app.processEvents()
        button = next(w for w in p.panel.findChildren(QPushButton) if w.isVisible() and w.text() == "测试调用")
        button.click()
        deadline = monotonic() + 5
        while p.tests_pending and monotonic() < deadline:
            self.app.processEvents()
            sleep(.01)
        self.assertFalse(p.tests_pending)
        self.app.processEvents()
        self.assertTrue(any("未识别 预测" in w.text() for w in p.panel.findChildren(QLabel) if w.isVisible()))
        self.assertIn("测试通过", [w.text() for w in p.panel.findChildren(QLabel) if w.isVisible()])
        p.scope_picker.setCurrentIndex(1)
        self.app.processEvents()
        self.assertNotIn("测试通过", [w.text() for w in p.panel.findChildren(QLabel) if w.isVisible()])

    def test_web_example_requires_confirmation(self):
        from PySide6.QtWidgets import QMessageBox
        p = self.panel
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as ask:
            p.test_call(p.items["web"])
        ask.assert_called_once()
        self.assertFalse(p.tests_pending)
        self.assertIsNone(p.last_test)

    def test_skills_show_bold_scenarios_and_numbered_steps(self):
        p = self.panel
        for item in p.items.values():
            if not item.skill:
                continue
            with self.subTest(skill=item.id):
                key = "entry" if item.category == "method" else "domain" if item.default else "disabled"
                p._load_key((key, item.id))
                self.app.processEvents()
                labels = [w for w in p.panel.findChildren(QLabel) if w.isVisible()]
                texts = [w.text() for w in labels]
                self.assertFalse(any(t.startswith(("技能包", "SKILL.md")) for t in texts))
                self.assertNotIn("技能文件", [b.text() for b in p.panel.findChildren(QPushButton)])
                titles = ["适用场景", "执行步骤"]
                if key != "disabled":
                    titles.append("调用方式")
                if item.deps:
                    titles.append("可用时调用   ·   独立授权")
                if item.category == "domain":
                    titles.extend(["规划", "初判", "回答", "评估", "总结"])
                for title in titles:
                    self.assertEqual(texts.count(title), 1)
                    self.assertTrue(labels[texts.index(title)].font().bold())
                self.assertTrue(item.when.strip())
                self.assertIn(item.when, texts)
                self.assertIn("01", texts)
                if item.category == "method" and not item.custom:
                    self.assertNotEqual(item.when, item.description)
                    for step in item.steps.split("|"):
                        self.assertIn(step, texts)

    def test_catalog_descriptions_and_vertical_title_alignment(self):
        for key in ("method.impl", "local.pdf", "local.chart", "crossref", "mcp.git", "mcp.ctx"):
            with self.subTest(entry=key):
                self.check_catalog_card(self.panel.items[key])

    def test_all_builtin_names_and_descriptions_in_the_library(self):
        p = self.panel
        self.assertEqual(set(LABELS), set(CATALOG) | set(DOMAIN_NAMES))
        for tab in ("method", "tool", "mcp"):
            p.open_tab(tab)
            self.app.processEvents()
            for i in range(p.catalog.count()):
                item = p.catalog.item(i)
                key = item.data(Qt.ItemDataRole.UserRole)[1]
                row = p.catalog.itemWidget(item)
                title, summary = LABELS[key]
                self.assertTrue(title.replace("·", "").isascii(), key)
                self.assertRegex(title, "[A-Za-z]", key)
                self.assertRegex(summary, "[\u4e00-\u9fff]", key)
                self.assertEqual(row.title.text(), title)
                self.assertEqual(row.subtitle.accessibleName(), summary)
                self.assertEqual(item.data(Qt.ItemDataRole.AccessibleTextRole), title)
                self.assertTrue(matches(p.items[key], search_key(title)))
                self.assertTrue(matches(p.items[key], search_key(summary)))
                old = CATALOG[key].name if key in CATALOG else DOMAIN_NAMES[key]
                self.assertTrue(matches(p.items[key], search_key(old)))
        custom = replace(CATALOG["method.impl"], id="user." + "a"*32, name="我的检查", description="核对原文")
        self.assertIs(display_entry(custom), custom)
        self.assertEqual(subtitle(custom), "核对原文")

    def test_catalog_search_accepts_english_chinese_and_original_names(self):
        p = self.panel
        for tab, key, queries in (
                ("method", "method.critical", ["Scientific Critical Thinking", "核查论据", "科学批判性思维"]),
                ("method", "answer_layout", ["ＡＮＳＷＥＲ Layout", "回答排版"]),
                ("tool", "local.visual_explainer", ["visualexplainer", "比较指标", "Visual Explainer 条形图"]),
                ("mcp", "mcp.ctx", ["context7", "指定版本的示例"])):
            p.open_tab(tab)
            for query in queries:
                p.search.setText(query)
                self.app.processEvents()
                self.assertEqual(p.current_key, ("entry", key), query)
                self.assertEqual(p.catalog.itemWidget(p.catalog.currentItem()).title.text(), LABELS[key][0])

    def test_large_type_wraps_titles_clear_of_switches(self):
        p = self.panel
        self.window.change_typography("system", "extra-large")
        self.window.resize(1000, 720)
        p.open_tab("method", ("entry", "method.model"))
        for width in (1000, 1500, 1000):
            self.window.resize(width, 720)
            QTest.qWait(60)
            row = p.catalog.itemWidget(p.catalog.currentItem())
            self.assertGreaterEqual(row.title.height(), row.title.heightForWidth(row.title.width()))
            self.assertLess(row.title.geometry().right(), row.toggle.x())
            self.assertLess(row.title.geometry().bottom(), row.subtitle.y())
            self.assertLess(row.subtitle.geometry().bottom(), row.height())

    def test_related_tool_chips_wrap_without_truncating_names(self):
        p = self.panel
        p.open_tab("method", ("entry", "method.eval"))
        for width in (1050, 1470):
            self.window.resize(width, 740)
            QTest.qWait(50)
            related = p.panel_box.itemAt(0).widget().findChild(RelatedTools)
            chips = related.findChildren(QPushButton)
            self.assertEqual([b.text()[2:] for b in chips],
                             ["Experiment Design Check", "Descriptive Statistics", "Matplotlib"])
            for i, chip in enumerate(chips):
                self.assertTrue(related.rect().contains(chip.geometry()))
                self.assertFalse(any(other.geometry().intersects(chip.geometry()) for other in chips[:i]))

    def check_catalog_card(self, entry):
        p = self.panel
        p.open_tab(entry.category, ("entry", entry.id))
        for width in (1470, 1050, 1470):
            self.window.resize(width, 730)
            for _ in range(4):
                self.app.processEvents()
            row = p.catalog.itemWidget(p.catalog.currentItem())
            self.assertEqual(row.subtitle.accessibleName(), subtitle(entry))
            self.assertTrue(subtitle(entry).startswith(row.subtitle.text().rstrip("…")))
            self.assertEqual(p.catalog.currentItem().toolTip(), entry.name + "\n" + entry.description)
            self.assertLess(row.x() + row.toggle.geometry().right(), p.catalog.viewport().width())
            header = p.panel_box.itemAt(0).widget().findChild(Header)
            labels = {w.text(): w for w in header.findChildren(QLabel)}
            self.assertEqual(set(labels), {header.status.text(), entry.name, entry.description})
            self.assertTrue(header.status.text().startswith("●  已启用" if entry.default else "●  已停用"))
            self.assertIn({"method": "技能", "tool": "工具", "mcp": "MCP 服务"}[entry.category],
                          header.status.text())
            if entry.address:
                self.assertNotIn(entry.address, [w.text() for w in header.parentWidget().findChildren(QLabel)])
            if entry.category == "mcp":
                self.assertEqual(header.status.toolTip(), "已配置" if entry.default else "待配置")
            elif entry.preview:
                self.assertIn("仅模拟", header.status.toolTip())
                self.assertTrue(any("仅演示" in w.text() for w in header.parentWidget().findChildren(QLabel)))
            title = labels[entry.name]
            self.assertTrue(title.alignment() & Qt.AlignmentFlag.AlignLeft)
            self.assertAlmostEqual(title.geometry().center().y(), header.rect().center().y(), delta=1)
            description = labels[entry.description]
            self.assertEqual(title.x(), description.x())
            self.assertEqual(description.y() - title.y() - title.height(), 14)

    def test_detail_header_and_section_spacing(self):
        p = self.panel
        self.window.resize(1050, 600)
        for key, first, last, following in (
            ("method.impl", "适用场景", p.items["method.impl"].when, "执行步骤"),
            ("local.pdf", "输入与输出", "域", "调用权限"),
            ("mcp.git", "搜索范围", None, "开放工具   ·   只读"),
        ):
            with self.subTest(entry=key):
                item = p.items[key]
                p.open_tab(item.category, ("entry", key))
                self.app.processEvents()
                content = p.panel_box.itemAt(0).widget().widget()
                header = content.findChild(Header)
                labels = content.findChildren(QLabel)
                by_text = {w.text(): w for w in labels}
                self.assertEqual(sum(w.text() == item.description for w in labels), 1)
                description = by_text[item.description]
                self.assertIs(description.parentWidget(), header)
                self.assertLess(by_text[item.name].geometry().bottom(), description.y())
                self.assertGreaterEqual(description.height(), description.heightForWidth(description.width()))
                self.assertEqual(by_text[first].y() - header.height(), 24)
                end = by_text[last] if last else next(w for w in labels if "GitHub CLI" in w.text())
                self.assertEqual(by_text[following].y() - end.y() - end.height(), 24)

    def test_long_header_wraps_and_shrinks_with_window(self):
        p = self.panel
        item = p.items["local.pdf"]
        p.open_tab(item.category, ("entry", item.id))
        p.show_card(replace(item, description=item.description * 8 + "a" * 170))
        scroll = p.panel_box.itemAt(0).widget()
        header = scroll.findChild(Header)
        heights = []
        for width in (1470, 1050, 1150, 1470):
            self.window.resize(width, 700)
            for _ in range(4):
                self.app.processEvents()
            self.assertLessEqual(header.width(), scroll.viewport().width())
            for line in header.findChildren(QLabel):
                self.assertGreaterEqual(line.height(), line.heightForWidth(line.width()))
            heights.append(header.height())
        self.assertGreater(heights[1], heights[0])
        self.assertEqual(heights[-1], heights[0])

    def test_tool_and_mcp_section_titles_are_bold(self):
        p = self.panel
        for key, titles in (("local.pdf", ["输入与输出", "调用权限"]),
                            ("mcp.git", ["搜索范围", "开放工具   ·   只读", "调用权限"])):
            p.open_tab(p.items[key].category, ("entry", key))
            self.app.processEvents()
            labels = {w.text(): w for w in p.panel.findChildren(QLabel) if w.isVisible()}
            for title in titles:
                self.assertTrue(labels[title].font().bold())

    def test_popups_show_whole_rows_and_last_choice_can_be_selected(self):
        p = self.panel
        p.reload(preferred=("entry", "method.impl"))
        self.window.change_theme("naruto")
        self.app.processEvents()

        def mode():
            return next(box for box in p.findChildren(QComboBox)
                        if box.isVisible() and box.accessibleName() == "调用方式")

        def check_popup(box, select_last=False):
            box.showPopup()
            self.app.processEvents()
            view = box.view()
            try:
                self.assertTrue(view.isVisible())
                self.assertEqual(view.verticalScrollBar().maximum(), 0)
                for row in range(box.count()):
                    rect = view.visualRect(box.model().index(row, 0))
                    self.assertTrue(view.viewport().rect().contains(rect), box.itemText(row))
                    self.assertGreaterEqual(rect.height(), box.fontMetrics().height())
                if select_last:
                    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=rect.center())
            finally:
                box.hidePopup()
            self.app.processEvents()

        self.assertEqual(p.filters.geometry().top(), p.search.geometry().top())
        self.assertEqual(p.filters.height(), p.search.height())
        check_popup(p.filters)
        check_popup(p.scope_picker)
        check_popup(mode(), select_last=True)
        self.assertTrue(p.options(p.items["method.impl"])["preferred"])
        self.assertEqual(mode().currentText(), "优先使用")
        self.window.change_typography("system", "extra-large")
        self.app.processEvents()
        self.assertEqual(p.filters.geometry().top(), p.search.geometry().top())
        self.assertEqual(p.filters.height(), p.search.height())
        check_popup(mode())
        check_popup(p.filters)

    def test_domain_mode_respects_project_scope_and_parent_switch(self):
        p = self.panel
        p.reload(preferred=("domain", "game"))
        p.scope_picker.setCurrentIndex(1)
        self.app.processEvents()

        def mode():
            self.app.processEvents()
            return next(box for box in p.panel.findChildren(QComboBox)
                        if box.isVisible() and box.accessibleName() == "调用方式")

        mode().setCurrentIndex(1)
        self.assertEqual(p.current_key, ("domain", "game"))
        saved = load_profiles(self.library.root)
        self.assertIn("game", runtime_settings(saved, "topic")["preferred"])
        self.assertNotIn("game", runtime_settings(saved, "other")["preferred"])
        p.scope_picker.setCurrentIndex(0)
        self.assertEqual(mode().currentIndex(), 0)
        p.catalog.itemWidget(p.catalog.currentItem()).toggle.click()
        p.scope_picker.setCurrentIndex(1)
        self.assertFalse(mode().isEnabled())
        self.assertFalse(p.options(p.items["game"])["enabled"])

    def test_selection_toggle_persistence_and_scope(self):
        p = self.panel
        p.reload(preferred=("entry", "method.impl"))
        self.assertEqual(p.current_key, ("entry", "method.impl"))
        p.catalog.itemWidget(p.catalog.currentItem()).toggle.click()
        self.assertFalse(load_profiles(self.library.root)["layers"]["global"]["method.impl"]["enabled"])
        p.scope_picker.setCurrentIndex(1)
        self.assertFalse(p.catalog.itemWidget(p.catalog.currentItem()).toggle.isEnabled())
        p.scope_picker.setCurrentIndex(2)
        p.reload(preferred=("entry", "method.critical"))
        p.catalog.itemWidget(p.catalog.currentItem()).toggle.click()
        self.assertFalse(p.options(p.items["method.critical"])["enabled"])
        self.assertNotIn("method.critical", str(load_profiles(self.library.root)))
        self.window.toggle_research()
        self.research.composer.setPlainText("知识库里有哪些论文？")
        with patch.object(self.window.pool, "start"):
            self.research.start()
            run = self.space["runs"][-1]
            self.assertNotIn("method.critical", run["policy"]["skills"])
            self.assertNotIn(p.target, p.turns)
            self.research.active = None

    def test_mcp_choices_are_scoped_and_reversible(self):
        p = self.panel
        p.open_related("mcp.git")
        self.assertEqual(p.section, "mcp")
        self.assertFalse(p.panel_box.itemAt(0).widget().findChildren(QLineEdit))
        self.assertTrue(p.grants["搜索公开仓库~search_repositories"].isChecked())
        for key, check in p.grants.items():
            check.setChecked(key.endswith("~search_repositories"))
        with patch("lumileaf.ui.capability_page.probe", return_value="ok") as call:
            p.run_service(p.items["mcp.git"], 1)
            for _ in range(100):
                QTest.qWait(10)
                if not p.mcp_pending:
                    break
            call.assert_called_once()
        self.assertFalse(p.mcp_pending)
        self.assertEqual(p.options(p.items["mcp.git"])["grant"], ["搜索公开仓库~search_repositories"])
        self.assertNotIn("repo", load_profiles(self.library.root)["layers"]["global"]["mcp.git"])
        call.assert_called_once_with("mcp.git", {"tools": ["search_repositories"]})
        p.scope_picker.setCurrentIndex(1)
        self.assertFalse(list(p.grants.values())[1].isEnabled())
        p.scope_picker.setCurrentIndex(0)
        p.disconnect_service(p.items["mcp.git"])
        self.assertFalse(p.options(p.items["mcp.git"])["connected"])

    def test_first_openalex_signup_can_resume_without_starting_a_second_login(self):
        p = self.panel
        p.open_tab("mcp", ("entry", "mcp.oa"))
        entry = p.items["mcp.oa"]

        def click(text):
            for _ in range(200):
                QTest.qWait(10)
                for b in p.panel.findChildren(QPushButton):
                    if b.isVisible() and b.text() == text:
                        b.click()
                        return
            self.fail("Missing button: " + text)

        def authorize(attempt, progress):
            progress("waiting")
            if not attempt.reopen.wait(5):
                raise RuntimeError("Authorization not resumed")
            progress("received")

        with patch("lumileaf.research_agent.openalex_auth.login", side_effect=authorize) as login, \
             patch("lumileaf.ui.capability_page.probe", return_value="ok") as probe:
            click("登录并启用")
            click("继续授权")
            self.assertFalse(p.options(entry)["enabled"])
            for _ in range(200):
                QTest.qWait(10)
                if not p.mcp_pending:
                    break
            login.assert_called_once()
            probe.assert_called_once()
        self.assertTrue(p.options(entry)["enabled"])
        self.assertIsNone(p.openalex_attempt)
        self.assertTrue(load_profiles(self.library.root)["layers"]["global"]["mcp.oa"]["connected"])

    def test_brightdata_enables_only_web_fetch_and_keeps_serp_separate(self):
        p = self.panel
        key = "mcp.brightdata"
        p.open_tab("mcp", ("entry", key))
        self.assertFalse(p.options(p.items[key])["enabled"])
        self.assertEqual(list(p.grants), ["读取网页正文~web_fetch"])
        self.assertFalse(p.panel.findChildren(QLineEdit))
        with patch("lumileaf.ui.capability_page.probe", return_value="W3C") as probe:
            p.run_service(p.items[key], 0)
            for _ in range(100):
                QTest.qWait(10)
                if not p.mcp_pending:
                    break
            probe.assert_called_once_with(key, {"tools": ["web_fetch"]})
        settings = runtime_settings(load_profiles(self.library.root), p.project)
        self.assertEqual(settings["mcp"][key]["tools"], ["web_fetch"])
        self.assertIn("web", settings["tools"])

    def test_live_mcp_controls_and_verification_failure(self):
        p = self.panel
        p.open_tab("mcp", ("entry", "mcp.hf"))
        from PySide6.QtWidgets import QPushButton
        from lumileaf.research_agent.mcp_client import MCPError
        self.assertEqual(p.catalog.count(), 7)
        self.assertNotIn("mcp.zot", p.items)
        self.assertTrue(p.options(p.items["mcp.hf"])["enabled"])
        self.app.processEvents()
        buttons = {b.text() for b in p.panel.findChildren(QPushButton) if b.isVisible()}
        self.assertIn("测试调用", buttons)
        self.assertNotIn("模拟调用", buttons)
        p.open_related("mcp.git")
        with patch("lumileaf.ui.capability_page.probe", side_effect=MCPError("验证出错")):
            p.run_service(p.items["mcp.git"], 0)
            for _ in range(100):
                QTest.qWait(10)
                if not p.mcp_pending:
                    break
        self.assertFalse(p.options(p.items["mcp.git"])["enabled"])
        self.assertIn("验证出错", p.mcp_results[(p.target, p.scope, "mcp.git")])

    def test_unified_skill_editor_switch_and_save(self):
        p = self.panel
        self.assertNotIn("分阶段新建", [b.text() for b in p.findChildren(QPushButton)])
        instructions = dict(plan="核对实验设置", draft="查找缺失信息", answer="按表格 A | B 比较",
                            evaluate="核验结果", summary="给出结论")

        def fill():
            editor = QApplication.activeModalWidget()
            editor.name.setText("统一编排测试")
            editor.desc.setPlainText("复现论文的实验时")
            editor.steps.fields[0].setPlainText("顺序模式的草稿")
            editor.deps["local.pdf"].click()
            editor.enable.click()
            editor.modes[1].click()
            for key, text in instructions.items():
                editor.stages.fields[key].setPlainText(text)
            editor.stages.advanced.click()
            editor.stages.settings["max_tasks"].setValue(4)
            editor.modes[0].click()
            editor.modes[1].click()
            editor.accept()

        QTimer.singleShot(0, fill)
        p.new_button.click()
        self.app.processEvents()
        item = p.items[p.current_key[1]]
        self.assertEqual(item.stages, instructions)
        self.assertEqual(item.deps, "local.pdf")
        self.assertTrue(p.options(item)["enabled"])
        self.assertEqual(item.workflow["max_tasks"], 4)
        self.assertEqual(p.catalog.currentRow(), 0)
        self.assertIn("展开指令", [b.text() for b in p.panel.findChildren(QPushButton) if b.isVisible()])
        editor = ProfileEditor(p, "method", p.items, item)
        self.addCleanup(editor.close)
        self.assertTrue(editor.modes[1].isChecked())
        self.assertTrue(editor.deps["local.pdf"].isChecked())
        self.assertEqual(editor.stages.fields["answer"].toPlainText(), instructions["answer"])
        self.assertEqual(editor.stages.settings["max_tasks"].value(), 4)
        editor.modes[0].click()
        editor.steps.fields[0].setPlainText("顺序草稿")
        editor.modes[1].click()
        editor.stages.fields["answer"].clear()
        editor.accept()
        self.assertIn("回答", editor.error.text())
        self.assertTrue(editor.stages.headers["answer"].isChecked())
        editor.stages.fields["answer"].setPlainText("重新回答")
        editor.stages.settings["min_tasks"].setValue(5)
        editor.accept()
        self.assertTrue(editor.stages.advanced.isChecked())
        self.assertIn("子任务", editor.error.text())
        editor.modes[0].click()
        editor.accept()
        self.assertEqual(editor.entry.steps, "顺序草稿")
        self.assertEqual(editor.entry.id, item.id)
        self.assertIsNone(editor.entry.workflow)

    def test_new_skill_step_controls_and_visible_choices(self):
        editor = ProfileEditor(self.panel, "method", self.panel.items)
        self.addCleanup(editor.close)
        editor.show()
        self.app.processEvents()
        steps = editor.steps
        self.assertEqual(len(steps.fields), 1)
        self.assertFalse(steps.remove_button.isEnabled())
        self.assertGreaterEqual(sum(c.visibleRegion().boundingRect().height() == c.height()
                                    for c in editor.deps.values()), 6)
        editor.deps["local.pdf"].click()
        editor.enable.click()
        steps.fields[0].setPlainText("第一步")
        for i in range(2, 7):
            QTest.mouseClick(steps.add_button, Qt.MouseButton.LeftButton)
            self.app.processEvents()
            steps.fields[-1].setPlainText(str(i))
        self.app.processEvents()
        bar = steps.scroll.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        self.assertEqual(bar.value(), bar.maximum())
        steps.fields[-2].setFocus()
        QTest.mouseClick(steps.remove_button, Qt.MouseButton.LeftButton)
        self.app.processEvents()
        self.assertEqual([e.toPlainText() for e in steps.fields], ["第一步", "2", "3", "4", "6"])
        self.assertEqual(steps.fields[-1].accessibleName(), "步骤 5")
        self.assertTrue(editor.enable.isChecked())
        editor.name.setText("复现检查")
        editor.desc.setPlainText("核对实验条件")
        steps.fields[0].clear()
        editor.accept()
        self.assertIn("第 1 步", editor.error.text())
        self.assertEqual(bar.value(), 0)
        steps.fields[0].setPlainText("核对版本")
        editor.accept()
        self.assertEqual(editor.entry.deps, "local.pdf")
        self.assertEqual(editor.entry.steps, "核对版本|2|3|4|6")

    def test_skill_search_keeps_filtered_choices_and_queries_per_tab(self):
        editor = ProfileEditor(self.panel, "method", self.panel.items)
        self.addCleanup(editor.close)
        editor.resize(840, 660)
        editor.show()
        self.app.processEvents()
        picker = editor.picker
        self.assertTrue(picker.isVisible())
        self.assertFalse(editor.summary.isVisible())
        self.assertEqual(picker.search.placeholderText(), "搜索工具")
        self.assertFalse(editor.enable.isChecked())

        def visible():
            self.app.processEvents()
            return {key for key, box in editor.deps.items() if box.isVisible()}

        tools = {key for key, item in self.panel.items.items() if item.category == "tool"}
        self.assertEqual(visible(), tools)
        editor.deps["local.stat"].click()
        picker.search.setFocus()
        QTest.keyClicks(picker.search, "pDf")
        self.assertEqual(visible(), {"local.pdf", "local.table"})
        self.assertIn(f"2/{len(tools)}", picker.tabs["tool"].text())
        editor.deps["local.pdf"].click()
        picker.search.setText("ＰＤＦ 表格")
        self.assertEqual(visible(), {"local.table"})
        picker.tabs["mcp"].click()
        self.assertEqual(len(visible()), 6)
        self.assertEqual(picker.search.text(), "")
        picker.search.setText("gIt")
        self.assertEqual(visible(), {"mcp.git"})
        editor.deps["mcp.git"].click()
        self.assertEqual(picker.count.text(), "已选 3 项")
        picker.tabs["tool"].click()
        self.assertEqual(picker.search.text(), "ＰＤＦ 表格")
        picker.search.setText("没有匹配项")
        self.assertFalse(visible())
        self.assertTrue(picker.empty.isVisible())
        QTest.keyClick(picker.search, Qt.Key.Key_Escape)
        self.assertEqual(visible(), tools)
        self.assertTrue(editor.deps["local.pdf"].isChecked())
        picker.tabs["mcp"].click()
        self.assertEqual(picker.search.text(), "gIt")
        self.assertEqual(visible(), {"mcp.git"})
        editor.name.setText("复现工具")
        editor.desc.setPlainText("检查实验")
        editor.steps.fields[0].setPlainText("复现结果")
        editor.save_button.click()
        self.assertEqual(set(editor.entry.deps.split()), {"local.pdf", "local.stat", "mcp.git"})

    def test_resize_editor_preserves_draft_and_compact_picker_can_cancel(self):
        editor = ProfileEditor(self.panel, "method", self.panel.items, self.panel.items["method.impl"])
        self.addCleanup(editor.close)
        editor.show()
        editor.resize(800, 680)
        self.app.processEvents()
        self.assertTrue(editor.picker.isVisible())
        editor.name.setText("我的论文复现")
        editor.steps.fields[0].setPlainText("复现实验")
        editor.picker.search.setText("表格")
        editor.resize(640, 680)
        self.app.processEvents()
        self.assertFalse(editor.picker.isVisible())
        self.assertTrue(editor.summary.isVisible())
        editor.manage.click()
        self.assertTrue(editor.picker.isVisible())
        editor.deps["local.table"].click()
        editor.reject()
        self.assertTrue(editor.isVisible())
        self.assertFalse(editor.deps["local.table"].isChecked())
        editor.manage.click()
        editor.deps["local.table"].click()
        editor.save_button.click()
        self.assertTrue(editor.isVisible())
        self.assertFalse(editor.picker.isVisible())
        editor.resize(840, 680)
        self.app.processEvents()
        self.assertEqual(editor.name.text(), "我的论文复现")
        self.assertEqual(editor.steps.fields[0].toPlainText(), "复现实验")
        self.assertEqual(editor.picker.search.text(), "表格")
        self.assertTrue(editor.deps["local.table"].isChecked())

    def test_step_grip_and_keyboard_reorder_saved_text(self):
        editor = ProfileEditor(self.panel, "method", self.panel.items, self.panel.items["method.impl"])
        self.addCleanup(editor.close)
        editor.show()
        self.app.processEvents()
        steps = editor.steps
        first, second, third = steps.fields
        grip = steps.entries[0].grip
        dest = steps.entries[2].grip
        center = dest.mapToGlobal(dest.rect().center())
        QTest.mousePress(grip, Qt.MouseButton.LeftButton)
        QTest.mouseMove(grip, grip.mapFromGlobal(center))
        self.app.processEvents()
        QTest.mouseRelease(grip, Qt.MouseButton.LeftButton, pos=grip.mapFromGlobal(center))
        self.assertEqual(steps.fields, [second, third, first])
        QTest.keyClick(first, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
        self.assertEqual(steps.fields, [second, first, third])
        self.assertEqual(first.accessibleName(), "步骤 2")
        editor.accept()
        self.assertEqual(editor.entry.steps.split("|"), [e.toPlainText() for e in (second, first, third)])

    def test_step_follows_mouse_and_slides_into_place_without_jumping(self):
        editor = ProfileEditor(self.panel, "method", self.panel.items, self.panel.items["method.impl"])
        self.addCleanup(editor.close)
        editor.resize(840, 710)
        editor.show()
        self.app.processEvents()
        steps = editor.steps
        first, second, third = steps.entries
        grip = first.grip
        offset = steps.stride * 2 // 3
        point = grip.mapToGlobal(grip.rect().center()) + QPoint(0, offset)
        QTest.mousePress(grip, Qt.MouseButton.LeftButton)
        QTest.mouseMove(grip, grip.mapFromGlobal(point))
        self.assertEqual(first.y(), offset)
        self.assertEqual(steps.entries, [second, first, third])
        second.slide.setCurrentTime(second.slide.duration() // 2)
        self.assertTrue(0 < second.y() < steps.stride)
        QTest.mouseRelease(grip, Qt.MouseButton.LeftButton, pos=grip.mapFromGlobal(point))
        first.slide.setCurrentTime(first.slide.duration() // 2)
        self.assertTrue(offset < first.y() < steps.stride)
        # Reverse direction before the previous slide has finished.
        middle = first.y()
        QTest.keyClick(first.edit, Qt.Key.Key_Up, Qt.KeyboardModifier.AltModifier)
        self.assertEqual(first.slide.startValue().y(), middle)
        QTest.qWait(first.slide.duration() + 80)
        self.assertEqual(steps.entries, [first, second, third])
        self.assertEqual([row.y() for row in steps.entries], [0, steps.stride, steps.stride * 2])

    def test_new_skills_start_at_top_and_delete_dialog_defaults_to_cancel(self):
        p = self.panel
        self.window.resize(1050, 600)
        self.app.processEvents()
        bar = p.catalog.verticalScrollBar()
        for name in ("文献筛选", "复现实验"):
            bar.setValue(bar.maximum())
            self.assertGreater(bar.value(), 0)

            def fill():
                editor = QApplication.activeModalWidget()
                editor.name.setText(name)
                editor.desc.setPlainText("研究时使用")
                editor.steps.fields[0].setPlainText("核对原文")
                editor.accept()

            QTimer.singleShot(0, fill)
            p.new_profile()
            self.app.processEvents()
            saved = p.items[p.current_key[1]]
            self.assertEqual(saved.name, name)
            self.assertEqual(p.catalog.currentRow(), 0)
            self.assertEqual(bar.value(), 0)
            self.assertEqual(p.panel_box.itemAt(0).widget().verticalScrollBar().value(), 0)

        seen = []

        def respond(delete):
            dialog = QApplication.activeModalWidget()
            seen.append((dialog.defaultButton().text(), dialog.escapeButton().text(),
                         dialog.iconPixmap().isNull()))
            if delete:
                next(b for b in dialog.buttons() if b.text() == "删除").click()
            else:
                QTest.keyClick(dialog, Qt.Key.Key_Escape)

        QTimer.singleShot(0, lambda: respond(False))
        p.remove_profile(saved)
        self.assertEqual(seen, [("取消", "取消", False)])
        self.assertIn(saved.id, p.items)
        QTimer.singleShot(0, lambda: respond(True))
        p.remove_profile(saved)
        self.assertNotIn(saved.id, p.items)
        self.assertEqual(p.items[p.current_key[1]].name, "文献筛选")

    def test_copy_and_edit_method_preserves_original(self):
        p = self.panel
        original = p.items["method.impl"]

        def change():
            editor = QApplication.activeModalWidget()
            self.assertIsInstance(editor, ProfileEditor)
            editor.name.setText("工程实践")
            editor.steps.fields[2].setFocus()
            editor.steps.remove_button.click()
            editor.steps.fields[0].setPlainText("给出可运行示例\n注明依赖")
            editor.steps.fields[1].setPlainText("核验输出")
            editor.enable.setChecked(True)
            editor.accept()

        QTimer.singleShot(10, change)
        p.new_profile(original=original)
        saved = p.items[p.current_key[1]]
        self.assertEqual(p.catalog.currentRow(), 0)
        self.assertTrue(saved.custom)
        self.assertEqual(saved.name, "工程实践")
        self.assertEqual(saved.when, original.when)
        self.assertEqual(saved.steps, "给出可运行示例\n注明依赖|核验输出")
        self.assertEqual(saved.deps, original.deps)
        self.assertEqual(p.items[original.id], original)
        self.app.processEvents()
        texts = [line.text() for line in p.panel.findChildren(QLabel) if line.isVisible()]
        self.assertEqual(texts.count(saved.when), 1)
        self.assertIn("核验输出", texts)
        editor = ProfileEditor(p, "method", p.items, saved)
        self.assertEqual(editor.desc.toPlainText(), saved.when)
        self.assertEqual([e.toPlainText() for e in editor.steps.fields], ["给出可运行示例\n注明依赖", "核验输出"])
        editor.deleteLater()

    def test_library_only_shows_skills_tools_and_mcp(self):
        p = self.panel
        self.assertEqual([b.property("caption") for b in p.sections.values()],
                         ["技能", "工具", "MCP 服务"])
        for tab, button in p.sections.items():
            button.click()
            self.app.processEvents()
            self.assertEqual(p.section, tab)
            self.assertTrue(p.catalog.isVisible())
            self.assertTrue(p.new_button.isVisible())
            visible = {p.catalog.item(i).data(Qt.ItemDataRole.UserRole)[1] for i in range(p.catalog.count())}
            expected = {key for key, item in p.items.items()
                        if item.category == tab or (tab == "method" and item.category == "domain")}
            self.assertEqual(visible, expected)

    def test_report_tools_are_searchable_linked_and_testable(self):
        from time import monotonic
        from lumileaf.research_agent.report_tools import executable
        p = self.panel
        for key, name in (("local.mer", "Mermaid"), ("local.visual_explainer", "Visual Explainer"),
                          ("local.quarto", "Quarto")):
            p.open_tab("method", ("entry", "answer_layout"))
            self.app.processEvents()
            chip = next(b for b in p.panel.findChildren(QPushButton) if b.isVisible() and name in b.toolTip())
            chip.click()
            self.assertEqual(p.current_key, ("entry", key))
            self.assertEqual(p.section, "tool")
            p.search.setText(name.lower())
            self.app.processEvents()
            self.assertEqual(p.catalog.count(), 1)
            self.assertEqual(p.current_key, ("entry", key))
            if key == "local.mer":
                continue
            next(b for b in p.panel.findChildren(QPushButton) if b.isVisible() and b.text() == "测试调用").click()
            deadline = monotonic() + 40
            while p.tests_pending and monotonic() < deadline:
                QTest.qWait(20)
            self.assertFalse(p.tests_pending)
            result = p.last_test[1]
            if key == "local.visual_explainer":
                self.assertFalse(result["image"].isNull())
            elif executable("quarto"):
                self.assertIn("3 个章节编号", result["output"])
            else:
                self.assertIn("未找到 Quarto", result["error"])
            p.catalog.itemWidget(p.catalog.currentItem()).toggle.click()
            self.assertNotIn(key, runtime_settings(load_profiles(self.library.root), "topic")["tools"])

    def test_tool_and_service_editors_reject_credentials_and_default_off(self):
        p = self.panel
        for kind in ("tool", "mcp"):
            p.open_tab(kind)
            editor = ProfileEditor(p, kind, p.items)
            editor.name.setText("自定义读取")
            editor.desc.setText("查询题录")
            editor.endpoint.setText("https://example.org/search?key=sample")
            if kind == "mcp":
                editor.steps.setPlainText("find_papers")
            editor.accept()
            self.assertTrue(editor.error.text())
            editor.endpoint.setText("https://example.org/search")
            editor.accept()
            self.assertFalse(editor.entry.default)
            self.assertEqual(editor.entry.preview, kind == "mcp")
            editor.deleteLater()
