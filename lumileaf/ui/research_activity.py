"""Run-local activity for the discussion and the workflow sidebar."""
from datetime import datetime

from PySide6.QtCore import QEasingCurve, QEvent, QPropertyAnimation, Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QApplication, QBoxLayout, QGraphicsDropShadowEffect, QGraphicsOpacityEffect, QHBoxLayout, QPushButton,
    QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from lumileaf.research_agent.path_events import supplement_result
from .research_overview import clickable, divider, label
from .research_path import ExecutionPathView
from .research_trace import TraceIcon
from .theme import theme_color
from .work_rail import WorkRailButton


def elapsed(start, finish=None):
    if not start:
        return "00:00"
    try:
        beginning = datetime.fromisoformat(start)
        end = datetime.fromisoformat(finish) if finish else datetime.now(tz=beginning.tzinfo)
        minutes, seconds = divmod(max(0, int((end - beginning).total_seconds())), 60)
    except (ValueError, TypeError):
        return ""
    hours, minutes = divmod(minutes, 60)
    return (f"{hours:02d}:" if hours else "") + f"{minutes:02d}:{seconds:02d}"


class RunTime:
    """Use the same start and end events as the trace, including restored runs."""
    def __init__(self, owner, display):
        self.display = display
        self.clock = QTimer(owner)
        self.clock.setInterval(1000)
        self.clock.timeout.connect(self.tick)

    def bind(self, run):
        self.run = run
        live = run.get("status") == "运行中"
        if live and not self.clock.isActive():
            self.clock.start()
        elif not live:
            self.clock.stop()
        self.tick()

    def tick(self):
        events = self.run.get("trace", [])
        live = self.run.get("status") == "运行中"
        finish = events[-1][0] if events and not live else None
        self.display.setText(elapsed(events[0][0] if events else None, finish) if live or events else "")


class BranchNavigation(QWidget):
    """Navigate the actual parallel branches, including later rounds of research."""
    def __init__(self, view):
        super().__init__()
        self.view = view
        self.nodes = []
        self.keys = []
        layout = QHBoxLayout(self)
        layout.setContentsMargins(5, 4, 5, 6)
        layout.setSpacing(5)
        layout.addStretch()

        def control(text, name, action):
            button = QPushButton(text)
            button.setObjectName(name)
            button.setFixedSize(29, 26)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(action)
            layout.addWidget(button)
            return button

        self.prev = control("‹", "BranchArrow", lambda: self.step(-1))
        self.prev.setAccessibleName("上一个分支")
        for _ in range(4):
            key = control("", "BranchJump", self.jump)
            key.setCheckable(True)
            self.keys.append(key)
        self.next = control("›", "BranchArrow", lambda: self.step(1))
        self.next.setAccessibleName("下一个分支")
        layout.addStretch()
        self.locate = WorkRailButton("target", "定位执行节点", self)
        self.locate.setFixedSize(30, 30)
        self.locate.ICON_SIZE = 17
        self.locate.clicked.connect(self.locate_current)
        layout.addWidget(self.locate)
        for bar in (view.horizontalScrollBar(), view.verticalScrollBar()):
            bar.valueChanged.connect(self.refresh)
            bar.rangeChanged.connect(self.refresh)

    def bind(self):
        graph = self.view.graph
        self.nodes = [graph.buttons[n["id"]] for layer in graph.layers if len(layer) > 1 for n in layer]
        self.setVisible(bool(self.nodes))
        self.refresh()

    def refresh(self):
        if not self.nodes:
            return
        rect = self.view.viewport().rect().translated(self.view.horizontalScrollBar().value(),
                                                     self.view.verticalScrollBar().value())
        center = rect.center()
        points = [n.geometry().center() for n in self.nodes]
        nearest = min(range(len(points)), key=lambda i: (points[i] - center).manhattanLength())
        visible = [i for i, point in enumerate(points) if rect.contains(point)]
        start = max(0, min(nearest-1, len(self.nodes)-len(self.keys)))
        for i, button in enumerate(self.keys, start):
            button.setVisible(i < len(self.nodes))
            if i < len(self.nodes):
                node = self.nodes[i]
                button.setProperty("branchIndex", i)
                button.setText(node.node["label"])
                button.setAccessibleName(node.accessibleName())
                button.setToolTip(node.toolTip())
                button.setChecked(i in visible)
        row = [i for i, point in enumerate(points) if point.y() == points[nearest].y()]
        self.before = max((i for i in row if self.nodes[i].x() < rect.left()), default=row[0]-1)
        self.after = min((i for i in row if self.nodes[i].geometry().right() > rect.right()), default=row[-1]+1)
        self.prev.setEnabled(self.before >= 0)
        self.next.setEnabled(self.after < len(self.nodes))
        self.locate.setToolTip("定位执行节点" if self.view.active_node else "回到工作流起点")
        self.locate.setAccessibleName(self.locate.toolTip())

    def step(self, direction):
        self.view.follow_node(self.nodes[self.before if direction < 0 else self.after])

    def jump(self):
        self.view.follow_node(self.nodes[self.sender().property("branchIndex")])
        self.refresh()

    def locate_current(self):
        self.view.follow_node(self.view.active_node or self.view.graph.buttons["plan"])


