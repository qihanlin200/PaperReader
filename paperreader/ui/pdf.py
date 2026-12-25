from paperreader.services.lazy import fitz
from paperreader.services.pdf_raster import rasterize_page_data, rasterize_pdf_file
from paperreader.ui.selection import column_words, paragraph_words, selection_flow, without_page_folios
from paperreader.services.themes import get_theme
from paperreader.ui.theme import current_theme, theme_color
from paperreader.ui.work_rail import menu_symbol_icon
from PySide6.QtCore import Qt, QRect, QRectF, QPoint, QPointF, Signal, QEvent, QElapsedTimer, QEventLoop, QObject
from PySide6.QtGui import QPixmap, QImage, QPainter, QColor, QPen
from PySide6.QtWidgets import QApplication, QLabel, QMenu
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path


PINCH_ZOOM_GAIN = 1.5


_raster_pool = None


def raster_pool():
    global _raster_pool
    if _raster_pool is None:
        _raster_pool = ProcessPoolExecutor(max_workers=1, mp_context=get_context('spawn'))
    return _raster_pool


class RasterBridge(QObject):
    finished = Signal(object)


class PageView(QLabel):
    action = Signal(str, str, list)

    def __init__(self):
        super().__init__()
        self.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.setCursor(Qt.CursorShape.IBeamCursor)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self.click_selection = None
        self.double_click_timer = QElapsedTimer()
        self.double_click_pos = QPoint()
        self.double_click_word = None
        self.anchor = None
        self.endpoint = None
        self.page = None
        self.scale = 1.3
        self.start = None
        self.selection = QRect()
        self.marks = []
        self.words = []
        self.words_ready = False
        self.character_rects = None
        self.select_all_columns = False
        self.caret = None
        self.citation_rects = []
        self.bitmap = None
        self.render_scale = None
        self.fast_preview = False

    def display(self, page, marks, paper_colors=None):
        if paper_colors is None:
            theme = get_theme(current_theme())
            paper_colors = theme.pdf_paper, theme.pdf_ink
        samples, width, height, stride, density = rasterize_page_data(
            page, self.scale, self.devicePixelRatioF(), *paper_colors)
        image = QImage(samples, width, height, stride, QImage.Format.Format_RGB888).copy()
        self.display_image(page, marks, image, density)

    def display_image(self, page, marks, image, density):
        if page is not self.page:
            self.character_rects = None
            self.caret = None
        self.page, self.marks = page, marks
        if not self.words_ready:
            self.words = page.get_text("words", sort=True)
            self.words_ready = True
            self.column_cache = None
        self.selection = QRect()
        self.click_selection = None
        self.anchor = self.endpoint = None
        self.column_cache = None
        bitmap = QPixmap.fromImage(image)
        bitmap.setDevicePixelRatio(density)
        super().clear()
        self.bitmap = bitmap
        self.render_scale = self.scale
        self.fast_preview = False
        self.setFixedSize(ceil(page.rect.width*self.scale), ceil(page.rect.height*self.scale))
        self.update()

    def clear(self):
        self.bitmap = None
        self.fast_preview = False
        self.marks = []
        self.click_selection = None
        self.caret = None
        self.double_click_timer.invalidate()
        super().clear()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            point = event.position().toPoint()
            if self.select_paragraph_on_third_click(point):
                self.caret = None
                event.accept()
                return
            self.caret = self.caret_at(point)
            self.click_selection = None
            self.start = point
            self.anchor = self.endpoint = point if self.caret is not None else None
            self.selection = QRect()
            self.update()
            event.accept()
        else:
            self.double_click_timer.invalidate()
            event.ignore()

    def mouseDoubleClickEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self.page is None:
            event.ignore(); return
        point = event.position().toPoint()
        if self.select_paragraph_on_third_click(point):
            event.accept()
            return
        self.start = None
        self.caret = None
        self.click_selection = None
        self.anchor = self.endpoint = None
        pdf_point = fitz.Point(event.position().x()/self.scale, event.position().y()/self.scale)
        pdf_point *= self.page.derotation_matrix
        for index, word in enumerate(self.words):
            if fitz.Rect(word[:4]).contains(pdf_point):
                self.click_selection = (word[4], [list(word[:4])])
                self.double_click_pos = point
                self.double_click_word = index
                self.double_click_timer.start()
                break
        self.update()
        event.accept()

    def select_paragraph_on_third_click(self, point):
        if not self.double_click_timer.isValid():
            return False
        elapsed = self.double_click_timer.elapsed()
        self.double_click_timer.invalidate()
        hints = QApplication.styleHints()
        delta = point - self.double_click_pos
        if (self.click_selection is None or elapsed > hints.mouseDoubleClickInterval()
                or max(abs(delta.x()), abs(delta.y())) > hints.mouseDoubleClickDistance()):
            return False
        word = self.words[self.double_click_word]
        rect = fitz.Rect(word[:4])
        anchor = (rect.tl + rect.br) / 2
        words = column_words(self.words, anchor, self.page.cropbox.width, self.page.cropbox.height)
        self.click_selection = self.selected_text(paragraph_words(words, word))
        self.update()
        return True

    def mouseMoveEvent(self, event):
        if self.start is not None:
            self.endpoint = event.position().toPoint()
            if self.endpoint != self.start:
                self.caret = None
            self.selection = QRect(self.start, self.endpoint).normalized()
            self.update()
            event.accept()
        else:
            event.ignore()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.start is not None:
            # Release may be the only endpoint event delivered on a quick trackpad drag.
            self.endpoint = event.position().toPoint()
            self.selection = QRect(self.start, self.endpoint).normalized()
            self.start = None
            self.update()
            event.accept()
        else:
            event.ignore()

    def caret_at(self, position):
        if self.page is None or not self.words:
            return None
        point = fitz.Point(position.x() / self.scale, position.y() / self.scale)
        point *= self.page.derotation_matrix
        if not any(fitz.Rect(word[:4]).contains(point) for word in self.words):
            return None
        if self.character_rects is None:
            self.character_rects = [fitz.Rect(char['bbox'])
                                    for block in self.page.get_text('rawdict', flags=fitz.TEXTFLAGS_WORDS)['blocks']
                                    if 'lines' in block
                                    for line in block['lines']
                                    for span in line['spans']
                                    for char in span['chars']]
        for rect in self.character_rects:
            if rect.contains(point):
                x = rect.x0 if point.x < (rect.x0 + rect.x1) / 2 else rect.x1
                rotation = self.page.rotation_matrix
                return (fitz.Point(x, rect.y0) * rotation,
                        fitz.Point(x, rect.y1) * rotation)
        return None

    def selected(self):
        if self.page is not None and self.click_selection is not None:
            return self.click_selection
        if self.page is None or self.anchor is None or self.endpoint is None:
            return "", []
        if not self.words:
            return "", []
        cache_key = (self.anchor.x(), self.anchor.y(), self.scale, self.select_all_columns)
        cached = getattr(self, 'column_cache', None)
        if cached is None or cached[0] != cache_key:
            # Use the same extraction flags as get_text("words") so embedded
            # images do not shift the block ids used to look up line directions.
            blocks = self.page.get_text("rawdict", flags=fitz.TEXTFLAGS_WORDS)["blocks"]
            lines = {(block["number"], i): line for block in blocks
                     for i, line in enumerate(block.get("lines", []))}
            directions = {key: line["dir"] for key, line in lines.items()}
            point = None
            if 0 <= self.anchor.y() <= self.height():
                point = fitz.Point(self.anchor.x()/self.scale, self.anchor.y()/self.scale) * self.page.derotation_matrix
            words, vertical = selection_flow(self.words, directions, point)
            if self.select_all_columns:
                words = without_page_folios(words, self.page.cropbox.width, self.page.cropbox.height)
            elif not vertical and point is not None:
                words = column_words(words, point, self.page.cropbox.width, self.page.cropbox.height)
            self.column_cache = (cache_key, directions, self.selection_units(words, lines))
        _, directions, units = self.column_cache
        if not units:
            return "", []

        def boundary(position):
            if position.y() < 0:
                return 0
            if position.y() > self.height():
                return len(units)
            point = fitz.Point(position.x() / self.scale, position.y() / self.scale)
            point *= self.page.derotation_matrix
            def distance(unit):
                rect = unit[1]
                dx = max(rect.x0 - point.x, 0, point.x - rect.x1)
                dy = max(rect.y0 - point.y, 0, point.y - rect.y1)
                return dx * dx + dy * dy
            index = min(range(len(units)), key=lambda i: distance(units[i]))
            rect = units[index][1]
            dx, dy = directions.get(units[index][2], (1, 0))
            # Measure the half-character boundary along the line's reading axis.
            offset = (point.x - (rect.x0 + rect.x1) / 2) * dx + (point.y - (rect.y0 + rect.y1) / 2) * dy
            return index + (offset >= 0)

        first, last = sorted((boundary(self.anchor), boundary(self.endpoint)))
        if first == last:
            return "", []
        chosen = units[first:last]
        fragments = []
        rects = []
        previous_line = previous_word = None
        for char, rect, line, word_id in chosen:
            if previous_line is not None and line != previous_line:
                fragments.append("\n")
            elif previous_word is not None and word_id != previous_word:
                fragments.append(" ")
            fragments.append(char)
            if rects and line == previous_line:
                old = rects[-1]
                rects[-1] = [min(old[0], rect.x0), min(old[1], rect.y0),
                             max(old[2], rect.x1), max(old[3], rect.y1)]
            else:
                rects.append([rect.x0, rect.y0, rect.x1, rect.y1])
            previous_line, previous_word = line, word_id
        return "".join(fragments), rects

    def selection_units(self, words, lines):
        """Order the PDF's actual character boxes by the existing column-aware word order."""
        units = []
        for word_id, word in enumerate(words):
            x0, y0, x1, y1, text, block_id, line_id, _ = word
            line = (block_id, line_id)
            spans = lines.get(line, {}).get("spans", ())
            chars = (char for span in spans for char in span["chars"])
            selected = []
            for char in chars:
                rect = fitz.Rect(char['bbox'])
                centre = (rect.tl + rect.br) / 2
                if x0 - .5 <= centre.x <= x1 + .5 and y0 - .5 <= centre.y <= y1 + .5 \
                        and not char['c'].isspace():
                    selected.append((char['c'], rect, line, word_id))
            if not selected:
                width = (x1 - x0) / max(1, len(text))
                selected = [(char, fitz.Rect(x0 + index * width, y0,
                                            x0 + (index + 1) * width, y1), line, word_id)
                            for index, char in enumerate(text)]
            units.extend(selected)
        return units

    @staticmethod
    def selected_text(selected):
        lines = []
        previous = None
        for word in selected:
            line = (word[5], word[6])
            if lines and line == previous:
                lines[-1] += " " + word[4]
            else:
                lines.append(word[4])
            previous = line
        return "\n".join(lines), [list(w[:4]) for w in selected]

    def contextMenuEvent(self, event):
        self.show_context_menu(event.pos(), event.globalPos())
        event.accept()

    def show_context_menu(self, position, global_position):
        text, rects = self.selected()
        # Attach to the window so the PDF page's white surface style cannot
        # override the application's themed menu colors.
        menu = QMenu(self.window())
        menu.setObjectName("PdfSelectionMenu")
        hit_rects = rects
        if not hit_rects and self.page is not None:
            point = fitz.Point(position.x()/self.scale, position.y()/self.scale) * self.page.derotation_matrix
            hit_rects = [r for mark in self.marks for r in mark["rects"] if fitz.Rect(r).contains(point)]
        overlapping = [mark for mark in self.marks if any(fitz.Rect(a).intersects(fitz.Rect(b)) for a in hit_rects for b in mark["rects"])]
        icons = ("copy", "translate", "question", "highlight", "clipboard")
        for index, name in enumerate(("复制", "翻译所选内容", "针对所选内容提问", "高亮", "添加批注")):
            if index == 3:
                menu.addSeparator()
            menu.addAction(menu_symbol_icon(icons[index], size=18), name).setEnabled(bool(text))
        quick = menu.addAction(menu_symbol_icon("edit", size=18), "快速批注")
        quick.setEnabled(self.page is not None)
        menu.addSeparator()
        menu.addAction(menu_symbol_icon("eraser", size=18), "取消高亮").setEnabled(
            any(mark.get("highlight", True) for mark in overlapping))
        menu.addAction(menu_symbol_icon("trash", size=18), "删除批注").setEnabled(
            any(mark.get("comment") for mark in overlapping))
        rects = hit_rects
        chosen = menu.exec(global_position)
        if chosen:
            if chosen is quick and not text:
                point = fitz.Point(position.x()/self.scale, position.y()/self.scale)
                point *= self.page.derotation_matrix
                word = next((word for word in self.words if fitz.Rect(word[:4]).contains(point)), None)
                if word:
                    rects = [list(word[:4])]
                    text = word[4]
                else:
                    rects = [[point.x-2, point.y-2, point.x+2, point.y+2]]
            self.action.emit(chosen.text(), text, rects)

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        if self.bitmap is not None:
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, not self.fast_preview)
            painter.drawPixmap(QRectF(self.rect()), self.bitmap, QRectF(self.bitmap.rect()))
        painter.setPen(Qt.PenStyle.NoPen)
        def draw_rect(rect):
            r = fitz.Rect(rect) * self.page.rotation_matrix if self.page is not None else fitz.Rect(rect)
            painter.drawRect(QRect(int(r.x0*self.scale), int(r.y0*self.scale),
                                   max(1, int(r.width*self.scale)), max(1, int(r.height*self.scale))))
        painter.setBrush(QColor(255, 215, 0, 85))
        for mark in self.marks:
            if mark.get("highlight", True):
                for rect in mark["rects"]: draw_rect(rect)
        if self.page is not None:
            painter.setBrush(QColor(26, 190, 155, 100))
            for rect in self.citation_rects:
                draw_rect(rect)
        painter.setBrush(QColor(60, 140, 255, 90))
        _, rects = self.selected()
        for rect in rects: draw_rect(rect)
        if self.caret is not None:
            painter.setPen(QPen(QColor(theme_color('#66ddda')), 1.5))
            start, end = self.caret
            painter.drawLine(QPointF(start.x * self.scale, start.y * self.scale),
                             QPointF(end.x * self.scale, end.y * self.scale))


