"""Catalog labels, scoped preferences and execution adapters for Agent Skills."""
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from . import agent_skills, codex_skills, domain_registry, skill_packages
from .domain_registry import DomainSkill, discover_domain_skills
from .storage import atomic_write, content_id
from .policy import resolve, report_tools, TOOLS, LOCAL_TOOLS, REPORT_TOOLS, MCP, PAPER_MCP, WEB_MCP
from .skill_library import SYSTEM_SKILLS


MCP_SERVER = "mcp.lumileaf"
SYSTEM_CATEGORIES = {key: kind for kind, specs in SYSTEM_SKILLS for key in specs}


@dataclass(frozen=True)
class Entry:
    id: str
    category: str
    name: str
    source: str
    icon: str
    default: bool
    description: str
    steps: str
    deps: str = ""
    address: str = ""
    archived: bool = False
    # A staged method carries the Markdown body in steps and its workflow here.
    workflow: dict = None
    operation: dict = None

    @property
    def stages(self):
        return domain_registry.parse_stage_body(self.steps) if self.workflow is not None else None

    @property
    def custom(self):
        return self.id.startswith("user.")

    @property
    def preview(self):
        return (self.category in ("mcp", "tool") and self.id != MCP_SERVER
                and self.id not in LIVE_TOOLS and self.operation is None)

    @property
    def skill(self):
        return self.category in ("method", "domain", "task")

    @property
    def system(self):
        return self.category == "method" and self.id in SYSTEM_CATEGORIES

    @property
    def when(self):
        if self.category == "domain":
            # Domain cards load the five instructions separately from the manifest.
            return self.steps
        if self.category == "method":
            # User methods already store the applicability field in description.
            return METHOD_SCENARIOS.get(self.id, self.description)
        return ""


@dataclass(frozen=True)
class CodexEntry(Entry):
    folder: str = ""


LIVE_TOOLS = TOOLS | LOCAL_TOOLS
METHOD_SCENARIOS = {}
UPSTREAM = {
    "method.review": "literature-review",
    "method.critical": "scientific-critical-thinking",
    "method.hyp": "hypothesis-generation",
    "method.stats": "statistical-analysis",
    "method.eval": "evaluation",
    "method.mem": "memory-systems",
    "method.opt": "context-optimization",
    "method.debug": "systematic-debugging",
    "method.model": "evaluating-llms-harness",
    "method.creator": "skill-creator"
}


def method_folder(key):
    return agent_skills.BUNDLED / (UPSTREAM.get(key) or agent_skills.slug(key))


def _method(key, icon, enabled, deps=""):
    doc = agent_skills.read(method_folder(key))
    METHOD_SCENARIOS[key] = doc.metadata["lumileaf-when"]
    return Entry(key, "method", doc.metadata["display-name"], doc.metadata["author"], icon, enabled,
                 doc.description, "|".join(agent_skills.steps_from(doc.body)), deps)


