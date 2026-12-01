# 主窗口功能模块

`Window` 在 `paperreader/ui/window.py` 中作为主界面入口，建立共享状态并装配各页面。页面逻辑分别由以下模块提供，保持原有信号和调用入口：

- `reading/reading.py`：阅读页面入口，装配论文列表及三个分栏，管理页面布局与共享任务。
- `reading/task_runtime.py`：按论文隔离任务锁、停止信号、请求状态与进度；同篇串行、跨篇并行。
- `reading/pdf_column.py`：PDF 阅读分栏，原文标题、翻页、缩放、校准及全屏控件。
- `reading/workbench_column.py`：学习工作台分栏，分析、笔记、批注界面及阅读分析与报告显示。
- `reading/followup_column.py`：追问分栏，会话输出、引用卡片、输入框及模型选择控件。
- `research/page.py`：研究页面的创建与切换。
- `skills/page.py`：技能页面的创建与切换。
- `settings/page.py`：设置入口及模型配置选择。

- `papers/`：论文导入、列表、分组、收藏、打开与移除。
- `pdf_reading/`：PDF 页码、缩放、全屏、校准及原文跳转。
- `followup/`：追问请求、证据检索和流式回答。
- `sessions_notes/`：会话历史、回答显示、笔记、批注和导出。
- `themes/`：主题切换、字体与主题资源。
- `jobs.py`：主窗口和设置界面共用的后台 Qt 任务包装。

追问指令放在 `paperreader/ui/prompts/followup.py`。各模块通过 `self` 使用主窗口建立的控件和状态。
