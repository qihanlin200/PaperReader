# LumiLeaf

<p align="right"><strong>English</strong> · <a href="README.zh-CN.md">简体中文</a></p>

![LumiLeaf: Read. Understand. Verify.](docs/readme-hero-en-v1.png)

LumiLeaf is an AI assisted research paper workspace for macOS and Windows. Read a PDF beside its AI analysis, ask follow-up questions, and keep your study notes in one window.

## Screenshots

| Reading workspace · starfield theme | Research workspace · warm theme |
| --- | --- |
| [![PDF, deep reading report, and follow-up chat](docs/readme-reading-ui.png)](docs/readme-reading-ui.png) | [![Research discussion and execution trace](docs/readme-research-ui.png)](docs/readme-research-ui.png) |

Click either image to view it at full size.

## Get started

New installations use a dedicated LumiLeaf data directory and keyring service. If the new directory does not exist, LumiLeaf reuses the previous installation’s data and credentials in place. Close the older app before upgrading to avoid concurrent writes. If you use Codex, update the skill and MCP configuration to point to the new executable.

1. Download the macOS Apple Silicon or Windows x64 ZIP from the [latest release](https://github.com/qihanlin200/LumiLeaf/releases/latest). On macOS, unzip and open `LumiLeaf.app`. On Windows, unzip and run `LumiLeaf/LumiLeaf.exe`.
2. Import a PDF, or paste an arXiv abstract page or direct PDF link.
3. In **Settings → Model Settings**, enter an OpenAI Chat Completions compatible API URL, model name, and key.
4. Select **Quick/Deep → Read** to generate a report. Ask about selected PDF text or type a question in the right pane.
5. Keep your own understanding in **Notes**. Open the **Research workspace** when you want to investigate a topic across sources.

Check AI conclusions against the source paper.

## Reading mode architecture

[![LumiLeaf quick, full-text and segmented reading with PDF questions](docs/reading-mode-system-map-en.png)](docs/reading-mode-system-map-en.svg)

**Quick reading** uses the full text when it fits, otherwise it selects key pages and reports what it covered. **Full-text reading** sends all extractable text in a single request to produce a detailed report. If the paper exceeds the context limit, switch models or use segmented reading.

**Segmented reading** produces a report and a short evidence summary with page references for each segment. Summaries from adjacent segments form a paper-wide index. The model uses this index to check findings, conditions and limitations, consulting detailed segment reports when space permits.

For follow-up questions, LumiLeaf retrieves passages from the PDF and combines them with your selection and recent conversation. You can also quote a report excerpt, ask a question, and follow the answer’s page references back to the paper.

## Research Agent architecture

[![LumiLeaf research agent architecture from routing and skill selection to evidence review and delivery](docs/research_agent/research-agent-architecture-en.png)](docs/research_agent/research-agent-architecture-en.svg)

The main agent can answer directly, look up a fact, or choose among the enabled methods in a library of 16 skills for multi-step research. Independent tasks can run in parallel. Downstream tasks inherit findings and citations. The app checks permissions and remaining budgets before each call.

The library includes 14 built-in tools, six outbound [MCP services](docs/research_agent/MCP.md) and the local LumiLeaf MCP Server. With deep search enabled, the Bright Data SERP API finds web pages. The optional Bright Data MCP service reads up to three results per search. A public URL in the question can skip search. If retrieval fails, snippets remain labeled as snippets.

When a claim needs more evidence, the agent can read more passages and reassess the result. If the new material affects an analysis, it revisits that task and its dependents. An independent review can send the draft back for edits, approve all or part of it, or withhold publication and explain why. The agent can revise the draft once. After local checks of citations, scope, evidence snapshots and permissions, the report states that the revision has not undergone a second review.

You can also [import read-only OpenAPI tools](docs/research_agent/OpenAPI.md). Each public HTTPS GET operation has its own permissions and starts disabled.

See the [evidence example](docs/research_agent/research-evidence-loop.svg), [proposed workflow](docs/research_agent/research-mode-architecture-en.svg), [runtime design](docs/research_agent/research-harness-architecture.svg) and [implementation status](docs/research_agent/架构设计说明书.md).

The proposed [execution graph and branch trace](docs/research_agent/执行路径与追踪设计.md) use a simulated task to show how parallel work converges, how review reopens one question, and how a resumed run links to its history.

## Highlights

### Library and PDF reading

Import multiple local PDFs, an arXiv abstract page, or a direct PDF link. Duplicate files are recognized automatically. New papers go into “Ungrouped”; you can then search, favorite, create groups, and drag papers between them.

Read with continuous scrolling, zoom, and a fit-to-pane control. Pop the PDF out from its header into a movable, resizable window, or use the fullscreen button to open that window maximized. The main workspace then shows the workbench and chat side by side. Dock or close the PDF window to restore the three-pane layout. Drag across text or double-click a word to copy, ask, translate, highlight, or annotate it. Your reading position and annotations are saved with the paper.

### Quick and deep AI reading

Use quick reading to decide whether a paper merits a closer look. Choose **full-text reading** for a single report covering methods, evidence, results and limitations. For longer papers or a closer examination of individual sections, **segmented reading** keeps both segment reports and a synthesis.

Page references in reports can take you back to the PDF. Relevant figures and research flowcharts appear inline, and flowcharts can be opened in a full-screen preview. Results stream in as they are generated; you can keep partial work and resume an interrupted reading task.

### Follow-up questions and translation

Ask about a PDF selection or type a question in the right pane and continue the conversation. Answers draw on retrieved paper passages; valid page references jump to the source and briefly highlight the supporting evidence. Selected text can also be translated in a separate window without changing the PDF.

Each paper can have multiple independent conversations. Revisit earlier questions through History or add a useful exchange to your notes.

### Connect Codex skills

Open **System Settings → Connectors**, choose a local skills directory (default `~/.codex/skills`), then select **Connect → Manage skills**. LumiLeaf reads `<name>/SKILL.md` in that directory and its `.system` subdirectory. Search for Codex in the capability library and enable only skills you trust.

- **Reading** lets you select a skill per paper for quick, full and segmented reading and follow-up questions.
- **Research** matches enabled skills to the question. Type `$skill-name` to request a specific skill. Project and session restrictions still apply.

Skill descriptions, instructions and relevant reference text may be sent to the configured model. The connector does not run scripts or connect to Codex accounts or plugin services. Disconnecting clears the skill permissions in LumiLeaf and leaves the original files intact.

### Use LumiLeaf in Codex

In **System Settings → Connectors → Use LumiLeaf in Codex**, select **Install to Codex**. In a new Codex chat, try `$lumileaf Find the attention papers in my library and cite relevant passages by page.` You can also inspect saved research reports or request a new LumiLeaf analysis.

For a source checkout, activate its virtual environment and run `python -m lumileaf.cli install-skill`. The installed skill uses the current checkout and interpreter. Update the skill in Connectors if you move them. Reading saved material does not invoke the LumiLeaf model. New analyses and research require `--use-model` and may incur provider charges. Research uses only the specified local papers. Results return to Codex without changing desktop records. Removing the skill is independent of disconnecting the local skills folder.

### LumiLeaf MCP Server and permissions

Open **System Settings → Connectors → Authorization management** (授权管理). Select **Connect Codex** (接入 Codex) to register the local stdio server via the Codex CLI. For other clients, choose **Add application** (添加应用) and paste the copied configuration into that client. Pair each app separately. The configuration references a local credential file. Protect it from other processes under your OS account.

The existing `$lumileaf` skill prefers MCP in new chats. Each application starts with **Ask each time** for the catalog, PDF text, reading reports, research records, AI reading and agent research. Both model operations also require text permission and may incur charges. Unpaired CLI calls require one-time approval. Disabling external access blocks data calls through both interfaces. Removing the skill leaves MCP permissions intact. The last 500 calls are listed under 调用记录. Revoke a pairing under 撤销授权.

### Research workspace

Bring local papers and other sources together around a topic. Follow the discussion and task progress, explore the evidence matrix, or review the research report and execution trace. Expand Evidence and Credibility under a task in the evidence matrix to check its acceptance criteria and citations. Expand Open Questions at the end of the illustrated report to ask a follow-up.

Type `/mindmap` in the discussion to map the latest answer, or `/mindmap your text` to map supplied material. The interactive map appears only in that reply.

The capability library shows English names and Chinese descriptions for built-in skills, tools and MCP services. Search by English name, Chinese description or previous Chinese name.

After review, **Answer Layout** uses one available model call to design the entire report. The agent can combine navigation, columns, cards, tabs, steps and callouts, choose a Visual Explainer page style, add diagrams, interactive replays or charts backed by the text and citations, and render approved Mermaid diagrams. It can choose [Quarto](https://quarto.org/docs/download/) to typeset the full report. Install Quarto separately or set `LUMILEAF_QUARTO` to its executable. Execution of document code is disabled. Built-in rendering preserves the approved text if design or compilation fails. Reopening and exporting reuse the saved design. The preview and offline HTML share one document. A4 PDF expands tabs and references. Markdown stays editable.

### Study records and workspace

Notes, annotations, analysis reports, conversations, and reading progress stay on your device and can be exported per paper. You can switch model configurations; API keys are stored in the OS keychain, while model requests go through the provider you configure.

The paper list, PDF, AI analysis, and chat can stay visible together. Four-, three-, and two-pane presets set the initial layout; you can still drag pane widths afterward. Choose a theme and decide whether the PDF background follows it.

## Run from source

Python 3.10 or newer is required:

| macOS | Windows |
| --- | --- |
| Run `./install.command`, then `./run.command` | Run `install.bat`, then `run.bat` |

More details: [dependency setup](docs/Python安装依赖.md) · [macOS build](docs/macOS打包说明.md) · [Windows build](docs/Windows打包说明.md)
