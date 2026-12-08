#!/usr/bin/env python3
"""
从课件（PDF / PPTX / Markdown / 纯文本）提取逐页文本大纲和内嵌图片。

用法:
    python3 extract_slides.py <输入文件...> [--out DIR] [--min-size 120] [--render-pages auto|always|never]

产出（默认输出到系统临时目录，如 /tmp/lecture-review-<课件名>-<hash>/，不污染课程目录）:
    <工作目录>/_extract/outline.md     逐页文本 + 该页图片清单（供整理知识点用）
    <工作目录>/_extract/manifest.json  机器可读的页码/图片映射
    <工作目录>/images/                 抽取出的图片，命名 f<文件序号>-p<页码>-<序号>.<ext>

只做机械提取，不做任何总结或改写。
"""
import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

try:
    from PIL import Image
except ImportError:
    print("[FATAL] 需要 Pillow：pip3 install pillow", file=sys.stderr)
    sys.exit(2)


def inspect_image(data: bytes, min_size: int) -> tuple[str, Image.Image, str] | None:
    """校验图片尺寸与长宽比；返回 (sha1, PIL.Image, ext) 或 None。"""
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception:
        return None
    w, h = im.size
    if w < min_size or h < min_size:
        return None
    ratio = w / h if h else 0
    if ratio > 8 or ratio < 0.125:
        return None
    digest = hashlib.sha1(data).hexdigest()
    ext = "jpg" if im.format == "JPEG" else "png"
    if im.mode in ("P", "CMYK", "LA"):
        im = im.convert("RGB") if ext == "jpg" else im.convert("RGBA")
    return digest, im, ext


def finalize_pages_images(
    raw_pages: list[dict],
    img_dir: Path,
    src_tag: str,
    src_name: str,
) -> list[dict]:
    """
    两遍过滤并落盘图片：
    1. 统计每个哈希出现的页数；凡是在 >=3 页或（总页数>=3 时）>=2 页且超过 30% 页面出现的图，
       判定为校徽/页眉/背景装饰图，整批丢弃（包括第 1 页）。
    2. 其余重复图仅保留首次出现。
    """
    total_pages = len(raw_pages)
    digest_pages: dict[str, set[int]] = defaultdict(set)
    for p in raw_pages:
        for item in p.pop("_raw_images", []):
            digest_pages[item[0]].add(p["page"])
            p.setdefault("_candidates", []).append(item)

    template_digests = set()
    for digest, page_set in digest_pages.items():
        cnt = len(page_set)
        if cnt >= 3 or (total_pages >= 3 and cnt >= 2 and cnt / total_pages > 0.30):
            template_digests.add(digest)

    if template_digests:
        print(
            f"[INFO] {src_name}: 已过滤 {len(template_digests)} 种高频重复装饰图/Logo",
            file=sys.stderr,
        )

    seen_saved: set[str] = set()
    for p in raw_pages:
        candidates = p.pop("_candidates", [])
        images: list[str] = list(p.get("images", []))
        idx = len(images)
        for digest, im, ext in candidates:
            if digest in template_digests or digest in seen_saved:
                continue
            seen_saved.add(digest)
            idx += 1
            name = f"{src_tag}p{p['page']:02d}-{idx}.{ext}"
            path = img_dir / name
            try:
                im.save(path)
                images.append(f"images/{name}")
            except Exception as e:
                print(f"[WARN] {src_name} p.{p['page']} 图片保存失败 ({name}): {e}", file=sys.stderr)
        p["images"] = images
    return raw_pages


def _inspect_pdf_vectors(page, reader) -> tuple[int, int]:
    """统计 PDF 单页中的矢量绘图指令数和 Form XObject 数量，用于判断是否含矢量图表。"""
    vector_ops = 0
    form_xobjects = 0
    try:
        resources = page.get("/Resources") or {}
        if hasattr(resources, "get_object"):
            resources = resources.get_object()
        xobjs = resources.get("/XObject") if hasattr(resources, "get") else None
        if xobjs:
            if hasattr(xobjs, "get_object"):
                xobjs = xobjs.get_object()
            if hasattr(xobjs, "values"):
                for v in xobjs.values():
                    obj = v.get_object() if hasattr(v, "get_object") else v
                    if hasattr(obj, "get") and obj.get("/Subtype") == "/Form":
                        form_xobjects += 1
    except Exception:
        pass

    try:
        from pypdf.generic import ContentStream

        contents = page.get_contents()
        if contents is not None:
            cs = ContentStream(contents, reader)
            draw_ops = {b"m", b"l", b"c", b"v", b"y", b"re"}
            for _, op in cs.operations:
                if op in draw_ops:
                    vector_ops += 1
    except Exception:
        pass
    return vector_ops, form_xobjects


