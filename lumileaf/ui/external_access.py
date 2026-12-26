"""Native first-use approval and the LumiLeaf external-access control panel."""
import json
import sqlite3
import subprocess

from PySide6.QtCore import Qt, QTimer, QSignalBlocker
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QDialog, QGridLayout, QHBoxLayout,
                               QHeaderView, QInputDialog, QLabel, QMessageBox, QPlainTextEdit, QPushButton, QTableWidget,
                               QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from lumileaf.services.external_access import AccessStore, SCOPES, Denied
from lumileaf.services.mcp_registration import connection, probe, register_codex
from .dropdown import Dropdown
from .theme import ThemeSwitch, apply_theme


def text_label(text, style="SettingsFieldDetail"):
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setObjectName(style)
    return label


def request_summary(request, root):
    """Resolve titles only inside the trusted local dialog, never in the client's response."""
    from lumileaf.cli import CommandError, _database

    action, details = request["action"], request["details"]
    lines = []
    if "mode" in details:
        modes = {"quick": "快速阅读", "full": "全文精读", "deep": "分段精读"}
        lines.append("阅读模式　" + modes[details["mode"]])
    if "page" in details:
        lines.append(f"原文范围　第 {details['page']} 页起，共 {details['count']} 页")
    for key, label in (("query", "检索词"), ("question", "研究问题")):
        if details.get(key):
            lines.append(label + "　" + " ".join(details[key].split()))
    if action in ("runs", "result"):
        lines.append("研究编号　" + details["id"])
    elif "id" in details or "paper" in details:
        papers = details.get("paper") or [details["id"]]
        titles = {}
        if root:
            try:
                with _database(root) as db:
                    for key in papers:
                        row = db.execute("SELECT title FROM paper_index WHERE id=? AND removed=0", (key,)).fetchone()
                        if row and row[0]:
                            titles[key] = " ".join(row[0].split())
            except (OSError, sqlite3.Error, CommandError):
                pass
        for i, key in enumerate(papers, 1):
            label = "论文" if len(papers) == 1 else f"论文 {i}/{len(papers)}"
            lines.append(f"{label}　{titles.get(key, 'ID ' + key[:12] + '…')}")
    return "\n".join(lines)


def approval_dialog(request, root=None):
    dialog = QDialog()
    dialog.setWindowTitle("LumiLeaf · 访问授权")
    dialog.setMinimumWidth(490)
    body = QVBoxLayout(dialog)
    body.setContentsMargins(26, 24, 26, 22)
    body.setSpacing(16)
    body.addWidget(text_label("允许此应用访问 LumiLeaf？", "SettingsPageTitle"))
    body.addWidget(text_label(f"{request['client']}  /  {request['channel']}  ·  {request['action']}",
                              "SettingsFieldLabel"))
    for scope in request["scopes"]:
        body.addWidget(text_label("•  " + SCOPES[scope], "SettingsFieldLabel"))
    action = request["action"]
    if action in ("analyze", "research") and action not in request["scopes"]:
        body.addWidget(text_label(SCOPES[action]))
    description = request_summary(request, root)
    if len(description) > 180 or description.count("\n") > 3:
        preview = QPlainTextEdit(description)
        preview.setReadOnly(True)
        preview.setFixedHeight(144)
        body.addWidget(preview)
    elif description:
        body.addWidget(text_label(description))
    if request["paired"]:
        body.addWidget(text_label("“始终允许”适用于整个论文库的同类请求。可在「连接器 → 授权管理」随时撤销。"))
    else:
        body.addWidget(text_label("无法确认调用方身份。仅在刚刚主动发起这项请求时允许。本次授权不会保存。"))
    actions = QHBoxLayout()
    body.addLayout(actions)
    reject = QPushButton("拒绝")
    reject.setDefault(True)
    reject.clicked.connect(dialog.reject)
    actions.addWidget(reject)
    actions.addStretch()
    for caption, result in [("仅允许本次", 10), ("始终允许", 11)]:
        if result == 11 and not request["paired"]:
            continue
        button = QPushButton(caption)
        button.setAutoDefault(False)
        if result == 10:
            button.setObjectName("Primary")
        button.clicked.connect(lambda _, code=result: dialog.done(code))
        actions.addWidget(button)
    return dialog


