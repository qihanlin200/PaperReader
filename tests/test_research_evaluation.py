"""Normal test discovery includes the offline benchmark. No model configuration is loaded."""
import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from lumileaf.research_agent.storage import content_id
from scripts.research_eval.fixtures import CASES, samples
from scripts.research_eval.history import history_samples, load_run, reader_scores, validate_rubric
from scripts.research_eval.metrics import compare, performance, quality, summarize
from scripts.research_eval.report import baseline_stack, change_baseline, make_report, save_report, selected


class EvaluationTests(TestCase):
    def test_offline_cases_include_rejections_order_and_cache(self):
        with patch("socket.socket.connect", side_effect=AssertionError("network disabled")) as connect:
            rows = list(samples())
        connect.assert_not_called()
        self.assertEqual(len(rows), 4 * len(CASES))
        self.assertEqual([(r["key"], r["issues"]) for r in rows if r["issues"]], [])
        self.assertTrue(all(row["actual_calls"] == 0 for row in rows))
        by_id = {r["key"]: r for r in rows}
        self.assertEqual(by_id["selection/reverse/cold/1"]["calls"], 7)
        self.assertEqual(by_id["implementation/normal/cold/1"]["cache_rate"], 0)
        self.assertEqual(by_id["implementation/normal/warm/1"]["cache_rate"], 1)
        for case in ("wrong_ref", "omission", "empty", "budget"):
            self.assertEqual(by_id[case + "/normal/cold/1"]["status"], "未发布")
        self.assertEqual(by_id["repair/reverse/cold/1"]["revisions"], 1)
        self.assertEqual(by_id["repair/reverse/cold/1"]["calls"], 7)  # Includes layout.
        self.assertEqual(by_id["repair/reverse/cold/1"]["goal_coverage"], 0)
        self.assertEqual(by_id["verification/reverse/cold/1"]["condition_retention"], 1)

    def test_cost_requires_complete_provider_data_and_latency_is_wall_time(self):
        request = dict(start_ms=5, first_ms=6, elapsed_ms=90, usage=dict(prompt_tokens=10, completion_tokens=20))
        timing = dict(requests=[request, deepcopy(request)], elapsed_ms=125)
        run = dict(workflow=dict(usage=dict(model_calls=5), timing=timing), usage_before=dict(model_calls=3))
        data = performance(run, [1, 2])
        self.assertEqual(data["calls"], 2)
        self.assertEqual((data["elapsed_ms"], data["provider_ms"], data["first_chunk_ms"]), (125, 180, 11))
        self.assertEqual(data["estimated_cost"], .0001)
        timing["requests"][0]["usage"].pop("completion_tokens")
        self.assertIsNone(performance(run, [1, 2])["estimated_cost"])
        self.assertIsNone(performance({})["calls"])

    def test_annotations_check_conditions_and_attribution_in_the_same_block(self):
        text = "窗口 128【E1】。\n\n结果 65【E2】。"
        run = dict(answer=text, status="已完成", evidence=[dict(id="a", page=1), dict(id="b", page=1)],
                   workflow=dict(publication=dict(answer_id=content_id(text), cited=[1,2], verdict="PASS")))
        label = dict(facts=[dict(source="a", page=2, terms=["65"], conditions=["128"])])
        result = quality(run, label)
        self.assertEqual(result["fact_match"], 1)
        self.assertEqual(result["wrong_source"], 1)
        self.assertIn("attribution", result["issues"])
        label["facts"][0]["source"] = "b"
        self.assertEqual(quality(run, label)["issues"], ["condition_retention"])
        run["answer"] += "未经批准的内容"
        self.assertIn("publication", quality(run)["issues"])

    def test_reader_scores_bind_to_exact_output_and_keep_disagreement(self):
        ratings = dict(answer_hash="hash", scores=[dict(a=2, b=1), dict(a=2, b=0)])
        score = reader_scores("hash", ratings)
        self.assertEqual((score["reader_score"], score["disagreements"]), (.625, 1))
        with self.assertRaises(ValueError):
            reader_scores("edited", ratings)
        ratings["scores"][0]["a"] = 3
        with self.assertRaises(ValueError):
            reader_scores("hash", ratings)

    def test_numeric_labels_ignore_citation_numbers_and_invalid_annotations(self):
        run = dict(status="已完成", answer="上升 14 点，差值为 0.4【E4】。")
        self.assertFalse(quality(run, dict(require={"batch": ["4"]}))["dimensions"]["batch"])
        for invalid in (dict(require={"x": "a"}), dict(facts=[dict(source="a", terms=[])]),
                        dict(facts=[dict(source="a", terms=["b"], page=0)]), dict(unknown=True)):
            with self.assertRaises(ValueError):
                validate_rubric(invalid)

    def test_read_only_history_does_not_export_private_content_or_execute_requests(self):
        run = dict(id="offline-id", sources=["a"], question="私有问题", answer="私有草稿", status="未发布",
                   evidence=[dict(id="a", kind="text", text="private patch", title="private title")],
                   workflow=dict(tasks=[dict(query="patch", question="patch")]),
                   trace_models={"1": dict(messages=[dict(content="private patch")])},
                   trace_nodes={"1":"task-1"})
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "archive.json"
            path.write_text(json.dumps([dict(id="p", sources=[dict(id="a")], runs=[run])]))
            original = path.read_bytes()
            report = make_report(history_samples(load_run(path, "offline"), {1:[1]}, None, {}), "history")
            self.assertFalse(report["passed"])
            self.assertEqual(report["rows"][1]["sent"], [1])
            self.assertEqual(report["rows"][1]["historical_matches"], [1])
            self.assertEqual(path.read_bytes(), original)
            for text in ("private", "私有问题", "私有草稿"):
                self.assertNotIn(text, json.dumps(report, ensure_ascii=False))
            with self.assertRaises(ValueError):
                load_run(path, "not-there")
            path.write_text(json.dumps([dict(id="p", sources=[], runs=[run])]))
            with self.assertRaises(ValueError):
                load_run(path, "offline")

    def test_negative_transfer_blocks_promotion_even_if_total_calls_fall(self):
        rows = [dict(key=name, mode="fixture", split="holdout", cache="cold", fixture=name,
                     status="已完成", calls=6, issues=[]) for name in ("a","b")]
        old = make_report(rows, "separate")
        new = deepcopy(rows)
        new[0]["calls"] = 3
        new[1]["calls"] = 7
        result = make_report(new, "merged", baseline=old)
        self.assertFalse(result["passed"])
        self.assertEqual(result["differences"][1]["regressions"], ["calls"])
        result["rows"][1]["fixture"] = "changed"
        with self.assertRaises(ValueError):
            compare(old, result)
        rows[1].update(status="达到时间上限", issues=["timeout"])
        self.assertEqual(summarize(rows)["completion_rate"], .5)

    def test_baseline_rolls_back_without_deleting_reports(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            rows = [dict(key=f"{case}/{order}/{cache}/{n}", mode="fixture", split="dev", fixture=case,
                         cache=cache, status="已完成", calls=6, issues=[])
                    for case in CASES for order in ("normal", "reverse")
                    for cache in ("cold", "warm") for n in (1, 2, 3)]
            first = save_report(root, make_report(rows, "separate"))
            change_baseline(root, first)
            rows[0]["calls"] = 5
            second = save_report(root, make_report(rows, "merged"))
            change_baseline(root, second)
            with self.assertRaises(ValueError):
                change_baseline(root, first)
            self.assertEqual(change_baseline(root), first.name)
            self.assertEqual(selected(root, baseline_stack(root))["strategy"], "separate")
            self.assertTrue((second / "report.md").exists())
