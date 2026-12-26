"""Themes behavior for the main window."""
from pathlib import Path
from PySide6.QtCore import QSize
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from lumileaf.ui.markdown import MarkdownBrowser
from lumileaf.ui.work_rail import menu_symbol_icon
from lumileaf.services.themes import THEMES, get_theme
from lumileaf.ui.theme import apply_theme
from lumileaf.ui.typography import resize_fixed_text_controls
from lumileaf.services.persona import assistant_name

class ThemesMixin:
    def change_theme(self, theme):
        if not isinstance(theme, str) or theme not in THEMES:
            return False
        if theme == self.profile_config["theme"]:
            return True
        try:
            self.library.save_config(dict(self.library.config(), theme=theme))
        except Exception as exc:
            self.error("主题保存失败：" + str(exc))
            return False
        self.profile_config["theme"] = theme
        apply_theme(theme, self.profile_config["font_family"], self.profile_config["font_size"])
        if self.skill_library is not None:
            self.skill_library.refresh_palette()
        self.centralWidget().update()
        self.update_theme_art()
        self.top_bar.setProperty("lumileafBaseHeight", get_theme(theme).header_height)
        resize_fixed_text_controls(self)
        self.view.refresh_theme()
        self.update_chat_avatar()
        for browser in self.findChildren(MarkdownBrowser):
            browser.refresh_theme()
        self.notes.refresh_visible_preview()
        if self.research_workspace is not None and self.research_workspace.report_panel.isVisible():
            self.research_workspace.render_chat()
        return True

    def change_typography(self, font_key, size_key):
        previous = (self.profile_config["font_family"], self.profile_config["font_size"])
        if (font_key, size_key) == previous:
            return True
        try:
            apply_theme(self.profile_config["theme"], font_key, size_key)
            self.library.save_config(dict(self.library.config(), font_family=font_key,
                                          font_size=size_key))
        except Exception as exc:
            apply_theme(self.profile_config["theme"], *previous)
            self.error("字体设置失败：" + str(exc))
            return False
        self.profile_config["font_family"] = font_key
        self.profile_config["font_size"] = size_key
        for root in QApplication.topLevelWidgets():
            resize_fixed_text_controls(root)
        for browser in self.findChildren(MarkdownBrowser):
            browser.refresh_theme()
        self.notes.refresh_visible_preview()
        if self.research_workspace is not None:
            self.research_workspace.refresh_sources()
            if self.research_workspace.report_panel.isVisible():
                self.research_workspace.render_chat()
        self.update_reading_home()
        self.updateGeometry()
        return True

    def change_pdf_follow_theme(self, enabled):
        if self.paper is None:
            return False
        enabled = bool(enabled)
        try:
            self.library.save(dict(self.paper, pdf_follow_theme=enabled))
        except Exception as exc:
            self.error("论文背景设置保存失败：" + str(exc))
            return False
        self.paper["pdf_follow_theme"] = enabled
        self.view.set_follow_theme(enabled)
        self.pdf_color_button.setText("黑白色" if enabled else "主题色")
        return True

    @property
    def reading_assistant_name(self):
        return assistant_name(self.profile_config["theme"])

    def update_theme_art(self):
        for columns, control in self.pdf_layout_buttons.items():
            control.setIcon(menu_symbol_icon(f"pages-{columns}", size=20))
        self.sync_pdf_window_controls()
        pack = get_theme(self.profile_config["theme"])
        self.list.refresh_paper_icons(pack.identifier)
        if self.research_workspace is not None:
            self.research_workspace.refresh_space_icons()
            self.research_workspace.refresh_sources()
        self.work_rail.update()
        self.reading_home.set_theme(pack.identifier)
        self.update_reading_home()
        avatar = pack.avatar if pack.identifier != "dark" else None
        self.sage_card.setVisible(bool(avatar or pack.tagline))
        self.sage_title.setText(pack.assistant_name)
        self.sage_badge.setText(pack.tagline)
        self.sage_badge.setVisible(bool(pack.tagline))
        self.sage_avatar.setVisible(bool(avatar))
        self.sage_avatar.setPixmap(QIcon(str(avatar)).pixmap(QSize(76, 76)) if avatar else QPixmap())
        self.top_bar.setFixedHeight(pack.header_height)
        self.top_bar.set_animation(pack.header_animation, pack.banner_animation)
        self.top_bar.layout().setAlignment(Qt.AlignmentFlag.AlignTop if pack.banner else Qt.AlignmentFlag(0))
        self.top_bar.update()
        inset = pack.panel_inset
        for pane in self.reading_panes:
            pane.layout().setContentsMargins(inset, inset, inset, inset)
        default_mark = Path(__file__).resolve().parent.parent.parent.parent / "assets" / "brand-diamond.svg"
        self.brand_icon.setPixmap(QIcon(str(pack.brand_icon or default_mark)).pixmap(QSize(24, 24)))
        self.question.setPlaceholderText("输入论文分析、原文追问，或继续中断的任务…")
