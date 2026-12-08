#!/usr/bin/env python3
"""
把结构化复习内容（YAML / 分片目录）套模板组装成单文件 HTML。

用法:
    python3 build_review.py <content.yaml|分片目录> <output.html> [--check-only] [--clean-work-dir DIR] [--external-images] [--quiet]
    python3 build_review.py meta.yaml p1.yaml p2.yaml exercises.yaml -o <output.html>

内容 YAML 的字段规范见 references/content-schema.md。
本脚本是唯一权威的渲染实现：内容侧只写 YAML，不写 HTML/CSS/JS 骨架。
"""
import argparse
import base64
import html as html_mod
import io
import json
import mimetypes
import re
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from latex_mathml import latex_to_mathml  # noqa: E402

TEMPLATE = SCRIPT_DIR.parent / "assets" / "template.html"

BLOCK_TYPES = {"text", "key", "note", "formula", "table", "image", "list", "tabs", "fold", "widget"}
FORBIDDEN = re.compile(r"<\s*(script|iframe|style|object|embed)\b|javascript\s*:|\son[a-z]+\s*=", re.I)
HEX_COLOR_RE = re.compile(r"""["']#[0-9a-fA-F]{3,8}\b""")
BOLD_RE = re.compile(r"(?<!\d)\*\*(?=\S)(.+?)(?<=\S)\*\*")
UL_LINE_RE = re.compile(r"^[-*]\s+(.+)$")
OL_LINE_RE = re.compile(r"^\d+[.)]\s+(.+)$")

errors: list[str] = []
warnings: list[str] = []


def err(path: str, msg: str) -> None:
    errors.append(f"{path}: {msg}")


def warn(path: str, msg: str) -> None:
    warnings.append(f"{path}: {msg}")


# ---------------------------------------------------------------- 工具

def esc(text) -> str:
    """仅用于属性值和标题等纯文本位置。"""
    if text is None:
        return ""
    return html_mod.escape(str(text), quote=True)


def inline_fmt(text: str) -> str:
    """支持 **加粗** 语法，同时跳过已有 HTML 标签内部。"""
    if "**" not in text:
        return text
    parts = re.split(r"(<[^>]+>)", text)
    for i in range(0, len(parts), 2):
        if "**" in parts[i]:
            parts[i] = BOLD_RE.sub(r"<b>\1</b>", parts[i])
    return "".join(parts)


def paras(text) -> str:
    """把纯文本/含内联 HTML 或轻量 Markdown 列表的文本转成块级 HTML。"""
    if text is None:
        return ""
    s = str(text).strip()
    if not s:
        return ""
    out = []
    for chunk in re.split(r"\n\s*\n", s):
        chunk = chunk.strip()
        if not chunk:
            continue
        if chunk.startswith("<") and re.match(r"^<(div|ul|ol|table|figure|details|p|math)\b", chunk):
            out.append(chunk)
            continue

        # 块内分组：允许在段落之后紧跟 - / * 无序列表或 1. 有序列表
        lines = chunk.splitlines()
        buf: list[str] = []
        mode: str | None = None  # "p" | "ul" | "ol"

        def flush():
            if not buf:
                return
            if mode == "ul":
                out.append("<ul>" + "".join(f"<li>{inline_fmt(x)}</li>" for x in buf) + "</ul>")
            elif mode == "ol":
                out.append("<ol>" + "".join(f"<li>{inline_fmt(x)}</li>" for x in buf) + "</ol>")
            else:
                out.append("<p>" + "<br>".join(inline_fmt(x) for x in buf) + "</p>")
            buf.clear()

        for raw_line in lines:
            stripped = raw_line.strip()
            m_ul = UL_LINE_RE.match(stripped)
            m_ol = OL_LINE_RE.match(stripped)
            if m_ul:
                if mode != "ul":
                    flush()
                    mode = "ul"
                buf.append(m_ul.group(1).strip())
            elif m_ol:
                if mode != "ol":
                    flush()
                    mode = "ol"
                buf.append(m_ol.group(1).strip())
            else:
                if mode != "p":
                    flush()
                    mode = "p"
                buf.append(raw_line)
        flush()
    return "".join(out)


def check_inline(path: str, value) -> None:
    if isinstance(value, str) and FORBIDDEN.search(value):
        err(path, "内容里出现了 script/iframe/style/内联事件属性或 javascript:，请删除")


def req(path: str, obj: dict, field: str):
    if not isinstance(obj, dict):
        err(path, f"应为字典，实际是 {type(obj).__name__}")
        return None
    v = obj.get(field)
    if v is None or (isinstance(v, str) and not v.strip()):
        err(path, f"缺少必填字段 `{field}`")
        return None
    return v


def opt_str(obj: dict, field: str, default=None):
    v = obj.get(field)
    if v is None:
        return default
    s = str(v).strip()
    return s if s else default


# ---------------------------------------------------------------- 多文件 / 目录加载

def _natural_key(path: Path) -> list:
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", path.name)]


