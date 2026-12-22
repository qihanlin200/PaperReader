# 在研究空间使用 MCP

在「能力库 → MCP 服务」查看可用工具。点击「测试调用」会将公开样例发送给所选服务，在服务详情中显示本次测试结果。服务商可能限制频率或扣除账号额度。测试不会发送当前课题的论文、聊天记录或模型密钥。

在研究空间打开「深度搜索」，研究 Agent 才能按问题选用已授权的 MCP。普通对话、知识库目录和限定本地资料的任务不调用 MCP。点击回答里的证据编号可以打开对应来源。GitHub、OpenAlex 等专用 MCP 检索失败时，不会自动改用付费网页搜索。

| 服务 | 如何使用 | 示例 |
| --- | --- | --- |
| Bright Data | 默认关闭。复用「设置 → 搜索 API」中的 Bright Data API Key，勾选「读取网页正文」并点「验证并启用」 | 深度阅读 https://www.w3.org/standards/ 并总结主要内容 |
| Context7 | 默认启用。按库名查文档时需要同时允许「定位软件库」和「查询文档」 | 用 Context7 查询 FastAPI 如何声明 GET 路由 |
| Hugging Face | 默认启用，使用公开模型或数据集 ID | 查询 Hugging Face 模型 google-bert/bert-base-uncased 的参数量 |
| arXiv | 默认启用，需要本机的 arxiv-mcp-server | 查询 arXiv 1706.03762 的摘要 |
| GitHub | 在本机使用 GitHub CLI 登录，勾选需要的只读工具后点「验证并启用」。在提问中写仓库链接或 `owner/repo` 即可限定范围，未指定时用「搜索公开仓库」按关键词检索 | 在 GitHub 找论文 Attention Is All You Need 的开源实现，或读取 github/github-mcp-server 的 README.md |
| OpenAlex | 点「登录并启用」，在浏览器登录后点 Allow（允许）。如果首次注册后停在首页，回到能力库点「继续授权」。登录凭据保存在系统钥匙串，可通过「断开」清除本机凭据 | 用 OpenAlex 查找关于视觉 Transformer 的论文 |

更改工具后请点击「保存权限」。课题与本会话下一次提问的权限只能在全局授权范围内缩小。可以开启「每轮确认」。旧版模拟设置需要重新验证。自定义服务地址仅保存配置，研究 Agent 只调用内置的只读工具。

## 用 Bright Data 搜索和阅读网页

- **网页检索**使用原有 SERP API，需要配置 API Key 和 SERP Zone。它按所选搜索引擎返回链接和摘要。关闭 Bright Data MCP 时，保留原有的公开网页读取方式。
- **网页正文**使用官方 MCP 的 `web_fetch`，只提交公开网址和 Markdown 格式参数。直接在提问中提供公开网页链接时，可跳过 SERP 检索，无需配置 SERP Zone。请勿提交私密链接、签名下载地址或登录凭据。
- **长文阅读**每次网页查询最多抓取 3 个不同地址，每页最多读取 3 段服务端快照。在本轮内复用已读取的页面，按问题提取相关段落并保留来源。请求和续读都受到研究任务的外部查询上限约束。抓取失败时保留已有搜索摘要，不把摘要标作原文。
- **额度**验证和测试会实际读取 W3C 标准页。SERP 搜索和 MCP 抓取都可能消耗账号额度。具体以账号套餐和[官方说明](https://docs.brightdata.com/products/mcp-server/faqs)为准。

## 安装 arXiv 服务

服务使用独立的 Python 3.11 或更高版本。源码运行时优先读取主虚拟环境内的 arxiv-mcp 目录，也可以从 PATH 查找 arxiv-mcp-server。以下命令在项目根目录执行。

macOS

```sh
python3.12 -m venv .venv/arxiv-mcp
.venv/arxiv-mcp/bin/python -m pip install arxiv-mcp-server==0.8.2
```

Windows

```powershell
py -3.12 -m venv .venv/arxiv-mcp
.venv\arxiv-mcp\Scripts\python.exe -m pip install arxiv-mcp-server==0.8.2
```

每次调用由 PaperReader 启动本地进程，通过标准输入输出完成查询，随后关闭进程并清理临时目录。更换电脑或重建虚拟环境后，可点击「测试调用」检查安装状态。