from bisect import bisect_right
from math import ceil
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QScrollArea, QWidget, QVBoxLayout, QHBoxLayout, QProgressBar


class ContinuousPDF(QScrollArea):
    action = Signal(int, str, str, list)
    pageChanged = Signal(int)
    zoomChanged = Signal(float)
    manualZoomChanged = Signal(float)
    autoFitChanged = Signal(bool)

    def contextMenuEvent(self, event):
        if self.pages:
            page = self.pages[max(0, self.current)]
            page.show_context_menu(page.mapFromGlobal(event.globalPos()), event.globalPos())
            event.accept()

    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.verticalScrollBar().setSingleStep(45)
        self.doc = None
        self.scale = 1.3
        self.auto_fit_width = True
        self.columns = 1
        self.follow_theme = True
        self.pages = []
        self.offsets = []
        self.marks = []
        self.current = -1
        self.cross_selection = None
        self.cross_pages = set()
        self.cross_dragging = False
        self.selection_drag_viewport_pos = None
        self.selection_scroll_timer = QTimer(self)
        self.selection_scroll_timer.setInterval(35)
        self.selection_scroll_timer.timeout.connect(self.scroll_selection_drag)
        self.citation_page = None
        self.queue = []
        self.render_timer = QTimer(self)
        self.render_timer.setSingleShot(True)
        self.render_timer.timeout.connect(self.render_next)
        self.render_generation = 0
        self.render_job = None
        self.render_bridge = RasterBridge(self)
        self.render_bridge.finished.connect(self.apply_render_result)
        self.verticalScrollBar().valueChanged.connect(self.scrolled)
        self.viewport().installEventFilter(self)
        self.fit_width_timer = QTimer(self)
        self.fit_width_timer.setSingleShot(True)
        self.fit_width_timer.setInterval(60)
        self.fit_width_timer.timeout.connect(self.fit_width)
        self.viewport().grabGesture(Qt.GestureType.PinchGesture)
        self.gesture_active = False
        self.pinch_source = None
        self.settle_timer = QTimer(self)
        self.settle_timer.setSingleShot(True); self.settle_timer.setInterval(180)
        self.settle_timer.timeout.connect(self.finish_zoom_preview)
        self.resizing_pages = False
        self.loading_active = False
        self._building_document = False
        self.loading_panel = QWidget(self.viewport())
        self.loading_panel.setObjectName('PdfLoadingPanel')
        self.loading_panel.setFixedWidth(280)
        self.loading_panel.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        loading_layout = QVBoxLayout(self.loading_panel)
        loading_layout.setContentsMargins(14, 11, 14, 11)
        loading_layout.setSpacing(6)
        self.loading_label = QLabel('正在打开论文…')
        self.loading_progress = QProgressBar()
        self.loading_progress.setFixedHeight(8)
        self.loading_progress.setTextVisible(False)
        loading_layout.addWidget(self.loading_label)
        loading_layout.addWidget(self.loading_progress)
        self.loading_panel.hide()

    def position_loading_panel(self):
        self.loading_panel.move(max(0, (self.viewport().width() - self.loading_panel.width()) // 2), 16)

    def begin_loading(self):
        self.loading_active = True
        self.loading_label.setText('正在打开论文…')
        self.loading_progress.setRange(0, 0)
        self.loading_panel.setStyleSheet(
            'QWidget#PdfLoadingPanel {'
            f'background: {theme_color("#101824")}; border: 1px solid {theme_color("#355665")};'
            'border-radius: 9px; }'
            f'QLabel {{ color: {theme_color("#e4ebf5")}; border: none; }}'
            f'QProgressBar {{ background: {theme_color("#213243")}; border: none; border-radius: 4px; }}'
            f'QProgressBar::chunk {{ background: {theme_color("#66ddda")}; border-radius: 4px; }}'
        )
        self.position_loading_panel()
        self.loading_panel.show()
        self.loading_panel.raise_()
        QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)

    def end_loading(self):
        self.loading_active = False
        self._building_document = False
        self.loading_panel.hide()

    def finish_loading_if_idle(self):
        if self.loading_active and not self._building_document and not self.queue and self.render_job is None:
            self.end_loading()

    def clear_document(self):
        self.clear_cross_selection()
        self.end_loading()
        self.render_timer.stop(); self.settle_timer.stop(); self.fit_width_timer.stop()
        self.render_generation += 1
        self.queue = []; self.gesture_active = False; self.pinch_source = None
        self.pages = []; self.offsets = []; self.current = -1; self.doc = None; self.marks = []
        self.citation_page = None
        self.setWidget(QWidget())

    def load(self, doc, page=0):
        self.clear_cross_selection()
        if not self.loading_active:
            self.begin_loading()
        self._building_document = True
        if doc is not self.doc:
            self.settle_timer.stop(); self.gesture_active = False; self.pinch_source = None
        self.render_timer.stop(); self.queue = []
        self.render_generation += 1
        self.doc = doc; self.pages = []; self.offsets = []; self.current = -1
        self.citation_page = None
        container = QWidget(); container.installEventFilter(self); layout = QVBoxLayout(container)
        layout.setContentsMargins(12, 12, 12, 12); layout.setSpacing(16)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        total = len(doc)
        self.loading_label.setText(f'正在准备页面 · 0/{total}')
        self.loading_progress.setRange(0, max(1, total))
        for index in range(total):
            view = PageView(); view.scale = self.scale
            view.installEventFilter(self)
            size = doc[index].rect
            view.base_size = (size.width, size.height)
            view.setFixedSize(ceil(size.width*self.scale), ceil(size.height*self.scale))
            view.setStyleSheet('background: white; color: #666;')
            view.setText(f'第 {index+1} 页 · 加载中…')
            view.action.connect(lambda action, text, rects, i=index: self.action.emit(i, action, text, rects))
            self.pages.append(view)
            if (index + 1) % 12 == 0 or index + 1 == total:
                self.loading_label.setText(f'正在准备页面 · {index + 1}/{total}')
                self.loading_progress.setValue(index + 1)
                QApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
        self.setWidget(container)
        self.layout_pages()
        if self.auto_fit_width:
            self.fit_width(page)
        self._building_document = False
        self.jump(page)
        self.scrolled()
        self.loading_label.setText('正在渲染可见页面…')
        self.loading_progress.setRange(0, 0)
        self.finish_loading_if_idle()

    def layout_pages(self):
        container = self.widget()
        layout = container.layout()
        while layout.count():
            row = layout.takeAt(0).layout()
            while row.count():
                row.takeAt(0)
        for start in range(0, len(self.pages), self.columns):
            row = QHBoxLayout()
            row.setSpacing(16)
            row.addStretch()
            for page in self.pages[start:start + self.columns]:
                row.addWidget(page, alignment=Qt.AlignmentFlag.AlignTop)
            row.addStretch()
            layout.addLayout(row)
        self.update_page_offsets()

    def update_page_offsets(self):
        y = 12
        self.offsets = []
        for start in range(0, len(self.pages), self.columns):
            row = self.pages[start:start + self.columns]
            self.offsets.extend([y] * len(row))
            y += max(page.height() for page in row) + 16
        self.widget().setMinimumHeight(y - 4)
        self.widget().layout().activate()

    def set_columns(self, columns, page):
        if self.columns == columns:
            return
        self.clear_cross_selection()
        self.columns = columns
        self.resizing_pages = True
        self.layout_pages()
        self.resizing_pages = False
        self.jump(page)

    def jump(self, page):
        if not self.pages: return
        page = max(0, min(len(self.pages)-1, page))
        # Initial fit and explicit navigation need a first image immediately.
        # Only defer a zoom redraw when there is a preview to keep on screen.
        if self.pages[page].bitmap is None and not self.gesture_active:
            self.settle_timer.stop()
        self.verticalScrollBar().setValue(self.offsets[page])
        self.scrolled()

    def clear_citation(self):
        if self.citation_page is not None:
            previous = self.pages[self.citation_page]
            previous.citation_rects = []
            previous.update()
            self.citation_page = None

    def show_citation(self, page, rects):
        self.clear_citation()
        self.citation_page = page
        view = self.pages[page]
        view.citation_rects = rects
        view.update()
        if not rects:
            self.jump(page)
            return
        pdf_page = self.doc[page]
        first = fitz.Rect(rects[0]) * pdf_page.rotation_matrix
        x = view.x() + round((first.x0 + first.x1) * self.scale / 2)
        y = self.offsets[page] + round(first.y0 * self.scale)
        horizontal = self.horizontalScrollBar()
        if not horizontal.value() <= x < horizontal.value() + self.viewport().width():
            horizontal.setValue(x - self.viewport().width() // 2)
        self.verticalScrollBar().setValue(y - self.viewport().height() // 4)
        self.scrolled()

    def scrolled(self):
        if not self.pages or self.resizing_pages or self._building_document: return
        top = self.verticalScrollBar().value()
        index = max(0, min(len(self.pages)-1, bisect_right(self.offsets, top+40)-1))
        index -= index % self.columns
        if index != self.current:
            self.current = index; self.pageChanged.emit(index)
        end = min(len(self.pages)-1, bisect_right(self.offsets, top+self.viewport().height()))
        wanted = set(range(max(0, index-1), min(len(self.pages), end+2)))
        if self.settle_timer.isActive(): return
        self.queue = [i for i in sorted(wanted, key=lambda i: abs(i-index))
                      if self.pages[i].page is None or self.pages[i].render_scale != self.scale]
        # Keep only visible pages and neighbours as raster images.
        for i, view in enumerate(self.pages):
            if i not in wanted and view.page is not None:
                if i in self.cross_pages:
                    view.bitmap = None
                    view.render_scale = None
                    view.fast_preview = False
                else:
                    view.clear(); view.page = None; view.selection = QRect()
                    view.anchor = view.endpoint = None
                view.setText(f'第 {i+1} 页')
        if self.queue and not self.render_timer.isActive(): self.render_timer.start(0)

    def render_next(self):
        if not self.queue or self.doc is None or self.settle_timer.isActive() or self.render_job is not None: return
        index = self.queue.pop(0)
        view = self.pages[index]
        path = getattr(self.doc, 'name', '')
        if view.bitmap is not None and path and Path(path).is_file():
            paper_color, ink_color = self.pdf_colors()
            future = raster_pool().submit(rasterize_pdf_file, path, index, self.scale,
                                          view.devicePixelRatioF(), paper_color, ink_color)
            self.render_job = future
            bridge = self.render_bridge
            generation, scale = self.render_generation, self.scale
            def finished(result):
                try: bridge.finished.emit((generation, index, scale, result))
                except RuntimeError: pass  # Window closed before the process finished.
            future.add_done_callback(finished)
            return
        anchor, endpoint, click_selection = view.anchor, view.endpoint, view.click_selection
        view.display(self.doc[index], [m for m in self.marks if m['page'] == index], self.pdf_colors())
        view.anchor, view.endpoint, view.click_selection = anchor, endpoint, click_selection
        if self.queue: self.render_timer.start(0)
        else: self.finish_loading_if_idle()

    def apply_render_result(self, result):
        generation, index, scale, future = result
        self.render_job = None
        if (self.doc is not None and generation == self.render_generation
                and scale == self.scale and index < len(self.pages)
                and self.page_is_visible(index)):
            try:
                samples, width, height, stride, density = future.result()
            except Exception:
                pass  # Retain the scaled preview if background rendering fails.
            else:
                image = QImage(samples, width, height, stride, QImage.Format.Format_RGB888).copy()
                view = self.pages[index]
                anchor, endpoint, click_selection = view.anchor, view.endpoint, view.click_selection
                view.display_image(self.doc[index], [m for m in self.marks if m['page'] == index],
                                   image, density)
                view.anchor, view.endpoint, view.click_selection = anchor, endpoint, click_selection
        if self.queue and not self.settle_timer.isActive(): self.render_timer.start(0)
        else: self.finish_loading_if_idle()

    def page_is_visible(self, index):
        top = self.verticalScrollBar().value()
        first = max(0, bisect_right(self.offsets, top+40)-1)
        last = min(len(self.pages)-1, bisect_right(self.offsets, top+self.viewport().height()))
        return max(0, first-1) <= index <= min(len(self.pages)-1, last+1)

    def refresh_theme(self):
        if self.follow_theme:
            self.refresh_pdf_colors()

    def pdf_colors(self):
        if not self.follow_theme:
            return "#ffffff", "#000000"
        theme = get_theme(current_theme())
        return theme.pdf_paper, theme.pdf_ink

    def set_follow_theme(self, enabled):
        enabled = bool(enabled)
        if enabled == self.follow_theme:
            return
        self.follow_theme = enabled
        self.refresh_pdf_colors()

    def refresh_pdf_colors(self):
        self.render_generation += 1
        for view in self.pages:
            view.render_scale = None
        self.scrolled()

    def set_marks(self, marks):
        self.marks = marks
        for index, view in enumerate(self.pages):
            if view.page is not None:
                view.marks = [m for m in marks if m['page'] == index]
                view.update()

    def finish_zoom_preview(self):
        self.gesture_active = False; self.pinch_source = None
        for view in self.pages:
            if view.fast_preview and view.render_scale == self.scale:
                view.fast_preview = False
                view.update()
        self.scrolled()

    def end_zoom_gesture(self):
        self.gesture_active = False; self.pinch_source = None
        if self.settle_timer.isActive():
            self.settle_timer.start(90)

    def clear_cross_selection(self):
        self.selection_scroll_timer.stop()
        for index in self.cross_pages:
            if index < len(self.pages):
                view = self.pages[index]
                view.anchor = view.endpoint = None
                view.select_all_columns = False
                view.update()
        self.cross_selection = None
        self.cross_pages = set()
        self.cross_dragging = False
        self.selection_drag_viewport_pos = None

    def page_at_content(self, point):
        def distance(view):
            rect = view.geometry()
            dx = max(rect.left() - point.x(), 0, point.x() - rect.right())
            dy = max(rect.top() - point.y(), 0, point.y() - rect.bottom())
            return dx * dx + dy * dy
        return min(range(len(self.pages)), key=lambda i: distance(self.pages[i]))

    def ensure_selection_page(self, index):
        view = self.pages[index]
        if view.page is None:
            view.page = self.doc[index]
            view.words = view.page.get_text('words', sort=True)
            view.words_ready = True
            view.column_cache = None
        return view

    def update_cross_selection(self, content_point):
        if not self.cross_selection or not self.pages:
            return
        anchor_index, anchor_point, _, _ = self.cross_selection
        endpoint_index = self.page_at_content(content_point)
        endpoint_view = self.pages[endpoint_index]
        endpoint_point = endpoint_view.mapFrom(self.widget(), content_point)
        self.cross_selection = (anchor_index, anchor_point, endpoint_index, endpoint_point)
        current = set(range(min(anchor_index, endpoint_index), max(anchor_index, endpoint_index) + 1))
        if anchor_index == endpoint_index:
            current = set()
        for index in self.cross_pages - current:
            view = self.pages[index]
            view.anchor = view.endpoint = None
            view.select_all_columns = False
            view.update()
        self.cross_pages = current
        if not current:
            view = self.ensure_selection_page(anchor_index)
            view.anchor, view.endpoint = anchor_point, endpoint_point
            view.select_all_columns = False
            view.update()
            return
        downward = endpoint_index > anchor_index
        for index in current:
            view = self.ensure_selection_page(index)
            top = QPoint(0, -2)
            bottom = QPoint(0, view.height() + 2)
            if index == anchor_index:
                view.anchor = anchor_point
                view.endpoint = bottom if downward else top
            elif index == endpoint_index:
                view.anchor = top if downward else bottom
                view.endpoint = endpoint_point
            else:
                view.anchor, view.endpoint = top, bottom
            view.click_selection = None
            view.select_all_columns = True
            view.update()

    def cross_selection_payload(self):
        if not self.cross_selection or not self.cross_pages:
            return []
        return [(index, *self.ensure_selection_page(index).selected())
                for index in sorted(self.cross_pages)]

    def scroll_selection_drag(self):
        position = self.selection_drag_viewport_pos
        if not self.cross_dragging or position is None:
            self.selection_scroll_timer.stop()
            return
        edge = 36
        direction = -1 if position.y() < edge else 1 if position.y() > self.viewport().height() - edge else 0
        if not direction:
            self.selection_scroll_timer.stop()
            return
        bar = self.verticalScrollBar()
        previous = bar.value()
        bar.setValue(previous + direction * 28)
        if bar.value() == previous:
            self.selection_scroll_timer.stop()
            return
        self.update_cross_selection(self.widget().mapFrom(self.viewport(), position))

    def eventFilter(self, watched, event):
        if isinstance(watched, PageView) and watched in self.pages:
            kind = event.type()
            if kind == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                self.clear_cross_selection()
                if watched.page is not None:
                    point = event.position().toPoint()
                    if watched.caret_at(point) is not None:
                        index = self.pages.index(watched)
                        self.cross_selection = (index, point, index, point)
                        self.cross_dragging = True
            elif kind == QEvent.Type.MouseMove and self.cross_dragging and self.cross_selection:
                if watched is self.pages[self.cross_selection[0]]:
                    content_point = watched.mapTo(self.widget(), event.position().toPoint())
                    self.update_cross_selection(content_point)
                    position = self.widget().mapTo(self.viewport(), content_point)
                    self.selection_drag_viewport_pos = position
                    if position.y() < 36 or position.y() > self.viewport().height() - 36:
                        self.selection_scroll_timer.start()
                    else:
                        self.selection_scroll_timer.stop()
                    if self.cross_pages:
                        event.accept()
                        return True
            elif kind == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton \
                    and self.cross_dragging and self.cross_selection:
                content_point = watched.mapTo(self.widget(), event.position().toPoint())
                self.update_cross_selection(content_point)
                self.cross_dragging = False
                self.selection_scroll_timer.stop()
                if self.cross_pages:
                    self.pages[self.cross_selection[0]].start = None
                    event.accept()
                    return True
        if watched is self.viewport() and event.type() == QEvent.Type.Resize:
            self.schedule_fit_width()
        if event.type() == QEvent.Type.DevicePixelRatioChange and isinstance(watched, PageView) and watched.page is not None:
            anchor, endpoint, click_selection = watched.anchor, watched.endpoint, watched.click_selection
            watched.display(watched.page, watched.marks, self.pdf_colors())
            watched.anchor, watched.endpoint, watched.click_selection = anchor, endpoint, click_selection
        if event.type() == QEvent.Type.NativeGesture:
            kind = event.gestureType()
            if kind == Qt.NativeGestureType.ZoomNativeGesture:
                if abs(event.value()) > .00001 and self.pinch_source in (None, 'native'):
                    self.pinch_source = 'native'
                    anchor = self.viewport().mapFromGlobal(event.globalPosition().toPoint())
                    self.gesture_active = True
                    self.zoom(max(.1, 1.0 + event.value()) ** PINCH_ZOOM_GAIN, anchor)
                event.accept(); return True
            if kind == Qt.NativeGestureType.BeginNativeGesture:
                self.gesture_active = True
                event.accept(); return True
            if kind == Qt.NativeGestureType.EndNativeGesture:
                self.end_zoom_gesture()
                event.accept(); return True
        if event.type() == QEvent.Type.Wheel and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            pixel_delta = event.pixelDelta().y()
            delta = pixel_delta or event.angleDelta().y()
            if delta and self.pinch_source in (None, 'wheel'):
                self.pinch_source = 'wheel'
                gain = PINCH_ZOOM_GAIN if pixel_delta or self.gesture_active else 1.0
                self.zoom(2 ** (delta*gain/480),
                          self.viewport().mapFromGlobal(event.globalPosition().toPoint()))
            event.accept(); return True
        if event.type() == QEvent.Type.Gesture:
            pinch = event.gesture(Qt.GestureType.PinchGesture)
            if pinch:
                # macOS may deliver Qt pinch, native magnification, or Ctrl+wheel.
                # Use whichever produces the first zoom update for this gesture.
                previous = pinch.lastScaleFactor()
                factor = pinch.scaleFactor()/previous if previous else 1.0
                if abs(factor-1.0) > .00001 and self.pinch_source in (None, 'qt'):
                    self.pinch_source = 'qt'
                    self.gesture_active = True
                    self.zoom(factor ** PINCH_ZOOM_GAIN, pinch.centerPoint().toPoint())
                if self.pinch_source == 'qt' and pinch.state() in (
                        Qt.GestureState.GestureFinished, Qt.GestureState.GestureCanceled):
                    self.end_zoom_gesture()
                event.accept(); return True
        return super().eventFilter(watched, event)

    def set_auto_fit_width(self, enabled):
        enabled = bool(enabled)
        if enabled == self.auto_fit_width:
            return
        self.auto_fit_width = enabled
        self.autoFitChanged.emit(enabled)
        if enabled:
            self.fit_width()
        else:
            self.fit_width_timer.stop()

    def schedule_fit_width(self):
        if self.auto_fit_width and self.doc is not None:
            self.fit_width_timer.start()

    def fit_width(self, page=None):
        # Reserve scrollbar space even when it is currently hidden. Otherwise a
        # page near the viewport height can repeatedly show/hide the scrollbar.
        viewport_width = min(self.viewport().width(), self.width() - 2 * self.frameWidth()
                             - self.verticalScrollBar().sizeHint().width())
        if not self.pages or viewport_width < 80:
            return
        first = max(0, min(len(self.pages) - 1, self.current if page is None else page))
        first -= first % self.columns
        widths = [self.pages[i].base_size[0]
                  for i in range(first, min(first + self.columns, len(self.pages)))]
        available = viewport_width - 28 - 16 * (len(widths) - 1)
        target = max(.5 / self.columns, min(4, available / sum(widths)))
        self.zoom(target / self.scale, manual=False)

    def zoom(self, factor, anchor=None, *, manual=True):
        if self.doc is None: return
        if manual:
            self.set_auto_fit_width(False)
        new_scale = max(.5 / self.columns, min(4, self.scale*factor))
        if abs(new_scale-self.scale) < .0001: return
        if anchor is None: anchor = self.viewport().rect().center()
        # Keep the PDF point under the gesture centre stationary in both axes.
        content_point = self.widget().mapFrom(self.viewport(), anchor)
        index = max(0, min(len(self.pages)-1, bisect_right(self.offsets, content_point.y())-1))
        first = index - index % self.columns
        index = min(range(first, min(first + self.columns, len(self.pages))),
                    key=lambda i: abs(self.pages[i].geometry().center().x() - content_point.x()))
        view = self.pages[index]
        fraction_y = (content_point.y()-self.offsets[index]) / max(1, view.height())
        fraction_x = (content_point.x()-view.x()) / max(1, view.width())
        self.render_timer.stop()
        self.render_generation += 1
        self.settle_timer.start(500 if self.gesture_active else 180)
        self.resizing_pages = True
        ratio = new_scale/self.scale
        self.scale = new_scale
        self.zoomChanged.emit(new_scale)
        if manual:
            self.manualZoomChanged.emit(new_scale)
        for page_view in self.pages:
            page_view.scale = new_scale
            width, height = page_view.base_size
            page_view.setFixedSize(ceil(width*new_scale), ceil(height*new_scale))
            if page_view.bitmap is not None: page_view.fast_preview = True
            if page_view.anchor is not None: page_view.anchor = page_view.anchor*ratio
            if page_view.endpoint is not None: page_view.endpoint = page_view.endpoint*ratio
            page_view.update()
        self.update_page_offsets()
        view = self.pages[index]
        self.verticalScrollBar().setValue(self.offsets[index] + int(fraction_y*view.height()) - anchor.y())
        self.horizontalScrollBar().setValue(view.x() + int(fraction_x*view.width()) - anchor.x())
        self.resizing_pages = False
        self.scrolled()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'loading_panel'): self.position_loading_panel()
        if hasattr(self, 'fit_width_timer'): self.schedule_fit_width()
        self.scrolled()
