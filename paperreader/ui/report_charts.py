"""Render the bundled Visual Explainer primitives in Qt, using data-only arguments."""
from functools import lru_cache
from html import escape

from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget
from PySide6.QtSvgWidgets import QSvgWidget

from paperreader.research_agent.report_tools import ASSETS
from .theme import theme_color


@lru_cache(maxsize=1)
def _script():
    return (ASSETS / "visual-explainer/bars.js").read_text(encoding="utf-8") + "\nVisualExplainer.render"


def chart_svg(chart, *, desktop=False):
    # A fresh engine only loads the bundled function. It has no network, file
    # bridge, or evaluation of text from the model or the evidence.
    if QCoreApplication.instance() is None:
        return ""
    try:
        from PySide6.QtQml import QJSEngine
        script = _script()
    except (ImportError, OSError, UnicodeError):
        return ""
    engine = QJSEngine()
    render = engine.evaluate(script)
    if not render.isCallable():
        return ""
    # The upstream SVG measures labels in monospace cells. Reserve two for CJK.
    rows = [[name + "\u200b" * sum(ord(c) > 255 for c in name), value] for name, value in chart["rows"]]
    args = [engine.toScriptValue(x) for x in (rows, chart["title"], chart["unit"])]
    result = render.call(args)
    if result.isError():
        return ""
    ink = theme_color("#e4ebf5") if desktop else "#173e41"
    bar = theme_color("#66ddda") if desktop else "#20796e"
    return (result.toString().replace("\u200b", "")
            .replace('<svg ', '<svg xmlns="http://www.w3.org/2000/svg" ')
            .replace('<text ', f'<text font-size="12" font-family="monospace" fill="{ink}" ')
            .replace('<rect ', f'<rect fill="{bar}" '))


def chart_html(chart):
    svg = chart_svg(chart)
    if not svg:
        return ""
    return f'<figure class="bars"><figcaption>{escape(chart["title"])}</figcaption>{svg}</figure>'


def chart_widget(chart):
    svg = chart_svg(chart, desktop=True)
    if not svg:
        return None
    view = QSvgWidget()
    view.load(svg.encode())
    view.renderer().setAspectRatioMode(Qt.AspectRatioMode.KeepAspectRatio)
    view.setFixedHeight(36 * len(chart["rows"]))
    view.setMaximumWidth(560)
    view.setMinimumWidth(0)
    view.setAccessibleName(chart["title"] + "，" + "，".join(f"{n} {v}{chart['unit']}" for n, v in chart["rows"]))
    box = QWidget()
    layout = QVBoxLayout(box)
    layout.setContentsMargins(6, 4, 6, 8)
    title = QLabel()
    title.setTextFormat(Qt.TextFormat.PlainText)
    title.setText(chart["title"])
    title.setWordWrap(True)
    title.setObjectName("PanelTitle")
    layout.addWidget(title)
    layout.addWidget(view)
    return box
