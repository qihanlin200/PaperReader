"""System settings UI and model profile editing for the reader window."""

import copy
import json
import os
import tempfile
from pathlib import Path

from PySide6.QtCore import Qt, QPointF, QRectF, QSignalBlocker, QSize
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractButton, QButtonGroup, QDialogButtonBox, QFileDialog, QFormLayout, QFrame,
    QGridLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget,
    QMessageBox, QPushButton, QScrollArea, QSizePolicy, QSpinBox, QStackedWidget,
    QVBoxLayout, QWidget,
)

from lumileaf.services.identity import KEYRING_SERVICE
from lumileaf.services.lazy import keyring
from lumileaf.services.network import complete
from lumileaf.logger import configure_logging, export_logs, limits
from lumileaf.services.profiles import (
    active_profile, export_profiles, import_profiles, new_profile,
)
from lumileaf.services.themes import THEMES
from lumileaf.ui.dropdown import Dropdown
from lumileaf.ui.markdown import MarkdownBrowser
from lumileaf.ui.theme import theme_color
from lumileaf.ui.work_rail import menu_symbol_icon
from lumileaf.ui.typography import FONT_OPTIONS, SIZE_OPTIONS


class ThemeChoice(QAbstractButton):
    """A selectable preview using the installed theme's own artwork."""

    def __init__(self, pack):
        super().__init__()
        self.setObjectName("ThemeChoice")
        self.setProperty("theme", pack.identifier)
        self.setText(pack.name.removesuffix("主题"))
        self.setAccessibleName(pack.name)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        image = pack.preview or pack.workspace_background or pack.banner or pack.avatar
        self.art = QPixmap(str(image)) if image else QPixmap()
        self.crop_anchor = 0.76 if image in (pack.preview, pack.banner) else 0.5
        self.background = QColor(pack.banner_background)

    def sizeHint(self):
        return QSize(150, 116 + self.fontMetrics().height())

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        frame = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(frame, 11, 11)
        painter.setClipPath(path)
        painter.fillPath(path, QColor(theme_color("#162130")))
        cover = QRectF(frame.left(), frame.top(), frame.width(), 92)
        painter.fillRect(cover, self.background)
        if not self.art.isNull():
            source = QRectF(self.art.rect())
            scale = max(cover.width() / source.width(), cover.height() / source.height())
            crop = QRectF(0, 0, cover.width() / scale, cover.height() / scale)
            crop.moveCenter(source.center())
            crop.moveLeft((source.width() - crop.width()) * self.crop_anchor)
            painter.drawPixmap(cover, self.art, crop)
        painter.setClipping(False)
        accent = QColor(theme_color("#66ddda"))
        muted = QColor(theme_color("#8294ab"))
        border = muted if self.underMouse() or self.hasFocus() else QColor(theme_color("#344b62"))
        painter.setPen(QPen(accent if self.isChecked() else border, 2 if self.isChecked() else 1))
        painter.drawPath(path)
        caption = frame.adjusted(13, cover.height(), -36, 0)
        painter.setPen(accent if self.isChecked() else QColor(theme_color("#e4ebf5")))
        text = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, int(caption.width()))
        painter.drawText(caption, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)
        painter.translate(frame.right() - 20, caption.center().y())
        painter.setPen(muted if not self.isChecked() else accent)
        if self.isChecked():
            painter.setBrush(accent)
        painter.drawEllipse(QPointF(), 7, 7)
        if self.isChecked():
            painter.setPen(QPen(QColor(theme_color("#092426")), 1.7))
            painter.drawLine(-4, 0, -1, 3)
            painter.drawLine(-1, 3, 4, -3)
        painter.end()


def open_settings(window):
    stack = window.workspace_stack
    current = stack.currentWidget()
    if current is window.settings_page:
        return current
    if current is window.skill_library and not current.confirm_leave():
        return None
    if window.settings_page is None:
        window.settings_page = build_settings(window)
        stack.addWidget(window.settings_page)
    page = window.settings_page
    if page.findChild(QListWidget, "SettingsNavigation").currentRow() == 3:
        page.refresh_connectors()
    page.previous_workspace = current
    destination = ("能力库" if current is window.skill_library else
                   "研究空间" if current is window.research_workspace else "阅读")
    page.back.setText("←   返回" + destination)
    stack.setCurrentWidget(page)
    return page