def _merge_fragment(merged: dict, frag, src_label: str) -> None:
    if frag is None:
        return
    if isinstance(frag, dict):
        if "meta" in frag and isinstance(frag["meta"], dict):
            merged["meta"].update(frag["meta"])
        if "parts" in frag:
            if isinstance(frag["parts"], list):
                merged["parts"].extend(frag["parts"])
            else:
                err(src_label, "`parts` 应为列表")
        if "exercises" in frag:
            if isinstance(frag["exercises"], list):
                merged["exercises"].extend(frag["exercises"])
            else:
                err(src_label, "`exercises` 应为列表")
        if not any(k in frag for k in ("meta", "parts", "exercises")):
            # 单个 part 分片文件
            if "title_cn" in frag or "blocks" in frag:
                merged["parts"].append(frag)
            else:
                err(src_label, "无法识别的 YAML 分片结构")
        return
    if isinstance(frag, list):
        if not frag:
            return
        first = frag[0]
        if isinstance(first, dict) and "question" in first:
            merged["exercises"].extend(frag)
        else:
            merged["parts"].extend(frag)
        return
    err(src_label, f"YAML 顶层应为字典或列表，实际是 {type(frag).__name__}")


def load_content_sources(sources: list[Path]) -> tuple[dict, list[Path]]:
    """加载单个 YAML、多个分片 YAML 或目录（meta.yaml + parts/*.yaml + exercises.yaml）。"""
    merged: dict = {"meta": {}, "parts": [], "exercises": []}
    search_dirs: list[Path] = []

    def add_dir(d: Path):
        rd = d.resolve()
        if rd not in search_dirs:
            search_dirs.append(rd)

    def read_yaml_file(p: Path):
        add_dir(p.parent)
        try:
            frag = yaml.safe_load(p.read_text(encoding="utf-8"))
        except yaml.YAMLError as e:
            print(f"[FATAL] YAML 解析失败 ({p}): {e}", file=sys.stderr)
            sys.exit(2)
        _merge_fragment(merged, frag, p.name)

    for src in sources:
        if not src.exists():
            print(f"[FATAL] 找不到内容路径: {src}", file=sys.stderr)
            sys.exit(2)
        if src.is_dir():
            add_dir(src)
            add_dir(src.resolve().parent)
            for name in ("meta.yaml", "meta.yml"):
                if (src / name).is_file():
                    read_yaml_file(src / name)
                    break
            parts_dir = src / "parts"
            if parts_dir.is_dir():
                part_files = sorted(
                    [f for f in parts_dir.iterdir() if f.is_file() and f.suffix.lower() in (".yaml", ".yml")],
                    key=_natural_key,
                )
                for pf in part_files:
                    read_yaml_file(pf)
            else:
                part_files = sorted(
                    [f for f in src.iterdir() if f.is_file() and f.name.startswith("part")
                     and f.suffix.lower() in (".yaml", ".yml")],
                    key=_natural_key,
                )
                for pf in part_files:
                    read_yaml_file(pf)
            for name in ("exercises.yaml", "exercises.yml"):
                if (src / name).is_file():
                    read_yaml_file(src / name)
                    break
            ex_dir = src / "exercises"
            if ex_dir.is_dir():
                ex_files = sorted(
                    [f for f in ex_dir.iterdir() if f.is_file() and f.suffix.lower() in (".yaml", ".yml")],
                    key=_natural_key,
                )
                for ef in ex_files:
                    read_yaml_file(ef)
        else:
            if len(sources) == 1:
                add_dir(src.parent)
                try:
                    data = yaml.safe_load(src.read_text(encoding="utf-8"))
                except yaml.YAMLError as e:
                    print(f"[FATAL] YAML 解析失败: {e}", file=sys.stderr)
                    sys.exit(2)
                if not isinstance(data, dict):
                    print("[FATAL] 顶层应为字典，包含 meta / parts / exercises", file=sys.stderr)
                    sys.exit(2)
                return data, search_dirs
            read_yaml_file(src)
            add_dir(src.resolve().parent.parent)

    return merged, search_dirs


# ---------------------------------------------------------------- 图片内联与 JS 校验

def resolve_local_image(img_src: str, search_dirs: list[Path]) -> Path | None:
    for base in search_dirs:
        cand = base / img_src
        if cand.is_file():
            return cand
    return None


def image_to_data_uri(img_path: Path) -> str:
    """读取本地图片并用 Pillow 适当压缩后编码为 Base64 Data URI。"""
    raw = img_path.read_bytes()
    mime, _ = mimetypes.guess_type(img_path.name)
    mime = mime or "image/png"
    best_bytes = raw
    best_mime = mime

    if img_path.suffix.lower() != ".svg":
        try:
            from PIL import Image

            with Image.open(io.BytesIO(raw)) as im:
                im.load()
                if im.width > 1400:
                    new_h = max(1, int(im.height * 1400 / im.width))
                    resample = getattr(Image, "Resampling", Image).LANCZOS
                    im = im.resize((1400, new_h), resample)

                has_alpha = im.mode in ("RGBA", "LA") or (
                    im.mode == "P" and "transparency" in im.info
                )
                candidates: list[tuple[bytes, str]] = []

                png_buf = io.BytesIO()
                png_im = im.convert("RGBA") if has_alpha else im
                png_im.save(png_buf, format="PNG", optimize=True)
                candidates.append((png_buf.getvalue(), "image/png"))

                if not has_alpha:
                    jpg_buf = io.BytesIO()
                    im.convert("RGB").save(jpg_buf, format="JPEG", quality=82, optimize=True)
                    candidates.append((jpg_buf.getvalue(), "image/jpeg"))

                # 未缩放时保留原文件作为候选；已缩小时只从缩放后编码里选最小体积
                if im.width <= 1400 and len(raw) > 0:
                    with Image.open(io.BytesIO(raw)) as orig:
                        if orig.width <= 1400:
                            candidates.append((raw, mime))

                best_bytes, best_mime = min(candidates, key=lambda x: len(x[0]))
        except Exception:
            pass

    b64 = base64.b64encode(best_bytes).decode("ascii")
    return f"data:{best_mime};base64,{b64}"


