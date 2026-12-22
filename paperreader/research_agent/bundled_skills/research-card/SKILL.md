---
name: research-card
description: 在主对话展示研究目标、子任务、证据要点与进度，并提供展开入口
metadata:
  paperreader-when: 仅当本轮意图为研究；普通问答、常识解释及对已有结论的普通追问不加载
  author: PaperReader
  display-name: 研究进度卡片
  paperreader-source: 研究流程的任务状态和证据；不自行检索或改写回答
  paperreader-output: 可展开的研究卡片；研究结束后保留结果与执行记录入口
---

研究卡片只展示研究流程中已产生的目标、步骤、证据和状态，不编造进度或结论。