class WorkflowPanel(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 10, 0, 0)
        self.summary = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.summary.setContentsMargins(12, 0, 12, 3)
        layout.addLayout(self.summary)
        header = QHBoxLayout()
        self.title = label("", "PanelTitle")
        self.status = label("", "ResearchStatus")
        header.addWidget(self.title)
        header.addWidget(self.status)
        header.addStretch()
        self.summary.addLayout(header)
        info = QHBoxLayout()
        info.setSpacing(12)
        self.count = label("", "ResearchOverviewMuted")
        info.addWidget(self.count, 1)
        duration = label("", "ResearchOverviewMuted")
        self.duration = RunTime(self, duration)
        info.addWidget(duration)
        self.summary.addLayout(info)
        layout.addWidget(divider())
        self.legend = label("实线 执行　点线 输入　回箭头 重做", "ResearchOverviewMuted")
        self.legend.setContentsMargins(12, 4, 0, 2)
        self.legend.setToolTip("悬停或选中节点查看跨层输入，虚线表示尚未执行的步骤。")
        layout.addWidget(self.legend)
        self.view = ExecutionPathView()
        layout.addWidget(self.view, 1)
        self.navigation = BranchNavigation(self.view)
        layout.addWidget(self.navigation)
        self.empty = label("", "ResearchOverviewMuted", wrap=True)
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.empty, 1)
        self.bind({}, [], None)

    def resizeEvent(self, event):
        direction = QBoxLayout.Direction
        self.summary.setDirection(direction.TopToBottom if event.size().width() < 365 else direction.LeftToRight)
        super().resizeEvent(event)

    def bind(self, run, layers, focus, status=""):
        identifier = run.get("id", "")
        self.view.set_path(identifier, layers, focus, suspended=status in ("已暂停", "正在停止"))
        self.navigation.bind()
        self.title.setText("Run " + identifier[:8] if identifier else "工作流")
        self.status.setText(status or run.get("status", ""))
        self.status.setVisible(bool(identifier))
        self.duration.bind(run)
        nodes = [n for layer in self.view.graph.layers for n in layer]
        complete = sum(n["status"] in ("已完成", "已复用", "无新增") for n in nodes)
        self.count.setText(f"已完成 {complete} / {len(nodes)} 个节点" if nodes else "")
        self.legend.setVisible(bool(nodes))
        self.view.setVisible(bool(nodes))
        self.empty.setVisible(not nodes)
        self.empty.setText("正在生成研究计划…" if run.get("status") == "运行中" else
                           "本轮没有记录工作流。" if run else "发起研究后将在这里显示工作流。")


def tool_preview(run, task, name):
    """Use the branch's own recorded tool output, without copying payloads into exported traces."""
    evidence = run.get("evidence", [])
    sources = task.get("checkpoint", {}).get("evidence")
    if sources is None:
        sources = (evidence[n-1] for n in task.get("refs", []) if 0 < n <= len(evidence))
    for source in sources:
        calculated = source.get("calculated", "")
        if source.get("tool") and source.get("title") == name:
            value = source.get("text", "")
        elif calculated.startswith(name + " · "):
            value = calculated[len(name)+3:]
        else:
            continue
        return value[:240].strip() + ("…" if len(value) > 240 else "")
    return ""


