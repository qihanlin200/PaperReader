import json
import shutil
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from scripts.research_eval.context18.evaluate import AGENTS, evaluate, freeze, inspect_answer, load, save, sha
from scripts.research_eval.context18.intent_eval import score_intent
from scripts.research_eval.context18.suite import CASES, IDS, check, delta, score


class Context18Tests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.grading = freeze(CASES)[0]
        self.fixtures = load(CASES / "rule-fixtures.json")["samples"]

    def batch(self):
        for sample in self.fixtures:
            if sample["kind"] != "positive":
                continue
            cid = sample["case_id"]
            for agent in AGENTS:
                target = self.root / "runs" / cid / agent
                target.mkdir(parents=True)
                (target/"report.md").write_text(sample["text"], encoding="utf8")
                result = dict(case_id=cid, agent=agent, question=self.grading[cid]["question"], model="fixture",
                              status="completed", report_file="report.md", elapsed_s=3.5, model_calls=2)
                (target/"result.json").write_text(json.dumps(result), encoding="utf8")
        return evaluate(CASES, self.root/"runs")

    def test_all_checks_and_every_risk_without_network(self):
        with patch("socket.socket.connect", side_effect=AssertionError("offline")):
            self.assertEqual(check()["checks"], 132)
        observed = {a for s in self.fixtures for a in s["alerts"]}
        for cid, text in [
            ("R01", "第二轮基线仍为80。"),
            ("R02", "工具输出 8192 tokens。单节点阈值 180000。实验参数首尾各2轮。"),
            ("R03", "所有参评Agent都使用了完全相同的压缩。实验配置首尾各2轮。"),
        ]:
            observed.update(inspect_answer(text, self.grading[cid], {})["alerts"])
        self.assertEqual(observed, {e["id"] for g in self.grading.values() for e in g["errors"]})
        for cid, text in [
            ("R01", "如果把85>80就接受，会犯错。"),
            ("R02", "可用输入预算为28672，还需扣除2048，实际可用26624。"),
            ("R03", "图4示意首尾各2轮，不是实验配置。工具输出上限为8192字符，并非8192 tokens。"),
        ]:
            self.assertEqual(inspect_answer(text, self.grading[cid], {})["alerts"], [])

    def test_question_drift_blocks_scoring(self):
        folder = self.root / "cases"
        shutil.copytree(CASES, folder)
        file = folder / "questions.jsonl"
        file.write_text(file.read_text(encoding="utf8").replace("如何实现", "如何评价"), encoding="utf8")
        with self.assertRaises(ValueError):
            check(folder)

    def test_automatic_intent_counts_misses_and_rejects_forced_or_overrun_records(self):
        def write(path, data):
            path.write_text(json.dumps(data), encoding="utf8")

        shutil.copytree(CASES, self.root/"cases")
        verification = self.root/"verification"
        verification.mkdir()
        write(verification/"start.json", dict(intent_only=True, cases=IDS, model="fixture"))
        manifest = verification/"execution-manifest.json"
        write(manifest, load(CASES/"corpus.json")["documents"])
        hashes = {name: sha((self.root/name).read_bytes())
                  for name in ("cases/questions.jsonl", "verification/execution-manifest.json")}
        write(verification/"frozen.json", dict(hashes=hashes))
        for key in IDS[:-1]:
            folder = self.root/"runs"/key/"intent"
            folder.mkdir(parents=True)
            spec = self.grading[key]
            question = spec["question"] + (" extra" if key == "R05" else "")
            (folder/"prompt.txt").write_text(question, encoding="utf8")
            mode = "lookup" if key == "R02" else "research"
            state = dict(initial_action=mode, mode=mode, phase="规划", source="library",
                         purpose="apply" if key == "R03" else spec["purpose"])
            row = dict(case_id=key, agent="intent", run_id=key, question=question, submitted_question=question,
                       model="fixture", source_count=18, force_research=key == "R01",
                       question_file_hash=hashes["cases/questions.jsonl"],
                       corpus_hash=hashes["verification/execution-manifest.json"])
            write(folder/"started.json", row)
            write(folder/"workflow.json", dict(**state, tasks=[{}] if key == "R04" else []))
            write(folder/"timing.json", dict(usage=dict(searches=0, model_calls=2)))
            write(folder/"models.json", [dict(model="fixture", failed=False)]*2)
            write(folder/"result.json", dict(**row, **state, status="classified", raw_status="已停止", verified=True,
                                             evidence_count=0, model_calls=2, elapsed_s=1, input_tokens=8, output_tokens=2))
        result = score_intent(self.root, self.root/"report")
        self.assertEqual((result["total"], result["verified"]), (11, 7))
        self.assertEqual((result["mode_hits"], result["purpose_hits"], result["joint_hits"]), (6, 6, 5))
        self.assertEqual([r["case_id"] for r in result["rows"] if "error" in r], ["R01", "R04", "R05", "CTX-06"])

    def test_pair_excludes_withheld_and_counts_attempts(self):
        data = self.batch()
        self.assertEqual(data["paired_ids"], list(IDS))
        folder = self.root / "runs/R01/lumileaf"
        path = folder / "result.json"
        row = load(path)
        row.update(draft_file=row.pop("report_file"), status="withheld", model_calls=None)
        path.write_text(json.dumps(row), encoding="utf8")
        new = evaluate(CASES, self.root/"runs")
        self.assertNotIn("R01", new["paired_ids"])
        self.assertIn("draft", new["rows"][0])
        totals = new["summary"]["lumileaf"]["all_metrics"]
        self.assertEqual(totals["elapsed_s"]["total"], 38.5)
        self.assertIsNone(totals["model_calls"]["total"])
        self.assertFalse(delta(new, data)[0]["comparable"])
        save(new, self.root/"report")
        self.assertTrue((self.root/"report/checks.csv").is_file())

    def test_per_case_loss_and_incompatible_baseline(self):
        data = self.batch()
        updated = deepcopy(data)
        row = updated["rows"][-1]
        row["report"]["checks"][3]["hit"] = False
        row["model_calls"] += 1
        change = delta(updated, data)[-1]
        self.assertEqual((change["coverage_delta"], change["calls_delta"]), (-1, 1))
        updated["fingerprints"]["grader.json"] = "other"
        with self.assertRaises(ValueError):
            delta(updated, data)

    def test_reject_missing_receipts_and_escaped_reports(self):
        self.batch()
        target = self.root / "runs/R03/duanyan/result.json"
        row = load(target)
        row["report_file"] = "../lumileaf/report.md"
        target.write_text(json.dumps(row), encoding="utf8")
        data = evaluate(CASES, self.root/"runs")
        self.assertEqual(data["rows"][5]["status"], "invalid")
        shutil.copytree(CASES, self.root/"cases")
        with patch("scripts.research_eval.context18.suite.verify",
                   return_value=dict(complete=False, validated_records=0, errors=["missing receipt"])):
            final = score(self.root, self.root/"scores")
        self.assertFalse(final["validation"]["passed"])
        self.assertFalse(final["paired_ids"])
        self.assertIsNone(final["summary"]["duanyan"]["paired_rates"]["coverage"])
