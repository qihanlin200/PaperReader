import unittest

from paperreader.research_agent.evidence_context import citations, supply_pdf_pages
from paperreader.research_agent.materials import normalize_page_citations
from paperreader.research_agent.revisions import edit_blocks, patch_context


class EditorScopeTests(unittest.TestCase):
    def test_shared_references_use_one_hop_and_hide_unavailable_ids(self):
        state = dict(issue_ledger=[dict(block=1, status="待修订")], contract={},
                     draft_blocks=["修改【E1】", "邻接【E2】", "远处【E1】【E3】", "无关【E3】【E4】"])
        self.assertEqual(set(edit_blocks(state)), {1, 2, 3})
        context = patch_context(state, "", {1, 2, 3})
        self.assertEqual(citations(context["blocks"]["B3"]), [1, 3])
        limited = patch_context(state, "", {1, 2})
        self.assertEqual(citations(limited["blocks"]["B3"]), [1])
        self.assertNotIn("B4", limited["blocks"])
        self.assertEqual(state["draft_blocks"][2], "远处【E1】【E3】")

    def test_pdf_group_must_pair_every_marker(self):
        originals = [dict(kind="paper", text="body", page=n) for n in (0, 8)]
        for text in ("【E1，p.1；E2，p.9】", "【E1, p.1; E2, p.9】"):
            self.assertEqual(normalize_page_citations(text, originals, {1, 2}), "p.1【E1】p.9【E2】")
            self.assertIn("引用待验证", normalize_page_citations(text, originals, {1}))
            self.assertIn("引用待验证", normalize_page_citations(text.replace("p.9", "p.8"), originals, {1, 2}))
        self.assertEqual(supply_pdf_pages("bytes【E2】", originals, {2}), "bytes p.9【E2】")