def validate_widget_js_syntax(draw_items: list[tuple[str, str]]) -> None:
    """若系统有 node 或 osascript，批量校验 widget.draw 的 JS 语法。"""
    if not draw_items:
        return
    payload = json.dumps(draw_items, ensure_ascii=False)
    node_bin = shutil.which("node")
    if node_bin:
        js = (
            "const items = JSON.parse(process.argv[1]);"
            "const bad = [];"
            "for (const [p, code] of items) {"
            "  try { new Function('g', 's', 'W', 'H', code); }"
            "  catch (e) { bad.push([p, e.message]); }"
            "}"
            "process.stdout.write(JSON.stringify(bad));"
        )
        try:
            res = subprocess.run([node_bin, "-e", js, payload], capture_output=True, text=True, timeout=10)
            if res.returncode == 0 and res.stdout.strip():
                for p, msg in json.loads(res.stdout):
                    err(p, f"widget.draw JS 语法错误: {msg}")
            return
        except Exception:
            pass

    osa_bin = shutil.which("osascript")
    if osa_bin:
        js = (
            f"var items = {payload};"
            "var bad = [];"
            "for (var i = 0; i < items.length; i++) {"
            "  try { new Function('g', 's', 'W', 'H', items[i][1]); }"
            "  catch (e) { bad.push([items[i][0], e.message]); }"
            "}"
            "JSON.stringify(bad);"
        )
        try:
            res = subprocess.run([osa_bin, "-l", "JavaScript", "-e", js], capture_output=True, text=True, timeout=10)
            if res.returncode == 0 and res.stdout.strip():
                for p, msg in json.loads(res.stdout.strip()):
                    err(p, f"widget.draw JS 语法错误: {msg}")
        except Exception:
            pass


# ---------------------------------------------------------------- 渲染

