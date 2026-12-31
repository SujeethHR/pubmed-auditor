"""Export audits as a Word document or a PDF. Both draw the sections defined in report.py."""

import io
import re
from html import escape

import pymupdf
from docx import Document
from docx.enum.section import WD_ORIENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor

from auditor.report import DIFFERS, UNVERIFIED, Report, Section, sections, source_lines

ACCENT = "0F6B6B"
ALERT = "B00020"
PAGE_WIDTH, PAGE_HEIGHT, MARGIN = 297, 210, 15  # A4 landscape, in millimetres.
PDF_HEADING_SPACE = 90  # Points. A section starts on a new page when less than this is left.
# Relative column widths in Word. Columns not listed here count as 1.
COLUMN_WEIGHTS = {"Source quote": 3, "Detail": 2, "Endpoint": 2, "What was analysed": 2}
# Text taken from a PDF can hold control characters, which are illegal in a Word file.
CONTROL_CHARACTERS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")
PDF_STYLE = f"""
body {{ font-family: sans-serif; font-size: 10pt; }}
h1 {{ font-size: 16pt; }}
h2 {{ font-size: 12pt; color: #{ACCENT}; }}
table {{ width: 100%; border-collapse: collapse; font-size: 9pt; }}
th, td {{ border: 1px solid #999999; padding: 3px; text-align: left; vertical-align: top; }}
th {{ background-color: #{ACCENT}; color: #ffffff; }}
.alert {{ color: #{ALERT}; font-weight: bold; }}
"""


def to_word(reports: list[Report]) -> bytes:
    """Start each paper on a new page, in A4 landscape so the tables fit."""
    document = _blank_document()
    for index, report in enumerate(reports):
        title = document.add_heading(_clean(report.source.title), level=1)
        title.paragraph_format.page_break_before = index > 0
        for line in source_lines(report):
            document.add_paragraph(_clean(line))
        for section in sections(report):
            _add_word_section(document, section)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def to_pdf(reports: list[Report]) -> bytes:
    buffer = io.BytesIO()
    writer = pymupdf.DocumentWriter(buffer)
    for report in reports:
        _write_pdf_pages(writer, _html_blocks(report))
    writer.close()
    with pymupdf.open(stream=buffer.getvalue(), filetype="pdf") as document:
        document.subset_fonts()  # Embedding whole fonts would add several megabytes.
        return document.tobytes(garbage=3, deflate=True)


def _needs_attention(value: str) -> bool:
    return UNVERIFIED in value or value == DIFFERS


def _clean(text: str) -> str:
    return CONTROL_CHARACTERS.sub("", text)


def _blank_document() -> Document:
    document = Document()
    document.core_properties.title = "PubMed audits"
    document.core_properties.author = ""
    document.core_properties.comments = ""
    page = document.sections[0]
    page.orientation = WD_ORIENT.LANDSCAPE
    page.page_width, page.page_height = Mm(PAGE_WIDTH), Mm(PAGE_HEIGHT)
    page.left_margin = page.right_margin = page.top_margin = page.bottom_margin = Mm(MARGIN)
    document.styles["Normal"].font.name = "Calibri"
    document.styles["Normal"].font.size = Pt(11)
    document.styles["Normal"].paragraph_format.space_after = Pt(4)
    for name in ("Heading 1", "Heading 2"):
        document.styles[name].font.color.rgb = RGBColor.from_string(ACCENT)
    return document


def _add_word_section(document: Document, section: Section) -> None:
    document.add_heading(section.heading, level=2)
    for bullet in section.bullets:
        document.add_paragraph(_clean(bullet), style="List Bullet")
    if section.rows:
        _add_word_table(document, section.rows)
    if section.note:
        document.add_paragraph(section.note)


def _add_word_table(document: Document, rows: list[dict[str, str]]) -> None:
    columns = list(rows[0])
    table = document.add_table(rows=0, cols=len(columns), style="Table Grid")
    table.autofit = False
    weights = [COLUMN_WEIGHTS.get(column, 1) for column in columns]
    widths = [Mm((PAGE_WIDTH - 2 * MARGIN) * weight / sum(weights)) for weight in weights]
    for column, width in zip(table.columns, widths):
        column.width = width
    header = _add_word_row(table, columns, widths)
    _set_row_flag(header, "w:tblHeader")
    for cell in header.cells:
        _shade(cell)
    for row in rows:
        _add_word_row(table, row.values(), widths)


def _add_word_row(table, values, widths):
    row = table.add_row()
    _set_row_flag(row, "w:cantSplit")
    for cell, value, width in zip(row.cells, values, widths):
        cell.width = width
        run = cell.paragraphs[0].add_run(_clean(value))
        run.font.size = Pt(9)
        if _needs_attention(value):
            run.font.bold = True
            run.font.color.rgb = RGBColor.from_string(ALERT)
    return row


def _set_row_flag(row, name: str) -> None:
    """w:tblHeader repeats a row on every page. w:cantSplit keeps a row on one page."""
    row._tr.get_or_add_trPr().append(OxmlElement(name))


def _shade(cell) -> None:
    shading = OxmlElement("w:shd")
    shading.set(qn("w:val"), "clear")
    shading.set(qn("w:fill"), ACCENT)
    cell._tc.get_or_add_tcPr().append(shading)
    run = cell.paragraphs[0].runs[0]
    run.font.bold = True
    run.font.color.rgb = RGBColor(255, 255, 255)


def _write_pdf_pages(writer: pymupdf.DocumentWriter, blocks: list[str]) -> None:
    page = pymupdf.paper_rect("a4-l")
    area = page + (36, 36, -36, -36)
    device, top = writer.begin_page(page), area.y0
    for block in blocks:
        story = pymupdf.Story(block, user_css=PDF_STYLE)
        new_page, more = area.y1 - top < PDF_HEADING_SPACE, True
        while more:
            if new_page:
                writer.end_page()
                device, top = writer.begin_page(page), area.y0
            more, filled = story.place(pymupdf.Rect(area.x0, top, area.x1, area.y1))
            story.draw(device)
            new_page, top = more, filled[3]
    writer.end_page()


def _html_blocks(report: Report) -> list[str]:
    source = "".join(f"<p>{_text(line)}</p>" for line in source_lines(report))
    return [f"<h1>{_text(report.source.title)}</h1>{source}", *map(_html_section, sections(report))]


def _html_section(section: Section) -> str:
    bullets = "".join(f"<li>{_text(bullet)}</li>" for bullet in section.bullets)
    return (
        f"<h2>{_text(section.heading)}</h2>"
        + (f"<ul>{bullets}</ul>" if bullets else "")
        + (_html_table(section.rows) if section.rows else "")
        + (f"<p>{_text(section.note)}</p>" if section.note else "")
    )


def _html_table(rows: list[dict[str, str]]) -> str:
    header = "".join(f"<th>{_text(column)}</th>" for column in rows[0])
    body = "".join(f"<tr>{''.join(map(_html_cell, row.values()))}</tr>" for row in rows)
    return f"<table><tr>{header}</tr>{body}</table>"


def _html_cell(value: str) -> str:
    style = ' class="alert"' if _needs_attention(value) else ""
    return f"<td{style}>{_text(value)}</td>"


def _text(value: str) -> str:
    return escape(_clean(value))