def _render_pdf_pages(pdf_path: Path, page_nums: list[int], img_dir: Path, src_tag: str) -> dict[int, str]:
    """尝试用 PyMuPDF (fitz) 或 pdftoppm 整页渲染指定页码，返回 {page_num: rel_path}。"""
    if not page_nums:
        return {}
    rendered: dict[int, str] = {}

    # 优先使用 PyMuPDF
    try:
        import fitz  # type: ignore

        doc = fitz.open(str(pdf_path))
        try:
            for pno in page_nums:
                if 1 <= pno <= len(doc):
                    pix = doc[pno - 1].get_pixmap(dpi=150)
                    name = f"{src_tag}p{pno:02d}-page.png"
                    pix.save(str(img_dir / name))
                    rendered[pno] = f"images/{name}"
        finally:
            doc.close()
        return rendered
    except ImportError:
        pass
    except Exception as e:
        print(f"[WARN] {pdf_path.name} PyMuPDF 渲染失败，尝试 pdftoppm: {e}", file=sys.stderr)

    # 兜底尝试 pdftoppm
    pdftoppm = shutil.which("pdftoppm")
    if pdftoppm:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            for pno in page_nums:
                prefix = tmp_dir / f"pg_{pno}"
                try:
                    res = subprocess.run(
                        [pdftoppm, "-png", "-r", "150", "-f", str(pno), "-l", str(pno),
                         "-singlefile", str(pdf_path), str(prefix)],
                        capture_output=True,
                        text=True,
                        timeout=30,
                    )
                    out_png = Path(f"{prefix}.png")
                    if res.returncode == 0 and out_png.exists():
                        name = f"{src_tag}p{pno:02d}-page.png"
                        shutil.move(str(out_png), str(img_dir / name))
                        rendered[pno] = f"images/{name}"
                except Exception as e:
                    print(f"[WARN] {pdf_path.name} p.{pno} pdftoppm 渲染失败: {e}", file=sys.stderr)
    return rendered


def extract_pdf(
    path: Path,
    img_dir: Path,
    min_size: int,
    src_tag: str,
    render_mode: str = "auto",
) -> list[dict]:
    try:
        from pypdf import PdfReader
    except ImportError:
        print("[FATAL] 需要 pypdf：pip3 install pypdf", file=sys.stderr)
        sys.exit(2)

    reader = PdfReader(str(path))
    raw_pages: list[dict] = []
    pages_to_render: list[int] = []

    for i, page in enumerate(reader.pages, start=1):
        try:
            text = (page.extract_text() or "").strip()
        except Exception as e:
            text = f"[文本提取失败: {e}]"
            print(f"[WARN] {path.name} p.{i} 文本提取失败: {e}", file=sys.stderr)

        raw_images = []
        try:
            for img in page.images:
                inspected = inspect_image(img.data, min_size)
                if inspected:
                    raw_images.append(inspected)
        except Exception as e:
            print(f"[WARN] {path.name} p.{i} 图片提取失败: {e}", file=sys.stderr)

        vector_ops, form_xobjs = _inspect_pdf_vectors(page, reader)
        has_vector_or_sparse = (not raw_images) and (
            vector_ops >= 15 or form_xobjs >= 1 or len(text) < 80
        )
        if render_mode == "always" or (render_mode == "auto" and has_vector_or_sparse):
            pages_to_render.append(i)

        raw_pages.append({
            "page": i,
            "text": text,
            "images": [],
            "_raw_images": raw_images,
            "_vector_suspect": has_vector_or_sparse,
        })

    pages = finalize_pages_images(raw_pages, img_dir, src_tag, path.name)

    if render_mode != "never":
        # 如果第一遍过滤把整页装饰图也去掉了，在 auto 模式下也检查是否无图且含矢量
        if render_mode == "auto":
            for p in pages:
                if not p["images"] and p.get("_vector_suspect") and p["page"] not in pages_to_render:
                    pages_to_render.append(p["page"])
        rendered_map = _render_pdf_pages(path, sorted(set(pages_to_render)), img_dir, src_tag)
        for p in pages:
            rel = rendered_map.get(p["page"])
            if rel:
                p["images"].append(rel)
                p["rendered_page"] = True
            elif p.get("_vector_suspect") and not p["images"]:
                p["vector_hint"] = True
            p.pop("_vector_suspect", None)
    else:
        for p in pages:
            if p.get("_vector_suspect") and not p["images"]:
                p["vector_hint"] = True
            p.pop("_vector_suspect", None)

    return pages


