"""Regression coverage for research migration, checkpoint reuse and event ownership."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from paperreader.research_agent.service import execute_run, prepare_run
from paperreader.research_agent.storage import ResearchStore, identify_evidence
from paperreader.ui.research import ResearchWorkspace


class ResearchServiceTests(unittest.TestCase):
    def setUp(self):
        self.space = {"id": "project", "sources": [], "runs": []}
        self.sources = [{"id": "source", "kind": "text", "text": "original"}]
        self.config = {"model": "test", "id": "profile"}

    def prepare(self, **kwargs):
        return prepare_run(self.space, self.sources, "question", self.config, **kwargs)

    def test_resume_reuses_only_matching_content_and_configuration(self):
        old = self.prepare()
        old["evidence"] = [{"id": "source", "text": "original", "line": 1}]
        old["scanned"] = 1
        continued = self.prepare(old=old)
        self.assertEqual(continued["evidence"], old["evidence"])
        self.assertEqual(continued["task_id"], old["task_id"])
        self.assertNotEqual(continued["id"], old["id"])
        self.sources[0]["text"] = "changed"
        self.assertEqual(self.prepare(old=old)["evidence"], [])
        self.sources[0]["text"] = "original"
        self.config["model"] = "other"
        self.assertEqual(self.prepare(old=old)["scanned"], 0)
        self.assertEqual(self.prepare(old=old, web_search=True)["evidence"], [])

    def test_pdf_version_uses_content_and_missing_file_prevents_reuse(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "source.pdf"
            path.write_bytes(b"old")
            self.sources = [{"id": "pdf", "kind": "paper", "path": str(path)}]
            old = self.prepare()
            old["scanned"] = 1
            path.write_bytes(b"new")
            self.assertEqual(self.prepare(old=old)["scanned"], 0)
            path.unlink()
            missing = self.prepare()
            missing["scanned"] = 1
            self.assertEqual(self.prepare(old=missing)["scanned"], 0)

    def test_migration_backs_up_once_and_preserves_citation_order(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "research-spaces.json"
            run = dict(id="old", status="运行中", answer="【E2】",
                       evidence=[{"id": "a", "text": "first"}, {"id": "b", "text": "second"}])
            self.space["runs"] = [run]
            original = json.dumps([self.space])
            path.write_text(original)
            store = ResearchStore(path)
            migrated = store.load()
            result = migrated[0]["runs"][0]
            self.assertEqual(result["status"], "已中断")
            self.assertEqual(result["answer"], "【E2】")
            self.assertEqual(result["citation_map"]["2"], result["evidence"][1]["evidence_id"])
            self.assertEqual(store.load(), migrated)
            self.assertEqual(path.with_suffix(".v1.bak").read_text(), original)

    def test_checkpoints_freeze_the_active_run_and_cannot_overwrite_newer_saves(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "spaces.json"
            store = ResearchStore(path)
            run = dict(id="r", status="运行中", trace=[])
            spaces = [dict(id="topic", runs=[dict(id="old", status="已完成"), run]),
                      dict(id="other", runs=[])]
            store.save(spaces)
            run["trace"].append("开始")
            stale = store.checkpoint(run)
            run["trace"].append("取证")
            with patch.object(json, "dumps", wraps=json.dumps) as dumps:
                newest = store.checkpoint(run)
                self.assertIs(dumps.call_args.args[0], run)
            frozen = json.loads(json.dumps(spaces))
            run["trace"].append("审查")
            newest()
            stale()
            self.assertEqual(json.loads(path.read_text()), frozen)
            pending = store.checkpoint(run)
            run["status"] = "已完成"
            store.save(spaces)
            pending()
            self.assertEqual(json.loads(path.read_text()), spaces)

    def test_failed_save_preserves_previous_file_and_cleans_temporary(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "research-spaces.json"
            path.write_text("[]")
            with patch("paperreader.research_agent.storage.os.replace", side_effect=OSError):
                with self.assertRaises(OSError):
                    ResearchStore(path).save([self.space])
            self.assertEqual(path.read_text(), "[]")
            self.assertEqual(list(Path(directory).glob("*.tmp")), [])

    def test_evidence_ids_stable_across_runs_with_same_source_version(self):
        run = self.prepare()
        run["evidence"] = [{"id": "source", "text": "original", "line": 1}]
        identify_evidence(run)
        other = self.prepare()
        other["evidence"] = [{"id": "source", "text": "original", "line": 1}]
        identify_evidence(other)
        self.assertEqual(run["citation_map"], other["citation_map"])
        other.pop("citation_map")
        with patch("paperreader.research_agent.storage.content_id", side_effect=AssertionError("重复计算证据标识")):
            identify_evidence(other)
        self.assertEqual(run["citation_map"], other["citation_map"])

    def test_worker_events_are_independent_sequenced_and_omit_request_bodies(self):
        run = self.prepare()
        evidence = [{"id": "source", "text": "original"}]

        def workflow(*args):
            emit = args[-1]
            emit("checkpoint", evidence)
            emit("trace_model", {"messages": ["private"], "response": "private"})
            evidence.clear()
            return "已完成", "answer"

        events = []
        with patch("paperreader.research_agent.service.execute", side_effect=workflow):
            execute_run(run, [], self.config, "", "", None,
                        lambda kind, value: events.append((kind, value)))
        self.assertEqual([value["sequence"] for _, value in events], [1, 2])
        self.assertEqual(events[0][1]["project_id"], "project")
        self.assertEqual(events[0][1]["value"][0]["text"], "original")
        self.assertEqual(events[-1][1]["kind"], "done")
        self.assertNotIn("private", json.dumps(events))

    def test_ui_ignores_stale_and_duplicate_events(self):
        class Workspace:
            active = ({"id": "project"}, {"id": "run", "event_sequence": 2}, None)
        workspace = Workspace()
        for project, run, sequence in [("other", "run", 3), ("project", "old", 3),
                                        ("project", "run", 2)]:
            ResearchWorkspace.on_event(workspace, "run_event",
                                       dict(project_id=project, run_id=run, sequence=sequence))
        self.assertEqual(workspace.active[1]["event_sequence"], 2)
        workspace.active = None
        ResearchWorkspace.on_event(workspace, "run_event", {})


if __name__ == "__main__":
    unittest.main()


class ResearchStreamingTests(unittest.TestCase):
    def test_chunks_append_and_schedule_throttled_refresh(self):
        class Timer:
            running = False
            def isActive(self):
                return self.running
            def start(self):
                self.running = True

        class Workspace:
            active = ({"id": "project"}, {"id": "run"}, None)
            trace_refresh = Timer()
            trace_save = Timer()

        workspace = Workspace()
        ResearchWorkspace.on_event(workspace, "chunk", "第一段")
        ResearchWorkspace.on_event(workspace, "chunk", "第二段")
        self.assertEqual(workspace.active[1]["stream_answer"], "第一段第二段")
        self.assertTrue(workspace.active[1]["stream_dirty"])
        self.assertTrue(workspace.trace_refresh.running)
        self.assertTrue(workspace.trace_save.running)