BUILTINS = (
    Entry("literature_compare", "method", "多论文比较", "LumiLeaf", "copy", True,
          "按相同维度比较多篇文章。",
          "确认比较对象|逐篇提取证据|列出分歧和适用条件", deps="local.pdf local.table"),
    Entry("library_qa", "method", "知识库问答", "LumiLeaf", "document", True,
          "只根据当前授权资料回答，并附原文位置。",
          "定位提问对象|选取相关段落|逐项引用并说明缺口", deps="local.pdf"),
    Entry("research_card", "method", "研究进度", "LumiLeaf", "flow", True,
          "在右侧展示动态工作流，在对话中实时显示能力调用和子任务结果。",
          "跟踪研究目标和节点状态|实时展示调用及返回结果|任务结束后折叠过程并展示结论报告"),
    Entry("answer_layout", "method", "回答排版", "LumiLeaf", "matrix", True,
          "按报告内容自动选择 Mermaid、Visual Explainer 和 Quarto，保留回答原文。",
          "阅读定稿并选择整页引擎，逐节设计插图|核对原文关系并在执行追踪中说明工具选择|保存设计，预览与导出共用同一文档",
          deps=" ".join(REPORT_TOOLS)),
    _method("mindmap", "flow", True),
    _method('method.impl', 'skills', True, 'local.pdf mcp.git mcp.ctx'),
    Entry("method.critical", "method", "科学批判性思维", "K-Dense", "shield", True,
          "检查一项结论是否有足够的证据支持。",
          "明确主张、研究设计和证据来源|核对测量方法、样本选择与对照条件|检查偏倚、混杂因素和统计假设|对照反例与替代解释，区分相关性和因果性|说明证据强度、适用范围与尚存的不确定性",
          deps="local.pdf"),
    Entry("method.hyp", "method", "研究假设与实验设计", "K-Dense", "target", True,
          "将一个现象转为可以检验的假设，并设计有区分度的对照。",
          "明确研究范围与约束，记录原始观察|界定研究问题，列出已有证据与检索边界|提出相互竞争的假设，标明各自主张|推导可区分假设的预测和证伪条件|定义测量指标、对照与分析方法|记录预注册计划、偏差和复核责任，安排重复验证",
          deps="local.check local.stat"),
    Entry("method.eval", "method", "Agent 效果评估", "Context Engineering", "pulse", True,
          "用独立样例比较新旧策略，发现回归并衡量成本。",
          "确定评估目标、对照版本和成功标准|设计评分维度、权重与评分示例|构建覆盖常见任务和边界情况的测试集|结合自动评分与人工复核，校准评估结果|比较任务质量、耗时和 Token 成本，跟踪回归",
          deps="local.check local.stat local.chart"),
    Entry("method.debug", "method", "系统化问题诊断", "Superpowers", "settings", False,
          "复现故障，定位首次出现偏差的环节。",
          "稳定复现问题，沿调用链追溯根因|对照正常案例，定位关键差异|提出单一假设并用最小改动验证|修复根因，复测原场景并检查回归",
          deps="mcp.git mcp.ctx"),
    Entry("method.review", "method", "系统性文献综述", "K-Dense", "library", False,
          "系统检索、筛选与综合研究，记录检索覆盖范围和证据局限，核对引用并撰写综述。",
          "确定问题、范围与纳入排除标准|记录各数据库的检索式与日期|分阶段筛选并保留排除原因和数量|提取数据并评估偏倚风险|按研究综合结果，避免重复计算|逐条核对引用与原始证据|整理综述和参考文献",
          deps="local.pdf crossref mcp.oa"),
    Entry("method.mem", "method", "上下文与记忆系统设计", "Context Engineering", "branch", True,
          "按任务特点设计记忆的写入、读取和更新方式。",
          "分析需要跨轮次保留的信息与隔离边界|划分工作记忆、长期记忆与存储层|设计写入、检索、排序和召回条件|合并重复记录，处理冲突、过期与遗忘|验证召回质量、上下文占用与错误恢复",
          deps="local.pdf"),
    Entry("method.opt", "method", "上下文优化", "Context Engineering", "flow", False,
          "评估上下文压缩和片段筛选的收益。",
          "测量上下文占用，找出冗余和重复内容|为指令、历史、证据和工具结果分配预算|按任务选择压缩、隐藏旧输出或分区策略|检查缓存复用，保留关键约束与证据|对照优化前后的任务质量、耗时和 Token 用量",
          deps="local.stat"),
    Entry("method.stats", "method", "统计分析", "K-Dense", "matrix", False,
          "结合数据类型和样本条件选择统计方法。",
          "明确研究问题、数据类型和分组方式|检查缺失值、异常值及分布假设|选择统计检验或模型并核对适用条件|估计效应量、区间与统计功效|检查敏感性，报告结果、局限与不确定性",
          deps="local.stat local.chart"),
    Entry("method.model", "method", "AI 模型评测", "Orchestra Research", "research", False,
          "选择可比的模型基线和评测集。",
          "明确评测目标、模型版本与运行环境|选择基准任务、评测集与评价指标|对齐提示模板、样本数和推理参数|核对评测日志、结果与误差范围|比较模型表现和训练进展，说明不可比条件",
          deps="mcp.hf local.stat"),
    Entry("method.creator", "method", "技能创建与优化", "Anthropic", "edit", False,
          "帮助用户把工作方法整理成可复用的技能。",
          "明确技能目标、触发条件与交付格式|编写主指令，组织参考资料、脚本和模板|准备典型任务、边界案例和验收标准|对照使用技能与未使用技能的结果|复核评分、耗时和 Token 消耗，迭代指令|优化触发描述，检查并打包技能"),
    Entry("local.pdf", "tool", "PDF 原文定位", "PyMuPDF", "pdf", True,
          "在获准阅读的 PDF 中定位原文和页码，保留高亮坐标。",
          "当前授权的 PDF、检索词|原文片段、页码和坐标|本地处理"),
    Entry("local.table", "tool", "PDF 表格提取", "PyMuPDF", "matrix", True,
          "从指定页面提取表格，保留列名与页码。",
          "指定页面|单元格、行列和来源|本地处理"),
    Entry("local.stat", "tool", "实验数据统计", "Python", "pulse", True,
          "按数值列统计完整 CSV 或 TSV 中的数量、平均值、最小值和最大值。",
          "含表头的 CSV 或 TSV|计数、均值、范围|本地处理"),
    Entry("local.chart", "tool", "实验数据绘图", "Matplotlib", "flow", True,
          "把已取得的实验数据绘制成对比图。",
          "带表头的 CSV 或 TSV，首列为标签，最多 200 行|数值列对比图（PNG）|本地处理"),
    Entry("local.check", "tool", "实验设计检查", "LumiLeaf", "clipboard", True,
          "检查假设、对照条件和预测记录是否完整，不判断假设真假。",
          "标注假设、对照组、评价指标和预测的实验记录|字段缺失与组别重复提示|本地处理"),
    Entry("local.html", "tool", "网页正文提取", "Trafilatura", "text", False,
          "从已获取的 HTML 中清理导航和重复内容。",
          "已授权的网页内容|正文及来源信息|本地处理"),
    Entry("local.match", "tool", "文献题名匹配", "RapidFuzz", "copy", False,
          "识别疑似重复的题名，保留原始记录供核对。",
          "每行一个题名，最多 300 行|相似候选和相似度|本地处理"),
    Entry("local.bib", "tool", "BibTeX 解析", "BibtexParser", "document", False,
          "读取和规范化文献条目。",
          "BibTeX 文本|结构化题录|本地处理"),
    Entry("crossref", "tool", "学术题录检索", "Crossref", "research", True,
          "通过关键词或 DOI 检索公开论文元数据。",
          "关键词或 DOI|论文题录与出版信息|发送查询词至 Crossref",
          address="https://api.crossref.org/works"),
    Entry("web", "tool", "网页检索", "Bright Data", "link", True,
          "通过 Bright Data SERP API 搜索公开网页，返回链接和摘要。",
          "公开检索词|网页链接和摘要|发送查询词，可能计费",
          address="https://api.brightdata.com"),
    Entry("local.mer", "tool", "Mermaid 流程图与时序图", "Mermaid", "flow", True,
          "在报告预览与导出文件中展示步骤、分支与交互时序。",
          "定稿中可定位的关系或已有 Mermaid 代码块|流程图、时序图等|本地渲染，新增插图可定位原文"),
    Entry("local.visual_explainer", "tool", "Visual Explainer 条形图", "Visual Explainer", "pulse", True,
          "根据终审内容选择图文导览、条件分支、方案对照、时间线、流程回放、趋势图、点图、条形图、组成图或百格图。支持从摘录定位正文。",
          "已审正文、原表指标、引用分布与 Agent 布局|整页设计、交互式流程与 SVG 图表|离线组件仅使用原文片段与可核对的数据"),
    Entry("local.quarto", "tool", "Quarto 报告排版", "Quarto", "document", True,
          "根据 Agent 设计编排报告正文、分栏、提示框、章节编号和目录。不可用时保留内置排版。",
          "终审全文及布局方案|HTML 报告正文与可选目录、编号|本地调用 Quarto，不执行报告中的代码"),
    Entry("mcp.git", "mcp", "GitHub", "GitHub", "branch", False,
          "按关键词查找公开仓库，或在提问指定的仓库中搜索源码、读取文件和提交记录。",
          "搜索公开仓库~search_repositories|搜索源码~search_code|读取文件~get_file_contents|查看提交~get_commit|提交历史~list_commits",
          address="https://api.githubcopilot.com/mcp/readonly"),
    Entry("mcp.oa", "mcp", "OpenAlex", "OurResearch", "research", False,
          "检索学术文献、引用关系和参考文献，使用个人账号额度。",
          "检索论文~search_works|论文详情~get_work|引用关系~list_citations|核对参考文献~resolve_references",
          address="https://mcp.openalex.org/mcp"),
    Entry("mcp.brightdata", "mcp", "Bright Data", "Bright Data", "link", False,
          "抓取公开网页正文，从长文中提取与问题相关的段落，保留原文链接。",
          "读取网页正文~web_fetch", address="https://mcp.brightdata.com/mcp"),
    Entry("mcp.ctx", "mcp", "Context7", "Upstash", "library", True,
          "查找软件库文档和指定版本的示例。",
          "定位软件库~resolve-library-id|查询文档~query-docs",
          address="https://mcp.context7.com/mcp"),
    Entry("mcp.hf", "mcp", "Hugging Face", "Hugging Face", "folder", True,
          "按公开仓库 ID 读取模型或数据集详情。禁用训练与写入。",
          "读取资源详情~hub_repo_details",
          address="https://huggingface.co/mcp"),
    Entry("mcp.arx", "mcp", "arXiv", "blazickjp", "pdf", True,
          "通过本机 arXiv MCP 检索论文，读取摘要、目录与引用。",
          "论文摘要~get_abstract|检索论文~search_papers|论文大纲~get_paper_outline|导出引用~export_citations",
          address="本机 arXiv MCP · stdio"),
    Entry(MCP_SERVER, "mcp", "LumiLeaf MCP Server", "LumiLeaf", "link", True,
          "通过本机 stdio 向已配对的应用提供论文检索、原文、阅读报告和研究功能。", ""),
    Entry("library", "tool", "知识库读取", "LumiLeaf", "library", True,
          "控制研究 Agent 对课题资料的目录与正文访问。", "当前授权的资料|标题和原文|本地处理"),
)
CATALOG = {a.id: a for a in BUILTINS}
METHOD_SCENARIOS.update({
    "method.critical": "审读论文或评审研究方案时，需要判断实验结果能否支持作者的主张，尤其是因果结论。",
    "method.hyp": "观察到异常现象或提出新想法后，需要设计实验来区分几种可能的解释。",
    "method.stats": "拿到分组实验或重复测量数据后，需要比较组间差异、估计效应大小或解释结果的不确定性。",
    "method.eval": "修改 Agent 的提示词、记忆或工具调用策略后，需要比较任务成功率、耗时和 Token 开销。",
    "method.mem": "设计多轮或跨会话 Agent 时，需要决定哪些信息值得保留、何时召回，以及如何纠正过期记忆。",
    "method.opt": "长对话或大量检索结果占满上下文窗口，导致关键信息遗漏、响应变慢或调用成本上升。",
    "method.debug": "程序报错、实验结果偏离预期，或同一任务反复失败，需要定位原因并验证修复效果。",
    "method.model": "为具体任务选择模型，或核对不同论文中的评测分数能否直接比较。",
    "method.creator": "同一套研究流程需要反复执行，或已有技能经常误触发、漏掉关键步骤。",
    "method.review": "撰写综述或准备开题时，需要系统筛选相关研究，梳理共识、争议和研究空白。",
    "research_card": "研究任务开始后，需要在对话中跟踪各个步骤，或在任务完成后回看执行记录。",
    "answer_layout": "研究报告终审后，Agent 根据用户问题和全文决定整页布局，也可保留纯文本。",
    "library_qa": "围绕知识库中的文章提问，需要查找原文、解释作者观点或核对某个结论的出处。",
    "literature_compare": "已选定两篇或更多论文，需要逐项对比研究问题、方法、实验结果和局限。",
})
DOMAIN_NAMES = {"computer_science": "计算机科学", "architecture": "建筑",
                "medicine": "医学与生命科学", "game": "游戏"}
