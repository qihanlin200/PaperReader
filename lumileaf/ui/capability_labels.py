"""Display copy for the capability library. Runtime names and skill files stay intact."""
from dataclasses import replace
from unicodedata import normalize

from lumileaf.research_agent.capabilities import CATALOG, DOMAIN_NAMES


# English title and short Chinese subtitle, keyed by stable capability ID.
LABELS = {
    "local.pdf": ("PyMuPDF · Text Search", "定位论文原文与页码"),
    "local.table": ("PyMuPDF · Table Extraction", "提取 PDF 表格与列名"),
    "local.stat": ("Descriptive Statistics", "统计实验数据的均值与范围"),
    "local.chart": ("Matplotlib", "绘制实验数据对比图"),
    "local.check": ("Experiment Design Check", "检查实验设计是否完整"),
    "local.html": ("Trafilatura", "提取网页正文，过滤导航与页脚"),
    "local.match": ("RapidFuzz", "识别相似或重复的文献题名"),
    "local.bib": ("BibTeX Parser", "解析文献题录与引用信息"),
    "crossref": ("Crossref", "按标题或 DOI 检索学术题录"),
    "web": ("Bright Data SERP API", "搜索公开网页，获取链接与摘要"),
    "local.mer": ("Mermaid", "绘制流程图与时序图"),
    "local.visual_explainer": ("Visual Explainer", "按报告内容选用导览、流程回放、时间线和数据图，比较指标、解释机制，点击摘录可定位原文"),
    "local.quarto": ("Quarto", "编排报告全文、分栏、提示框、目录与章节编号"),
    "library": ("Library Search", "检索当前授权的知识库资料"),
    "method.impl": ("Paper to Code", "将论文中的关键方法转为可运行示例"),
    "method.critical": ("Scientific Critical Thinking", "核查论据能否支持研究结论"),
    "method.hyp": ("Hypothesis Generation", "提出可检验的假设并设计对照实验"),
    "method.eval": ("Agent Evaluation", "比较不同策略的任务表现和成本"),
    "method.debug": ("Systematic Debugging", "复现问题，定位根因并验证修复"),
    "method.review": ("Literature Review", "检索、筛选与综合多篇文献"),
    "method.mem": ("Memory Systems", "设计上下文与记忆的读写机制"),
    "method.opt": ("Context Optimization", "压缩上下文，保留关键信息"),
    "method.stats": ("Statistical Analysis", "选择统计方法，评估不确定性"),
    "method.model": ("Evaluating Models with Harness", "选择可比的模型基线与评测集"),
    "method.creator": ("Skill Creator", "创建、测试和优化可复用技能"),
    "literature_compare": ("Paper Comparison", "按统一维度比较多篇论文"),
    "library_qa": ("Library Q&A", "基于知识库回答问题并标注出处"),
    "research_card": ("Research Progress", "跟踪研究任务与工具调用"),
    "answer_layout": ("Answer Layout", "阅读定稿，逐节设计图表和导航，在执行追踪中说明工具选择"),
    "mindmap": ("Mind Map", "将研究结论整理为思维导图"),
    "mcp.lumileaf": ("LumiLeaf MCP Server", "授权外部应用读取论文、调用阅读与研究"),
    "mcp.git": ("GitHub", "检索公开仓库、源码和提交记录"),
    "mcp.oa": ("OpenAlex", "查找论文、引文及参考文献"),
    "mcp.brightdata": ("Bright Data", "读取公开网页正文并保留来源链接"),
    "mcp.ctx": ("Context7", "查找软件库文档及指定版本的示例"),
    "mcp.hf": ("Hugging Face", "查看公开模型和数据集详情"),
    "mcp.arx": ("arXiv", "检索论文、摘要、目录与引用"),
    "computer_science": ("Computer Science", "计算机科学与算法研究"),
    "architecture": ("Architecture", "建筑设计与空间研究"),
    "game": ("Game Studies", "游戏设计与机制分析"),
    "medicine": ("Medicine & Life Sciences", "医学与生命科学研究"),
}

_DETAILS = {
    "method.critical": "核对研究设计、样本与证据，判断结论是否成立并说明适用范围。",
}


def display_entry(entry):
    if entry.id not in LABELS:
        return entry
    return replace(entry, name=LABELS[entry.id][0], description=_DETAILS.get(entry.id, entry.description))


def subtitle(entry):
    if entry.id in LABELS and not (entry.category == "domain" and entry.source == "用户"):
        return LABELS[entry.id][1]
    return entry.description


def search_key(text):
    return "".join(normalize("NFKC", text).casefold().split())


def matches(entry, term, *, extended=False):
    if not term:
        return True
    fields = [entry.name, subtitle(entry), entry.description]
    original = CATALOG.get(entry.id)
    if original:
        fields.extend((original.name, original.description))
    elif entry.id in DOMAIN_NAMES:
        fields.append(DOMAIN_NAMES[entry.id])
    if extended:
        fields.extend((entry.id, entry.source, entry.when, entry.steps))
    return any(term in search_key(value) for value in fields)
