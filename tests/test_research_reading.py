"""Offline tests of model-directed PDF reading, source bounds and final input visibility."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

import fitz

from lumileaf.research_agent.catalog import catalog_window, document_ids
from lumileaf.research_agent.decisions import valid_plan
from lumileaf.research_agent.evidence_context import evidence_view, local_context
from lumileaf.research_agent.materials import assemble, missed_pages, segment, supplement_refs
from lumileaf.research_agent.material_excerpts import excerpt_text
from lumileaf.research_agent.nodes.evaluate import evaluate_node
from lumileaf.research_agent.nodes.subtask import commit_result
from lumileaf.research_agent.operations import RunLimit, answer_question, collect_local
from lumileaf.research_agent.paper_reading import Paper, navigation, reading_requests
from lumileaf.research_agent.service import prepare_run
from lumileaf.research_agent.workflow import execute


class ReadingTests(TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.limit = RunLimit()

    def pdf(self, pages, headings=(), name="paper"):
        path = self.root / (name + ".pdf")
        with fitz.open() as doc:
            for text in pages:
                page = doc.new_page()
                if text:
                    page.insert_text((40, 80), text)
            if headings:
                doc.set_toc(list(headings))
            doc.save(path)
        return dict(id=name, title=name, kind="paper", path=str(path))

    def read(self, src, *actions, query=""):
        return self.limit.papers.lookup(src, query, self.limit, actions)

    def test_outline_navigation_boundary_pages_and_rects(self):
        src = self.pdf(["intro", "change one field", "controlled comparison", "footnote"],
                       [[1, "Introduction", 1], [1, "Field Updates", 2], [1, "Ablation", 3]])
        self.assertIn("2 Field Updates", navigation([(1, src)], self.limit.check))
        rows, notes, _ = self.read(src, dict(mode="section", query="Field Updates"),
                                   dict(mode="section", query="Ablation"))
        self.assertEqual(notes, [])
        self.assertEqual([r["page"] for r in rows], [1, 2, 3])
        self.assertEqual(rows[1]["priority"][0], 0)
        self.assertEqual(rows[1]["heading"], "Ablation")
        self.assertEqual(len(rows[0]["rects"][0]), 4)

    def test_bookmark_precedes_two_printed_sections_on_same_page(self):
        src = self.pdf(["preamble", "Edit Buffer\nCache failed edits.\nUpdate Gate\nReplay the task."],
                       [[1, "Edit Buffer", 1], [1, "Update Gate", 2]])
        rows, _, _ = self.read(src, dict(mode="section", query="Edit Buffer"),
                              dict(mode="section", query="Update Gate"))
        self.assertEqual(rows[0]["page"], 1)
        self.assertEqual([t["heading"] for t in rows[0]["targets"]], ["Edit Buffer", "Update Gate"])
        self.assertEqual(rows[0]["block_ends"][-1], len(rows[0]["text"]))

    def test_pdf_block_longer_than_search_chunk_stays_intact(self):
        src = self.pdf(["mechanism " * 7 + "\n" + ("one wrapped line " * 4 + "\n") * 21])
        rows, _, _ = self.read(src, dict(mode="section", query="mechanism"))
        row = rows[0]
        self.assertGreater(len(row["text"]), 900)
        self.assertEqual(row["block_ends"], [len(row["text"])])
        self.assertFalse(assemble([dict(row, **src)], 1200, "mechanism")[0])

    def test_no_outline_table_number_algorithm_continuation_and_missing(self):
        src = self.pdf(["Table 10: wrong", "Table 1: group and unit", "continued values\nfootnote",
                        "Algorithm 2: compiler", "Appendix B: validation"])
        rows, _, _ = self.read(src, dict(mode="table", query="表 1"))
        self.assertEqual([r["page"] for r in rows], [1, 2])
        self.assertIn("footnote", rows[1]["text"])
        for mode, query, page in [("algorithm", "算法 2", 3), ("appendix", "附录 B", 4)]:
            rows, _, _ = self.read(src, dict(mode=mode, query=query))
            self.assertEqual(rows[0]["page"], page)
        rows, notes, _ = self.read(src, dict(mode="table", query="Table 2"))
        self.assertEqual(rows, [])
        self.assertIn("未定位", notes[0])

    def test_full_read_empty_page_and_bounded_continuation(self):
        src = self.pdf(["one", "", "three"])
        rows, notes, _ = self.read(src, dict(mode="full"))
        self.assertEqual([r["page"] for r in rows], [0, 2])
        self.assertIn("第 2 页无可提取文字", notes[0])
        src = self.pdf([str(n) for n in range(12)], name="large")
        rows, notes, _ = self.read(src, dict(mode="full"))
        self.assertEqual(len(rows), 8)
        self.assertIn("9–12", notes[0])
        rows, notes, hit = self.read(src, dict(mode="pages", start=9, end=12))
        self.assertTrue(hit)
        self.assertEqual(rows[-1]["text"], "11")

    def test_reference_cache_is_run_local_and_replacement_sensitive(self):
        src = self.pdf(["Compression algorithm for historical records"])
        with patch.object(Paper, "build", wraps=Paper.build) as build:
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(lambda _: self.read(src, query="压缩算法"), range(2)))
            self.assertEqual(build.call_count, 1)
            self.assertIn("Compression", results[0][0][0]["text"])
            self.pdf(["Entirely different: integrity checks."])
            self.assertFalse(self.read(src, query="压缩算法")[0])
            self.assertEqual(build.call_count, 2)

    def test_automatic_selection_covers_complementary_objects_in_either_order(self):
        primary = self.pdf(["Background", "How it works", "Isolated effect", "Parameter scan"],
                           [[1, "Introduction", 1], [1, "Architecture", 2], [1, "Ablation", 3],
                            [1, "Sensitivity analysis", 4]], name="waveguide")
        other = self.pdf(["solver details"], [[1, "Solver algorithm", 1]], name="waveguide solver")
        for order in ([primary, other], [other, primary]):
            evidence = []
            for source in order:
                rows, _, _ = self.read(source, query="如何实现 waveguide")
                evidence.extend(dict(row, id=source["id"], title=source["title"], kind="paper") for row in rows)
            _, view = assemble(evidence, 900, "如何实现 waveguide")
            objects = [evidence[n-1].get("object_type") for n in view["visible"][:4]]
            self.assertEqual(set(objects), {"mechanism", "algorithm", "parameters", "comparison"})
            _, view = assemble(evidence, 900, "如何实现 waveguide", prefer_methods=True)
            first = [evidence[n-1].get("object_type") for n in view["visible"][:3]]
            self.assertEqual(set(first), {"mechanism", "algorithm", "parameters"})

    def test_table_parser_only_runs_when_enabled(self):
        src = self.pdf(["Table 4: baseline\nconditions"])
        with patch("lumileaf.research_agent.paper_reading.table_passages", return_value=[]) as parse:
            self.read(src, dict(mode="table", query="Table 4"))
            parse.assert_not_called()
            self.limit.local_tools = ["local.table"]
            rows, _, _ = self.read(src, dict(mode="table", query="Table 4"))
            parse.assert_called_once()
            self.assertIn("conditions", rows[0]["text"])

    def test_two_grids_on_one_page_only_deliver_requested_number(self):
        src = self.pdf(["Table 1: scores\nTable 10: costs"])
        self.limit.local_tools = ["local.table"]
        tables = [dict(page=0, heading=h, text=h + "\nkey\tvalue\nA\t1", table=True)
                  for h in ("Table 10: costs", "Table 1: scores")]
        with patch("lumileaf.research_agent.paper_reading.table_passages", return_value=tables):
            rows, _, _ = self.read(src, dict(mode="table", query="Table 1"))
        self.assertEqual([r["heading"] for r in rows if r.get("table")], ["Table 1: scores"])
        entries = [dict(r, **src) for r in rows]
        self.assertFalse(missed_pages(entries, [1], 0, visible=[2]))
        entries[0]["targets"].append(dict(mode="table", heading="Table 10: costs"))
        self.assertIn("Table 10", missed_pages(entries, [1], 0, visible=[2]))

    def test_requested_pages_not_delivered_are_reported_and_cannot_be_cited(self):
        src = self.pdf(["row " * 15 + "\n" + ("experiment " * 6 + "\n") * 42 for _ in range(8)])
        run = dict(question="read", query="read", plan="", evidence=[], scanned=0, history="",
                   library_only=True, reads=[dict(id=src["id"], mode="full")])
        events = {}

        def model(config, key, messages, **options):
            self.assertLessEqual(sum(len(m["content"].encode()) for m in messages), 18000)
            self.assertIn("预算未展开", messages[-1]["content"])
            return "【E8】"

        status, answer = answer_question(run, [src], dict(model="offline", max_input_tokens=6032), "", "dark", self.limit,
                                         events.__setitem__, model=model, before_web=lambda _: None)
        self.assertEqual(status, "部分完成")
        self.assertIn("引用无效", answer)
        self.assertIn(8, events["material_view"]["skipped"])
        self.assertIn("8", events["material_view"]["omitted_pages"])

    def test_no_implicit_byte_ceiling_on_research_materials(self):
        src = self.pdf(["row " * 15 + "\n" + ("experiment " * 6 + "\n") * 42 for _ in range(8)])
        run = dict(question="read", query="read", plan="", evidence=[], scanned=0, history="",
                   library_only=True, reads=[dict(id=src["id"], mode="full")])
        events = {}
        seen = []

        def model(config, key, messages, **options):
            seen.append(messages[-1]["content"])
            return "【E8】"

        status, answer = answer_question(run, [src], dict(model="offline"), "", "dark", self.limit,
                                         events.__setitem__, model=model, before_web=lambda _: None)
        self.assertEqual(status, "已完成")
        self.assertGreater(len(seen[0].encode()), 18000)
        self.assertEqual(events["material_view"]["skipped"], [])
        self.assertIn("【E8】", seen[0])

    def test_planner_page_is_a_starting_point_but_user_scope_is_binding(self):
        src = self.pdf(["Queue scheduling uses dequeue and dispatch", "Bibliography",
                        "Algorithm 1 Queue scheduling\nSelect earliest deadline",
                        "Example 1: Queue dispatch\njob B before job A",
                        "Table 3: Effect of queue scheduling\nlatency 45.0 ms",
                        "Algorithm 2 Crop irrigation\nuse rainfall"])
        run = dict(question="queue scheduling", query="queue scheduling", evidence=[], scanned=0,
                   workflow=dict(purpose="apply", documents=[src["id"]]),
                   reads=[dict(id=src["id"], mode="pages", start=1, end=1)])

        def pages(request):
            rows, _ = collect_local(dict(run, original_question=request), [src], self.limit, lambda *_: None)
            self.assertTrue(all(r["rects"] for r in rows))
            order = assemble(rows, None, run["query"], prefer_methods=True)[1]
            self.assertFalse(order["skipped"])
            return {r["page"] + 1 for r in rows}

        self.assertEqual(pages("如何设计队列调度"), {1, 3, 4, 5})
        self.assertEqual(pages("只看第 1 页"), {1})
        self.assertEqual(pages("Use only section 1"), {1})
        run["workflow"]["purpose"] = "paper_review"
        self.assertEqual(pages("队列调度"), {1})

    def test_scope_validation_and_late_document(self):
        sources = [dict(kind="paper", title=f"record {i}", id=str(i)) for i in range(110)]
        sources[96]["title"] = "waveguide"
        window = catalog_window(sources, "waveguide")
        self.assertIn(97, [n for n, _ in window])
        self.assertEqual(document_ids([97], sources, question="waveguide"), ["96"])
        task = dict(title="analysis", question="waveguide", documents=[97])
        for request in [dict(document=1, mode="full"), dict(document=97, mode="unknown"),
                        dict(document=97, mode="pages", start=True),
                        dict(document=97, mode="pages", start=3, end=1), dict(document=97, mode="table")]:
            self.assertFalse(valid_plan(dict(tasks=[dict(task, reads=[request])]), sources, 1,
                                        question="waveguide"))
        task["reads"] = [dict(document=97, mode="full", path="/other/file")]
        self.assertTrue(valid_plan(dict(tasks=[task]), sources, 1, question="waveguide"))
        self.assertEqual(reading_requests(task, sources), [dict(id="96", mode="full")])

    def test_end_to_end_plan_read_supplement_review_and_publication(self):
        src = self.pdf(["unrelated", "implementation", "validation result"], [[1, "Procedure", 2]])
        config = dict(model="offline")
        run = prepare_run(dict(id="project"), [src], "如何实现", config, force_research=True)
        plan = dict(tasks=[dict(title="method", question="implementation", documents=[1],
                                reads=[dict(document=1, mode="pages", start=2)])])
        responses = iter([dict(source="library"), plan, "流程【E1】",
                          dict(gap="验证条件", target=1, query="validation",
                               read=dict(ref=1, mode="pages", start=3)),
                          "验证【E2】", dict(claims=[dict(task=1, claim="验证", support="直接支持", refs=[2])]),
                          "报告【E2】", dict(verdict="PASS", covers_request=True,
                                            checks=[dict(goal=1, status="met", blocks=["B1"])])])
        inputs, events = [], {}

        def model(config, key, messages, **kwargs):
            inputs.append(messages[-1]["content"])
            answer = next(responses)
            return answer if isinstance(answer, str) else json.dumps(answer)

        result = execute(run, [src], config, "", "dark", self.limit, events.__setitem__, model=model)
        self.assertEqual(result, ("已完成", "报告【E2】"))
        self.assertIn("Procedure", inputs[1])
        self.assertNotIn("validation result", inputs[2])
        self.assertIn("validation result", inputs[4])
        state, evidence = events["workflow"]
        self.assertEqual([x["page"] for x in evidence], [1, 2])
        self.assertEqual(state["tasks"][0]["material_view"]["visible"], [1])
        self.assertEqual(state["supplement_count"], 1)

    def test_invalid_supplement_never_becomes_broad_search(self):
        for ref in (2, 3, True):
            state = dict(goal="q", reviews=[{}], tasks=[dict(documents=["a"], answer="a【E1】")])
            evidence = [dict(id=x, kind="paper", text=x) for x in ("a", "b")]
            answer = dict(target=1, query="secret", gap="missing", read=dict(ref=ref, mode="full"))
            route = evaluate_node({}, state=state, evidence=evidence, call=lambda *a: json.dumps(answer),
                                  emit=lambda *a: None)
            self.assertEqual(route["route"], "summarize")
            self.assertNotIn("followup_read", state)


class MaterialTests(TestCase):
    def pages(self):
        rows = []
        for name, heading, passage in [
                ("A", "Delta Updates", "Store unique IDs and helpful counters. Patch only changed entries."),
                ("B", "Validation Gate", "只在留出集上验证候选版本。"),
                ("C", "Protected Scope", "Leave immutable fields intact."),
                ("D", "Contrastive Step", "Return a successor harness.")]:
            text = "Background " * 100 + ".\n" + heading + "\n" + passage + "\n4 Results\n" + "accuracy " * 90
            rows.append(dict(kind="paper", title=name, id=name, page=3, level="原文", text=text,
                             reading="section", heading=heading, priority=(0, 0),
                             targets=[dict(mode="section", heading=heading)]))
        return rows

    def test_minimum_per_paper_fits_utf8_budget_with_stable_citations(self):
        rows = self.pages()
        generic = dict(rows[0], heading="Method", text="Method\n" + "accuracy " * 180, targets=[])
        rows[0]["priority"] = (0, 1)
        before = json.dumps(rows)
        for order in [[generic, *rows], [*reversed(rows), generic]]:
            body, view = assemble(order, 480, "delta updates 验证", prefer_methods=True)
            self.assertLessEqual(len(body.encode()), 480)
            self.assertEqual(len(view["excerpts"]), 4)
            self.assertNotIn("accuracy", body)
            for row in rows:
                self.assertIn(row["text"].split("\n")[2], body)
            for entry in view["excerpts"]:
                n = entry["ref"]
                self.assertIn(excerpt_text(order[n-1]["text"], entry["spans"]), body)
            task = dict(material_view=view)
            commit_result(task, "已完成", "", order, [dict(generic, id="prior")])
            self.assertEqual([e["ref"] for e in view["excerpts"]], view["visible"])
        self.assertEqual(json.dumps(rows), before)
        full, view = assemble(rows, 20000, "delta updates")
        self.assertNotIn("excerpts", view)
        self.assertTrue(all(row["text"] in full for row in rows))

    def test_collect_only_preserves_offsets_for_restricted_rereading(self):
        rows = self.pages()
        task = dict(status="已完成", collect_only=True, refs=[1, 2, 3, 4], question="delta updates",
                    answer="", goals=[1], material_view=dict(ranked=[1, 2, 3, 4]))
        state = dict(tasks=[task], batch=[1])
        body, view = evidence_view(state, rows, lambda *_: None, budget=360)
        self.assertLessEqual(len(body), 360)
        self.assertEqual(view["visible"], [1, 2, 3, 4])
        local_context(state, rows, set(view["visible"]), view["excerpts"])
        self.assertEqual(task["material_view"]["excerpts"], view["excerpts"])
        audit, checked = evidence_view(state, rows, lambda *_: None, budget=150, restrict={1})
        self.assertIn("helpful counters", audit)
        self.assertEqual(checked["visible"], [1])
        self.assertEqual(checked["excerpts"], view["excerpts"][:1])

    def test_explicit_reread_of_inherited_page_keeps_first_number_and_new_heading(self):
        fresh = self.pages()[0]
        original = {k: fresh[k] for k in ("id", "title", "page", "text", "kind")}
        body, view = assemble([original, fresh], 140, "delta updates", inherited=1)
        self.assertIn("helpful counters", body)
        self.assertEqual(view["visible"], [1])
        self.assertEqual(view["duplicates"], [2])
        self.assertEqual(view["excerpts"][0]["ref"], 1)
        self.assertNotIn("heading", original)

    def test_two_requested_sections_on_one_page_and_partial_receipt(self):
        row = self.pages()[0]
        row["text"] = "Delta Updates\nPatch one entry.\nEdit Buffer\nStore the rejected edits.\n" + "noise " * 90
        row["targets"].append(dict(mode="section", heading="Edit Buffer"))
        both, _ = assemble([row], 180, "patch updates")
        self.assertIn("Store the rejected edits.", both)
        body, view = assemble([row], 88, "patch updates")
        self.assertIn("Patch one entry.", body)
        missing = missed_pages([row], view["skipped"], 0, view["excerpts"], view["visible"])
        self.assertIn("Edit Buffer", missing)
        self.assertNotIn("Delta Updates", missing)

    def test_table_row_keeps_caption_headers_units_and_note_or_abstains(self):
        lines = ["Table 1: Timings", "Platform\tLatency", "Model\tMedian", "Unit\t(ms)",
                 "baseline" * 32 + "\t15", "chosen\t32", "Note: cold start only."]
        row = dict(kind="paper", id="a", title="grid", page=0, text="\n".join(lines),
                   table=True, reading="table", priority=(0, 0), grid_lengths=list(map(len, lines)),
                   grid_start=1, grid_stop=6)
        body, view = assemble([row], 180, "chosen")
        self.assertLessEqual(len(body.encode()), 180)
        self.assertNotIn("baseline", body)
        for line in lines[:4] + lines[5:]:
            self.assertIn(line, body)
        self.assertEqual(view["visible"], [1])
        self.assertFalse(assemble([row], 92, "chosen")[0])
        self.assertFalse(assemble([dict(row, table=False)], 180, "chosen")[0])

    def test_requested_but_skipped_page_can_be_reopened_without_renumbering(self):
        rows = [dict(kind="paper", id="a", title="paper", page=p, text=str(p)) for p in range(3)]
        candidates = [dict(row, reading="pages", priority=(i, 0)) for i, row in enumerate(rows)]
        refs, reused = supplement_refs(rows, candidates + candidates, "check", "实验核查", reopen={2})
        self.assertEqual((refs, reused), ([2], [2]))
        self.assertEqual(len(rows), 3)
        self.assertEqual(supplement_refs(rows, candidates, "check", "实验核查"), ([], []))

    def test_role_specific_evidence_under_same_byte_limit(self):
        def item(text):
            return dict(kind="paper", id="a", title="test", text=text)
        rows = [item("[104] Reference architecture and methodology"),
                item("Architecture and implementation mechanism"),
                item("Table 3: experimental results and evaluation")]
        budget = max(len(segment(i, r).encode()) for i, r in enumerate(rows, 1))
        for role, query, selected in [("资料研究", "架构机制", 2), ("实验核查", "实验结果", 3)]:
            body, view = assemble(rows, budget, query, role=role)
            self.assertEqual(view["visible"], [selected])
            self.assertEqual(len(view["skipped"]), 2)
            self.assertIn(rows[selected-1]["text"], body)
            self.assertLessEqual(len(body.encode()), budget)

    def test_preserve_page_identity_and_first_number_on_duplicate(self):
        base = dict(kind="paper", id="a", title="test", text="same")
        rows = [dict(base, page=p) for p in [1, 2, 1]]
        body, view = assemble(rows, 500, "same", inherited=2)
        self.assertIn("【E1】", body)
        self.assertIn("【E2】", body)
        self.assertNotIn("【E3】", body)
        task = dict(material_view=view)
        evidence = [dict(base, id="prior")]
        commit_result(task, "已完成", "结果【E1】", rows, evidence)
        self.assertEqual(task["refs"], [2, 3])
        self.assertEqual(set(task["material_view"]["visible"]), {2, 3})
        self.assertEqual(task["cited"], [2])
