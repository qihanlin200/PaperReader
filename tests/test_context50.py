"""No models, original PDFs, credentials or external runtimes needed."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from scripts.research_eval.context50 import (INDEX, SIDES, check, digest, fingerprint, handbook,
                                             load, prompt, save, sha)
from scripts.research_eval.context50.live import run_one
from scripts.research_eval.context50.score import check_examples, evaluate, score


class Context50(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_all_50_questions_and_200_rules(self):
        self.assertEqual(sum(check().values()), 50)
        handbook(self.root)
        check_examples(self.root)
        self.assertEqual((self.root/"题册.md").read_text(encoding="utf8").count("参考解示例"),50)
        self.assertNotIn("criteria", (self.root/"questions.jsonl").read_text(encoding="utf8"))

    def test_citations_do_not_supply_numbers(self):
        case = INDEX["C2"]
        ans = "改善 24/56=42.86%，54/596=9.06%。1,350 到 1,103，降幅 18.30%。"
        self.assertEqual(evaluate(case, ans+"【P10：1】")["coverage"],100)
        self.assertEqual(evaluate(case, ans+"[P10:99]")["invalid"],["10.99"])
        self.assertEqual(evaluate(case, ans+"[P10:99]")["coverage"],80)
        self.assertEqual(evaluate(case, "[P10:1] [P24:56] 42.86%")["hits"],0)
        self.assertFalse(evaluate(case, "124/560=42.86%")["checks"][0]["hit"])
        self.assertFalse(evaluate(case, "24/56=22%")["checks"][0]["hit"])

    def test_keep_reference_and_rules_private(self):
        for cid in INDEX:
            self.assertTrue(prompt(cid).endswith(INDEX[cid]["question"]))
            self.assertNotIn("参考解示例", prompt(cid))
            self.assertNotIn("criteria", prompt(cid))

    def batch(self):
        root = self.root
        ids = ["A1","B1"]
        prompts = {cid:digest(prompt(cid).encode()) for cid in ids}
        save(root/"batch.json",dict(suite=fingerprint(), cases=ids, prompts=prompts))
        for cid in ids:
            for side in SIDES:
                folder = root/"runs"/cid/side
                folder.mkdir(parents=True)
                (folder/"prompt.txt").write_text(prompt(cid),encoding="utf8")
                (folder/"answer.md").write_text("仅测试交付。",encoding="utf8")
                meta = dict(case=cid, side=side, batch=sha(root/"batch.json"), prompt=prompts[cid])
                save(folder/"started.json",meta)
                save(folder/"result.json",dict(**meta, verified=True, answer=sha(folder/"answer.md")))

    def test_pair_integrity_and_no_paid_resend(self):
        self.batch()
        with patch("subprocess.run",side_effect=AssertionError("paid call")):
            self.assertEqual(run_one(self.root,{},"A1","gpt",False),"已有记录")
        self.assertEqual(score(self.root)["paired"],2)
        (self.root/"runs/A1/duanyan/prompt.txt").write_text("modified")
        result = score(self.root)
        self.assertEqual(result["paired"],1)
        self.assertEqual(result["total"],2)
        self.assertEqual(result["stats"]["calls"]["n"],0)
        (self.root/"runs/B1/gpt/answer.md").write_text("modified")
        self.assertEqual(score(self.root)["paired"],0)

    def test_blind_review_order_is_stable_and_missing_judgments_rejected(self):
        self.batch()
        score(self.root)
        path = self.root/"reports/blind/template.json"
        data = load(path)
        with self.assertRaises(ValueError):
            score(self.root,path)
        for items in data["reviews"].values():
            for v in items.values():
                v.update(scores=[2]*6,reason="审阅示例")
        save(self.root/"review.json",data)
        result = score(self.root,self.root/"review.json")
        self.assertEqual(result["stats"]["review_score"]["tied"],2)

    def test_regrade_still_rejects_prompt_change(self):
        self.batch()
        b = load(self.root/"batch.json")
        b["prompts"]["A1"] = "changed"
        save(self.root/"batch.json",b)
        with self.assertRaises(ValueError):
            score(self.root,regrade=True)
