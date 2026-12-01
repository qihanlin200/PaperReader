import unittest
from paperreader.ui.note_cards import note_template, split_note_cards


class NoteCardTemplateTests(unittest.TestCase):
    def test_templates_keep_full_markdown_and_metadata(self):
        body = '### 为什么？\n\n**完整回答**\n\n```python\nprint(1)\n```\n\n---\n\n结论'
        source = note_template('question', body, page=8)
        cards = split_note_cards(source)
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0][2]['kind'], 'question')
        self.assertEqual(cards[0][2]['page'], 8)
        self.assertEqual(cards[0][3], body)
        self.assertTrue(cards[0][2]['created'])

    def test_legacy_notes_survive_appending_cards(self):
        legacy = '# 旧笔记\n\n---\n\n保留原文\n\n'
        new = note_template('annotation', '批注正文', page=0)
        cards = split_note_cards(legacy + new)
        self.assertEqual(cards[0][3], legacy)
        self.assertEqual(cards[1][3], '批注正文')
        self.assertEqual((legacy + new)[cards[1][0]:cards[1][1]], new)

    def test_markers_inside_code_are_not_card_boundaries(self):
        source = '```html\n' + note_template('personal', '代码中的模板') + '\n```'
        self.assertEqual(len(split_note_cards(source)), 1)
        self.assertEqual(split_note_cards(source)[0][3], source)
