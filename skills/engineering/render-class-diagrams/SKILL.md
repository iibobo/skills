---
name: render-class-diagrams
description: 绘制或修改 Mermaid 类图，说明类型职责、继承、接口实现和核心方法。可生成支持类与方法源码跳转及 SVG 导出的离线 HTML。
---

# 类图

完整插件的单图和多图 HTML 交付统一走[项目图集规则](../render-flowcharts/references/diagram-set.md)。图源、映射、HTML 和检查报告同放在 `design/<主题>/`，共用 `design/index.html` 和 `design/assets/`。生成和验收都不导出独立 SVG 文件。

只安装了本技能时，用下方命令的 `--output` 指定 `design/<主题>/class-diagrams.html`，资源保留在页面相邻的 `assets/`。按用户指定的格式和路径交付。

1. **取证。** 默认讲清用户点名的主链和关键类型。多图种共用同一业务范围、已有图源和取证结果。按项目约定定位，无索引时用 `rg -n` 查原文件的包名、声明与签名，记录对应版本和行号。
2. **绘制。** 按模块或职责分图。用标题分隔 `classDiagram` 代码块，默认 `direction TB`。每条关系写明含义，用 `note for` 说明职责。按[样式与示例](references/class-diagram-guidelines.md#固定视觉样式)保留类型标记和配色。需要代码块写法时查看[示例](assets/example.md)。用户只要 Mermaid 或 Markdown 时，提交所需内容即可。
3. **生成。** 真实代码的 HTML 默认链接每个类及展示方法。用步骤 1 的证据填写[源码映射](references/class-diagram-guidelines.md#idea-插件源码跳转)，确认重载、声明类和擦除后的参数类型。

   ```bash
   python3 <skill-directory>/scripts/render_diagrams.py /path/to/topic.md \
     --source-map /path/to/symbols.json --require-source-links \
     --output "design/<主题>/class-diagrams.html"
   ```

   `<skill-directory>` 是当前技能目录。概念图或用户明确要求纯图时省略两个映射参数。真实代码若有无法核实的目标，报告具体缺项。更新时用 `--overwrite` 替换生成资源。
4. **验收并交付。** 按[验收清单](references/class-diagram-guidelines.md#验收清单)逐图检查 SVG、错误状态和预期源码入口。截图用于布局复杂、改版或疑似拥挤的图。改查看器时再查[交互约定](references/class-diagram-guidelines.md#交互约定)。交付 HTML 及其引用的 `assets/`。单独报告 IDEA 实际打开的结果。

原始 Markdown 和映射留在主题目录。生成需要 Python 3.9+。查看需要现代浏览器。
