# PaperReader 技能包

能力库读写 [Agent Skills](https://agentskills.io/specification) 目录。「导入技能」可选择目录中的 `SKILL.md`（连同所在目录的资源一起导入），也可选择只包含一个技能的 ZIP。「导出」生成包含同名目录的 ZIP。

## 最小示例

创建目录 `evidence-check/`，在其中保存 `SKILL.md`。

```markdown
---
name: evidence-check
description: 用户希望核对论文结论时，定位原文并说明证据局限。
---

1. 找出需要核对的主张。
2. 在已获授权的资料中定位证据。
3. 标注原文位置并列出尚未证实的部分。
```

目录名和 `name` 一致，长度为 1 到 64 个字符。使用小写字母、数字和连字符，避免连续或首尾连字符。`description` 最多 1024 个字符。正文为自由 Markdown，可包含相对文件引用。能力库可以查看 `references/`、`assets/`、`scripts/` 和其他文件。导入保留原文件，单包最多 512 个文件、32 MiB，拒绝路径越界、链接、特殊文件和加密压缩包。

## 加载与授权

- 普通导入技能默认关闭，可在能力库单独启用。模型选择方法时只看到简介或适用场景。选中后，主任务加载完整的 `SKILL.md` 正文，按当前问题匹配文件名和中英文关键词，最多补充两份本地参考资料，每份节选不超过 4 KiB。独立取证的子任务使用精简指令，不附带参考资料。第三方预装技能直接复用中文步骤，无需额外调用模型生成摘要。
- `allowed-tools` 和文档中的操作说明不改变用户权限。脚本随包保留，PaperReader 不会自动安装依赖或执行脚本。工具和 MCP 仍受全局、课题、会话、研究策略和资料范围限制。
- 内置领域技能位于本目录，方法和系统技能位于 [bundled_skills](../bundled_skills/)。用户领域技能存放在用户数据目录的 `skills/domains/`，简易编辑器创建的技能保存在 `skills/methods/`。系统技能的程序行为仍由应用实现。
- 分阶段编辑器把五个阶段生成为 Markdown 小节，可选的流程参数放在标准 `metadata` 字段。普通技能无需任何 PaperReader 字段或固定章节。旧版双 JSON 目录和压缩包可继续读取，保存与导出统一写成 `SKILL.md`。内部 ID 沿用旧权限记录，例如 `computer_science` 对应 `computer-science/`。

## 系统性文献综述

「系统性文献综述」与其他[第三方预装技能](../bundled_skills/SOURCES.md)均保留上游目录中的文件和许可证。技能详情显示中文执行步骤。选择「另存为自定义」会复制整个目录，并更新副本的技能名称。导出预装技能时保留[原版英文指令](../bundled_skills/literature-review/SKILL.md)、模板、参考资料和脚本。

例如，用户要求撰写系统性文献综述并说明筛选过程，Agent 会加载技能正文，并选取 `references/core_workflow.md` 中的相关段落。若限制为本地资料，需如实记录资料覆盖范围，不得声称已检索外部数据库或逐条完成 DOI 核验。
