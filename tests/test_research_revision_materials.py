import unittest

from paperreader.research_agent.nodes.summarize import revision_view
from paperreader.research_agent.revisions import patch_draft


class RevisionMaterials(unittest.TestCase):
    def setUp(self):
        self.evidence = [dict(kind="paper", text=letter * 13000) for letter in "abc"]
        self.state = dict(tasks=[], contract={}, draft_blocks=["原设置【E1】"],
                          issue_ledger=[dict(id="I01", block=1, status="待修订")])

    def view(self, config):
        return revision_view(self.state, self.evidence, [2, 1], [2], {1, 2, 3},
                             lambda *_: None, config)

    def test_original_and_new_passage_together_without_unrelated_page(self):
        body, view = self.view(dict(max_input_tokens=12000))
        self.assertEqual(view["visible"], [2, 1])
        self.assertEqual(view["skipped"], [3])
        self.assertNotIn("【E3】", body)
        self.assertIn("【E1】", body)
        self.assertIn("【E2】", body)
        for reply, ok in (("误引【E3】", False), ("补充【E1】【E2】", True)):
            edited = patch_draft(self.state, body, set(view["visible"]), lambda *_: reply,
                                 evidence=self.evidence)
            self.assertEqual(bool(edited), ok)

    def test_window_and_metadata_do_not_grant_visibility(self):
        body, view = self.view(dict(max_input_tokens=5100))
        self.assertEqual(view["visible"], [2])
        self.assertNotIn("【E1】", body)
        self.evidence[0].update(level="题录")
        _, view = self.view({})
        self.assertNotIn(1, view["visible"])