class Renderer:
    def __init__(self, search_dirs: list[Path] | None = None, embed_images: bool = True, check_only: bool = False):
        self.widget_inits: list[str] = []
        self.widget_draws: list[tuple[str, str]] = []
        self.widget_count = 0
        self.block_count = 0
        self.tabs_count = 0
        self.images: list[str] = []
        self.search_dirs = search_dirs or []
        self.embed_images = embed_images
        self.check_only = check_only
        self.embedded_count = 0

    def block(self, b, path: str) -> str:
        if not isinstance(b, dict):
            err(path, f"block 应为字典，实际是 {type(b).__name__}")
            return ""
        t = b.get("type")
        if t not in BLOCK_TYPES:
            err(path, f"未知的 block type `{t}`，允许值: {sorted(BLOCK_TYPES)}")
            return ""
        self.block_count += 1
        fn = getattr(self, "b_" + t)
        return fn(b, path)

    def b_text(self, b, path):
        cn = req(path, b, "cn")
        en = opt_str(b, "en")
        check_inline(path + ".cn", cn)
        check_inline(path + ".en", en)
        h = f'<div class="block cn">{paras(cn)}</div>'
        if en:
            h += (f'<details class="en-box"><summary>英文原文</summary>'
                  f'<div class="en-body">{paras(en)}</div></details>')
        return h

    def b_key(self, b, path):
        cn = req(path, b, "cn")
        check_inline(path + ".cn", cn)
        label = opt_str(b, "label", "重点")
        return (f'<div class="block key-box"><span class="tag">{esc(label)}</span>'
                f'<div class="cn">{paras(cn)}</div></div>')

    def b_note(self, b, path):
        cn = req(path, b, "cn")
        check_inline(path + ".cn", cn)
        return ('<div class="block note-box"><span class="tag">补充（课件外）</span>'
                f'<div class="cn">{paras(cn)}</div></div>')

    def b_list(self, b, path):
        items = b.get("items")
        if not isinstance(items, list) or not items:
            err(path, "list 需要非空列表 `items`")
            return ""
        ordered = bool(b.get("ordered", False))
        tag = "ol" if ordered else "ul"
        lis = []
        for i, item in enumerate(items):
            if item is None:
                continue
            s = str(item).strip()
            if not s:
                continue
            check_inline(f"{path}.items[{i}]", s)
            lis.append(f"<li>{inline_fmt(s)}</li>")
        if not lis:
            err(path, "list 的 `items` 不能为空")
            return ""
        return f'<div class="block cn"><{tag}>{"".join(lis)}</{tag}></div>'

    def b_formula(self, b, path):
        latex = opt_str(b, "latex")
        html_f = opt_str(b, "html")
        if not latex and not html_f:
            err(path, "formula 需要 `latex` 或 `html` 字段")
            return ""
        rendered = ""
        if latex:
            check_inline(path + ".latex", latex)
            try:
                rendered = latex_to_mathml(latex)
            except Exception as e:
                if html_f:
                    warn(path, f"LaTeX 转 MathML 失败，已回退到 html：{e}")
                else:
                    err(path, f"LaTeX 转 MathML 失败：{e}")
        if not rendered and html_f:
            check_inline(path + ".html", html_f)
            rendered = html_f
        cn = opt_str(b, "cn")
        check_inline(path + ".cn", cn)
        cap = f'<div class="f-cn">{paras(cn)}</div>' if cn else ""
        return f'<div class="block formula"><div class="f-html">{rendered}</div>{cap}</div>'

    def b_table(self, b, path):
        headers = b.get("headers")
        rows = b.get("rows")
        if not isinstance(headers, list) or not headers:
            err(path, "table 需要非空列表 `headers`")
            return ""
        if not isinstance(rows, list) or not rows:
            err(path, "table 需要非空列表 `rows`")
            return ""
        n = len(headers)
        head = "".join(f"<th>{esc(h)}</th>" for h in headers)
        body = []
        for i, row in enumerate(rows):
            rp = f"{path}.rows[{i}]"
            if not isinstance(row, list):
                err(rp, "每行应为列表")
                continue
            if len(row) != n:
                err(rp, f"列数 {len(row)} 与 headers 的 {n} 列不一致")
            cells = []
            for j, cell in enumerate(row):
                if isinstance(cell, dict):
                    cn_raw = cell.get("cn")
                    cn = "" if cn_raw is None else str(cn_raw)
                    en_raw = cell.get("en")
                    en = "" if en_raw is None else str(en_raw)
                    check_inline(f"{rp}[{j}].cn", cn)
                    check_inline(f"{rp}[{j}].en", en)
                    cls = ' class="emph"' if cell.get("emph") else ""
                    inner = inline_fmt(cn) + (f'<span class="cell-en">{inline_fmt(en)}</span>' if en else "")
                    cells.append(f"<td{cls}>{inner}</td>")
                else:
                    cell_str = "" if cell is None else str(cell)
                    check_inline(f"{rp}[{j}]", cell_str)
                    cells.append(f"<td>{inline_fmt(cell_str)}</td>")
            body.append("<tr>" + "".join(cells) + "</tr>")
        cap = opt_str(b, "caption")
        cap_html = f"<caption>{esc(cap)}</caption>" if cap else ""
        return (f'<div class="block tbl-wrap"><table class="tbl">{cap_html}'
                f"<thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table></div>")

    def b_image(self, b, path):
        src = req(path, b, "src")
        if not src:
            return ""
        src_s = str(src)
        if src_s.startswith(("http://", "https://")):
            warn(path, "图片用了远程链接，离线环境下会失效，建议改用 images/ 下的本地文件")
        self.images.append(src_s)

        out_src = src_s
        if self.embed_images and not self.check_only and not src_s.startswith(("http://", "https://", "data:")):
            local_path = resolve_local_image(src_s, self.search_dirs)
            if local_path is not None:
                out_src = image_to_data_uri(local_path)
                self.embedded_count += 1

        cap = opt_str(b, "caption", "")
        pg = opt_str(b, "page")
        pg_html = f'<span class="fig-pg">{esc(pg)}</span>' if pg else ""
        cap_html = f"<figcaption>{esc(cap)}{pg_html}</figcaption>" if (cap or pg) else ""
        return (f'<figure class="block fig"><img src="{esc(out_src)}" alt="{esc(cap or "课件插图")}">'
                f'{cap_html}</figure>')

    def b_tabs(self, b, path):
        tabs = b.get("tabs")
        if not isinstance(tabs, list) or not tabs:
            err(path, "tabs 需要非空列表 `tabs`")
            return ""
        self.tabs_count += 1
        tid = f"tabs{self.tabs_count}"
        btns, panels = [], []
        for i, tab in enumerate(tabs):
            tp = f"{path}.tabs[{i}]"
            if not isinstance(tab, dict):
                err(tp, "每个 tab 应为字典")
                continue
            label = req(tp, tab, "label")
            blocks = tab.get("blocks")
            if not isinstance(blocks, list) or not blocks:
                err(tp, "tab 需要非空列表 `blocks`")
                continue
            inner = "".join(self.block(x, f"{tp}.blocks[{k}]") for k, x in enumerate(blocks))
            btns.append(f'<button type="button" class="tab-btn">{esc(label)}</button>')
            panels.append(f'<div class="tab-panel" data-label="{esc(label)}">{inner}</div>')
        return (f'<div class="block tabs" id="{tid}"><div class="tab-bar">{"".join(btns)}</div>'
                f'{"".join(panels)}</div>')

    def b_fold(self, b, path):
        title = req(path, b, "title")
        blocks = b.get("blocks")
        if not isinstance(blocks, list) or not blocks:
            err(path, "fold 需要非空列表 `blocks`")
            return ""
        inner = "".join(self.block(x, f"{path}.blocks[{k}]") for k, x in enumerate(blocks))
        return (f'<details class="fold"><summary>{esc(title)}</summary>'
                f'<div class="fold-body">{inner}</div></details>')

    def b_widget(self, b, path):
        kind = b.get("kind", "slider_chart")
        if kind != "slider_chart":
            err(path, f"未知的 widget kind `{kind}`，目前只支持 slider_chart")
            return ""
        draw = b.get("draw")
        if not isinstance(draw, str) or not draw.strip():
            err(path, "widget 需要 `draw`（JS 函数体字符串）")
            return ""
        if "</script" in draw.lower():
            err(path, "draw 里不能出现 </script")
            return ""
        if HEX_COLOR_RE.search(draw):
            warn(path, "widget.draw 中疑似硬编码了十六进制颜色，请改用 CSS 变量（如 var(--accent)）")

        sliders = b.get("sliders") or []
        if not isinstance(sliders, list):
            err(path, "`sliders` 应为列表")
            sliders = []
        clean = []
        seen_keys: set[str] = set()
        for i, s in enumerate(sliders):
            sp = f"{path}.sliders[{i}]"
            if not isinstance(s, dict):
                err(sp, "每个 slider 应为字典")
                continue
            for f in ("key", "label", "min", "max", "value"):
                if f not in s:
                    err(sp, f"slider 缺少字段 `{f}`")
            k = s.get("key")
            if isinstance(k, str):
                if k in seen_keys:
                    err(sp, f"重复的 slider key `{k}`")
                seen_keys.add(k)
            if all(f in s for f in ("min", "max", "value")):
                try:
                    mn = float(s["min"])
                    mx = float(s["max"])
                    val = float(s["value"])
                    if mn >= mx:
                        err(sp, "min 必须小于 max")
                    elif val < mn or val > mx:
                        err(sp, f"slider value ({val}) 必须在 [min={mn}, max={mx}] 之间")
                except (TypeError, ValueError):
                    err(sp, "min/max/value 必须是数字")
            if "step" in s and s["step"] is not None:
                try:
                    if float(s["step"]) <= 0:
                        err(sp, "slider step 必须大于 0")
                except (TypeError, ValueError):
                    err(sp, "slider step 必须是数字")
            clean.append(s)

        self.widget_count += 1
        wid = f"w{self.widget_count}"
        height = b.get("height", 280)
        try:
            height = int(height)
        except (TypeError, ValueError):
            err(path, "`height` 应为整数")
            height = 280
        title = opt_str(b, "title", "交互演示")
        caption = opt_str(b, "caption")
        body = str(draw).strip()
        self.widget_draws.append((path + ".draw", body))
        cfg = (
            'WB.sliderChart({el:"#%s-body",height:%d,sliders:%s,'
            'draw:function(g,s,W,H){%s}%s});'
            % (
                wid,
                height,
                _js_json(clean),
                "\n" + body + "\n",
                (",caption:%s" % _js_json(caption)) if caption else "",
            )
        )
        self.widget_inits.append(cfg)
        return (f'<div class="block widget" id="{wid}"><div class="widget-title">{esc(title)}</div>'
                f'<div class="widget-body" id="{wid}-body"></div></div>')

    def blocks(self, lst, path: str) -> str:
        if not isinstance(lst, list):
            err(path, "应为 block 列表")
            return ""
        return "".join(self.block(b, f"{path}[{i}]") for i, b in enumerate(lst))