def settings_page(title_text, description="", *, autosave=False):
    scroll = QScrollArea()
    scroll.setObjectName("SettingsScroll")
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setWidgetResizable(True)
    content = QWidget()
    content.setObjectName("SettingsScrollContent")
    row = QHBoxLayout(content)
    row.setContentsMargins(34, 26, 34, 24)
    cards = QWidget()
    cards.setMaximumWidth(920)
    layout = QVBoxLayout(cards)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(20)
    header = QHBoxLayout()
    title = QLabel(title_text)
    title.setObjectName("SettingsPageTitle")
    header.addWidget(title, 1)
    if autosave:
        hint = QLabel("✓  更改自动保存")
        hint.setObjectName("SettingsAutosave")
        header.addWidget(hint)
    layout.addLayout(header)
    if description:
        intro = QLabel(description)
        intro.setObjectName("SettingsPageSubtitle")
        intro.setWordWrap(True)
        layout.addWidget(intro)
    row.addWidget(cards)
    scroll.setWidget(content)
    return scroll, layout


def settings_section(layout, title_text, action=None):
    header = QHBoxLayout()
    heading = QLabel(title_text)
    heading.setObjectName("SettingsCardTitle")
    header.addWidget(heading, 1)
    if action:
        header.addWidget(action)
    layout.addLayout(header)
    grid = QGridLayout()
    grid.setHorizontalSpacing(18)
    grid.setVerticalSpacing(15)
    grid.setColumnStretch(0, 1)
    layout.addLayout(grid)
    return grid