def _summarize_pptx_chart(shape) -> str:
    """提取 PPTX 原生图表标题与系列摘要。"""
    try:
        chart = shape.chart
        title = ""
        if getattr(chart, "has_title", False) and chart.has_title:
            title = chart.chart_title.text_frame.text.strip().replace("\n", " ")
        series_parts = []
        for s in list(chart.series)[:4]:
            sname = (s.name or "").strip()
            vals = []
            try:
                vals = [str(round(v, 4) if isinstance(v, float) else v) for v in list(s.values)[:5] if v is not None]
            except Exception:
                pass
            if sname and vals:
                series_parts.append(f"{sname}=[{', '.join(vals)}]")
            elif sname:
                series_parts.append(sname)
        summary = "；".join(p for p in (title, ", ".join(series_parts)) if p)
        return f"[原生图表: {summary}]" if summary else "[原生图表]"
    except Exception as e:
        print(f"[WARN] 原生图表摘要提取失败: {e}", file=sys.stderr)
        return "[原生图表]"


def _extract_smartart_texts(shape) -> str:
    """尝试从 SmartArt / 图示 XML 中提取文本节点。"""
    try:
        texts = []
        for el in shape._element.iter():
            tag = el.tag.rsplit("}", 1)[-1]
            if tag == "t" and el.text and el.text.strip():
                texts.append(el.text.strip())
        return " / ".join(texts) if texts else ""
    except Exception:
        return ""


def _walk_pptx_shapes(shapes, page_num: int, min_size: int, texts: list, tables: list,
                      charts: list, raw_images: list, MSO_SHAPE_TYPE, src_name: str) -> None:
    """递归遍历 PPTX 形状（含 GROUP 组合图形）。"""
    igx_type = getattr(MSO_SHAPE_TYPE, "IGX_GRAPHIC", None)
    for shape in shapes:
        # 1. 组合图形（GROUP）递归展开
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP or (
            getattr(shape, "shapes", None) is not None and shape.shape_type != MSO_SHAPE_TYPE.PICTURE
        ):
            try:
                _walk_pptx_shapes(
                    shape.shapes, page_num, min_size, texts, tables,
                    charts, raw_images, MSO_SHAPE_TYPE, src_name,
                )
            except Exception as e:
                print(f"[WARN] {src_name} p.{page_num} 组合图形展开失败: {e}", file=sys.stderr)
            continue

        # 2. 图片
        if shape.shape_type == MSO_SHAPE_TYPE.PICTURE or getattr(shape, "image", None) is not None:
            try:
                inspected = inspect_image(shape.image.blob, min_size)
                if inspected:
                    raw_images.append(inspected)
            except Exception as e:
                print(f"[WARN] {src_name} p.{page_num} 图片读取失败: {e}", file=sys.stderr)
            continue

        # 3. 表格
        if getattr(shape, "has_table", False) and shape.has_table:
            try:
                for row in shape.table.rows:
                    tables.append(" | ".join(c.text.strip().replace("\n", " ") for c in row.cells))
            except Exception as e:
                print(f"[WARN] {src_name} p.{page_num} 表格读取失败: {e}", file=sys.stderr)
            continue

        # 4. 原生图表
        if getattr(shape, "has_chart", False) and shape.has_chart:
            charts.append(_summarize_pptx_chart(shape))
            continue

        # 5. SmartArt / 图示
        if igx_type is not None and shape.shape_type == igx_type:
            sa_text = _extract_smartart_texts(shape)
            charts.append(f"[SmartArt 图示: {sa_text}]" if sa_text else "[SmartArt 图示]")
            continue

        # 6. 文本框
        if getattr(shape, "has_text_frame", False) and shape.has_text_frame:
            t = shape.text_frame.text.strip()
            if t:
                texts.append(t)


def extract_pptx(path: Path, img_dir: Path, min_size: int, src_tag: str) -> list[dict]:
    try:
        from pptx import Presentation
        from pptx.enum.shapes import MSO_SHAPE_TYPE
    except ImportError:
        print("[FATAL] 需要 python-pptx：pip3 install python-pptx", file=sys.stderr)
        sys.exit(2)

    prs = Presentation(str(path))
    raw_pages: list[dict] = []
    for i, slide in enumerate(prs.slides, start=1):
        texts, tables, charts, raw_images = [], [], [], []
        _walk_pptx_shapes(
            slide.shapes, i, min_size, texts, tables, charts,
            raw_images, MSO_SHAPE_TYPE, path.name,
        )
        # 备注页常含讲解要点，一并提取
        notes = ""
        try:
            if slide.has_notes_slide:
                notes = slide.notes_slide.notes_text_frame.text.strip()
        except Exception as e:
            print(f"[WARN] {path.name} p.{i} 备注读取失败: {e}", file=sys.stderr)
        body = "\n".join(texts)
        if charts:
            body += ("\n" if body else "") + "\n".join(charts)
        if tables:
            body += ("\n" if body else "") + "[表格]\n" + "\n".join(tables)
        if notes:
            body += ("\n" if body else "") + "[备注]\n" + notes
        raw_pages.append({"page": i, "text": body.strip(), "images": [], "_raw_images": raw_images})

    return finalize_pages_images(raw_pages, img_dir, src_tag, path.name)


