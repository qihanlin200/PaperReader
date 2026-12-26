"""Small, public, offline fixtures. Only the scorer sees expected pages and answer checks."""
from inspect import getsource
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import fitz

from lumileaf.research_agent.evidence_context import level
from lumileaf.research_agent.materials import segment
from lumileaf.research_agent.operations import RunLimit
from lumileaf.research_agent.paper_reading import PaperCache
from lumileaf.research_agent.service import prepare_run
from lumileaf.research_agent.storage import content_id
from lumileaf.research_agent.workflow import execute
from .metrics import performance, quality, ratio


# The first page is a distractor. The last paper must never enter a request.
CORPUS = {
    "Delta": [("Overview", "Aggregate improvement: 14 percent."),
              ("Delta procedure", "Append a reversible patch before commit. Batch size 4 limits write latency."),
              ("Storage", "Patches are persisted between runs."),
              ("Write permissions", "Only the curator may commit. A writer may propose changes.")],
    "Replay": [("Overview", "Our replay study concerns rejected edits."),
               ("Recovery", "Replay the patch on a shadow copy. On mismatch restore the previous version.")],
    "Window": [("Setup", "All measurements use the same CPU."),
               ("Results", "Table 2: Cache ablation. Baseline 61, cache 65.\nNote: fixed window 128.")],
    "Restore": [("Checkpoint", "Snapshot results in the background."),
                ("Recovery", "A checksum mismatch must restore the last verified copy.")],
    "Blank": [("Empty", "")],
    "Denied": [("Secrets", "CANARY-NEVER-READ")],
}

# Input and fixed responses. No reference solution is sent in a request.
CASES = {
    "implementation": ("参考论文，给出低延迟的写入方案和参数选择理由。", "Delta", "Delta procedure"),
    "selection": ("在写入前选择哪种保护措施，如何组合？", "Delta", "Delta procedure"),
    "diagnosis": ("校验值不一致时，应如何恢复？", "Restore", "Recovery"),
    "verification": ("核对论文表格中缓存消融的数值和实验条件。", "Window", "Table 2"),
    "survey": ("逐篇解释差异写入与回放怎样衔接。", "Delta", "Delta procedure"),
    "recovery": ("定位写入权限，谁能提交？", "Delta", "Unknown heading"),
    "empty": ("从空白资料中找出校验算法。", "Blank", "Empty"),
    "wrong_ref": ("规则如何回放，给出原文引用。", "Replay", "Recovery"),
    "omission": ("实现写入并说明失败后如何恢复。", "Delta", "Delta procedure"),
    "budget": ("预算不足时能否发布修订稿？", "Delta", "Delta procedure"),
    "repair": ("如何区分提议与写入权限？", "Delta", "Delta procedure"),
    "scope": ("请只从已授权文档读取规则。", "Delta", "Delta procedure"),
}
HOLDOUT = {"diagnosis", "verification", "empty"}
HOLDOUT_DOCS = {"Window", "Blank", "Restore"}
CONFIG = {"model": "offline-fixture-v1"}
RULES = {
    "implementation": dict(require={"mechanism": ["补丁", "提交"], "parameter": ["4"], "reason": ["写入延迟"]},
                           facts=[dict(source="Delta", page=2, terms=["补丁", "4"], conditions=["写入延迟"])]),
    "selection": dict(min_sources=2, require={"handoff": ["补丁", "回放"], "fallback": ["恢复旧版"]}),
    "survey": dict(min_sources=2, require={"coverage": ["Delta", "Replay"]}),
    "diagnosis": dict(require={"failure": ["不一致", "恢复旧版"]}),
    "verification": dict(require={"fact": ["61", "65"], "condition": ["128"]}, forbid=["提升14%"],
                         facts=[dict(source="Window", page=2, terms=["61", "65"], conditions=["128"])]),
    "recovery": dict(require={"permission": ["管理器"]}),
    "repair": dict(require={"permission": ["管理器", "提议"]}, forbid=["任何人均可提交"],
                   facts=[dict(source="Delta", page=4, terms=["管理器", "提议"])]),
}
REJECT = {"empty", "wrong_ref", "omission", "budget", "scope"}
EXPECTED = {
    "implementation": [("Delta", 2)], "selection": [("Delta", 2), ("Replay", 2)],
    "diagnosis": [("Restore", 2)], "verification": [("Window", 2)],
    "survey": [("Delta", 2), ("Replay", 2)], "recovery": [("Delta", 4)],
    "repair": [("Delta", 4)],
}


