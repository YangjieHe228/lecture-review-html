---
name: lecture-review-html
description: 把课程课件（lecture slides 的 PDF 或 PPTX）和习题集整理成一份中英对照的单文件 HTML 复习资料，按知识点分 Part，中文讲解为主、英文原文对照，习题含答案与解析，并可带交互图表。当用户说「把这讲 slide 整理成复习资料」「课件生成复习 HTML」「做一份中英对照的复习笔记」「把这几页 lecture 做成网页」时使用。不用于把 PDF 转成 Word 或 PPT，不用于纯格式转换，也不用于生成演示文稿。
agent_created: true
---

# 课件转复习资料 HTML

把课件和习题集变成一份**真正单文件**、可离线打开、可打印导出的 HTML 复习资料。

## 核心分工

**样式、导航、搜索、折叠、主题切换、交互组件、复习打卡全部由 [template.html](./assets/template.html) 和 [build_review.py](./scripts/build_review.py) 保证。**
内容侧只产出 `content.yaml`（或拆分的分片 YAML），不写 HTML 骨架、CSS、class 名或页面 JS。
这是降低生成模型思考成本的关键：模型只需要做「内容整理 + 翻译」这一件事。

## 工作流

### Step 1 — 提取课件到临时工作目录

```bash
python3 ./scripts/extract_slides.py <课件文件...> [--out DIR] [--render-pages auto|always|never]
```

- 默认产出到独立的系统临时目录（如 `/tmp/lecture-review-<课件名>-<hash>/`），**不污染课程目录**，也避免多讲连续生成时互相覆盖
- 目录内生成 `_extract/outline.md`（逐页文本 + 图片清单）和 `images/`（每次运行自动清理旧图）；记录终端输出的临时目录路径 `<WORK_DIR>` 供后续步骤使用
- PPTX 会**递归展开组合图形（GROUP）**，并提取表格、备注页、原生图表摘要与 SmartArt 文本
- 自动两遍过滤高重复率装饰图 / 校徽 Logo（在 ≥3 页或 >30% 页面出现的同哈希图片整批丢弃）、过小图和极端长宽比图
- PDF 遇到无位图且含矢量绘图或极少文本的页面，若环境有 `pymupdf` 或 `pdftoppm` 会自动渲染整页参考图，否则在 `outline.md` 标明矢量提示

读 `outline.md` 掌握全部内容。**如果某页标注「本页无可提取文本，可能是纯图片页」或「矢量图提示」且没有渲染参考图**，请使用当前环境可用的 PDF 读图 / OCR 能力，或直接查看页面图像补齐文字，不要凭空编造。

### Step 2 — 划分知识点并确认大纲与术语表

按概念划分 Part（不是按页），列出每个 Part 的中英标题、覆盖页码、以及**全讲统一的术语译名表**。
把大纲和术语译名表发给用户确认后再继续。**这一步不能省**：方向或译名错了整篇要重做。

大纲格式：

```
Part 1  资本结构与公司价值 / Capital Structure and Firm Value  (p.3–6)
        术语：Capital Structure 资本结构 · Leverage 财务杠杆
Part 2  引入公司税后的 MM 定理 / MM with Corporate Taxes  (p.7–10)
        术语：Tax Shield 税盾
习题：Q1–Q8，其中 Q3、Q7 无原答案
```

### Step 3 — 写内容 YAML（支持单文件或按 Part 分片）

按 [content-schema.md](./references/content-schema.md) 的字段规范和 [content-rules.md](./references/content-rules.md) 的撰写规则写。
先读 [example_content.yaml](./assets/example_content.yaml)，照它的结构写最快。

- **分工建议**：如果当前环境支持子代理/并行委派，可把**常规知识点讲解与翻译**交给轻量模型完成；但**无原答案习题推导（`answer_source: generated`）**与 **`widget.draw` 数学绘图**推理密度高，建议由主模型亲自编写或专项复核。若不支持子代理，由主模型直接分块完成。
- **给子代理的上下文必须包含**：
  - `outline.md` 的完整路径
  - Step 2 确认过的大纲与**统一术语译名表**
  - 让它先读：[content-schema.md](./references/content-schema.md)、[content-rules.md](./references/content-rules.md)、[example_content.yaml](./assets/example_content.yaml)
  - 需要做交互图表时再读 [widget-api.md](./references/widget-api.md)
  - 明确要求：只写 YAML 文件，不写 HTML，不改模板，不动脚本
- **推荐分片目录写法**（全部写进 `<WORK_DIR>`，免去手工拼接几千行 YAML 的缩进风险）：
  ```
  <WORK_DIR>/content/
  ├── meta.yaml
  ├── parts/
  │   ├── p1.yaml
  │   └── p2.yaml
  └── exercises.yaml
  ```
  `build_review.py` 可直接接收目录路径或依次传入多个 YAML 文件，按序自动合并。

### Step 4 — 校验、组装并清理临时文件

```bash
python3 ./scripts/build_review.py <WORK_DIR>/content.yaml --check-only
python3 ./scripts/build_review.py <WORK_DIR>/content.yaml <目标目录>/<lecture名>-review.html --clean-work-dir <WORK_DIR>
# 或使用分片目录：
python3 ./scripts/build_review.py <WORK_DIR>/content/ <目标目录>/<lecture名>-review.html --clean-work-dir <WORK_DIR>
```