DOMAIN_ICONS = {"computer_science": "code-monitor", "architecture": "building",
                "medicine": "medical", "game": "gamepad"}


def validate_profile(a):
    if (type(a.default) is not bool or not a.custom or not re.fullmatch(r"user\.[a-f0-9]{32}", a.id)
            or a.category not in ("method", "tool", "mcp")):
        raise ValueError("自定义项目标识无效")
    if a.archived is not False or not all(isinstance(v, str) and len(v) <= 8000
                                          for k, v in asdict(a).items() if k not in ("default", "archived", "workflow", "operation")):
        raise ValueError("项目字段无效或过长")
    if a.workflow is not None:
        domain_registry.validate_workflow(a.workflow)
        if a.category != "method" or not a.stages:
            raise ValueError("请完整填写五个阶段，指令中请勿重复使用阶段二级标题。")
    if not a.name.strip() or len(a.name) > 48 or not a.description.strip() or not a.steps.strip():
        raise ValueError("请填写名称、适用场景和执行内容")
    if not a.skill:
        u = urlsplit(a.address)
        if (u.scheme != "https" or not u.hostname or u.username is not None or u.query or u.fragment
                or any(c.isspace() for c in a.address)):
            raise ValueError("请填写不含凭据、参数和片段的 HTTPS 地址")
    if a.operation is not None:
        from .openapi_tools import validate
        validate(a.operation)
        if a.category != "tool" or a.address != a.operation["server"] + a.operation["path"]:
            raise ValueError("OpenAPI 工具配置与接口地址不一致")
    if a.category == "tool" and len(a.steps.split("|")) != 3:
        raise ValueError("工具需要输入、输出与数据范围")
    if a.category == "mcp" and any(not re.fullmatch(r"[a-zA-Z0-9_.-]{1,100}", t)
                                   for t in a.steps.split("|")):
        raise ValueError("工具名称限英文、数字、点、横线与下划线")