def _js_json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def render_part(r: Renderer, p, idx: int, linked_exs: list[tuple[str, str]] | None = None) -> tuple[str, str, dict]:
    path = f"parts[{idx}]"
    if not isinstance(p, dict):
        err(path, "part 应为字典")
        return "", "", {}
    pid = opt_str(p, "id", f"p{idx + 1}")
    t_cn = req(path, p, "title_cn")
    t_en = req(path, p, "title_en")
    pages = opt_str(p, "pages")
    body = []

    summary = p.get("summary")
    if summary is not None:
        if not isinstance(summary, list) or not summary:
            err(path + ".summary", "应为非空列表")
        else:
            items = "".join(f"<li>{esc('' if s is None else s)}</li>" for s in summary)
            body.append(f'<div class="summary-box"><div class="summary-title">本节要点</div>'
                        f"<ol>{items}</ol></div>")

    terms = p.get("key_terms") or []
    if terms and not isinstance(terms, list):
        err(path + ".key_terms", "应为列表")
        terms = []
    clean_terms = []
    if terms:
        rows = []
        for i, t in enumerate(terms):
            tp = f"{path}.key_terms[{i}]"
            if not isinstance(t, dict):
                err(tp, "术语应为字典")
                continue
            en, cn = req(tp, t, "en"), req(tp, t, "cn")
            if not en or not cn:
                continue
            note = opt_str(t, "note", "")
            clean_terms.append({"en": en, "cn": cn, "note": note, "part": pid, "part_cn": t_cn})
            rows.append(f'<tr><td class="t-en">{esc(en)}</td><td class="t-cn">{esc(cn)}</td>'
                        f'<td class="t-note">{esc(note)}</td></tr>')
        if rows:
            body.append('<table class="term-table"><thead><tr><th>English</th><th>中文</th>'
                        f'<th>释义</th></tr></thead><tbody>{"".join(rows)}</tbody></table>')

    body.append(r.blocks(p.get("blocks"), path + ".blocks"))

    if linked_exs:
        ex_links = "".join(
            f'<a class="part-ex-link" href="#{esc(eid)}">{esc(elabel)}</a>'
            for eid, elabel in linked_exs
        )
        body.append(f'<div class="part-exs"><span class="part-exs-label">关联习题</span>{ex_links}</div>')

    pg_html = f'<span class="part-pg">{esc(pages)}</span>' if pages else ""
    html = (
        f'<section class="part" id="{esc(pid)}">'
        f'<div class="part-head"><span class="part-no">Part {idx + 1}</span>'
        f'<div class="part-titles"><h2>{esc(t_cn)}</h2>'
        f'<div class="part-en">{esc(t_en)}</div></div>{pg_html}'
        f'<button type="button" class="master-btn no-print" data-master-id="{esc(pid)}">待复习</button></div>'
        f'{"".join(body)}</section>'
    )
    nav = (f'<li><a href="#{esc(pid)}"><span class="nav-cn">{esc(t_cn)}</span>'
           f'<span class="nav-en">{esc(t_en)}'
           + (f'<span class="nav-pg">{esc(pages)}</span>' if pages else "")
           + "</span></a></li>")
    return html, nav, {"id": pid, "title_cn": t_cn, "terms": clean_terms}