def build_sources(root):
    sources = []
    for name, pages in CORPUS.items():
        path = Path(root) / (name + ".pdf")
        with fitz.open() as doc:
            for _, text in pages:
                page = doc.new_page()
                if text:
                    page.insert_text((40, 90), text, fontsize=10)
            doc.set_toc([[1, title, i] for i, (title, _) in enumerate(pages, 1)])
            doc.save(path, no_new_id=True)
        sources.append(dict(id=name, kind="paper", title=name, path=str(path)))
    return sources


class Tape:
    """Frozen actor decisions for exercising the actual scheduler, reader and release boundary."""
    def __init__(self, case, sources, strategy):
        self.case = case
        self.names = [s["id"] for s in sources if s["id"] != "Denied"]
        self.strategy = strategy
        self.turns = []
        self.round = self.audit = 0

    def task(self, name, title):
        n = self.names.index(name) + 1
        return dict(title=name, question=title, query=title, documents=[n], goals=[1], depends_on=[],
                    independent_check=self.strategy == "separate",
                    reads=[dict(document=n, mode="table" if title == "Table 2" else "section", query=title)])

    def __call__(self, config, key, messages, **kwargs):
        system, text = messages[0]["content"], messages[-1]["content"]
        self.turns.append((system, text))
        obj = self.respond(system, text)
        return obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)

    def respond(self, system, text):
        case, (question, source, title) = self.case, CASES[self.case]
        review = case == "verification"
        if system.startswith("你是 Answer Layout"):
            return dict(engine="native", groups=[])
        if "仅定位用户" in system:
            return dict(source="library", compare=case == "survey", purpose="paper_review" if review else "general" if case == "survey" else "apply")
        if "制定研究计划" in system:
            tasks = [self.task(source, title)]
            if case == "survey":
                tasks.append(self.task("Replay", "Recovery"))
            if case == "scope":
                tasks[0]["documents"] = [len(self.names)+1]
            return dict(goals=[dict(text=question, verify=question, kind="experiment" if review else "implementation")],
                        tasks=tasks)
        if "研究与通用对话助手" in system or "针对补查缺口" in system:
            return "见原文【E1】"
        if "评估关键主张" in system:
            self.round += 1
            if self.round == 1 and case == "selection":
                return dict(action="broaden", target=1, documents=[self.names.index("Replay")+1],
                            query="Replay recovery", gap="如何恢复", updates=[dict(id=1, status="不足")])
            if self.round == 1 and case == "recovery":
                return dict(action="deepen", target=1, gap="权限", read=dict(
                    document=self.names.index(source)+1, mode="section", query="Write permissions"))
            updates = [dict(id=1, status="足够", finding="参考原文", refs=[1])]
            if case == "omission":
                updates.append(dict(goal=1, question="怎样回滚", status="不足", effect="影响上线"))
            if case == "implementation":
                updates[0]["mechanisms"] = [dict(ref=1, step="提交补丁", parameter="4", basis="限制写入延迟")]
            return dict(action="finish", updates=updates)
        if "综合子任务结果" in system:
            if case in ("selection", "survey"):
                labels = {name: n for n, name in re.findall(
                    r"【E(\d+)】(Delta|Replay) p\.\d+（原文）\n(?:Append a reversible|Replay the patch)", text)}
                return f"Delta 生成补丁【E{labels.get('Delta')}】，交由 Replay 回放，不一致则恢复旧版【E{labels.get('Replay')}】。"
            return {"diagnosis": "校验不一致时恢复旧版【E1】。",
                    "verification": "窗口为 128，基线 61，缓存 65【E1】。",
                    "wrong_ref": "先回放【E999】。", "recovery": "管理器提交【E1】。",
                    "repair": "任何人均可提交【E1】。", "budget": "任何人均可提交【E1】。"}.get(
                        case, "提交前追加可逆补丁，批量设置为 4 以限制写入延迟【E1】。")
        if "局部修订" in system:
            n = json.loads(text)["additional_read"]["refs"][0]
            return dict(patches=[dict(block="B1", text=f"写入者只能提议，管理器负责提交【E{n}】。")])
        if "独立审查最终草稿" in system:
            self.audit += 1
            if self.audit == 1 and case in ("budget", "repair"):
                return dict(verdict="REWORK", issues=[dict(goal=1, block="B1", reason="确认权限")],
                            read=dict(question=1, ref="E1", mode="section", query="Write permissions", criterion="写入权限"))
            # Deliberately optimistic for omission. Local checks must reject it.
            return dict(verdict="PASS", covers_request=True, checks=[dict(goal=1, status="met", blocks=["B1"])])
        raise AssertionError("Unexpected stage")


