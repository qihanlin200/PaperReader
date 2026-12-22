"""PDF drag selections must not pick up a perpendicular arXiv stamp."""
import unittest

import fitz
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from paperreader.ui.pdf import PageView


class PDFDirectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.doc = fitz.open()
        self.addCleanup(self.doc.close)
        self.page = self.doc.new_page(width=450, height=550)
        self.stamp = "arXiv:2510.04618v3 [cs.LG] 29 Mar 2026"
        self.page.insert_text((32, 386), self.stamp, fontsize=17, rotate=90)
        self.lines = [f"Line{i} of the paper abstract." for i in range(15)]
        self.page.insert_text((120, 104), "\n".join(self.lines), fontsize=14)
        self.view = PageView()
        self.addCleanup(self.view.close)
        self.view.scale = 2.34
        self.view.display(self.page, [])
        self.view.show()

    def position(self, x, y):
        point = fitz.Point(x, y) * self.page.rotation_matrix
        return QPoint(round(point.x * self.view.scale), round(point.y * self.view.scale))

    def drag(self, start, end):
        QTest.mousePress(self.view, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(self.view, end)
        preview = self.view.selected()
        QTest.mouseRelease(self.view, Qt.MouseButton.LeftButton, pos=end)
        self.assertEqual(preview, self.view.selected())
        return preview

    def test_body_selection_ignores_side_stamp_in_both_directions(self):
        for angle in (0, 90):
            self.page.set_rotation(angle)
            self.view.display(self.page, [])
            body = [w for w in self.view.words if w[0] > 100]
            first, last = body[0], body[-1]
            start = self.position(first[0]+.5, (first[1]+first[3])/2)
            end = self.position(last[2]-.5, (last[1]+last[3])/2)
            for a, b in ((start, end), (end, start)):
                with self.subTest(angle=angle, forward=a == start):
                    text, rects = self.drag(a, b)
                    self.assertEqual(text, "\n".join(self.lines))
                    self.assertEqual(len(rects), len(self.lines))
                    self.assertTrue(all(rect[0] > 100 for rect in rects))

    def test_stamp_can_still_be_selected_directly(self):
        side = [w for w in self.view.words if w[0] < 50]
        start = self.position(25, max(w[3] for w in side)-.4)
        end = self.position(25, min(w[1] for w in side)+.4)
        for a, b in ((start, end), (end, start)):
            text, rects = self.drag(a, b)
            self.assertEqual(text, self.stamp)
            self.assertTrue(all(rect[2] < 50 for rect in rects))

    def test_column_detection_ignores_the_rotated_stamp(self):
        with fitz.open() as doc:
            page = doc.new_page(width=600, height=500)
            page.insert_text((32, 380), self.stamp, fontsize=17, rotate=90)
            for i in range(12):
                for x, prefix in ((70, "LEFT"), (330, "RIGHT")):
                    page.insert_text((x, 120 + 17*i), f"{prefix}{i} words in this column.")
            view = PageView()
            self.addCleanup(view.close)
            view.display(page, [])
            for prefix, other in (("LEFT", "RIGHT"), ("RIGHT", "LEFT")):
                def point(index):
                    word = next(word for word in view.words if word[4] == f"{prefix}{index}")
                    return QPoint(round((word[0]+2)*view.scale),
                                  round((word[1]+word[3])/2*view.scale))
                view.anchor, view.endpoint = point(0), point(11)
                text, rects = view.selected()
                self.assertIn(prefix+"5", text)
                self.assertNotIn(other, text)
                self.assertTrue(all(rect[0] > 50 for rect in rects))

    def test_whole_page_in_cross_page_drag_omits_stamp(self):
        self.view.select_all_columns = True
        self.view.anchor = QPoint(0, -2)
        self.view.endpoint = QPoint(0, self.view.height()+2)
        text, rects = self.view.selected()
        self.assertEqual(text, "\n".join(self.lines))
        self.assertTrue(all(rect[0] > 100 for rect in rects))
