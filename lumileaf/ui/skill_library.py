"""Browse and manage research skills in the application's theme."""

import json

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,
    QMessageBox, QPlainTextEdit, QPushButton, QScrollArea,
    QSizePolicy, QTabWidget, QVBoxLayout, QWidget,
)

from lumileaf.research_agent import skill_packages
from lumileaf.research_agent.capabilities import SYSTEM_CATEGORIES, method_folder, profile_files
from lumileaf.research_agent.skill_library import (
    copy_package, delete_domain_skill, import_domain_skill, list_disabled_skills,
    list_skills, read_skill, restore_domain_skill, save_document, save_domain_skill, skill_files,
)
from .capability_page import SECTION_GAP, CapabilityPage, detail_section
from .capability_widgets import action, label, skill_heading


STAGES = (("plan", "规划"), ("draft", "初判"), ("answer", "回答"),
          ("evaluate", "评估"), ("summary", "总结"))


class SkillCatalog(QListWidget):
    def fit_rows(self):
        # Reserve space for a wrapped English title without moving the switch.
        width = self.viewport().width() - 12
        if width < 180:
            return
        for i in range(self.count()):
            item = self.item(i)
            row = self.itemWidget(item)
            if row:
                height = max(70, row.layout().heightForWidth(width) + 6)
                if item.sizeHint().height() != height:
                    item.setSizeHint(QSize(0, height))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # Qt can leave embedded rows at the previous viewport width.
        if event.size().width() != event.oldSize().width():
            self.fit_rows()
            self.updateEditorGeometries()