def render_exercise(r: Renderer, e, idx: int, part_map: dict) -> tuple[str, str]:
    path = f"exercises[{idx}]"
    if not isinstance(e, dict):
        err(path, "习题应为字典")
        return "", ""
    eid = opt_str(e, "id", f"ex{idx + 1}")
    q = req(path, e, "question")
    q_en = opt_str(e, "question_en")
    ans = req(path, e, "answer")
    src_kind = e.get("answer_source", "given")
    if src_kind not in ("given", "generated"):
        err(path, "`answer_source` 只能是 given 或 generated")
        src_kind = "given"
    sol = opt_str(e, "solution")
    if src_kind == "generated" and not sol:
        err(path, "`answer_source` 为 generated 时必须提供 `solution` 推导步骤")
    source = opt_str(e, "source")
    part_ref = opt_str(e, "part")
    part_chip = ""
    if part_ref:
        if part_ref in part_map:
            part_chip = f'<a class="ex-part" href="#{esc(part_ref)}">{esc(part_map[part_ref])}</a>'
        else:
            err(path, f"`part` 指向了不存在的 part id `{part_ref}`")

    check_inline(path + ".question", q)
    check_inline(path + ".question_en", q_en)
    check_inline(path + ".answer", ans)
    check_inline(path + ".solution", sol)

    tag_cls = "ans-tag" + (" gen" if src_kind == "generated" else "")
    tag_txt = "参考思路 · AI 生成" if src_kind == "generated" else "答案"
    sol_html = (f'<div class="ans-sol cn"><div class="sol-label">解析</div>{paras(sol)}</div>'
                if sol else "")
    extra = r.blocks(e.get("extra_blocks"), path + ".extra_blocks") if e.get("extra_blocks") else ""

    html = (
        f'<section class="exercise" id="{esc(eid)}"><div class="ex-head">'
        f'<span class="ex-no">习题 {idx + 1}</span>'
        + (f'<span class="ex-src">{esc(source)}</span>' if source else "")
        + part_chip
        + f'<button type="button" class="master-btn no-print" data-master-id="{esc(eid)}">待复习</button>'
        + f'</div><div class="ex-q cn">{paras(q)}</div>'
        + (f'<div class="ex-q-en">{paras(q_en)}</div>' if q_en else "")
        + '<details class="ex-ans"><summary>查看答案与解析</summary><div class="ex-ans-body">'
        + f'<div class="ans-line"><span class="{tag_cls}">{tag_txt}</span>'
        + f'<div class="ans-text cn">{paras(ans)}</div></div>'
        + sol_html + extra
        + "</div></details></section>"
    )
    nav = (f'<li><a href="#{esc(eid)}"><span class="nav-cn">习题 {idx + 1}</span>'
           f'<span class="nav-en">{esc(source or "")}</span></a></li>')
    return html, nav


def render_glossary(terms: list[dict]) -> str:
    if not terms:
        return '<p class="gl-sub">本讲未提供术语表。</p>'
    seen: dict[str, tuple[str, str]] = {}
    rows = []
    for t in terms:
        key = t["en"].strip().lower()
        if key in seen:
            first_cn = seen[key][1]
            if first_cn != t["cn"].strip():
                warn("glossary", f"术语 `{t['en']}` 译名不一致：`{first_cn}` vs `{t['cn']}`")
            continue
        seen[key] = (t["en"].strip(), t["cn"].strip())
        rows.append(
            f'<tr><td class="t-en">{esc(t["en"])}</td><td class="t-cn">{esc(t["cn"])}</td>'
            f'<td class="t-note">{esc(t["note"])}</td>'
            f'<td class="t-note"><a class="gl-part-link" href="#{esc(t["part"])}">{esc(t["part_cn"])}</a></td></tr>'
        )
    return ('<table class="term-table"><thead><tr><th>English</th><th>中文</th><th>释义</th>'
            f'<th>所属知识点</th></tr></thead><tbody>{"".join(rows)}</tbody></table>')


