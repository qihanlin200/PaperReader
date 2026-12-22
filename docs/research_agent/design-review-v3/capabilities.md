# 04　Skills、Tools 与 MCP 的复用和用户配置

[评审首页](README.md)　/　[研究决策](agent.md)　/　[执行控制](runtime.md)　/　[原生技能样包](examples/paper_implementation_check.zip)

**截至 2026-12-17，原生领域技能可直接导入，内置检索可沿用。** 第三方 `SKILL.md`、新 HTTP 接口和 MCP 服务各有不同的接入条件。下面分开记录当前行为、已核对的上游候选和拟开发的设置。项目里的“技能库”管理研究方法，MCP 提供调用外部工具的协议，两者不能相互替代。

## 一、当前能用哪些能力

| 能力与源码 | 当前可复用的部分 | 用户今天可以改什么 |
| --- | --- | --- |
| [任务技能与展示](../../../paperreader/research_agent/skills.py) | `library_qa` 知识库问答、`literature_compare` 论文比较。另有 `research_card` 与 `answer_layout` 两个展示能力 | 系统定义只读，可导出查看。不能把系统导出包作为领域技能导入 |
| [领域技能](../../../paperreader/research_agent/domain_skills/README.md) · [技能库界面](../../../paperreader/ui/skill_library.py) | 计算机科学、建筑、游戏、医学与生命科学。先读清单，选中再加载五段指令 | 新建、编辑、导入和导出原生 ZIP。编辑内置项写入同 ID 用户覆盖，可停用和恢复内置项、删除自建项 |
| [目录与指代](../../../paperreader/research_agent/catalog.py) · [原文定位](../../../paperreader/research_agent/operations.py) | `catalog_answer` 直接列目录，`find_passages` 在 PDF 或文本内取证 | 可限定课题和资料范围。尚无逐个本地函数的权限编辑器 |
| [论文检索](../../../paperreader/research_agent/operations.py) · [原文下载](../../../paperreader/services/research_pdf.py) | `search_academic` 调用 [Crossref REST](https://www.crossref.org/documentation/retrieve-metadata/rest-api/) 查题录，已有 DOI 和部分 arXiv 链接处理 | [输入区](../../../paperreader/ui/research.py)可开关论文检索。题录不保证有可读取的全文 |
| [网页检索与读取](../../../paperreader/research_agent/search.py) | `search_web` 通过 Bright Data 发现候选，`retrieve_web_evidence` 与 `read_public_source` 尝试取原文 | [设置页](../../../paperreader/ui/settings.py)可设置 Key、SERP Zone、Bing 或 Google。输入区单独开关网页搜索，费用取决于用户账户 |
| 通用工具与 MCP | [现有依赖](../../../requirements.txt)及[研究工作流](../../../paperreader/research_agent/workflow.py)中未发现通用 MCP 客户端和用户注册任意工具的入口 | 目前不能粘贴 MCP 配置直接启用，也没有跨课题、逐工具的统一授权面板 |

**迁移原则**　保留现有调用函数、技能库与用户覆盖。为现有工具增加可校验的参数、结果和费用声明，接入统一派发。现有工作流最多选两个领域，主领域给出步骤数与补查参数。迁移后把旧步骤范围作为规划建议，不能为了凑最低数量创建 Agent。补查上限仍须遵守。用户未授权的外部来源始终不可用。

### 可直接导入的示例

[论文与软件实现核对 ZIP](examples/paper_implementation_check.zip) · [清单](examples/paper_implementation_check/manifest.json) · [五段指令](examples/paper_implementation_check/instructions.json)

这是本次独立编写的原生示例。进入「技能库 → 导入技能」，选择 ZIP 即可添加。示例问题为“只依据我给出的论文和源码片段，定位入口，并列出还需要实测的行为”。导入只让技能参与候选选择，不保证每次模型都会选中。它不会安装依赖、连接 GitHub、执行代码或自动更改检索开关。

[当前导入器](../../../paperreader/research_agent/skill_library.py)只接受根目录恰有 `manifest.json`、`instructions.json` 的 ZIP，每个文件至多 1 MiB。技能 ID 以小写字母开头，其余为小写字母、数字和下划线。要求 `plan / draft / answer / evaluate / summary` 五段指令。工作流支持 1～5 个任务、0～3 轮补查和默认外部源类别。扩展元数据单独存放，不能增加第三个文件或未知字段。

**验证记录**　用临时用户目录执行导入、同名保护、发现、加载、导出与 JSON 回读。模拟模型选中后，现有工作流加载了样包的回答指令。只含 `SKILL.md` 的 ZIP 被当前导入器拒绝。未向真实用户目录安装，未验证真实模型的选中率或回答质量。

## 二、核对过的外部候选

### 专业方法

[Agent Skills 格式规范](https://agentskills.io/specification)使用带元数据的 `SKILL.md`，可以附带参考资料、资源和脚本。以下逐项核对过上游声明，链接供追溯，未将第三方包内置。引用版本供评审定位，实际接入需锁定提交及文件指纹。

| 上游与核对版本 | 建议复用 | 不能直接使用的部分 |
| --- | --- | --- |
| [K-Dense · scientific-critical-thinking](https://github.com/K-Dense-AI/scientific-agent-skills/blob/main/skills/scientific-critical-thinking/SKILL.md) · 1.5 | 优先试点。将证据质量、混杂因素与反例检查映射到初判和评估，基础方法可离线阅读 | 转换成原生指令后才可导入。可选绘图有外部依赖，默认关闭 |
| [K-Dense · literature-review](https://github.com/K-Dense-AI/scientific-agent-skills/blob/main/skills/literature-review/SKILL.md) · 1.11 | 检索策略、筛选标准、覆盖度、引用核对和综述框架 | 原包的检索脚本、外部 API 和 PDF 构建有独立依赖。先接现有只读工具，缺失步骤明示 |
| [K-Dense · peer-review](https://github.com/K-Dense-AI/scientific-agent-skills/blob/main/skills/peer-review/SKILL.md) · 2.4 | 将可复现性、报告完整性和主张检查用作审查参考 | 附带命令行工具要求 Python 3.11 以上。方法建议不能取得正式审查签发权 |

上述三个样本的元数据均声明 MIT。接入时保留[上游许可和署名](https://github.com/K-Dense-AI/scientific-agent-skills/blob/main/LICENSE.md)，逐项检查附带资源及依赖。无可确认使用范围的内容只留出处。每次更新核对差异，禁止从浮动分支静默更新已启用的能力。

**接入顺序**　先由维护者或用户把纯方法整理成五段指令，用原生导入器校验。后续增加通用格式预览，读取名称、描述、许可和依赖，规范化 ID 并展示映射和冲突。用户确认后保存为独立版本，记录来源 URL、修订、摘要和依赖。涉及外部调用的条目先绑定已注册的工具。缺少必需工具时标为受阻，部分可用时列出被跳过的步骤。导入器不执行脚本、不跟随越界路径或符号链接、不自动联网安装。上游的工具声明只能作为需求清单。

### 工具、服务与协议

| 候选 | 接入方式 | 默认边界 |
| --- | --- | --- |
| [arXiv API](https://info.arxiv.org/help/api/user-manual.html) | 增加按标识符或查询检索并解析 Atom 的适配器，沿用已有 PDF 处理 | 区分版本，保留来源与限流。已有链接转换不能代替发现接口 |
| [OpenAlex Works](https://help.openalex.org/api/) | 增加作品发现与引用关系查询，按 DOI 与 Crossref 归并 | 按[账户和配额](https://help.openalex.org/api/authentication/)核算，超出用户的费用策略则停止，不承诺所有调用免费 |
| [GitHub Contents REST](https://docs.github.com/en/rest/repos/contents#get-repository-content) | 已知公开仓库、提交和路径时可用现有 HTTP 库开发只读适配器，无需部署 MCP 服务 | 只读获准仓库和路径，固定提交、文件和行号。源码行为与实测分别记录 |
| [GitHub 官方 MCP Server](https://github.com/github/github-mcp-server) | 已有可用的服务端实现。接入客户端后，可选择 `search_repositories` 和 `get_file_contents`，已知仓库时只开后者 | 服务端启用只读模式或使用等效只读部署，客户端再限制工具、仓库、路径及凭据权限。服务端只读不能代替访问范围控制 |

工具只按当前缺口选择。已知 DOI 或仓库路径优先直达，查询不到再按允许渠道扩展。用户只准本地时，任何远端适配器都不能替补。用户撤销 GitHub 访问后，不可切换 REST、MCP 或通用网页绕过同一限制。

**MCP 兼容性**　[官方 Python SDK](https://github.com/modelcontextprotocol/python-sdk)可复用客户端能力。[PyPI 包](https://pypi.org/project/mcp/)要求 Python 3.10 以上，当前项目虚拟环境实测 3.9.6。项目[安装说明](../../Python安装依赖.md)建议 3.11，现有 [macOS](../../../.github/workflows/build-macos.yml) 和 [Windows](../../../.github/workflows/build-windows.yml) 构建也选 3.11。建议先在 3.11 环境锁定兼容版并校验 LangGraph、依赖和两端打包。旧环境禁用 MCP，保留现有本地能力。本次未安装 SDK 或连接服务。

**接入流程**　首批建议只开放用户明确添加的远程 HTTPS 服务。验证服务身份、协议与认证后，按 [MCP 工具规范](https://modelcontextprotocol.io/specification/latest/server/tools)用 `tools/list` 分页发现，展示每个工具的用途、输入和数据去向，逐项勾选后才允许 `tools/call`。用服务 ID 和工具名联合标识，校验输入输出与协议错误。新增工具默认关闭，身份、版本或参数结构发生变化时暂停相关调用直到复核。测试连接仅验证连接与清单，不发送研究材料。首版不允许由外部配置启动本地命令。

<a id="settings"></a>

## 三、V3 用户设置方案

保留现有「技能库」和搜索开关。建议增加可查看的能力详情与本轮有效配置，具体界面另行确认。下表描述拟开发行为，不能将其作为现版配置文件导入。

| 对象 | 可设置项 | 拒绝或依赖缺失时 |
| --- | --- | --- |
| Skills | 启用、停用、自动选择、指定优先方法、阶段参数、版本和回退。显示依赖、来源、许可和更新差异 | 方法缺少必需工具时明确提示。可选步骤允许跳过并记录影响。关闭某个方法不取消独立审查要求 |
| Tools | 每项选择禁止、每次确认或授权内自动。限制资料集合、域名、仓库与路径、允许发送的字段、超时、次数、并发和费用 | 明示拒绝优先。禁用某一供应方可选另一个已获准的同类实现，禁止某类访问时任何渠道都不得绕过 |
| MCP | 添加、验证、停用或删除服务，指定连接、凭据引用及工具清单，逐工具确认参数范围 | 服务开关与单项许可同时满足才可调用。服务停用后所有子工具失效，未知或变化的工具等待复核 |
| 外部检索 | 学术、仓库、文档、通用搜索、付费渠道分开。可选仅免费、免费优先、授权预算内质量优先 | 免费仅指检索渠道，云端模型费用独立核算。费用无法判定时不得按免费放行 |

**三层范围**

1. 全局管理可用能力、服务身份、默认方法、授权上限和凭据。新增外部服务默认关闭。凭据仅在连接端从系统密钥库取用，导出、模型和追踪均不含明文。
2. 课题继承全局配置，可选择更窄的资料、方法、访问范围和费用上限。每项显示继承来源、当前有效值及不可用原因。默认偏好允许覆盖，硬限制只能收窄。
3. 本次任务再限定范围或指定方法。未设置表示继承，明确空集合表示全部禁止。主 Agent 只见有效能力，子 Agent 只见委派子集。运行中收窄即时生效，撤回访问权同时使相应依据及派生结果失效。扩权、增额或更换关键版本走[关联运行](runtime.md#handoff)，不自动恢复已暂停分支。

有效访问范围取产品支持范围、全局授权、课题限制、本次授权、分支委派及最新授权的交集。参数按类型取交集或更严上限。确认请求绑定服务、工具、参数摘要、发送范围、费用上界和有效期，仅可消费一次。用户拒绝或超时后止于受影响项。关闭工具影响后续调用，与撤销已取得材料的使用权分开记录。

### 贯穿示例 · 只读核对源码

| 选择 | 有效行为 |
| --- | --- |
| 全局登记 GitHub MCP，只读，勾选仓库搜索与文件读取 | 仅取得两项候选工具，尚未对任意仓库放行 |
| 课题限制为用户确认的公开仓库，只允许读取指定提交下的 `src/`，禁用付费搜索 | 已知仓库直接核对文件，不发起全站搜索。选择源码核对方法时显示其可用范围 |
| 本次限定“只读论文” | MCP 调用数为零。若仍要求核实代码，保留实现缺口，不把论文描述当成实测 |
| 用户后续明确授权读取上述路径 | 交接到新运行，复用有效原文。若服务未连接、访问被拒或版本不匹配，则记录原因，不扩大范围、不宣称已运行 |

### 工程接入与验收

- **注册。** 为原生函数和外部适配器登记稳定 ID、版本、能力类别、输入输出结构、权限、数据去向、成本、是否可取消和验证方法。外部方法另存来源修订、内容摘要、许可及依赖。旧原生 ZIP 格式不变。
- **选择。** 服务先按实际授权过滤，再向模型提供兼容的简短说明。按验收项选择方法，确定性操作可直接执行。任何嵌套调用都要重新检查，不能靠导入方法获得新权限。
- **运行。** 统一返回状态、记录位置与版本、材料类型、用量和错误。题录或摘要只作线索。下载原文、发给模型和长期保存各自校验。追踪注明本轮采用了哪个技能、哪个工具版本、调用理由及为何跳过。
- **上线顺序。** 先迁移原生技能与现有检索，验证无权限扩大。再试点只读方法转换和一个专用 HTTP 适配器。最后对接只读 MCP 服务，验证断连、凭据撤销、同名工具、清单变化、费用耗尽和双平台打包。外部代码执行和写入继续单独评审。
