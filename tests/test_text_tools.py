"""Offline smoke tests use the same fixed examples as the tools page."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from paperreader.research_agent import capabilities as cap
from paperreader.research_agent.operations import RunLimit, match_source_titles, tool_passages
from paperreader.research_agent.policy import resolve
from paperreader.research_agent.service import prepare_run
from paperreader.research_agent.text_tools import (
    bibliography, chart, check_design, flow_source, similar_titles,
)
from paperreader.research_agent.tool_samples import EXAMPLES, run_example
from paperreader.research_agent.workflow import execute
from paperreader.services.research_import import read_knowledge_file


class TextToolsTests(unittest.TestCase):
    def test_examples_and_import(self):
        with TemporaryDirectory() as tmp:
            for key, (filename, text, question) in EXAMPLES.items():
                with self.subTest(tool=key):
                    self.assertFalse(cap.CATALOG[key].preview)
                    path = Path(tmp) / filename
                    path.write_text(text, encoding="utf-8")
                    source = dict(title=filename, text=read_knowledge_file(path), kind="text", id=key)
                    self.assertEqual(source["text"], text)
                    expected = run_example(key)
                    limit = RunLimit()
                    limit.local_tools = [key]
                    events = []
                    matches = tool_passages(source, question, question, limit, lambda _, msg: events.append(msg))
                    self.assertIn("本地工具 · " + cap.CATALOG[key].name, events)
                    if key == "local.html":
                        self.assertEqual(matches[0]["text"].count("84%"), 1)
                        self.assertNotIn("站点导航", str(matches))
                    else:
                        self.assertEqual(matches[0]["calculated"], cap.CATALOG[key].name + " · " + expected["output"])
                    if key == "local.mer":
                        self.assertEqual(matches[0]["diagram"], text)
                    if key == "local.chart":
                        self.assertTrue(matches[0]["chart_png"].startswith("iVBOR"))
                    limit.local_tools = []
                    matches = tool_passages(source, question, question, limit, self.fail)
                    self.assertFalse(any("calculated" in item for item in matches))

    def test_invalid_inputs_and_conflicts(self):
        for text in ("model,score\nA,inf", "a,b\nx,1,2", "a,b\nx,"):
            with self.assertRaises(ValueError):
                chart(text)
        for text in ("flowchart LR\nclick A callback", "graph LR\nA-->B\n%%{init: {}}%%", "invalid"):
            with self.assertRaises(ValueError):
                flow_source(text)
        with self.assertRaises(ValueError):
            bibliography("no entries")
        self.assertIn("相同", check_design("实验组：A\n对照组：A"))
        self.assertEqual(similar_titles(["Title A", "Another paper"]), [])
        self.assertEqual(similar_titles(["Title A", "TITLE: A"])[0]["similarity"], 100)

    def test_scope_denial(self):
        with TemporaryDirectory() as tmp:
            config = cap.load_profiles(Path(tmp))
            overrides = config["layers"]["global"] = {k: dict(enabled=True, ask=True) for k in EXAMPLES}
            settings = cap.runtime_settings(config, "p")
            requests = []
            sources = [dict(id=k, kind="text", title=f) for k, (f, _, _) in EXAMPLES.items()]
            policy = cap.authorize_run(settings, resolve(), sources, False, False, lambda a: requests.append(a.id))
            self.assertEqual(set(requests), set(EXAMPLES))
            self.assertFalse(set(policy["local_tools"]) & EXAMPLES.keys())
            overrides["library"] = dict(enabled=False)
            settings = cap.runtime_settings(config, "p")
            policy = cap.authorize_run(settings, resolve(), sources, False, False, self.fail)
            self.assertEqual(policy["local_tools"], [])

    def test_chart_in_research_without_image_in_prompt(self):
        name, text, question = EXAMPLES["local.chart"]
        source = dict(id="a", title=name, kind="text", text=text)
        config = {"model": "fake"}
        policy = resolve({"tools": ["library"], "local_tools": ["local.chart"]})
        run = prepare_run({"id": "topic"}, [source], "仅本地 " + question, config, policy=policy)
        calls, checkpoint = [], []

        def model(config, key, messages, **kw):
            calls.append(str(messages))
            return json.dumps(dict(source="library")) if len(calls) == 1 else "对比结果【E1】"

        def event(kind, value):
            if kind == "checkpoint":
                checkpoint.extend(value)

        status, _ = execute(run, [source], config, "", "dark", RunLimit(), event, model=model)
        self.assertEqual(status, "已完成")
        self.assertTrue(checkpoint[0]["chart_png"])
        self.assertIn("72 至 84", calls[-1])
        self.assertNotIn("iVBOR", str(calls))

    def test_matching_across_authorized_titles_uses_metadata_only(self):
        sources = [dict(title=t, id=str(i)) for i, t in enumerate(EXAMPLES["local.match"][1].splitlines())]
        limit = RunLimit()
        self.assertFalse(match_source_titles(sources, "文献查重", limit, self.fail))
        limit.local_tools = ["local.match"]
        hits = match_source_titles(sources, "文献查重", limit, lambda *_: None)
        self.assertEqual([r["id"] for r in hits], ["0", "1"])
        self.assertIn("98.7%", hits[0]["calculated"])
        self.assertTrue(all(r["level"] == "题名" for r in hits))

    def test_other_offline_examples(self):
        for key in ("library", "local.pdf", "local.table", "local.stat"):
            with self.subTest(tool=key):
                self.assertTrue(run_example(key)["output"])
