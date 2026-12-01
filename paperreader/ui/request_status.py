"""Collapsible, local request activity; never logs prompts, secrets, or responses."""
import time
from html import escape
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QWidget, QVBoxLayout, QToolButton, QProgressBar, QPlainTextEdit, QSizePolicy
from paperreader.ui.theme import theme_color


class RequestStatus(QWidget):
    finished = Signal(object, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 5, 10, 5)
        layout.setSpacing(4)
        self.toggle = QToolButton()
        self.toggle.setObjectName('RequestToggle')
        self.toggle.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.toggle.setCheckable(True)
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.toggle.setArrowType(Qt.ArrowType.RightArrow)
        self.toggle.setToolTip('展开或折叠请求过程')
        layout.addWidget(self.toggle)
        self.progress = QProgressBar()
        self.progress.setObjectName('RequestProgress')
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(3)
        layout.addWidget(self.progress)
        self.log = QPlainTextEdit()
        self.log.setObjectName('RequestLog')
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(100)
        self.log.setFixedHeight(96)
        layout.addWidget(self.log)
        self.toggle.toggled.connect(self.expand)
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.tick)
        self.running = False
        self.browser = None
        self.render_status = None
        self.context = None
        self.owner = None
        self.records = {}
        self.setStyleSheet('''
            QToolButton#RequestToggle { color: #91b9c5; background: transparent;
                border: none; padding: 4px 0; text-align: left; }
            QToolButton#RequestToggle:hover { color: #66ddda; }
            QPlainTextEdit#RequestLog { background: #0c1622; color: #91aabd;
                border: 1px solid #2b4254; border-radius: 6px; padding: 6px; }
            QProgressBar#RequestProgress { border: none; background: #213243; }
            QProgressBar#RequestProgress::chunk { background: #66ddda; }
        ''')
        self.hide()

    def attach(self, browser, render_status=None):
        self.browser = browser
        self.render_status = render_status
        self.setParent(browser)
        self.hide()
        if render_status is None:
            browser.anchorClicked.connect(self.link_clicked)

    def link_clicked(self, url):
        if url.scheme() != 'paperreader-status': return
        self.toggle_context(self.context)

    def toggle_context(self, context):
        if context not in self.records:
            return
        if context == self.owner:
            self.toggle.click()
        else:
            record = self.records[context]
            record['expanded'] = not record['expanded']
            self.render_inline(context)

    def set_context(self, context):
        if self.context == context: return
        self.context = context
        if self.render_status is None:
            self.render_inline()

    def discard_paper(self, identifier):
        for context in list(self.records):
            if context[0] == identifier: self.records.pop(context)
        if self.owner is not None and self.owner[0] == identifier:
            self.owner = None
        self.render_inline()

    def discard_session(self, paper_id, session_id):
        for context in list(self.records):
            if context[:2] == (paper_id, session_id):
                self.records.pop(context)
        if self.owner is not None and self.owner[:2] == (paper_id, session_id):
            self.owner = None
        if self.context is not None and self.context[:2] == (paper_id, session_id):
            self.context = None

    def render_inline(self, context=None):
        if self.owner is not None and hasattr(self, 'started'):
            self.records[self.owner] = dict(title=self.toggle.text(), log=self.log.toPlainText(),
                                            expanded=self.toggle.isChecked())
        if self.browser is None: return
        if self.render_status is not None:
            self.render_status(context or self.owner)
        else:
            html = self.html_for(self.context)
            self.browser.set_status_html(html)

    def html_for(self, context, href='paperreader-status:toggle', *, footer=False):
        record = self.records.get(context)
        if record is None:
            return ('', '') if footer else ''
        arrow = '▾' if record['expanded'] else '▸'
        title = escape(record['title'])
        alignment = 'text-indent:0; -qt-block-indent:0;'
        details = ''
        if record['expanded']:
            lines = '<br>'.join(escape(line) for line in record['log'].splitlines())
            details = (f'<p align="left" style="color:{theme_color("#91aabd")}; '
                       f'font-size:12px; margin:4px 0 10px 0; {alignment}">{lines}</p>')
        if footer:
            title = escape(' · '.join(record['title'].split(' · ')[1:]) or record['title'])
        link = (f'<a href="{escape(href, quote=True)}" '
                f'style="color:{theme_color("#66ddda")}; text-decoration:none;">{arrow} {title}</a>')
        if footer:
            return link, details
        return f'<p align="left" style="margin:4px 0 6px 0; {alignment}">{link}</p>' + details

    def restore(self, context, record):
        """Load a saved display-only record without replacing a live request."""
        if (context in self.records or not isinstance(record, dict) or
                not isinstance(record.get('title'), str) or
                not isinstance(record.get('log'), str)):
            return
        self.records[context] = dict(title=record['title'][:400], log=record['log'][:12000],
                                     expanded=record.get('expanded') is True)

    def expand(self, expanded):
        self.log.setVisible(expanded)
        self.toggle.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
        self.render_inline()

    def add(self, message):
        elapsed = int(time.monotonic() - self.started)
        self.log.appendPlainText(f'[{elapsed:02d}秒] {message}')

    def begin(self, label, model):
        self.owner = self.context
        self.started = time.monotonic()
        self.label = label
        self.phase = '等待模型响应'
        self.characters = 0
        self.model_calls = 0
        self.running = True
        self.log.clear()
        if self.browser is None and not self.property("paperScoped"): self.show()
        self.progress.show()
        self.toggle.setChecked(True); self.expand(True)
        self.add(f'{label}任务已启动 · 模型：{model}')
        self.add('正在调用模型，等待首段内容…')
        self.timer.start(); self.tick()

    def stage(self, title):
        self.phase = '等待模型响应'
        self.add(title + ' · 等待模型响应…')
        self.tick()

    def received(self, text):
        if not text: return
        first_chunk = self.phase != '正在接收内容'
        if first_chunk:
            self.add('已收到模型内容，正在流式生成…')
        self.phase = '正在接收内容'
        self.characters += len(text)
        if first_chunk:
            self.tick()

    def model_call(self, title, seconds, usage):
        self.model_calls += 1
        details = [f'第 {self.model_calls} 次调用：{title}', f'{seconds:g} 秒']
        for name, key in (('输入', 'prompt_tokens'), ('输出', 'completion_tokens'),
                          ('合计', 'total_tokens')):
            if isinstance(usage.get(key), int):
                details.append(f'{name} {usage[key]} tokens')
        if not any(key in usage for key in ('prompt_tokens', 'completion_tokens', 'total_tokens')):
            details.append('服务商未返回 token 用量')
        self.add(' · '.join(details))
        self.tick()

    def tick(self, *, force=False):
        if not hasattr(self, 'started'): return
        if not force and self.browser is not None and self.browser.is_user_scrolling():
            return
        elapsed = int(time.monotonic() - self.started)
        count = f' · 已接收 {self.characters} 字符' if self.characters else ''
        calls = f' · 调用 {self.model_calls} 次' if self.model_calls else ''
        self.toggle.setText(f'{self.label} · {self.phase} · {elapsed}秒{calls}{count}')
        self.render_inline()

    def finish(self, success=True, *, stopped=False):
        self.running = False
        self.timer.stop(); self.progress.hide()
        self.phase = '已停止' if stopped else ('已完成' if success else '请求失败，可重试')
        if stopped:
            self.add('已停止接收模型输出。')
        else:
            self.add('模型返回完成，内容已处理。' if success else '请求未完成，请查看错误提示后重试。')
        self.tick(force=True)
        self.toggle.setChecked(not success)
        self.expand(not success)
        if self.owner in self.records:
            self.finished.emit(self.owner, dict(self.records[self.owner]))
