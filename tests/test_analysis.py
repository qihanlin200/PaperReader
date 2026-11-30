import json
import unittest
from unittest.mock import patch
from paperreader.services.analysis import run_analysis, quick_context


class AnalysisTests(unittest.TestCase):
    def test_quick_context_includes_end_of_long_paper(self):
        pages = [(0, 'Intro '*2000), (1,'Method '*2000), (2,'Results '*2000), (3,'Conclusion END '*2000)]
        scope, text = quick_context(pages, 2000)
        self.assertIn('Conclusion END', text)
        self.assertLessEqual(len(text), 2000)
        self.assertIn('节选', scope)

    def test_deep_uses_one_request_when_full_text_fits(self):
        pages = [(i, f'PAGE{i} '+('word '*2500)) for i in range(5)]
        calls = []; events = []
        def model(config, key, messages, on_chunk=None):
            self.assertIsNotNone(on_chunk)
            content = messages[-1]['content']
            calls.append(content)
            on_chunk('# 分段报告\n逐页证据\n# 精读报告\n结论')
            return '# 分段报告\n逐页证据\n# 精读报告\n结论'
        report = run_analysis(pages, {'model':'test'}, '', 'deep', model,
                              lambda x:events.append(json.loads(x)),
                              resume={'plan':'v5','profile':['old','test']})
        self.assertEqual(report['segments'], 1)
        self.assertEqual(len(calls), 1)
        self.assertIn('[[论文图:1]]', calls[0])
        self.assertIn('分段报告会显示在窄栏中', calls[0])
        self.assertIn('概念比较、流程、术语、优缺点和文字证据不要排成多列表格', calls[0])
        self.assertIn('只有必须并排比较的实验数值才使用 Markdown 表格', calls[0])
        self.assertIn('```mermaid', calls[0])
        self.assertIn('节点标签简短，不要在图中写引用页码', calls[0])
        self.assertIn('C -->|是| D', calls[0])
        self.assertIn('核心知识', calls[0])
        self.assertIn('## 优点与可改进点', calls[0])
        for i in range(5): self.assertIn(f'PAGE{i}', calls[0])
        self.assertIn('分段精读记录', report['text'])
        self.assertEqual(report['report'], '结论')
        self.assertEqual(report['segments_text'], '逐页证据')
        self.assertTrue(any(e['kind']=='checkpoint' for e in events))
        self.assertTrue(any(e['kind']=='text' for e in events))
        self.assertEqual(next(e for e in events if e['kind'] == 'plan')['total'], 1)
        calls = [event for event in events if event['kind'] == 'model_call']
        self.assertEqual(len(calls), 1)
        self.assertTrue(all(call['usage'] == {} for call in calls))

    def test_short_deep_paper_uses_one_request(self):
        pages = [(i, f'PAGE{i} ' + 'word ' * 1400) for i in range(3)]
        calls = []
        def model(config, key, messages, on_chunk=None):
            calls.append(messages[1]['content'])
            return '分析结果'
        report = run_analysis(pages, {}, '', 'deep', model, lambda _: None,
                              resume={'plan':'v5','profile':['old','test']})
        self.assertEqual(report['segments'], 1)
        self.assertEqual(len(calls), 1)
        for i in range(3): self.assertIn(f'PAGE{i}', calls[0])

    def test_new_deep_analysis_uses_at_most_twenty_pages_per_stage(self):
        pages = [(i, f'PAGE{i} '+('word '*20)) for i in range(45)]
        calls, events = [], []
        def model(config, key, messages, on_chunk=None):
            content = messages[-1]['content']
            calls.append(content)
            if '基于这些记录综合' in content:
                return '最终报告'
            return '分段证据'
        result = run_analysis(pages, {}, '', 'deep', model,
                              lambda value: events.append(json.loads(value)))
        self.assertEqual(len(calls), 4)
        self.assertEqual(result['segments'], 3)
        self.assertEqual(result['report'], '最终报告')
        self.assertEqual(result['segments_text'].count('分段证据'), 3)
        self.assertEqual([event['plan'] for event in events if event['kind'] == 'plan'], ['v7'])
        self.assertEqual([event['total'] for event in events if event['kind'] == 'plan'], [4])
        for index, content in enumerate(calls[:3]):
            self.assertLessEqual(content.count('[第 '), 20)
            self.assertIn(f'PAGE{index*20}', content)
            self.assertNotIn(f'PAGE{min((index+1)*20, 45)} ', content)
            self.assertIn('# 证据索引', content)

    def test_deep_builds_three_level_index_without_synthesis_calls(self):
        calls = []
        def model(config, key, messages, on_chunk=None):
            content = messages[1]['content']
            calls.append(content)
            if '基于这些记录综合' in content:
                return '最终报告'
            number = len(calls)
            return (f'详细分段内容 {number}\n\n# 证据索引\n'
                    f'主题：主题 {number}\n- 主张：发现 {number}；依据：第 {number} 页；条件：已核查')
        with patch('paperreader.services.analysis.deep_page_chunks',
                   return_value=[f'[第 {i+1} 页]\n正文' for i in range(22)]):
            result = run_analysis([(0, '正文')], {}, '', 'deep', model, lambda _: None)
        self.assertEqual(len(calls), 23)
        self.assertEqual(len(result['evidence_index']['groups']), 6)
        self.assertEqual(result['evidence_index']['segment_count'], 22)
        self.assertIn('发现 22', calls[-1])
        self.assertIn('详细分段内容 22', calls[-1])
        self.assertIn('详细分段内容 22', result['segments_text'])
        self.assertNotIn('# 证据索引', result['segments_text'])

    def test_old_synthesis_checkpoints_are_discarded_on_resume(self):
        calls, events = [], []
        def model(config, key, messages, on_chunk=None):
            calls.append(messages[1]['content'])
            return '最终报告'
        resume = {'plan': 'v6', 'completed': [
            {'title': '全文精读 · 第 1/1 段', 'text': '已完成分段'},
            {'title': '精读证据整理 · 第 5 轮 1/4 组', 'text': '旧整理内容'}],
            'profile': ['old', 'test']}
        with patch('paperreader.services.analysis.deep_page_chunks',
                   return_value=['[第 1 页]\n正文']):
            result = run_analysis([(0, '正文')], {}, '', 'deep', model,
                                  lambda value: events.append(json.loads(value)), resume=resume)
        self.assertEqual(len(calls), 1)
        self.assertIn('已完成分段', calls[0])
        self.assertNotIn('旧整理内容', calls[0])
        self.assertEqual(result['report'], '最终报告')
        self.assertTrue(any(event['kind'] == 'discard_synthesis' for event in events))

    def test_partial_old_synthesis_is_not_used_as_final_answer_prefix(self):
        calls = []
        def model(config, key, messages, on_chunk=None):
            calls.append(messages)
            return '最终报告'
        resume = {'plan': 'v6', 'completed': [
            {'title': '全文精读 · 第 1/1 段', 'text': '已完成分段'}],
            'title': '精读证据整理 · 第 5 轮 1/4 组',
            'partial': '旧整理残稿', 'profile': ['old', 'test']}
        with patch('paperreader.services.analysis.deep_page_chunks',
                   return_value=['[第 1 页]\n正文']):
            result = run_analysis([(0, '正文')], {}, '', 'deep', model,
                                  lambda _: None, resume=resume)
        self.assertEqual(result['report'], '最终报告')
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(calls[0]), 2)
        self.assertNotIn('旧整理残稿', calls[0][1]['content'])

    def test_official_deepseek_reads_large_legacy_report_without_reindexing(self):
        calls = []
        def model(config, key, messages, on_chunk=None):
            content = messages[1]['content']
            calls.append(content)
            return '最终报告' if '基于这些记录综合' in content else '旧证据。' * 26000
        with patch('paperreader.services.analysis.deep_page_chunks',
                   return_value=['[第 1 页]\n正文']):
            report = run_analysis([(0, '正文')],
                                  {'endpoint': 'https://api.deepseek.com/v1', 'model': 'deepseek-flash'},
                                  '', 'deep', model, lambda _: None)
        self.assertEqual(report['report'], '最终报告')
        self.assertEqual(len(calls), 2)
        self.assertFalse(any('补建证据索引' in call for call in calls))

    def test_v7_resume_reuses_indexed_segment(self):
        calls = []
        def model(config, key, messages, on_chunk=None):
            content = messages[1]['content']
            calls.append(content)
            return '最终报告' if '基于这些记录综合' in content else (
                '第二段正文\n\n# 证据索引\n主题：结果\n- 主张：第二段发现；依据：第 2 页')
        resume = {'plan': 'v7', 'completed': [
            {'title': '全文精读 · 第 1/2 段',
             'text': '第一段正文\n\n# 证据索引\n主题：方法\n- 主张：第一段发现；依据：第 1 页'}],
            'profile': ['old', 'test']}
        with patch('paperreader.services.analysis.deep_page_chunks',
                   return_value=['[第 1 页]\n正文', '[第 2 页]\n正文']):
            report = run_analysis([(0, '正文')], {}, '', 'deep', model,
                                  lambda _: None, resume=resume)
        self.assertEqual(len(calls), 2)
        self.assertIn('第一段发现', calls[-1])
        self.assertIn('第二段发现', calls[-1])
        self.assertNotIn('# 证据索引', report['segments_text'])

    def test_blank_document_rejected(self):
        with self.assertRaises(ValueError): run_analysis([(0,'')], {}, '', 'quick', None, None)

    def test_quick_reads_selected_pages_and_requests_a_decision(self):
        pages = [(i, 'Body ' * 2000) for i in range(12)]
        pages[5] = (5, 'Results\n' + 'score ' * 2000)
        pages[-1] = (11, 'Conclusion\n' + 'ending ' * 2000)
        calls = []
        def model(config, key, messages, on_chunk=None):
            calls.append(messages[1]['content'])
            return '摘要'
        run_analysis(pages, {}, '', 'quick', model, lambda _: None)
        self.assertIn('第 6 页', calls[0])
        self.assertIn('第 12 页', calls[0])
        self.assertIn('阅读建议', calls[0])
        self.assertNotIn('第 4 页', calls[0])

    def test_resume_deep_reuses_completed_model_calls(self):
        pages = [(0, "FIRST " * 380), (1, "SECOND " * 330)]
        calls = []
        def model(config, key, messages, on_chunk=None):
            calls.append(messages)
            return "续读结果"
        cached = {"completed": [{"title": "已完成段落", "text": "第一段分析"}],
                  "partial": "第二段开头。", "profile": ["old", "test", 4096]}
        report = run_analysis(pages, {}, "", "deep", model, lambda _: None,
                              resume=cached)
        self.assertIn("SECOND", calls[0][1]["content"])
        self.assertEqual(calls[0][-2]["content"], "第二段开头。")
        self.assertIn("第一段分析", report["text"])
        self.assertIn("第二段开头。续读结果", report["text"])

    def test_v4_resume_reuses_finished_segment_and_synthesizes_both(self):
        pages = [(0, 'FIRST ' * 3500), (1, 'SECOND ' * 3500)]
        calls = []
        def model(config, key, messages, on_chunk=None):
            content = messages[1]['content']
            calls.append(content)
            return '最终报告' if '基于这些记录综合' in content else '第二页证据'
        resume = {'plan': 'v4', 'completed': [
            {'title': '全文精读 · 第 1/2 段', 'text': '第一页证据'}],
            'profile': ['old', 'test']}
        result = run_analysis(pages, {}, '', 'deep', model, lambda _: None, resume=resume)
        self.assertEqual(len(calls), 2)
        self.assertIn('SECOND', calls[0])
        self.assertNotIn('FIRST', calls[0])
        self.assertIn('第一页证据', calls[1])
        self.assertIn('第二页证据', calls[1])
        self.assertEqual(result['report'], '最终报告')
        self.assertIn('第一页证据', result['segments_text'])

    def test_v6_resume_keeps_twenty_page_boundaries(self):
        pages = [(i, f'PAGE{i} content') for i in range(25)]
        calls = []
        def model(config, key, messages, on_chunk=None):
            content = messages[1]['content']
            calls.append(content)
            return '最终报告' if '基于这些记录综合' in content else '末段证据'
        resume = {'plan': 'v6', 'completed': [
            {'title': '全文精读 · 第 1/2 段', 'text': '前 20 页证据'}],
            'profile': ['old', 'test']}
        result = run_analysis(pages, {}, '', 'deep', model, lambda _: None, resume=resume)
        self.assertEqual(len(calls), 2)
        self.assertIn('PAGE20', calls[0])
        self.assertNotIn('PAGE19 ', calls[0])
        self.assertIn('前 20 页证据', result['segments_text'])
        self.assertIn('末段证据', result['segments_text'])

    def test_v3_resume_keeps_single_call_report_format(self):
        calls = []
        def model(config, key, messages, on_chunk=None):
            calls.append(messages[1]['content'])
            return '# 精读报告\n旧报告\n# 分段报告\n旧分段'
        result = run_analysis([(0, '原文')], {}, '', 'deep', model, lambda _: None,
                              resume={'plan': 'v3', 'profile': ['old', 'test']})
        self.assertEqual(len(calls), 1)
        self.assertEqual(result['report'], '旧报告')
        self.assertEqual(result['segments_text'], '旧分段')

    def test_old_full_text_checkpoint_keeps_its_original_stage(self):
        pages = [(i, f'PAGE{i} ' + 'word ' * 4500) for i in range(3)]
        calls = []
        def model(config, key, messages, on_chunk=None):
            calls.append(messages[1]['content'])
            return '总报告'
        cached = {'completed': [{'title': '全文精读 · 第 1/1 段', 'text': '旧分析'}],
                  'profile': ['old', 'test']}
        report = run_analysis(pages, {}, '', 'deep', model, lambda _: None, resume=cached)
        self.assertEqual(report['segments'], 1)
        self.assertEqual(len(calls), 1)
        self.assertIn('旧分析', calls[0])

    def test_legacy_long_deep_notes_get_one_index_pass(self):
        pages = [(i, 'paper text ' * 1800) for i in range(4)]
        calls = []
        def model(config, key, messages, on_chunk=None):
            content = messages[1]['content']
            calls.append(content)
            if '请为以下旧分段报告补建证据索引' in content:
                return '保留页码与关键证据。'
            if '基于这些记录综合为可独立阅读的精读报告' in content:
                return '最终报告'
            return '第 1 页：' + '分析记录。' * 6000
        report = run_analysis(pages, {}, '', 'deep', model, lambda _: None,
                              resume={'plan': 'v2', 'profile': ['old', 'test']})
        self.assertTrue(any('请为以下旧分段报告补建证据索引' in call for call in calls))
        self.assertFalse(any('第 2 轮' in call for call in calls))
        self.assertIn('最终报告', report['text'])
        synthesis = next(call for call in calls if '基于这些记录综合为可独立阅读的精读报告' in call)
        self.assertIn('条件分支、回路、并行与汇合关系', synthesis)
        self.assertIn('## 优点与可改进点', synthesis)
        self.assertNotIn('fallback_detail', report['evidence_index']['groups'][0]['segments'][0])

    def test_legacy_segment_prompt_also_uses_narrow_layout(self):
        calls = []
        def model(config, key, messages, on_chunk=None):
            calls.append(messages[1]['content'])
            return '简短分析'
        run_analysis([(0, '正文')], {}, '', 'deep', model, lambda _: None,
                     resume={'plan': 'v2', 'profile': ['old', 'test']})
        self.assertIn('分段报告会显示在窄栏中', calls[0])
        self.assertIn('只有必须并排比较的实验数值才使用 Markdown 表格', calls[0])
