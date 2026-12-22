"""Display local tool artifacts on the Qt thread, outside model messages."""
import base64

from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QLabel, QSizePolicy


def render_image(parent, result, done):
    if result.get("chart_png"):
        try:
            raw = base64.b64decode(result["chart_png"], validate=True)
            width = int.from_bytes(raw[16:20], "big")
            height = int.from_bytes(raw[20:24], "big")
            if len(raw) < 2_000_000 and 0 < width * height <= 2_000_000:
                image = QImage.fromData(raw, "PNG")
                if not image.isNull():
                    return done(image)
        except (ValueError, TypeError):
            pass
        return done(None)
    from paperreader.research_agent.text_tools import flow_source
    from .mermaid import MermaidRenderer
    try:
        code = flow_source(result["diagram"])
    except (ValueError, TypeError, KeyError):
        return done(None)
    renderer = MermaidRenderer(parent)

    def received(_, image):
        renderer.deleteLater()
        done(image)

    renderer.ready.connect(received)
    renderer.request("flow", code, {"background": "#ffffff", "primaryColor": "#dcf6fa",
                                    "primaryTextColor": "#152337", "lineColor": "#167384"})


class ToolImage(QLabel):
    def __init__(self, max_height=320):
        super().__init__("正在渲染…")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.picture = None
        self.max_height = max_height

    def display(self, image):
        if image is None:
            self.setText("无法渲染图像，请检查输入格式。")
            return
        self.picture = QPixmap.fromImage(image)
        self.setStyleSheet("background:white; border-radius:6px; padding:4px;")
        self.fit_picture()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_picture()

    def fit_picture(self):
        if self.picture is None:
            return
        size = QSize(max(1, self.width() - 10), self.max_height)
        pixmap = self.picture.scaled(size, Qt.AspectRatioMode.KeepAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation)
        self.setPixmap(pixmap)
        self.setFixedHeight(pixmap.height() + 10)


def show_figures(card, evidence):
    figures = [e for e in evidence if e.get("diagram") or e.get("chart_png")]
    if getattr(card, "figures", []) == figures:
        return
    card.figures = figures
    layout = card.figure_layout
    while layout.count():
        layout.takeAt(0).widget().deleteLater()
    for item in figures:
        title = QLabel()
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setText(("流程图" if item.get("diagram") else "实验数据绘图") + " · " + item["title"])
        title.setWordWrap(True)
        layout.addWidget(title)
        image = ToolImage()
        layout.addWidget(image)
        render_image(image, item, image.display)
