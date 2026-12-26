"""Local skill sources in System Settings."""
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout

from lumileaf.research_agent import capabilities, codex_skills
from lumileaf.ui.work_rail import menu_symbol_icon
from lumileaf.services import codex_bridge


def build_connectors(window, layout):
    from lumileaf.ui.settings import settings_section

    def caption(text, style="SettingsFieldDetail"):
        widget = QLabel(text)
        widget.setTextFormat(Qt.TextFormat.PlainText)
        widget.setWordWrap(True)
        widget.setObjectName(style)
        return widget

    root = window.library.root
    status = caption("", "SettingsAutosave")
    grid = settings_section(layout, "Codex 技能", status)
    area = QHBoxLayout()
    area.setSpacing(10)
    path = QLineEdit()
    path.setObjectName("CodexSkillsPath")
    path.setAccessibleName("Codex 技能目录")
    path.setReadOnly(True)
    area.addWidget(path, 1)
    browse = QPushButton("选择目录")
    area.addWidget(browse)
    grid.addLayout(area, 0, 0, 1, 2)
    note = caption("")
    grid.addWidget(note, 1, 0, 1, 2)
    actions = QHBoxLayout()
    actions.setSpacing(10)
    connect = QPushButton("连接")
    connect.setObjectName("Primary")
    disconnect = QPushButton("断开连接")
    refresh = QPushButton("刷新")
    manage = QPushButton("管理技能")
    manage.setObjectName("Primary")
    for button in (connect, manage, refresh):
        actions.addWidget(button)
    actions.addStretch()
    actions.addWidget(disconnect)
    grid.addLayout(actions, 2, 0, 1, 2)
    line = QFrame()
    line.setObjectName("SettingsDivider")
    line.setFixedHeight(1)
    layout.addWidget(line)

    for title, symbol, text in (
        ("论文阅读", "book", "在学习工作台选择阅读技能，用于当前论文的快速阅读、全文精读、分段精读和追问。"),
        ("论文研究", "research", "研究空间会按问题匹配已启用的技能。也可以在提问中输入 $技能名 指定使用。"),
    ):
        row = QHBoxLayout()
        row.setSpacing(12)
        icon = QLabel()
        icon.setPixmap(menu_symbol_icon(symbol, color="#66ddda").pixmap(22, 22))
        row.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
        info = QVBoxLayout()
        info.setSpacing(5)
        info.addWidget(caption(title, "SettingsFieldLabel"))
        info.addWidget(caption(text))
        row.addLayout(info, 1)
        layout.addLayout(row)
    layout.addWidget(caption("仅连接可信目录。技能说明、指令和相关参考文本可能随请求发送到当前模型。"
                             "读取技能时不执行脚本，也不会修改源文件。"))
    separator = QFrame()
    separator.setObjectName("SettingsDivider")
    separator.setFixedHeight(1)
    layout.addWidget(separator)
    bridge_status = caption("", "SettingsAutosave")
    bridge = settings_section(layout, "在 Codex 中使用 LumiLeaf", bridge_status)
    bridge_note = caption("")
    bridge.addWidget(bridge_note, 0, 0)
    bridge_action = QPushButton()
    bridge_action.setObjectName("CodexBridgeAction")
    bridge.addWidget(bridge_action, 0, 1, Qt.AlignmentFlag.AlignRight)
    access = QPushButton("授权管理")
    access.setObjectName("Primary")
    bridge.addWidget(caption("LumiLeaf MCP Server  ·  配对本地应用，管理访问权限和调用记录。"), 1, 0)
    bridge.addWidget(access, 1, 1, Qt.AlignmentFlag.AlignRight)

    def open_access():
        from .external_access import manage
        manage(root, window)
        if window.skill_library is not None:
            window.skill_library.reload(window.skill_library.current_key)

    access.clicked.connect(open_access)
    layout.addStretch()

    def update_bridge():
        state = codex_bridge.status()
        bridge_action.setProperty("installed", state == "installed")
        installed = state == "installed"
        bridge_status.setText({"absent": "未安装", "installed": "已安装", "outdated": "可更新",
                               "conflict": "已有同名技能"}[state])
        bridge_action.setText("移除技能" if installed else "更新技能" if state == "outdated" else "安装到 Codex")
        bridge_action.setEnabled(state != "conflict")
        bridge_action.setToolTip(str(codex_bridge.skill_path()))
        if state == "conflict":
            bridge_note.setText("已保留现有文件。请检查 " + str(codex_bridge.skill_path()))
        elif installed:
            bridge_note.setText("在 Codex 新对话中输入「$lumileaf 列出我的论文」。移除技能会保留论文和研究记录。")
        else:
            bridge_note.setText("安装 $lumileaf 后，Codex 可检索本机论文、读取报告，也可按要求调用当前模型进行阅读和研究。")

    def toggle_bridge():
        try:
            if bridge_action.property("installed"):
                codex_bridge.uninstall()
            else:
                codex_bridge.install()
        except (ValueError, OSError) as exc:
            bridge_note.setText(str(exc))
            return
        update_bridge()

    bridge_action.clicked.connect(toggle_bridge)

    def set_path(directory):
        path.setText(str(directory))
        path.setToolTip(path.text())
        path.setCursorPosition(len(path.text()))

    def choose():
        directory = QFileDialog.getExistingDirectory(window, "选择 Codex 技能目录", path.text())
        if directory:
            set_path(directory)
            note.setText("将读取此目录及 .system 下各技能文件夹中的 SKILL.md。")

    def update_page():
        update_bridge()
        try:
            data = capabilities.load_profiles(root)
        except (OSError, ValueError) as exc:
            status.setText("配置不可用")
            note.setText(str(exc))
            for button in (connect, disconnect, manage, browse):
                button.hide()
            refresh.show()
            return
        directory = data.get("codex_skills")
        connected = bool(directory)
        set_path(directory or codex_skills.default_folder())
        browse.setVisible(not connected)
        connect.setVisible(not connected)
        disconnect.setVisible(connected)
        refresh.setVisible(connected)
        manage.setVisible(connected)
        if not connected:
            status.setText("未连接")
            note.setText("读取所选目录及 .system 下的 SKILL.md。连接后，请在能力库启用需要的技能。")
            return
        try:
            docs, skipped = codex_skills.scan(directory)
        except (OSError, ValueError, TypeError) as exc:
            status.setText("目录不可用")
            note.setText(f"{exc} 恢复目录后刷新，或断开后重新选择。")
            manage.setEnabled(False)
            return
        manage.setEnabled(bool(docs))
        status.setText("已连接")
        active = data["layers"].get("global", {})
        enabled = sum(active.get(codex_skills.identifier(folder), {}).get("enabled", False)
                      for folder, _ in docs.values())
        summary = (f"发现 {len(docs)} 个技能，已启用 {enabled} 个。可在能力库调整。" if docs else
                   "未发现可用技能，请检查目录。")
        if skipped:
            summary += f" 已跳过 {len(skipped)} 项，" + "、".join(skipped[:3])
        note.setText(summary)

    def change(enabled):
        try:
            capabilities.set_codex_folder(root, Path(path.text()) if enabled else None)
        except (OSError, ValueError) as exc:
            note.setText(str(exc))
            return
        reload_skills()

    def reload_skills():
        update_page()
        window.refresh_reading_skills()
        if window.skill_library is not None:
            window.skill_library.reload(window.skill_library.current_key)

    browse.clicked.connect(choose)
    connect.clicked.connect(lambda: change(True))
    disconnect.clicked.connect(lambda: change(False))
    refresh.clicked.connect(reload_skills)
    manage.clicked.connect(window.manage_codex_skills)
    return update_page
