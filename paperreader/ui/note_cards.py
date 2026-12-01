"""Reusable note cards, backed by editable and exportable Markdown."""
import json
import re
from datetime import datetime
from uuid import uuid4

from shiboken6 import isValid
from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QFrame, QDialog, QDialogButtonBox,
)
from paperreader.ui.markdown import MarkdownBrowser, MarkdownEditor
from paperreader.ui.close_button import CloseButton
from paperreader.ui.work_rail import menu_symbol_icon


MARKER = re.compile(r'^<!-- paperreader-note (\{.*\}) -->\s*$')
KINDS = {'question': ('追问摘录', 'question'), 'annotation': ('批注摘录', 'clipboard'),
         'personal': ('个人笔记', 'edit')}


def note_template(kind, body, *, page=None, title=''):
    metadata = dict(id=str(uuid4()), kind=kind, title=title,
                    created=datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
    if page is not None:
        metadata['page'] = page
    return '<!-- paperreader-note ' + json.dumps(metadata, ensure_ascii=False) + ' -->\n\n' + body.strip() + '\n'


def split_note_cards(source):
    """Respect fenced code; retain source offsets for safe per-card edits."""
    boundaries = []
    offset = 0
    fence = None
    for line in source.splitlines(keepends=True):
        stripped = line.strip()
        opening = re.match(r'^(`{3,}|~{3,})', stripped)
        if opening:
            token = opening.group(1)
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
        elif fence is None:
            marker = MARKER.match(stripped)
            if marker:
                try:
                    metadata = json.loads(marker.group(1))
                    if isinstance(metadata, dict):
                        boundaries.append((offset, offset + len(line), metadata))
                except ValueError:
                    pass
        offset += len(line)
    if not boundaries:
        # Old notes stay intact, including arbitrary Markdown separators.
        return [(0, len(source), {}, source)] if source.strip() else []
    cards = []
    if source[:boundaries[0][0]].strip():
        cards.append((0, boundaries[0][0], {}, source[:boundaries[0][0]]))
    for i, (start, body_start, metadata) in enumerate(boundaries):
        end = boundaries[i + 1][0] if i + 1 < len(boundaries) else len(source)
        cards.append((start, end, metadata, source[body_start:end].strip()))
    return cards


class NoteCardsPreview(QScrollArea):
    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setObjectName('NoteCardsPreview')
        self.content = QWidget()
        self.content.setObjectName('NoteCardsContent')
        self.cards_layout = QVBoxLayout(self.content)
        self.cards_layout.setContentsMargins(8, 8, 8, 8)
        self.cards_layout.setSpacing(12)
        self.setWidget(self.content)
        self.browsers = []
        self.follow_append = False
        self.verticalScrollBar().rangeChanged.connect(self.follow_bottom)
        self.verticalScrollBar().sliderPressed.connect(self.stop_following)

    def follow_bottom(self, *_):
        if self.follow_append:
            self.verticalScrollBar().setValue(self.verticalScrollBar().maximum())

    def stop_following(self):
        self.follow_append = False

    def wheelEvent(self, event):
        self.stop_following()
        super().wheelEvent(event)

    def toPlainText(self):
        return '\n\n'.join(browser.toPlainText() for browser in self.browsers)

    def render(self):
        position = self.verticalScrollBar().value()
        while self.cards_layout.count():
            item = self.cards_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.browsers = []
        records = split_note_cards(self.editor.toPlainText())
        toolbar = QHBoxLayout()
        toolbar.addWidget(QLabel(f'我的笔记 · {len(records)} 条记录'))
        toolbar.addStretch()
        add = QPushButton('＋ 新建笔记')
        add.clicked.connect(self.editor.new_card)
        toolbar.addWidget(add)
        toolbar_widget = QWidget(); toolbar_widget.setLayout(toolbar)
        self.cards_layout.addWidget(toolbar_widget)
        if not records:
            label = QLabel('记录你的理解，或从追问、批注中添加笔记。')
            label.setWordWrap(True)
            self.cards_layout.addWidget(label)
        for start, end, metadata, body in records:
            card = QFrame(); card.setObjectName('NoteCard')
            layout = QVBoxLayout(card); layout.setContentsMargins(10, 10, 10, 10)
            layout.setSpacing(8)
            header = QHBoxLayout()
            kind, symbol = KINDS.get(metadata.get('kind'), KINDS['personal'])
            icon = QLabel(); icon.setPixmap(menu_symbol_icon(symbol, size=18).pixmap(18, 18))
            header.addWidget(icon)
            tag = QLabel(kind); tag.setObjectName('NoteCardTag'); header.addWidget(tag)
            page = metadata.get('page')
            if isinstance(page, int) and page >= 0:
                header.addWidget(QLabel(f'第 {page + 1} 页'))
            header.addStretch()
            edit = CloseButton('编辑笔记', card, symbol='edit')
            edit.clicked.connect(lambda checked=False, s=start, e=end, m=metadata, b=body:
                                 self.editor.edit_card(s, e, m, b))
            header.addWidget(edit)
            delete = CloseButton('删除笔记', card, symbol='trash')
            delete.clicked.connect(lambda checked=False, s=start, e=end: self.editor.delete_card(s, e))
            for control in (edit, delete):
                control.setProperty('noteCardAction', True)
                control.setFixedSize(30, 30)
            header.addWidget(delete); layout.addLayout(header)
            browser = MarkdownBrowser(); browser.setFrameShape(QFrame.Shape.NoFrame)
            browser.setObjectName('NoteCardBody')
            browser.document().setDocumentMargin(2)
            browser.async_math = True
            browser.anchorClicked.connect(self.editor.pageRequested)
            browser.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            browser.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            # Full Markdown is retained, including formulas and code blocks.
            browser.set_markdown(body)
            self.browsers.append(browser)
            layout.addWidget(browser)
            expand = QPushButton('展开全文'); expand.setObjectName('Quiet')
            expand.setCheckable(True)
            expand.setChecked(not bool(metadata))
            layout.addWidget(expand, alignment=Qt.AlignmentFlag.AlignLeft)
            def resize_body(b=browser, control=expand):
                if not isValid(b) or not isValid(control):
                    return
                document = b.document()
                document.setTextWidth(max(40, b.viewport().width()))
                height = int(document.documentLayout().blockBoundingRect(document.lastBlock()).bottom()) + 24
                control.setVisible(height > 320)
                b.setFixedHeight(height if control.isChecked() else min(320, max(48, height)))
                control.setText('收起全文' if control.isChecked() else '展开全文')
            expand.toggled.connect(lambda _, resize=resize_body: resize())
            browser.document().documentLayout().documentSizeChanged.connect(lambda _, resize=resize_body: resize())
            browser.mathUpdated.connect(resize_body)
            browser._note_resize = resize_body
            QTimer.singleShot(0, resize_body)
            footer = QHBoxLayout()
            timestamp = QLabel(str(metadata.get('created', '')))
            timestamp.setObjectName('NoteCardTime'); footer.addWidget(timestamp); footer.addStretch()
            if isinstance(page, int) and page >= 0:
                jump = QPushButton('返回原文 ↗'); jump.setObjectName('Quiet')
                jump.clicked.connect(lambda checked=False, p=page: self.editor.pageRequested.emit(
                    QUrl(f'paperreader-page://open?paper={self.editor.paper_id()}&page={p+1}')))
                footer.addWidget(jump)
            layout.addLayout(footer)
            self.cards_layout.addWidget(card)
        self.cards_layout.addStretch()
        QTimer.singleShot(0, lambda: self.follow_bottom() if self.follow_append else self.verticalScrollBar().setValue(position))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        for browser in self.browsers:
            QTimer.singleShot(0, browser._note_resize)


class NoteCardsEditor(MarkdownEditor):
    pageRequested = Signal(QUrl)

    def __init__(self, placeholder='', parent=None):
        super().__init__(placeholder, parent)
        old_preview = self.preview
        self.tabs.removeWidget(old_preview); old_preview.deleteLater()
        self.preview = NoteCardsPreview(self)
        self.tabs.removeWidget(self.source)
        self.tabs.addWidget(self.preview)
        self.tabs.addWidget(self.source)
        self.view_buttons[0].setText('笔记卡片')
        self.view_buttons[1].setText('Markdown 编辑')
        self.paper_id = lambda: ''
        self._render_timer = QTimer(self)
        self._render_timer.setSingleShot(True)
        self._render_timer.timeout.connect(self.preview.render)
        self.tabs.setCurrentWidget(self.preview)

    def changed(self):
        self._render_timer.start(180)
        self.textChanged.emit()

    def refresh_visible_preview(self):
        if self.tabs.currentWidget() is self.preview and hasattr(self, "_render_timer"):
            self._render_timer.stop()
            self.preview.render()

    def setPlainText(self, text, *, reveal_append=False):
        self.preview.follow_append = reveal_append
        super().setPlainText(text)
        self._render_timer.stop()
        self.preview.render()
        if reveal_append:
            self.tabs.setCurrentWidget(self.preview)
            QTimer.singleShot(0, lambda: self.preview.verticalScrollBar().setValue(
                self.preview.verticalScrollBar().maximum()))

    def edit_card(self, start, end, metadata, body):
        dialog = QDialog(self); dialog.setWindowTitle('编辑笔记'); dialog.resize(620, 460)
        layout = QVBoxLayout(dialog)
        editor = MarkdownEditor('支持 Markdown'); editor.setPlainText(body); layout.addWidget(editor)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept); buttons.rejected.connect(dialog.reject); layout.addWidget(buttons)
        if dialog.exec():
            replacement = editor.toPlainText()
            if metadata:
                replacement = '<!-- paperreader-note ' + json.dumps(metadata, ensure_ascii=False) + ' -->\n\n' + replacement
            source = self.toPlainText()
            prefix = source[:start]
            if prefix and not prefix.endswith("\n\n"):
                prefix += "\n\n"
            self.setPlainText(prefix + replacement.rstrip() + '\n\n' + source[end:])

    def new_card(self):
        metadata = dict(id=str(uuid4()), kind='personal', created=datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
        end = len(self.toPlainText())
        self.edit_card(end, end, metadata, '\n## 新笔记\n\n')

    def setFocus(self):
        self.tabs.setCurrentWidget(self.source)
        self.source.setFocus()

    def delete_card(self, start, end):
        source = self.toPlainText()
        self.setPlainText(source[:start] + source[end:])
