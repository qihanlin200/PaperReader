# PaperReader

<p align="right"><strong>English</strong> · <a href="README.zh-CN.md">简体中文</a></p>

![PaperReader: Read. Understand. Verify.](docs/readme-hero-en-v1.png)

PaperReader is an AI assisted research paper workspace for macOS and Windows. Read a PDF beside its AI analysis, ask follow-up questions, and keep your study notes in one window.

## Screenshots

| Reading workspace · starfield theme | Research workspace · warm theme |
| --- | --- |
| [![PDF, deep reading report, and follow-up chat](docs/readme-reading-ui.png)](docs/readme-reading-ui.png) | [![Research discussion and execution trace](docs/readme-research-ui.png)](docs/readme-research-ui.png) |

Click either image to view it at full size.

## Reading mode architecture

[![Reading mode architecture showing quick reading, the deep reading evidence index, and PDF questions](docs/reading-mode-system-map-en.png)](docs/reading-mode-system-map-en.svg)

Quick reading uses the full text or excerpts from key pages to produce an overview and suggest what to read next. In deep reading, each unit produces both a segment report and a short evidence summary with page references. Summaries from adjacent units form a paper-wide index that the model uses to synthesize findings and check their conditions and limits. When space permits, it also consults the detailed segment reports.

For follow-up questions, PaperReader retrieves passages from the PDF and combines them with your selection and recent conversation. You can also quote a report excerpt, ask a question, and follow the answer’s page references back to the paper.

## Research Agent architecture

[![PaperReader v1.2.0 research agent architecture from routing and skill selection to evidence review and delivery](docs/research_agent/research-agent-architecture-en.png)](docs/research_agent/research-agent-architecture-en.svg)

The main agent can answer directly, look up a fact, or select enabled skills for a multi-step investigation. Independent tasks can run in parallel. Downstream tasks inherit findings and citations. The app checks permissions and remaining budgets before each call.

The library includes 14 built-in tools and six [MCP services](docs/research_agent/MCP.md). With deep search enabled, the Bright Data SERP API finds web pages. The optional Bright Data MCP service reads up to three results per search. A public URL in the question can skip search. If retrieval fails, snippets remain labeled as snippets.

When a claim needs more evidence, the agent can read more passages and reassess the result. If the new material affects an analysis, it revisits that task and its dependents. An independent review can send the draft back for edits, approve all or part of it, or withhold publication and explain why.

You can also [import read-only OpenAPI tools](docs/research_agent/OpenAPI.md). Each public HTTPS GET operation has its own permissions and starts disabled.

See the [evidence example](docs/research_agent/research-evidence-loop.svg), [proposed workflow](docs/research_agent/research-mode-architecture-en.svg), [runtime design](docs/research_agent/research-harness-architecture.svg) and [implementation status](docs/research_agent/架构设计说明书.md).

The proposed [execution graph and branch trace](docs/research_agent/执行路径与追踪设计.md) use a simulated task to show how parallel work converges, how review reopens one question, and how a resumed run links to its history.

## Highlights

### Library and PDF reading

Import multiple local PDFs, an arXiv abstract page, or a direct PDF link. Duplicate files are recognized automatically. New papers go into “Ungrouped”; you can then search, favorite, create groups, and drag papers between them.

Read with continuous scrolling, zoom, and a fit-to-pane control. Pop the PDF out from its header into a movable, resizable window, or use the fullscreen button to open that window maximized. The main workspace then shows the workbench and chat side by side. Dock or close the PDF window to restore the three-pane layout. Drag across text or double-click a word to copy, ask, translate, highlight, or annotate it. Your reading position and annotations are saved with the paper.

### Quick and deep AI reading

Quick reading extracts the research question, key results, and reading advice from important pages to help you decide what to read closely. Deep reading first produces a **segment report** organized by chapter or page range, then a **full report** that connects the method, evidence, results, and limitations.

Page references in reports can take you back to the PDF. Relevant figures and research flowcharts appear inline, and flowcharts can be opened in a full-screen preview. Results stream in as they are generated; you can keep partial work and resume an interrupted reading task.

### Follow-up questions and translation

Ask about a PDF selection or type a question in the right pane and continue the conversation. Answers draw on retrieved paper passages; valid page references jump to the source and briefly highlight the supporting evidence. Selected text can also be translated in a separate window without changing the PDF.

Each paper can have multiple independent conversations. Revisit earlier questions through History or add a useful exchange to your notes.

### Research workspace

Bring local papers and other sources together around a topic. Follow the discussion and task progress, explore the evidence matrix, or review the research report and execution trace. Expand Evidence and Credibility under a task in the evidence matrix to check its acceptance criteria and citations. Expand Open Questions at the end of the illustrated report to ask a follow-up.

Type `/mindmap` in the discussion to map the latest answer, or `/mindmap your text` to map supplied material. The interactive map appears only in that reply.

Reports use Mermaid for workflows and sequences, and Visual Explainer bar charts for comparable metrics and citation counts. Search for each tool by name in the capability library to test or disable it. Export to Markdown or offline HTML. For longer reports, [Quarto](https://quarto.org/docs/download/) can generate the table of contents and section numbers. It is a separate installation. If it is unavailable, the app builds the contents itself.

### Study records and workspace

Notes, annotations, analysis reports, conversations, and reading progress stay on your device and can be exported per paper. You can switch model configurations; API keys are stored in the OS keychain, while model requests go through the provider you configure.

The paper list, PDF, AI analysis, and chat can stay visible together. Four-, three-, and two-pane presets set the initial layout; you can still drag pane widths afterward. Choose a theme and decide whether the PDF background follows it.

## Get started

1. Download the macOS Apple Silicon or Windows x64 ZIP from the [latest release](https://github.com/qihanlin200/PaperReader/releases/latest). On macOS, unzip and open `PaperReader.app`. On Windows, unzip and run `PaperReader/PaperReader.exe`.
2. Import a PDF, or paste an arXiv abstract page or direct PDF link.
3. In **Settings → Model Settings**, enter an OpenAI Chat Completions compatible API URL, model name, and key.
4. Select **Quick/Deep → Read** to generate a report. Ask about selected PDF text or type a question in the right pane.
5. Keep your own understanding in **Notes**. Open the **Research workspace** when you want to investigate a topic across sources.

Check AI conclusions against the source paper.

## Run from source

Python 3.10 or newer is required:

| macOS | Windows |
| --- | --- |
| Run `./install.command`, then `./run.command` | Run `install.bat`, then `run.bat` |

More details: [dependency setup](docs/Python安装依赖.md) · [macOS build](docs/macOS打包说明.md) · [Windows build](docs/Windows打包说明.md)
