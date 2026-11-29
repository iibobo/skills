# 项目图集

插件完整安装时，类图、时序图和流程图的单图和多图 HTML 交付都走此命令。先把主题的 Mermaid Markdown 和源码映射放在同一个主题目录。多个图种共用一份 Markdown 和源码取证结果。

```bash
python3 <flowchart-skill>/scripts/diagram_set.py render design/三图/三图.md
```

默认从同目录读取同名 `.symbols.json`，也可显式传入 `--source-map`。从其他位置传入的图源和映射会复制到主题目录。若那里已有不同内容的文件，直接使用项目内的输入文件继续编辑。Git 项目使用最近的 Git 根目录，其他情况使用当前工作目录。

```text
design/
  index.html                     # 项目共享入口，汇总各主题已生成的图种
  assets/
    shared/mermaid-12.3.0/       # 项目共享 Mermaid 运行库与许可证
    viewers/
      <图种>/
        v-<内容摘要>/              # 同版本在项目内复用
  <主题>/
    <主题>.md
    <主题>.symbols.json         # 按需保留
    class-diagrams.html
    sequence-diagrams.html
    flowcharts.html             # 只生成请求的图种
    check.json
```

每个主题只生成所需图种，三种图页统一引用 `../assets/`。从 `design/index.html` 浏览所有主题。迁移离线图集时保留整个 `design/` 的相对结构。生成和验收只交付 HTML、资源与检查报告，不生成独立 SVG，也不代用户点击查看器的导出按钮。

首次生成直接用 `render` 的报告验收。报告的 `output` 是当前主题目录，`entry` 相对于该目录。修改主题文件后加 `--overwrite`，验收通过后更新旧清单登记的产物和项目索引。已登记且未手改的旧 SVG 会随旧产物被替换。原先的 `generated/` 可通过同一命令迁移。主题图源、映射及其他手写文件保留。生成路径与手写文件重名，或新版报告记录的 HTML、SVG 内容摘要发生变化时，停止覆盖。先将手改内容另存，再生成图集。

查看器脚本内容改变时生成新版本目录。已有图页继续引用原路径，重新生成时才切换。共享资源的旧版本保留，清理前核对所有图页引用。

移动或删除主题后，运行 `diagram_set.py reindex` 重建项目总入口，JSON 报告会列出缺失页面和无效报告。旧布局页也可纳入索引。若命令提示 `.diagram-index.lock` 已存在，先确认是否有生成任务仍在运行。

需要独立迁移单个主题或试排时，用 `--output` 指定独立目录。便携图集将 `index.html`、所需图页、`check.json` 和 `assets/` 放在同一层，沿用上面的图页文件名。用户明确要求 ZIP 时，配合 `--output` 使用 `--zip`。复杂图试排可暂省源码映射，检查报告中的 `fitPercent` 和 `review_readability` 后再正式生成。

独立图集执行 `--overwrite` 前会核对旧报告中的文件摘要。旧图集缺少摘要时，保留原目录并生成到新目录。迁移旧的嵌套 `generated/` 图集前，先把缺少摘要的原产物移到安全位置。

## 共享源码映射

```json
{
  "symbols": {
    "Worker": {
      "className": "example.Worker",
      "methods": {
        "run(input)": {"methodName": "run", "parameterTypes": ["example.Input"]}
      }
    }
  },
  "participants": {"W": "Worker"},
  "flowcharts": {
    "ledger-flow": {"Start": {"symbol": "Worker", "line": 24}}
  }
}
```

- `symbols` 使用类图的符号格式。类图 ID 对应符号键。方法参数使用已核实的擦除类型。
- 时序参与者可按符号键、类名或全限定名匹配。使用 `participants` 确定别名。消息显示签名与接收者同名签名一致时自动绑定。外部参与者和返回文本保留排除原因。需要自定义消息标签、处理歧义或记录更精确的排除理由时，提供按时序图技能生成的 `--sequence-map`。
- `flowcharts` 按图内的 `%% source-id: ledger-flow` 和节点 ID 引用符号及行号。稳定 ID 在标题改动时仍能复用。未设 ID 时使用唯一标题。也可改用图内的 `%% source-map`。
- 纯图省略 `--source-map`。代码和概念混排且需要逐图配置时，可以各自调用独立生成器。

## 验收结果

命令输出 JSON。浏览器检查使用 1440×1000 窗口，报告 SVG 尺寸、适应比例、源码入口和缺失节点。静态验收足够或宿主无法启动 Chrome 时，加 `--static-only`，报告状态为 `static_only`。自动尝试浏览器失败时仍交付已通过静态检查的 HTML，状态为 `browser_unavailable`，原因见 `browserFailure`。浏览器实测必须通过时用 `--require-browser`，可通过 `--browser` 指定 Chrome 或 Chromium。

迁移图集或只需重新核对时，运行 `diagram_set.py check design/三图`。

布局提示用于定位需要抽看的图。IDEA 跳转需在已索引项目实测，图集报告中的 `ideaNavigation` 为 `not_checked`。