- `--check-only` 会自动校验：schema 字段、表格列数、重复 ID（part/exercise/slider）、滑块范围与步长、`generated` 习题是否带推导、术语译名一致性告警、`widget.draw` 硬编码色值告警与 JS 语法（当系统有 `node` 或 `osascript` 时）。
- 构建默认开启 **Base64 图片压缩内联**，产出的 HTML 不依赖外部 `images/` 目录即可随处打开；配合 `--clean-work-dir <WORK_DIR>` 会在生成成功后自动清理临时目录，只保留干净的单文件 HTML。
- 仅当用户明确要求外链图片时才传 `--external-images`（此时不要传 `--clean-work-dir`）。

### Step 5 — 交付

向用户交付生成的 `<lecture名>-review.html` 路径（若当前环境有预览或打开文件的工具可一并触发），并报告：知识点数、习题数、交互组件数、术语数、内联图片数及任何 `[WARN]` 提醒。

## 产出物约定

**纯单文件交付，不建 `review/` 子目录，不遗留 YAML、截图和 `_extract` 缓存：**

```
<目标目录（当前工作区或输入文件所在目录）>/
└── <lecture名>-review.html   # 唯一交付物，真单文件（图片 Base64 内联），可直接发送/离线打开
```

## 硬性规则

- 课件里没有的补充内容必须用 `note` 块，渲染时带「补充（课件外）」标签
- 习题无原答案时 `answer_source: generated`，**必须**提供 `solution` 推导步骤，不能只给结论
- 图表数据读不准就在 `caption` 里写明「示意，非课件精确数据」
- 公式推荐简单形式用 `html`（`<sub>` `<sup>`），复杂公式用 `latex`（构建期自动转原生 MathML，不引外部 JS/CSS 库）
- 交互组件宁缺毋滥：渲染不出就删掉，静态表格一样能讲清
- 图片 `src` 只能用 `outline.md` 里列出的真实路径

## 页面已内置的能力（不要重复实现）

左侧固定目录并滚动高亮（与搜索/打卡状态联动）、关键词实时搜索（自动展开命中的折叠区并过滤术语总表）、知识点↔习题↔术语总表双向跳转、「展开全部答案」与「显示英文原文」独立开关、本地复习打卡与「只看未掌握」筛选、图片点击 Lightbox 放大、深浅色切换、打印自动展开折叠块并保留 Tab 标题、tabs 切换（支持嵌套）、参数滑块联动 SVG 图表。

## 依赖

`pypdf`、`python-pptx`、`PyYAML`、`Pillow`（缺失时 `pip3 install pypdf python-pptx pyyaml pillow`）。
可选：`pymupdf`（或系统 `pdftoppm`）用于 PDF 矢量页整页渲染兜底；`latex2mathml` 用于增强 LaTeX→MathML（未安装时自动使用内置转换器）。

## 参考文件

| 文件 | 什么时候读 |
|---|---|
| [content-schema.md](./references/content-schema.md) | 写 YAML 前必读 |
| [content-rules.md](./references/content-rules.md) | 写 YAML 前必读 |
| [widget-api.md](./references/widget-api.md) | 需要做交互图表时读 |
| [example_content.yaml](./assets/example_content.yaml) | 照抄结构的范例 |
| [template.html](./assets/template.html) | 一般不用读，除非要改版式 |

## 迭代记录

### 2026-12-07 — 首版（v1.0）
- 定型：YAML 内容 + 脚本组装，样式与交互全部固化在模板，生成模型只做内容整理。
- 踩坑：图片命名原先只按页码，多个课件文件的第一页图会互相覆盖；已改为带文件序号前缀（`f1-p01-1.png`）。
- 踩坑：tabs 原用 radio + CSS 兄弟选择器，多面板时无法只显示当前面板；已改为脚本切换。

### 2026-12-07 — 稳健性与体验升级（v1.1）
- 修复：`widget.draw` 保留换行以兼容 `//` 注释；`WB.axes` 改用 CSS 变量跟随深浅色主题；`WB.label` 修复 `dx: 0` 判定；嵌套 `tabs` 限定 `:scope >`；完善 HTML 转义与打印断页/暗色打印/Tab 标题保留。
- 提取与构建：`extract_slides.py` 支持 PPTX `GROUP` 递归、原生图表摘要、两遍高频 Logo 过滤及 PDF 矢量页兜底；`build_review.py` 支持默认 Base64 单文件内联、`type: list` / Markdown 列表加粗、`formula.latex` 构建期转 MathML、多 YAML/目录自动合并与静态检查增强。
- 复习体验：新增知识点↔习题↔术语双向跳转、答案与英文原文独立开关、搜索自动展开折叠块并过滤术语表、图片 Lightbox 放大与本地复习打卡筛选。

### 2026-12-07 — 纯单文件交付（v1.2）
- 工作流改为「临时目录提取与构建 + 直接输出单文件 HTML」：不再创建 `review/` 子目录，也不在课程目录遗留图片、`content` YAML 和 `_extract` 缓存；`extract_slides.py` 默认使用按输入签名隔离的 `/tmp/lecture-review-*` 临时目录以避免多讲互相覆盖，`build_review.py` 新增 `--clean-work-dir` 构建后自动清理并修复分片目录输入时向上级查找 `images/` 的路径搜索问题。
