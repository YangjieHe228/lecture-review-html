# content.yaml 字段规范

`scripts/build_review.py` 是唯一权威的渲染实现。内容侧只写 YAML，**不写任何 HTML 骨架、CSS、class 名或页面 JS**。
照抄 `assets/example_content.yaml` 的结构最省事，它是可运行的完整范例。

也支持按目录拆分编写（`meta.yaml` + `parts/*.yaml` + `exercises.yaml`），直接把目录或文件列表传给 `build_review.py` 即可自动合并。

## 顶层

```yaml
meta:        # 必填
parts:       # 必填，知识点列表，至少 1 个
exercises:   # 可选，习题列表
```

### meta

| 字段 | 必填 | 说明 |
|---|---|---|
| `title_cn` | 是 | 本讲中文标题 |
| `title_en` | 是 | 本讲英文标题 |
| `course` | 否 | 课程代码，如 `FIN6104` |
| `source` | 否 | 原课件文件名 |
| `date` | 否 | 生成日期 `YYYY-MM-DD` |

## parts[]

每个元素是一个知识点（一个 Part）。**按知识点分 Part，不按页分 Part**，一个 Part 可能跨多页。

| 字段 | 必填 | 说明 |
|---|---|---|
| `id` | 否 | 锚点 id，缺省自动 `p1` `p2`…，不可重复；习题用 `part` 引用它 |
| `title_cn` | 是 | 知识点中文名 |
| `title_en` | 是 | 知识点英文名 |
| `pages` | 否 | 对应原课件页码，如 `"p.12–15"` |
| `summary` | 否 | 本节要点，3–5 条纯文本字符串 |
| `key_terms` | 否 | 术语表，元素为 `{en, cn, note?}`，`note` 是一句话释义 |
| `blocks` | 是 | 内容块列表，顺序即渲染顺序 |

## blocks[]

每个 block 必须有 `type`。只允许下面 10 种，不要发明新类型。

### text — 中文讲解（主力块）

```yaml
- type: text
  cn: |          # 必填，中文讲解，可含内联 HTML（<sub> <sup> <b> <i>）及 **加粗**、- 列表
    资本结构讨论的是公司用什么方式为资产融资。
  en: |          # 可选，英文原文，渲染成默认折叠的「英文原文」对照框
    Capital structure concerns how a firm finances its assets.
```

`cn` 用 `|` 块写法，空行分段，支持 `- ` / `* ` 无序列表、`1. ` 有序列表与 `**加粗**`。**没有对应英文原文时不要硬编 `en`。**

### key — 重点 / 考点高亮

```yaml
- type: key
  label: "重点"     # 可选，缺省「重点」，可写「考点」「易错」
  cn: |            # 必填
    MM 定理一：无摩擦市场下公司价值与资本结构无关。
```

只用于课件里明确强调、或老师口头点明要考的内容。不要滥标。

### note — 课件外补充

```yaml
- type: note
  cn: |            # 必填
    课件只列了三条假设，实务中还有代理成本，本讲不要求掌握。
```

**任何课件里没有的内容都必须用 `note` 包起来**，渲染时带「补充（课件外）」标签，与课件内容区分。

### formula — 公式

支持两种写法（二选一或同时提供，`latex` 优先，异常时回退 `html`）：

```yaml
# 简单公式可用纯 HTML：
- type: formula
  html: "V<sub>L</sub> = V<sub>U</sub> + T<sub>c</sub> · D"
  cn: "有杠杆公司价值 = 无杠杆价值 + 税盾现值"

# 复杂公式（分式、求和、根号、期望等）推荐写 latex，构建期自动转成浏览器原生 MathML：
- type: formula
  latex: 'r_E = r_U + (r_U - r_D)\frac{D}{E}'
  cn: "MM 定理二（无税）：权益成本随财务杠杆线性上升"
```

构建期直接把 `latex` 编译为原生 `<math>`（MathML），依然 **0 外部 JS/CSS 库、100% 离线可用**。注意单行 YAML 里写反斜杠请用单引号 `'...'` 或块文本 `|`。

### list — 列表

```yaml
- type: list
  ordered: false          # 可选，true 为有序列表 <ol>，缺省 false 为无序列表 <ul>
  items:                  # 必填，非空
    - "**无税收**：利息和股利都不产生税盾"
    - "无破产成本：违约本身不消耗公司价值"
```

### table — 表格

