# 测试

日常运行 `python scripts/run_tests.py`，默认只执行不创建 `QApplication` 的快速用例；修改桌面交互时运行 `python scripts/run_tests.py --suite qt`，视觉布局单独运行 `python scripts/run_tests.py --suite visual`，发布前运行 `python scripts/run_tests.py --suite all`。也可在命令后附上具体用例 ID。测试发现只解析源码，不导入 Qt。每个用例在独立进程中运行，默认限时 20 秒；超时后会结束该进程及其子进程，记录耗时并继续其他用例，最后列出最慢的五例。默认同时运行 2 例，可用 `--jobs 1` 串行排查，或用 `--timeout 30` 调整限时。测试使用临时资料库与生成的 PDF，不消耗真实模型费用。Qt 测试默认 offscreen，不能替代 macOS/Windows 人工交互验收。

页面界面用例按以下目录组织，默认使用 offscreen 模式，不调用真实模型服务：

- `ui/base.py`：共享窗口、临时资料库、PDF 夹具及后台任务清理，不包含测试用例。
- `ui/reading/test_page.py`：阅读页面整体布局、分栏与滚动条。
- `ui/reading/test_library.py`：论文列表、分组、导入、收藏与移除。
- `ui/reading/test_pdf_column.py`：PDF 预览、文字选区、缩放、全屏及原文跳转。
- `ui/reading/test_workbench_column.py`：分析报告、笔记卡片、批注与报告页签。
- `test_full_reading.py` 与 `ui/reading/test_full_reading.py`：全文单次调用、上下文拒绝、断点复用、全文报告后的分段细化、模式隔离与报告卡片排版。
- `ui/reading/test_followup_column.py`：输入入口、意图识别、追问、会话及流式回答。
- `test_research_review.py` 与 `ui/research/test_branch_trace.py` 覆盖依赖调度、完整原文回读、局部重做、续跑、核验卡片与报告导出。
- `ui/research/`：研究讨论、引用矩阵及资料管理界面。
- `ui/skills/`：技能页面、交互与布局。
- `ui/settings/test_page.py`：模型配置、设置导航、主题、字体与字号。

原 `test_ui.py` 已拆分到上述阅读和设置用例文件。项目脚本支持递归发现，例如：

```bash
python scripts/run_tests.py ui.reading.test_workbench_column
python scripts/run_tests.py ui.settings.test_page
python -m unittest tests.ui.reading.test_workbench_column -v
```

研究与技能的服务层用例仍位于 `tests/` 根目录。跨论文任务隔离测试 `test_paper_task_runtime.py` 复用 `ui/base.py` 的夹具。
