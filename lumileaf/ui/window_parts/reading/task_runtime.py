"""Paper-scoped model tasks and UI state; Qt callbacks stay on the UI thread."""
from PySide6.QtWidgets import QWidget, QHBoxLayout, QLabel, QProgressBar
from PySide6.QtCore import Qt
from lumileaf.ui.request_status import RequestStatus


class PaperTaskRuntimeMixin:
    def paper_runtime(self, paper=None):
        paper = self.paper if paper is None else paper
        identifier = paper['id'] if paper else None
        states = self.__dict__.setdefault('_paper_tasks', {})
        state = states.setdefault(identifier, {})
        if paper is not None:
            state.setdefault('paper', paper)
        return state

    @property
    def busy(self):
        return self.paper_runtime().get('busy', False)

    @busy.setter
    def busy(self, value):
        self.paper_runtime()['busy'] = value

    def _cancel_property(name):
        def get(self): return self.paper_runtime().get(name)
        def set(self, value): self.paper_runtime()[name] = value
        return property(get, set)

    analysis_cancel = _cancel_property('analysis_cancel')
    chat_cancel = _cancel_property('chat_cancel')
    router_cancel = _cancel_property('router_cancel')

    def status_for(self, paper, kind):
        state = self.paper_runtime(paper)
        key = kind + '_status'
        if key not in state:
            status = RequestStatus(self)
            status.setProperty("paperScoped", True)
            if kind == 'chat':
                status.render_status = lambda context: self.render_chat_status(context) if self.paper is paper else None
                status.finished.connect(self.save_chat_request_status)
            else:
                status.finished.connect(self.save_analysis_request_status)
            state[key] = status
        return state[key]

    @property
    def analysis_status(self):
        return self.status_for(self.paper, 'analysis')

    @analysis_status.setter
    def analysis_status(self, value):
        self.paper_runtime()['analysis_status'] = value

    @property
    def chat_status(self):
        return self.status_for(self.paper, 'chat')

    @chat_status.setter
    def chat_status(self, value):
        self.paper_runtime()['chat_status'] = value

    def progress_for(self, paper):
        state = self.paper_runtime(paper)
        if 'progress' not in state:
            widget = QWidget(); widget.setFixedSize(292, 18)
            row = QHBoxLayout(widget); row.setContentsMargins(4, 0, 8, 0); row.setSpacing(6)
            label = QLabel('0%'); label.setFixedWidth(46)
            label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            bar = QProgressBar(); bar.setRange(0, 100); bar.setValue(0)
            bar.setTextVisible(False); bar.setFixedSize(120, 10)
            stage = QLabel('等待模型'); stage.setFixedWidth(100)
            for control, name in ((label, 'AnalysisProgressLabel'), (bar, 'AnalysisProgress'), (stage, 'AnalysisProgressState')):
                control.setObjectName(name); row.addWidget(control)
            self.statusBar().insertWidget(0, widget); widget.hide()
            state['progress'] = widget, label, bar, stage
        return state['progress']

    def sync_paper_task_ui(self):
        for identifier, state in self.__dict__.get('_paper_tasks', {}).items():
            current = self.paper is not None and identifier == self.paper['id']
            if 'progress' in state:
                state['progress'][0].setVisible(current and state.get('progress_visible', False))
            for kind in ('analysis', 'chat'):
                status = state.get(kind + '_status')
                if status is not None:
                    status.browser = (self.summary if kind == 'analysis' else self.chat) if current else None
        if self.paper:
            progress = self.progress_for(self.paper)
            self.analysis_progress_widget, self.analysis_progress_label, self.analysis_progress_bar, self.analysis_progress_state = progress
            self.analysis_status.browser = self.summary
            self.chat_status.browser = self.chat
        self.model_selector.setEnabled(not self.busy)
        self.sync_reading_skill()
        if self.busy:
            self.set_send_button_running()
        else:
            self.reset_send_button()
        self.analysis_frame.set_active(self.analysis_cancel is not None)
        state = self.paper_runtime()
        if not self.busy and state.get('error'):
            self.statusBar().showMessage('该论文任务失败，可重试：' + state['error'])