def activity_rows(run):
    """Project public events. Model prompts, planning JSON and rejected drafts stay out."""
    tasks = (run.get("workflow") or {}).get("tasks", [])
    owners = run.get("trace_nodes", {})
    events = run.get("trace", [])
    results = set()
    for i, (stamp, message) in enumerate(events):
        title, _, body = message.partition(" · ")
        key = owners.get(str(i), "")
        row_key = ("trace", i)
        tag, symbol = "", "trace"
        if title in ("开始处理提问", "研究模式", "意图分流", "建立页索引", "复用页索引",
                     "选材", "生成回答", "核对引用", "本地排版", "研究流程", "研究中消息"):
            continue
        if title == run["status"] or title in ("资料研究", "反例检索", "实验核查", "交叉分析"):
            continue
        if key.startswith("task-") and key[5:].isdigit():
            number = int(key[5:])
            if 0 < number <= len(tasks):
                task = tasks[number-1]
                tag = chr(64 + number)
                if title == "子任务结果":
                    if task["status"] == "执行中":
                        continue
                    if key not in results:
                        # Keep a folded live stream folded when its final result arrives.
                        row_key = key
                    results.add(key)
                    body = task.get("answer") or task.get("error") or body
                    tag += " · " + task["status"]
                    symbol = "branch"
                elif title == "执行子任务":
                    symbol = "flow"
                elif title == "工具结果" or (title == "外部检索" and body.startswith("MCP · ")):
                    name = body.removeprefix("MCP · ") if title == "外部检索" else body.partition(" · ")[0]
                    preview = tool_preview(run, task, name)
                    if preview:
                        body = name + " · " + preview
        if title == "补查结果":
            body = supplement_result(run, key, body)
        elif title in ("调用工具", "本地工具", "加载 Skill", "加载领域 Skill"):
            name, _, body = body.partition(" · ")
            title, symbol = "调用能力库", "library"
            tag = " · ".join(filter(None, (tag, name)))
        elif title in ("外部检索", "网页检索", "网页阅读", "工具结果", "读取证据", "原文回读"):
            if title == "读取证据":
                body = body.rsplit(" · ", 1)[0] if body.endswith(" 秒") else body
            title, symbol = "调用结果" if title in ("读取证据", "工具结果") else title, "document"
        elif title == "任务规划":
            title, symbol = "研究计划", "clipboard"
        elif title == "独立审查":
            symbol = "shield"
        elif title == "综合总结":
            title, symbol = "综合草稿", "document"
        yield row_key, symbol, title, tag, body, elapsed(events[0][0], stamp)
    # Old sessions predate the result marker. Local collection also acquires its
    # written findings only after the coordinator has read the combined batch.
    for i, task in enumerate(tasks, 1):
        key = f"task-{i}"
        if key not in results and task["status"] != "执行中" and (task.get("answer") or task.get("error")):
            yield key, "branch", "子任务结果", chr(64+i) + " · " + task["status"], task.get("answer") or task["error"], ""


def stream_rows(tasks, streams):
    for key, text in streams.items():
        if key == "draft":
            yield key, "document", "正在撰写", "", f"已生成 {text} 字，独立审查后发布。", ""
        elif key.startswith("task-") and key[5:].isdigit() and 0 < int(key[5:]) <= len(tasks):
            number = int(key[5:])
            yield key, "branch", "子任务输出", chr(64+number) + " · 引用待核对", text + " ▍", ""


