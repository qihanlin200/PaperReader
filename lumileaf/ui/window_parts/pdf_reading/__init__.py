"""Pdf Reading behavior for the main window."""
from lumileaf.services.lazy import fitz
from PySide6.QtCore import QTimer, QUrlQuery
from PySide6.QtWidgets import QLineEdit, QWidget
from PySide6.QtCore import Qt
from lumileaf.ui.work_rail import menu_symbol_icon
from lumileaf.services.sessions import ensure_sessions

class PdfReadingMixin:
    def open_research_paper(self, identifier, page=None, rects=()):
        try:
            path = self.library.pdf_path({"id": identifier})
            with fitz.open(path) as document:
                if document.needs_pass or not len(document) or (page is not None and not 0 <= page < len(document)):
                    raise ValueError("原文不可用")
            if not any(paper["id"] == identifier for paper in self.library.list_metadata()):
                raise ValueError("论文已移出资料库")
        except (OSError, RuntimeError, ValueError):
            self.error("引用的原文或页码已不可用。")
            return
        self.show_reader()
        if not self.paper or self.paper["id"] != identifier:
            self.reload(identifier)
        if page is not None and self.paper and self.paper["id"] == identifier:
            if self.pdf_window is not None:
                self.pdf_window.show()
                self.pdf_window.raise_()
            elif self.reading_splitter.sizes()[0] == 0:
                self.reading_splitter.toggle(0)
            self.view.show_citation(page, rects)

    def pdf_number_input(self, name, width, apply):
        field = QLineEdit()
        field.setObjectName("PdfNumberInput")
        field.setAccessibleName(name)
        field.setToolTip(f"输入{name}，按回车应用")
        field.setAlignment(Qt.AlignmentFlag.AlignCenter)
        field.setFixedWidth(width)
        field.setMaxLength(12)
        field.returnPressed.connect(apply)
        return field

    def update_pdf_page_counter(self):
        total = len(self.doc) if self.paper and self.doc is not None else 0
        self.pdf_page_input.setEnabled(bool(total))
        self.zoom_label.setEnabled(bool(total))
        self.pdf_popout_button.setEnabled(bool(total))
        self.pdf_page_input.setText(str(self.page + 1) if total else "")
        self.page_label.setText(f"/ {total}" if total else "/ —")

    def apply_pdf_page(self):
        if self.doc is not None and len(self.doc):
            try:
                page = int(self.pdf_page_input.text())
            except ValueError:
                page = self.page + 1
            self.view.jump(max(0, min(page - 1, len(self.doc) - 1)))
        self.update_pdf_page_counter()
        self.pdf_page_input.selectAll()

    def apply_pdf_zoom(self):
        try:
            percent = float(self.zoom_label.text().strip().rstrip("%％"))
        except ValueError:
            percent = 0
        if self.doc is not None and 0 < percent < float("inf"):
            self.zoom(percent / 100 / self.view.scale)
        self.zoom_label.setText(f"{self.view.scale:.0%}")
        self.zoom_label.selectAll()

    def reading_page_changed(self, page):
        if not self.paper: return
        self.page = page; self.paper["page"] = page
        self.update_pdf_page_counter()
        self.position_timer.start()

    def pdf_action(self, page, action, text, rects):
        # Selection can be on a partially visible page, distinct from the top page.
        selected = self.view.cross_selection_payload()
        if selected and any(index == page for index, _, _ in selected):
            text = '\n\n'.join(part for _, part, _ in selected if part)
            page_rects = [(index, shapes) for index, _, shapes in selected if shapes]
            if page_rects:
                self.selection_action(action, text, page_rects[0][1], page=page_rects[0][0],
                                      page_rects=page_rects,
                                      page_texts={index: part for index, part, _ in selected})
                return
        self.selection_action(action, text, rects, page=page)

    def turn(self, delta):
        if self.doc: self.view.jump(self.page + delta * self.view.columns)

    def zoom(self, factor):
        self.view.zoom(factor)

    def toggle_pdf_popout(self):
        if self.pdf_window is None:
            self.popout_pdf()
        else:
            self.dock_pdf()

    def popout_pdf(self):
        if self.doc is None or self.pdf_window is not None:
            return
        from lumileaf.ui.pdf_window import PDFWindow
        self.pdf_dock_state = (self.view.scale, self.view.auto_fit_width)
        panel = self.pdf_reader_panel
        self.pdf_placeholder = QWidget()
        self.reading_splitter.replaceWidget(0, self.pdf_placeholder)
        self.pdf_placeholder.hide()
        window = self.pdf_window = PDFWindow(self)
        window.setWindowTitle(self.reader_paper_title.full_text or "LumiLeaf · PDF")
        window.setCentralWidget(panel)
        window.show()
        panel.show()
        self.set_view_mode(2)
        self.sync_pdf_window_controls()
        window.raise_()
        window.activateWindow()

    def dock_pdf(self, *, restore_mode=True):
        window = self.pdf_window
        if window is None:
            return
        panel = window.takeCentralWidget()
        self.pdf_window = None
        self.pdf_fullscreen_state = None
        self.reading_splitter.replaceWidget(0, panel)
        panel.show()
        self.pdf_placeholder.deleteLater()
        self.pdf_placeholder = None
        window.hide()
        window.deleteLater()
        self.view.set_columns(1, self.page)
        scale, auto_fit = self.pdf_dock_state
        self.view.set_auto_fit_width(auto_fit)
        if restore_mode:
            self.set_view_mode(3)
            self.raise_()
            self.activateWindow()
        if auto_fit:
            QTimer.singleShot(0, self.view.fit_width)
        else:
            self.view.zoom(scale / self.view.scale, manual=False)
        self.sync_pdf_window_controls()

    def sync_pdf_window_controls(self):
        floating = self.pdf_window is not None
        maximized = floating and self.pdf_window.isMaximized()
        self.pdf_fullscreen_state = True if maximized else None
        self.pdf_fullscreen_button.setIcon(menu_symbol_icon(
            "contract" if maximized else "expand", size=18))
        self.pdf_fullscreen_button.setToolTip("还原原文窗口" if maximized else "独立窗口全屏")
        self.pdf_fullscreen_button.setAccessibleName("还原原文窗口" if maximized else "PDF 全屏")
        self.pdf_popout_button.setIcon(menu_symbol_icon(
            "window-dock" if floating else "window-popout", size=18))
        for columns, control in self.pdf_layout_buttons.items():
            control.setChecked(columns == self.view.columns)
            control.setVisible(floating)
        self.pdf_popout_button.setAccessibleName("收起原文窗口" if floating else "弹出原文窗口")
        self.pdf_popout_button.setToolTip("收起并恢复三栏布局" if floating else "在独立窗口中阅读 PDF")

    def toggle_pdf_fullscreen(self):
        if self.doc is None:
            return
        if self.pdf_window is not None and self.pdf_window.isMaximized():
            self.pdf_window.showNormal()
            self.sync_pdf_window_controls()
            return
        self.popout_pdf()
        self.view.set_auto_fit_width(False)
        self.pdf_window.showMaximized()
        self.sync_pdf_window_controls()
        QTimer.singleShot(0, self.set_fullscreen_pdf_zoom)

    def remember_fullscreen_pdf_zoom(self, scale):
        if self.paper and self.pdf_window is not None:
            self.paper["fullscreen_pdf_scale"] = scale
            self.position_timer.start()

    def set_fullscreen_pdf_zoom(self):
        if self.pdf_fullscreen_state is not None and self.paper:
            scale = self.paper.get("fullscreen_pdf_scale", 1.5)
            if not isinstance(scale, (int, float)) or not .5 <= scale <= 4:
                scale = 1.5
            self.view.zoom(scale / self.view.scale, manual=False)

    def set_pdf_columns(self, columns):
        self.view.set_columns(columns, self.page)
        for number, control in self.pdf_layout_buttons.items():
            control.setChecked(number == columns)
        if self.view.auto_fit_width:
            self.fit_width()

    def fit_width(self):
        self.view.fit_width()

    def open_analysis_page(self, url):
        if url.scheme() not in ("lumileaf-page", "paperreader-page") or url.host() != "open" or not self.paper or not self.doc:
            return
        query = QUrlQuery(url)
        if query.queryItemValue("paper") != self.paper["id"]:
            return
        try:
            page = int(query.queryItemValue("page"))
        except ValueError:
            return
        if not 1 <= page <= len(self.doc):
            return
        if self.reading_splitter.sizes()[0] == 0:
            self.reading_splitter.toggle(0)
        self.view.show_citation(page - 1, ())
        self.statusBar().showMessage(f"已跳转到原文第 {page} 页", 3000)

    def open_citation(self, url):
        if url.scheme() not in ("lumileaf-cite", "paperreader-cite") or url.host() != "open" or not self.paper or not self.doc:
            return
        query = QUrlQuery(url)
        session = ensure_sessions(self.paper)
        if query.queryItemValue("session") != session["id"]:
            return
        try:
            index = int(query.queryItemValue("message"))
        except ValueError:
            return
        entries = session["messages"]
        if 0 <= index < len(entries) and entries[index]["role"] == "assistant":
            sources = entries[index].get("citations", {})
        elif index == len(entries) + 1 and self.paper["id"] in self.chat_drafts:
            sources = self.chat_drafts[self.paper["id"]][3]
        else:
            return
        source = sources.get(query.queryItemValue("source"))
        if source and 0 <= source["page"] < len(self.doc):
            if self.pdf_window is not None:
                self.pdf_window.show()
                self.pdf_window.raise_()
            elif self.reading_splitter.sizes()[0] == 0:
                self.reading_splitter.toggle(0)
            self.view.show_citation(source["page"], source["rects"])
