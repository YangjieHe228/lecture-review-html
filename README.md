# lecture-review-html

一个将课程课件（PDF / PPTX / Markdown / TXT）与习题集整理为**真正单文件、可离线打开、中英对照** HTML 复习资料的 Agent Skill。

> 核心设计：**内容与表现彻底解耦**——AI 只需产出结构化 YAML，样式、导航、搜索、折叠、主题切换、公式渲染与交互图表全部由模板和构建脚本保证。

## 特性一览

- **纯单文件离线交付**：默认自动压缩本地图片并 Base64 内联，复杂公式在构建期直接转为原生 MathML（不依赖任何外部 CDN 或 JS 库），单个 `.html` 文件可随处打开、分享与打印。
- **高效复习交互**：
  - 左侧固定目录与滚动高亮（联动搜索与打卡状态）
  - 关键词实时搜索（自动展开命中的折叠区并过滤术语总表）
  - 知识点 ↔ 习题 ↔ 术语总表双向跳转
  - 「展开全部答案」与「显示英文原文」独立开关
  - 本地复习打卡与「只看未掌握」筛选
  - 图片点击 Lightbox 放大、深浅色主题切换、打印自动展开折叠块
  - 嵌套 `tabs` 切换与参数滑块联动 SVG 交互图表
- **稳健课件提取**：
  - 支持多文件输入，默认输出到隔离的 `/tmp/lecture-review-*` 临时目录，不污染课程目录
  - PPTX 递归展开组合图形（GROUP），提取表格、备注页、原生图表摘要与 SmartArt 文本
  - 两遍统计自动过滤高频装饰图 / 校徽 Logo、过小图与极端长宽比图
  - PDF 矢量绘图页 / 纯图页自动检测，支持 `pymupdf` 或 `pdftoppm` 整页渲染兜底
- **严格静态校验**：`--check-only` 检查 schema 字段、表格列数、重复 ID、滑块范围、无原答案习题推导完整性、术语译名一致性与 `widget.draw` JS 语法；支持多 YAML 分片目录自动合并。

## 安装方式

### 方式一：通过 Skills CLI 安装

```bash
npx skills add YangjieHe228/lecture-review-html
```

### 方式二：手动克隆到全局 Skills 目录

```bash
git clone https://github.com/YangjieHe228/lecture-review-html.git ~/.agents/skills/lecture-review-html
```

### Python 依赖

```bash
pip3 install pypdf python-pptx pyyaml pillow
```

可选依赖：
- `pymupdf`（或系统命令 `pdftoppm`）：用于 PDF 矢量页整页渲染兜底
- `latex2mathml`：增强复杂 LaTeX → MathML 转换（未安装时自动回退至内置 [scripts/latex_mathml.py](./scripts/latex_mathml.py)）

## 使用方法

安装后，在支持 Agent Skills 的 AI 工具中直接提出需求即可触发，例如：

- 「把这讲 slide 整理成复习资料」
- 「把这几页 lecture 做成中英对照的复习 HTML」
- 「课件 + 习题集生成一份单文件复习笔记」

### 命令行单独运行脚本

```bash
# 1. 提取课件文本与图片到临时目录
python3 scripts/extract_slides.py lecture.pdf [--render-pages auto|always|never]

# 2. 校验内容 YAML（支持单文件或分片目录）
python3 scripts/build_review.py assets/example_content.yaml --check-only

# 3. 组装单文件 HTML（构建成功后自动清理临时目录）
python3 scripts/build_review.py <WORK_DIR>/content/ ./lecture-review.html --clean-work-dir <WORK_DIR>
```

## 目录结构

```text
lecture-review-html/
├── SKILL.md                      # Skill 规范与完整工作流（v1.2）
├── README.md                     # 项目说明
├── assets/
│   ├── template.html             # 单文件 HTML 模板（内置样式与全部交互逻辑）
│   └── example_content.yaml      # 内容 YAML 示例
├── references/
│   ├── content-schema.md         # YAML 字段规范
│   ├── content-rules.md          # 知识点拆分、中英对照与习题撰写规则
│   └── widget-api.md             # 交互式 SVG 图表绘制 API
└── scripts/
    ├── extract_slides.py         # 课件文本与图片提取脚本
    ├── build_review.py           # YAML 校验与单文件 HTML 构建脚本
    └── latex_mathml.py           # 内置轻量 LaTeX → MathML 转换器
```

完整工作流、字段说明与更新记录请参见 [SKILL.md](./SKILL.md)。