def consent(request, root):
    app = QApplication.instance() or QApplication(["LumiLeaf"])
    app.setApplicationName("LumiLeaf")
    apply_theme()
    dialog = approval_dialog(request, root)
    QTimer.singleShot(50000, dialog.reject)
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()
    return dialog.exec()


class AccessDialog(QDialog):
    def __init__(self, root, parent):
        super().__init__(parent)
        self.setWindowTitle("LumiLeaf · 授权管理")
        self.resize(760, 615)
        self.store = AccessStore(root)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 18)
        layout.setSpacing(12)
        top = QHBoxLayout()
        top.addWidget(text_label("LumiLeaf MCP Server", "SettingsPageTitle"), 1)
        self.gate = ThemeSwitch("允许外部调用")
        self.gate.setChecked(bool(self.store.gate()[0]))
        self.gate.clicked.connect(lambda value: self.attempt(lambda: self.store.enable(value)))
        top.addWidget(self.gate)
        layout.addLayout(top)
        layout.addWidget(text_label("本机 stdio · 关闭后停用 MCP 和 Skill 命令行的数据访问。未配对的命令行每次需要确认。"))
        tabs = QTabWidget()
        layout.addWidget(tabs, 1)
        panel = QWidget()
        tabs.addTab(panel, "应用与权限")
        body = QVBoxLayout(panel)
        body.setContentsMargins(16, 16, 16, 12)
        body.setSpacing(12)
        row = QHBoxLayout()
        body.addLayout(row)
        self.picker = Dropdown()
        self.picker.setAccessibleName("已配对应用")
        self.picker.currentIndexChanged.connect(self.select)
        row.addWidget(self.picker, 1)
        self.button(row, "接入 Codex", self.codex)
        self.button(row, "添加应用", self.add)
        grid = QGridLayout()
        grid.setColumnStretch(0, 1)
        grid.setVerticalSpacing(8)
        body.addLayout(grid)
        self.options = {}
        for i, (key, title) in enumerate(SCOPES.items()):
            grid.addWidget(text_label(title, "SettingsFieldLabel"), i, 0)
            picker = Dropdown()
            picker.setAccessibleName(title)
            for name, value in (("每次询问", "ask"), ("始终允许", "allow"), ("禁止", "deny")):
                picker.addItem(name, value)
            picker.setMinimumWidth(142)
            grid.addWidget(picker, i, 1)
            self.options[key] = picker
        body.addWidget(text_label("AI 阅读和研究还需原文权限。复制的配置含本机凭据路径，只交给受信任的客户端。"))
        actions = QHBoxLayout()
        body.addLayout(actions)
        self.remove = self.button(actions, "撤销授权", self.revoke)
        self.copy = self.button(actions, "复制 MCP 配置", self.copy_config)
        actions.addStretch()
        self.save = self.button(actions, "保存权限", self.persist)
        self.save.setObjectName("Primary")
        self.history = QTableWidget(0, 6)
        self.history.setHorizontalHeaderLabels(["本地时间", "应用", "入口", "操作", "结果", "Token"])
        self.history.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.history.verticalHeader().hide()
        self.history.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.history.horizontalHeader().setStretchLastSection(True)
        tabs.addTab(self.history, "调用记录")
        tabs.currentChanged.connect(lambda _: self.attempt(self.refresh_history))
        self.notice = text_label("")
        layout.addWidget(self.notice)
        bottom = QHBoxLayout()
        layout.addLayout(bottom)
        self.button(bottom, "测试连接", self.test)
        self.button(bottom, "刷新", self.refresh)
        bottom.addStretch()
        self.button(bottom, "关闭", self.accept)
        self.refresh()

    def button(self, row, name, callback):
        button = QPushButton(name)
        button.setAutoDefault(False)
        button.clicked.connect(lambda: self.attempt(callback))
        row.addWidget(button)
        return button

    def attempt(self, callback):
        try:
            callback()
        except (OSError, ValueError, Denied, sqlite3.Error, subprocess.SubprocessError, KeyError) as exc:
            self.notice.setText(str(exc) if isinstance(exc, (ValueError, Denied)) else "操作失败，请检查本地权限与客户端配置。")

    def refresh_history(self):
        rows = self.store.history()
        self.history.setRowCount(len(rows))
        for i, row in enumerate(rows):
            for j, value in enumerate(row.values()):
                self.history.setItem(i, j, QTableWidgetItem(str(value) if value is not None else "—"))

    def refresh(self, selected=None):
        self.clients = [c for c in self.store.clients() if not c["revoked"]]
        self.gate.setChecked(bool(self.store.gate()[0]))
        with QSignalBlocker(self.picker):
            self.picker.clear()
            for c in self.clients:
                self.picker.addItem(c["name"] + " · " + c["id"][:8], c["id"])
            if not self.clients:
                self.picker.addItem("尚未配对应用")
            self.picker.setCurrentIndex(max(0, self.picker.findData(selected)))
        self.select()
        self.refresh_history()
        self.notice.setText("保留最近 500 条调用记录。Token 仅统计模型返回的用量，未提供时显示 —。")

    def select(self):
        client = self.clients[self.picker.currentIndex()] if self.clients else None
        for button in (self.remove, self.save, self.copy):
            button.setEnabled(bool(client))
        for key, control in self.options.items():
            control.setEnabled(bool(client))
            control.setCurrentIndex(control.findData(client["rules"].get(key, "ask")) if client else 0)

    def persist(self):
        client = self.clients[self.picker.currentIndex()]
        rules = {key: widget.currentData() for key, widget in self.options.items() if widget.currentData() != "ask"}
        self.store.update(client["id"], client["revision"], rules)
        self.refresh(client["id"])
        self.notice.setText("权限已保存。")

    def add(self):
        name, ok = QInputDialog.getText(self, "配对本地应用", "应用名称")
        if ok:
            self.refresh(self.store.pair(name))
            self.copy_config()

    def codex(self):
        self.refresh(register_codex(self.store))
        self.notice.setText("已注册到 Codex。新对话中首次使用每项权限时会请求确认。")

    def revoke(self):
        if QMessageBox.question(self, "撤销授权", "立即停用该凭据？重新连接需要再次配对。",
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                                QMessageBox.StandardButton.Cancel) == QMessageBox.StandardButton.Yes:
            self.store.revoke(self.picker.currentData())
            self.refresh()
            self.notice.setText("已撤销。旧配置中的凭据已失效。")

    def copy_config(self):
        config = connection(self.store, self.picker.currentData())
        QApplication.clipboard().setText(json.dumps({"mcpServers": {"lumileaf": config}}, ensure_ascii=False, indent=2))
        self.notice.setText("已复制本地 MCP 配置，粘贴到目标应用的 MCP 设置中即可。")

    def test(self):
        self.notice.setText(f"握手成功 · 发现 {probe()} 个工具。测试未读取论文，也未调用模型。")


