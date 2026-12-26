"""Browse capabilities, edit permissions and test tools in place."""
from copy import deepcopy
import sqlite3
from pathlib import Path
from dataclasses import asdict

from PySide6.QtCore import QSize, QSignalBlocker, Qt, QThreadPool
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox, QFileDialog, QGridLayout, QFrame, QHBoxLayout, QListWidgetItem, QMessageBox,
    QPushButton, QScrollArea, QStackedWidget, QVBoxLayout, QWidget,
)

from lumileaf.research_agent import codex_skills, domain_registry, openapi_client, openapi_tools
from lumileaf.research_agent.capabilities import (
    CodexEntry, MCP_SERVER, UPSTREAM, document_steps, domain_entry, effective, entries, layers, load_profiles, save_profiles,
)
from lumileaf.research_agent.policy import MCP, read_policy, resolve
from lumileaf.research_agent.mcp_client import MCPError
from lumileaf.research_agent.mcp_research import probe
from lumileaf.services.external_access import AccessStore
from .window_parts.jobs import Job
from .capability_labels import display_entry, matches, search_key, subtitle
from .capability_widgets import (CatalogRow, Header, ProfileEditor, RelatedTools, action, combo, label,
                                 skill_heading, chart_example)
from .theme import theme_color, theme_css
from .work_rail import menu_symbol_icon


SECTION_GAP = 24
OPENALEX_STAGES = {
    "opening": ("正在打开授权页", "请在浏览器登录 OpenAlex，并点击 Allow（允许）。"),
    "waiting": ("等待授权", "请在 OpenAlex 授权页点击 Allow（允许）。首次注册后如果停在首页或账号页，"
                "请点右下角「继续授权」重新打开授权页。"),
    "received": ("已收到授权", "正在获取 OpenAlex 访问令牌…"),
    "verifying": ("正在验证", "已登录，正在通过 OpenAlex 读取公开样例…"),
}


def detail_section(parent, title=None):
    section = QVBoxLayout()
    section.setSpacing(10)
    parent.addLayout(section)
    if title:
        section.addWidget(skill_heading(title))
    return section