# ---------------------------------------------------------------- 主流程

def _parse_cli_args(argv: list[str] | None = None):
    ap = argparse.ArgumentParser(description="YAML 复习内容 -> 单文件 HTML")
    ap.add_argument("inputs", nargs="+", help="内容 YAML 文件（可多个）或分片目录，末尾可接输出 HTML 路径")
    ap.add_argument("-o", "--output", help="输出 HTML 路径")
    ap.add_argument("--check-only", action="store_true", help="只校验不写文件")
    ap.add_argument("--clean-work-dir", help="生成单文件 HTML 成功后自动清理指定的临时工作目录")
    ap.add_argument("--quiet", action="store_true", help="只输出错误")
    grp = ap.add_mutually_exclusive_group()
    grp.add_argument("--embed-images", dest="embed_images", action="store_true", default=True,
                     help="将本地图片压缩并 Base64 内联到 HTML（默认开启）")
    grp.add_argument("--external-images", dest="embed_images", action="store_false",
                     help="保留相对路径引用 images/（不内联 Base64）")
    args = ap.parse_args(argv)

    raw_inputs = list(args.inputs)
    output = args.output
    if output is None and not args.check_only and len(raw_inputs) >= 2:
        last = raw_inputs[-1]
        if last.lower().endswith((".html", ".htm")) or (
            len(raw_inputs) == 2 and not last.lower().endswith((".yaml", ".yml")) and not Path(last).is_dir()
        ):
            output = raw_inputs.pop()
    return args, [Path(p) for p in raw_inputs], output