def custom_document(a):
    if a.workflow is not None:
        manifest = dict(id=agent_skills.slug(a.id), description=a.description,
                        when=a.description, workflow=a.workflow)
        return domain_registry.staged_text(manifest, a.stages, display_name=a.name)
    body = "# " + a.name + "\n\n" + agent_skills.numbered(a.steps.split("|"))
    metadata = {"display-name": a.name, "author": a.source}
    if len(a.description) > 1024:
        # Older editors accepted long scenarios. Preserve the complete value on migration.
        metadata["lumileaf-when"] = a.description
    return agent_skills.render(agent_skills.slug(a.id), a.description[:1024], body, metadata)


def profile_files(a, root):
    if isinstance(a, CodexEntry):
        folder = Path(a.folder)
    elif a.custom:
        folder = Path(root) / "skills" / "methods" / agent_skills.slug(a.id)
        if not folder.exists():
            return agent_skills.slug(a.id), {"SKILL.md": custom_document(a).encode()}
    else:
        folder = method_folder(a.id)
    return folder.name, skill_packages.directory_files(folder)


def load_profiles(root):
    path = Path(root) / "skills" / "capabilities.json"
    if not path.exists():
        return {"custom": {}, "layers": {}}
    data = json.loads(path.read_text(encoding="utf-8"))
    try:
        if not isinstance(data["layers"], dict) or not isinstance(data["custom"], dict):
            raise ValueError("能力库配置无效")
        for key, item in data["custom"].items():
            if item.get("category") == "method" and "steps" not in item:
                if not re.fullmatch(r"user\.[a-f0-9]{32}", key):
                    raise ValueError("自定义技能标识无效")
                doc = agent_skills.read(path.parent / "methods" / agent_skills.slug(key))
                item.update(name=doc.metadata["display-name"],
                            description=doc.metadata.get("lumileaf-when", doc.description))
                if doc.metadata.get("lumileaf-editor") == "stages":
                    item.update(steps=doc.body, workflow=domain_registry.manifest_for(doc).get("workflow", {}))
                else:
                    item["steps"] = "|".join(agent_skills.steps_from(doc.body))
            a = Entry(**item)
            validate_profile(a)
            if key != a.id:
                raise ValueError("自定义项目与标识不符")
        for item in data["custom"].values():
            if "mcp.zot" in item.get("deps", "").split():
                item["deps"] = " ".join(k for k in item["deps"].split() if k != "mcp.zot")
        for layer in data["layers"].values():
            if not isinstance(layer, dict):
                raise ValueError("能力库权限无效")
            layer.pop("mcp.zot", None)
            if "mcp.paperreader" in layer:
                layer.setdefault(MCP_SERVER, layer.pop("mcp.paperreader"))
            for opt in layer.values():
                if (not isinstance(opt, dict) or any(type(opt.get(k, False)) is not bool
                        for k in ("enabled", "ask", "preferred", "connected", "live"))
                        or not isinstance(opt.get("grant", []), list)
                        or not all(isinstance(v, str) for v in opt.get("grant", []))):
                    raise ValueError("能力库权限无效")
            # Repository selection now belongs to one question, never to a settings layer.
            layer.get("mcp.git", {}).pop("repo", None)
    except (TypeError, KeyError, AttributeError) as exc:
        raise ValueError("能力库配置无效") from exc
    return data


