"""Deep-space desktop theme, shared by the main window and dialogs."""
import re
from pathlib import Path
from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QLinearGradient, QMovie, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import QApplication, QCheckBox, QWidget
from lumileaf.services.themes import DEFAULT_THEME_ID, get_theme
from lumileaf.ui.typography import apply_font, current_family, scale_stylesheet

BACKGROUND = '#0b1019'
PANEL = '#101824'
TEXT = '#e4ebf5'
ACCENT = '#66ddda'
_HEX_COLOR = re.compile(r'#[0-9a-fA-F]{6}(?![0-9a-fA-F])')


def current_theme():
    app = QApplication.instance()
    return (app.property('lumileafTheme') or DEFAULT_THEME_ID) if app else DEFAULT_THEME_ID


def theme_color(color, theme=None):
    pack = get_theme(theme or current_theme())
    if color.lower() in pack.colors:
        return pack.colors[color.lower()]
    if not pack.warm_surfaces:
        return color
    rgb = QColor(color)
    if rgb.blue() <= rgb.red():
        return color
    # Warm the remaining blue surfaces and muted text while keeping luminance.
    level = round(0.21 * rgb.red() + 0.72 * rgb.green() + 0.07 * rgb.blue())
    return QColor(min(255, level + 5), level, max(0, level - 8)).name()


def theme_css(css, theme=None):
    theme = theme or current_theme()
    return _HEX_COLOR.sub(lambda match: theme_color(match[0], theme), css)


class ThemeSwitch(QCheckBox):
    """An accessible check box painted as a theme-aware sliding switch."""

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(36)
        self.toggled.connect(lambda checked: self.setAccessibleDescription(
            "已开启" if checked else "已关闭"))
        self.setAccessibleDescription(self.status_text())

    def status_text(self):
        return "已开启" if self.isChecked() else "已关闭"

    def sizeHint(self):
        original = super().sizeHint()
        label_width = self.fontMetrics().horizontalAdvance(self.text())
        status_width = self.fontMetrics().horizontalAdvance("已开启")
        return QSize(max(original.width(), 64 + label_width + 18 + status_width),
                     max(original.height(), 36))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        track = QRectF(2, (self.height() - 26) / 2, 48, 26)
        if self.hasFocus():
            painter.setPen(QColor(theme_color('#eaf4ff')))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(track.adjusted(-2, -2, 2, 2), 15, 15)
        painter.setPen(QColor(theme_color('#66ddda' if self.isChecked() else '#91aabd')))
        painter.setBrush(QColor(theme_color('#66ddda' if self.isChecked() else '#213243')))
        painter.drawRoundedRect(track, 13, 13)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme_color('#092426' if self.isChecked() else '#eaf4ff')))
        thumb_x = track.right() - 23 if self.isChecked() else track.left() + 3
        painter.drawEllipse(QRectF(thumb_x, track.top() + 3, 20, 20))
        label_color = self.palette().color(QPalette.ColorRole.Text)
        if not self.isEnabled():
            label_color.setAlpha(120)
        painter.setPen(label_color)
        label_x = 62
        label_width = self.fontMetrics().horizontalAdvance(self.text())
        painter.drawText(QRectF(label_x, 0, label_width + 2, self.height()),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.text())
        status_font = painter.font()
        status_font.setBold(True)
        painter.setFont(status_font)
        status_color = QColor(theme_color('#66ddda' if self.isChecked() else '#91aabd'))
        if not self.isEnabled():
            status_color.setAlpha(120)
        painter.setPen(status_color)
        painter.drawText(QRectF(label_x + label_width + 18, 0,
                                max(0, self.width() - label_x - label_width - 18), self.height()),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         self.status_text())


class WorkspaceBackground(QWidget):
    """Scale one theme image across the full window behind the reading panes."""

    def __init__(self):
        super().__init__()
        self.setObjectName("AppRoot")
        self._background_path = None
        self._background = QPixmap()

    def paintEvent(self, event):
        super().paintEvent(event)
        path = get_theme(current_theme()).workspace_background
        if path != self._background_path:
            self._background_path = path
            self._background = QPixmap(str(path)) if path else QPixmap()
        if self._background.isNull():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawPixmap(QRectF(self.rect()), self._background, QRectF(self._background.rect()))


