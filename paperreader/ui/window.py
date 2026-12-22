from PySide6.QtCore import Qt, QThreadPool
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QHBoxLayout, QInputDialog, QLabel, QMainWindow,
    QMessageBox, QPushButton, QStackedWidget, QVBoxLayout, QWidget,
)

from paperreader.services.lazy import keyring
from paperreader.services.library import Library
from paperreader.services.network import complete
from paperreader.services.analysis import run_analysis
from paperreader.services.profiles import active_profile, normalize_profiles
from paperreader.services.themes import get_theme
from paperreader.logger import get_logger
from paperreader.ui.reading_home import ContentButton
from paperreader.ui.splitter import PaneSplitter
from paperreader.ui.theme import ThemeHeader, WorkspaceBackground, apply_theme
from paperreader.ui.typography import valid_font, valid_size
from paperreader.ui.work_rail import WorkRailButton
from paperreader.ui.window_parts.papers import PapersMixin
from paperreader.ui.window_parts.pdf_reading import PdfReadingMixin
from paperreader.ui.window_parts.followup import FollowupMixin
from paperreader.ui.window_parts.sessions_notes import SessionsNotesMixin
from paperreader.ui.window_parts.themes import ThemesMixin
from paperreader.ui.window_parts.reading import ReadingPageMixin
from paperreader.ui.window_parts.research import ResearchPageMixin
from paperreader.ui.window_parts.skills import SkillsPageMixin
from paperreader.ui.window_parts.settings import SettingsPageMixin

log = get_logger(__name__)