class CapabilityPage:
    def setup_library(self, parent, root, heading):
        self.host = parent
        self.data_root = parent.library.root if parent else domain_registry.USER_DOMAIN_ROOT
        self.turns = {}
        self.tests_pending = set()
        self.last_test = None
        self.mcp_pending = {}
        self.mcp_results = {}
        self.openalex_attempt = None
        self.openalex_stage = None
        self.skill_order = []
        self.section = "method"
        self.back_key = None
        self.scope_picker = combo(["全局设置"])
        self.scope_picker.setAccessibleName("生效范围")
        self.scope_picker.setMaximumWidth(210)
        self.scope_picker.currentIndexChanged.connect(self._scope_changed)
        heading.addWidget(self.scope_picker)
        heading.addWidget(self.import_button)
        self.new_button = action("＋ 新建技能", self.new_profile, primary=True)
        heading.addWidget(self.new_button)
        root.addLayout(heading)
        tabs = QHBoxLayout()
        tabs.setSpacing(18)
        self.sections = {}
        for key, name, icon in (("method", "技能", "skills"), ("tool", "工具", "settings"),
                                ("mcp", "MCP 服务", "link")):
            button = QPushButton(name)
            button.setObjectName("CapabilityTab")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setCheckable(True)
            button.setMinimumHeight(42)
            button.setProperty("caption", name)
            button.setProperty("symbol", icon)
            button.clicked.connect(lambda _, tab=key: self.open_tab(tab))
            tabs.addWidget(button)
            self.sections[key] = button
        tabs.addStretch()
        root.addLayout(tabs)
        self.filters = combo(["全部", "已启用", "未启用", "自定义"])
        self.filters.setAccessibleName("筛选状态")
        self.filters.currentIndexChanged.connect(self.refresh_catalog)
        self.apply_library_style()

    def apply_library_style(self):
        self.setStyleSheet(theme_css("""
            QPushButton#CapabilityTab {background:transparent;color:#a6b8ce;border:0;
              border-radius:0;padding:6px 9px;border-bottom:2px solid transparent;}
            QPushButton#CapabilityTab:checked {color:#66ddda;border-bottom:2px solid #66ddda;font-weight:600;}
            QPushButton#CapabilityTab:hover {color:#eaf4ff;}
            QListWidget#SkillCatalog::item {background:transparent;padding:0;margin:2px 0;border:1px solid transparent;}
            QListWidget#SkillCatalog::item:hover {background:#162130;border-color:#364458;}
            QListWidget#SkillCatalog::item:selected {background:#17313c;border-color:#66ddda;}
            QFrame#CapabilityDetail {border:1px solid #364458;background:#101824;border-radius:12px;}
            QScrollArea#ProfileScroll, QWidget#ProfileContent {border:none;background:transparent;}
            QPushButton#SkillLibraryButton, QPushButton#SkillLibraryPrimary {padding:6px 12px;min-height:19px;}
            QComboBox {border-radius:7px;padding:4px 36px 4px 10px;background:#162130;border:1px solid #3c5369;}
        """))

    def setup_details(self, body, detail, root):
        self.pages = QStackedWidget()
        self.pages.addWidget(detail)
        self.panel = QFrame()
        self.panel.setObjectName("CapabilityDetail")
        self.panel_box = QVBoxLayout(self.panel)
        self.panel_box.setContentsMargins(1, 1, 1, 1)
        self.panel_box.setSpacing(0)
        self.pages.addWidget(self.panel)
        body.addWidget(self.pages, 6)
        self.footer = label("", "font-size:12px;color:#a6b8ce;")
        root.addLayout(body, 1)
        root.addWidget(self.footer)

    def load_settings(self):
        workspace = getattr(self.host, "research_workspace", None)
        space = workspace.selected() if workspace else None
        self.project = space["id"] if space else None
        target = (self.project, space.get("session_id", "default") if space else None)
        if getattr(self, "target", None) != target:
            self.target = target
            self.scope = 0
        with QSignalBlocker(self.scope_picker):
            self.scope_picker.clear()
            self.scope_picker.addItem("全局设置")
            if space:
                self.scope_picker.addItems(["课题 · " + space["name"][:16], "本会话 · 下一次提问"])
            self.scope_picker.setCurrentIndex(self.scope)
        self.scope_picker.setToolTip("在研究空间选择课题和会话后可单独设置" if not space else
                                     "课题和下一次提问只能收窄上级权限")
        self.config = load_profiles(self.data_root)
        self.ceiling = resolve(read_policy(self.data_root, self.project or "") if self.scope else
                               read_policy(self.data_root, ""), space.get("research_policy", {}) if self.scope else {})
        self.items = entries(self.config)
        try:
            self.external_enabled = bool(AccessStore(self.data_root).gate()[0])
        except (sqlite3.Error, OSError):
            self.external_enabled = False
        self.items.update((e["id"], domain_entry(e)) for e in self.entries if e["category"] == "domain")
        self.items = {key: display_entry(a) for key, a in self.items.items()}
        # Preserve the visible order across edits, filters and tab switches. New
        # methods are appended to the profiles file, so visit them newest first.
        custom = [a.id for a in self.items.values() if a.skill and a.custom]
        custom.extend(e["id"] for e in self.entries if e["origin"] == "user" and not e.get("overridden"))
        known = set(self.skill_order)
        added = [key for key in reversed(custom) if key not in known]
        self.skill_order = added + [key for key in self.skill_order if key in self.items]

    def _scope_changed(self, index):
        self.scope = index
        self.reload(self.current_key)

    def scopes(self):
        return layers(self.config, self.project, self.turns.get(self.target, {}))[:self.scope+1]

    def restricted(self, a):
        if a.id == MCP_SERVER:
            return "仅全局设置可修改" if self.scope else ""
        if a.skill and "skills" in self.ceiling and a.id not in self.ceiling["skills"]:
            return "研究权限文件限制"
        if a.id in (MCP | {"library", "web", "crossref"}) and a.id not in self.ceiling["tools"]:
            return "研究权限文件限制"
        if a.operation and ("openapi" not in self.ceiling["tools"] or
                            a.id not in self.ceiling.get("get_tools", [a.id])):
            return "研究权限文件限制"
        if a.id.startswith("local.") and not a.preview:
            if a.id not in self.ceiling.get("local_tools", {a.id}):
                return "研究权限文件限制"
            if not self.options(self.items["library"])["enabled"]:
                return "Library Search 已停用"
            if a.id == "local.table" and not self.options(self.items["local.pdf"])["enabled"]:
                return "PyMuPDF · Text Search 已停用"
        if self.scope and not effective(a, self.scopes()[:-1])["enabled"]:
            return "上级已停用"
        return ""

    def options(self, a):
        if a.id == MCP_SERVER:
            return dict(enabled=self.external_enabled, connected=self.external_enabled)
        opt = effective(a, self.scopes())
        if self.restricted(a) or a.archived:
            opt["enabled"] = False
        return opt

    def _persist(self, config, preferred=None, *, changed=None):
        try:
            save_profiles(self.data_root, config)
        except (ValueError, OSError) as exc:
            self._error("无法保存技能设置", exc)
            self.reload(self.current_key)
            return False
        if changed is not None:
            self.config = config
            self.refresh_catalog(changed=changed)
        else:
            self.reload(preferred or self.current_key)
        return True

    def change(self, a, *, inherit=False, **changes):
        if a.id in MCP and not self.scope:
            changes["live"] = True
        if a.system and "enabled" in changes:
            return
        if self.scope == 2:
            layer = self.turns.setdefault(self.target, {})
            config = None
        else:
            config = deepcopy(self.config)
            layer = config["layers"].setdefault("global" if not self.scope else "project:" + self.project, {})
        if inherit:
            layer.pop(a.id, None)
        else:
            layer.setdefault(a.id, {}).update(changes)
        if config is not None:
            self._persist(config, changed=a)
        else:
            self.refresh_catalog(changed=a)

    def clear_search(self):
        with QSignalBlocker(self.filters), QSignalBlocker(self.search):
            self.filters.setCurrentIndex(0)
            self.search.clear()

    def open_tab(self, tab, preferred=None):
        self.section = tab
        self.back_key = None
        self.clear_search()
        self.current_key = None
        self.reload(preferred)

    def open_related(self, dep):
        back = self.current_key
        self.open_tab(self.items[dep].category, ("entry", dep))
        self.back_key = back
        self.show_entry(self.items[dep])

    def _toggle_entry(self, a, value):
        if a.preview or self.restricted(a):
            return
        if a.id == MCP_SERVER:
            try:
                AccessStore(self.data_root).enable(value)
            except (sqlite3.Error, OSError) as exc:
                self._error("无法保存外部访问设置", exc)
            self.reload(self.current_key)
            return
        if a.category == "mcp" and value and not self.options(a)["connected"]:
            self.reload(("entry", a.id))
            return
        self.change(a, enabled=value)

    def update_tabs(self):
        for key, b in self.sections.items():
            active = key == self.section
            b.setChecked(active)
            b.setIcon(menu_symbol_icon(b.property("symbol"), color="#66ddda" if active else "#a6b8ce", size=18))
            count = sum(a.category == key or (a.category == "domain" and key == "method")
                        for a in self.items.values())
            b.setText(b.property("caption") + f"   {count}")
        self.new_button.setText({"method": "＋ 新建技能", "tool": "＋ 新建工具",
                                 "mcp": "＋ 添加服务"}.get(self.section, ""))
        self.import_button.setVisible(self.section in ("method", "tool"))
        self.import_button.setText("导入工具" if self.section == "tool" else "导入技能")
        if self.section == "tool":
            self.footer.setText("  OpenAPI 3.x   ·   仅支持公网 HTTPS GET   ·   自定义工具测试会发送真实请求")
            return
        if self.section == "mcp":
            self.footer.setText("  深度搜索按需使用已启用服务   ·   发送查询词或公开链接   ·   测试调用使用公开样例")
            return
        self.footer.setText(("  本会话的下一次提问后自动恢复继承" if self.scope == 2 else
                             "  会话内容隔离   ·   外部访问单独授权") + "      工具测试使用内置样例，技能测试仅加载指令")

    def refresh_catalog(self, _text=None, *, preferred=None, changed=None):
        if not hasattr(self, "items"):
            return
        self.update_tabs()
        selected = preferred or self.current_key
        self._loading = True
        term = search_key(self.search.text())
        mode = self.filters.currentIndex()
        candidates = [a for a in self.items.values() if a.category == self.section or
                      (self.section == "method" and a.category == "domain")]
        if self.section == "method":
            rank = {key: i for i, key in enumerate(self.skill_order)}
            candidates.sort(key=lambda a: (a.system, rank.get(a.id, len(rank))))
        count = sum(self.options(a)["enabled"] for a in candidates)
        self.total.setText(f"已启用  {count} / {len(candidates)}")
        rows = []
        for a in candidates:
            opts = self.options(a)
            custom = a.custom or a.source == "用户"
            if ((mode == 1 and not opts["enabled"]) or (mode == 2 and opts["enabled"]) or
                    (mode == 3 and not custom) or
                    not matches(a, term, extended=True)):
                continue
            disabled = a.archived
            key = (("disabled" if disabled else "domain") if a.category == "domain" else "entry", a.id)
            rows.append((key, a, opts))

        # A settings change should not reset scroll, focus or the clicked row.
        previous = self.catalog.verticalScrollBar().value()
        same_rows = changed is not None and self.catalog.count() == len(rows) and all(
            self.catalog.item(i).data(Qt.ItemDataRole.UserRole) == row[0] for i, row in enumerate(rows))
        if not same_rows:
            self.catalog.clear()
        for i, (key, a, opts) in enumerate(rows):
            if same_rows:
                widget = self.catalog.itemWidget(self.catalog.item(i))
            else:
                item = QListWidgetItem()
                item.setData(Qt.ItemDataRole.UserRole, key)
                item.setData(Qt.ItemDataRole.AccessibleTextRole, a.name)
                item.setToolTip(a.name + "\n" + a.description)
                item.setSizeHint(QSize(0, max(70, self.fontMetrics().height()*2+27)))
                item.setBackground(QColor(theme_color("#172736")))
                self.catalog.addItem(item)
                widget = CatalogRow(a, lambda checked, entry=a: self._toggle_entry(entry, checked))
                self.catalog.setItemWidget(item, widget)
            restricted = self.restricted(a)
            status = "待恢复 · " if a.archived else "已限制 · " if restricted else ""
            widget.subtitle.set_summary(status + subtitle(a))
            widget.toggle.set_state(opts["enabled"], not a.archived and not restricted
                                    and not a.preview)
        if rows and not same_rows:
            self.catalog.fit_rows()
            index = next((i for i, row in enumerate(rows) if row[0] == selected), 0)
            self.catalog.setCurrentRow(index)
            if changed is not None:
                self.catalog.doItemsLayout()
                self.catalog.verticalScrollBar().setValue(previous)
            elif index == 0:
                self.catalog.scrollToTop()
        self._loading = False
        if same_rows and changed.skill and self.current_key and self.current_key[1] != changed.id:
            # Switching another skill cannot affect this card. Keep its expanded details and position.
            return
        if rows:
            self._load_key(self.catalog.currentItem().data(Qt.ItemDataRole.UserRole))
        else:
            self.current_key = self.current_data = None
            self._update_actions()
            self.content_box().addWidget(label("没有匹配的项目，请调整搜索词或筛选条件。", wrap=True))

    def content_box(self):
        self.pages.setCurrentWidget(self.panel)
        while self.panel_box.count():
            widget = self.panel_box.takeAt(0).widget()
            widget.hide()
            widget.deleteLater()
        scroll = QScrollArea()
        scroll.setObjectName("ProfileScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("ProfileContent")
        box = QVBoxLayout(content)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        box.setAlignment(Qt.AlignmentFlag.AlignTop)
        scroll.setWidget(content)
        self.panel_box.addWidget(scroll, 1)
        return box

    def show_entry(self, a):
        self.current_key = ("entry", a.id)
        self.current_data = None
        self._update_actions()
        self.show_card(a)

    def show_card(self, a):
        opt = self.options(a)
        enabled = opt["enabled"]
        archived = a.archived
        wrap = self.content_box()
        if self.back_key:
            wrap.addWidget(action("‹  返回关联技能", lambda: self.open_tab("method", self.back_key)))
        state = "已停用 · 待恢复" if archived else self.restricted(a) or ("已启用" if enabled else "已停用")
        auth = self.openalex_attempt if a.id == "mcp.oa" else None
        if auth:
            state, auth_hint = OPENALEX_STAGES[self.openalex_stage]
        header = Header(a, state, enabled)
        if a.category == "mcp" or a.preview:
            if a.preview:
                hint = "仅保留配置，不会发送查询" if a.category == "mcp" else "仅保存配置，未接入执行器"
            else:
                hint = "已配置" if opt["connected"] else "待配置"
            header.status.setToolTip(hint)
            header.status.setAccessibleDescription(hint)
        wrap.addWidget(header)
        sections = QVBoxLayout()
        sections.setContentsMargins(22, SECTION_GAP, 22, 22)
        sections.setSpacing(SECTION_GAP)
        wrap.addLayout(sections)
        origin = self.target, self.scope, a.id
        if a.id == MCP_SERVER:
            from .external_access import server_card
            server_card(self, sections, enabled)
            return
        if enabled:
            self.test_result(sections, origin)
        if a.skill:
            free_form = a.category == "domain" and self.current_data["instructions"] is None
            if a.category != "domain" or a.when != a.description:
                scenario = detail_section(sections, "适用场景")
                scenario.addWidget(label(a.when, "color:#d0dbea;", wrap=True))
            body = detail_section(sections)
            heading = QHBoxLayout()
            heading.addWidget(skill_heading("执行步骤"))
            heading.addStretch()
            body.addLayout(heading)
            if a.workflow is not None:
                self.domain_panel(body, heading, dict(instructions=a.stages, manifest=dict(workflow=a.workflow)))
            elif isinstance(a, CodexEntry):
                try:
                    doc = codex_skills.read(Path(a.folder))
                    for i, step in enumerate(document_steps(doc), 1):
                        self.step_row(body, f"{i:02}", step)
                except (OSError, ValueError) as exc:
                    body.addWidget(label(f"无法读取技能 · {exc}", wrap=True))
                body.addWidget(label(f"只读连接 · 在学习工作台选择，或在研究提问中输入 ${a.name}。",
                                     "color:#a6b8ce;", wrap=True))
            elif a.category == "domain" and not free_form:
                self.domain_panel(body, heading)
            else:
                steps = document_steps(self.current_data["document"]) if free_form else a.steps.split("|")
                for i, step in enumerate(steps, 1):
                    self.step_row(body, f"{i:02}", step)
                if a.system:
                    self.system_instructions(body, heading)
        elif a.category == "mcp":
            body = self.mcp_panel(a, sections, opt)
        elif a.operation:
            from .openapi_dialogs import tool_info
            body = detail_section(sections, "接口与参数")
            tool_info(body, a, not self.scope)
        else:
            body = detail_section(sections, "输入与输出")
            for i, step in enumerate(a.steps.split("|")):
                self.step_row(body, ("入", "出", "域")[min(i, 2)], step)
        if a.id == "local.visual_explainer":
            sections.addWidget(chart_example())
        if a.deps:
            body = detail_section(sections, "可用时调用   ·   独立授权")
            related = RelatedTools()
            for dep in a.deps.split():
                if dep not in self.items:
                    continue
                target = self.items[dep]
                active = self.options(target)["enabled"]
                caption = ("✓ " if active else "○ ") + target.name
                chip = action(caption.replace("&", "&&"), lambda _, d=dep: self.open_related(d))
                chip.setToolTip(target.name + (" · 已启用" if active else " · 未启用") +
                                (" · 未接入" if target.preview else ""))
                chip.setStyleSheet(theme_css("font-size:12px;color:" + ("#66ddda" if active else "#a6b8ce")))
                related.add_chip(chip, caption)
            body.addWidget(related)
        if a.category == "mcp" and a.preview:
            body.addWidget(label("自定义地址仅保留配置，不向其发送查询。", wrap=True))
        elif a.preview:
            body.addWidget(label("旧版工具仅保留配置。请编辑并保存为只读 GET 工具，再手动启用。",
                                 "color:#eca16e;font-size:12px;", wrap=True))
        elif a.id in MCP:
            msg = self.mcp_results.get((self.target, self.scope, a.id), "")
            if a.id in self.mcp_pending:
                msg = auth_hint if auth else "正在读取公开样例…"
            hint = ("验证和测试会读取 W3C 标准页面。验证、测试和实际抓取均可能消耗账号额度。"
                    if a.id == "mcp.brightdata" else "开启深度搜索后按需使用。测试调用会发送公开样例，可能消耗服务额度。")
            body.addWidget(label(msg or hint,
                                 "color:#b5cde1;", wrap=True))
        elif a.id == "local.quarto":
            from lumileaf.research_agent.report_tools import executable
            path = executable("quarto")
            body.addWidget(label("已找到 Quarto · " + path if path else
                                 "未找到 Quarto，预览和导出将使用内置排版。可安装 Quarto 或设置 LUMILEAF_QUARTO。",
                                 wrap=True))
        elif a.address:
            body.addWidget(label("本项还需在研究输入区开启深度搜索。", "color:#a6b8ce;", wrap=True))
        controls = QWidget()
        buttons = QHBoxLayout(controls)
        buttons.setContentsMargins(16, 12, 16, 14)
        self.panel_box.addWidget(controls)
        if archived:
            buttons.addStretch()
            buttons.addWidget(action("恢复", self.restore_current, primary=True))
            return
        mode = self.call_mode(a, detail_section(sections), opt)
        if a.id in UPSTREAM:
            buttons.addWidget(action("另存为自定义", self.copy_upstream_package, icon="copy"))
        elif a.system:
            buttons.addWidget(action("另存为自定义", lambda: self.new_profile(original=a), icon="copy"))
        elif a.category == "domain":
            builtin = self.current_data["origin"] == "builtin" or self.current_data.get("overridden")
            self.delete_button = action("停用" if builtin else "删除", self.delete_current)
            buttons.addWidget(self.delete_button)
            buttons.addWidget(action("编辑", self.edit_current))
        elif a.custom:
            buttons.addWidget(action("删除", lambda: self.remove_profile(a)))
            buttons.addWidget(action("编辑", lambda: self.new_profile(original=a)))
        elif a.skill and not isinstance(a, CodexEntry):
            buttons.addWidget(action("另存为自定义", lambda: self.new_profile(original=a), icon="copy"))
        if a.skill:
            buttons.addWidget(action("导出", self.export_current))
        elif a.operation:
            buttons.addWidget(action("导出", lambda: self.export_tool(a)))
        buttons.addStretch()
        if a.category == "mcp":
            if a.preview:
                return
            if auth:
                if self.openalex_stage == "waiting":
                    buttons.addWidget(action("取消授权", auth.cancel.set))
                    buttons.addWidget(action("继续授权", auth.reopen.set, primary=True))
                else:
                    status = action(state + "…", lambda: None)
                    status.setEnabled(False)
                    buttons.addWidget(status)
                return
            pending = a.id in self.mcp_pending
            if opt["connected"] and not self.scope and not a.default:
                disconnect = action("断开", lambda: self.disconnect_service(a))
                disconnect.setEnabled(not pending)
                buttons.addWidget(disconnect)
            if enabled:
                test = action("测试调用", lambda: self.run_service(a, mode.currentIndex(), save=False))
                test.setEnabled(not pending)
                buttons.addWidget(test)
            if opt["connected"] and not self.scope and a.id == "mcp.oa":
                login = action("重新登录", lambda: self.run_service(a, mode.currentIndex(), login=True))
                login.setEnabled(not pending)
                buttons.addWidget(login)
            caption = ("保存权限" if opt["connected"] else
                       "登录并启用" if a.id == "mcp.oa" else "验证并启用")
            save = action(caption, lambda: self.run_service(a, mode.currentIndex(),
                          login=a.id == "mcp.oa" and not opt["connected"]), primary=True)
            save.setEnabled(not pending and not self.restricted(a))
            buttons.addWidget(save)
            return
        if enabled:
            if not a.preview:
                pending = origin in self.tests_pending
                test = action("测试中…" if pending else "测试调用", lambda: self.test_call(a), primary=True, icon="pulse")
                test.setEnabled(not pending)
                buttons.addWidget(test)
        elif not a.preview and not self.restricted(a) and a.category != "mcp":
            buttons.addWidget(action("启用", lambda: self._toggle_entry(a, True), primary=True))

    @staticmethod
    def step_row(body, number, text, stage=None):
        line = QHBoxLayout()
        num = label(number, "font-size:12px;background:#17313c;border-radius:5px;color:#66ddda;")
        num.setAlignment(Qt.AlignmentFlag.AlignCenter)
        num.setFixedSize(26, 24)
        line.addWidget(num, 0, Qt.AlignmentFlag.AlignTop)
        if stage:
            title = label(stage, "font-weight:bold;color:#eaf4ff;")
            title.setMinimumHeight(24)
            line.addWidget(title, 0, Qt.AlignmentFlag.AlignTop)
        detail = label(text, "color:#d0dbea;", wrap=True)
        line.addWidget(detail, 1)
        body.addLayout(line)
        return detail

    def call_mode(self, a, body, opt):
        line = QHBoxLayout()
        line.addWidget(skill_heading("调用方式" if a.skill else "调用权限"))
        line.addStretch()
        if a.system and self.current_data["category"] != "task":
            line.addWidget(label("自动调用"))
            body.addLayout(line)
            return None
        key = "preferred" if a.skill else "ask"
        choices = ["自动选择", "优先使用"] if a.skill else ["自动调用", "每次确认" if a.preview else "每轮确认"]
        mode = combo(choices, int(opt[key]))
        mode.setAccessibleName("调用方式")
        mode.setEnabled(not a.preview and not self.restricted(a) and not (key == "ask" and self.scope and
                        effective(a, self.scopes()[:-1])["ask"]))
        if a.id in self.mcp_pending:
            mode.setEnabled(False)
        if a.category != "mcp":
            mode.currentIndexChanged.connect(lambda i: self.change(a, **{key: bool(i)}))
        line.addWidget(mode)
        body.addLayout(line)
        if self.scope and a.id in self.scopes()[-1]:
            body.addWidget(action("恢复继承", lambda: self.change(a, inherit=True)))
        return mode

    def mcp_panel(self, a, sections, opt):
        pending = self.mcp_pending.get(a.id)
        if pending and pending[0][:2] == (self.target, self.scope) and pending[1]:
            opt = {**opt, **pending[1]}
        if a.id == "mcp.git":
            access = detail_section(sections, "搜索范围")
            access.addWidget(label("使用本机 GitHub CLI 登录。提问时可写 owner/repo 或 GitHub 链接，"
                                   "未指定时按关键词搜索公开仓库。", wrap=True))
        elif a.id == "mcp.brightdata":
            access = detail_section(sections, "网页深度阅读")
            access.addWidget(label("复用「设置 → 搜索 API」中的 Bright Data API Key。网页检索由 SERP API 完成，"
                                   "MCP 每次检索最多读取 3 个结果。也可在提问中直接提供公开链接。", wrap=True))
        body = detail_section(sections, "开放工具   ·   只读")
        if a.id == "mcp.oa":
            body.addWidget(label("通过浏览器授权 OpenAlex。查询消耗账号额度，令牌保存在系统钥匙串。", wrap=True))
        grid = QGridLayout()
        body.addLayout(grid)
        self.grants = {}
        parent = effective(a, self.scopes()[:-1]) if self.scope else None
        for i, item in enumerate(a.steps.split("|")):
            name, _, key = item.partition("~")
            check = QCheckBox(name)
            check.setObjectName("McpGrant")
            check.setCursor(Qt.CursorShape.PointingHandCursor)
            check.setToolTip(key or name)
            default = i < 2 or (a.id == "mcp.git" and key == "get_file_contents")
            check.setChecked(item in opt["grant"] if opt["connected"] else default)
            check.setEnabled(not pending and (parent is None or item in parent["grant"]))
            grid.addWidget(check, i // 2, i % 2)
            self.grants[item] = check
        return body

    def grant_settings(self, a, ask):
        settings = dict(grant=[k for k, w in self.grants.items() if w.isChecked() and w.isEnabled()],
                        ask=bool(ask))
        if not settings["grant"]:
            self._error("无法保存", "请至少选择一个只读工具，或关闭整个服务。")
            return
        if not self.scope:
            settings["connected"] = True
        if not self.options(a)["connected"]:
            settings["enabled"] = True
        return settings

    def run_service(self, a, ask, *, save=True, login=False):
        if a.id not in MCP or a.id in self.mcp_pending or self.restricted(a):
            return
        settings = self.grant_settings(a, ask)
        if not settings:
            return
        current = self.options(a)
        if save and current["connected"] and not login:
            self.mcp_results.pop((self.target, self.scope, a.id), None)
            self.change(a, **settings)
            return
        if not save and settings["grant"] != current["grant"]:
            self._error("请先保存权限", "工具权限已更改，请先保存后再测试。")
            return
        options = dict(tools=[g.partition("~")[2] for g in settings["grant"]])
        origin = self.target, self.scope, a.id
        self.mcp_pending[a.id] = (origin, settings if save else None, current)
        attempt = None
        if login and a.id == "mcp.oa":
            from lumileaf.research_agent.openalex_auth import LoginAttempt, login as authorize
            attempt = self.openalex_attempt = LoginAttempt()
            self.openalex_stage = "opening"
        self.show_card(a)

        def verify(progress):
            try:
                if attempt:
                    authorize(attempt, progress)
                    progress("verifying")
                return a.id, True, probe(a.id, options)
            except MCPError as exc:
                return a.id, False, str(exc)
            except Exception as exc:
                return a.id, False, "无法完成验证（" + type(exc).__name__ + "）"

        job = Job(verify, streaming=True)
        if attempt:
            job.signals.chunk.connect(self.openalex_progress, Qt.ConnectionType.QueuedConnection)
        job.signals.done.connect(self.service_finished, Qt.ConnectionType.QueuedConnection)
        QThreadPool.globalInstance().start(job)

    def openalex_progress(self, stage):
        if not self.openalex_attempt:
            return
        self.openalex_stage = stage
        if self.section == "mcp" and self.current_key == ("entry", "mcp.oa"):
            self.show_card(self.items["mcp.oa"])

    def service_finished(self, result):
        key, success, message = result
        origin, settings, current = self.mcp_pending.pop(key)
        if key == "mcp.oa":
            self.openalex_attempt = None
            self.openalex_stage = None
        self.mcp_results[origin] = ("验证成功 · " if success else "验证失败 · ") + message
        if key not in self.items:
            return
        if origin[:2] != (self.target, self.scope):
            if self.section == "mcp" and self.current_key == ("entry", key):
                self.show_card(self.items[key])
            return
        entry = self.items[key]
        if success and settings and not self.restricted(entry) and current == self.options(entry):
            self.change(entry, **settings)
        elif self.section == "mcp" and self.current_key == ("entry", key):
            self.show_card(entry)
            if not success and settings and current == self.options(entry):
                for name, check in self.grants.items():
                    check.setChecked(name in settings["grant"])

    def disconnect_service(self, a):
        if a.id == "mcp.oa":
            from lumileaf.research_agent.openalex_auth import disconnect
            try:
                disconnect()
            except Exception:
                self._error("断开失败", "无法清除系统钥匙串中的 OpenAlex 登录信息。")
                return
        self.mcp_results = {k: v for k, v in self.mcp_results.items() if k[2] != a.id}
        data = deepcopy(self.config)
        for layer in [*data["layers"].values(), *self.turns.values()]:
            layer.pop(a.id, None)
        self._persist(data)

    def import_tools(self):
        from .openapi_dialogs import ImportTools
        dialog = ImportTools(self)
        accepted = dialog.exec()
        dialog.deleteLater()
        if not accepted:
            return
        data = deepcopy(self.config)
        names = {a.name.casefold() for a in self.items.values()}
        added = []
        try:
            for title, description, spec in dialog.selected:
                name = title
                index = 1
                while name.casefold() in names:
                    index += 1
                    suffix = f" ({index})"
                    name = title[:48-len(suffix)] + suffix
                a = openapi_tools.make_entry(name, description, spec)
                data["custom"][a.id] = asdict(a)
                added.append(a)
                names.add(name.casefold())
        except ValueError as exc:
            self._error("导入工具失败", str(exc))
            return
        if added:
            self.scope = 0
            self.clear_search()
            if self._persist(data, ("entry", added[0].id)):
                self._saved_status(f"已导入 {len(added)} 个只读工具，默认停用")

    def export_tool(self, a):
        from pathlib import Path
        from lumileaf.research_agent.storage import atomic_write
        path, selected = QFileDialog.getSaveFileName(
            self, "导出 OpenAPI 工具", "openapi", "OpenAPI JSON (*.json);;OpenAPI YAML (*.yaml *.yml)")
        if not path:
            return
        if Path(path).suffix.lower() not in (".json", ".yaml", ".yml"):
            path += ".yaml" if "YAML" in selected else ".json"
        try:
            atomic_write(path, openapi_tools.export_document(a, Path(path).suffix.lower() != ".json"))
        except (OSError, ValueError) as exc:
            self._error("导出工具失败", str(exc))

    def new_profile(self, _checked=False, *, original=None):
        editor = ProfileEditor(self, self.section, self.items, original)
        accepted = editor.exec()
        editor.deleteLater()
        if not accepted:
            return
        a = editor.entry
        data = deepcopy(self.config)
        data["custom"][a.id] = asdict(a)
        if self.last_test and self.last_test[0][2] == a.id:
            self.last_test = None
        enabled = a.skill and editor.enable.isChecked()
        if not a.skill:
            for layer in [*data["layers"].values(), *self.turns.values()]:
                layer.pop(a.id, None)
        data["layers"].setdefault("global", {}).setdefault(a.id, {})["enabled"] = enabled
        self.clear_search()
        self.scope = 0
        if self._persist(data, ("entry", a.id)):
            if original and original.operation and openapi_client.account(original) != openapi_client.account(a):
                self.clear_credential(original)
            self._saved_status(a.name)

    def confirm_removal(self, title, message):
        dialog = QMessageBox(self)
        dialog.setWindowTitle(title)
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(message)
        icon = menu_symbol_icon("trash", color="#ff8585", size=88).pixmap(88, 88)
        icon.setDevicePixelRatio(2)
        dialog.setIconPixmap(icon)
        confirm = dialog.addButton("删除", QMessageBox.ButtonRole.DestructiveRole)
        cancel = dialog.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        dialog.setDefaultButton(cancel)
        dialog.setEscapeButton(cancel)
        dialog.exec()
        accepted = dialog.clickedButton() is confirm
        dialog.deleteLater()
        return accepted

    def remove_profile(self, a):
        if not self.confirm_removal("删除自定义项目", f"从所有范围删除「{a.name}」并移除关联？"):
            return
        data = deepcopy(self.config)
        del data["custom"][a.id]
        for item in data["custom"].values():
            item["deps"] = " ".join(d for d in item["deps"].split() if d != a.id)
        for layer in [*data["layers"].values(), *self.turns.values()]:
            layer.pop(a.id, None)
        if self._persist(data) and a.operation:
            self.clear_credential(a)

    def clear_credential(self, entry):
        if entry.operation["auth"]:
            try:
                openapi_client.credential(entry, "")
            except openapi_tools.ToolError as exc:
                self._error("旧密钥未清除", str(exc))

    def test_call(self, a):
        from lumileaf.research_agent.tool_samples import QUERY, run_example, skill_example
        origin = self.target, self.scope, a.id
        options = self.options(a)
        if origin in self.tests_pending or not options["enabled"] or a.preview:
            return
        if a.operation:
            from .openapi_dialogs import GetParameters
            dialog = GetParameters(self, a)
            accepted = dialog.exec()
            dialog.deleteLater()
            if not accepted:
                return
            values = dialog.values
        elif a.id in ("web", "crossref") or options["ask"]:
            message = (f"向 {a.source} 发送公开检索词「{QUERY}」进行测试。" if a.address
                       else f"允许使用内置样例测试「{a.name}」一次？")
            if a.id == "web":
                message += "本次请求可能产生费用。"
            if QMessageBox.question(self, "测试调用", message, defaultButton=QMessageBox.StandardButton.No
                                    ) != QMessageBox.StandardButton.Yes:
                return
        if origin[:2] != (self.target, self.scope) or options != self.options(a) or self.items.get(a.id) != a:
            return
        self.tests_pending.add(origin)
        self.last_test = None
        self.show_card(a)

        def execute():
            try:
                if a.operation:
                    response = openapi_client.invoke(a, values)
                    return origin, a, dict(sample="GET " + a.address, status=response["status"],
                                           output=response["text"])
                return origin, a, skill_example(a) if a.skill else run_example(a.id)
            except openapi_tools.ToolError as exc:
                return origin, a, dict(error=str(exc))
            except Exception as exc:
                message = "请检查网络和服务配置" if a.address else "未能验证样例输出"
                if isinstance(exc, ValueError) and str(exc).startswith(("未配置 Bright Data", "结果与样例")):
                    message = str(exc)
                return origin, a, dict(error=f"{message}（{type(exc).__name__}）")

        job = Job(execute)
        job.signals.done.connect(self.example_ready, Qt.ConnectionType.QueuedConnection)
        QThreadPool.globalInstance().start(job)

    def example_ready(self, payload):
        origin, a, result = payload
        if result.get("chart"):
            from .report_charts import chart_svg
            from PySide6.QtSvg import QSvgRenderer
            from PySide6.QtGui import QImage, QPainter
            renderer = QSvgRenderer(chart_svg(result["chart"]).encode())
            if renderer.isValid():
                image = QImage(renderer.defaultSize() * 4, QImage.Format.Format_RGB32)
                image.fill(Qt.GlobalColor.white)
                painter = QPainter(image)
                renderer.render(painter)
                painter.end()
                result["image"] = image
            else:
                result["error"] = "未能生成条形图，请检查 Visual Explainer 组件。"
        if result.get("diagram") or result.get("chart_png"):
            from .tool_output import render_image

            def rendered(image):
                if image is None or image.width() < 20 or image.height() < 20:
                    result["error"] = "未生成有效图片"
                else:
                    result["image"] = image
                    size = f"{image.width()} × {image.height()} px"
                    result["output"] = ("已渲染流程图 · " if a.id == "local.mer"
                                        else result["output"] + " · ") + size
                self.finish_test(origin, a, result)

            render_image(self, result, rendered)
        else:
            self.finish_test(origin, a, result)

    def finish_test(self, origin, a, result):
        self.tests_pending.discard(origin)
        if origin[:2] != (self.target, self.scope) or self.items.get(a.id) != a:
            return
        if self.options(a)["enabled"]:
            self.last_test = origin, result
        if self.current_key and self.current_key[1] == a.id:
            self.show_card(a)

    def test_result(self, sections, origin):
        if not self.last_test or self.last_test[0] != origin:
            return
        result = self.last_test[1]
        if "error" in result:
            detail_section(sections, "测试失败").addWidget(label(result["error"], wrap=True))
            return
        entry = self.items[origin[2]]
        if entry.operation:
            from .openapi_views import PayloadView
            from .typography import pixels
            box = detail_section(sections)
            header = QHBoxLayout()
            header.addWidget(skill_heading("测试通过"))
            header.addWidget(label(f"HTTP {result['status']}", "color:#66ddda;"))
            header.addStretch()
            box.addLayout(header)
            box.addWidget(label(result["sample"], "color:#a6b8ce;", wrap=True))
            response = PayloadView("响应正文")
            response.editor.setAccessibleName("GET 响应正文")
            mime = entry.operation["mime"]
            is_json = "json" in mime.lower()
            response.display(result["output"], is_json=is_json, status="JSON" if is_json else mime)
            response.setFixedHeight(max(pixels(260), min(420, self.height() * 2 // 5)))
            box.addWidget(response)
            return
        box = detail_section(sections, "测试通过 · 技能加载" if entry.skill else "测试通过")
        box.addWidget(label("样例输入\n" + result["sample"], "color:#a6b8ce;", wrap=True))
        output = label("执行结果\n" + result["output"], wrap=True)
        output.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.addWidget(output)
        if "image" in result:
            from .tool_output import ToolImage
            picture = ToolImage(max_height=210)
            box.addWidget(picture)
            picture.display(result["image"])
