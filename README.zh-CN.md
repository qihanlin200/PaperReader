# PaperReader

<p align="right"><a href="README.md">English</a> · <strong>简体中文</strong></p>

![PaperReader：读论文，抓重点，追证据](docs/readme-hero-v1.png)

PaperReader 是面向 macOS 和 Windows 的 AI 论文阅读工作台。在同一个窗口中对照 PDF 原文、阅读 AI 分析、继续追问，并整理自己的学习记录。

## 真实界面

| 阅读工作台 · 星空主题 | 研究空间 · 暖色主题 |
| --- | --- |
| [![PDF、精读报告与追问界面](docs/readme-reading-ui.png)](docs/readme-reading-ui.png) | [![研究讨论与执行追踪界面](docs/readme-research-ui.png)](docs/readme-research-ui.png) |

点击图片可查看完整尺寸。

## 阅读模式架构

[![阅读模式架构：快读、精读证据索引与原文追问](docs/reading-mode-system-map.png)](docs/reading-mode-system-map.svg)

快读用全文或重点页生成概要和阅读建议。精读时，每个阅读单元同时产出分段报告和带页码的证据摘要。相邻单元的摘要组成全文证据索引，供模型综合结论、核对条件与局限。输入空间允许时，模型还会参考详细分段报告。

追问按当前问题检索 PDF 原文，并结合选区和近期会话组织回答。你也可以引用报告摘录继续提问，再通过回答中的页码回到原文核查。

## 研究 Agent 架构

[![PaperReader v1.2.0 研究 Agent 架构，从任务分流、能力匹配和取证到独立审查与交付](docs/research_agent/research-agent-architecture.png)](docs/research_agent/research-agent-architecture.svg)

主 Agent 识别问题后，可以直接回答、定点查证，或为多步研究选择已启用的技能。独立任务可以并行取证，下游任务沿用上游发现和引用。应用在调用前检查授权范围与剩余预算。

能力库提供 14 项内置工具和 6 个 [MCP 服务](docs/research_agent/MCP.md)。开启深度搜索时，Bright Data SERP API 查找网页。另行启用 Bright Data MCP 后，每次检索最多抓取 3 个结果的正文。直接提供公开网页链接可跳过搜索。未获取正文时，搜索摘要仍标为摘要。

证据有缺口时，Agent 会定向补查。只负责取证的任务补入材料后直接复评。新证据影响分析时，重做相关任务和依赖它的下游分析。独立审查可退回草稿修订、通过全文、仅交付已核实部分，或暂不发布并说明原因。

能力库还支持[导入只读 OpenAPI 工具](docs/research_agent/OpenAPI.md)。每个公网 HTTPS GET 操作独立授权，导入后默认停用。

参阅[取证示例](docs/research_agent/research-evidence-loop.svg)、[长期工作流设计](docs/research_agent/research-mode-architecture.svg)、[执行控制与状态图](docs/research_agent/research-harness-architecture.svg)和[架构与实施进度](docs/research_agent/架构设计说明书.md)。

[执行路径与分支追踪设计](docs/research_agent/执行路径与追踪设计.md)用模拟任务展示多路取证如何汇合、审查何时退回补查，以及续跑如何保留原运行记录。

## 主要功能

### 论文库与 PDF 原文

批量导入本地 PDF，或粘贴 arXiv 摘要页、PDF 直链；相同文件自动去重。新论文先进入“未分组”，之后可搜索、收藏、创建分组，并拖动论文调整归属。

原文支持连续滚动、缩放和按栏宽校准。标题栏可将 PDF 弹出为独立窗口，自由移动和调整大小；全屏按钮直接打开最大化的独立窗口。弹出后主页面显示工作台与追问双栏，收起或关闭独立窗口后恢复三栏。拖选或双击选中文字后，可以复制、追问、翻译、高亮或添加批注；阅读位置与标注会随论文保存。

### AI 快读与精读

快读从论文的关键页面提取研究问题、主要结果与阅读建议，帮助判断是否需要细读。精读先形成按章节或页段组织的**分段报告**，再给出串联方法、证据、结果和局限的**精读报告**。

报告中的页码可跳回 PDF；相关原文图和研究流程图可直接查看，流程图支持双击放大。生成内容会逐步显示，任务中断后可保留已有结果并继续阅读。

### 随文追问与翻译

可以针对 PDF 选区发起问题，也可以在右侧直接提问并连续追问。回答会结合检索到的论文段落；点击有效页码可定位原文并临时高亮对应证据。选区翻译在独立窗口显示，不会改动 PDF。

每篇论文可建立多个独立会话，通过历史记录回看之前的问题和答案，也可把有用的问答加入笔记。

### 研究空间

围绕课题组织本地论文和其他来源，查看研究讨论、任务进度、引用矩阵、研究报告和执行记录。在引用矩阵中展开任务下的「证据与可信度」可核对验收条件和引用。在研究报告的图文正文末尾展开「待探索问题」可继续追问。

报告按内容选择图表。Mermaid 展示流程和时序，Visual Explainer 的条形图组件展示同单位的双列指标表和多篇论文的引用分布。引用图按论文统计正文实际引用的不同证据片段，点击正文引用可核对出处。

在「能力库 → 工具」搜索「报告」，可分别测试、启停这三个工具或设置每轮确认。也可以从「技能 → 回答排版」的关联工具直接进入详情。

导出的 HTML 可离线阅读。对于有 3 至 100 个章节且带引用或正文达到 1200 字符的报告，应用会尝试用 [Quarto](https://quarto.org/docs/download/) 生成目录和章节编号。Quarto 需单独安装，可将环境变量 `PAPERREADER_QUARTO` 指向可执行文件。未安装或运行失败时自动使用内置目录。

需要思维脑图时，在对话中输入 `生成思维脑图` 整理最近的回答，或输入 `根据上一份研究报告生成思维导图`。也可以输入 `/mindmap 待整理的文本`。脑图只在该轮对话中显示。

### 学习记录与工作台

笔记、批注、分析报告、问答会话和阅读进度保存在本机，并可按论文导出学习内容。模型配置可切换，API 密钥由系统密钥库保管；发给模型的请求仍会经过所配置的服务商。

论文列表、PDF、AI 分析和追问可同时显示；右下角的四折叠、三折叠、双折叠预设只调整初始分栏状态，切换后仍可拖动宽度。界面提供多种主题，PDF 背景也可选择是否跟随主题。

## 开始使用

1. 从 [最新版本](https://github.com/qihanlin200/PaperReader/releases/latest) 下载 macOS Apple Silicon 或 Windows x64 压缩包。macOS 解压后打开 `PaperReader.app`；Windows 解压后运行 `PaperReader/PaperReader.exe`。
2. 导入 PDF，或粘贴 arXiv 摘要页、PDF 直链。
3. 在**系统设置 → 模型设置**中填写兼容 OpenAI Chat Completions 的 API 地址、模型名和密钥。
4. 选择**快读/精读 → 阅读**生成报告；在 PDF 中选中文字追问，或在右侧输入问题。
5. 用**笔记**保留自己的理解；需要围绕多个来源继续研究时，打开**研究空间**。

AI 结论请结合原文核对。

## 从源码运行

需要 Python 3.10 或更新版本：

| macOS | Windows |
| --- | --- |
| `./install.command`，然后 `./run.command` | 运行 `install.bat`，然后运行 `run.bat` |

更多说明：[依赖安装](docs/Python安装依赖.md) · [macOS 打包](docs/macOS打包说明.md) · [Windows 打包](docs/Windows打包说明.md)
