"""Display one private, self-contained report and export that exact document."""
from pathlib import Path

from PySide6.QtCore import QMarginsF, QTemporaryDir, QTimer, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QColor, QPageLayout, QPageSize
from PySide6.QtWidgets import QLabel, QStackedWidget
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from shiboken6 import isValid

from lumileaf.research_agent.storage import atomic_write


class _ReportPage(QWebEnginePage):
    def __init__(self, path, parent):
        super().__init__(parent)
        self.source = QUrl.fromLocalFile(str(path))
        for attr in ("LocalContentCanAccessFileUrls", "LocalContentCanAccessRemoteUrls",
                     "JavascriptCanOpenWindows", "AllowRunningInsecureContent", "LocalStorageEnabled"):
            self.settings().setAttribute(getattr(QWebEngineSettings.WebAttribute, attr), False)
        self.settings().setAttribute(QWebEngineSettings.WebAttribute.PrintElementBackgrounds, True)

    def acceptNavigationRequest(self, url, kind, main_frame):
        target = QUrl(url)
        target.setFragment(None)
        return main_frame and target == self.source

    def createWindow(self, kind):
        return None


class ReportPreview(QStackedWidget):
    citation = Signal(int)
    exported = Signal(str, object)
    rendered = Signal(str)

    def __init__(self, background):
        super().__init__()
        # setHtml() cannot load a report containing the multi-MB offline Mermaid bundle.
        self.directory = QTemporaryDir()
        if not self.directory.isValid():
            raise OSError(self.directory.errorString())
        self.path = Path(self.directory.filePath("report.html"))
        self.status = QLabel("正在生成报告排版与图表…")
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.addWidget(self.status)
        self.web = QWebEngineView()
        self.web.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.web.setAcceptDrops(False)
        self.web.setMinimumSize(0, 0)
        page = _ReportPage(self.path, self.web)
        page.setBackgroundColor(QColor(background))
        self.web.setPage(page)
        self.addWidget(self.web)
        self.web.loadFinished.connect(self._loaded)
        self.web.urlChanged.connect(self._location)
        self.web.renderProcessTerminated.connect(lambda *_: self._failed("报告显示进程已退出，请重新打开报告。"))
        self.tools = []
        self.ready = False
        self.failure = ""
        self.pending = None
        self.printing = False
        self.poll = QTimer(self)
        self.poll.setInterval(60)
        self.poll.setSingleShot(True)
        self.poll.timeout.connect(self._check)

    @Slot(str, object)
    def built(self, kind, result):
        if kind == "error":
            self._failed(result)
            return
        self.tools = list(result[1:])
        # The loading label stays on top until the report is ready. Allow the
        # offscreen Chromium page to lay out SVG and resolve pending fonts.
        self.web.page().setVisible(True)
        self.web.load(self.web.page().source)

    def _location(self, url):
        fragment = url.fragment()
        if fragment.startswith("e") and fragment[1:].isdigit():
            self.citation.emit(int(fragment[1:]))

    def _failed(self, reason):
        self.poll.stop()
        self.ready = False
        self.failure = reason
        self.status.setText(reason)
        self.setCurrentWidget(self.status)
        if self.pending or self.printing:
            self.pending = None
            self.printing = False
            self.exported.emit("error", reason)

    def _loaded(self, ok):
        if not ok:
            self._failed("无法打开本地报告，请重新打开报告。")
            return
        self.attempts = 0
        self._check()

    def _check(self):
        self.attempts += 1
        self.web.page().runJavaScript(
            "window.lumileafReady ? String(document.querySelectorAll('.figure svg').length) : ''",
            self._drawn)

    def _drawn(self, diagrams):
        if not isValid(self) or self.failure:
            return
        if not diagrams:
            if self.attempts < 500:
                self.poll.start()
            else:
                self._failed("报告图表渲染超时，请重新打开报告。")
            return
        if diagrams == "0" and "Mermaid" in self.tools:
            self.tools.remove("Mermaid")
            self.tools.append("时序图或流程图未能绘制，已保留源文")
        self.ready = True
        self.setCurrentWidget(self.web)
        self.web.page().setVisible(self.web.isVisible())
        self.rendered.emit(" · ".join(self.tools) or "内置排版")
        if self.pending:
            path, self.pending = self.pending, None
            self.export(path)

    @property
    def exporting(self):
        return bool(self.pending or self.printing)

    def export(self, path):
        if self.failure:
            self.exported.emit("error", self.failure)
        elif self.exporting:
            self.exported.emit("error", "正在导出，请等待本次导出完成。")
        elif not self.ready:
            self.pending = path
        elif path.suffix.lower() == ".pdf":
            self.printing = True
            layout = QPageLayout(QPageSize(QPageSize.PageSizeId.A4), QPageLayout.Orientation.Portrait,
                                 QMarginsF(14, 15, 14, 15), QPageLayout.Unit.Millimeter)
            self.web.page().printToPdf(lambda data: self._save(path, bytes(data)), layout)
        else:
            self._save(path)

    def _save(self, path, pdf=None):
        if not isValid(self):
            return
        self.printing = False
        try:
            if pdf is not None and not pdf.startswith(b"%PDF-"):
                raise ValueError("未能生成 PDF。")
            atomic_write(path, (pdf if pdf is not None else self.path.read_bytes(),))
        except (OSError, ValueError) as exc:
            self.exported.emit("error", f"报告导出失败\n{path}\n{exc}")
            return
        self.exported.emit("done", (path, *self.tools))