class ThemeHeader(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("TopBar")
        self.banner = None
        self.banner_path = None
        self.animation = None
        self.animation_path = None
        self.banner_movie = None
        self.banner_movie_path = None
        self._blended_animation = None

    def set_animation(self, path, banner_path=None):
        if banner_path != self.banner_movie_path:
            self.banner_movie_path = banner_path
            if self.banner_movie is not None:
                self.banner_movie.stop()
                self.banner_movie.deleteLater()
                self.banner_movie = None
            if banner_path is not None:
                movie = QMovie(str(banner_path), parent=self)
                if movie.isValid():
                    self.banner_movie = movie
                    movie.frameChanged.connect(lambda _: self.update())
                    if self.isVisible():
                        movie.start()
                else:
                    movie.deleteLater()
            self.update()
        if path == self.animation_path:
            return
        self.animation_path = path
        self._blended_animation = None
        if self.animation is not None:
            self.animation.stop()
            self.animation.deleteLater()
            self.animation = None
        if path is not None:
            movie = QMovie(str(path), parent=self)
            if movie.isValid():
                self.animation = movie
                movie.frameChanged.connect(self._update_animation)
                if self.isVisible():
                    movie.start()
            else:
                movie.deleteLater()
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        if self.banner_movie is not None:
            self.banner_movie.setPaused(False)
            if self.banner_movie.state() == QMovie.MovieState.NotRunning:
                self.banner_movie.start()
        if self.animation is not None:
            if self.animation.state() == QMovie.MovieState.Paused:
                self.animation.setPaused(False)
            else:
                self.animation.start()

    def hideEvent(self, event):
        if self.animation is not None and self.animation.state() == QMovie.MovieState.Running:
            self.animation.setPaused(True)
        if self.banner_movie is not None and self.banner_movie.state() == QMovie.MovieState.Running:
            self.banner_movie.setPaused(True)
        super().hideEvent(event)

    def _animation_rect(self):
        # Leave the title row above and the lamp illustration to the right.
        return QRectF(12, 40, max(0, self.width() * .75 - 24), max(0, self.height() - 45))

    def _update_animation(self, _frame_number):
        self._blended_animation = None
        self.update(self._animation_rect().toAlignedRect())

    def _animation_with_soft_right_edge(self, frame):
        if self._blended_animation is None:
            blended = QPixmap(frame.size())
            blended.fill(Qt.GlobalColor.transparent)
            painter = QPainter(blended)
            painter.drawPixmap(0, 0, frame)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
            fade = QLinearGradient(frame.width() * .82, 0, frame.width(), 0)
            fade.setColorAt(0, QColor(0, 0, 0, 255))
            fade.setColorAt(1, QColor(0, 0, 0, 0))
            painter.fillRect(blended.rect(), fade)
            painter.end()
            self._blended_animation = blended
        return self._blended_animation

    def paintEvent(self, event):
        super().paintEvent(event)
        pack = get_theme(current_theme())
        if pack.banner is None and self.animation is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self._paint_banner(painter, pack)
        if self.animation is not None:
            frame = self.animation.currentPixmap()
            bounds = self._animation_rect()
            if not frame.isNull() and not bounds.isEmpty():
                scale = min(bounds.width() / frame.width(), bounds.height() / frame.height())
                width, height = frame.width() * scale, frame.height() * scale
                target = QRectF(bounds.left(), bounds.bottom() - height, width, height)
                if pack.banner is not None:
                    frame = self._animation_with_soft_right_edge(frame)
                painter.drawPixmap(target, frame, QRectF(frame.rect()))

    def _paint_banner(self, painter, pack):
        if pack.banner is None:
            return
        if self.banner_path != pack.banner:
            self.banner_path = pack.banner
            self.banner = QPixmap(str(pack.banner))
        frame = self.banner_movie.currentPixmap() if self.banner_movie is not None else QPixmap()
        banner = self.banner if frame.isNull() else frame
        if banner.isNull():
            return
        width, height = banner.width(), banner.height()
        crop_top, crop_bottom = pack.banner_crop if frame.isNull() else (0.19, 0.80)
        source = QRectF(0, height * crop_top, width, height * (crop_bottom - crop_top))
        target_width = min(self.width(), round(self.height() * source.width() / source.height()))
        target = QRectF(self.width() - target_width, 0, target_width, self.height())
        base = QColor(pack.banner_background)
        painter.fillRect(self.rect(), base)
        painter.drawPixmap(target, banner, source)
        fade_width = target.width() * .28
        fade = QLinearGradient(target.left(), 0, target.left() + fade_width, 0)
        fade.setColorAt(0, base)
        transparent = QColor(base)
        transparent.setAlpha(0)
        fade.setColorAt(1, transparent)
        painter.fillRect(QRectF(target.left(), 0, fade_width, target.height()), fade)

DOCUMENT_CSS = '''
body { color: #d0dbea; font-size: 14px; }
h1 { color: #eef5ff; font-size: 24px; margin-bottom: 16px; }
h2 { color: #e4ebf5; font-size: 20px; margin-top: 22px; }
h3 { color: #66ddda; font-size: 16px; margin-top: 18px; }
p, li { line-height: 155%; }
blockquote { background-color: #142630; color: #afc8d7; margin-left: 0; padding: 12px; }
pre { background-color: #0b121d; color: #c1e5e4; padding: 12px; white-space: pre-wrap; }
code { color: #8ee4df; background-color: #182735; }
a { color: #66ddda; }
td.chat-gutter { border: none; padding: 0; background: transparent; }
td.chat-question { background-color: #213243; border: none; padding: 10px 7px 0; }
td.chat-answer { background-color: #101824; border: none; }
.chat-speaker { color: #66ddda; }
a.chat-note-action { color: #66ddda; background-color: #294251; text-decoration: none; }
th { background-color: #213243; }
td, th { padding: 7px; border: 1px solid #34465a; }
hr { color: #29394c; }
'''


def document_stylesheet():
    family = current_family()
    font_css = 'body { font-family: "' + family.replace('"', '') + '"; }\n' if family else ''
    return font_css + scale_stylesheet(theme_css(DOCUMENT_CSS) + '\n' + get_theme(current_theme()).document_css)


STYLESHEET = '''
QWidget { color: #e4ebf5; font-size: 13px; }
QMainWindow, QDialog, QMessageBox { background: #0b1019; }
QWidget#AppRoot, QWidget#ReaderPanel { background: #0b1019; }
QWidget#TopBar { background: #111a28; border-bottom: 1px solid #263345; }
QLabel#BrandLabel { color: #eaf4ff; font-size: 18px; font-weight: 600; }
QLabel#ReaderTitleDivider { color: #567089; font-size: 15px; }
QLabel#ReaderPaperTitle { color: #a6b8ce; font-size: 12px; font-weight: 500; }
QLabel#Muted { color: #93a4ba; }
QWidget#WorkRail { background: #0c1420; border-right: 1px solid #263345; }
QToolButton#WorkRailButton { background: transparent; border: 1px solid transparent; border-radius: 10px; padding: 0; }
QToolButton#WorkRailButton:hover { background: #1b3040; border-color: #355665; }
QToolButton#WorkRailButton[active="true"] { background: #17313c; border-color: #3c7180; }
QToolButton#WorkRailButton:focus { border-color: #66ddda; }
QWidget#SkillLibrary { background: #0b1019; }
QFrame#SkillLibraryPanel { background: #101824; border: 1px solid #263345; border-radius: 12px; }
QLabel#SkillLibraryTitle { color: #eaf4ff; font-size: 22px; font-weight: 700; }
QLabel#SkillLibrarySeparator { color: #63788b; font-size: 19px; }
QLabel#SkillLibraryDetailTitle { color: #eaf4ff; font-size: 18px; font-weight: 650; }
QLabel#SkillLibraryMuted { color: #a6b8ce; }
QLabel#SkillLibrarySection { color: #66ddda; font-weight: 600; }
QLabel#SkillSectionTitle { color: #eaf4ff; font-size: 15px; font-weight: bold; background: transparent; border: none; }
QScrollArea#SkillSteps, QScrollArea#SkillSteps > QWidget > QWidget { background: transparent; border: none; }
QPushButton#SkillStepButton { font-size: 19px; min-height: 28px; padding: 0; border-color: #3c5369; }
QPushButton#SkillStepButton:hover:enabled, QPushButton#SkillStepButton:focus { border-color: #66ddda; }
QPushButton#SkillStepButton:disabled { color: #70859b; background: #101824; }
QFrame#SkillEditorDivider { background: #364458; border: none; }
QFrame#SkillEditorFooter { background: #101824; border-top: 1px solid #364458; }
QFrame#SkillSummary { border-top: 1px solid #364458; }
QFrame#SkillStepFrame { background: #101824; border: 1px solid #3c5369; border-radius: 9px; }
QFrame#SkillStepFrame[active="true"] { border-color: #66ddda; }
QPushButton#SkillStageHeader { background: transparent; border: none; padding: 0; min-height: 39px; }
QPushButton#SkillStageHeader:hover, QPushButton#SkillStageHeader:focus { background: #162130; }
QPushButton#SkillStageOptions { background: transparent; border: none; min-height: 26px; color: #a6b8ce; padding: 2px; }
QPushButton#SkillStageOptions:hover, QPushButton#SkillStageOptions:focus { color: #66ddda; }
QLabel#SkillStageIndex { color: #a6b8ce; background: #213243; border-radius: 6px; font-size: 12px; font-weight: bold; }
QLabel#SkillStageIndex[active="true"] { color: #092426; background: #66ddda; }
QDialog#SkillEditor QPlainTextEdit#SkillStepText { background: transparent; border: none; padding: 2px; }
QPushButton#SkillStepNumber { background: #162130; color: #a6b8ce; border: 1px solid #3c5369; border-radius: 14px; min-height: 27px; padding: 0; font-size: 12px; font-weight: bold; }
QPushButton#SkillStepNumber[active="true"] { background: #66ddda; color: #092426; border-color: #66ddda; }
QFrame#SkillPicker { background: #101824; border-left: 1px solid #364458; }
QFrame#SkillPickerTabs { background: #0b1019; border-radius: 8px; }
QFrame#SkillPickerTabs QPushButton { background: transparent; border: none; color: #a6b8ce; padding: 4px 2px; min-height: 22px; }
QFrame#SkillPickerTabs QPushButton:checked { background: #213243; color: #eaf4ff; font-weight: bold; }
QFrame#SkillPickerTabs QPushButton:hover, QFrame#SkillPickerTabs QPushButton:focus { color: #66ddda; }
QDialog#SkillEditor QLineEdit#SkillDependencySearch { background: #0b1019; padding: 5px 6px; }
QDialog#SkillEditor QLineEdit#SkillDependencySearch:focus { border-color: #66ddda; }
QScrollArea#SkillDependencies, QScrollArea#SkillDependencies > QWidget > QWidget { border: none; background: #101824; }
QCheckBox#SkillChoice { spacing: 9px; padding: 5px 8px; border-radius: 6px; }
QCheckBox#SkillChoice:hover { background: #162130; }
QCheckBox#SkillChoice:checked { background: #17313c; color: #eaf4ff; }
QCheckBox#SkillChoice:focus { color: #66ddda; }
QCheckBox#SkillChoice::indicator { width: 16px; height: 16px; border: 1px solid #a6b8ce; border-radius: 4px; background: #101824; }
QCheckBox#SkillChoice::indicator:hover, QCheckBox#SkillChoice::indicator:focus { border-color: #66ddda; }
QCheckBox#SkillChoice::indicator:checked { border-color: #66ddda; background: #66ddda; image: url("__SKILL_CHECK__"); }
QCheckBox#McpGrant { spacing: 9px; padding: 4px 0; }
QCheckBox#McpGrant::indicator { width: 15px; height: 15px; border: 2px solid #a6b8ce; border-radius: 5px; background: #0b1019; }
QCheckBox#McpGrant::indicator:checked { border-color: #66ddda; background: #66ddda; image: url("__SKILL_CHECK__"); }
QCheckBox#McpGrant::indicator:enabled:hover, QCheckBox#McpGrant::indicator:focus { border-color: #8ce9e6; }
QCheckBox#McpGrant:focus { color: #8ce9e6; }
QCheckBox#McpGrant:disabled { color: #a6b8ce; }
QCheckBox#McpGrant::indicator:disabled { border-color: #758ba3; background: #162130; }
QCheckBox#McpGrant::indicator:disabled:checked { border-color: #91aabd; background: #91aabd; }
QLabel#SkillLibraryBadge { color: #66ddda; background: #17313c; border-radius: 7px; padding: 4px 8px; }
QPushButton#SkillLibraryButton { background: #162130; border: 1px solid #3c5369; border-radius: 8px; }
QPushButton#SkillLibraryButton:hover { border-color: #66ddda; }
QPushButton#SkillLibraryPrimary { background: #66ddda; color: #092426; border: 1px solid #66ddda; border-radius: 8px; font-weight: 650; }
QPushButton#SkillLibraryPrimary:hover { background: #8ce9e6; }
QListWidget#SkillCatalog { background: transparent; border: 0; outline: none; }
QListWidget#SkillCatalog::item { background: #162130; border: 1px solid #364458; border-radius: 8px; margin: 3px 0; padding: 9px; }
QListWidget#SkillCatalog::item:selected { background: #17313c; border-color: #66ddda; }
QListWidget#SkillCatalog::item:hover { border-color: #66ddda; }
QTabWidget#SkillLibraryStages::pane { border: 1px solid #364458; border-radius: 8px; }
QTabWidget#SkillLibraryStages QTabBar::tab { color: #a6b8ce; padding: 8px 18px; border-bottom: 2px solid transparent; }
QTabWidget#SkillLibraryStages QTabBar::tab:selected { color: #66ddda; border-bottom-color: #66ddda; }
QWidget#SkillLibrary QLineEdit, QWidget#SkillLibrary QPlainTextEdit { background: #101824; border: 1px solid #3c5369; border-radius: 7px; padding: 7px; }
QWidget#SkillLibrary QLineEdit:focus, QWidget#SkillLibrary QPlainTextEdit:focus { border-color: #66ddda; }
QWidget#SkillLibrary QLineEdit#SkillDomainText, QWidget#SkillLibrary QPlainTextEdit#SkillDomainText,
QWidget#SkillLibrary QTabWidget#SkillLibraryStages QPlainTextEdit {
    background: #172736; border: 1px solid #3c7180; color: #eaf4ff;
}
QPushButton#SkillDomainToggle { text-align: left; color: #66ddda; background: #17313c; border: 1px solid #3c7180; font-weight: bold; }
QScrollArea#SkillDetailScroll, QScrollArea#SkillDetailScroll > QWidget > QWidget { background: transparent; border: 0; }
QWidget#LibraryPanel { background: #0e1520; }
QWidget#PanelHeader { background: #101824; border-bottom: 1px solid #263345; }
QWidget#ResearchWorkbench { background: #0e1520; border: 1px solid #263345; border-radius: 12px; }
QScrollArea#ResearchDiscussionScroll, QWidget#ResearchDiscussionPanel { border: 0; background: transparent; }
QScrollArea#ThinkingScroll, QScrollArea#ThinkingScroll > QWidget > QWidget { border: 0; background: transparent; }
QScrollArea#ExecutionPathView, QScrollArea#ExecutionPathView > QWidget > QWidget { border: 0; background: transparent; }
QTabBar#ResearchSidebarTabs::tab { padding: 10px 7px; }
QPushButton#BranchArrow, QPushButton#BranchJump { padding: 0; background: transparent; color: #a6b8ce; border: 0; border-radius: 5px; font-size: 19px; }
QPushButton#BranchJump { background: #263345; font-size: 12px; font-weight: bold; }
QPushButton#BranchJump:checked { background: #17313c; border: 1px solid #3c7180; color: #66ddda; }
QPushButton#BranchJump:hover, QPushButton#BranchArrow:hover, QPushButton#BranchJump:focus, QPushButton#BranchArrow:focus { border: 1px solid #66ddda; color: #66ddda; }
QPushButton#BranchArrow:disabled { color: #64768d; }
QFrame#ResearchDiscussionReply { background: transparent; border: 0; }
QFrame#DiscussionActions { border: 0; border-top: 1px solid #263345; background: transparent; }
QPushButton#DiscussionAction { color: #a6b8ce; background: #162130; border: 1px solid #364458;
    border-radius: 8px; padding: 5px 12px; min-height: 19px; }
QPushButton#DiscussionAction:checked { color: #66ddda; background: #17313c; border-color: #3c7180; }
QPushButton#DiscussionAction:hover, QPushButton#DiscussionAction:focus { color: #66ddda; border-color: #66ddda; }
QPushButton#DiscussionAction:pressed { background: #203849; }
QPushButton#ResearchThinking { padding: 0; background: transparent; border: 0; border-radius: 6px; }
QPushButton#ResearchThinking:hover, QPushButton#ResearchThinking:focus { background: #172536; }
QLabel#ThinkingTitle { color: #66ddda; font-weight: bold; font-size: 14px; }
QLabel#ThinkingTag { color: #66ddda; font-size: 12px; }
QLabel#ThinkingChevron { color: #a6b8ce; font-size: 17px; }
QGraphicsView#ResearchMindmapCanvas { border: 1px solid #263345; border-radius: 8px; }
QLabel#ResearchQuestionBubble { background: #263345; border-radius: 10px; padding: 9px 13px; }
QLabel#ResearchAgentAvatar { background: #17313c; border-radius: 9px; }
QLabel#ResearchUserAvatar { background: #263345; border-radius: 9px; }
QFrame#ResearchResultCard, QFrame#ResearchPlainReply { background: #162130; border: 1px solid #263345; border-radius: 10px; }
QPushButton#ClarificationOption { background: #101824; border: 1px solid #364458; border-radius: 8px; padding: 0; }
QPushButton#ClarificationOption:hover, QPushButton#ClarificationOption:focus { background: #203849; border-color: #66ddda; }
QPushButton#ClarificationOption:checked { background: #17313c; border-color: #66ddda; }
QLabel#ClarificationNumber { background: #263345; color: #a6b8ce; min-width: 22px; min-height: 22px; border-radius: 6px; }
QFrame#ResearchLayoutCallout { background: #17313c; border: 1px solid #3c7180; border-radius: 10px; }
QFrame#ResearchLayoutEvidence { background: #162130; border: 1px solid #3c7180; border-radius: 10px; }
QFrame#ResearchLayoutTable { background: #162130; border: 1px solid #364458; border-radius: 10px; }
QFrame#ResearchLayoutDivider { background: #364458; border: 0; }
QPushButton#ResearchReportFold { background: #162130; border: 1px solid #364458; border-radius: 8px; padding: 0; }
QPushButton#ResearchReportFold:hover, QPushButton#ResearchReportFold:checked,
QPushButton#ResearchReportFold:focus { border-color: #66ddda; background: #172c38; }
QLabel#ResearchLayoutSource { color: #66ddda; font-size: 11px; }
QLabel#ResearchLayoutStage { color: #092426; background: #66ddda; border-radius: 13px; font-weight: bold; }
QFrame#ResearchHistoryRow, QFrame#ResearchHistoryActive { background: #162130; border: 1px solid #364458; border-radius: 9px; }
QFrame#ResearchHistoryActive, QFrame#ResearchHistoryRow:hover { border-color: #66ddda; }
QLabel#ResearchHistoryMarker { color: #66ddda; border: 1px solid #3c7180; border-radius: 12px; }
QPushButton#BrandMark { background: transparent; border: 0; padding: 0; }
QScrollArea#ReadingHome { border: 0; }
QWidget#ReadingHomeBody { background-color: #0b1019; }
QLabel#ReadingHomeImportLabel { color: #092426; font-weight: 600; background: transparent; }
QLabel#ReadingHomeTitle { font-size: 27px; font-weight: bold; }
QPushButton#ReadingHomeRecent { min-height: 38px; padding: 0; border: 1px solid #344b60; border-radius: 7px; }
QLabel#ResearchOverviewTitle { font-size: 16px; font-weight: bold; }
QLabel#ResearchOverviewAccent { color: #66ddda; }
QLabel#ResearchOverviewMuted { color: #a6b8ce; }
QLabel#ResearchTaskName { font-weight: bold; }
QLabel#ResearchTaskMark { color: #092426; background: #66ddda; border-radius: 9px; padding: 0; font-weight: bold; }
QLabel#ResearchTaskBadge, QLabel#ResearchTaskDoneBadge, QLabel#ResearchTaskActiveBadge { border-radius: 5px; padding: 2px 5px; }
QLabel#ResearchTaskBadge { color: #e4ebf5; background: #364458; }
QLabel#ResearchTaskDoneBadge { color: #66ddda; background: #17313c; }
QLabel#ResearchTaskActiveBadge { color: #092426; background: #66ddda; font-weight: bold; }
QFrame#ResearchOverviewDivider { background: #364458; border: 0; }
QPushButton#ResearchSubtaskRow, QPushButton#ResearchSubtaskRunning { background: #172332; border: 1px solid #364458; border-radius: 8px; padding: 0; }
QPushButton#ResearchSubtaskRunning { background: #17313c; border: 1px solid #66ddda; }
QPushButton#ResearchSubtaskRow:hover, QPushButton#ResearchSubtaskRow:focus,
QPushButton#ResearchSubtaskRunning:hover, QPushButton#ResearchSubtaskRunning:focus { background: #203849; border-color: #66ddda; }
QPushButton#ResearchEvidencePoint { background: transparent; border: 1px solid transparent; border-radius: 5px; padding: 0; }
QPushButton#ResearchEvidencePoint:hover, QPushButton#ResearchEvidencePoint:focus { background: #17313c; border-color: #364458; }
QWidget#ResearchOverview { background: #101824; border: 1px solid #263345; border-radius: 10px; }
QWidget#ResearchOverview:hover { border-color: #66ddda; }
QLabel#ResearchTaskTitle { font-size: 16px; font-weight: 650; color: #eaf4ff; }
QTextEdit#ResearchComposer QComboBox { padding: 2px 30px 2px 8px; min-height: 18px; }
QTextEdit#ResearchComposer QPushButton { padding: 2px 10px; min-height: 18px; }
QPushButton#ResearchSearchToggle { color: #a6b8ce; background: #101824; border: 1px solid #3c5369; border-radius: 7px; }
QPushButton#ResearchSearchToggle:hover, QPushButton#ResearchSearchToggle:focus { border-color: #66ddda; }
QPushButton#ResearchSearchToggle:checked { color: #66ddda; background: #172c38; border-color: #66ddda; }
QCheckBox#ResearchCheckBox { spacing: 8px; padding: 4px 2px; }
QCheckBox#ResearchCheckBox::indicator { width: 16px; height: 16px; border-radius: 4px; border: 1px solid #8da5bb; background: #101824; }
QCheckBox#ResearchCheckBox::indicator:checked { border-color: #66ddda; background: #66ddda; }
QCheckBox#ResearchCheckBox::indicator:hover { border-color: #66ddda; }
QLabel#ResearchTaskSubtitle { color: #a6b8ce; font-size: 12px; padding: 3px 0; }
QWidget#ResearchTimeline, QScrollArea#TraceScroll, QScrollArea#TraceScroll > QWidget > QWidget { border: 0; background: transparent; }
QFrame#TraceModes { background: #0b1019; border: 1px solid #3c5369; border-radius: 8px; }
QPushButton#TraceMode { padding: 5px 6px; min-height: 20px; color: #a6b8ce; background: transparent; border: 1px solid transparent; border-radius: 5px; font-weight: 600; }
QPushButton#TraceMode:checked { color: #66ddda; background: #172c38; border-color: #355665; }
QPushButton#TraceMode:hover, QPushButton#TraceMode:focus { border-color: #66ddda; }
QFrame#TraceInline { background: transparent; border: none; }
QFrame#TraceInline:hover, QFrame#TraceInline:focus { background: #17313c; border-radius: 5px; }
QFrame#TraceRunHeader, QFrame#TraceEvent, QFrame#TraceEventActive { background: #101824; border: 1px solid #263345; border-radius: 10px; }
QFrame#TraceEventActive { border-color: #66ddda; }
QFrame#TraceEvent:hover, QFrame#TraceEventActive:hover { background: #17313c; border-color: #66ddda; }
QLabel#TraceTitle { color: #eaf4ff; font-weight: 600; }
QLabel#TraceMuted { color: #a6b8ce; font-size: 12px; }
QLabel#TraceStatus { color: #66ddda; font-weight: 600; }
QLabel#TraceDuration { color: #a6d7da; background: #17313c; border: 1px solid #3c7180; border-radius: 9px; padding: 2px 7px; font-size: 11px; }
QFrame#TraceDivider { background: #3c5369; }
QPushButton#TraceExpand { background: transparent; border: 0; padding: 0 3px; min-height: 18px; color: #a6b8ce; }
QPushButton#TraceExport { color: #66ddda; background: #101824; border: 1px solid #66ddda; border-radius: 8px; }
QPushButton#TraceExport:hover { background: #17313c; }
QLabel#ResearchStatus { padding: 4px 9px; background: #17313c; color: #66ddda; border-radius: 9px; }
QLabel#ResearchPercentage { font-size: 15px; font-weight: 600; }
QTabBar#ResearchTabs::tab { color: #a6b8ce; background: transparent; padding: 9px 12px; border-bottom: 2px solid transparent; }
QTabBar#ResearchTabs::tab:selected { color: #66ddda; border-bottom-color: #66ddda; }
QPushButton#ResearchEvidenceCard { background: #101824; border: 1px solid #263345; border-radius: 10px; padding: 0; }
QPushButton#ResearchEvidenceCard:hover, QPushButton#ResearchEvidenceCard:focus { background: #17313c; border-color: #66ddda; }
QScrollArea#ResearchEvidenceMatrix, QWidget#ResearchEvidenceBody,
QWidget#ResearchEvidenceTaskRow, QWidget#ResearchEvidenceSubtasks,
QWidget#ResearchEvidenceSubtaskRow, QWidget#ResearchEvidenceCards { background: transparent; border: 0; }
QPushButton#ResearchEvidenceTaskHeader { background: #17313c; border: 1px solid #3c7180; border-radius: 9px; padding: 0; text-align: left; min-height: 64px; }
QPushButton#ResearchEvidenceTaskHeader:hover, QPushButton#ResearchEvidenceTaskHeader:focus { background: #203c48; border-color: #66ddda; }
QPushButton#ResearchEvidenceSubtaskHeader { background: #162130; border: 1px solid #364458; border-radius: 8px; padding: 0; text-align: left; min-height: 52px; }
QPushButton#ResearchEvidenceSubtaskHeader:hover, QPushButton#ResearchEvidenceSubtaskHeader:focus { background: #203044; border-color: #66ddda; }
QLabel#ResearchEvidenceTaskMarker { color: #66ddda; background: #17313c; border: 2px solid #66ddda; border-radius: 12px; font-weight: bold; }
QFrame#ResearchEvidenceTaskLine { background: #3c5369; border: 0; }
QLabel#ResearchEvidenceTaskTitle { color: #eaf4ff; font-size: 15px; font-weight: 600; }
QLabel#ResearchEvidenceSubtaskTitle { color: #eaf4ff; font-size: 13px; font-weight: 600; }
QLabel#ResearchEvidenceTaskMeta { color: #a6b8ce; font-size: 12px; }
QLabel#ResearchEvidenceTaskStatus, QLabel#ResearchEvidenceTaskArrow { color: #66ddda; font-size: 12px; }
QPushButton#ResearchEvidenceLocal { background: #172b3b; border: 1px solid #436f8b; border-radius: 10px; padding: 0; text-align: left; }
QPushButton#ResearchEvidenceLocal:hover, QPushButton#ResearchEvidenceLocal:focus { background: #203c50; border-color: #66ddda; }
QPushButton#ResearchEvidenceWeb { background: #2a2536; border: 1px solid #766087; border-radius: 10px; padding: 0; text-align: left; }
QPushButton#ResearchEvidenceWeb:hover, QPushButton#ResearchEvidenceWeb:focus { background: #3a304a; border-color: #b99cce; }
QLabel#ResearchEvidenceLocalBadge { color: #a9d8f5; background: #24485d; border-radius: 10px; padding: 3px 8px; font-size: 11px; }
QLabel#ResearchEvidenceWebBadge { color: #dcc2f4; background: #493a5c; border-radius: 10px; padding: 3px 8px; font-size: 11px; }
QFrame#ResearchEvidenceDivider { background: #3c5369; border: 0; }
QLabel#ResearchEvidenceEmpty, QLabel#ResearchEvidenceEmptyTask { color: #a6b8ce; padding: 14px; }
QLabel#ResearchEvidenceTitle { font-size: 15px; font-weight: bold; }
QLabel#ResearchEvidenceMeta { color: #a6b8ce; }
QLabel#ResearchEvidenceLink { color: #66ddda; }
QTextBrowser#ResearchConversation { border: 0; background: transparent; }
QTextEdit#ResearchComposer { background: #162130; border: 1px solid #3c7180; border-radius: 11px; padding: 8px; }
QTextEdit#ResearchComposer:focus { border-color: #66ddda; }
QLabel#PanelTitle { color: #e0eaf6; font-weight: 600; }
QLabel#ReportSectionTitle { color: #66ddda; font-size: 15px; font-weight: bold; padding-bottom: 4px; }
QLabel#AccentLabel { color: #66ddda; font-size: 11px; }
QPushButton { background: #162130; border: 1px solid #2c3d50; border-radius: 6px; padding: 7px 12px; min-height: 19px; }
QPushButton:hover { background: #223146; border-color: #456079; }
QPushButton:pressed { background: #294154; }
QPushButton:disabled { color: #64768d; background: #121c29; border-color: #223042; }
QPushButton#Primary { background: #66ddda; color: #092426; border-color: #66ddda; font-weight: 600; }
QPushButton#Primary:hover { background: #8ce9e6; }
QPushButton#Primary:disabled { background: #294d53; color: #7ea6ac; border-color: #294d53; }
QPushButton#Quiet { background: transparent; border-color: transparent; color: #a6b8ce; }
QPushButton#Quiet:hover { background: #1c2c3d; color: #e4ebf5; }
QToolButton#DetailsCloseButton { background: transparent; border: 1px solid #263345; border-radius: 6px; padding: 0; min-width: 0; min-height: 0; }
QToolButton#DetailsCloseButton[noteCardAction="true"] { border-radius: 3px; padding: 0; min-width: 0; min-height: 0; }
QToolButton#DetailsCloseButton:hover { background: #1c2c3d; border-color: #66ddda; }
QToolButton#DetailsCloseButton:pressed { background: #172c38; }
QPushButton#MarkActionButton { background: #1e2c3a; border-color: #567089; color: #e4ebf5; }
QPushButton#MarkActionButton:hover { background: #294154; border-color: #66ddda; }
QFrame#AnalysisOutline { background: #101824; border: 1px solid #34475b; border-radius: 8px; }
QListWidget#AnalysisOutlineList::item { padding: 7px 8px; margin: 1px 0; }
QPushButton#QuestionMarker { background: transparent; border: none; padding: 0; min-height: 0; }
QPushButton#PdfLayoutButton { padding: 2px 5px; min-height: 20px; }
QPushButton#PdfLayoutButton:checked { background: #203849; border-color: #66ddda; }
QPushButton#NavButton, QLineEdit#PdfNumberInput { padding: 3px 8px; min-height: 18px; max-height: 18px; }
QPushButton#NavButton:checked { background: #203849; border-color: #66ddda; }
QPushButton#AddPaperGroup { padding: 0; min-height: 36px; max-height: 36px; font-size: 20px; font-weight: 500; }
QPushButton#Danger { color: #efb0b3; }
QPushButton:focus, QLineEdit:focus, QTextEdit:focus { border-color: #66ddda; }
QListWidget { background: transparent; border: none; outline: none; padding: 4px; }
QListWidget::item { padding: 12px 9px; margin: 3px 0; border-radius: 6px; border: 1px solid transparent; }
QListWidget::item:hover { background: #142130; }
QListWidget::item:selected { background: #172c38; color: #e0f4f2; border-color: #355665; }
QLabel#ResearchSpaceTitle { color: #eaf4ff; font-size: 18px; font-weight: 650; }
QPushButton#ResearchNewTopic { color: #66ddda; background: #172c38; border: 1px solid #355665; border-radius: 7px; font-weight: 600; padding: 5px 8px; }
QPushButton#ResearchNewTopic:hover, QPushButton#ResearchNewTopic:focus { background: #284d59; border-color: #66ddda; }
QLineEdit#ResearchTopicSearch { padding: 5px 7px; background: #0e1520; border: 1px solid #263345; border-radius: 7px; }
QLineEdit#ResearchTopicSearch:focus { border-color: #66ddda; }
QTreeWidget#ResearchTopicList { background: transparent; border: none; outline: none; padding: 0; }
QPushButton#ResearchAddSession { background: transparent; border: none; border-radius: 6px; padding: 0; margin: 7px 0; font-size: 16px; color: #91aabd; }
QPushButton#ResearchAddSession:hover, QPushButton#ResearchAddSession:focus { background: #172c38; color: #66ddda; }
QFrame#ResearchMemoryLine { background: #263345; border: none; }
QPushButton#ResearchMemory { text-align: left; color: #a3bacd; padding: 6px 8px; background: transparent; border: 1px solid transparent; }
QPushButton#ResearchMemory:hover, QPushButton#ResearchMemory:focus { background: #172c38; color: #e4ebf5; }
QPushButton#ResearchMemory::menu-indicator { subcontrol-position: right center; right: 9px; }
QLabel#KnowledgeTitle { font-size: 18px; font-weight: 650; color: #eaf4ff; }
QLineEdit#KnowledgeSearch { padding: 6px 8px; background: #101824; }
QListWidget#ResearchSourceList { padding: 0; }
QListWidget#ResearchSourceList::item { background: #101824; border: 1px solid #263345; margin: 3px 0; padding: 0; border-radius: 8px; }
QListWidget#ResearchSourceList::item:selected { background: #172c38; border-color: #355665; }
QLabel#KnowledgePDF, QLabel#KnowledgeFile { font-size: 11px; font-weight: 650; background: #172c38; color: #66ddda; border-radius: 6px; }
QLabel#KnowledgeFile { background: #142b2d; color: #9ed6c7; }
QLabel#KnowledgeName { font-size: 14px; font-weight: 600; color: #e4ebf5; }
QLabel#KnowledgeMeta { color: #a6b8ce; font-size: 12px; }
QPushButton#KnowledgeOpen { color: #66ddda; padding: 4px 8px; background: transparent; border: 1px solid transparent; }
QPushButton#KnowledgeOpen:hover, QPushButton#KnowledgeOpen:focus { background: #172c38; border-color: #355665; }
QToolButton#KnowledgeRemove { padding: 6px; background: transparent; border: 1px solid transparent; border-radius: 6px; }
QToolButton#KnowledgeRemove:hover, QToolButton#KnowledgeRemove:focus, QPushButton#KnowledgeConfirm { color: #efb0b3; background: #412628; border: 1px solid #925457; }
QPushButton#KnowledgeConfirm:hover, QPushButton#KnowledgeConfirm:focus { background: #5a292c; border-color: #efb0b3; }
QTreeWidget#KnowledgePicker { background: #101824; border: 1px solid #263345; border-radius: 8px; padding: 6px; }
QTreeWidget#KnowledgePicker::item { min-height: 32px; }
QTreeWidget#KnowledgePicker::item:hover, QTreeWidget#KnowledgePicker::item:selected { background: #172c38; }
QListWidget#PaperList { padding: 0; }
QListWidget#AnnotationList { padding: 0; }
QListWidget#AnnotationList::item { min-height: 26px; padding: 7px 8px; margin: 2px 0; border: 1px solid #263345; border-radius: 6px; background: #101824; }
QListWidget#AnnotationList::item:hover { background: #142130; border-color: #355665; }
QListWidget#AnnotationList::item:selected { background: #172c38; color: #e0f4f2; border-color: #66ddda; }
QListWidget#PaperList::item { min-height: 26px; padding: 5px 4px; margin: 2px 0; }
QToolButton#PaperFavoriteButton { background: transparent; border: 1px solid transparent; border-radius: 5px; padding: 0; }
QToolButton#PaperFavoriteButton:hover { background: #294251; }
QToolButton#PaperFavoriteButton:focus { border-color: #66ddda; }
QTabWidget::pane { border: none; background: #101824; }
QTabBar { background: #101824; }
QTabBar::tab { background: transparent; color: #93a4ba; padding: 11px 12px; border-bottom: 2px solid transparent; }
QTabBar::tab:selected { color: #66ddda; border-bottom-color: #66ddda; }
QTabBar::tab:hover { background: #172536; }
QTabWidget#AnalysisTabs > QTabBar::tab { padding: 1px 12px; min-height: 22px; max-height: 22px; margin-right: 0; border-radius: 0; }
QWidget#AnalysisBreathingFrame { background: #101824; border: 1px solid #34475b; border-radius: 0; }
QScrollArea#NoteCardsPreview, QWidget#NoteCardsContent { background: transparent; border: none; }
QFrame#NoteCard { background: #101824; border: 1px solid #34475b; border-radius: 10px; }
QTextBrowser#NoteCardBody { background: transparent; border: none; }
QLabel#NoteCardTag { color: #66ddda; background: #17313c; border-radius: 5px; padding: 3px 7px; }
QLabel#NoteCardTime { color: #a6b8ce; }
QWidget#MarkdownEditor { background: #101824; border: 1px solid #34475b; border-radius: 0; }
QWidget#AnalysisViewBar { background: transparent; }
QPushButton#AnalysisViewButton { border: 0; border-bottom: 1px solid #344b60; border-radius: 0; background: #172736; color: #a6b8ce; padding: 0 8px; min-height: 25px; max-height: 25px; }
QPushButton#AnalysisViewButton[analysisSide="left"] { border-right: 1px solid #344b60; }
QPushButton#AnalysisViewButton:checked { background: #17313c; border-color: #66ddda; color: #e0f4f2; font-weight: 600; }
QPushButton#AnalysisViewButton:hover { border-color: #66ddda; }
QTextBrowser#AnalysisOutput { background: transparent; border: 0; }
QTextEdit#NoteMarkdownSource, QTextBrowser#NoteMarkdownPreview { background: transparent; border: 0; }
QPushButton#AnalysisOutlineButton { background: transparent; border: 0; color: #a6b8ce; padding: 2px 8px; min-height: 22px; max-height: 22px; }
QPushButton#AnalysisOutlineButton:hover { background: #1c2c3d; color: #e4ebf5; }
QTextBrowser { background: #101824; border: none; padding: 12px; selection-background-color: #305663; selection-color: #ffffff; }
QTextBrowser#PaperChat { padding-left: 6px; padding-right: 6px; }
QTextEdit { background: #111c2a; border: 1px solid #2e4056; border-radius: 6px; padding: 10px; selection-background-color: #305663; }
QWidget#ComposerFooter { background: #111c2a; }
QComboBox { combobox-popup: 0; background: #172736; color: #c5d9e2; border: 1px solid #344b60; border-radius: 5px; padding: 6px 36px 6px 10px; min-height: 20px; }
QComboBox:hover { border-color: #66ddda; background: #1d3342; }
QComboBox::drop-down { subcontrol-origin: border; subcontrol-position: top right; border-left: 1px solid #3d596c; border-top-right-radius: 5px; border-bottom-right-radius: 5px; background: #244151; width: 30px; }
QComboBox::drop-down:hover { background: #305465; }
QComboBox::down-arrow { image: url("__DROPDOWN_ARROW__"); width: 14px; height: 14px; }
QComboBox:disabled { color: #7b8d9d; border-color: #2a3949; }
QComboBox QAbstractItemView { background: #162231; border: 1px solid #344b62; outline: none; color: #e4ebf5; selection-background-color: #294251; }
QComboBox QAbstractItemView::item { min-height: 20px; padding: 6px 10px; }
QComboBox QAbstractItemView::item:selected { background: #294251; color: #eaf4ff; }
QLineEdit#PaperSearch { background: #121d2a; padding: 0 10px; min-height: 36px; max-height: 36px; }
QComboBox#AnalysisMode { background: #121d2a; color: #a3bacd; border-color: #2b4053; padding: 4px 24px 4px 8px; min-height: 18px; }
QComboBox#AnalysisMode:hover, QComboBox#AnalysisMode:focus { background: #172433; border-color: #4a6379; }
QComboBox#AnalysisMode::drop-down { background: transparent; border: none; width: 23px; }
QComboBox#AnalysisMode::down-arrow { image: url("__ANALYSIS_ARROW__"); width: 12px; height: 12px; }
QComboBox#AnalysisMode QAbstractItemView { border: 1px solid #2b4053; }
QComboBox#AnalysisMode QAbstractItemView::item { padding: 4px 8px 4px 5px; }
QComboBox#ResearchModelPicker QAbstractItemView::item { min-height: 22px; padding: 4px 8px; }
QComboBox#FontPicker { min-height: 24px; }
QComboBox#FontPicker QAbstractItemView::item { min-height: 24px; padding: 8px 12px; }
QFrame#FontSizePicker { background: #101824; border: 1px solid #34475b; border-radius: 7px; }
QPushButton#FontSizeChoice { padding: 4px 6px; color: #a6b8ce; border: 1px solid transparent; background: transparent; border-radius: 5px; }
QPushButton#FontSizeChoice:hover { background: #1b2d3d; }
QPushButton#FontSizeChoice:focus { border-color: #66ddda; }
QPushButton#FontSizeChoice:checked { background: #1d3b49; color: #8ce9e6; font-weight: 600; }
QLineEdit, QSpinBox { background: #0c1521; border: 1px solid #34475b; border-radius: 6px; padding: 9px 11px; min-height: 22px; selection-background-color: #305663; }
QWidget#QuoteCard { background: #142530; border: 1px solid #35515c; border-radius: 7px; }
QSpinBox QLineEdit { background: transparent; border: none; padding: 0; min-height: 0; }
QSpinBox { padding-right: 28px; min-height: 22px; max-height: 22px; }
QSpinBox::up-button { subcontrol-origin: border; subcontrol-position: top right; width: 24px; border-left: 1px solid #34475b; }
QSpinBox::down-button { subcontrol-origin: border; subcontrol-position: bottom right; width: 24px; border-left: 1px solid #34475b; }
QWidget#SettingsScrollContent QSpinBox::up-arrow, QDialog#SkillEditor QSpinBox::up-arrow { image: url("__STEP_UP__"); width: 13px; height: 13px; }
QWidget#SettingsScrollContent QSpinBox::down-arrow, QDialog#SkillEditor QSpinBox::down-arrow { image: url("__STEP_DOWN__"); width: 13px; height: 13px; }
QTextBrowser#Quote { background: transparent; border: none; color: #afc4d5; padding: 0; }
QPushButton#QuoteClose { background: #203b48; color: #b9d8dd; border: 1px solid #3d5e6a; border-radius: 12px; padding: 0; min-height: 0; font-size: 17px; }
QPushButton#QuoteClose:hover { background: #365866; color: #ffffff; border-color: #66ddda; }
QScrollArea { border: none; background: #0a111b; }
QScrollArea > QWidget > QWidget { background: #0a111b; }
QScrollBar:vertical { background: transparent; width: 9px; margin: 0; }
QScrollBar::handle:vertical { background: #35495e; border-radius: 4px; min-height: 32px; }
QScrollBar:horizontal { background: transparent; height: 9px; margin: 0; }
QScrollBar::handle:horizontal { background: #35495e; border-radius: 4px; min-width: 32px; }
QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover { background: #54748d; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QStatusBar { background: #101824; color: #93a4ba; border-top: 1px solid #263345; font-size: 11px; }
QStatusBar::item { border: none; }
QLabel#AnalysisProgressLabel { color: #d0dbea; font-size: 11px; }
QLabel#AnalysisProgressState { color: #93a4ba; font-size: 11px; }
QProgressBar#AnalysisProgress { background: #263345; border: 1px solid #344b62; border-radius: 5px; }
QProgressBar#AnalysisProgress::chunk { background: #66ddda; border-radius: 4px; }
QMenu { background: #162231; border: 1px solid #344b62; padding: 5px; }
QMenu::item { padding: 8px 20px; border-radius: 4px; }
QMenu::item:selected { background: #294251; color: #8ce9e6; }
QMenu::item:disabled { color: #79899b; }
QMenu#LibraryAddMenu { border-radius: 8px; }
QMenu#LibraryAddMenu::item { padding: 9px 18px 9px 10px; }
QMenu#PdfSelectionMenu { border-radius: 8px; }
QMenu#PdfSelectionMenu::item { padding: 8px 24px 8px 14px; }
QMenu#PdfSelectionMenu::separator { height: 1px; background: #344b62; margin: 4px 8px; }
QToolTip { background: #1b2d3d; color: #e4ebf5; border: 1px solid #405b70; padding: 7px; }
QWidget#SettingsSidebar { background: #101824; border-right: 1px solid #263345; }
QListWidget#SettingsNavigation { background: transparent; border: none; padding: 0; outline: none; }
QPushButton#SettingsBack { text-align: left; color: #a6b8ce; background: transparent; border-color: transparent; }
QPushButton#SettingsBack:hover, QPushButton#SettingsBack:focus { color: #8ce9e6; background: #1b2d3d; }
QLabel#SettingsAutosave { color: #8ce9e6; font-size: 12px; }
QListWidget#SettingsNavigation::item { color: #a6b8ce; padding: 11px 13px; margin: 3px 0; border-radius: 7px; }
QListWidget#SettingsNavigation::item:hover { background: #1b2d3d; color: #e4ebf5; }
QListWidget#SettingsNavigation::item:selected { background: #1d3b49; color: #8ce9e6; font-weight: 600; }
QWidget#SettingsScrollContent { background: #0e1520; }
QScrollArea#SettingsScroll { background: #0e1520; border: none; }
QLabel#SettingsPageTitle { color: #eef5ff; font-size: 22px; font-weight: 700; }
QWidget#SettingsSidebar QLabel#SettingsPageTitle,
QWidget#SettingsScrollContent QLabel#SettingsPageTitle { font-size: 18px; font-weight: 650; }
QLabel#SettingsPageSubtitle { color: #93a4ba; font-size: 12px; }
QLabel#SettingsCardTitle { color: #eef5ff; font-size: 16px; font-weight: 650; }
QLabel#SettingsFieldLabel { color: #e4ebf5; font-size: 14px; font-weight: 600; }
QLabel#SettingsFieldDetail { color: #93a4ba; font-size: 12px; }
QPushButton#SettingsSaveButton { background: #66ddda; color: #092426; border-color: #66ddda; font-weight: 600; }
QPushButton#SettingsSaveButton:hover { background: #8ce9e6; }
QFrame#SettingsDivider { color: #344b62; background: #344b62; max-height: 1px; margin: 12px 0; }
'''


def apply_theme(theme=DEFAULT_THEME_ID, font_key="system", size_key="standard"):
    app = QApplication.instance()
    if app is None: return
    pack = get_theme(theme)
    theme = pack.identifier
    app.setProperty('lumileafTheme', theme)
    # The native macOS title bar follows the application appearance, not QSS.
    app.styleHints().setColorScheme(Qt.ColorScheme.Dark)
    app.setStyle('Fusion')
    palette = QPalette()
    for role, value in {
        QPalette.ColorRole.Window: BACKGROUND,
        QPalette.ColorRole.WindowText: TEXT,
        QPalette.ColorRole.Base: PANEL,
        QPalette.ColorRole.AlternateBase: '#162130',
        QPalette.ColorRole.Text: TEXT,
        QPalette.ColorRole.Button: '#162130',
        QPalette.ColorRole.ButtonText: TEXT,
        QPalette.ColorRole.Highlight: '#305663',
        QPalette.ColorRole.HighlightedText: '#ffffff',
        QPalette.ColorRole.PlaceholderText: '#8294ab',
        QPalette.ColorRole.ToolTipBase: '#1b2d3d',
        QPalette.ColorRole.ToolTipText: TEXT,
        QPalette.ColorRole.Link: ACCENT,
    }.items(): palette.setColor(role, QColor(theme_color(value, theme)))
    app.setPalette(palette)
    apply_font(font_key, size_key)
    arrow = (Path(__file__).resolve().parent.parent / "assets" / "dropdown-arrow.svg").as_posix()
    analysis_arrow = Path(arrow).with_name("analysis-arrow.svg").as_posix()
    step_up = Path(arrow).with_name("step-up.svg").as_posix()
    step_down = analysis_arrow
    skill_check = Path(arrow).with_name("skill-check.svg").as_posix()
    if pack.arrow:
        arrow = analysis_arrow = pack.arrow.as_posix()
    stylesheet = theme_css(STYLESHEET, theme) + '\n' + pack.stylesheet
    family = current_family()
    if family:
        safe_family = family.replace('"', '')
        stylesheet += ('\nQWidget, QLabel#BrandLabel'
                       ' { font-family: "' + safe_family + '"; }')
    stylesheet = scale_stylesheet(stylesheet)
    app.setStyleSheet(stylesheet.replace("__DROPDOWN_ARROW__", arrow)
                      .replace("__STEP_UP__", step_up)
                      .replace("__STEP_DOWN__", step_down)
                      .replace("__SKILL_CHECK__", skill_check)
                      .replace("__ANALYSIS_ARROW__", analysis_arrow))
    from lumileaf.ui.scrollbars import install_hover_scrollbars
    install_hover_scrollbars(app)
