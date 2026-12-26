# 在研究空间使用 MCP

## LumiLeaf MCP Server

本机客户端使用 [MCP stdio](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports) 启动 LumiLeaf 子进程，无需常驻服务或监听端口。LumiLeaf 通过本地凭据识别配对，授权独立于 Codex 登录。该服务不会被研究 Agent 当作外部搜索源。

1. 在「系统设置 → 连接器 → 授权管理」选择「接入 Codex」，或用「添加应用」为其他客户端生成配置。一个应用使用一份配置。客户端通过 `LUMILEAF_TOKEN_FILE` 指定本机密钥文件。源码版的服务入口是 `python -m lumileaf.cli mcp`，需使用项目虚拟环境。测试连接仅验证握手和工具列表。
2. 在新对话中输入 `$lumileaf 列出我的论文`。权限默认每次询问。看到弹窗时可拒绝、仅允许本次、始终允许。始终允许适用于该应用今后对整个库的同类请求。关闭窗口或 50 秒内未操作会拒绝。也可以在「应用与权限」选择「禁止」并保存。
3. 如果任务超过客户端的等待时间，请检查调用记录，避免重复收费。使用 [Codex](https://developers.openai.com/codex/mcp/) 时，可以在 `~/.codex/config.toml` 的 `[mcp_servers.lumileaf]` 下设置 `tool_timeout_sec = 1800`。
4. 「撤销授权」会作废该凭据并移除密钥文件。重新配对前，可用 `codex mcp remove lumileaf` 移除失效的 Codex 启动配置。关闭「允许外部调用」会同时暂停全部 MCP 和 CLI 数据请求，保留配对及各项设置。已发给客户端或模型的内容无法收回。

| 权限 | MCP 工具 |
| --- | --- |
| 论文目录与统计 | `lumileaf_doctor`、`lumileaf_papers` |
| PDF 原文 | `lumileaf_read`、`lumileaf_find` |
| 已有阅读报告 | `lumileaf_report` |
| 研究记录 | `lumileaf_projects`、`lumileaf_runs`、`lumileaf_result` |
| AI 阅读和 PDF 原文 | `lumileaf_analyze` |
| 研究 Agent 和 PDF 原文 | `lumileaf_research` |

后两项还要求 `use_model=true`。所选材料会发送给当前模型，可能收费。新结果直接返回调用方，不写入桌面阅读或研究记录。研究只使用指定的本地论文，遵循研究权限限制。

「调用记录」保留最近 500 条通过参数校验并进入授权流程的调用，记录时间、应用、入口、操作、结果和模型返回的 Token 统计。未返回用量时显示「—」。记录中不保存论文原文、问题、回答或密钥。

凭据是本机持有者凭证。能读取同一密钥文件的进程可以使用同一份授权。请只将配置交给可信应用。这一机制不能隔离有权直接读取本机论文库的同一系统用户。未配对的 MCP 客户端不能读取数据。未配对 CLI 每次只能申请临时授权。Skill 的安装和移除、客户端授权、导入本机技能目录分别管理。

## 使用外部 MCP 服务检索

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

每次调用由 LumiLeaf 启动本地进程，通过标准输入输出完成查询，随后关闭进程并清理临时目录。更换电脑或重建虚拟环境后，可点击「测试调用」检查安装状态。
