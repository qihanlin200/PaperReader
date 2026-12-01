import json

from PySide6.QtCore import QSignalBlocker, QTimer
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLineEdit, QLabel, QMenu, QProgressBar, QButtonGroup
from PySide6.QtCore import Qt

from paperreader.ui.reading_home import ReadingHome
from paperreader.ui.markdown import MarkdownBrowser
from paperreader.ui.paper_list import PaperList
from paperreader.ui.view_modes import ViewModeButton
from paperreader.ui.window_parts.jobs import Job
from paperreader.ui.typography import resize_fixed_text_controls
from paperreader.services.persona import with_persona
from paperreader.services.analysis import supports_keyword
from paperreader.ui import window as window_module

from .pdf_column import PdfColumnMixin
from .workbench_column import WorkbenchColumnMixin
from .followup_column import FollowupColumnMixin


class ReadingPageMixin(PdfColumnMixin, WorkbenchColumnMixin, FollowupColumnMixin):
    def build_reading_page(self, button, header):
        split = self.splitter
        library = QWidget(); library.setObjectName("LibraryPanel")
        library.setMinimumWidth(220); library.setMaximumWidth(280)
        self.library_panel = library
        ll = QVBoxLayout(library); ll.setContentsMargins(12, 18, 12, 12); ll.setSpacing(10)
        search_row = QHBoxLayout(); search_row.setContentsMargins(0, 0, 0, 0); search_row.setSpacing(6)
        self.paper_search = QLineEdit(); self.paper_search.setObjectName("PaperSearch")
        self.paper_search.setPlaceholderText("搜索我的论文…")
        self.paper_search.setClearButtonEnabled(True)
        self.paper_search.setFixedHeight(38)
        self.paper_search.setToolTip("输入标题或来源关键词，实时筛选论文")
        self.paper_search.textChanged.connect(self.search_papers)
        search_row.addWidget(self.paper_search, 1, Qt.AlignmentFlag.AlignVCenter)
        self.library_add_button = button("＋", self.show_library_add_menu, "AddPaperGroup")
        self.library_add_button.setToolTip("导入论文或创建分组")
        self.library_add_button.setAccessibleName("导入论文或创建分组")
        self.library_add_button.setFixedSize(38, 38)
        search_row.addWidget(self.library_add_button, 0, Qt.AlignmentFlag.AlignVCenter)
        self.library_add_menu = QMenu(self)
        self.library_add_menu.setObjectName("LibraryAddMenu")
        for label, symbol, handler in (
            ("本地论文导入", "pdf", self.import_file),
            ("网页链接导入", "link", self.import_link),
            ("创建分组", "group", self.create_paper_group),
        ):
            action = self.library_add_menu.addAction(label)
            action.setData(symbol)
            action.triggered.connect(handler)
        ll.addLayout(search_row)
        self.list = PaperList()
        self.list.favoriteRequested.connect(self.favorite_paper_at_row)
        self.list.paperDropped.connect(self.drop_papers_into_group)
        self.list.groupDropped.connect(self.reorder_paper_group)
        self.list.setWordWrap(False); self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setTextElideMode(Qt.TextElideMode.ElideRight); self.list.currentRowChanged.connect(self.open_paper);
        self.list.itemClicked.connect(self.toggle_group_item)
        self.list.itemDoubleClicked.connect(lambda item: self.open_paper(self.list.row(item)))
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self.paper_context_menu); ll.addWidget(self.list, 1)
        split.addWidget(library)

        reader = self.build_pdf_column(button, header)
        workspace = self.build_workbench_column(button, header)
        chat = self.build_followup_column(button, header)
        self.reading_panes = (reader, workspace, chat)
        self.reading_home = ReadingHome(self.import_file, self.reload)
        self.recent_path = self.library.root / "recent-reading.json"
        try:
            saved = json.loads(self.recent_path.read_text(encoding="utf-8"))
            self.recent_reading = saved if isinstance(saved, dict) else {}
        except (OSError, ValueError):
            self.recent_reading = {}
        self.reading_content.addWidget(self.reading_home)
        split.addWidget(self.reading_content)
        split.setCollapsible(1, False)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        self.update_theme_art()
        self.update_reading_home()
        split.setSizes([220, 1170])
        self.reading_splitter.setSizes([500, 335, 335])
        self.sync_library_rail()
        self.analysis_progress_widget = QWidget()
        self.analysis_progress_widget.setFixedSize(292, 18)
        self.analysis_progress_paper_id = None
        progress_row = QHBoxLayout(self.analysis_progress_widget)
        progress_row.setContentsMargins(4, 0, 8, 0)
        progress_row.setSpacing(6)
        self.analysis_progress_label = QLabel("0%")
        self.analysis_progress_label.setObjectName("AnalysisProgressLabel")
        self.analysis_progress_label.setFixedWidth(46)
        self.analysis_progress_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        progress_row.addWidget(self.analysis_progress_label)
        self.analysis_progress_bar = QProgressBar()
        self.analysis_progress_bar.setObjectName("AnalysisProgress")
        self.analysis_progress_bar.setRange(0, 100)
        self.analysis_progress_bar.setValue(0)
        self.analysis_progress_bar.setTextVisible(False)
        self.analysis_progress_bar.setFixedSize(120, 10)
        progress_row.addWidget(self.analysis_progress_bar)
        self.analysis_progress_state = QLabel("等待模型")
        self.analysis_progress_state.setObjectName("AnalysisProgressState")
        self.analysis_progress_state.setFixedWidth(100)
        progress_row.addWidget(self.analysis_progress_state)
        self.statusBar().insertWidget(0, self.analysis_progress_widget)
        self.analysis_progress_widget.hide()
        view_controls = QWidget()
        view_row = QHBoxLayout(view_controls)
        view_row.setContentsMargins(0, 0, 4, 0)
        view_row.setSpacing(3)
        self.view_mode_group = QButtonGroup(self)
        self.view_mode_group.setExclusive(True)
        self.view_mode_buttons = {}
        for mode, title in ((4, '四折叠'), (3, '三折叠'), (2, '双折叠')):
            control = ViewModeButton(mode, title)
            control.clicked.connect(lambda checked=False, selected=mode: self.set_view_mode(selected))
            self.view_mode_group.addButton(control)
            self.view_mode_buttons[mode] = control
            view_row.addWidget(control)
        self.view_mode_buttons[4].setChecked(True)
        self.current_view_mode = 4
        self.statusBar().addPermanentWidget(view_controls)
        self.timer = QTimer(self); self.timer.setSingleShot(True); self.timer.setInterval(500); self.timer.timeout.connect(self.save_notes)
        self.notes.textChanged.connect(lambda: self.timer.start())
        self.position_timer = QTimer(self); self.position_timer.setSingleShot(True)
        self.position_timer.setInterval(600); self.position_timer.timeout.connect(self.persist)
        for browser in self.findChildren(MarkdownBrowser): browser.async_math = True
        self.chat.external_math = True
        self.chat.mathUpdated.connect(self.render_chat)
        resize_fixed_text_controls(self)
        self.reload()
        self.statusBar().showMessage("学习记录仅保存在本机；AI 操作会将必要文本发送到配置的模型 API。")

    def update_reading_home(self):
        at_home = self.paper is None
        self.reading_content.setCurrentWidget(
            self.reading_home if at_home else self.reading_splitter)
        if at_home:
            titles = {paper["id"]: paper["title"] for paper in getattr(self, "all_papers", [])}
            recent = [(identifier, titles[identifier], stamp)
                      for identifier, stamp in self.recent_reading.items()
                      if identifier in titles and isinstance(stamp, str)]
            recent.sort(key=lambda entry: entry[2], reverse=True)
            self.reading_home.set_recent(recent[:3])

    def show_reading_home(self):
        if self.workspace_stack.currentWidget() is not self.splitter:
            return
        if self.paper:
            self.close_current_paper()
        with QSignalBlocker(self.list):
            self.list.setCurrentRow(-1)
        self.update_reading_home()

    def show_reader(self):
        if (self.skill_library is not None and
                self.workspace_stack.currentWidget() is self.skill_library and
                not self.skill_library.confirm_leave()):
            return False
        self.workspace_stack.setCurrentWidget(self.splitter)
        self.research_rail_button.set_active(False)
        self.skills_rail_button.set_active(False)
        self.sync_library_rail()
        return True

    def toggle_library(self):
        if self.workspace_stack.currentIndex():
            self.show_reader()
            return
        if self.splitter.sizes()[0] == 0:
            self.splitter.previous_widths.setdefault(0, 220)
        self.splitter.toggle(0)
        self.sync_library_rail()

    def set_view_mode(self, mode):
        """Apply a pane-width preset without changing later splitter interaction."""
        if not self.show_reader():
            self.view_mode_buttons[self.current_view_mode].setChecked(True)
            return
        if self.reading_content.currentWidget() is self.reading_home:
            self.reading_content.setCurrentWidget(self.reading_splitter)
        available = max(sum(self.splitter.sizes()), self.splitter.width())
        library_width = 220 if mode == 4 else 0
        self.splitter.setSizes([library_width, max(0, available - library_width)])
        self.splitter.previous_widths[0] = 220
        inner_width = max(sum(self.reading_splitter.sizes()), self.reading_splitter.width())
        if mode == 4:
            preview = min(500, max(0, inner_width - 2 * 180))
        elif mode == 3:
            # Keep every visible PDF toolbar control on one row with breathing room.
            preview = max(self.pdf_nav.sizeHint().width() + 32,
                          self.reading_panes[0].minimumSizeHint().width())
        else:
            preview = 0
        remainder = max(0, inner_width - preview)
        self.reading_splitter.setSizes([preview, remainder // 2, remainder - remainder // 2])
        self.reading_splitter.previous_widths[0] = 500
        self.sync_library_rail()
        self.view_mode_buttons[mode].setChecked(True)
        self.current_view_mode = mode
        if mode in (3, 4) and self.doc is not None and self.view.auto_fit_width:
            # Refit after the splitter has applied the new PDF viewport width.
            QTimer.singleShot(0, lambda: self.fit_width()
                              if self.current_view_mode == mode and self.doc is not None
                              and self.view.auto_fit_width
                              and self.reading_splitter.sizes()[0] > 0 else None)

    def sync_library_rail(self, *_):
        if self.workspace_stack.currentIndex():
            return
        expanded = self.splitter.sizes()[0] > 0
        self.library_rail_button.set_active(expanded)
        self.library_rail_button.setToolTip("收起论文列表" if expanded else "展开论文列表")

    def refresh(self):
        if not self.paper:
            self.analysis_status.set_context(None); self.chat_status.set_context(None)
            return
        self.view.set_marks(self.paper["marks"])
        self.update_pdf_page_counter()
        self.refresh_analysis()
        self.render_chat()
        self.refresh_marks()

    def task(self, fn, done, on_chunk=None, on_error=None, request_status=None, request_label='模型请求',
             *, cancel=None, on_stop=None):
        if self.busy:
            self.error("已有后台任务，请等待完成。"); return False
        self.busy = True; self.model_selector.setEnabled(False); self.statusBar().showMessage("正在处理，请稍候…")
        self.inflight_paper = self.paper
        if request_status: request_status.begin(request_label, self.config['model'])
        job = Job(fn, streaming=on_chunk is not None); self.job = job
        if on_chunk is not None: job.signals.chunk.connect(on_chunk)
        def stopped():
            if cancel is None or not cancel.is_set():
                return False
            self.busy = False; self.model_selector.setEnabled(True)
            self.inflight_paper = None
            try:
                on_stop()
            except Exception as exc:
                self.error("保存已读内容失败：" + str(exc))
            if request_status: request_status.finish(stopped=True)
            self.statusBar().showMessage(
                "已停止追问" if request_label == '论文追问' else
                "已停止请求" if request_label == '意图识别' else "已停止阅读")
            return True
        def finish(value):
            if stopped(): return
            self.busy = False; self.model_selector.setEnabled(True)
            self.statusBar().showMessage("任务完成，学习记录保存在本地")
            try:
                done(value)
                if request_status: request_status.finish()
            except Exception as exc:
                log.error("后台任务结果处理失败：{}", type(exc).__name__, exc_info=True)
                if request_status: request_status.finish(False)
                self.statusBar().showMessage("任务失败，可重试")
                self.error(str(exc))
            self.inflight_paper = None
        def fail(text):
            if stopped(): return
            self.busy = False; self.model_selector.setEnabled(True); self.statusBar().showMessage("任务失败，可重试")
            if request_status: request_status.finish(False)
            if on_error:
                try: on_error(text)
                except Exception as exc: text += "\n部分结果保存失败：" + str(exc)
            self.error(text)
            self.inflight_paper = None
        job.signals.done.connect(finish); job.signals.error.connect(fail); self.pool.start(job)
        return True

    def ai(self, messages, done, on_chunk, on_error=None, request_status=None, request_label='模型请求',
           *, theme=None, cancel=None, on_stop=None):
        try: key = window_module.keyring.get_password("PaperReader", self.config.get("key_account", "api")) or ""
        except Exception as exc:
            if on_error: on_error(str(exc))
            self.error(str(exc)); return False
        config = dict(self.config)
        messages = with_persona(messages, theme=theme or self.profile_config["theme"])
        def progress(text):
            if request_status: request_status.received(text)
            on_chunk(text)
        def invoke(emit):
            kwargs = {'on_chunk': emit}
            if cancel is not None and supports_keyword(window_module.complete, 'cancel'):
                kwargs['cancel'] = cancel
            return window_module.complete(config, key, messages, **kwargs)
        return self.task(invoke, done, on_chunk=progress, on_error=on_error,
                         request_status=request_status, request_label=request_label,
                         cancel=cancel, on_stop=on_stop)

    def stream_render_timer(self, browser, render):
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.setInterval(120)

        def display():
            if browser.is_user_scrolling():
                timer.start()
            else:
                render()

        timer.timeout.connect(display)
        return timer
