import unittest
import fitz
from paperreader.services.retrieval import Passage, PassageIndex


class RetrievalTests(unittest.TestCase):
    def test_chinese_passage_ranking_and_pdf_selection(self):
        with fitz.open() as doc:
            doc.new_page().insert_text((72, 80), "本文介绍研究背景", fontname="china-s")
            doc.new_page().insert_text((72, 300), "训练语料包含多种语言", fontname="china-s")
            index = PassageIndex(doc)
        context, sources = index.context("训练语料有哪些", 256)
        self.assertEqual(sources["E1"]["page"], 1)
        self.assertIn("训练语料", context)
        self.assertLessEqual(len(context), 256)

        selection = Passage(0, "本文", ((72, 65, 92, 80),))
        context, sources = index.context("训练语料有哪些", 256, selection=selection)
        self.assertTrue(context.startswith("【E1】第 1 页（用户手动选区）\n本文"))
        self.assertEqual(sources["E1"]["rects"], selection.rects)

    def test_no_match_does_not_attach_first_page(self):
        with fitz.open() as doc:
            doc.new_page().insert_text((72, 80), "Paper title and author names.")
            doc.new_page().insert_text((72, 80), "Ablation results.")
            index = PassageIndex(doc)
        self.assertEqual(index.context("你是谁", 1000), ("", {}))
        context, sources = index.context("消融实验", 1000)
        self.assertEqual(set(sources), {"E1"})
        self.assertIn("Ablation results", context)


class ResearchDefinitionRetrievalTests(unittest.TestCase):
    def test_chinese_definition_query_finds_english_plural_before_reference(self):
        from paperreader.research_agent.operations import RunLimit, find_passages
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "survey.pdf"
            with fitz.open() as doc:
                doc.new_page().insert_text(
                    (40, 80), "We refer to such systems as long-horizon agents: agents that plan over\nextended horizons and recover from their own mistakes.")
                doc.new_page().insert_text(
                    (40, 80), "[513] Hermes-agent: The agent that grows with you. agent-oriented planning.")
                doc.save(path)
            found = find_passages({"kind": "paper", "path": str(path)},
                                  "什么是长程agent？", RunLimit())
        self.assertEqual(found[0]["page"], 0)
        self.assertIn("We refer to such systems", found[0]["text"])

    def test_definition_cue_alone_does_not_match_unrelated_question(self):
        with fitz.open() as doc:
            doc.new_page().insert_text((40, 80), "We define apples as a fruit.")
            index = PassageIndex(doc)
        self.assertEqual(index.ranked("什么是量子纠缠？"), [])


class ResearchSectionRetrievalTests(unittest.TestCase):
    def test_definition_read_covers_formalization_and_later_levels(self):
        from paperreader.research_agent.operations import answer_question, RunLimit
        from pathlib import Path
        import tempfile

        pages = [
            "We refer to long-horizon agents as systems planning over extended horizons. " * 6,
            "Definition\nLong-horizon agents are systems with coupled decisions. " * 6,
            "Formalization\nAgent = policy + harness. Long-horizon agents observe and update state. " * 6,
            "Three Levels\nLong-horizon agents support H1, H2, and H3 tasks. " * 6,
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "survey.pdf"
            with fitz.open() as doc:
                for text in pages:
                    page = doc.new_page()
                    page.insert_textbox(fitz.Rect(40, 40, 550, 780), text, fontsize=11)
                doc.set_toc([[1, "Long-Horizon Agents", 2],
                             [2, "Definition", 2], [2, "Three Levels", 4]])
                doc.save(path)
            captured = []

            def model(config, key, messages, **kwargs):
                captured.append(messages[-1]["content"])
                return "Evidence-based answer."

            run = dict(evidence=[], scanned=0, question="什么是长程agent？",
                       query="什么是长程agent？", plan="", history="", library_only=True)
            answer_question(run, [dict(id="survey", title="Survey", kind="paper", path=str(path))],
                            {"model": "test"}, "", "dark", RunLimit(),
                            lambda *args: None, model=model)
        self.assertIn("Formalization", captured[0])
        self.assertIn("H1, H2, and H3", captured[0])
        self.assertIn("coupled decisions", captured[0])
