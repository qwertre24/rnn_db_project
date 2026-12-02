"""Word 排版辅助：统一中文字体、标题层级、表格与页码，供任务书/报告模板共用。

排版口径（教学类文档）：
    Title 黑体 18pt 加粗居中；Heading 1 黑体 14pt；Heading 2 黑体 12pt；
    正文宋体 12pt / 1.5 倍行距 / 首行缩进 2 字符；表格宋体 10.5pt、单倍行距、零缩进；
    A4、四边 2.5cm、页脚居中 PAGE 域；表格行不跨页、表头跨页重复、全部单元格垂直居中。
"""
from __future__ import annotations

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

SONG = "宋体"
HEI = "黑体"
EN_FONT = "Times New Roman"
BLACK = RGBColor(0, 0, 0)
GREY = RGBColor(0x59, 0x59, 0x59)
HEAD_FILL = "D9D9D9"


def _set_style_font(style, cn_font: str, size: float, bold: bool = False, color=BLACK):
    style.font.name = EN_FONT
    style.font.size = Pt(size)
    style.font.bold = bold
    style.font.color.rgb = color
    rPr = style.element.get_or_add_rPr()
    rFonts = rPr.get_or_add_rFonts()
    rFonts.set(qn("w:eastAsia"), cn_font)
    rFonts.set(qn("w:ascii"), EN_FONT)
    rFonts.set(qn("w:hAnsi"), EN_FONT)


def set_run(run, cn_font: str = SONG, size: float = 12, bold: bool = False,
            color=BLACK, italic: bool = False):
    run.font.name = EN_FONT
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.italic = italic
    run.font.color.rgb = color
    rPr = run._element.get_or_add_rPr()
    rFonts = rPr.get_or_add_rFonts()
    rFonts.set(qn("w:eastAsia"), cn_font)


def new_document() -> Document:
    doc = Document()
    section = doc.sections[0]
    section.page_width = Cm(21)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.5)
    section.bottom_margin = Cm(2.5)
    section.left_margin = Cm(2.5)
    section.right_margin = Cm(2.5)

    # 正文
    normal = doc.styles["Normal"]
    _set_style_font(normal, SONG, 12)
    pf = normal.paragraph_format
    pf.line_spacing = 1.5
    pf.space_before = Pt(0)
    pf.space_after = Pt(4)

    # 标题
    t = doc.styles["Title"]
    _set_style_font(t, HEI, 18, bold=True)
    t.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
    t.paragraph_format.space_after = Pt(12)
    t.paragraph_format.line_spacing = 1.2

    h1 = doc.styles["Heading 1"]
    _set_style_font(h1, HEI, 14, bold=True)
    h1.paragraph_format.space_before = Pt(10)
    h1.paragraph_format.space_after = Pt(5)
    h1.paragraph_format.keep_with_next = True
    h1.paragraph_format.line_spacing = 1.3

    h2 = doc.styles["Heading 2"]
    _set_style_font(h2, HEI, 12, bold=True)
    h2.paragraph_format.space_before = Pt(8)
    h2.paragraph_format.space_after = Pt(4)
    h2.paragraph_format.keep_with_next = True
    h2.paragraph_format.line_spacing = 1.3
    return doc


def _add_page_field(paragraph):
    fld = OxmlElement("w:fldSimple")
    fld.set(qn("w:instr"), "PAGE")
    run = OxmlElement("w:r")
    rPr = OxmlElement("w:rPr")
    sz = OxmlElement("w:sz")
    sz.set(qn("w:val"), "21")
    rPr.append(sz)
    run.append(rPr)
    text = OxmlElement("w:t")
    text.text = "1"
    run.append(text)
    fld.append(run)
    paragraph._p.append(fld)


def add_footer_page_number(doc: Document):
    footer = doc.sections[0].footer
    p = footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _add_page_field(p)


def add_title(doc: Document, text: str) -> None:
    p = doc.add_paragraph(style="Title")
    run = p.add_run(text)
    set_run(run, HEI, 18, bold=True)


def add_subtitle(doc: Document, text: str) -> None:
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_after = Pt(8)
    p.paragraph_format.line_spacing = 1.0
    p.paragraph_format.first_line_indent = Pt(0)
    run = p.add_run(text)
    set_run(run, SONG, 10.5)


def add_h1(doc: Document, text: str) -> None:
    p = doc.add_paragraph(text, style="Heading 1")
    for run in p.runs:
        set_run(run, HEI, 14, bold=True)


def add_h2(doc: Document, text: str) -> None:
    p = doc.add_paragraph(text, style="Heading 2")
    for run in p.runs:
        set_run(run, HEI, 12, bold=True)


def add_body(doc: Document, text: str, indent: bool = True, size: float = 12,
             space_after: float = 4, bold_prefix: str | None = None) -> None:
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    p.paragraph_format.line_spacing = 1.5
    p.paragraph_format.space_after = Pt(space_after)
    p.paragraph_format.first_line_indent = Pt(size * 2) if indent else Pt(0)
    if bold_prefix:
        r0 = p.add_run(bold_prefix)
        set_run(r0, HEI, size, bold=True)
    run = p.add_run(text)
    set_run(run, SONG, size)