def manage(root, parent):
    try:
        AccessDialog(root, parent).exec()
    except (OSError, sqlite3.Error):
        QMessageBox.warning(parent, "无法打开授权管理", "请检查 LumiLeaf 的本机数据目录权限。")


def server_card(page, sections, enabled):
    from .capability_widgets import action, label, skill_heading
    from lumileaf.mcp_server import TOOLS

    sections.addWidget(skill_heading("本机服务 · stdio"))
    sections.addWidget(label("外部客户端通过独立凭据请求访问。全局开关也控制 Skill 命令行。"
                             "不会修改或删除论文。AI 阅读与研究需要单独授权。", wrap=True))
    for key, (_, description) in TOOLS.items():
        sections.addWidget(label(f"lumileaf_{key}  ·  {description}", wrap=True))
    status = label("", wrap=True)
    sections.addWidget(status)

    def configure():
        manage(page.data_root, page)
        page.reload(page.current_key)

    def test():
        try:
            status.setText(f"握手成功 · 发现 {probe()} 个工具")
        except (OSError, KeyError, ValueError, subprocess.SubprocessError):
            status.setText("连接失败，请检查本机 LumiLeaf 安装。")

    actions = QHBoxLayout()
    actions.addStretch()
    if enabled:
        actions.addWidget(action("测试连接", test))
    actions.addWidget(action("授权管理", configure, primary=True))
    sections.addLayout(actions)