def build_settings(window):
    panel = QWidget()
    panel.setObjectName("SettingsWorkspace")
    panel.setAccessibleName("系统设置")
    layout = QHBoxLayout(panel)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)
    sidebar = QWidget()
    sidebar.setObjectName("SettingsSidebar")
    sidebar.setFixedWidth(206)
    column = QVBoxLayout(sidebar)
    column.setContentsMargins(13, 26, 13, 18)
    column.setSpacing(18)
    heading = QLabel("系统设置")
    heading.setObjectName("SettingsPageTitle")
    heading.setIndent(12)
    column.addWidget(heading)
    navigation = QListWidget()
    navigation.setObjectName("SettingsNavigation")
    navigation.setIconSize(QSize(19, 19))
    navigation.addItems(["常规设置", "模型设置", "搜索 API", "连接器"])
    column.addWidget(navigation, 1)
    panel.back = QPushButton()
    panel.back.setObjectName("SettingsBack")
    panel.back.clicked.connect(lambda: window.workspace_stack.setCurrentWidget(panel.previous_workspace))
    column.addWidget(panel.back)
    layout.addWidget(sidebar)
    pages = QStackedWidget()
    layout.addWidget(pages, 1)

    def refresh_icons():
        for index, icon in enumerate(("code-monitor", "flow", "search", "link")):
            color = "#66ddda" if navigation.currentRow() == index else "#a6b8ce"
            navigation.item(index).setIcon(menu_symbol_icon(icon, color=color))
        export_button.setIcon(menu_symbol_icon("download", color="#e4ebf5"))

    def settings_row(grid, row, label_text, detail_text, control, width=226):
        labels = QWidget()
        labels_layout = QVBoxLayout(labels)
        labels_layout.setContentsMargins(0, 0, 0, 0)
        labels_layout.setSpacing(3)
        label = QLabel(label_text)
        label.setObjectName("SettingsFieldLabel")
        labels_layout.addWidget(label)
        detail = QLabel(detail_text)
        detail.setObjectName("SettingsFieldDetail")
        detail.setWordWrap(True)
        labels_layout.addWidget(detail)
        control.setMinimumWidth(width)
        control.setMaximumWidth(width + 100)
        grid.addWidget(labels, row, 0)
        grid.addWidget(control, row, 1, Qt.AlignmentFlag.AlignRight)

    general, card_layout = settings_page("常规设置", autosave=True)
    appearance = settings_section(card_layout, "界面主题")
    themes = QButtonGroup(panel)
    previews = QGridLayout()
    previews.setSpacing(14)
    priority = {"dark": 0, "naruto": 1, "cat": 2}
    for i, pack in enumerate(sorted(THEMES.values(), key=lambda p: priority.get(p.identifier, 3))):
        button = ThemeChoice(pack)
        button.setChecked(pack.identifier == window.profile_config["theme"])
        themes.addButton(button)
        previews.addWidget(button, i // 3, i % 3)
        previews.setColumnStretch(i % 3, 1)
    appearance.addLayout(previews, 0, 0, 1, 2)
    font_picker = Dropdown()
    font_picker.setObjectName("FontPicker")
    for key, label, _ in FONT_OPTIONS:
        font_picker.addItem(label, key)
    font_picker.setCurrentIndex(font_picker.findData(window.profile_config["font_family"]))
    settings_row(appearance, 1, "界面字体", "应用于界面和 AI 回答", font_picker)
    size_picker = QFrame()
    size_picker.setObjectName("FontSizePicker")
    size_row = QHBoxLayout(size_picker)
    size_row.setContentsMargins(4, 4, 4, 4)
    size_row.setSpacing(2)
    sizes = QButtonGroup(panel)
    for key, label, _ in SIZE_OPTIONS:
        button = QPushButton(label.split(" · ")[0])
        button.setObjectName("FontSizeChoice")
        button.setProperty("sizeKey", key)
        button.setToolTip(label)
        button.setCheckable(True)
        button.setChecked(key == window.profile_config["font_size"])
        sizes.addButton(button)
        size_row.addWidget(button, 1)
    settings_row(appearance, 3, "文字大小", "保留 PDF 原文排版", size_picker)

    def divider(grid, row):
        line = QFrame()
        line.setObjectName("SettingsDivider")
        line.setFixedHeight(1)
        grid.addWidget(line, row, 0, 1, 2)

    divider(appearance, 2)
    divider(appearance, 4)
    stored_logs = window.library.config()
    try:
        initial_size, initial_days = limits(stored_logs.get("log_size_mb", 10),
                                            stored_logs.get("log_retention_days", 14))
    except ValueError:
        initial_size, initial_days = 10, 14
    export_button = QPushButton("导出全部日志")
    export_button.setAutoDefault(False)
    log_form = settings_section(card_layout, "本地日志", export_button)
    log_size = QSpinBox()
    log_size.setObjectName("LogSizeMb")
    log_size.setRange(1, 100)
    log_size.setSuffix(" MB")
    log_size.setValue(initial_size)
    log_days = QSpinBox()
    log_days.setObjectName("LogRetentionDays")
    log_days.setRange(1, 90)
    log_days.setSuffix(" 天")
    log_days.setValue(initial_days)
    settings_row(log_form, 0, "存储上限", "超出后清理较早的记录", log_size)
    divider(log_form, 1)
    settings_row(log_form, 2, "保留时间", "到期后自动清理", log_days)

    saved_limits = applied_limits = (initial_size, initial_days)

    def apply_log_settings():
        nonlocal applied_limits
        if saved_limits == applied_limits:
            return
        try:
            size_mb, days = saved_limits
            configure_logging(window.library.root, size_mb=size_mb, retention_days=days)
            applied_limits = saved_limits
        except (OSError, ValueError) as exc:
            window.error("日志设置已保存，但应用失败：" + str(exc))

    def save_log_settings(control):
        nonlocal saved_limits
        values = log_size.value(), log_days.value()
        if values == saved_limits:
            return
        try:
            size_mb, days = limits(*values)
            changes = dict(log_size_mb=size_mb, log_retention_days=days)
            window.library.save_config(dict(window.library.config(), **changes))
        except (OSError, ValueError) as exc:
            with QSignalBlocker(log_size), QSignalBlocker(log_days):
                log_size.setValue(saved_limits[0])
                log_days.setValue(saved_limits[1])
            window.error("日志设置保存失败：" + str(exc))
            return
        saved_limits = values
        window.profile_config.update(changes)
        window.statusBar().showMessage("日志设置已保存", 3000)
        # Reconfiguring prunes files. Never prune on the first digit of a typed limit.
        if not control.findChild(QLineEdit).isModified():
            apply_log_settings()

    def export_all_logs():
        apply_log_settings()
        path, _ = QFileDialog.getSaveFileName(panel, "导出全部日志", "LumiLeaf-日志.zip", "ZIP 文件 (*.zip)")
        if not path:
            return
        try:
            count = export_logs(path)
            window.statusBar().showMessage(f"已导出 {count} 个日志文件", 5000)
        except (OSError, ValueError, RuntimeError) as exc:
            window.error("日志导出失败：" + str(exc))

    for control in (log_size, log_days):
        control.valueChanged.connect(lambda value, field=control: save_log_settings(field))
        control.editingFinished.connect(apply_log_settings)
    window.workspace_stack.currentChanged.connect(apply_log_settings)
    export_button.clicked.connect(export_all_logs)
    card_layout.addStretch()
    pages.addWidget(general)

    models, model_cards = settings_page(
        "模型设置", "点击「保存配置」后生效。API Key 保存在系统密钥库中。")
    model_grid = settings_section(model_cards, "模型配置")
    model_cards.addStretch()
    pages.addWidget(models)

    from lumileaf.research_agent.search import (
        BRIGHTDATA_ZONE_ACCOUNT, SEARCH_ACCOUNTS, SEARCH_ENGINES, brightdata_zone, search_key,
    )

    search, search_cards = settings_page(
        "搜索 API", "为研究空间配置网页搜索。API Key 和 SERP Zone 需分别保存，搜索引擎更改后自动保存。")
    search_form = settings_section(search_cards, "Bright Data")
    search_fields = [(provider + " API Key", account, provider, True)
                     for provider, account in SEARCH_ACCOUNTS.items()]
    search_fields.insert(1, ("Bright Data SERP Zone", BRIGHTDATA_ZONE_ACCOUNT,
                             None, False))
    pending_search_fields = []
    for index, (label, account, provider, secret_field) in enumerate(search_fields):
        field = QLineEdit()
        pending_search_fields.append((field, provider))
        field.setObjectName("SearchKey" if secret_field else "SearchZone")
        if secret_field:
            field.setEchoMode(QLineEdit.EchoMode.Password)
        save_key = QPushButton("保存")
        save_key.setObjectName("SettingsInlineSave")
        control = QWidget()
        row = QHBoxLayout()
        control.setLayout(row)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        row.addWidget(field, 1)
        row.addWidget(save_key)
        settings_row(search_form, index, label,
                     "用于网页搜索" if secret_field else "在 Bright Data 控制台中查看区域名称", control, width=320)

        def save_search_key(checked=False, field=field, account=account):
            try:
                secret = field.text().strip()
                if secret:
                    keyring.set_password(KEYRING_SERVICE, account, secret)
                else:
                    try:
                        keyring.delete_password(KEYRING_SERVICE, account)
                    except keyring.errors.PasswordDeleteError:
                        pass
                window.statusBar().showMessage("搜索 API 设置已保存", 3000)
            except keyring.errors.KeyringError:
                window.error("无法保存搜索 API Key，请检查系统密钥环。")

        save_key.clicked.connect(save_search_key)
    engine_picker = Dropdown()
    engine_picker.setObjectName("BrightDataEnginePicker")
    for identifier, label in SEARCH_ENGINES.items():
        engine_picker.addItem(label, identifier)
    engine_picker.setCurrentIndex(engine_picker.findData(window.profile_config.get("brightdata_engine", "bing")))
    settings_row(search_form, len(search_fields), "搜索引擎", "选择 Bing 或 Google", engine_picker, width=320)

    def save_search_engine(index):
        engine = engine_picker.itemData(index)
        if engine not in SEARCH_ENGINES:
            return
        try:
            window.library.save_config(dict(window.library.config(), brightdata_engine=engine))
        except (OSError, ValueError) as exc:
            window.error("无法保存搜索引擎设置：" + str(exc))
            with QSignalBlocker(engine_picker):
                engine_picker.setCurrentIndex(engine_picker.findData(
                    window.profile_config.get("brightdata_engine", "bing")))
            return
        window.profile_config["brightdata_engine"] = engine
        window.statusBar().showMessage("搜索引擎设置已保存", 3000)

    engine_picker.currentIndexChanged.connect(save_search_engine)
    search_cards.addStretch()
    pages.addWidget(search)

    from lumileaf.ui.connectors import build_connectors
    connectors, connector_cards = settings_page("连接器", "连接本地 Codex 技能，或让 Codex 调用 LumiLeaf。")
    panel.refresh_connectors = build_connectors(window, connector_cards)
    pages.addWidget(connectors)
    model_ready = False

    def show_page(index):
        nonlocal model_ready
        if index == 1 and not model_ready:
            if window.busy:
                navigation.setCurrentRow(0)
                window.error("已有后台任务，请等待完成后设置模型。")
                return
            form = QFormLayout()
            if window.build_model_settings(panel, form) is None:
                navigation.setCurrentRow(0)
                return
            model_grid.addLayout(form, 0, 0, 1, 2)
            model_ready = True
        if index == 2 and pending_search_fields:
            for field, provider in pending_search_fields:
                field.setText(search_key(provider) if provider else brightdata_zone())
            pending_search_fields.clear()
        if index == 3:
            panel.refresh_connectors()
        pages.setCurrentIndex(index)
        refresh_icons()

    def choose_theme(choice):
        if window.change_theme(choice.property("theme")):
            refresh_icons()
        else:
            for button in themes.buttons():
                if button.property("theme") == window.profile_config["theme"]:
                    button.setChecked(True)

    def choose_typography():
        size = sizes.checkedButton().property("sizeKey")
        if not window.change_typography(font_picker.currentData(), size):
            with QSignalBlocker(font_picker):
                font_picker.setCurrentIndex(font_picker.findData(window.profile_config["font_family"]))
            for button in sizes.buttons():
                if button.property("sizeKey") == window.profile_config["font_size"]:
                    button.setChecked(True)

    themes.buttonClicked.connect(choose_theme)
    font_picker.currentIndexChanged.connect(choose_typography)
    sizes.buttonClicked.connect(choose_typography)
    navigation.currentRowChanged.connect(show_page)
    navigation.setCurrentRow(0)
    return panel


def build_model_settings(window, panel, form, job_type):
    """Build an editable profile draft; return its save callback."""

    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    form.setHorizontalSpacing(16)
    form.setVerticalSpacing(8)
    endpoint = QLineEdit(window.config["endpoint"]); model = QLineEdit(window.config["model"]); key = QLineEdit()
    endpoint.setObjectName("ModelEndpoint"); model.setObjectName("ModelName"); key.setObjectName("ModelKey")
    key.setEchoMode(QLineEdit.EchoMode.Password)
    try: key.setText(keyring.get_password(KEYRING_SERVICE, window.config.get("key_account", "api")) or "")
    except Exception as exc: window.error("系统密钥库不可用：" + str(exc)); return
    draft = copy.deepcopy(window.profile_config)
    secrets = {window.config["id"]: key.text()}
    selected = [next(i for i, p in enumerate(draft["profiles"]) if p["id"] == draft["active_id"])]
    picker = Dropdown(); picker.addItems([p["name"] for p in draft["profiles"]]); picker.setCurrentIndex(selected[0])
    name = QLineEdit(window.config["name"]); name.setObjectName("ProfileName")
    actions = QHBoxLayout(); add = QPushButton("新增配置"); remove = QPushButton("删除配置")
    actions.setContentsMargins(0, 0, 0, 0)
    actions.setSpacing(7)
    actions.addWidget(picker, 1); actions.addWidget(add); actions.addWidget(remove)
    form.addRow("已保存模型", actions); form.addRow("配置名称", name)
    form.addRow("API 基础地址（包含 /v1）", endpoint); form.addRow("模型名称", model); form.addRow("API Key", key)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
    buttons.button(QDialogButtonBox.StandardButton.Save).setText("保存配置")
    buttons.button(QDialogButtonBox.StandardButton.Save).setObjectName("SettingsSaveButton")
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
    import_button = QPushButton("导入配置"); import_button.setObjectName("ImportModelConfig")
    export_button = QPushButton("导出配置"); export_button.setObjectName("ExportModelConfig")
    footer = QHBoxLayout(); footer.setSpacing(8)
    footer.addWidget(import_button); footer.addWidget(export_button)
    footer.addStretch(1); footer.addWidget(buttons)
    test = QPushButton("测试模型连接")
    test.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    status = MarkdownBrowser(); status.setMinimumHeight(110); status.setMaximumHeight(150)
    status.setObjectName("SettingsConnectionStatus")
    status.set_markdown("使用当前输入测试，无需先保存；会向 /chat/completions 发送一条简短的流式请求，可能产生少量费用。")
    form.addRow("连接测试", test); form.addRow(status)
    form.addRow(footer)
    dirty = False

    def mark_dirty():
        nonlocal dirty
        dirty = True

    for field in (name, endpoint, model, key):
        field.textChanged.connect(mark_dirty)

    def stash():
        profile = draft["profiles"][selected[0]]
        profile.update(name=name.text().strip() or "未命名模型", endpoint=endpoint.text().strip(), model=model.text().strip())
        secrets[profile["id"]] = key.text()
        picker.setItemText(selected[0], profile["name"])
    def show_profile(index):
        mark_dirty()
        selected[0] = index; profile = draft["profiles"][index]
        name.setText(profile["name"]); endpoint.setText(profile["endpoint"]); model.setText(profile["model"])
        try:
            secret = secrets.get(profile["id"])
            if secret is None: secret = keyring.get_password(KEYRING_SERVICE, profile["key_account"]) or ""
            key.setText(secret)
        except Exception as exc: key.clear(); window.error(str(exc))
        status.set_markdown("使用当前配置测试连接，结果不会自动保存。")
    def choose(index):
        if index < 0: return
        stash(); show_profile(index)
    picker.currentIndexChanged.connect(choose)
    def add_profile():
        stash(); profile = new_profile(); draft["profiles"].append(profile)
        picker.addItem(profile["name"]); picker.setCurrentIndex(len(draft["profiles"])-1)
    def remove_profile():
        if len(draft["profiles"]) == 1:
            window.error("至少保留一个模型配置。"); return
        index = selected[0]; draft["profiles"].pop(index)
        picker.blockSignals(True); picker.removeItem(index); selected[0] = min(index, len(draft["profiles"])-1)
        picker.setCurrentIndex(selected[0]); picker.blockSignals(False)
        show_profile(selected[0])
    add.clicked.connect(add_profile); remove.clicked.connect(remove_profile)
    def import_config():
        path, _ = QFileDialog.getOpenFileName(panel, "导入模型配置", "", "JSON 文件 (*.json)")
        if not path: return
        try:
            source = Path(path)
            if source.stat().st_size > 1024 * 1024:
                raise ValueError("配置文件超过 1 MB。")
            profiles, active_id, imported_secrets = import_profiles(json.loads(source.read_text(encoding="utf-8")))
            draft["profiles"] = profiles; draft["active_id"] = active_id
            secrets.clear(); secrets.update(imported_secrets)
            picker.blockSignals(True); picker.clear(); picker.addItems([p["name"] for p in profiles])
            index = next(i for i, p in enumerate(profiles) if p["id"] == active_id)
            picker.setCurrentIndex(index); picker.blockSignals(False)
            show_profile(index)
            status.set_markdown("已载入模型配置。点击“保存”后生效；未随文件导入的 API Key 需要重新填写。")
        except (OSError, UnicodeError, ValueError, TypeError) as exc:
            window.error("导入配置失败：" + str(exc))
    def export_config():
        stash()
        prompt = QMessageBox(panel)
        prompt.setWindowTitle("导出模型配置")
        prompt.setText("导出的配置文件是否包含 API Key？")
        prompt.setInformativeText("包含密钥时，文件会以明文保存 API Key。建议只在安全的本地位置保存。")
        without_key = prompt.addButton("不包含密钥", QMessageBox.ButtonRole.AcceptRole)
        with_key = prompt.addButton("包含 API Key（明文）", QMessageBox.ButtonRole.ActionRole)
        prompt.addButton("取消", QMessageBox.ButtonRole.RejectRole)
        prompt.setDefaultButton(without_key)
        prompt.exec()
        choice = prompt.clickedButton()
        if choice not in (without_key, with_key): return
        path, _ = QFileDialog.getSaveFileName(panel, "导出模型配置", "LumiLeaf-模型配置.json", "JSON 文件 (*.json)")
        if not path: return
        try:
            included = {}
            if choice is with_key:
                for profile in draft["profiles"]:
                    secret = secrets.get(profile["id"])
                    if secret is None:
                        secret = keyring.get_password(KEYRING_SERVICE, profile["key_account"]) or ""
                    if secret: included[profile["id"]] = secret
            document = export_profiles(draft, included)
            target = Path(path)
            descriptor, temporary = tempfile.mkstemp(prefix=".LumiLeaf-", suffix=".tmp", dir=target.parent)
            try:
                with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                    json.dump(document, file, ensure_ascii=False, indent=2)
                    file.write("\n")
                os.replace(temporary, target)
            finally:
                if os.path.exists(temporary): os.unlink(temporary)
            status.set_markdown("模型配置已导出。" + (" 文件包含明文 API Key，请妥善保管。" if choice is with_key else " 文件不包含 API Key。"))
        except (OSError, ValueError) as exc:
            window.error("导出配置失败：" + str(exc))
    import_button.clicked.connect(import_config); export_button.clicked.connect(export_config)
    def test_connection():
        config = {"endpoint": endpoint.text().strip(), "model": model.text().strip()}
        secret = key.text()
        test.setEnabled(False); buttons.setEnabled(False); panel.testing = True
        for widget in (picker, add, remove, import_button, export_button, name, endpoint, model, key): widget.setEnabled(False)
        status.set_markdown("正在测试流式 Chat Completions 接口…")
        job = job_type(lambda emit: complete(config, secret, [{"role": "user", "content": "Reply only OK."}], on_chunk=emit), streaming=True)
        chunks = []
        def progress(text):
            chunks.append(text); status.set_markdown("正在测试流式 Chat Completions 接口…\n\n" + "".join(chunks))
        job.signals.chunk.connect(progress)
        panel.test_job = job
        def finished(message):
            test.setEnabled(True); buttons.setEnabled(True); panel.testing = False
            for widget in (picker, add, remove, import_button, export_button, name, endpoint, model, key): widget.setEnabled(True)
            status.set_markdown(message)
        job.signals.done.connect(lambda text: finished("**连接成功**：模型已返回流式文本响应。\n\n" + text))
        job.signals.error.connect(lambda text: finished("连接失败：" + text))
        window.pool.start(job)
    test.clicked.connect(test_connection)
    def save():
        nonlocal dirty
        try:
            stash()
            draft["active_id"] = draft["profiles"][selected[0]]["id"]
            draft["theme"] = window.profile_config["theme"]
            for profile in draft["profiles"]:
                if profile["id"] in secrets:
                    keyring.set_password(KEYRING_SERVICE, profile["key_account"], secrets[profile["id"]])
            draft.update({key: value for key, value in window.library.config().items()
                          if key not in ('profiles', 'active_id', 'endpoint', 'model', 'theme', 'max_input_chars')})
            window.library.save_config(draft)
            old_profiles = window.profile_config["profiles"]
            window.profile_config = copy.deepcopy(draft)
            window.config = active_profile(window.profile_config)
            window.refresh_models()
            for old in old_profiles:
                if old["id"] not in [p["id"] for p in draft["profiles"]]:
                    try: keyring.delete_password(KEYRING_SERVICE, old["key_account"])
                    except keyring.errors.PasswordDeleteError: pass
            dirty = False
            window.statusBar().showMessage("模型配置已保存", 3000)
        except Exception as exc: window.error("配置保存失败：" + str(exc))

    def reset_draft():
        nonlocal draft, dirty
        draft = copy.deepcopy(window.profile_config)
        secrets.clear()
        index = next(i for i, p in enumerate(draft["profiles"]) if p["id"] == draft["active_id"])
        with QSignalBlocker(picker):
            picker.clear()
            picker.addItems([profile["name"] for profile in draft["profiles"]])
            picker.setCurrentIndex(index)
        show_profile(index)
        dirty = False

    def sync_active_profile():
        # The reader can change the active profile while the settings page is hidden.
        if (window.workspace_stack.currentWidget() is panel and not dirty
                and test.isEnabled() and draft["active_id"] != window.profile_config["active_id"]):
            reset_draft()

    window.workspace_stack.currentChanged.connect(sync_active_profile)
    buttons.accepted.connect(save)
    buttons.rejected.connect(reset_draft)
    return save
