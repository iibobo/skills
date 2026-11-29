---
name: render-flowcharts
description: 绘制或修改 Mermaid 流程图，说明步骤、判断、循环、异常和子流程。可生成支持节点源码跳转及 SVG 导出的离线 HTML。
---

# 流程图

完整插件的单图和多图离线交付都走[项目图集规则](references/diagram-set.md)。项目共用 `design/index.html` 和 `design/assets/`，各主题的图源、映射、HTML、验收报告和 SVG 同级放在 `design/<主题>/`。

独立安装单个技能或需要单独搬移图页时使用下方生成命令。按用户指定的格式和路径交付。

1. **圈定范围。** 默认讲清用户点名的业务入口到结果，只展开影响结果的分支。多图种共用已有图源及同版本取证。按项目约定定位代码，无索引时用 `rg -n` 直接查原文件，记录文件、行号和声明类。
2. **先试一张。** 默认 `TB`。只有短链且横向空间充足时选 `LR`。长链、密集判断和回边按业务阶段拆成总览与子流程。先用最复杂的一张在目标画布试排，确认适应比例和文字可读再批量绘制。样张可暂省映射。[规划布局](references/flowchart-guidelines.md#规划布局)
3. **写图源。** 直接编辑 Markdown 中的图块。入口用 `S(["开始"])`，输入用 `I[/"接收数据"/]`，判断用 `D{"有效？"}`。给判断出口和回边写明条件。需要更多形状时看[基础模板](assets/example.md)，关键走线仍有问题时再用[手动对齐](references/flowchart-guidelines.md#手动对齐)。只要 Mermaid 或 Markdown 时，交付图源即可。

   真实代码的 HTML 默认为入口、关键判断、写入、异常和子流程添加[节点映射](references/flowchart-guidelines.md#源码跳转)。

   ```bash
   python3 <skill-directory>/scripts/render_diagrams.py /path/to/topic.md --require-source-links
   ```

   `<skill-directory>` 是当前技能目录。该开关要求每张图至少有一条映射。生成时检查映射 ID 是否出现在图源，浏览器验收时核对实际节点。仅含概念图、用户要求纯图，或代码图与概念图混排时可省略。混排时逐张核对代码图覆盖。输出路径用 `--output` 指定。更新时用 `--overwrite` 替换生成资源。
4. **验收并交付。** 在目标窗口打开生成的 `topic.html?check`，读取所有图的渲染错误、尺寸、适应比例和缺失映射节点。按图号修对应的 Markdown，再抽看布局存疑的图。[验收清单](references/flowchart-guidelines.md#验收清单)。交付HTML 和相邻的 `assets/`，IDEA 打开结果按实测报告。

交付 HTML 时保留相邻的 `assets/`。原始 Markdown 和映射单独留在项目中。生成需要 Python 3.9+。查看需要现代浏览器。
