from datetime import datetime, timezone
from functools import partial as bind
import json
from html import escape
from threading import Event

from PySide6.QtWidgets import QLabel, QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QListWidget, QMessageBox, QTabWidget, QStackedWidget, QFrame
from PySide6.QtCore import Qt, Signal, QSignalBlocker

from lumileaf.services.identity import KEYRING_SERVICE
from lumileaf.ui.dropdown import Dropdown
from lumileaf.ui.markdown import MarkdownBrowser, MarkdownEditor, link_analysis_pages
from lumileaf.ui.reading_report import ReadingReportBrowser
from lumileaf.ui.paper_figures import FIGURE_REFERENCE, FIGURE_INSERT, figure_index, figure_excerpt, insert_figure_markers
from lumileaf.ui.figure_preview import FigurePreview
from lumileaf.ui.close_button import CloseButton
from lumileaf.ui.note_cards import NoteCardsEditor
from lumileaf.ui.breathing import AnalysisBreathingFrame
from lumileaf.ui.outline import AnalysisOutline
from lumileaf.services.themes import get_theme
from lumileaf.ui.request_status import RequestStatus
from lumileaf.services.analysis import split_deep_response
from lumileaf.services.evidence_index import visible_segment
from lumileaf.ui import window as window_module


class ReportViewButton(QPushButton):
    doubleClicked = Signal()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.doubleClicked.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class WorkbenchColumnMixin:
    def build_workbench_column(self, button, header):
        workspace = QWidget(); workspace.setObjectName("WorkspacePanel")
        wl = QVBoxLayout(workspace); wl.setContentsMargins(0, 0, 0, 0); wl.setSpacing(0)
        head, row = header("学习工作台")
        self.analysis_mode = Dropdown()
        for label, mode in (("快速阅读", "quick"), ("全文精读", "full"), ("分段精读", "deep")):
            self.analysis_mode.addItem(label, mode)
        self.analysis_mode.setObjectName("AnalysisMode")
        self.analysis_mode.setFixedHeight(36)
        self.analysis_mode.currentIndexChanged.connect(lambda _: self.refresh_analysis())
        row.addWidget(self.analysis_mode)
        self.read_button = button("阅读", self.toggle_reading, "Primary")
        self.read_button.setProperty("analysisAction", True)
        self.read_button.setFixedHeight(36)
        row.addWidget(self.read_button); wl.addWidget(head)
        self.skill_row = QWidget()
        skills = QHBoxLayout(self.skill_row)
        skills.setContentsMargins(14, 6, 10, 6)
        skills.addWidget(QLabel("阅读技能"))
        self.reading_skill = Dropdown()
        self.reading_skill.setAccessibleName("选择当前论文的 Codex 技能")
        self.reading_skill.setToolTip("用于当前论文的快速阅读、全文精读、分段精读和追问")
        self.reading_skill.setSizeAdjustPolicy(Dropdown.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.reading_skill.setMinimumContentsLength(5)
        self.reading_skill.currentIndexChanged.connect(self.select_reading_skill)
        skills.addWidget(self.reading_skill, 1)
        skills.addWidget(button("管理", self.manage_codex_skills))
        wl.addWidget(self.skill_row)
        self.refresh_reading_skills()
        tabs = QTabWidget()
        self.analysis_tabs = tabs
        self.analysis_frame = AnalysisBreathingFrame()
        analysis_frame_layout = QVBoxLayout(self.analysis_frame)
        analysis_frame_layout.setContentsMargins(1, 1, 1, 1)
        analysis_frame_layout.setSpacing(0)
        self.deep_view_bar = QWidget()
        self.deep_view_bar.setObjectName("AnalysisViewBar")
        deep_view_layout = QHBoxLayout(self.deep_view_bar)
        deep_view_layout.setContentsMargins(0, 0, 0, 0)
        deep_view_layout.setSpacing(0)
        self.deep_view_buttons = {}
        for view, label in (("segments", "分段报告"), ("report", "精读报告")):
            control = ReportViewButton(label)
            control.setObjectName("AnalysisViewButton")
            control.setProperty("analysisSide", "left" if view == "segments" else "right")
            control.setCheckable(True)
            control.setFixedHeight(26)
            control.clicked.connect(lambda checked=False, selected=view: self.select_deep_view(selected))
            control.doubleClicked.connect(lambda selected=view: self.scroll_report_to_top(selected))
            control.setToolTip("双击返回报告顶部")
            deep_view_layout.addWidget(control, 1)
            self.deep_view_buttons[view] = control
        self.deep_view = "report"
        self.deep_view_buttons["report"].setChecked(True)
        self.deep_view_bar.hide()
        analysis_frame_layout.addWidget(self.deep_view_bar)
        self.analysis_pages = QStackedWidget()
        analysis_frame_layout.addWidget(self.analysis_pages)
        self.analysis_browsers = {}
        self.analysis_status = RequestStatus()
        self.analysis_status.finished.connect(self.save_analysis_request_status)
        for mode in ("quick", "full", "full_segments", "deep", "deep_segments"):
            browser_class = MarkdownBrowser if mode == "quick" else ReadingReportBrowser
            browser = browser_class(reading_style=True, allow_followup=True)
            browser.setObjectName("AnalysisOutput")
            browser.setFrameShape(QFrame.Shape.NoFrame)
            browser.document().setDocumentMargin(7)
            browser.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            browser.followUpRequested.connect(self.ask_about_analysis)
            browser.figurePreviewRequested.connect(self.show_figure_preview)
            browser.anchorClicked.connect(self.continue_reading)
            browser.anchorClicked.connect(lambda url: self.analysis_status.link_clicked(url))
            browser.anchorClicked.connect(self.open_analysis_page)
            self.analysis_browsers[mode] = browser
            self.analysis_pages.addWidget(browser)
        self.summary = self.analysis_browsers["quick"]
        self.analysis_status.setParent(self.analysis_pages)
        self.analysis_status.browser = self.summary
        tabs.addTab(self.analysis_frame, "AI 分析")
        tabs.setObjectName("AnalysisTabs")
        tabs.tabBar().setFixedHeight(26)
        self.outline_button = button("目录 ▾", self.show_analysis_outline, "Quiet")
        self.outline_button.setObjectName("AnalysisOutlineButton")
        self.outline_button.setFixedHeight(26)
        self.outline_button.setToolTip("查看当前 AI 分析的章节")
        tabs.setCornerWidget(self.outline_button, Qt.Corner.TopRightCorner)
        self.analysis_outline = AnalysisOutline(self)
        tabs.currentChanged.connect(lambda index: self.outline_button.setVisible(index == 0))
        tabs.currentChanged.connect(lambda _: self.analysis_outline.hide())
        self.notes = NoteCardsEditor("记录你的理解与思考，支持 Markdown…")
        self.notes.paper_id = lambda: self.paper["id"] if self.paper else ""
        self.notes.pageRequested.connect(self.open_analysis_page)
        tabs.addTab(self.notes, "笔记")
        marks_widget = QWidget(); self.marks_tab = marks_widget
        ml = QVBoxLayout(marks_widget); ml.setContentsMargins(10, 10, 10, 10)
        self.marks = QListWidget(); self.marks.setObjectName("AnnotationList")
        self.marks.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.marks.setTextElideMode(Qt.TextElideMode.ElideRight)
        ml.addWidget(self.marks, 1)
        self.mark_details = QWidget(); self.mark_details.setObjectName("AnnotationDetails")
        details = QVBoxLayout(self.mark_details); details.setContentsMargins(0, 0, 0, 0)
        details_header = QHBoxLayout()
        details_title = QLabel("批注详情"); details_title.setObjectName("PanelTitle")
        details_header.addWidget(details_title); details_header.addStretch()
        self.edit_mark_button = CloseButton("编辑批注", self.mark_details, symbol="edit")
        self.edit_mark_button.clicked.connect(self.edit_mark)
        details_header.addWidget(self.edit_mark_button)
        self.delete_mark_button = CloseButton("删除批注", self.mark_details, symbol="trash")
        self.delete_mark_button.clicked.connect(lambda: self.remove_mark_part("删除批注"))
        details_header.addWidget(self.delete_mark_button)
        close_details = CloseButton("关闭批注详情", self.mark_details)
        close_details.clicked.connect(self.close_mark_details)
        details_header.addWidget(close_details); details.addLayout(details_header)
        self.mark_preview = MarkdownBrowser(); details.addWidget(self.mark_preview, 1)
        ml.addWidget(self.mark_details, 1); self.mark_details.hide()
        self.marks.currentRowChanged.connect(self.preview_mark)
        self.marks.itemClicked.connect(lambda item: self.preview_mark(self.marks.row(item)))
        self.marks.itemDoubleClicked.connect(self.goto_mark)
        self.marks.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.marks.customContextMenuRequested.connect(self.mark_context_menu)
        tabs.addTab(marks_widget, "批注"); wl.addWidget(tabs, 1); self.reading_splitter.addWidget(workspace)

        return workspace

    def refresh_reading_skills(self):
        from lumileaf.services.reading_skills import enabled_skills

        try:
            available = enabled_skills(self.library.root)
        except (OSError, ValueError):
            available = {}
        with QSignalBlocker(self.reading_skill):
            self.reading_skill.clear()
            self.reading_skill.addItem("不使用技能", "")
            for key, entry in available.items():
                self.reading_skill.addItem(entry.name, key)
                self.reading_skill.setItemData(self.reading_skill.count() - 1, entry.description,
                                               Qt.ItemDataRole.ToolTipRole)
        for state in self.__dict__.get("_paper_tasks", {}).values():
            if state.get("reading_skill") not in available:
                state.pop("reading_skill", None)
        self.skill_row.setVisible(bool(available))
        self.sync_reading_skill()

    def select_reading_skill(self, index):
        self.paper_runtime()["reading_skill"] = self.reading_skill.itemData(index)

    def sync_reading_skill(self):
        with QSignalBlocker(self.reading_skill):
            key = self.paper_runtime().get("reading_skill", "")
            self.reading_skill.setCurrentIndex(max(0, self.reading_skill.findData(key)))
            self.reading_skill.setEnabled(not self.busy)

    def refresh_analysis(self):
        if not self.paper:
            return
        mode = self.analysis_mode.currentData()
        self.deep_view_bar.setVisible(mode in ("full", "deep"))
        browser_key = mode + "_segments" if mode in ("full", "deep") and self.deep_view == "segments" else mode
        self.summary = self.analysis_browsers[browser_key]
        self.analysis_status.browser = self.summary
        self.analysis_status.set_context((self.paper['id'], mode))
        record = self.paper.get("analyses", {}).get(mode, {})
        saved = record.get("text")
        if mode == "quick" and saved is None: saved = self.paper["summary"]
        draft = self.summary_drafts.get(self.paper["id"]+":"+mode)
        self.analysis_frame.set_active(self.analysis_cancel is not None and draft is not None)
        if mode in ("full", "deep"):
            if isinstance(draft, dict):
                text = draft[self.deep_view]
            elif record.get("report") is not None or record.get("segments_text") is not None:
                text = record.get("report" if self.deep_view == "report" else "segments_text", "")
            elif saved:
                marker = "\n\n---\n\n# 分段精读记录\n\n"
                parts = saved.split(marker, 1)
                text = parts[0] if self.deep_view == "report" else (
                    parts[1] if len(parts) > 1 else "这份旧报告没有单独保存分段记录。")
            else:
                text = "选择全文精读或分段精读后点击“阅读”开始分析。"
        else:
            text = draft or saved or "选择快速阅读后点击“阅读”开始分析。"
        footer = ""
        if not draft and record.get("resume") and not record.get("complete"):
            footer = '<hr><p align="left" style="-qt-block-indent:0;"><a href="lumileaf-analysis:continue">继续阅读</a></p>'
        def prepare_markup(source):
            source = link_analysis_pages(source, self.paper['id'], len(self.doc))
            cards = {}
            if FIGURE_REFERENCE.search(source) or FIGURE_INSERT.search(source):
                if self._figure_index is None:
                    self._figure_index = figure_index(self.doc)
                source, figure_numbers = insert_figure_markers(source, self._figure_index)
                for number in figure_numbers:
                    if number not in self._figure_images:
                        self._figure_images[number] = figure_excerpt(self.doc, self._figure_index[number])
                    page_number = self._figure_index[number][0] + 1
                    href = f'lumileaf-page://open?paper={self.paper["id"]}&page={page_number}'
                    cards[f'PRPAPERFIGURE{number}END'] = (
                        self._figure_images[number],
                        f'原文图 {number} · 第 {page_number} 页页面节选（点击查看原页）', href)
            return source, cards

        streaming_segments = (mode in ('full', 'deep') and self.deep_view == 'segments' and
                              isinstance(draft, dict) and 'segments_stable' in draft)
        if streaming_segments:
            stable = draft['segments_stable']
            cache = getattr(self, '_segment_render_cache', None)
            if cache is None or cache[:2] != (self.paper['id'], stable):
                prepared, cards = prepare_markup(stable)
                cache = (self.paper['id'], stable, prepared, cards)
                self._segment_render_cache = cache
            self.summary.set_streamed_markdown(cache[2], draft['segments_live'],
                                               trusted_figures=cache[3])
        else:
            text, figure_cards = prepare_markup(text)
            self.summary.set_markdown(text, footer_html=footer, reuse=True,
                                      trusted_figures=figure_cards)
        self.analysis_status.restore((self.paper['id'], mode), record.get('request_status'))
        self.analysis_status.render_inline()
        self.analysis_pages.setCurrentWidget(self.summary)

    def scroll_report_to_top(self, view):
        self.select_deep_view(view)
        self.summary.verticalScrollBar().setValue(0)

    def select_deep_view(self, view):
        self.deep_view = view
        for name, control in self.deep_view_buttons.items():
            control.setChecked(name == view)
        self.analysis_outline.hide()
        self.refresh_analysis()

    def show_figure_preview(self, image, label):
        preview = FigurePreview(image, label, self)
        self.figure_preview = preview
        preview.finished.connect(preview.deleteLater)
        preview.show()
        preview.raise_()
        preview.setFocus()

    def show_analysis_outline(self):
        if self.paper:
            self.analysis_outline.show_for(self.outline_button, self.summary)

    def toggle_reading(self):
        if self.analysis_cancel is not None:
            self.toggle_ask()
        elif not self.busy and self.router_cancel is None and self.chat_cancel is None:
            self.analyze()

    def continue_reading(self, url):
        if url.toString() == "lumileaf-analysis:continue":
            self.analyze(resume_reading=True)

    def analyze(self, *, mode=None, resume_reading=False, paper=None, instruction='', previous_report=''):
        paper = paper if paper is not None else self.paper
        if not paper or self.paper_runtime(paper).get('busy'): return
        state = self.paper_runtime(paper)
        state['mode'] = mode or self.analysis_mode.currentData()
        status = self.status_for(paper, 'analysis')
        mode = mode or self.analysis_mode.currentData()
        status.set_context((paper['id'], mode))
        progress_widget, progress_label, progress_bar, progress_state = self.progress_for(paper)
        if self.paper is paper:
            self.analysis_mode.setCurrentIndex(self.analysis_mode.findData(mode))
        record = paper.get('analyses', {}).get(mode, {})
        previous = record.get('text')
        if mode == 'quick' and not previous: previous = paper['summary']
        label = {'quick': '快速阅读', 'full': '全文精读', 'deep': '分段精读'}[mode]
        other_label = '其他阅读模式'
        resume = record.get('resume') if resume_reading and not record.get('complete') else None
        if resume_reading and resume is None:
            return
        if previous and not resume_reading and not record.get('stopped') and not instruction:
            dialog = QMessageBox(self)
            dialog.setWindowTitle(f'重新阅读 · {label}')
            dialog.setTextFormat(Qt.TextFormat.RichText)
            dialog.setText(f'<b>重新阅读《{escape(paper["title"])}》并生成{label}？</b>')
            dialog.setInformativeText(
                f'将重新调用模型，并覆盖这篇论文已有的<b>{label}</b>内容。'
                f'<br><br><b>{other_label}、个人笔记、高亮批注和历史问答均会保留。</b>')
            cancel = dialog.addButton('取消', QMessageBox.ButtonRole.RejectRole)
            regenerate = dialog.addButton('重新阅读', QMessageBox.ButtonRole.AcceptRole)
            dialog.setDefaultButton(cancel)
            dialog.exec()
            if dialog.clickedButton() is not regenerate: return
        config = dict(self.config)
        profile = [config.get('id'), config['model']]
        if resume and resume['profile'][:2] != profile:
            self.error("继续阅读需要原来的模型配置。也可重新发起分析。")
            return
        checkpoint_profile = resume['profile'] if resume else profile
        if resume:
            instruction = resume.get('instruction', '')
            previous_report = resume.get('previous_report', '')
        elif mode == 'deep' and not previous_report:
            full_record = paper.get('analyses', {}).get('full', {})
            if full_record.get('complete'):
                previous_report = full_record.get('report', '')
        skill_id = state.get("reading_skill")
        if resume and resume.get("reading_skill") != skill_id:
            skill_id = None
        skill_prompt = None
        if skill_id:
            from lumileaf.services.reading_skills import reading_prompt
            skill_prompt = bind(reading_prompt, self.library.root, skill_id, instruction or paper["title"])
        pack = get_theme(record['theme_id'] if resume else self.profile_config["theme"])
        try: key = window_module.keyring.get_password(KEYRING_SERVICE, config.get('key_account','api')) or ''
        except Exception as exc: self.error(str(exc)); return
        if self.paper is paper:
            pages = [(i, p.get_text()) for i, p in enumerate(self.doc)]
        else:
            from lumileaf.services.lazy import fitz
            with fitz.open(self.library.pdf_path(paper)) as doc:
                pages = [(i, p.get_text()) for i, p in enumerate(doc)]
        header = f"# {'快速概要' if mode == 'quick' else '精读报告'}\n\n模型：{config['model']}\n\n---\n\n"
        draft_key = paper['id']+':'+mode
        cancel = Event()
        completed = list(resume['completed']) if resume else []
        title = resume['title'] if resume else ""
        partial = resume['partial'] if resume else ""
        active_plan = resume.get('plan') if resume else ('v7' if mode == 'deep' else 'full-v1' if mode == 'full' else 'v5')
        progress_total = 1
        progress_phase = 'segments'
        segment_total = 1
        synthesis_round = 0
        synthesis_total = 1
        progress_scale = max(1200, min(8000, sum(len(text) for _, text in pages) // 8))
        progress_bar.setValue(0)
        progress_label.setText('0%')
        progress_state.setText('等待模型')
        progress_state.setToolTip('')
        state['progress_visible'] = True
        progress_widget.setVisible(self.paper is paper)

        def phase_progress():
            if progress_phase == 'final':
                return 90, 9
            if progress_phase == 'synthesis':
                round_span = 15 * .5 ** synthesis_round
                round_base = 75 + 15 * (1 - .5 ** (synthesis_round - 1))
                done = sum(part['title'].startswith('证据索引补建 ·') for part in completed)
                return round_base + round_span * min(done, synthesis_total) / synthesis_total, round_span / synthesis_total
            done = sum(part['title'].startswith('全文精读 · 第 ') for part in completed)
            return 75 * min(done, segment_total) / segment_total, 75 / segment_total

        def update_progress():
            if mode == 'deep' and active_plan in ('v6', 'v7'):
                value = 99 if any(part['title'] == '生成全文精读总报告' for part in completed) else round(phase_progress()[0])
            else:
                value = round(100 * min(len(completed), progress_total) / progress_total)
            value = min(99, max(progress_bar.value(), value))
            progress_bar.setValue(value)
            progress_label.setText(f'{value}%')

        def update_stream_progress():
            if not partial:
                return
            if mode == 'deep' and active_plan == 'v5':
                report_at = partial.find('# 精读报告')
                segments_at = partial.find('# 分段报告')
                if segments_at >= 0 and report_at > segments_at:
                    count = len(partial) - report_at - len('# 精读报告')
                    value = 50 + round(45 * count / (count + progress_scale))
                    progress_state.setText('精读报告')
                    progress_state.setToolTip('')
                else:
                    count = len(partial) - segments_at if segments_at >= 0 else len(partial)
                    value = round(45 * count / (count + progress_scale))
                    progress_state.setText('分段报告')
                    progress_state.setToolTip('')
            elif mode == 'deep' and active_plan in ('v6', 'v7'):
                base, span = phase_progress()
                count = len(partial)
                value = round(base + .9 * span * count / (count + progress_scale))
            else:
                base = 100 * len(completed) / progress_total
                span = 100 / progress_total
                count = len(partial)
                value = round(base + .9 * span * count / (count + progress_scale))
            value = max(progress_bar.value(), min(99, value))
            if value != progress_bar.value():
                progress_bar.setValue(value)
                progress_label.setText(f'约 {value}%')

        def analysis_text():
            sections = [f"## {part['title']}\n\n" + (
                visible_segment(part['text']) if mode == 'deep' else part['text'])
                for part in completed]
            if title:
                sections.append(f"## {title}\n\n" + (
                    visible_segment(partial) if mode == 'deep' else partial))
            return header + "\n\n".join(sections)

        def deep_draft():
            if active_plan in ('full-v1', 'v3', 'v5'):
                output = partial or (completed[-1]['text'] if completed else '')
                report, segments = split_deep_response(output)
                return {
                    'report': header + (report or '正在读取论文原文…'),
                    'segments': '# 分段报告\n\n' + (segments or ('全文精读直接分析原文，无逐段记录。需要时可选择分段精读。' if mode == 'full' else '模型生成分段报告时将在这里显示。')),
                }
            parts = completed + ([{"title": title, "text": partial}] if title else [])
            segments = [f"## {part['title']}\n\n{visible_segment(part['text'])}" for part in parts
                        if part['title'].startswith('全文精读')]
            reports = [part['text'] for part in parts
                       if part['title'] == '生成全文精读总报告']
            return {
                'report': header + (reports[-1] if reports else '分段分析进行中，完成后生成精读报告。'),
                'segments': '# 分段报告\n\n' + ('\n\n'.join(segments) if segments else '正在读取论文原文…'),
                'segments_stable': '# 分段报告\n\n' + ('\n\n'.join(
                    f"## {part['title']}\n\n{visible_segment(part['text'])}" for part in completed
                    if part['title'].startswith('全文精读'))),
                'segments_live': (f"\n\n## {title}\n\n{visible_segment(partial)}"
                                  if title.startswith('全文精读') else ''),
            }

        def display_draft():
            draft = analysis_text() if mode == 'quick' else deep_draft()
            self.summary_drafts[draft_key] = draft
            if self.paper is paper and self.analysis_mode.currentData() == mode:
                self.refresh_analysis()
        if mode in ('full', 'deep') and self.paper is paper:
            self.select_deep_view('report' if mode == 'full' else 'segments')
        render_timer = self.stream_render_timer(self.summary, display_draft)
        self.summary_drafts[draft_key] = (analysis_text() + '\n\n等待模型响应…'
                                          if mode == 'quick' else deep_draft())
        if self.paper is paper: self.refresh()

        def save_partial(*, stopped=False):
            status = '已停止阅读' if stopped else '阅读未完成'
            deep_parts = deep_draft() if mode in ('full', 'deep') else {}
            paper.setdefault('analyses', {})[mode] = dict(
                text=f'**{status}**\n\n'+analysis_text(), complete=False, stopped=stopped,
                **({'report': deep_parts['report'],
                    'segments_text': deep_parts['segments']} if deep_parts else {}),
                model=config['model'], theme_id=pack.identifier, assistant_name=pack.assistant_name,
                interrupted_at=datetime.now(timezone.utc).isoformat(),
                resume=dict(completed=completed.copy(), title=title, partial=partial,
                            profile=checkpoint_profile, reading_skill=skill_id,
                            plan=active_plan, instruction=instruction, previous_report=previous_report),
            )
            self.library.save(paper)
        def progress(serialized):
            nonlocal title, partial, progress_total, active_plan
            nonlocal progress_phase, segment_total, synthesis_round, synthesis_total
            event = json.loads(serialized)
            if event['kind'] == 'discard_synthesis':
                completed[:] = [part for part in completed
                                if not part['title'].startswith('精读证据整理 ·')]
                if title.startswith('精读证据整理 ·'):
                    title = partial = ''
            elif event['kind'] == 'plan':
                active_plan = event.get('plan', active_plan)
                progress_total = max(1, event['total'])
                segment_total = max(1, event.get('segment_total', progress_total - 1))
                update_progress()
            elif event['kind'] == 'phase':
                progress_phase = event['phase']
                if progress_phase == 'synthesis':
                    synthesis_round = max(1, event['round'])
                    synthesis_total = max(1, event['total'])
                    progress_state.setText('整理证据')
                else:
                    progress_state.setText('生成报告')
                progress_state.setToolTip('')
                update_progress()
            elif event['kind'] == 'fallback':
                active_plan = 'v4'
                title = partial = ''
                progress_bar.setValue(0)
                progress_label.setText('0%')
                progress_state.setText('切换分段')
                progress_state.setToolTip('')
            elif event['kind'] == 'section':
                title, partial = event['title'], event['prefix']
                status.stage(title)
                stage = title.rsplit(' · ', 1)[-1]
                progress_state.setText(
                    progress_state.fontMetrics().elidedText(
                        stage, Qt.TextElideMode.ElideRight, progress_state.width()))
                progress_state.setToolTip(stage)
            elif event['kind'] == 'text':
                status.received(event['text'])
                partial += event['text']
                update_stream_progress()
            elif event['kind'] == 'model_call':
                status.model_call(event['title'], event['seconds'], event['usage'])
            elif event['kind'] == 'checkpoint':
                completed.append({"title": event['title'], "text": event['text']})
                title = partial = ""
                update_progress()
                save_partial()
            if not render_timer.isActive(): render_timer.start()

        def cleanup(*, keep_progress=False):
            render_timer.stop(); render_timer.deleteLater()
            state['analysis_cancel'] = None
            if self.paper is paper:
                self.analysis_frame.set_active(False)
                self.reset_send_button()
            if not keep_progress:
                state['progress_visible'] = False
                progress_widget.hide()
            self.summary_drafts.pop(draft_key, None)

        def done(result):
            saved = False
            try:
                text = header+'分析范围：'+result['scope']+'\n\n'+result['text']
                paper.setdefault('analyses', {})[mode] = dict(
                    text=text, complete=True, model=config['model'], segments=result['segments'],
                    instruction=instruction, based_on_full_report=bool(previous_report),
                    **({'report': header+'分析范围：'+result['scope']+'\n\n'+result['report'],
                        'segments_text': '# 分段报告\n\n'+result['segments_text'],
                        'evidence_index': result.get('evidence_index')} if mode in ('full', 'deep') else {}),
                    theme_id=pack.identifier, assistant_name=pack.assistant_name,
                )
                if mode == 'quick': paper['summary'] = text
                self.library.save(paper)
                saved = True
            finally:
                cleanup(keep_progress=saved and self.paper is paper)
            if self.paper is paper:
                progress_bar.setValue(100)
                progress_label.setText('100%')
                progress_state.setText('已完成')
                progress_state.setToolTip('')
                self.statusBar().clearMessage()
            if self.paper is paper: self.refresh()

        def failed(error):
            cleanup()
            if completed or title: save_partial()
            if self.paper is paper: self.refresh()

        def stopped():
            cleanup()
            save_partial(stopped=True)
            if self.paper is paper: self.refresh()

        state['analysis_cancel'] = cancel
        if self.paper is paper:
            self.analysis_frame.set_active(True)
            self.set_send_button_running()
        if not self.task(
            lambda emit: window_module.run_analysis(
                pages, config, key, mode, window_module.complete, emit, theme=pack.identifier,
                cancel=cancel, resume=resume, instruction=instruction, previous_report=previous_report,
                skill_prompt=skill_prompt),
            done, progress, failed, request_status=status, request_label=label,
            cancel=cancel, on_stop=stopped, paper=paper,
        ):
            state['analysis_cancel'] = None
            if self.paper is paper:
                self.analysis_frame.set_active(False)
                self.reset_send_button()
            progress_widget.hide()
        elif self.paper is paper:
            self.statusBar().clearMessage()