def save_profiles(root, data):
    path = Path(root) / "skills" / "capabilities.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    custom = {}
    for key, item in data["custom"].items():
        if item["category"] != "method":
            custom[key] = item
            continue
        a = Entry(**item)
        validate_profile(a)
        folder = path.parent / "methods" / agent_skills.slug(a.id)
        target = folder / "SKILL.md"
        if folder.parent.is_symlink() or folder.is_symlink() or target.is_symlink():
            raise ValueError("自定义技能目录无效")
        folder.mkdir(parents=True, exist_ok=True)
        text = custom_document(a)
        if not target.exists() or target.read_text("utf-8") != text:
            atomic_write(target, text)
        custom[key] = {k: v for k, v in item.items() if k not in {"name", "description", "steps", "workflow"}}
    atomic_write(path, json.dumps({**data, "custom": custom}, ensure_ascii=False, indent=2))


def set_codex_folder(root, directory):
    data = load_profiles(root)
    if directory is not None:
        docs, skipped = codex_skills.scan(directory)
        if not docs:
            raise ValueError("未发现可用技能。请检查所选目录下是否有「技能名/SKILL.md」。" +
                             "、".join(skipped[:3]))
        data["codex_skills"] = str(directory)
    else:
        data.pop("codex_skills", None)
        for layer in data["layers"].values():
            for key in list(layer):
                if key.startswith("codex."):
                    del layer[key]
    save_profiles(root, data)


