from unittest import TestCase

from paperreader.research_agent.evidence_context import requests_pages, supply_pdf_pages
from paperreader.research_agent.materials import normalize_page_citations


class OutputPageTests(TestCase):
    def test_visible_markers_get_pages_once(self):
        rows = [dict(kind="paper", page=i, text="可回读") for i in (4, 10)]
        text = "设置【E1】【E2】，后文【E1】。"
        annotated = supply_pdf_pages(text, rows, {1, 2})
        self.assertEqual(annotated, "设置p.5【E1】p.11【E2】，后文p.5【E1】。")
        self.assertEqual(supply_pdf_pages(annotated, rows, {1, 2}), annotated)
        self.assertEqual(normalize_page_citations(annotated, rows, {1, 2}), annotated)
        self.assertEqual(supply_pdf_pages("见【E1】p.5", rows, {1}), "见【E1】p.5")

    def test_only_cited_original_pdf_with_explicit_request(self):
        self.assertTrue(requests_pages("请在关键结论旁标明 PDF 页码"))
        for question in ("解释", "不需要标注页码", "omit page numbers"):
            self.assertFalse(requests_pages(question))
        rows = [dict(kind="paper", page=3, text="全文"), dict(kind="web", page=8, text="网页"),
                dict(kind="paper", page=7, text="摘要", level="题录"), dict(kind="paper", text="页码未知")]
        text = "无来源 E1、【E1】【E2】【E3】【E4】【E5】"
        self.assertEqual(supply_pdf_pages(text, rows, {2, 3, 4}), text)
        invalid = normalize_page_citations("见 p.5【E1】", rows, {1})
        self.assertIn("引用待验证", supply_pdf_pages(invalid, rows, {1}))
