"""Local Lucide artwork for capability rows. No skill-provided files are rendered."""
from functools import lru_cache
from pathlib import Path
import re
from unicodedata import normalize

from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from .theme import theme_color
from .work_rail import menu_symbol_icon

ICON_DIR = Path(__file__).resolve().parents[1] / "assets" / "lucide"
DEFAULTS = {"method": "layers", "domain": "layers", "tool": "wrench", "mcp": "plug"}

# More specific tasks precede general subjects. English patterns match whole tokens.
_RULES = (
    ("git-branch", "github|git|代码仓库"),
    ("share-2", "openalex|引文网络"),
    ("scroll-text", "arxiv|预印本|preprints?"),
    ("boxes", "hugging ?face|模型仓库"),
    ("book-marked", "context7|软件文档"),
    ("file-down", "bright ?data|网页抓取|web fetch|scrap(?:e|ing)"),
    ("languages", "翻译|双语|译文|translat(?:e|or|ion|ing)|bilingual"),
    ("notebook-pen", "笔记|批注|标注|notes?|annotations?"),
    ("pen-line", "写作|润色|改写|校对|撰写|writing|polish|proofread|rewrite"),
    ("book-open-text", "文献综述|系统综述|综述|literature review|systematic review"),
    ("file-text", "摘要|总结|概括|提炼|summar(?:y|ies|ize|ization)|abstract"),
    ("braces", "bibtex|题录解析"),
    ("quote", "引用|引文|参考文献|citations?|references?|bibliography"),
    ("columns-2", "比较|对比|compar(?:e|ison)"),
    ("shield-check", "批判|事实核查|证据核验|critical thinking|fact check"),
    ("clipboard-check", "实验检查|实验设计检查|实验核查|实验审查"),
    ("flask-conical", "实验|假设|experiments?|hypothes[ie]s"),
    ("chart-no-axes-combined", "效果评估|评测|benchmark|evaluation"),
    ("chart-line", "可视化|绘图|图表|plot|visualization|charts?"),
    ("chart-column", "统计分析|数据分析|data analysis|statistical analysis"),
    ("sigma", "统计|均值|方差|statistics|stats"),
    ("calculator", "公式|数学|计算器|方程|math|equations?|calculator|latex"),
    ("table-2", "表格|电子表|tables?|csv|tsv|excel|spreadsheet"),
    ("image", "图片|图像|插图|images?|figures?|ocr"),
    ("files", "去重|题名匹配|deduplication"),
    ("database", "数据库|数据集|database|datasets?|sql"),
    ("workflow", "流程图|工作流|mermaid|workflow|flowchart"),
    ("brain-circuit", "记忆|memory"),
    ("network", "上下文|知识图谱|context|knowledge graph"),
    ("bug", "调试|排错|故障|debug(?:ger|ging)?|bugs?"),
    ("file-code-2", "工程实现|复现|implementation|reproducibility"),
    ("code-xml", "代码|编程|程序设计|code|coding|python|programming"),
    ("wand-sparkles", "技能创建|创建技能|skill creator"),
    ("list-checks", "进度|清单|checklist|progress"),
    ("panels-top-left", "排版|layout"),
    ("globe", "网页搜索|网页检索|联网|web search"),
    ("text", "正文|html|article extraction"),
    ("search", "检索|搜索|查找|search|retrieval|crossref|doi"),
    ("messages-square", "问答|qa|q&a"),
    ("library-big", "知识库|资料库|library|knowledge base"),
    ("stethoscope", "医学|医疗|临床|medicine|medical|clinical"),
    ("microscope", "生物|生命科学|基因|细胞|biology|biomedical|genomics|microscopy"),
    ("building-2", "建筑|architecture"),
    ("gamepad-2", "游戏|games?|gaming"),
    ("monitor-cog", "计算机|computer science"),
    ("bot", "模型|智能体|agent|llm|model|ai"),
    ("file-search", "pdf|论文|papers?"),
)
NAMES = {name for name, _ in _RULES} | set(DEFAULTS.values())


def _keywords(pattern):
    # Keep Latin tokens whole, but allow names such as PDF翻译 and AI写作.
    return re.compile("|".join(r"(?<![a-z0-9])" + word + r"(?![a-z0-9])" if word.isascii() else word
                               for word in pattern.split("|")))


_MATCHERS = [(name, _keywords(pattern)) for name, pattern in _RULES]

_COLORS = {
    "#adbed4": "file-code-2",
    "#c4a7f7": "shield-check gamepad-2 wand-sparkles clipboard-check",
    "#74d2a9": "flask-conical network stethoscope microscope workflow chart-line languages",
    "#89b8ff": "chart-no-axes-combined chart-column table-2 panels-top-left monitor-cog file-search database calculator",
    "#e0b95f": "bug building-2 braces scroll-text notebook-pen pen-line",
    "#bf9be3": "book-open-text book-marked library-big messages-square quote",
    "#b3a7f7": "brain-circuit git-branch files bot boxes",
}
_TINTS = {name: color for color, names in _COLORS.items() for name in names.split()}


def icon_name(entry):
    """Return a local match only for user profiles and imported skills."""
    if not entry.custom and entry.source != "用户":
        return None
    for field in (entry.name, entry.description):
        text = normalize("NFKC", field).casefold().replace("-", " ").replace("_", " ")
        for name, pattern in _MATCHERS:
            if pattern.search(text):
                return name
    return DEFAULTS[entry.category]


def icon_color(name):
    return theme_color(_TINTS.get(name, "#66ddda"))


@lru_cache(maxsize=150)
def artwork(name, color):
    # Only allow names from the shipped set, even with an edited profile.
    if name not in NAMES:
        name = "layers"
    raw = (ICON_DIR / (name + ".svg")).read_bytes()
    renderer = QSvgRenderer(raw.replace(b"currentColor", color.encode("ascii")))
    pixmap = QPixmap(44, 44)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(2)
    return pixmap


def catalog_artwork(entry):
    name = icon_name(entry)
    if name is not None:
        color = icon_color(name)
        return artwork(name, color), color

    color = {"shield": "#c4a7f7", "target": "#74d2a9", "pulse": "#89b8ff",
             "settings": "#e0b95f", "library": "#bf9be3", "matrix": "#89b8ff",
             "flow": "#74d2a9", "branch": "#b3a7f7", "building": "#e0b95f",
             "code-monitor": "#89b8ff", "gamepad": "#c4a7f7",
             "medical": "#74d2a9"}.get(entry.icon, "#66ddda")
    pixmap = menu_symbol_icon(entry.icon, color=color, size=44).pixmap(44, 44)
    pixmap.setDevicePixelRatio(2)
    return pixmap, theme_color(color)