def connected_skills(data):
    directory = data.get("codex_skills")
    if not isinstance(directory, str) or not directory:
        return {}
    try:
        docs, _ = codex_skills.scan(directory)
    except (OSError, ValueError):
        return {}  # A missing external folder must not break the rest of the library.
    result = {}
    for folder, doc in docs.values():
        key = codex_skills.identifier(folder)
        result[key] = CodexEntry(key, "method", doc.name, "Codex", "skills", False,
                                 doc.description, "", folder=str(folder))
    return result


def entries(data):
    return {**CATALOG, **{k: Entry(**v) for k, v in data["custom"].items()}, **connected_skills(data)}


def layers(data, project=None, turn=None):
    prefs = data["layers"]
    result = [prefs.get("global", {})]
    if project:
        result.append(prefs.get("project:" + project, {}))
    if turn is not None:
        result.append(turn)
    return result


def effective(a, scopes):
    result = dict(enabled=a.default, preferred=False, ask=a.preview or a.operation is not None, connected=False,
                  grant=[])
    if a.id in MCP and a.default:
        result.update(connected=True, grant=a.steps.split("|"))
    for index, layer in enumerate(scopes):
        override = layer.get(a.id, {})
        if not index:
            result.update(override)
            # Old simulated approvals never grant network access.
            if a.id in MCP and override and not override.get("live"):
                result.update(enabled=False, connected=False, grant=[])
        else:
            result["enabled"] &= override.get("enabled", True)
            result["ask"] |= override.get("ask", False)
            result["preferred"] = override.get("preferred", result["preferred"])
            if "grant" in override:
                result["grant"] = [t for t in result["grant"] if t in override["grant"]]
    if a.preview:
        result["enabled"] = False
    if a.system:
        # Older releases exposed switches for the two built-in task handlers.
        result["enabled"] = True
    if a.category == "mcp":
        if a.id in MCP:
            result["grant"] = [g for g in a.steps.split("|") if g in result["grant"]]
        result["enabled"] &= bool(result["connected"] and result["grant"])
    return result


def domain_entry(item):
    return Entry(item["id"], "domain", DOMAIN_NAMES.get(item["id"], item["id"]),
                 "用户" if item["origin"] == "user" else "LumiLeaf", DOMAIN_ICONS.get(item["id"], "folder"),
                 not item.get("opt_in") and not item.get("disabled"), item["description"], item["when"],
                 archived=item.get("disabled", False))


