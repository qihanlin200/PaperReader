# LumiLeaf 应用图标

选用方案一「书本星芒」。深蓝灰底、银青色书页、青色 AI 星芒，与深色工作台一致。

- `app-icon-source.png`：内置图像生成工具生成的原始图片，保留透明背景。
- `icon-16.png` 至 `icon-1024.png`：应用使用的多尺寸 PNG。
- `LumiLeaf.icns`：macOS 图标，供后续应用打包使用。
- `LumiLeaf.ico`：Windows 多尺寸图标，供后续应用打包使用。

应用入口通过 QApplication.setWindowIcon 设置 PNG，主窗口继承该图标，macOS 运行时程序坞由 Qt 提供。尚未构建独立 .app 或 Windows 安装包；未来打包需同时在 bundle/可执行文件资源中配置图标。

生成方式：内置 image_gen，未使用 API CLI。

提示词：为个人论文 AI 阅读器 LumiLeaf 制作 macOS Dock 图标；深蓝灰 #0b1019/#101824 圆角方块，银青色打开的书本，中央上方一颗青色 #66ddda 四角 AI 星芒，克制的立体材质与柔和边缘光，小尺寸清晰，无文字、无水印，图标外背景透明。

`dropdown-arrow.svg` 为界面模型选择器使用的原生矢量箭头，与应用图标无关。
`paper-move.svg` 为论文列表右键“移动到分组”的文件夹箭头图标，与编辑、导出等菜单图标保持相同尺寸和线条颜色。

## 自定义能力图标

`lucide/` 收录 [lucide-static 0.468.0](https://www.npmjs.com/package/lucide-static/v/0.468.0) 的 50 个 SVG 和[上游许可证](lucide/LICENSE)。这些资源随应用打包，不在能力库中单独展示。内置能力沿用原有图标。

新建、编辑或导入自定义能力时，界面先按名称、再按描述匹配中英文关键词，只显示匹配到的图标。没有匹配时按技能、工具或 MCP 服务使用默认图标。[匹配规则](../ui/capability_icons.py)在本地执行，不联网、不调用模型，也不读取技能包中的图片。

## 研究报告图表

`report-tools/visual-explainer/` 下的 `html.mjs`、`tags.mjs`、`flow.mjs`、`kit.css`、`kit.js` 和 `defs.svg` 来自 [Visual Explainer kit](https://github.com/nicobailon/visual-explainer/tree/916b21212eac7ed002d00ef5dd12695099775521/plugins/visual-explainer/kit)，随附 [MIT 许可证](report-tools/visual-explainer/LICENSE)。本地入口 `bars.mjs` 在 Qt 内将经校验的报告数据渲染成条形图、组成图、百格图或流程图。保留 `flow.mjs` 中禁用可执行模型的修改，以及 `kit.js` 中播放按钮的中文文案。页面主题、导航与分步回放均离线运行，用户无需安装 Node.js。

更新组件时，在该目录用 esbuild 0.25.12 重新生成随应用分发的文件。

```sh
esbuild bars.mjs --bundle --format=iife --global-name=VisualExplainer --target=es2015 --supported:template-literal=false --outfile=bars.js
```
