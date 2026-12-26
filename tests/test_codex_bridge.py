from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import fitz

from lumileaf import cli
from lumileaf.research_agent import codex_skills
from lumileaf.services import codex_bridge
from lumileaf.services.library import Library


class BridgeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        home = patch.dict(os.environ, CODEX_HOME=str(self.root / "Codex Home"))
        home.start()
        self.addCleanup(home.stop)
        os.environ.pop("LUMILEAF_TOKEN_FILE", None)
        os.environ.pop("LUMILEAF_TOKEN", None)
        approved = patch("lumileaf.services.external_access.prompt", return_value="once")
        approved.start()
        self.addCleanup(approved.stop)
        self.library = Library(self.root)
        self.addCleanup(self.library.db.close)
        with fitz.open() as pdf:
            pdf.new_page().insert_text((72, 72), "Alpha model")
            pdf.new_page().insert_text((72, 72), "Benchmark result for alpha")
            self.paper = self.library.import_pdf(pdf.tobytes(), "Alpha")
        self.key = self.paper["id"]

    def call(self, *args, error=False):
        buffer = StringIO()
        with redirect_stdout(buffer):
            code = cli.main(args, root=self.root)
        self.assertEqual(code, int(error), buffer.getvalue())
        return json.loads(buffer.getvalue())

    def test_install_update_and_protect_local_edits(self):
        path = codex_bridge.skill_path()
        self.assertFalse(path.exists())
        with patch.object(codex_bridge, "command", return_value=["/old path/app", "--codex"]):
            self.call("install-skill")
            self.assertEqual(codex_bridge.status(), "installed")
        self.assertEqual(codex_bridge.status(), "outdated")
        codex_bridge.install()
        self.assertEqual(codex_skills.scan(path.parent.parent), ({}, []))
        self.assertEqual(codex_bridge.status(), "installed")
        self.assertNotIn("@COMMAND@", path.read_text())
        path.write_text(path.read_text() + "local change")
        self.call("install-skill", error=True)
        with self.assertRaises(ValueError):
            codex_bridge.uninstall()
        self.assertTrue(path.read_text().endswith("local change"))

    def test_read_search_and_report_are_read_only(self):
        self.paper["summary"] = "existing report"
        self.library.save(self.paper)
        db = self.root / "library.sqlite3"
        before = db.read_bytes()
        self.assertEqual(self.call("doctor")["papers"], 1)
        self.assertEqual(self.call("papers", "aLpHa")["papers"][0]["id"], self.key)
        self.assertEqual(self.call("read", self.key, "--count", "2")["text"][1]["page"], 2)
        self.assertEqual(self.call("find", self.key, "benchmark")["matches"][0]["page"], 2)
        self.assertEqual(self.call("report", self.key)["report"], "existing report")
        self.call("read", "../invalid", error=True)
        self.call("read", self.key, "--page", "0", error=True)
        self.assertEqual(db.read_bytes(), before)
        self.library.remove(self.paper)
        self.call("read", self.key, error=True)

    def test_saved_projects_do_not_interrupt_desktop_runs(self):
        path = self.root / "research-spaces.json"
        path.write_text(json.dumps([dict(id="p", name="Study", runs=[
            dict(id="one", status="已完成", question="q1", answer="done", evidence=[
                dict(id=self.key, title="Alpha", kind="paper", page=1)]),
            dict(id="two", status="运行中", question="q2", answer="draft")])]))
        before = path.read_bytes()
        self.assertEqual(self.call("projects")["projects"][0]["runs"], 2)
        self.assertEqual(self.call("runs", "p")["runs"][0]["id"], "two")
        self.call("result", "two", error=True)
        self.assertEqual(self.call("result", "one")["references"][0]["page"], 2)
        self.assertEqual(path.read_bytes(), before)

    def test_new_analysis_and_research_are_transient(self):
        profile = ({"model": "fake"}, "secret", "dark")

        def answer(config, key, messages, **kwargs):
            self.assertIn("Alpha model", messages[-1]["content"])
            kwargs["on_chunk"]("summary")
            return "summary"

        def research(run, sources, config, key, theme, limit, emit):
            self.assertTrue(run["force_research"])
            self.assertEqual(run["policy"]["tools"], ["library"])
            self.assertFalse(run["academic"])
            self.assertEqual([s["id"] for s in sources], [self.key])
            self.assertTrue(limit.authorized())
            emit("run_event", dict(kind="done", value=("已完成", "result")))

        with patch.object(cli, "_model", return_value=profile), \
                patch("lumileaf.services.network.complete", side_effect=answer), \
                patch("lumileaf.research_agent.service.execute_run", side_effect=research):
            self.assertEqual(self.call("analyze", self.key, "--use-model")["report"], "summary")
            args = ("research", "--paper", self.key, "--question", "分析 alpha", "--use-model")
            self.assertEqual(self.call(*args)["answer"], "result")
            (self.root / "research-policy.json").write_text('{"global":{"tools":[]}}')
            self.call(*args, error=True)
        self.assertFalse((self.root / "research-spaces.json").exists())
        self.assertFalse(self.library.get(self.key)["summary"])