class Window(
    ReadingPageMixin, ResearchPageMixin, SkillsPageMixin, SettingsPageMixin,
    PapersMixin, PdfReadingMixin, FollowupMixin, SessionsNotesMixin, ThemesMixin,
    QMainWindow,
):
    def __init__(self, library=None):
        super().__init__()
        self.library = library if library is not None else Library()
        saved_config = self.library.config()
        self.profile_config = normalize_profiles(saved_config)
        self.profile_config["theme"] = get_theme(saved_config.get("theme")).identifier
        from paperreader.research_agent.search import SEARCH_ENGINES
        engine = saved_config.get("brightdata_engine", "bing")
        self.profile_config["brightdata_engine"] = engine if engine in SEARCH_ENGINES else "bing"
        self.profile_config["font_family"] = valid_font(saved_config.get("font_family"))
        self.profile_config["font_size"] = valid_size(saved_config.get("font_size"))
        apply_theme(self.profile_config["theme"], self.profile_config["font_family"],
                    self.profile_config["font_size"])
        self.setWindowIcon(QApplication.instance().windowIcon())
        self.config = active_profile(self.profile_config)
        self.paper = None; self.doc = None; self.page = 0; self.quote = ""; self.busy = False
        self.passage_index = None
        self.quote_passage = None
        self.analysis_cancel = None
        self.chat_cancel = None
        self.router_cancel = None
        self.pool = QThreadPool.globalInstance()
        self.summary_drafts = {}
        self.chat_drafts = {}
        self.collapsed_groups = set()
        self.search_collapsed_groups = set()
        self.setWindowTitle("PaperReader · 读起来不烧心"); self.resize(1500, 920)
        root = WorkspaceBackground(); self.setCentralWidget(root)
        layout = QVBoxLayout(root); layout.setContentsMargins(0, 0, 0, 0); layout.setSpacing(0)

        def button(text, fn, style="Quiet"):
            widget = QPushButton(text); widget.setObjectName(style); widget.clicked.connect(fn)
            return widget

        def header(title, caption=""):
            widget = QWidget(); widget.setObjectName("PanelHeader"); widget.setFixedHeight(49)
            row = QHBoxLayout(widget); row.setContentsMargins(14, 0, 14, 0)
            label = QLabel(title); label.setObjectName("PanelTitle"); row.addWidget(label)
            row.addStretch()
            if caption:
                sub = QLabel(caption); sub.setObjectName("AccentLabel"); row.addWidget(sub)
            return widget, row

        top = ThemeHeader(); self.top_bar = top
        bar = QHBoxLayout(top); bar.setContentsMargins(18, 8, 16, 8); bar.setSpacing(12)
        brand = ContentButton(); brand.setObjectName("BrandMark")
        brand.setAccessibleName("返回阅读首页")
        brand.clicked.connect(self.show_reading_home)
        brand_row = QHBoxLayout(brand); brand_row.setContentsMargins(0, 0, 0, 0); brand_row.setSpacing(7)
        self.brand_icon = QLabel(); self.brand_icon.setFixedSize(24, 24)
        brand_row.addWidget(self.brand_icon)
        brand_label = QLabel("PaperReader"); brand_label.setObjectName("BrandLabel")
        brand_row.addWidget(brand_label)
        for child in (self.brand_icon, brand_label):
            child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        bar.addWidget(brand)
        bar.addStretch()
        layout.addWidget(top)
        body = QWidget(); body.setObjectName("MainBody")
        body_row = QHBoxLayout(body); body_row.setContentsMargins(0, 0, 0, 0); body_row.setSpacing(0)
        rail = QWidget(); rail.setObjectName("WorkRail"); rail.setFixedWidth(48)
        rail_layout = QVBoxLayout(rail); rail_layout.setContentsMargins(5, 16, 5, 12); rail_layout.setSpacing(10)
        self.library_rail_button = WorkRailButton("library", "收起论文列表；再次点击展开")
        self.library_rail_button.clicked.connect(self.toggle_library)
        self.library_rail_button.set_active(True)
        rail_layout.addWidget(self.library_rail_button)
        self.research_rail_button = WorkRailButton("research", "研究模式")
        self.research_rail_button.clicked.connect(self.toggle_research)
        rail_layout.addWidget(self.research_rail_button)
        self.skills_rail_button = WorkRailButton("skills", "能力库")
        self.skills_rail_button.clicked.connect(self.toggle_skills)
        rail_layout.addWidget(self.skills_rail_button)
        self.research_workspace = None
        self.skill_library = None
        self.settings_page = None
        rail_layout.addStretch()
        self.settings_rail_button = WorkRailButton("settings", "系统设置")
        self.settings_rail_button.clicked.connect(self.settings)
        rail_layout.addWidget(self.settings_rail_button)
        self.work_rail = rail
        body_row.addWidget(rail)
        split = PaneSplitter(); self.splitter = split
        self.reading_content = QStackedWidget()
        self.reading_splitter = PaneSplitter()
        self.reading_content.addWidget(self.reading_splitter)
        self.workspace_stack = QStackedWidget()
        self.workspace_stack.addWidget(split)
        self.workspace_stack.currentChanged.connect(self.sync_workspace_rail)
        body_row.addWidget(self.workspace_stack, 1)
        layout.addWidget(body, 1)
        split.splitterMoved.connect(self.sync_library_rail)
        split.paneToggled.connect(self.sync_library_rail)
        self.build_reading_page(button, header)

    def sync_workspace_rail(self):
        current = self.workspace_stack.currentWidget()
        self.research_rail_button.set_active(current is self.research_workspace)
        self.skills_rail_button.set_active(current is self.skill_library)
        self.settings_rail_button.set_active(current is self.settings_page)
        if current is self.splitter:
            self.sync_library_rail()
        else:
            self.library_rail_button.set_active(False)
            self.library_rail_button.setToolTip("返回论文阅读")

    def error(self, text):
        log.warning("界面操作失败：{}", text)
        QMessageBox.warning(self, "操作失败", text)

    def closeEvent(self, event):
        if self.research_workspace and self.research_workspace.active:
            self.research_workspace.stop_run()
            self.statusBar().showMessage("正在保存研究检查点，请稍后退出。")
            event.ignore()
            return
        if any(state.get("busy") for state in self.__dict__.get("_paper_tasks", {}).values()):
            self.error("后台任务仍在运行，请等待结束后退出。"); event.ignore(); return
        if self.research_workspace:
            for limit in self.research_workspace.full_map_pending.values():
                limit.stop.set()
            self.research_workspace.clear_pdf()
            if self.research_workspace.pdf_downloader is not None:
                self.research_workspace.pdf_downloader.shutdown()
        if self.skill_library and self.skill_library.openalex_attempt:
            self.skill_library.openalex_attempt.cancel.set()
        self.dock_pdf(restore_mode=False)
        self.save_notes(); self.position_timer.stop()
        self.view.clear_document()
        if self.doc: self.doc.close(); self.doc = None
        event.accept()
