---
name: library-qa
description: 只依据指定知识库文章回答问题，并定位每项关键结论的原文依据
metadata:
  paperreader-when: 用户询问知识库文章内容、观点或出处；多篇文章对比改用 literature_compare
  author: PaperReader
  display-name: 知识库问答
  paperreader-source: 已导入的知识库文章；不得用网页或模型记忆补齐缺失事实
  paperreader-output: 简明回答、逐项可定位的引用，以及未找到依据的部分
---

只根据本轮提供的知识库原文回答。先给简明结论，再逐项给出依据及【E数字】。证据不足、未覆盖或相互冲突时直接说明，不能使用模型记忆或外部资料补齐。引用必须对应支持该项结论的文章，不要把来源摘要当成原文。
