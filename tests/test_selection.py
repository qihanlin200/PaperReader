import unittest

from paperreader.ui.selection import paragraph_words, without_page_folios


class ParagraphSelectionTests(unittest.TestCase):
    def test_cross_page_selection_omits_only_isolated_margin_folio(self):
        words = [
            (40, 80, 75, 95, '2026', 0, 0, 0),
            (40, 105, 65, 120, '42', 0, 1, 0),
            (140, 235, 155, 250, '4', 1, 0, 0),
            (40, 235, 65, 250, '5', 2, 0, 0),
        ]
        self.assertEqual(without_page_folios(words, 300, 260),
                         [words[0], words[1], words[3]])

    def test_paragraphs_merged_into_one_pdf_block(self):
        for indent, gap in ((11, 0), (0, 8)):
            with self.subTest(indent=indent, gap=gap):
                lines = [
                    (60, 50, 260, "Games provide a controlled setting"),
                    (50, 64, 260, "The first paragraph continues"),
                    (50, 78, 160, "Figure 1 illustrates this role."),
                    (50 + indent, 92 + gap, 260, "This setting raises a natural question"),
                    (50, 106 + gap, 250, "The second paragraph continues"),
                ]
                # Simulate PyMuPDF assigning all five lines to block zero.
                words = [(x, y, right, y + 12, text, 0, i, 0)
                         for i, (x, y, right, text) in enumerate(lines)]
                for clicked in words[:3]:
                    self.assertEqual(paragraph_words(words, clicked), words[:3])
                for clicked in words[3:]:
                    self.assertEqual(paragraph_words(words, clicked), words[3:])

    def test_uniform_wide_line_spacing_stays_one_paragraph(self):
        words = [(50, y, 260, y + 10, f"Line {i}", 0, i, 0)
                 for i, y in enumerate((50, 68, 86, 104))]
        self.assertEqual(paragraph_words(words, words[2]), words)
