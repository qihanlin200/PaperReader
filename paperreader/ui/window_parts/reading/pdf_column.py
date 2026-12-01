from PySide6.QtCore import QSize, QTimer
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QSizePolicy
from PySide6.QtCore import Qt

from paperreader.ui.pdf import ContinuousPDF
from paperreader.ui.work_rail import menu_symbol_icon


class ElidedLabel(QLabel):
    """Keep the full paper title available while fitting the reader header."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.full_text = ""
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def set_full_text(self, text):
        self.full_text = text
        self.setToolTip(text)
        self.update_elision()

    def update_elision(self):
        self.setText(self.fontMetrics().elidedText(self.full_text, Qt.TextElideMode.ElideRight,
                                                   max(0, self.contentsRect().width())))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_elision()


class PdfColumnMixin:
    def build_pdf_column(self, button, header):
        reader = QWidget(); reader.setObjectName("ReaderPanel")
        reader.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        rl = QVBoxLayout(reader); rl.setContentsMargins(0, 0, 0, 0); rl.setSpacing(0)
        self.pdf_reader_panel = reader
        self.pdf_window = None
        self.pdf_placeholder = None
        head, reader_head = header("原文预览")
        self.pdf_header = head
        self.reader_title_divider = QLabel("·"); self.reader_title_divider.setObjectName("ReaderTitleDivider")
        self.reader_title_divider.hide(); reader_head.insertWidget(1, self.reader_title_divider)
        self.reader_paper_title = ElidedLabel(); self.reader_paper_title.setObjectName("ReaderPaperTitle")
        reader_head.insertWidget(2, self.reader_paper_title, 1)
        rl.addWidget(head)
        nav_widget = QWidget(); nav = QHBoxLayout(nav_widget); nav.setContentsMargins(10, 6, 10, 6); nav.setSpacing(5)
        nav.addWidget(button("‹", lambda: self.turn(-1), "NavButton"))
        page_counter = QWidget()
        page_counter.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        page_counter_layout = QHBoxLayout(page_counter)
        page_counter_layout.setContentsMargins(0, 0, 0, 0)
        page_counter_layout.setSpacing(4)
        self.pdf_page_input = self.pdf_number_input("当前页码", 42, self.apply_pdf_page)
        self.pdf_page_input.setPlaceholderText("—")
        self.pdf_page_input.setEnabled(False)
        page_counter_layout.addWidget(self.pdf_page_input)
        self.page_label = QLabel("/ —")
        self.page_label.setObjectName("Muted")
        page_counter_layout.addWidget(self.page_label)
        nav.addWidget(page_counter)
        nav.addWidget(button("›", lambda: self.turn(1), "NavButton"))
        self.pdf_nav = nav_widget
        nav.addStretch()
        self.pdf_layout_buttons = {}
        for columns in (1, 2, 3):
            control = button("", lambda checked=False, n=columns: self.set_pdf_columns(n), "PdfLayoutButton")
            control.setToolTip(f"显示 {columns} 页")
            control.setAccessibleName(f"显示 {columns} 页")
            control.setIconSize(QSize(20, 20))
            control.setCheckable(True)
            control.hide()
            nav.addWidget(control)
            self.pdf_layout_buttons[columns] = control
        self.pdf_fullscreen_button = button("", self.toggle_pdf_fullscreen, "NavButton")
        self.pdf_fullscreen_button.setToolTip("PDF 全屏")
        self.pdf_fullscreen_button.setAccessibleName("PDF 全屏")
        self.pdf_fullscreen_button.setEnabled(False)
        reader_head.addWidget(self.pdf_fullscreen_button)
        self.pdf_popout_button = button("", self.toggle_pdf_popout, "NavButton")
        self.pdf_popout_button.setIcon(menu_symbol_icon("window-popout", size=18))
        self.pdf_popout_button.setIconSize(QSize(18, 18))
        self.pdf_popout_button.setAccessibleName("弹出原文窗口")
        self.pdf_popout_button.setToolTip("在独立窗口中阅读 PDF")
        self.pdf_popout_button.setEnabled(False)
        reader_head.addWidget(self.pdf_popout_button)
        self.pdf_color_button = button(
            "黑白色",
            lambda: self.change_pdf_follow_theme(not self.view.follow_theme),
            "NavButton",
        )
        self.pdf_color_button.setEnabled(False)
        self.pdf_color_button.setToolTip("切换 PDF 背景配色")
        nav.insertWidget(3, self.pdf_color_button)
        self.pdf_calibrate_button = button(
            "校准", lambda checked: self.view.set_auto_fit_width(checked), "NavButton")
        self.pdf_calibrate_button.setCheckable(True)
        self.pdf_calibrate_button.setChecked(True)
        self.pdf_calibrate_button.setToolTip("自动按预览窗口宽度缩放 PDF；手动缩放后关闭")
        nav.addWidget(self.pdf_calibrate_button)
        nav.addWidget(button("−", lambda: self.zoom(.85), "NavButton"))
        self.zoom_label = self.pdf_number_input("缩放百分比", 70, self.apply_pdf_zoom)
        self.zoom_label.setText("130%")
        self.zoom_label.setEnabled(False)
        nav.addWidget(self.zoom_label)
        nav.addWidget(button("＋", lambda: self.zoom(1.18), "NavButton")); rl.addWidget(nav_widget)
        self.view = ContinuousPDF()
        self.view.action.connect(self.pdf_action)
        self.view.pageChanged.connect(self.reading_page_changed)
        self.view.manualZoomChanged.connect(self.remember_fullscreen_pdf_zoom)
        self.view.zoomChanged.connect(lambda scale: self.zoom_label.setText(f"{scale:.0%}"))
        self.view.autoFitChanged.connect(self.pdf_calibrate_button.setChecked)
        self.pdf_reader_layout = rl
        self.pdf_fullscreen_state = None
        rl.addWidget(self.view, 1)
        self.reading_splitter.addWidget(reader)
        return reader

    def set_reader_title(self, title):
        self.reader_paper_title.set_full_text(title)
        self.reader_title_divider.setVisible(bool(title))
        if self.pdf_window is not None:
            self.pdf_window.setWindowTitle(title or "PaperReader · PDF")
            if title and self.pdf_fullscreen_state is not None:
                QTimer.singleShot(0, self.set_fullscreen_pdf_zoom)