class ThinkingScroll(QScrollArea):
    """Grow until the timeline reaches the chat-relative cap, then scroll locally."""
    MAX_HEIGHT = 360

    def __init__(self, discussion):
        super().__init__()
        self.setObjectName("ThinkingScroll")
        self.setProperty("keepScrollbarsVisible", True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWidgetResizable(True)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(1)
        self.following = False
        self.live = False
        self.fit_timer = QTimer(self)
        self.fit_timer.setSingleShot(True)
        self.fit_timer.timeout.connect(self.fit)
        self.discussion = discussion
        self.outer = discussion.viewport()
        self.outer.installEventFilter(self)
        self.setWidget(QWidget())
        bar = self.verticalScrollBar()
        bar.rangeChanged.connect(self.follow_tail)
        bar.valueChanged.connect(self.track_scroll)

    def track_scroll(self, value):
        self.following = value >= self.verticalScrollBar().maximum()

    def follow_tail(self, minimum, maximum):
        if self.live and self.following:
            self.verticalScrollBar().setValue(maximum)

    def wheelEvent(self, event):
        bar = self.verticalScrollBar()
        dy = event.pixelDelta().y()
        if event.pixelDelta().isNull():
            dy = round(event.angleDelta().y() * QApplication.wheelScrollLines() * bar.singleStep() / 120)
        if (dy > 0 and bar.value() > 0) or (dy < 0 and bar.value() < bar.maximum()):
            bar.setValue(bar.value() - dy)
            event.accept()
        else:
            self.discussion.wheelEvent(event)

    def eventFilter(self, obj, event):
        if ((obj is self.outer and event.type() == QEvent.Type.Resize) or
                (obj is self.widget() and event.type() in (QEvent.Type.LayoutRequest, QEvent.Type.Resize))):
            self.fit_timer.start(0)
        return super().eventFilter(obj, event)

    def showEvent(self, event):
        super().showEvent(event)
        self.fit_timer.start(0)

    def fit(self):
        if not self.isVisible():
            return
        height = self.widget().layout().totalHeightForWidth(self.viewport().width())
        cap = min(self.MAX_HEIGHT, round(self.outer.height() * .6))
        self.setFixedHeight(max(1, min(height, cap)))
        if height <= cap:
            self.following = True


class ActivityRow(QWidget):
    def __init__(self, thinking):
        super().__init__()
        self.thinking = thinking
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 4)
        layout.setSpacing(2)
        self.toggle = clickable("ResearchThinking", "", self.toggle_body)
        self.toggle.setCheckable(True)
        header = QHBoxLayout(self.toggle)
        header.setContentsMargins(0, 3, 4, 3)
        header.setSpacing(8)
        self.icon = TraceIcon("trace", 16)
        self.icon.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.icon.active = True
        self.title = label("", "ResearchTaskName")
        self.tag = label("", "ThinkingTag", wrap=True)
        self.time = label("", "ResearchOverviewMuted")
        self.arrow = label("", "ThinkingChevron")
        self.arrow.setFixedWidth(14)
        self.arrow.setAlignment(Qt.AlignmentFlag.AlignCenter)
        for widget in (self.icon, self.title, self.tag, self.time, self.arrow):
            header.addWidget(widget, 1 if widget is self.tag else 0)
        layout.addWidget(self.toggle)
        self.body = label("", "ResearchOverviewMuted", wrap=True)
        self.body.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self.body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.body.setContentsMargins(24, 0, 4, 0)
        layout.addWidget(self.body)
        self.snapshot = None

    def toggle_body(self, opened):
        self.thinking.scroll.stop_following()
        self.thinking.body.following = False
        if opened:
            self.thinking.collapsed.discard(self.key)
        else:
            self.thinking.collapsed.add(self.key)
        self.disclose(opened)

    def disclose(self, opened):
        self.toggle.setChecked(opened)
        self.toggle.setToolTip(("收起" if opened else "展开") + self.title.text() if self.toggle.isEnabled() else "")
        self.arrow.setText("▾" if opened else "▸")
        self.body.setVisible(opened)

    def bind(self, data):
        if self.snapshot == data:
            return
        self.key, symbol, title, tag, body, time = data
        if not self.snapshot or symbol != self.snapshot[1]:
            self.icon.symbol = symbol
            self.icon.refresh()
        self.title.setText(title)
        self.tag.setText(tag)
        self.time.setText(time)
        self.toggle.setAccessibleName(" ".join(filter(None, (title, tag, time))))
        self.toggle.setEnabled(bool(body))
        self.arrow.setVisible(bool(body))
        self.body.setText(body)
        self.disclose(bool(body) and self.key not in self.thinking.collapsed)
        self.snapshot = data

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setPen(QColor(theme_color("#364458")))
        painter.drawLine(8, self.toggle.y()+self.icon.geometry().bottom()+4, 8, self.height())


