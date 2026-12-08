# 交互组件 API（WB）

页面只允许通过模板内置的 `WB` 对象画图。**不引入任何外部库，不写自己的 DOM 操作，不改全局样式。**
`WB.sliderChart` 在渲染失败时会在画布中央显示错误文字，不会让整页崩掉。

## 入口：slider_chart

`draw` 是一个 JS 函数体，可用变量：

| 变量 | 含义 |
|---|---|
| `g` | 已清空的 SVG 根节点，所有图形都挂到它下面 |
| `s` | 滑块状态对象，`s.<key>` 就是对应滑块的当前数值（Number） |
| `W` `H` | 画布宽高（viewBox 尺寸，W 固定 640） |

每次滑块变动，`draw` 会被重新调用一次，`g` 会被清空。所以 `draw` 必须是**无状态**的：只根据 `s` 画，不要往 `g` 之外存东西。

## WB.axes(g, W, H, opt) → m

建立坐标系并画坐标轴，返回映射对象 `m`。

```js
var m = WB.axes(g, W, H, {
  x: [0, 10],          // x 轴数据范围
  y: [0, 100],         // y 轴数据范围
  xLabel: "数量 Q",
  yLabel: "价格 P",
  ticks: 4             // 可选，刻度分段数，缺省 4
});
```

返回的 `m` 传给下面所有绘图函数：

| 方法 | 作用 |
|---|---|
| `m.sx(v)` | 数据值 → x 像素 |
| `m.sy(v)` | 数据值 → y 像素 |

## 绘图函数

所有函数签名都是 `(g, 数据..., m, 选项)`，`m` 必须是 `WB.axes` 的返回值。

```js
WB.line(g, [[0,0],[5,40],[10,20]], m, { stroke: "var(--accent)", width: 2, dash: "5 4" });
WB.dot(g, 5, 40, m, { fill: "var(--key)", r: 4.5 });
WB.label(g, 5, 40, "均衡点 E", m, { dx: 8, dy: -8, size: 12, fill: "var(--text)" });
WB.area(g, [[0,0],[5,40],[10,0]], m, { fill: "var(--accent-soft)", base: 0 });
```

| 函数 | 说明 |
|---|---|
| `WB.line` | 折线/曲线，`pts` 是 `[[x,y],...]`；`dash` 做虚线 |
| `WB.dot` | 圆点，标出均衡点、当前取值等 |
| `WB.label` | 文字标注，`dx`/`dy` 是相对锚点的像素偏移 |
| `WB.area` | 填充区域，`base` 是基线 y 值（缺省 0） |

需要别的图元时用 `WB.svgEl(name, attrs, parent)`，例如：

```js
WB.svgEl("rect", { x: m.sx(2), y: m.sy(30), width: 40, height: 60, fill: "var(--accent-soft)" }, g);
```

## 颜色只能用 CSS 变量

**禁止写死十六进制颜色**，否则深色模式下会看不清。可用变量：

| 变量 | 用途 |
|---|---|
| `var(--accent)` | 主色，第一条曲线 |
| `var(--key)` | 强调色，均衡点、关键标注 |
| `var(--note)` | 第二条曲线、对比项 |
| `var(--text)` `var(--muted)` | 文字、辅助线 |
| `var(--accent-soft)` | 填充区域 |
| `var(--panel)` `var(--border)` | 描边、背景 |

多条曲线时按 `--accent` → `--note` → `--key` → `--muted` 的顺序取色。

## sliders 配置

```yaml
sliders:
  - { key: "r", label: "利率 r", min: 0, max: 20, step: 0.5, value: 8, unit: "%" }
```

| 字段 | 必填 | 说明 |
|---|---|---|
| `key` | 是 | 在 `draw` 里通过 `s.<key>` 读取 |
| `label` | 是 | 滑块左侧标签 |
| `min` `max` `value` | 是 | 数字，且 `min < max` |
| `step` | 否 | 步长，缺省 1（须 `> 0`） |
| `unit` | 否 | 数值后缀（原样拼接在数字后，如用 `"%"` 请将数值设为 `0–100` 并在 `draw` 里除以 100） |

`sliders: []` 或省略 `sliders` 时就是静态图表，用法完全一样。

## 完整范例

```yaml
- type: widget
  kind: slider_chart
  title: "需求价格弹性与总收益"
  height: 280
  sliders:
    - { key: "el", label: "弹性绝对值 |e|", min: 0.2, max: 3, step: 0.1, value: 1.5 }
  draw: |
    var m = WB.axes(g, W, H, { x: [0, 10], y: [0, 100], xLabel: "数量 Q", yLabel: "价格 P" });
    var a = 100, b = 10;
    var pts = [];
    for (var q = 0; q <= 10; q += 0.5) { pts.push([q, a - b * q]); }
    WB.line(g, pts, m, { stroke: "var(--accent)", width: 2 });
    var q0 = 5, p0 = a - b * q0;
    var tr = q0 * p0;
    WB.dot(g, q0, p0, m, {});
    WB.label(g, q0, p0, "TR = " + Math.round(tr), m, { dx: 10, dy: -10 });
    WB.label(g, 7, 20, "|e| = " + s.el, m, { dx: 0, dy: 0, fill: "var(--muted)" });
  caption: "示意：数值为演示用，非课件精确数据。"
```

## 禁止事项

- 不引用外部脚本、字体、图片 CDN
- 不在 `draw` 里操作 `g` 以外的 DOM 节点
- 不在 `draw` 里保存跨次调用的状态
- 不写 `</script>`
- 不做动画循环（`requestAnimationFrame` / `setInterval`）
- 数据量不要超过几百个点，`draw` 每次滑块变动都会重跑
