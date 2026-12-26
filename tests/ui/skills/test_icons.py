"""Bundled artwork and offline matching in the capability library."""
from dataclasses import replace
from unittest.mock import patch

from lumileaf.research_agent.capabilities import CATALOG, DOMAIN_ICONS, domain_entry
from lumileaf.ui.capability_icons import ICON_DIR, NAMES, artwork, catalog_artwork, icon_color, icon_name
from tests.ui.base import WindowTestCase


class CapabilityIconTests(WindowTestCase):
    def test_local_pack_contains_only_selected_resources(self):
        self.assertEqual({p.stem for p in ICON_DIR.glob("*.svg")}, NAMES)
        self.assertEqual(len(NAMES), 50)
        self.assertTrue((ICON_DIR / "LICENSE").is_file())

    def test_builtin_entries_keep_original_icons_without_reading_lucide(self):
        domains = [domain_entry(dict(id=key, origin="builtin", description="", when=""))
                   for key in DOMAIN_ICONS]
        with patch("lumileaf.ui.capability_icons.artwork") as lucide:
            for item in [*CATALOG.values(), *domains]:
                self.assertIsNone(icon_name(item))
                pixmap, _ = catalog_artwork(item)
                self.assertFalse(pixmap.isNull())
            lucide.assert_not_called()
        self.assertEqual(CATALOG["method.impl"].icon, "skills")
        self.assertEqual(CATALOG["mcp.git"].icon, "branch")

    def test_custom_and_imported_skills_use_local_keywords(self):
        custom = replace(CATALOG["method.impl"], id="user." + "0" * 32,
                         name="PDF翻译", icon="../other", description="代码")
        self.assertEqual(icon_name(custom), "languages")
        with patch("lumileaf.services.network.complete") as model:
            pixmap, _ = catalog_artwork(custom)
            self.assertEqual(pixmap.toImage(), artwork("languages", icon_color("languages")).toImage())
            model.assert_not_called()
        self.assertEqual(icon_name(replace(custom, name="mail")), "code-xml")
        imported = domain_entry(dict(id="data-analysis", origin="user", description="阅读论文", when=""))
        self.assertEqual(icon_name(imported), "chart-column")
        self.assertEqual(icon_name(replace(imported, name="my-project", description="撰写笔记")), "notebook-pen")
        for category, expected in (("method", "layers"), ("domain", "layers"), ("tool", "wrench"), ("mcp", "plug")):
            item = replace(custom, category=category, name="mail", description="unrelated")
            self.assertEqual(icon_name(item), expected)

    def test_capability_button_stays_visible_after_click_even_if_svg_is_blank(self):
        from PySide6.QtCore import Qt
        from PySide6.QtSvg import QSvgRenderer
        from PySide6.QtTest import QTest
        from lumileaf.ui import work_rail

        self.addCleanup(work_rail._capability_icon.cache_clear)
        self.window.show()
        button = self.window.skills_rail_button
        for theme in ("dark", "cat", "naruto"):
            self.window.change_theme(theme)
            self.window.show_reader()
            self.app.processEvents()
            QTest.mouseClick(button, Qt.MouseButton.LeftButton)
            self.app.processEvents()
            self.assertTrue(button.property("active"))
            self.assertIs(self.window.workspace_stack.currentWidget(), self.window.skill_library)

            def check_visible():
                image = button.grab().toImage()
                # Only the middle of the button, excluding the focus ring and border.
                side = image.width()
                center = range(side // 4, 3 * side // 4)
                bright = sum(image.pixelColor(x, y).value() > 160 for x in center for y in center)
                self.assertGreater(bright, len(center) ** 2 // 12, theme)

            check_visible()
            for svg in (QSvgRenderer(), QSvgRenderer(b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"/>')):
                with patch.object(work_rail, "QSvgRenderer", return_value=svg):
                    work_rail._capability_icon.cache_clear()
                    check_visible()
                work_rail._capability_icon.cache_clear()

    def test_all_icons_visible_and_distinct_in_each_theme(self):
        for theme in ("dark", "naruto", "cat"):
            self.window.change_theme(theme)
            shapes = set()
            for name in NAMES:
                pixmap = artwork(name, icon_color(name))
                self.assertEqual(pixmap.deviceIndependentSize().width(), 22)
                image = pixmap.toImage()
                mask = bytes(image.pixel(x, y) >> 24 for y in range(44) for x in range(44))
                self.assertTrue(any(mask), (theme, name))
                self.assertNotIn(mask, shapes, (theme, name))
                shapes.add(mask)