def add_note(doc: Document, text: str) -> None:
    """填写提示（灰字、无缩进、字号小一号），提交前应删除。"""
    p = doc.add_paragraph()
    p.paragraph_format.line_spacing = 1.2
    p.paragraph_format.space_after = Pt(6)
    p.paragraph_format.first_line_indent = Pt(0)
    run = p.add_run(text)
    set_run(run, SONG, 10.5, color=GREY, italic=True)


def add_code(doc: Document, text: str) -> None:
    """代码块：等宽字体、浅灰底纹、单倍行距、零缩进。"""
    p = doc.add_paragraph()
    p.paragraph_format.line_spacing = 1.0
    p.paragraph_format.space_before = Pt(4)
    p.paragraph_format.space_after = Pt(6)
    p.paragraph_format.first_line_indent = Pt(0)
    p.paragraph_format.left_indent = Cm(0.6)
    run = p.add_run(text)
    run.font.name = "Consolas"
    run.font.size = Pt(9.5)
    rPr = run._element.get_or_add_rPr()
    rFonts = rPr.get_or_add_rFonts()
    rFonts.set(qn("w:eastAsia"), SONG)
    shd = OxmlElement("w:shd")
    shd.set(qn("w:fill"), "F2F2F2")
    p._p.get_or_add_pPr().append(shd)


def _set_cell_shading(cell, fill: str):
    tcPr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:fill"), fill)
    tcPr.append(shd)


def _set_row_props(row, header: bool):
    trPr = row._tr.get_or_add_trPr()
    cant = OxmlElement("w:cantSplit")
    trPr.append(cant)
    if header:
        hdr = OxmlElement("w:tblHeader")
        trPr.append(hdr)


def add_table(doc: Document, headers: list[str], rows: list[list[str]],
              widths: list[float] | None = None, caption: str | None = None,
              aligns: list[str] | None = None, font_size: float = 10.5):
    """表格：表题在表上；表头浅灰、跨页重复；行不跨页；全表垂直居中、单元格零缩进。

    aligns：每列水平对齐，'c' 居中 / 'l' 左 / 'r' 右；默认首列居中、其余左对齐。
    """
    if caption:
        cp = doc.add_paragraph()
        cp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        cp.paragraph_format.space_before = Pt(4)
        cp.paragraph_format.space_after = Pt(3)
        cp.paragraph_format.line_spacing = 1.0
        cp.paragraph_format.first_line_indent = Pt(0)
        cp.paragraph_format.keep_with_next = True
        run = cp.add_run(caption)
        set_run(run, SONG, 10.5)

    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False

    total = 16.0
    widths = widths or [total / len(headers)] * len(headers)

    hdr_cells = table.rows[0].cells
    _set_row_props(table.rows[0], header=True)
    for i, h in enumerate(headers):
        cell = hdr_cells[i]
        cell.width = Cm(widths[i])
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        _set_cell_shading(cell, HEAD_FILL)
        p = cell.paragraphs[0]
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.first_line_indent = Pt(0)
        p.paragraph_format.left_indent = Pt(0)
        p.paragraph_format.line_spacing = 1.0
        p.paragraph_format.space_after = Pt(3)
        p.paragraph_format.space_before = Pt(3)
        run = p.add_run(h)
        set_run(run, SONG, font_size, bold=True)

    for r in rows:
        row = table.add_row()
        _set_row_props(row, header=False)
        for i, val in enumerate(r):
            cell = row.cells[i]
            cell.width = Cm(widths[i])
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            p = cell.paragraphs[0]
            a = (aligns[i] if aligns and i < len(aligns) else ("c" if i == 0 else "l"))
            p.alignment = {"c": WD_ALIGN_PARAGRAPH.CENTER,
                           "l": WD_ALIGN_PARAGRAPH.LEFT,
                           "r": WD_ALIGN_PARAGRAPH.RIGHT}[a]
            p.paragraph_format.first_line_indent = Pt(0)
            p.paragraph_format.left_indent = Pt(0)
            p.paragraph_format.line_spacing = 1.0
            p.paragraph_format.space_after = Pt(3)
            p.paragraph_format.space_before = Pt(3)
            run = p.add_run(str(val))
            set_run(run, SONG, font_size)
    return table


def add_picture(doc: Document, path, width_cm: float, caption: str | None = None):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.first_line_indent = Pt(0)
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.line_spacing = 1.0
    p.paragraph_format.keep_with_next = True
    p.add_run().add_picture(str(path), width=Cm(width_cm))
    if caption:
        cp = doc.add_paragraph()
        cp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        cp.paragraph_format.space_after = Pt(8)
        cp.paragraph_format.line_spacing = 1.0
        cp.paragraph_format.first_line_indent = Pt(0)
        run = cp.add_run(caption)
        set_run(run, SONG, 10.5)


def add_page_break(doc: Document) -> None:
    doc.add_page_break()