class ResearchThinking(QWidget):
    def __init__(self, scroll):
        super().__init__()
        self.scroll = scroll
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.toggle = clickable("ResearchThinking", "Agent Thinking", self.toggle_activity)
        self.toggle.setCheckable(True)
        header = QHBoxLayout(self.toggle)
        header.setContentsMargins(0, 4, 2, 4)
        symbol = TraceIcon("flow", 18)
        symbol.active = True
        symbol.refresh()
        self.glow = QGraphicsDropShadowEffect(symbol)
        self.glow.setOffset(0, 0)
        self.glow.setBlurRadius(10)
        self.glow.setEnabled(False)
        symbol.setGraphicsEffect(self.glow)
        header.addWidget(symbol)
        title = label("Agent Thinking", "ThinkingTitle")
        header.addWidget(title)
        self.title_opacity = QGraphicsOpacityEffect(title)
        self.title_opacity.setOpacity(1.0)
        title.setGraphicsEffect(self.title_opacity)
        self.breath = QPropertyAnimation(self.title_opacity, b"opacity", self)
        self.title_opacity.opacityChanged.connect(self.sync_glow)
        self.breath.setDuration(1700)
        self.breath.setStartValue(1.0)
        self.breath.setEndValue(0.36)
        self.breath.setEasingCurve(QEasingCurve.Type.SineCurve)
        self.breath.setLoopCount(-1)
        self.status = label("", "ResearchOverviewMuted")
        header.addWidget(self.status)
        duration = label("", "ResearchOverviewMuted")
        self.duration = RunTime(self, duration)
        header.addWidget(duration)
        header.addStretch()
        self.arrow = label("", "ResearchOverviewMuted")
        header.addWidget(self.arrow)
        layout.addWidget(self.toggle)
        self.body = ThinkingScroll(scroll)
        self.collapsed = set()
        self.items = QVBoxLayout(self.body.widget())
        self.items.setContentsMargins(1, 0, 6, 4)
        self.items.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.items.setSpacing(0)
        self.rows = []
        layout.addWidget(self.body)
        self.live = None
        self.snapshot = None
        # A streamed label's size hint can be much taller than its wrapped
        # height at the actual chat width. Let the layout shrink to heightForWidth.
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def toggle_activity(self, opened):
        self.scroll.stop_following()
        self.refresh()

    def showEvent(self, event):
        super().showEvent(event)
        self.sync_breath()

    def hideEvent(self, event):
        self.breath.stop()
        self.glow.setEnabled(False)
        self.title_opacity.setOpacity(1.0)
        super().hideEvent(event)

    def sync_glow(self, opacity):
        ink = QColor(theme_color("#66ddda"))
        ink.setAlphaF(opacity ** 3)
        self.glow.setColor(ink)

    def sync_breath(self):
        running = bool(self.live and self.status.text() == "运行中" and self.isVisible())
        self.glow.setEnabled(running)
        if running:
            # Stream updates must not restart the current cycle.
            if self.breath.state() != QPropertyAnimation.State.Running:
                self.sync_glow(1.0)
                self.breath.start()
        else:
            self.breath.stop()
            self.title_opacity.setOpacity(1.0)

    def bind(self, run, streams, status):
        self.run, self.streams = run, streams
        live = run["status"] == "运行中"
        if self.live != live:
            self.toggle.setChecked(live)
            self.body.live = live
            self.body.following = live
            if not live:
                self.body.verticalScrollBar().setValue(0)
            self.live = live
        self.status.setText(status)
        self.sync_breath()
        self.duration.bind(run)
        self.refresh()

    def refresh(self):
        opened = self.toggle.isChecked()
        self.arrow.setText("收起 ▴" if opened else "展开 ▾")
        self.body.setVisible(opened)
        if not opened:
            # Drop temporary, not-yet-verified text when folding a finished turn.
            if not self.live:
                self.snapshot = None
                while self.rows:
                    row = self.rows.pop()
                    row.hide()
                    row.deleteLater()
            return
        # Between trace events only the tail changes. Do not rebuild the history
        # or relayout earlier paragraphs on each model delta.
        tasks = (self.run.get("workflow") or {}).get("tasks", [])
        snapshot = (self.run["status"], len(self.run.get("trace", [])),
                    tuple((t["status"], t.get("answer"), t.get("error"),
                           len(t.get("checkpoint", {}).get("evidence", ()))) for t in tasks))
        if snapshot != self.snapshot:
            self.snapshot = snapshot
            data = list(activity_rows(self.run))
            self.committed = len(data)
            start = 0
        else:
            data = []
            start = self.committed
        data.extend(stream_rows(tasks, self.streams))
        if not data and not start:
            data.append(("empty", "clipboard", "正在准备研究…" if self.live else "暂无执行记录", "", "", ""))
        while len(self.rows) > start + len(data):
            row = self.rows.pop()
            row.hide()
            row.deleteLater()
        for i, item in enumerate(data, start):
            if i == len(self.rows):
                row = ActivityRow(self)
                self.items.addWidget(row)
                self.rows.append(row)
            self.rows[i].bind(item)
        self.body.fit_timer.start(0)