def extract_text(path: Path) -> list[dict]:
    raw = path.read_text(encoding="utf-8", errors="replace")
    chunks = [c.strip() for c in raw.split("\n\n") if c.strip()]
    return [{"page": i, "text": c, "images": []} for i, c in enumerate(chunks, start=1)]


def _default_work_dir(inputs: list[Path]) -> Path:
    """生成独立的临时提取目录，避免污染原课件目录或多讲之间互相覆盖。"""
    posix_tmp = Path("/tmp")
    if os.name == "posix" and posix_tmp.is_dir() and os.access(posix_tmp, os.W_OK):
        base = posix_tmp
    else:
        base = Path(tempfile.gettempdir())
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", inputs[0].stem).strip("-") or "lecture"
    sig = hashlib.sha1("\n".join(str(p) for p in inputs).encode("utf-8")).hexdigest()[:8]
    return base / f"lecture-review-{stem}-{sig}"


def main() -> int:
    ap = argparse.ArgumentParser(description="提取课件文本与图片")
    ap.add_argument("inputs", nargs="+", help="PDF / PPTX / MD / TXT 文件")
    ap.add_argument("--out", help="临时工作目录（默认 /tmp/lecture-review-<课件名>-<hash>）")
    ap.add_argument("--min-size", type=int, default=120, help="丢弃短边小于该像素的图片")
    ap.add_argument(
        "--render-pages",
        choices=("auto", "always", "never"),
        default="auto",
        help="PDF 整页渲染兜底策略（auto: 无位图且含矢量/少文本时渲染；需要 pymupdf 或 pdftoppm）",
    )
    args = ap.parse_args()

    inputs = [Path(p).resolve() for p in args.inputs]
    missing = [p for p in inputs if not p.exists()]
    if missing:
        for p in missing:
            print(f"[FATAL] 找不到文件: {p}", file=sys.stderr)
        return 2

    out_dir = Path(args.out).resolve() if args.out else _default_work_dir(inputs)
    img_dir = out_dir / "images"
    ext_dir = out_dir / "_extract"

    # 清理旧的提取图片，防止上次运行残留
    if img_dir.exists():
        for old_file in img_dir.iterdir():
            if old_file.is_file():
                old_file.unlink()
    img_dir.mkdir(parents=True, exist_ok=True)
    ext_dir.mkdir(parents=True, exist_ok=True)

    manifest = {"sources": [], "out_dir": str(out_dir)}
    md = ["# 课件提取结果", ""]
    total_imgs = 0

    for fi, path in enumerate(inputs, start=1):
        suffix = path.suffix.lower()
        src_tag = f"f{fi}-"
        if suffix == ".pdf":
            pages = extract_pdf(path, img_dir, args.min_size, src_tag, render_mode=args.render_pages)
        elif suffix in (".pptx", ".pptm"):
            pages = extract_pptx(path, img_dir, args.min_size, src_tag)
        elif suffix in (".md", ".markdown", ".txt"):
            pages = extract_text(path)
        else:
            print(f"[WARN] 跳过不支持的格式: {path.name}", file=sys.stderr)
            continue

        n_img = sum(len(p["images"]) for p in pages)
        total_imgs += n_img
        manifest["sources"].append({"file": path.name, "pages": len(pages), "images": n_img})
        md.append(f"## {path.name}")
        md.append("")
        md.append(f"- 页数: {len(pages)}　提取到图片: {n_img} 张")
        md.append("")
        for p in pages:
            md.append(f"### p.{p['page']}")
            md.append("")
            if p["images"]:
                for rel in p["images"]:
                    tag = "[整页渲染参考图]" if p.get("rendered_page") and rel.endswith("-page.png") else "[图片]"
                    md.append(f"{tag} {rel}")
                md.append("")
            if p.get("vector_hint"):
                md.append("[矢量图提示: 本页未提取到位图，检测到矢量绘图或极少文本，建议用读图工具查看原页面]")
                md.append("")
            md.append(p["text"] if p["text"] else "[本页无可提取文本，可能是纯图片页]")
            md.append("")
        md.append("---")
        md.append("")

    (ext_dir / "outline.md").write_text("\n".join(md), encoding="utf-8")
    (ext_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"[OK] 提取完成 -> {out_dir}")
    print(f"     大纲: {ext_dir / 'outline.md'}")
    print(f"     图片: {img_dir}  (共 {total_imgs} 张)")
    for s in manifest["sources"]:
        print(f"     - {s['file']}: {s['pages']} 页, {s['images']} 张图")
    print(f"     下一步：阅读 outline.md 划分知识点，确认大纲后在工作目录编写 content YAML，再跑 build_review.py 生成单文件 HTML")
    return 0


if __name__ == "__main__":
    sys.exit(main())