def document_steps(doc):
    """Keep the localized overview for unmodified copies of bundled documents."""
    for key in UPSTREAM:
        folder = method_folder(key)
        if (doc.description == agent_skills.read(folder, header_only=True).description
                and doc.body == agent_skills.read(folder).body):
            return CATALOG[key].steps.split("|")
    numbered = re.findall(r"(?m)^\d+[.)]\s+(.+)", doc.body)
    headings = re.findall(r"(?m)^##\s+(.+)", doc.body)
    return numbered or headings or [doc.body[:400] + ("…" if len(doc.body) > 400 else "")]


def method_profile(a, question=""):
    if a.custom and a.workflow is not None:
        return DomainSkill(a.id, a.name, a.description, a.workflow, a.stages)
    if isinstance(a, CodexEntry):
        folder = Path(a.folder)
        doc = codex_skills.read(folder)
    elif a.custom:
        # Use the same snapshot selected by the caller, including legacy profiles.
        doc = agent_skills.Document({"name": agent_skills.slug(a.id), "description": a.description},
                                    agent_skills.numbered(a.steps.split("|")))
        folder = None
    else:
        folder = method_folder(a.id)
        doc = agent_skills.read(folder)
    steps = a.steps.split("|") if a.id in UPSTREAM else ()
    instructions = agent_skills.instructions(doc, folder, question, steps=steps)
    # The planner already sees the full handbook. These built-in methods teach
    # a process, unlike skills whose templates are needed to produce the answer.
    if steps and not a.custom and a.id in {"method.mem", "method.opt", "method.eval",
                                          "method.critical", "method.debug", "method.hyp"}:
        instructions["report"] = f"\n{a.name}（仅参考与原问有关的做法）：" + "；".join(steps)
    instructions.update(draft=f"按{a.name}检查证据缺口，不能将设想当作实测。",
                        evaluate="检查是否达到所选方法中的验证条件，不新增用户未要求的任务。",
                        summary=f"按{a.name}只总结有依据的内容，不宣称未执行的操作。")
    return DomainSkill(a.id, a.name, a.description, {}, instructions)


def report_access(data, project, ceiling):
    """Reopening an existing report must respect current global and project restrictions."""
    scope = layers(data, project)
    if "library" not in ceiling["tools"] or not effective(CATALOG["library"], scope)["enabled"]:
        return frozenset()
    return frozenset(k for k in report_tools(ceiling) if effective(CATALOG[k], scope)["enabled"])


def saved_report_tools(run, automatic):
    """Recover planned presentation tools for the legacy seven-tool desktop snapshot.

    Only the local view of published output is affected. Never modify a research
    policy, include a newly gated tool, or widen a narrowed allowlist.
    """
    policy = run.get("policy", {})
    allowed = report_tools(policy)
    legacy = {"local.chart", "local.check", "local.html", "local.mer",
              "local.pdf", "local.stat", "local.table"}
    if ("local.mer" not in allowed or set(policy.get("local_tools", ())) != legacy
            or "library" not in policy.get("tools", ()) or not run.get("answer_layout")):
        return allowed
    plan = next((row[1] for row in reversed(run.get("trace", ()))
                 if len(row) > 1 and str(row[1]).startswith("排版选择 · ")), "")
    for key, name in (("local.quarto", "Quarto"), ("local.visual_explainer", "Visual Explainer")):
        if key in automatic and name in plan:
            allowed = allowed | {key}
    return allowed


