"""Run fixed, public examples with the production adapters, without session data."""
import base64
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from .local_tools import column_summary
from .operations import PDF_LOCK, RunLimit, find_passages, search_academic
from .search import search_web
from .text_tools import transform

QUERY = "Deep Residual Learning for Image Recognition"
DATA = "model,score\nBaseline,72\nAblation,78\nFull,84"
EXAMPLES = {
    "local.chart": ("scores.csv", DATA, "绘图 score"),
    "local.check": ("design.txt", "假设：增加训练数据能提高准确率\n实验组：2000 条\n对照组：1000 条\n评价指标：准确率", "检查实验设计"),
    "local.html": ("article.html", "<html><body><nav>站点导航</nav><article><h1>模型评测</h1>"
                   "<p>研究团队在相同测试集上对比了三个模型。完整模型的准确率达到 84%，高于基线模型的 72%。</p>"
                   "</article><footer>页尾链接</footer></body></html>", "提取网页正文"),
    "local.match": ("titles.txt", QUERY + "\nDeep Residual Learning for Image Recogniton\nAttention Is All You Need", "题名去重"),
    "local.bib": ("papers.bib", "@inproceedings{he2016deep,\n title={" + QUERY + "},\n"
                  " author={He, Kaiming and Zhang, Xiangyu and Ren, Shaoqing and Sun, Jian},\n"
                  " year={2016}, doi={10.1109/CVPR.2016.90}\n}", "解析题录"),
    "local.mer": ("pipeline.mmd", "flowchart LR\n  A[导入数据] --> B[统计指标] --> C[生成图表]", "渲染流程图"),
}


def require(ok):
    if not ok:
        raise ValueError("结果与样例预期不符")


def pdf_example(key):
    from lumileaf.services.lazy import fitz
    with TemporaryDirectory() as folder:
        path = Path(folder) / "example.pdf"
        with PDF_LOCK, fitz.open() as doc:
            page = doc.new_page()
            page.insert_text((50, 40), "Model accuracy score on the validation dataset.")
            for x in (50, 150, 250):
                page.draw_line((x, 60), (x, 180))
            for y in (60, 100, 140, 180):
                page.draw_line((50, y), (250, y))
            for i, value in enumerate(("model", "score", "A", "72", "B", "84")):
                page.insert_text((60 + i % 2 * 100, 80 + i // 2 * 40), value)
            doc.save(path)
        limit = RunLimit()
        limit.local_tools = [key]
        query = "提取第 1 页表格 score" if key == "local.table" else "validation dataset accuracy"
        found = find_passages(dict(kind="paper", path=str(path)), query, limit)
        require(found and found[0]["page"] == 0 and found[0]["rects"])
        text = found[0]["text"]
        require(("A\t72" in text and "B\t84" in text) if key == "local.table" else "accuracy" in text)
        return dict(sample="example.pdf · " + query, output="第 1 页\n" + text)


def run_example(key):
    if key == "local.visual_explainer":
        from .report_tools import comparisons
        sample = "| 方法 | 准确率 |\n|---|---|\n| 基线 | 72% |\n| 完整模型 | 84% |"
        chart = next(comparisons(sample), None)
        require(chart and chart["rows"] == [("基线", "72"), ("完整模型", "84")])
        return dict(sample=sample, chart=chart, output="准确率对比 · 基线 72%，完整模型 84%")
    if key == "local.quarto":
        from .report_tools import executable
        from .report_composition import quarto_sections
        from subprocess import SubprocessError
        cli = executable("quarto")
        if not cli:
            return dict(error="未找到 Quarto。请安装 Quarto 或设置 LUMILEAF_QUARTO。报告将使用内置排版。")
        try:
            chapters = [(title, [(style, [f'<div data-pr-block="{i}">{text}</div>'], 50)])
                        for i, (title, style, text) in enumerate((
                            ("目标", "lead", "比较两种方法"), ("结果", "prose", "差异很小"),
                            ("限制", "note", "样本量有限")), 1)]
            toc, body = quarto_sections(cli, chapters, dict(toc="side", numbered=True))
        except (OSError, ValueError, SubprocessError):
            return dict(error="Quarto 未能编排报告。请检查本地安装，报告将使用内置排版。")
        require("样本量有限" in body and "pr-note" in body and all(f'href="#sec{i}"' in toc for i in range(1, 4)))
        return dict(sample="含三个章节的示例报告", output="已编排正文与提示框，生成 3 个章节编号和 3 个可跳转的目录链接。")
    if key in ("local.pdf", "local.table"):
        return pdf_example(key)
    if key == "library":
        text = "The validation accuracy improved from 72% to 84%."
        hits = find_passages(dict(kind="text", text=text), "validation accuracy", RunLimit())
        require(hits and hits[0]["text"] == text and hits[0]["line"] == 1)
        return dict(sample="在样例文本中检索 validation accuracy", output="第 1 行 · " + hits[0]["text"])
    if key == "local.stat":
        result = column_summary(dict(title="scores.csv", text=DATA), "统计均值")
        require(result and "均值 78" in result and "最小 72" in result and "最大 84" in result)
        return dict(sample=DATA, output=result)
    if key in ("web", "crossref"):
        rows = (search_web if key == "web" else search_academic)(QUERY)
        field = "url" if key == "web" else "id"
        hit = next((r for r in rows if r.get("title") and r.get(field)
                    and "residual" in r["title"].lower()), None)
        require(hit and hit[field].lower().startswith(("https://", "http://") if key == "web" else "10."))
        return dict(sample=QUERY, output=hit["title"] + "\n" + hit[field])
    title, text, question = EXAMPLES[key]
    result = transform(key, dict(title=title, text=text), question)
    output = result.get("calculated") or result.get("body")
    if key == "local.chart":
        from PIL import Image
        with Image.open(BytesIO(base64.b64decode(result["chart_png"], validate=True))) as image:
            image.load()
            require(image.format == "PNG" and image.size == (840, 408)
                    and image.convert("L").getextrema()[0] < 200 and "72 至 84" in output)
    elif key == "local.html":
        require("84%" in output and "站点导航" not in output and "页尾链接" not in output)
    elif key == "local.check":
        require("未识别 预测。" in output and "对照组" in output)
    elif key == "local.match":
        require("展示 1 对" in output and QUERY in output and "Recogniton" in output)
    elif key == "local.bib":
        require(QUERY in output and "10.1109/CVPR.2016.90" in output and "he2016deep" in output)
    elif key == "local.mer":
        # A real image is required before the UI reports success.
        require(result["diagram"] == text)
    return dict(result, sample=text, output=output)


def skill_example(entry):
    from .capabilities import SYSTEM_CATEGORIES, method_profile
    from .domain_registry import load_domain_skill
    from .skill_library import read_skill

    question = entry.when or entry.description
    if entry.system:
        prompt = read_skill(entry.id, SYSTEM_CATEGORIES[entry.id])["spec"]["prompt"]
    else:
        skill = (load_domain_skill(entry.id, question=question) if entry.category == "domain"
                 else method_profile(entry, question))
        require(skill)
        prompt = skill.instructions["answer"]
    require(prompt.strip())
    return dict(sample=question, output=f"成功加载 {len(prompt)} 字符的指令。只验证技能加载，未调用模型或关联服务。")
