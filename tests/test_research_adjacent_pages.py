"""Only unambiguous PDF references can acquire a page locator or an E marker."""
from unittest import TestCase

from paperreader.research_agent.evidence_context import citations
from paperreader.research_agent.materials import normalize_page_citations
from paperreader.research_agent.publication import invalid_citation_blocks


class AdjacentPageTests(TestCase):
    def setUp(self):
        self.rows = [dict(kind="paper", text="original", page=n-1, id=str(i))
                     for i, n in enumerate((5, 13, 27, 15, 9, 28, 3, 4, 8, 3))]
        self.visible = set(range(1, 11))

    def normalize(self, text):
        return normalize_page_citations(text, self.rows, self.visible)

    def test_mixed_order_list_and_explicit_bare_e(self):
        for source, expected in [
            ("【E3】p.27、p.28【E6】", "p.27【E3】、p.28【E6】"),
            ("【E9】p.8、E6 p.28", "p.8【E9】、p.28【E6】"),
            ("p.8【E9】，E6 p.28", "p.8【E9】，p.28【E6】"),
            ("【E3】 P. 27,  E9 p.8、E6 p.28", "p.27【E3】,  p.8【E9】、p.28【E6】"),
        ]:
            with self.subTest(source=source):
                body = "阈值为 15K，依据" + source + "。保留 5 轮。"
                result = "阈值为 15K，依据" + expected + "。保留 5 轮。"
                self.assertEqual(self.normalize(body), result)
                self.assertEqual(self.normalize(result), result)

    def test_consecutive_locators_cannot_slide_one_reference(self):
        for source, expected in [
            ("【E7】p.3【E8】p.4【E1】p.5", "p.3【E7】p.4【E8】p.5【E1】"),
            ("API【E7】p.3【E8】p.4【E1】p.5", "APIp.3【E7】p.4【E8】p.5【E1】"),
            ("p.3【E7】p.4【E8】CPU", "p.3【E7】p.4【E8】CPU"),
            ("【E10】p.3【E4】p.15", "p.3【E10】p.15【E4】"),
            ("【E7】 p.3 【E8】 p.4", "p.3【E7】 p.4【E8】"),
        ]:
            with self.subTest(source=source):
                self.assertEqual(self.normalize(source), expected)
                self.assertEqual(self.normalize(expected), expected)
                self.assertEqual(citations(expected), citations(source))
                self.assertFalse(invalid_citation_blocks([expected], self.visible))

    def test_one_bad_member_blocks_the_whole_list(self):
        for text in ("【E3】p.28、p.27【E6】", "【E3】p.28、p.28【E6】",
                     "【E3】p.27、E6 p.27", "【E3】p.27、E6 p.28–29", "【E3】p.27、E6 p.28.5",
                     "【E3】p.27、E6 p.028", "【E3】p.27、p.0【E6】", "【E3】p.27、p.28【E6】【E7】",
                     "【E3】p.27、6 p.28", "【E3】p.27、B6 p.28", "【E3】p.27、I6 p.28",
                     "【E3】p.27、E06 p.28", "【E3】p.27、E0 p.28", "【E3】p.27、E999 p.28",
                     "【E3】p.27、E6p.28", "pp.27【E3】、E6 p.28", "【E7】p.4【E8】p.3", "p.4【E7】p.3【E8】",
                     "p.3【E7】p.4【E8】p.6【E1】", "【E7】p.3【E8】p.4【E1】p.6"):
            with self.subTest(text=text):
                answer = self.normalize("已有依据【E1】。第二条" + text)
                self.assertEqual(invalid_citation_blocks([answer], self.visible), {1})
                self.assertNotIn(6, citations(answer))

    def test_visible_original_required_for_each_item(self):
        for ref in (3, 6):
            for bad in (None, dict(kind="text"), dict(text=" "), dict(level="题录"), dict(page=None)):
                with self.subTest(ref=ref, bad=bad):
                    self.setUp()
                    if bad is None:
                        self.visible.remove(ref)
                    else:
                        self.rows[ref-1].update(bad)
                    for source in ("【E3】p.27、E6 p.28", "【E3】p.27、p.28【E6】",
                                   "p.27【E3】p.28【E6】", "【E3】p.27【E6】p.28"):
                        self.assertIn("〔引用待验证〕", self.normalize(source))

    def test_unanchored_text_and_original_group_syntax_are_unchanged(self):
        for text in ("E3 p.27、E6 p.28", "模型 E6 p.28", "3 p.27", "B3 p.27", "【E3】p.27",
                     "【E3】p.27、另见 E6 p.28", "【E3】p.27、\nE6 p.28",
                     "p.27、p.28【E3】【E6】", "p.27, p.28 【E3】 【E6】", "【E3】【E6】"):
            with self.subTest(text=text):
                self.assertEqual(self.normalize(text), text)
        self.assertIn("〔引用待验证〕", self.normalize("p.27、p.28【E6】"))