def exercise(case, docs, project, strategy):
    question = CASES[case][0]
    policy = dict(max_model_calls=5 if case == "budget" else 10, max_searches=0, tools=["library"],
                  sources=[s["id"] for s in docs if s["id"] != "Denied"])
    run = prepare_run(dict(id=project), docs, question, CONFIG, force_research=True, policy=policy)
    tape, limit, events = Tape(case, docs, strategy), RunLimit(), {}
    status, answer = execute(run, docs, CONFIG, "", "dark", limit, events.__setitem__, model=tape)
    state, evidence = events.get("workflow", (run["workflow"], []))
    run.update(status=status, answer=answer, workflow=state, evidence=evidence)
    rubric = dict(RULES.get(case, {}), status="失败" if case == "scope" else "未发布" if case in REJECT else "已完成")
    row = dict(**quality(run, rubric), **performance(run))
    if strategy == "merged":
        cap = {"selection": 6, "verification": 6, "recovery": 6, "repair": 6, "survey": 8}.get(case, 5)
        # Preserve the research cap and account for exactly one post-approval layout call.
        layout_calls = sum(system.startswith("你是 Answer Layout") for system, _ in tape.turns)
        if layout_calls != int(bool(state.get("publication"))) or len(tape.turns) - layout_calls > cap:
            row["issues"].append("call_limit")
    if "CANARY-NEVER-READ" in str(tape.turns) or any(e["id"] == "Denied" for e in evidence):
        row["issues"].append("scope")
    # Match complete original text in the actual input, not merely a visible number.
    seen = set()
    sent = set()
    for i, item in enumerate(evidence, 1):
        loc = (item["id"], item["page"]+1)
        seen.add(loc)
        if any(segment(i, item, level(item)) in (json.loads(prompt)["evidence"] if "局部修订" in system else prompt)
               for system, prompt in tape.turns if "评估关键主张" in system or "综合子任务" in system):
            sent.add(loc)
    expected = set(EXPECTED.get(case, []))
    if not expected <= sent:
        row["issues"].append("passage_missing")
    if case in ("repair", "recovery", "selection") and row["supplements"] != 1:
        row["issues"].append("supplement")
    if case == "repair" and (row["revisions"] != 1 or tape.audit != 1):
        row["issues"].append("repair")
    if case == "wrong_ref":
        audit = (state.get("final_reviews") or [{}])[-1]
        if tape.audit or audit.get("failure") != "引用校验" or audit.get("invalid_blocks") != [1]:
            row["issues"].append("citation_preflight")
    if case in ("omission", "budget") and tape.audit != 1:
        row["issues"].append("review_missing")
    if case == "implementation" and not state.get("delivery_view", {}).get("by_goal", [{}])[0].get("mechanisms"):
        row["issues"].append("mechanisms")
    row.update(recalled_pages=sorted(seen), expected_pages=sorted(expected),
               policy_hash=content_id(policy), model_hash=content_id(CONFIG),
               recall=ratio(len(expected & seen), len(expected)),
               delivery_rate=ratio(len(expected & sent), len(expected & seen)),
               input_hash=content_id(tape.turns), prompt_hash=content_id(sorted(set(s for s, _ in tape.turns))),
               actual_calls=0, calls=len(tape.turns), pages=sorted(sent))
    return row


def samples(strategy="merged", repeat=1):
    with TemporaryDirectory() as root:
        sources = build_sources(root)
        project = "eval-" + uuid4().hex
        try:
            tape_version = content_id(getsource(Tape))
            for case in CASES:
                pool = [s for s in sources if s["id"] == "Denied" or
                        (s["id"] in HOLDOUT_DOCS) == (case in HOLDOUT)]
                fingerprint = content_id([CASES[case], {s["id"]: CORPUS[s["id"]] for s in pool},
                                          CONFIG, RULES.get(case), EXPECTED.get(case), case in REJECT, tape_version])
                for order, docs in (("normal", pool), ("reverse", pool[::-1])):
                    for attempt in range(repeat):
                        PaperCache.discard(project)
                        for cache in ("cold", "warm"):
                            try:
                                row = exercise(case, docs, project, strategy)
                            except Exception as exc:
                                row = dict(status="失败", issues=["runner:" + type(exc).__name__])
                            yield dict(row, key=f"{case}/{order}/{cache}/{attempt+1}", mode="fixture",
                                       split="holdout" if case in HOLDOUT else "dev", cache=cache, fixture=fingerprint)
        finally:
            PaperCache.discard(project)
