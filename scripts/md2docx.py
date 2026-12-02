"""把 Markdown 转成课程要求的 Word 报告（沿用模板的样式、A4 版心、字体）。

为什么不用手工排版：报告里数字多、图多，手工改一次就可能和图/库对不上。
用 Markdown 写正文，本脚本负责排版，改完重跑即可，样式始终一致。

支持的语法（够写报告即可）：
    # / ## / ### / ####   标题（Title / Heading 1 / Heading 2 / Heading 3）
    **粗体**  `行内代码`
    - 无序列表    1. 有序列表
    > 引用/提示
    | a | b |             表格（第二行是 |---|---| 分隔）
    ![图题](相对路径.png)  插图 + 图题
    ```...```             代码块
    ---                   分页

用法：
    python scripts/md2docx.py 报告/项目报告.md 报告/项目报告.docx
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Inches, Pt, RGBColor

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "交付" / "RNN与数据库大作业_教师包" / "04_实验报告模板" / "项目实验报告模板.docx"

BODY_FONT = "Times New Roman"
CJK_FONT = "宋体"
CODE_FONT = "Consolas"


def clear_body(doc: Document) -> None:
    """清空模板正文，只保留 sectPr（页面设置）。"""
    body = doc.element.body
    for child in list(body):
        if child.tag == qn("w:sectPr"):
            continue
        body.remove(child)


def set_run_font(run, size: float | None = None, bold: bool | None = None,
                 italic: bool | None = None, color: RGBColor | None = None,
                 font: str = BODY_FONT, cjk: str = CJK_FONT) -> None:
    run.font.name = font
    run._element.rPr.rFonts.set(qn("w:eastAsia"), cjk)
    if size is not None:
        run.font.size = Pt(size)
    if bold is not None:
        run.font.bold = bold
    if italic is not None:
        run.font.italic = italic
    if color is not None:
        run.font.color.rgb = color


def shade(paragraph, hex_fill: str) -> None:
    pPr = paragraph._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), hex_fill)
    pPr.append(shd)


def add_rich_text(paragraph, text: str, size: float = 12.0) -> None:
    """处理 **粗体**、`代码`、*斜体* 三种行内标记。"""
    tokens = re.split(r"(\*\*[^*]+\*\*|`[^`]+`)", text)
    for tok in tokens:
        if not tok:
            continue
        if tok.startswith("**") and tok.endswith("**"):
            r = paragraph.add_run(tok[2:-2])
            set_run_font(r, size=size, bold=True)
        elif tok.startswith("`") and tok.endswith("`"):
            r = paragraph.add_run(tok[1:-1])
            set_run_font(r, size=size - 1, font=CODE_FONT, cjk=CODE_FONT, color=RGBColor(0xB0, 0x30, 0x60))
        else:
            r = paragraph.add_run(tok)
            set_run_font(r, size=size)


def add_table(doc: Document, rows: list[list[str]]) -> None:
    header, body = rows[0], rows[1:]
    table = doc.add_table(rows=1 + len(body), cols=len(header))
    try:
        table.style = doc.styles["Table Grid"]
    except KeyError:
        pass
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = True
    for j, cell_text in enumerate(header):
        cell = table.rows[0].cells[j]
        cell.text = ""
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        add_rich_text(p, cell_text, size=10)
        for r in p.runs:
            r.font.bold = True
        shade(p, "EDF2F8")
    for i, row in enumerate(body, start=1):
        for j in range(len(header)):
            cell = table.rows[i].cells[j]
            cell.text = ""
            p = cell.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER if j else WD_ALIGN_PARAGRAPH.LEFT
            add_rich_text(p, row[j] if j < len(row) else "", size=10)
    doc.add_paragraph()


def add_image(doc: Document, path: Path, caption: str) -> None:
    if not path.exists():
        p = doc.add_paragraph()
        add_rich_text(p, f"【缺图：{path.name}】", size=10)
        return
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.add_run().add_picture(str(path), width=Inches(5.85))
    cap = doc.add_paragraph()
    cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = cap.add_run(caption)
    set_run_font(r, size=9.5, italic=True, color=RGBColor(0x44, 0x4A, 0x52))


def add_code(doc: Document, lines: list[str]) -> None:
    for line in lines:
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.left_indent = Cm(0.4)
        shade(p, "F5F6F8")
        r = p.add_run(line if line else " ")
        set_run_font(r, size=9, font=CODE_FONT, cjk=CODE_FONT)


def convert(md_text: str, out_path: Path, base: Path) -> None:
    doc = Document(str(TEMPLATE))
    clear_body(doc)
    # 正文默认样式
    normal = doc.styles["Normal"]
    normal.font.name = BODY_FONT
    normal.font.size = Pt(12)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), CJK_FONT)
    normal.paragraph_format.line_spacing = 1.45
    normal.paragraph_format.space_after = Pt(6)

    lines = md_text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].rstrip()

        # 代码块
        if line.startswith("```"):
            block = []
            i += 1
            while i < len(lines) and not lines[i].startswith("```"):
                block.append(lines[i])
                i += 1
            add_code(doc, block)
            i += 1
            continue

        # 图片
        m = re.match(r"!\[(.*?)\]\((.*?)\)", line)
        if m:
            cap, rel = m.group(1), m.group(2)
            path = (base / rel).resolve()
            add_image(doc, path, cap)
            i += 1
            continue

        # 表格
        if line.startswith("|") and i + 1 < len(lines) and re.match(r"^\|[\s:\-|]+\|$", lines[i + 1]):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not re.match(r"^[\s:\-|]+$", lines[i].strip().strip("|")):
                    rows.append(cells)
                i += 1
            add_table(doc, rows)
            continue

        if line.strip() == "---":
            doc.add_page_break()
            i += 1
            continue

        if not line.strip():
            i += 1
            continue

        # 标题
        m = re.match(r"^(#{1,4})\s+(.*)$", line)
        if m:
            level, text = len(m.group(1)), m.group(2)
            style = {1: "Title", 2: "Heading 1", 3: "Heading 2", 4: "Heading 3"}[level]
            p = doc.add_paragraph(style=style)
            if level == 1:
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            add_rich_text(p, text, size={1: 18, 2: 14, 3: 12, 4: 12}[level])
            if level >= 2:
                p.paragraph_format.space_before = Pt(12)
                p.paragraph_format.space_after = Pt(6)
            i += 1
            continue

        # 引用
        if line.startswith(">"):
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.6)
            add_rich_text(p, line.lstrip("> ").strip(), size=10.5)
            for r in p.runs:
                r.font.color.rgb = RGBColor(0x59, 0x5F, 0x69)
                r.font.italic = True
            i += 1
            continue

        # 列表
        m = re.match(r"^(\s*)[-*]\s+(.*)$", line)
        if m:
            p = doc.add_paragraph(style="List Bullet")
            add_rich_text(p, m.group(2))
            i += 1
            continue
        m = re.match(r"^(\s*)\d+\.\s+(.*)$", line)
        if m:
            p = doc.add_paragraph(style="List Number")
            add_rich_text(p, m.group(2))
            i += 1
            continue

        # 普通段落
        p = doc.add_paragraph()
        p.paragraph_format.first_line_indent = Pt(24)   # 首行缩进两字
        add_rich_text(p, line)
        i += 1

    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out_path))
    print(f"[md2docx] 已生成 {out_path}")


def main() -> None:
    if len(sys.argv) < 3:
        raise SystemExit("用法：python scripts/md2docx.py 报告/项目报告.md 报告/项目报告.docx")
    src = Path(sys.argv[1])
    dst = Path(sys.argv[2])
    convert(src.read_text(encoding="utf-8"), dst, src.parent)


if __name__ == "__main__":
    main()