```yaml
- type: table
  caption: "MM 定理的三个前提"          # 可选
  headers: ["假设", "含义"]             # 必填，非空
  rows:                                 # 必填，每行列数必须与 headers 一致
    - ["无税收", "利息和股利都不产生税盾"]
    - [{cn: "无破产成本", en: "No bankruptcy costs"}, "违约本身不消耗公司价值"]
```

单元格可以是字符串，也可以是 `{cn, en, emph}`：`en` 渲染成单元格下方的灰色小字，`emph: true` 表示强调；两者均支持内联 HTML（如 `<sub>`、`<sup>`）与 `**加粗**`。

### image — 课件插图

```yaml
- type: image
  src: "images/f1-p07-2.png"    # 必填，用 extract_slides.py 产出的相对路径
  caption: "图：融资方式对比"     # 可选
  page: "p.7"                   # 可选，原课件页码
```

`src` 必须是 `outline.md` 里列出的真实路径，不要臆造文件名。`build_review.py` 默认将图片压缩并内联到单文件 HTML 中。

### tabs — 多情形切换

```yaml
- type: tabs
  tabs:                         # 必填，非空
    - label: "情形 A：全权益"
      blocks:
        - type: text
          cn: "..."
    - label: "情形 B：加杠杆"
      blocks:
        - type: text
          cn: "..."
```

用于同一概念下的并列情形/阶段对比。`blocks` 里可以嵌任意 block（支持嵌套 `tabs`，除 widget 外的嵌套深度建议 ≤ 2）。

### fold — 折叠详情

```yaml
- type: fold
  title: "税盾为什么按永续年金算"    # 必填
  blocks:                          # 必填，非空
    - type: text
      cn: "..."
```

用于「展开看推导/例外情况」这类可跳过的细节。**不要用它藏主要内容**。

### widget — 交互图表

```yaml
- type: widget
  kind: slider_chart        # 目前只支持 slider_chart
  title: "杠杆率与 WACC"     # 可选
  height: 280               # 可选，画布像素高
  sliders:                  # 可选，空列表 = 静态图表
    - { key: "de", label: "债务占比 D/V", min: 0, max: 0.75, step: 0.05, value: 0.4 }
  draw: |                   # 必填，JS 函数体，可用变量 g / s / W / H 和 WB.*
    var m = WB.axes(g, W, H, { x: [0, 1], y: [0, 0.25], xLabel: "D/V", yLabel: "回报率" });
    WB.line(g, [[0, 0.1], [1, 0.2]], m, {});
  caption: "示意：数值为演示用"   # 可选
```

详见 `references/widget-api.md`。**不确定怎么写就整块删掉**，没有 widget 不影响资料完整性。

## exercises[]

| 字段 | 必填 | 说明 |
|---|---|---|
| `id` | 否 | 锚点 id，缺省 `ex1` `ex2`…，不可重复 |
| `part` | 否 | 关联的 part id，用于在题目与知识点之间生成双向跳转链接 |
| `source` | 否 | 题目出处，如 `"习题集 Q3"` |
| `question` | 是 | 中文题干（支持内联 HTML 与 `**加粗**`） |
| `question_en` | 否 | 英文原题干 |
| `answer_source` | 是 | `given`（原文件自带答案）或 `generated`（AI 生成） |
| `answer` | 是 | 答案结论 |
| `solution` | 条件必填 | 解析步骤；当 `answer_source: generated` 时**必填** |
| `extra_blocks` | 否 | 答案区里的公式/表格/图，用标准 block 格式 |

`answer_source: generated` 时，答案区会自动打上「参考思路 · AI 生成」标签。

## 硬性约束（违反会直接校验失败）

- block 的 `type` 只能是上述 10 种
- `parts[].id`、`exercises[].id`、同一 widget 内的 `sliders[].key` 不能重复
- `sliders[]` 必须满足 `min < max`、`min <= value <= max`、`step > 0`
- `table` 每行列数必须等于 `headers` 长度
- `exercises[].answer_source` 为 `generated` 时必须填写 `solution`
- `exercises[].part` 必须指向真实存在的 part id
- 文本字段里禁止 `<script>` `<iframe>` `<style>`、内联事件属性（`onclick=` 等）、`javascript:`
- `widget.draw` 里禁止出现 `</script`，且需通过 JS 语法校验
- 缩进用空格，YAML 里不要用 Tab
