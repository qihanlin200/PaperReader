"""Offline scope checks for prospective decisions and actual experimentation."""
from unittest import TestCase

from paperreader.research_agent.decisions import contract
from paperreader.research_agent.publication import release


class DesignScopeTests(TestCase):
    request = "请设计一次小规模对照实验，说明怎么分组、观察多久和何时停止。"
    requirement = "规定暂停或恢复的触发时机、观察窗口和判定责任。"
    verify = "读者能给出继续、暂停、回退的明确条件并区分原因。"

    def classify(self, request=None, *, text=None, verify=None, purpose="apply", focus="", resume=False):
        goal = dict(id=1, kind="execution", text=text or self.requirement, verify=verify or self.verify)
        run = dict(library_only=True, question=request or self.request)
        state = dict(tasks=[dict(title="查找相关方法")], purpose=purpose, focus=focus)
        if resume:
            state.update(requirements=[goal], goal_version="old")
            run["parent"] = "original"
        contract(run, state, dict(goals=[goal]))
        result = state["contract"]["goals"][0]
        self.assertEqual(result["kind"], state["requirements"][0]["kind"])
        self.assertEqual((result["text"], result["verify"]), (goal["text"], goal["verify"]))
        if resume:
            self.assertEqual(state["goal_version"] == "old", result["kind"] == "execution")
        return result

    def test_design_and_reader_acceptance_do_not_require_experiment(self):
        for request in (self.request, "拟定灰度发布策略，明确何时继续，何时回滚。",
                        "给出可执行的测试方案，不需要实际运行。"):
            for resume in (True, False):
                with self.subTest(request=request, resume=resume):
                    self.assertEqual(self.classify(request, resume=resume)["kind"], "implementation")

    def test_no_inference_from_ambiguous_request_or_goal(self):
        for change in (dict(request="继续"), dict(request="效果如何？"), dict(purpose="paper_review"),
                       dict(text="复现论文结果"), dict(text="采集线上数据"),
                       dict(verify="给出真实日志和通过率"), dict(verify="读者能看到实测结果"),
                       dict(focus="实际执行方案"), dict(focus="请在生产环境上回滚")):
            with self.subTest(**change):
                self.assertEqual(self.classify(resume=True, **change)["kind"], "execution")

    def test_mixed_request_cannot_be_marked_complete_by_review(self):
        review = dict(verdict="PASS", covers_request=True,
                      checks=[dict(goal=1, status="met", blocks=["B1"])])
        for extra in ("按示例跑一轮", "附上本次实验结果", "并实际下线旧版本",
                      "请执行实验", "测一下再给出实测数据", "并在本地完成一次实验"):
            with self.subTest(extra=extra):
                goal = self.classify(self.request + extra)
                self.assertEqual(goal["kind"], "execution")
                with self.assertRaisesRegex(ValueError, "实际运行记录"):
                    release(review, [goal], ["实测证明有效【E1】"], {1}, [], application=True)

    def test_design_still_needs_a_grounded_report(self):
        review = dict(verdict="PASS", covers_request=True,
                      checks=[dict(goal=1, status="met", blocks=["B1"])])
        with self.assertRaises(ValueError):
            release(review, [self.classify()], ["达到预设条件时停用。"], set(), [], application=True)
