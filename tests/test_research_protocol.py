"""Review forms must never assign one namespace's input to another."""
from copy import deepcopy
import json
from unittest import TestCase
from unittest.mock import Mock

from paperreader.research_agent.publication import ReviewFormatError, release, GoalMappingError, ConflictFormatError
from paperreader.research_agent.review_protocol import bind_review, read_record, repair_metadata
from paperreader.research_agent.revisions import patch_draft


class ReviewProtocolTests(TestCase):
    def setUp(self):
        self.context = dict(goals=[dict(id=3), dict(id=8)], ledger=[dict(id="I12")],
                            conflicts=[dict(id="C04", refs=[2])], evidence="", citations={},
                            blocks={"B1": "甲【E1】", "B2": "乙【E2】"})
        self.reply = dict(verdict="PASS", covers_request=True, coverage=[[1], [2]],
                          conflict_checks=[dict(blocks=[2], reason="已限定条件")])

    def release(self, reply):
        return release(bind_review(reply, self.context), self.context["goals"],
                       list(self.context["blocks"].values()), {1, 2}, self.context["conflicts"])

    def test_identical_output_across_unambiguous_numeric_encodings(self):
        expected = self.release(self.reply)
        self.assertEqual(set(expected["checked"]), {3, 8})
        self.assertEqual(set(expected["closed"]), {"C04"})
        for first in (1, "1", "B1", " B1 "):
            for second in (2, "2", "B2"):
                for conflict in (2, "2", "B2"):
                    reply = dict(self.reply, coverage=[[first], [second]],
                                 conflict_checks=[dict(blocks=[conflict], reason="已限定条件")])
                    self.assertEqual(self.release(reply), expected)

    def test_wrong_namespace_bad_shape_or_unresolved_conflict_cannot_pass(self):
        for change in (dict(coverage=[[1]]), dict(coverage=[[1], [2], []]), dict(checks=[]),
                       dict(coverage=[[True], [2]]), dict(coverage=[[1], [3]]),
                       dict(coverage=[["1", "B1"], [2]]), dict(coverage=[["E1"], [2]]),
                       dict(coverage=[[1], []]), dict(conflict_checks=[]), dict(conflict_checks=[None]),
                       dict(conflict_checks=[dict(id="I12", blocks=[2], reason="冒用")]),
                       dict(conflict_checks=[dict(blocks=[1], reason="无关")])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.release(dict(self.reply, **change))

    def test_json_requires_one_unambiguous_record(self):
        self.assertEqual(read_record('```json\n{"verdict":"REWORK"}\n```'), dict(verdict="REWORK"))
        for text in ('{"verdict":"REWORK","verdict":"PASS"}', '{"a":{"b":0,"b":1}}',
                     '{"verdict":"PASS"}{}', '[]', '{"verdict":'):
            with self.subTest(text=text), self.assertRaises(ReviewFormatError):
                read_record(text)

    def test_rework_ignores_unused_publication_fields_and_uses_only_open_edits(self):
        reply = dict(verdict="REWORK", coverage=[], conflict_checks=[], cleared=[True],
                     issues=[dict(block=2, reason="步骤不完整")])
        result = bind_review(reply, self.context)
        self.assertEqual(result["resolved"], ["I12"])
        self.assertEqual(result["issues"], reply["issues"])
        self.assertFalse({"checks", "resolutions"} & result.keys())
        with self.assertRaises(ReviewFormatError):
            bind_review(dict(reply, cleared=["I12"]), self.context)

    def test_mapping_and_conflict_repairs_have_disjoint_write_sets(self):
        original = bind_review(self.reply, self.context)
        before = deepcopy(original)
        model = Mock(return_value=json.dumps(dict(
            mapping=[dict(goal=3, blocks=[2]), dict(goal=8, blocks=[1])],
            resolutions=[dict(id="C04", blocks=[2], reason="替换理由")])))
        fixed = repair_metadata(original, self.context, GoalMappingError(8, "缺依据"), model)
        self.assertEqual(fixed["resolutions"], original["resolutions"])
        self.assertEqual([row["blocks"] for row in fixed["checks"]], [["B1"], ["B1"]])
        fixed = repair_metadata(original, self.context, ConflictFormatError("冲突记录"), model)
        self.assertEqual(fixed["checks"], original["checks"])
        self.assertEqual(fixed["resolutions"][0]["reason"], "替换理由")
        self.assertEqual(original, before)

    def test_replacement_rows_apply_atomically_to_the_selected_blocks(self):
        state = dict(draft_blocks=["一", "二", "三"], contract={},
                     issue_ledger=[dict(id=f"I{i}", block=i, status="待修订") for i in (3, 1)])
        for texts in (["漏项"], ["多", "余", "项"], ["合法", "错引【E9】"], ["正确", None]):
            before = deepcopy(state)
            self.assertIsNone(patch_draft(state, "", {1}, Mock(return_value=json.dumps(dict(replacements=texts)))))
            self.assertEqual(state, before)
        output = patch_draft(state, "", {1}, Mock(return_value='{"replacements":["甲","丙"]}'))
        self.assertEqual(output, "甲\n\n二\n\n丙")
