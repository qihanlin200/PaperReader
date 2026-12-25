"""Contract classification and the unchanged publication boundary."""
from unittest import TestCase

from paperreader.research_agent.decisions import contract
from paperreader.research_agent.publication import release


class GoalTypeTests(TestCase):
    design = dict(kind="analysis", text="设计一轮可运行的本地迭代及回退办法",
                  verify="流程包含基线、候选、运行与评测、回滚规则，保留操作日志。")
    citation = dict(kind="execution", text="为关键判断提供可追溯的 PDF 页码以及图表、附录或章节定位。",
                    verify="关键判断均附具体页码及图表标题、表号或章节名。")
    request = "请比较两种做法，设计一轮可运行的迭代，标注关键事实的 PDF 页码。"

    def classify(self, goal, *, request=None, purpose="apply", focus="", resume=False):
        run = dict(question=request or self.request, library_only=True)
        state = dict(tasks=[dict(title="定位材料")], purpose=purpose, focus=focus)
        if resume:
            state.update(requirements=[dict(goal, id=1)], goal_version="prior")
        contract(run, state, dict(goals=[goal]))
        saved = state["contract"]["goals"][0]
        self.assertEqual(state["requirements"][0]["kind"], saved["kind"])
        for key in ("text", "verify"):
            self.assertEqual(goal[key], saved[key])
        if resume:
            self.assertEqual(state["goal_version"] == "prior", saved["kind"] == goal["kind"])
        previous = state["goal_version"]
        contract(run, state, {})
        self.assertEqual(previous, state["goal_version"])
        return saved

    def test_design_can_be_mapped_to_advice_only_with_an_independent_source(self):
        for resume in (False, True):
            goal = self.classify(self.design, resume=resume)
            self.assertEqual(goal["kind"], "implementation")
            review = dict(verdict="PASS", covers_request=True, checks=[
                dict(goal=1, status="met", blocks=["B1"]), dict(goal=2, status="met", blocks=["B2"])])
            goals = [goal, dict(id=2, kind="analysis")]
            blocks = ["建议失败后切回父版本。", "基于有界编辑【E1】"]
            self.assertEqual(release(review, goals, blocks, {1}, [], application=True)["verdict"], "PASS")
            with self.assertRaises(ValueError):
                release(review, goals, blocks, {1}, [], application=False)

    def test_locators_always_require_references(self):
        for purpose in ("apply", "paper_review"):
            for resume in (False, True):
                goal = self.classify(self.citation, purpose=purpose, resume=resume)
                self.assertEqual(goal["kind"], "analysis")
                review = dict(verdict="PASS", covers_request=True,
                              checks=[dict(goal=1, status="met", blocks=["B1"])])
                with self.assertRaisesRegex(ValueError, "缺少原文依据"):
                    release(review, [goal], ["见第 3 页。"], {1}, [], application=True)
                self.assertEqual(release(review, [goal], ["第 3 页【E1】"], {1}, [])["verdict"], "PASS")

    def test_keep_paper_claims_mixed_goals_and_actual_work(self):
        for changes in (
                dict(text="设计迭代及回退办法并核查原论文的对照数据"),
                dict(verify="给出回滚办法并说明实验结果"),
                dict(verify="给出回滚办法和实际运行日志"),
                dict(text="设计并执行一轮迭代及回退"),
                dict(kind="mechanism"), dict(kind="experiment"), dict(kind="execution")):
            goal = dict(self.design, **changes)
            self.assertEqual(self.classify(goal)["kind"], goal["kind"])
        for options in (dict(purpose="paper_review"), dict(request="继续"), dict(focus="实际运行并报告结果")):
            self.assertEqual(self.classify(self.design, **options)["kind"], "analysis")

    def test_citation_does_not_waive_execution(self):
        for changes in (dict(text="提供页码并运行示例"), dict(verify="列出页码、示例和实测结果"),
                        dict(text="给出论文页码并复现指标"), dict(text="举例说明方法并列出原文页码")):
            self.assertEqual(self.classify(dict(self.citation, **changes))["kind"], "execution")
        goal = self.classify(self.citation, request="复现实验结果并注明 PDF 页码。")
        self.assertEqual(goal["kind"], "execution")
        with self.assertRaisesRegex(ValueError, "实际运行记录"):
            release(dict(verdict="PASS", covers_request=True,
                         checks=[dict(goal=1, status="met", blocks=["B1"])]),
                    [goal], ["见第 3 页【E1】"], {1}, [], application=True)