class SkillLibrary(CapabilityPage, QWidget):
    """One skills catalog with a read-only preview and explicit edit mode."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("SkillLibrary")
        self.entries = []
        self.current_key = None
        self.current_data = None
        self.editing = False
        self.creating = False
        self._loading = False
        self._loading_fields = False
        self._dirty = False
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 16, 24, 12)
        root.setSpacing(8)

        heading = QHBoxLayout()
        heading.setSpacing(10)
        title = QLabel("能力库"); title.setObjectName("SkillLibraryTitle")
        separator = QLabel("|"); separator.setObjectName("SkillLibrarySeparator")
        subtitle = QLabel("论文阅读与研究")
        subtitle.setObjectName("SkillLibraryMuted")
        heading.addWidget(title)
        heading.addWidget(separator)
        heading.addWidget(subtitle)
        heading.addStretch()
        self.import_button = self._button("导入技能", lambda: self.import_tools() if self.section == "tool" else self.import_skill())
        self.setup_library(parent, root, heading)

        body = QHBoxLayout(); body.setSpacing(14)
        catalog = QFrame()
        catalog.setMinimumWidth(310)
        catalog.setMaximumWidth(495)
        catalog_layout = QVBoxLayout(catalog)
        catalog_layout.setContentsMargins(0, 4, 0, 4)
        catalog_layout.setSpacing(10)
        self.search = QLineEdit(); self.search.setPlaceholderText("搜索英文名称或中文用途")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.refresh_catalog)
        search_row = QHBoxLayout()
        for control in (self.search, self.filters):
            control.setSizePolicy(control.sizePolicy().horizontalPolicy(), QSizePolicy.Policy.Minimum)
        search_row.addWidget(self.search, 1)
        search_row.addWidget(self.filters)
        catalog_layout.addLayout(search_row)
        self.catalog = SkillCatalog(); self.catalog.setObjectName("SkillCatalog")
        self.catalog.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.catalog.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.catalog.currentItemChanged.connect(self.select_item)
        self.catalog.setProperty("keepScrollbarsVisible", True)
        catalog_layout.addWidget(self.catalog, 1)
        self.total = label("", "font-size:12px;color:#a6b8ce;")
        catalog_layout.addWidget(self.total)
        body.addWidget(catalog, 5)

        detail = QFrame(); detail.setObjectName("SkillLibraryPanel")
        detail_layout = QVBoxLayout(detail); detail_layout.setContentsMargins(22, 16, 22, 16)
        detail_layout.setSpacing(12)
        top = QHBoxLayout()
        self.name = QLabel("选择一个技能"); self.name.setObjectName("SkillLibraryDetailTitle")
        top.addWidget(self.name, 1)
        self.origin = QLabel(""); self.origin.setObjectName("SkillLibraryBadge")
        top.addWidget(self.origin)
        self.save_button = self._button("保存", self.save_current, primary=True)
        self.cancel_button = self._button("取消", self.cancel_edit)
        for widget in (self.save_button, self.cancel_button):
            top.addWidget(widget)
        detail_layout.addLayout(top)
        self.hint = QLabel(""); self.hint.setObjectName("SkillLibraryMuted")
        self.hint.setWordWrap(True); detail_layout.addWidget(self.hint)

        self.detail_scroll = QScrollArea()
        self.detail_scroll.setObjectName("SkillDetailScroll")
        self.detail_scroll.setWidgetResizable(True)
        self.detail_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.detail_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        detail_layout.addWidget(self.detail_scroll, 1)
        self.domain_page = QWidget(); domain_layout = QVBoxLayout(self.domain_page)
        domain_layout.setContentsMargins(0, 0, 0, 0); domain_layout.setSpacing(9)
        self.domain_page.setObjectName("SkillDomainPage")
        self.domain_toggle = self._button("⌄ 领域技能内容", self.toggle_domain_content)
        self.domain_toggle.setObjectName("SkillDomainToggle")
        domain_layout.addWidget(self.domain_toggle)
        self.domain_fields = QWidget(); fields_layout = QVBoxLayout(self.domain_fields)
        fields_layout.setContentsMargins(0, 0, 0, 0); fields_layout.setSpacing(9)
        self.skill_id = self._field(fields_layout, "技能 ID", QLineEdit())
        self.description = self._field(fields_layout, "简介", QPlainTextEdit())
        self.description.setFixedHeight(66)
        self.when = self._field(fields_layout, "适用场景", QPlainTextEdit())
        self.when.setFixedHeight(66)
        self.workflow = self._field(fields_layout, "工作流配置（JSON，可留空）", QPlainTextEdit())
        self.workflow.setFixedHeight(132)
        self.stage_toggle = self._button("⌄ 执行阶段指令", self.toggle_stages)
        self.stage_toggle.setObjectName("SkillDomainToggle")
        fields_layout.addWidget(self.stage_toggle)
        self.tabs = QTabWidget(); self.tabs.setObjectName("SkillLibraryStages")
        self.stage_edits = {}
        for key, stage_name in STAGES:
            edit = QPlainTextEdit(); edit.setPlaceholderText(f"填写{stage_name}阶段的指令…")
            self.stage_edits[key] = edit
            self.tabs.addTab(edit, stage_name)
        self.tabs.setMinimumHeight(286)
        fields_layout.addWidget(self.tabs, 1)
        domain_layout.addWidget(self.domain_fields, 1)
        self.detail_scroll.setWidget(self.domain_page)

        self.setup_details(body, detail, root)
        self.skill_id.textChanged.connect(self._mark_dirty)
        for field in (self.description, self.when, self.workflow, *self.stage_edits.values()):
            field.textChanged.connect(self._mark_dirty)
        self.reload()

    def _button(self, label, callback, *, primary=False):
        button = QPushButton(label)
        button.setObjectName("SkillLibraryPrimary" if primary else "SkillLibraryButton")
        button.clicked.connect(callback)
        return button

    def _field(self, layout, label, widget):
        layout.addWidget(skill_heading(label))
        layout.addWidget(widget)
        widget.setObjectName("SkillDomainText")
        return widget

    def _mark_dirty(self, *_):
        if self._loading_fields or not (self.editing or self.creating):
            return
        self._dirty = True
        self._update_actions()

    def toggle_domain_content(self):
        visible = self.domain_fields.isHidden()
        self.domain_fields.setVisible(visible)
        self.domain_toggle.setText(("⌄" if visible else "›") + " 领域技能内容")
        self._sync_content_height()

    def toggle_stages(self):
        visible = self.tabs.isHidden()
        self.tabs.setVisible(visible)
        self.stage_toggle.setText(("⌄" if visible else "›") + " 执行阶段指令")
        self._sync_content_height()

    def system_instructions(self, body, heading):
        spec = self.current_data["spec"]
        details = QWidget()
        fields = QVBoxLayout(details)
        fields.setContentsMargins(0, 0, 0, 0)
        fields.setSpacing(SECTION_GAP)
        for key, title in (("source", "资料来源"), ("output", "输出要求"), ("prompt", "完整指令")):
            section = detail_section(fields, title)
            section.addWidget(label(spec[key], "color:#d0dbea;", wrap=True))
        details.hide()
        body.addWidget(details)

        def expand(checked):
            toggle.setText("收起指令" if checked else "展开指令")
            details.setVisible(checked)

        toggle = action("展开指令", expand)
        toggle.setCheckable(True)
        heading.addWidget(toggle)

    def copy_upstream_package(self):
        folder = method_folder(self.current_key[1])
        name, ok = QInputDialog.getText(self, "另存为自定义", "技能目录名（小写字母、数字和连字符）",
                                       text=folder.name + "-copy")
        if not ok:
            return
        try:
            saved = copy_package(folder, name.strip())
        except (OSError, ValueError) as exc:
            self._error("复制技能失败", exc)
            return
        self.clear_search()
        self.reload(preferred=("domain", saved["id"]))

    def current_files(self):
        if self.current_data:
            return skill_files(self.current_data)
        return profile_files(self.items[self.current_key[1]], self.data_root)

    def edit_document(self):
        try:
            path = self.current_data["folder"] / "SKILL.md"
            if path.is_symlink() or path.parent.is_symlink():
                raise ValueError("技能不能使用符号链接")
            text = path.read_text("utf-8-sig")
        except (OSError, ValueError) as exc:
            self._error("读取技能失败", exc)
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("编辑技能 · " + self.current_data["id"])
        dialog.resize(920, 620)
        layout = QVBoxLayout(dialog)
        viewer = QPlainTextEdit(dialog)
        viewer.setPlainText(text)
        layout.addWidget(viewer, 1)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        actions.addStretch()
        actions.addWidget(action("取消", dialog.reject))

        def save():
            try:
                save_document(self.current_data["id"], viewer.toPlainText())
            except (ValueError, OSError) as exc:
                self._error("保存技能失败", exc)
                return
            dialog.accept()

        actions.addWidget(action("保存", save, primary=True))
        if dialog.exec():
            self.reload(preferred=self.current_key)
        dialog.deleteLater()

    def _sync_content_height(self):
        minimum = (52 if self.domain_fields.isHidden() else
                   700 if self.tabs.isHidden() else 1010)
        self.domain_page.setMinimumHeight(minimum)
        self.domain_page.updateGeometry()

    def confirm_leave(self):
        if not (self.editing or self.creating):
            return True
        if not self._discard_changes():
            return False
        self.cancel_edit()
        return True

    def _saved_status(self, skill_id):
        window = self.window()
        if hasattr(window, "statusBar"):
            window.statusBar().showMessage(f"已保存 · {skill_id}")

    def reload(self, preferred=None):
        try:
            self.entries = list_skills() + list_disabled_skills()
            self.load_settings()
        except (OSError, ValueError) as exc:
            self._error("读取能力库失败", exc)
            self.setEnabled(False)
            return
        self.setEnabled(True)
        self.current_data = None
        self.refresh_catalog(preferred=preferred)

    def refresh_palette(self):
        self.apply_library_style()
        if not (self.editing or self.creating):
            self.reload(self.current_key)

    def select_item(self, item, previous):
        if self._loading or item is None:
            return
        key = item.data(Qt.ItemDataRole.UserRole)
        if key is None or (key == self.current_key and self.current_data is not None and not self.creating):
            return
        if (self.editing or self.creating) and not self._discard_changes():
            self._loading = True
            if previous is not None:
                self.catalog.setCurrentItem(previous)
            self._loading = False
            return
        self._load_key(key)

    def _load_key(self, key):
        category, identifier = key
        if category == "entry":
            if not self.items[identifier].system:
                self.show_entry(self.items[identifier])
                return
            category = SYSTEM_CATEGORIES[identifier]
        if key[0] == "disabled":
            data = next((item for item in self.entries if item["id"] == key[1] and
                         item.get("disabled")), None)
            if data is None:
                return
        else:
            try:
                data = read_skill(identifier, category)
            except (OSError, ValueError) as exc:
                self._error("读取技能失败", exc)
                return
        self.current_key, self.current_data = key, data
        self.editing = self.creating = False
        self._dirty = False
        self._update_actions()
        self.show_card(self.items[identifier])

    def domain_panel(self, body, heading, data=None):
        if data is None:
            data = self.current_data
        rows = []
        for index, (key, title) in enumerate(STAGES, 1):
            full = data["instructions"][key]
            brief = full.split("。", 1)[0].split("；", 1)[0].strip()
            if len(brief) > 36:
                brief = brief[:35] + "…"
            rows.append((self.step_row(body, f"{index:02}", brief, title), brief, full))

        def expand(checked):
            toggle.setText("收起指令" if checked else "展开指令")
            for widget, brief, full in rows:
                widget.setText(full if checked else brief)

        toggle = action("展开指令", expand)
        toggle.setCheckable(True)
        heading.addWidget(toggle)
        if data.get("disabled"):
            body.addWidget(label("此内置技能已停用，恢复后可重新配置。", "color:#a6b8ce;", wrap=True))
            return
        workflow = data["manifest"].get("workflow", {})
        if workflow:
            minimum = workflow.get("min_tasks", 2)
            maximum = workflow.get("max_tasks", 3)
            supplements = workflow.get("max_supplements", 1)
            source = "网页" if workflow.get("default_external_source") == "web" else "学术资料"
            limit = f"最多补查 {supplements} 次" if supplements else "不追加补查"
            body.addWidget(label(f"子任务 {minimum}–{maximum} 个    ·    {limit}    ·    默认来源 {source}",
                                 "font-size:12px;color:#a6b8ce;", wrap=True))

    def _show_editor(self):
        data = self.current_data
        self.pages.setCurrentIndex(0)
        if self.domain_fields.isHidden():
            self.toggle_domain_content()
        self._sync_content_height()
        self.detail_scroll.verticalScrollBar().setValue(0)
        self.name.setText("新建领域技能" if self.creating else self.items[data["id"]].name)
        self.origin.setText("新建" if self.creating else "用户覆盖" if data.get("overridden") else
                            "用户" if data["origin"] == "user" else "内置")
        self.hint.show()
        self.hint.setText("填写技能 ID、简介、适用场景和五段指令后保存。" if self.creating else
                          "保存后将使用你的修改，内置版本会保留。" if data["origin"] == "builtin" else
                          "保存后修改生效。")
        self._loading_fields = True
        manifest = data["manifest"]
        self.skill_id.setText(manifest["id"])
        self.description.setPlainText(manifest["description"])
        self.when.setPlainText(manifest["when"])
        self.workflow.setPlainText(json.dumps(manifest.get("workflow", {}), ensure_ascii=False, indent=2))
        for key, _ in STAGES:
            self.stage_edits[key].setPlainText(data["instructions"][key])
        self._loading_fields = False
        self._update_actions()

    def _update_actions(self):
        editing = self.editing or self.creating
        for widget in (self.skill_id, self.description, self.when, self.workflow,
                       *self.stage_edits.values()):
            widget.setReadOnly(not editing)
        self.skill_id.setReadOnly(not self.creating)
        for control in [self.scope_picker, self.filters, *self.sections.values()]:
            control.setEnabled(not editing)
        self.catalog.setEnabled(not editing)
        self.search.setEnabled(not editing)
        self.import_button.setEnabled(not editing)
        self.new_button.setEnabled(not editing)
        self.save_button.setVisible(editing)
        self.save_button.setEnabled(editing and self._dirty)
        self.cancel_button.setVisible(editing)

    def _discard_changes(self):
        if not self._dirty:
            return True
        result = QMessageBox.question(self, "放弃修改？", "当前技能尚未保存，确定放弃修改吗？",
                                      QMessageBox.StandardButton.Discard |
                                      QMessageBox.StandardButton.Cancel,
                                      QMessageBox.StandardButton.Cancel)
        return result == QMessageBox.StandardButton.Discard

    def new_skill(self):
        if self.editing and not self._discard_changes():
            return
        self.current_key = None
        self.current_data = {"id": "", "category": "domain", "origin": "user",
                             "manifest": {"id": "", "description": "", "when": ""},
                             "instructions": {key: "" for key, _ in STAGES}}
        self.creating, self.editing = True, False
        self._dirty = False
        self._show_editor()
        self.skill_id.setFocus()

    def edit_current(self):
        if not self.current_data or not self.current_data.get("editable"):
            return
        if self.current_data["instructions"] is None:
            self.edit_document()
            return
        self.editing = True
        self._dirty = False
        self._show_editor()
        self.description.setFocus()

    def cancel_edit(self):
        if self.creating:
            self.creating = False
            self._dirty = False
            self.current_data = None
            self.refresh_catalog()
        elif self.current_key:
            self._load_key(self.current_key)

    def save_current(self):
        if not (self.editing or self.creating) or not self._dirty:
            return
        try:
            workflow_text = self.workflow.toPlainText().strip()
            workflow = json.loads(workflow_text) if workflow_text else {}
            manifest = {"id": self.skill_id.text().strip(),
                        "description": self.description.toPlainText().strip(),
                        "when": self.when.toPlainText().strip()}
            if workflow:
                manifest["workflow"] = workflow
            instructions = {key: self.stage_edits[key].toPlainText().strip()
                            for key, _ in STAGES}
            if self.creating and any(entry["id"] == manifest["id"] and
                                     entry["category"] == "domain" for entry in self.entries):
                raise ValueError("技能 ID 已存在；请选中已有技能进行编辑。")
            saved = save_domain_skill(manifest, instructions)
        except (OSError, ValueError, TypeError) as exc:
            self._error("保存技能失败", exc)
            return
        self.editing = self.creating = False
        preferred = ("domain", saved["id"])
        self.current_key = None
        self.current_data = None
        self.clear_search()
        self._update_actions()
        self.reload(preferred=preferred)
        self._saved_status(saved["id"])

    def delete_current(self):
        data = self.current_data
        if data is None or data["category"] != "domain" or data.get("disabled"):
            return
        builtin = data["origin"] == "builtin" or data.get("overridden")
        if builtin:
            answer = QMessageBox.question(self, "停用技能", f"确定停用内置领域技能「{data['id']}」吗？",
                                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                                          QMessageBox.StandardButton.Cancel)
            if answer != QMessageBox.StandardButton.Yes:
                return
        elif not self.confirm_removal("删除技能", f"确定删除用户技能「{data['id']}」吗？"):
            return
        try:
            delete_domain_skill(data["id"])
        except (OSError, ValueError) as exc:
            self._error("删除技能失败", exc)
            return
        preferred = ("disabled", data["id"]) if builtin else None
        self.current_key = None
        self.current_data = None
        self.reload(preferred=preferred)

    def restore_current(self):
        data = self.current_data
        if data is None or not data.get("disabled"):
            return
        try:
            restore_domain_skill(data["id"])
        except (OSError, ValueError) as exc:
            self._error("恢复技能失败", exc)
            return
        self.current_key = None
        self.current_data = None
        self.reload(preferred=("domain", data["id"]))

    def import_skill(self):
        path, _ = QFileDialog.getOpenFileName(self, "导入技能", "", "Agent Skills (SKILL.md *.zip)")
        if not path:
            return
        try:
            loaded = import_domain_skill(path)
        except FileExistsError:
            answer = QMessageBox.question(self, "覆盖已有技能？",
                                          "同名技能已存在。确定用导入文件覆盖吗？",
                                          QMessageBox.StandardButton.Yes |
                                          QMessageBox.StandardButton.Cancel,
                                          QMessageBox.StandardButton.Cancel)
            if answer != QMessageBox.StandardButton.Yes:
                return
            try:
                loaded = import_domain_skill(path, replace=True)
            except (OSError, ValueError, TypeError) as exc:
                self._error("导入技能失败", exc); return
        except (OSError, ValueError, TypeError) as exc:
            self._error("导入技能失败", exc); return
        self.clear_search()
        self.reload(preferred=("domain", loaded["id"]))

    def export_current(self):
        if not self.current_key:
            return
        try:
            name, files = self.current_files()
        except (ValueError, OSError) as exc:
            self._error("读取技能文件失败", exc)
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "导出技能", f"{name}.zip", "技能包 (*.zip)")
        if not path:
            return
        if not path.lower().endswith(".zip"):
            path += ".zip"
        try:
            skill_packages.export(path, name, files)
        except (OSError, ValueError, TypeError) as exc:
            self._error("导出技能失败", exc)

    def _error(self, title, error):
        QMessageBox.warning(self, title, str(error))