def main() -> int:
    errors.clear()
    warnings.clear()

    args, src_paths, output_arg = _parse_cli_args()
    data, search_dirs = load_content_sources(src_paths)

    out_dir = Path(output_arg).resolve().parent if output_arg else search_dirs[0]
    if out_dir not in search_dirs:
        search_dirs.append(out_dir)

    meta = data.get("meta") or {}
    if not isinstance(meta, dict):
        err("meta", "应为字典")
        meta = {}
    title_cn = req("meta", meta, "title_cn")
    title_en = req("meta", meta, "title_en")

    parts = data.get("parts")
    if not isinstance(parts, list) or not parts:
        err("parts", "至少需要一个知识点")
        parts = []

    exercises = data.get("exercises") or []
    if exercises and not isinstance(exercises, list):
        err("exercises", "应为列表")
        exercises = []

    # 预检查重复 ID，并建立知识点 <-> 习题双向索引
    seen_part_ids: dict[str, int] = {}
    part_map: dict[str, str] = {}
    for i, p in enumerate(parts):
        if not isinstance(p, dict):
            continue
        pid = opt_str(p, "id", f"p{i + 1}")
        if pid in seen_part_ids:
            err(f"parts[{i}]", f"重复的 part id `{pid}`（首次出现在 parts[{seen_part_ids[pid]}]）")
        else:
            seen_part_ids[pid] = i
        t_cn = opt_str(p, "title_cn", pid)
        part_map[pid] = t_cn

    seen_ex_ids: dict[str, int] = {}
    part_exercises: dict[str, list[tuple[str, str]]] = {}
    for i, e in enumerate(exercises):
        if not isinstance(e, dict):
            continue
        eid = opt_str(e, "id", f"ex{i + 1}")
        if eid in seen_ex_ids:
            err(f"exercises[{i}]", f"重复的 exercise id `{eid}`（首次出现在 exercises[{seen_ex_ids[eid]}]）")
        else:
            seen_ex_ids[eid] = i
        pref = opt_str(e, "part")
        if pref:
            src_label = opt_str(e, "source")
            label = f"习题 {i + 1}" + (f" · {src_label}" if src_label else "")
            part_exercises.setdefault(pref, []).append((eid, label))

    r = Renderer(search_dirs=search_dirs, embed_images=args.embed_images, check_only=args.check_only)
    part_html, nav_parts, all_terms = [], [], []
    for i, p in enumerate(parts):
        pid = opt_str(p, "id", f"p{i + 1}") if isinstance(p, dict) else f"p{i + 1}"
        h, n, info = render_part(r, p, i, linked_exs=part_exercises.get(pid))
        if info:
            all_terms.extend(info["terms"])
        part_html.append(h)
        nav_parts.append(n)

    ex_html, nav_ex = [], []
    for i, e in enumerate(exercises):
        h, n = render_exercise(r, e, i, part_map)
        ex_html.append(h)
        nav_ex.append(n)
    if not exercises:
        nav_ex.append('<li><a href="#no-ex"><span class="nav-cn">本讲无习题</span></a></li>')

    glossary_html = render_glossary(all_terms)

    # 校验 widget.draw JS 语法（如有 node 或 osascript）
    validate_widget_js_syntax(r.widget_draws)

    # 图片存在性检查
    for img in r.images:
        if img.startswith(("http://", "https://", "data:")):
            continue
        if resolve_local_image(img, search_dirs) is None:
            warn("image", f"找不到图片文件 {img}（已检索目录: {', '.join(str(d) for d in search_dirs)}）")

    if errors:
        print(f"[FAIL] 校验未通过，共 {len(errors)} 处：", file=sys.stderr)
        for e in errors:
            print("  - " + e, file=sys.stderr)
        if warnings:
            print(f"[WARN] 另有 {len(warnings)} 处提醒：", file=sys.stderr)
            for w in warnings:
                print("  - " + w, file=sys.stderr)
        return 1

    if args.check_only:
        if not args.quiet:
            print(f"[OK] 校验通过：{len(parts)} 个知识点 / {r.block_count} 个内容块 / "
                  f"{len(exercises)} 道习题 / {r.widget_count} 个交互组件 / "
                  f"{r.tabs_count} 组 tabs")
            for w in warnings:
                print("  [WARN] " + w)
        return 0

    if not output_arg:
        print("[FATAL] 需要提供输出路径（或使用 --check-only）", file=sys.stderr)
        return 2

    tpl = TEMPLATE.read_text(encoding="utf-8")
    chips = []
    for label, key in (("课程", "course"), ("来源", "source"), ("生成日期", "date")):
        v = opt_str(meta, key)
        if v:
            chips.append(f'<span class="chip">{label} · {esc(v)}</span>')
    chips.append(f'<span class="chip">{len(parts)} 个知识点</span>')
    if exercises:
        chips.append(f'<span class="chip">{len(exercises)} 道习题</span>')

    content = "".join(part_html)
    if ex_html:
        content += ('<h2 class="ex-section-title" id="no-ex">习题</h2>'
                    + "".join(ex_html))
    else:
        content += ('<h2 class="ex-section-title" id="no-ex">习题</h2>'
                    '<p class="gl-sub ex-empty">本讲未提供习题。</p>')

    widget_init = ""
    if r.widget_inits:
        widget_init = "\n".join(f"<script>\n{init}\n</script>" for init in r.widget_inits)

    repl = {
        "<!--WB:TITLE-->": esc(f"{title_cn} · 复习资料") if title_cn else "复习资料",
        "<!--WB:BRAND_TITLE-->": esc(title_cn or ""),
        "<!--WB:BRAND_SUB-->": esc(title_en or ""),
        "<!--WB:NAV_PARTS-->": "".join(nav_parts),
        "<!--WB:NAV_EX-->": "".join(nav_ex),
        "<!--WB:HEAD_TITLE-->": esc(title_cn or ""),
        "<!--WB:HEAD_EN-->": esc(title_en or ""),
        "<!--WB:HEAD_META-->": "".join(chips),
        "<!--WB:CONTENT-->": content,
        "<!--WB:GLOSSARY-->": glossary_html,
        "<!--WB:WIDGET_INIT-->": widget_init,
    }
    pattern = re.compile("|".join(re.escape(k) for k in repl))
    out = pattern.sub(lambda m: repl[m.group(0)], tpl)
    left = re.findall(r"<!--WB:[A-Z_]+-->", out)
    if left:
        print(f"[FATAL] 模板占位符未被替换: {set(left)}", file=sys.stderr)
        return 2

    out_path = Path(output_arg)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(out, encoding="utf-8")

    cleaned_dir = None
    if args.clean_work_dir:
        work_dir = Path(args.clean_work_dir).resolve()
        out_resolved = out_path.resolve()
        if not args.embed_images:
            warn("cleanup", "当前启用了 --external-images，已跳过清理临时工作目录以免破坏外链图片")
        elif not work_dir.is_dir():
            warn("cleanup", f"找不到待清理目录：{work_dir}")
        elif work_dir in (Path("/"), Path.home().resolve()) or work_dir == out_resolved.parent or work_dir in out_resolved.parents:
            warn("cleanup", f"为防止误删输出文件或上级目录，已拒绝清理：{work_dir}")
        elif not ((work_dir / "_extract").is_dir() or work_dir.name.startswith("lecture-review-")):
            warn("cleanup", f"目录未包含 _extract 且非 lecture-review-* 临时目录，已跳过清理：{work_dir}")
        else:
            shutil.rmtree(work_dir)
            cleaned_dir = work_dir

    if not args.quiet:
        embed_note = f" / 内联图片 {r.embedded_count} 张" if args.embed_images else " / 外链图片模式"
        print(f"[OK] 已生成 {out_path}  ({out_path.stat().st_size / 1024:.1f} KB)")
        print(f"     知识点 {len(parts)} / 内容块 {r.block_count} / 习题 {len(exercises)} / "
              f"交互组件 {r.widget_count} / tabs {r.tabs_count} / 术语 {len({t['en'].lower() for t in all_terms})}{embed_note}")
        if cleaned_dir:
            print(f"     已清理临时目录: {cleaned_dir}")
        for w in warnings:
            print("  [WARN] " + w)
    return 0


if __name__ == "__main__":
    sys.exit(main())