def runtime_settings(data, project, turn=None):
    """Intersect this selection with existing policy at the point of dispatch."""
    scope = layers(data, project, turn)
    catalog = entries(data)
    # This inbound server never appears in the agent's outbound tool or skill allowlists.
    settings = {k: effective(a, scope) for k, a in catalog.items() if not a.preview and k != MCP_SERVER}
    for k, meta in discover_domain_skills().items():
        if k not in catalog:
            settings[k] = effective(domain_entry(dict(meta, origin="user")), scope)
    skills = set(SYSTEM_CATEGORIES)
    active = {k for k, v in settings.items() if v["enabled"]}
    http = {k: a for k, a in catalog.items() if k in active and a.operation is not None}
    skills.update(active - LIVE_TOOLS - http.keys())
    skills.difference_update(set(settings) - active)
    methods = {k: a for k, a in catalog.items() if a.category == "method" and k in skills and not a.system}
    return dict(skills=sorted(skills), tools=sorted((active & LIVE_TOOLS) | ({"openapi"} if http else set())),
                get_tools=http,
                preferred=sorted(k for k in active if settings[k]["preferred"]),
                ask=sorted(k for k in active if settings[k]["ask"]),
                methods=methods, mcp={k: dict(tools=[g.partition("~")[2] for g in settings[k]["grant"]])
                    for k in sorted(active & MCP)})


def authorize_run(settings, policy, sources, paper, web, confirm, *, catalog=False):
    """Prompt on the UI thread and only narrow the existing runtime policy."""
    tools = set(settings["tools"]) & (set(policy["tools"]) | set(policy.get("local_tools", LOCAL_TOOLS)))
    if "local.pdf" not in tools:
        tools.discard("local.table")
    active = set(policy["tools"]) & tools
    if not paper or catalog:
        active.difference_update(PAPER_MCP | {"crossref"})
    if not web or catalog:
        active.difference_update(WEB_MCP | {"web", "openapi"})
    approved = []
    if "openapi" in active:
        for k, entry in settings.get("get_tools", {}).items():
            if k in policy.get("get_tools", settings["get_tools"]) and (k not in settings["ask"] or confirm(entry)):
                approved.append(k)
    if not approved:
        tools.discard("openapi")
    if "library" in active and not catalog:
        active.update(tools.intersection(REPORT_TOOLS))
        if any(s.get("kind") == "paper" for s in sources):
            active.update({"local.pdf", "local.table"} & tools)
        if any(s.get("title", "").lower().endswith((".csv", ".tsv")) for s in sources):
            active.update({"local.stat", "local.chart"} & tools)
        if any(s.get("kind") == "text" for s in sources):
            active.update({"local.check", "local.match", "local.html", "local.bib"} & tools)
        if len(sources) > 1:
            active.update({"local.match"} & tools)
        if web and active & (WEB_MCP | {"web"}):
            active.update({"local.html"} & tools)
    for key in settings["ask"]:
        if key in active and not confirm(CATALOG[key]):
            tools.discard(key)
            if key == "library":
                active.difference_update(LIVE_TOOLS - TOOLS)
            if key == "local.pdf":
                active.discard("local.table")
    tools.difference_update((MCP | set(settings["ask"])) - active)
    if "library" not in tools:
        tools.difference_update(LOCAL_TOOLS)
    restrictions = dict(skills=settings["skills"], tools=sorted(tools & TOOLS),
                        local_tools=sorted(tools - TOOLS))
    if approved:
        restrictions["get_tools"] = sorted(approved)
    if "local.pdf" not in tools and not catalog:
        restrictions["sources"] = [s["id"] for s in sources if s.get("kind") != "paper"]
    return resolve(policy, restrictions)


def version(settings):
    payload = dict(settings)
    for group in ("methods", "get_tools"):
        payload[group] = {k: asdict(a) for k, a in settings.get(group, {}).items()}
    return content_id(payload)


def live_guard(root, project, turn, settings, existing):
    """Recheck on edits without reloading every domain on each dispatch."""
    path = Path(root) / "skills" / "capabilities.json"
    last = None

    def check():
        nonlocal last
        if not existing():
            return False
        try:
            stamp = path.stat() if path.exists() else False
            if stamp != last:
                current = runtime_settings(load_profiles(root), project, turn)
                if (set(settings["tools"]) - set(current["tools"])
                        or set(settings["skills"]) - set(current["skills"])
                        or (set(current["ask"]) - set(settings["ask"])) & (set(settings["tools"]) | settings.get("get_tools", {}).keys())
                        or any(current["get_tools"].get(k) != a for k, a in settings.get("get_tools", {}).items())
                        or any(current["mcp"].get(k) != v for k, v in settings.get("mcp", {}).items())
                        or any(current["methods"].get(k) != a for k, a in settings["methods"].items())):
                    return False
                last = stamp
            return True
        except (ValueError, OSError):
            return False
    return check
