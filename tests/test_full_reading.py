"""Whole-paper reading is independent of staged notes and preserves resumability."""
import json
import unittest

from paperreader.services.analysis import ModelContextLimitError, run_analysis
from paperreader.ui.prompts.intent import parse_intent, INTENT_INSTRUCTION


class FullReadingTests(unittest.TestCase):
    def test_full_reads_all_pages_once_without_generating_segment_notes(self):
        pages = [(i, f'UNIQUE_PAGE_{i}_END') for i in range(75)]
        calls, events = [], []

        def model(config, key, messages, on_chunk=None):
            calls.append(messages)
            on_chunk('## 整体架构与数据流\n分析')
            return '## 整体架构与数据流\n分析'

        result = run_analysis(pages, {}, '', 'full', model,
                              lambda value: events.append(json.loads(value)))
        self.assertEqual(len(calls), 1)
        for _, text in pages:
            self.assertIn(text, calls[0][1]['content'])
        self.assertIn('无需生成逐段总结', calls[0][1]['content'])
        self.assertIn('输入、操作、输出', calls[0][0]['content'])
        self.assertIn('贯穿示例', calls[0][0]['content'])
        self.assertEqual(result['report'], '## 整体架构与数据流\n分析')
        self.assertEqual([e['plan'] for e in events if e['kind'] == 'plan'], ['full-v1'])
        self.assertEqual(sum(e['kind'] == 'model_call' for e in events), 1)

    def test_full_context_error_does_not_silently_start_many_staged_calls(self):
        calls = []
        def model(*args, **kwargs):
            calls.append(args)
            raise ModelContextLimitError('too large')
        with self.assertRaisesRegex(ModelContextLimitError, '分段精读'):
            run_analysis([(0, '原文')], {}, '', 'full', model, lambda _: None)
        self.assertEqual(len(calls), 1)

    def test_full_resume_reuses_checkpoint_without_new_request(self):
        def model(*args, **kwargs):
            self.fail('Completed checkpoint must be reused')
        result = run_analysis([(0, '原文')], {}, '', 'full', model, lambda _: None,
                              resume={'plan': 'full-v1', 'completed': [
                                  {'title': '全文精读 · 完整原文', 'text': '已有报告'}]})
        self.assertEqual(result['report'], '已有报告')

    def test_refinement_checks_previous_report_against_each_original_segment(self):
        calls = []
        def model(config, key, messages, **kwargs):
            calls.append(messages)
            return '核查结果\n# 证据索引\n主题：机制\n主张：机制；依据：第 1 页'
        run_analysis([(0, '实际机制原文')], {}, '', 'deep', model, lambda _: None,
                     instruction='报告的架构解释不够，进一步分析', previous_report='旧报告中的错误')
        self.assertEqual(len(calls), 2)
        for messages in calls:
            self.assertIn('报告的架构解释不够', messages[1]['content'])
            self.assertIn('旧报告中的错误', messages[1]['content'])
            self.assertIn('不能代替原文证据', messages[1]['content'])
            self.assertNotIn('旧报告中的错误', messages[0]['content'])
        self.assertIn('实际机制原文', calls[0][1]['content'])

    def test_intent_distinguishes_whole_and_staged_reading(self):
        for mode in ('full', 'deep'):
            self.assertEqual(parse_intent(json.dumps({'intent': mode})), (mode, 'auto'))
        self.assertIn('逐段分析', INTENT_INSTRUCTION)
        self.assertIn('已有全文精读报告不满意', INTENT_INSTRUCTION)
