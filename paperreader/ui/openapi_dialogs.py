"""Select OpenAPI operations, confirm request inputs and manage per-tool credentials."""
from html import escape
from pathlib import Path

from PySide6.QtCore import Qt, QThreadPool
from PySide6.QtWidgets import (QCheckBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit,
                               QScrollArea, QVBoxLayout, QWidget)

from paperreader.research_agent import openapi_client as client, openapi_tools as api
from .capability_widgets import action, label, skill_heading
from .window_parts.jobs import Job


def _scroll(layout):
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    area.setFrameShape(QScrollArea.Shape.NoFrame)
    layout.addWidget(area, 1)
    return area


def _buttons(dialog, box, caption):
    row = QHBoxLayout()
    row.addStretch()
    row.addWidget(action("取消", dialog.reject))
    submit = action(caption, dialog.accept, primary=True)
    submit.setAutoDefault(False)
    row.addWidget(submit)
    box.addLayout(row)
    return submit


class ImportTools(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("导入工具")
        self.resize(660, 556)
        self.rows = []
        self.selected = []
        box = QVBoxLayout(self)
        box.setContentsMargins(22, 20, 22, 18)
        box.setSpacing(12)
        box.addWidget(skill_heading("OpenAPI 3.x  ·  只读 GET"))
        source = QHBoxLayout()
        self.file = action("选择文件", self.choose_file)
        source.addWidget(self.file)
        self.url = QLineEdit()
        self.url.setPlaceholderText("或粘贴公开 HTTPS 文档地址")
        self.url.setAccessibleName("OpenAPI 在线文档地址")
        self.url.textEdited.connect(self.reset)
        source.addWidget(self.url, 1)
        self.load = action("读取地址", self.fetch)
        self.url.returnPressed.connect(self.fetch)
        self.file.setAutoDefault(False)
        self.load.setAutoDefault(False)
        source.addWidget(self.load)
        box.addLayout(source)
        self.status = label("支持 JSON、YAML，最大 2 MiB。在线读取仅访问指定文档。", "color:#a6b8ce;", wrap=True)
        box.addWidget(self.status)
        self.all = QCheckBox("全选可用接口")
        self.all.setObjectName("McpGrant")
        self.all.clicked.connect(self.select_all)
        box.addWidget(self.all)
        self.area = _scroll(box)
        box.addWidget(label("导入后默认停用，启用后默认每轮确认。请核对服务地址和用途。",
                            "color:#a6b8ce;", wrap=True))
        self.submit = _buttons(self, box, "导入所选")
        self.reset()

    def reset(self):
        self.rows.clear()
        self.selected = []
        self.submit.setText("导入所选")
        self.all.setChecked(False)
        self.all.setEnabled(False)
        self.submit.setEnabled(False)
        self.area.setWidget(QWidget())
        self.status.setText("支持 JSON、YAML，最大 2 MiB。仅导入 GET，密钥需单独配置。")

    def choose_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择 OpenAPI 文档", "", "OpenAPI (*.json *.yaml *.yml)")
        if not path:
            return
        self.url.clear()
        self.reset()
        def read():
            if not Path(path).is_file():
                raise api.ToolError("请选择普通文件")
            with Path(path).open("rb") as f:
                return api.parse_document(f.read(api.MAX_BYTES + 1))
        self.start(read)

    def fetch(self):
        if not self.load.isEnabled():
            return
        self.reset()
        url = self.url.text().strip()
        try:
            api.check_url(url, document=True)
        except api.ToolError as exc:
            self.status.setText(str(exc))
            return
        self.start(lambda: client.online_document(url))

    def start(self, read):
        for control in (self.url, self.file, self.load):
            control.setEnabled(False)
        self.status.setText("正在读取文档…")
        def run():
            try:
                return read()
            except api.ToolError as exc:
                return str(exc)
            except Exception:
                return "读取失败，请检查文件格式或服务地址。"
        job = Job(run)
        job.signals.done.connect(self.populate, Qt.ConnectionType.QueuedConnection)
        QThreadPool.globalInstance().start(job)

    def populate(self, result):
        for control in (self.url, self.file, self.load):
            control.setEnabled(True)
        self.reset()
        if isinstance(result, str):
            self.status.setText(result)
            return
        operations, skipped = result
        panel = QWidget()
        items = QVBoxLayout(panel)
        items.setSpacing(9)
        items.setContentsMargins(4, 6, 12, 6)
        for name, description, spec in operations:
            check = QCheckBox(name.replace("&", "&&"))
            check.setObjectName("McpGrant")
            check.setToolTip(escape(description))
            items.addWidget(check)
            fields = ", ".join(p["name"] + ("*" if p["required"] else "") for p in spec["params"])
            address = spec["server"] + spec["path"]
            detail = label(f"GET  {address}\n{fields or api.NO_PARAMS}   ·   {spec['mime']}   ·   "
                           + api.auth_label(spec["auth"]), "color:#b5cde1;margin-left:22px;", wrap=True)
            detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            items.addWidget(detail)
            check.setChecked(len(operations) == 1)
            check.toggled.connect(self.update_selection)
            self.rows.append((check, (name, description, spec)))
        if skipped:
            items.addWidget(label("已跳过\n" + "\n".join(skipped[:20]), "color:#e0b95f;", wrap=True))
        items.addStretch()
        self.area.setWidget(panel)
        self.all.setEnabled(True)
        self.status.setText(f"可导入 {len(operations)} 个 GET 接口，跳过 {len(skipped)} 个路径。* 表示必填。")
        self.update_selection()

    def select_all(self, enabled):
        for check, _ in self.rows:
            check.blockSignals(True)
            check.setChecked(enabled)
            check.blockSignals(False)
        self.update_selection()

    def update_selection(self):
        self.selected = [op for check, op in self.rows if check.isChecked()]
        self.all.setChecked(len(self.selected) == len(self.rows))
        self.submit.setEnabled(bool(self.selected))
        self.submit.setText(f"导入所选（{len(self.selected)}）")

    def accept(self):
        if self.selected and self.submit.isEnabled():
            super().accept()


class GetParameters(QDialog):
    def __init__(self, parent, entry):
        super().__init__(parent)
        self.setWindowTitle("测试调用")
        self.entry = entry
        self.resize(540, 400)
        self.fields = {}
        box = QVBoxLayout(self)
        box.setContentsMargins(22, 20, 22, 18)
        box.setSpacing(12)
        box.addWidget(skill_heading(entry.name))
        box.addWidget(label("GET  " + entry.address, "color:#66ddda;", wrap=True))
        box.addWidget(label(api.auth_label(entry.operation["auth"]) +
                            "。仅发送所填参数和配置的认证信息，可能消耗服务额度。", wrap=True))
        area = _scroll(box)
        panel = QWidget()
        form = QFormLayout(panel)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        for p in entry.operation["params"]:
            field = QLineEdit()
            field.setMaxLength(1024)
            field.setAccessibleName(p["name"])
            hint = p["description"] or p["type"]
            if "enum" in p:
                hint = " / ".join(map(str, p["enum"]))
            field.setPlaceholderText(hint[:160])
            field.setToolTip(p["location"] + " · " + p["type"] + " · " + escape(hint[:300]))
            form.addRow(label(p["name"] + (" *" if p["required"] else ""), wrap=True), field)
            self.fields[p["name"]] = field
        if not self.fields:
            form.addRow(label("此接口无需参数。"))
        area.setWidget(panel)
        self.error = label("", "color:#fb967f;", wrap=True)
        box.addWidget(self.error)
        _buttons(self, box, "发送 GET 请求")

    def accept(self):
        self.values = {k: field.text().strip() for k, field in self.fields.items() if field.text().strip()}
        try:
            api.request_parts(self.entry.operation, self.values)
        except api.ToolError as exc:
            self.error.setText(str(exc))
            return
        super().accept()


def tool_info(body, entry, global_scope):
    spec = entry.operation
    body.addWidget(label("GET  " + entry.address, "color:#66ddda;", wrap=True))
    body.addWidget(label("响应格式  " + spec["mime"] + "     ·     " + api.auth_label(spec["auth"]), wrap=True))
    for p in spec["params"]:
        caption = f"{p['name']}   ·   {p['location']}   ·   {p['type']}   ·   " + ("必填" if p["required"] else "选填")
        body.addWidget(label(caption + ("    " + p["description"] if p["description"] else ""), wrap=True))
    if not spec["params"]:
        body.addWidget(label("此接口无需参数。"))
    if not spec["auth"]:
        return
    if not global_scope:
        body.addWidget(label("请在全局设置中管理此接口的密钥。"))
        return
    row = QHBoxLayout()
    field = QLineEdit()
    field.setEchoMode(QLineEdit.EchoMode.Password)
    field.setPlaceholderText("密钥仅保存在系统钥匙串")
    field.setAccessibleName("接口密钥")
    status = label("", "color:#a6b8ce;", wrap=True)
    def save(clear=False):
        value = field.text().strip()
        if not clear and not value:
            status.setText("请填写密钥")
            return
        try:
            client.credential(entry, "" if clear else value)
            field.clear()
            status.setText("已清除密钥" if clear else "已保存到系统钥匙串")
        except api.ToolError as exc:
            status.setText(str(exc))
    row.addWidget(field, 1)
    row.addWidget(action("保存密钥", lambda: save()))
    row.addWidget(action("清除", lambda: save(True)))
    body.addLayout(row)
    body.addWidget(status)
