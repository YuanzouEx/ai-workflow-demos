"""Deterministic Word rendering with python-docx (no second model pass)."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Mm, Pt, RGBColor

from .i18n import tr
from .models import Evidence
from .render_text import collect_review_entries, format_evidence_inline
from .service import GenerationOutcome, MeetingMetadata

if TYPE_CHECKING:  # pragma: no cover
    pass

_NAVY = RGBColor(0x1F, 0x38, 0x64)
_WHITE = RGBColor(0xFF, 0xFF, 0xFF)
_MUTED = RGBColor(0x5E, 0x6B, 0x7A)
_RED = RGBColor(0xB4, 0x23, 0x18)
_HEADER_FILL = "305496"
_CONTENT_WIDTH_CM = 16.2


class _Theme:
    def __init__(self, language: str) -> None:
        self.language = language if language in {"zh", "ja"} else "zh"
        self.heading_font = "游ゴシック" if self.language == "ja" else "黑体"
        self.body_font = "游明朝" if self.language == "ja" else "宋体"


def _set_rfonts(rpr, font: str) -> None:
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    for attr in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
        rfonts.set(qn(attr), font)


def _style_run(
    run,
    *,
    font: str,
    size: float,
    bold: bool | None = None,
    color: RGBColor | None = None,
    italic: bool | None = None,
) -> None:
    run.font.name = font
    run.font.size = Pt(size)
    if bold is not None:
        run.bold = bold
    if italic is not None:
        run.italic = italic
    if color is not None:
        run.font.color.rgb = color
    rpr = run._element.get_or_add_rPr()
    _set_rfonts(rpr, font)


def _shade(cell, fill: str) -> None:
    tcpr = cell._tc.get_or_add_tcPr()
    for old in tcpr.findall(qn("w:shd")):
        tcpr.remove(old)
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    tcpr.append(shd)


def _set_cell_width(cell, width_cm: float) -> None:
    cell.width = Cm(width_cm)


def _repeat_header(row) -> None:
    trpr = row._tr.get_or_add_trPr()
    header = OxmlElement("w:tblHeader")
    header.set(qn("w:val"), "true")
    trpr.append(header)


def _add_bottom_border(paragraph, color: str = "1F3864", size: str = "6") -> None:
    ppr = paragraph._p.get_or_add_pPr()
    pbdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), size)
    bottom.set(qn("w:space"), "3")
    bottom.set(qn("w:color"), color)
    pbdr.append(bottom)
    ppr.append(pbdr)


def _add_page_number_footer(section) -> None:
    paragraph = section.footer.paragraphs[0]
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), "PAGE")
    run = OxmlElement("w:r")
    text = OxmlElement("w:t")
    text.text = "1"
    run.append(text)
    field.append(run)
    paragraph._p.append(field)


def _setup_page(doc: Document, theme: _Theme) -> None:
    section = doc.sections[0]
    section.page_width = Mm(210)
    section.page_height = Mm(297)
    section.top_margin = Cm(2.2)
    section.bottom_margin = Cm(2.0)
    section.left_margin = Cm(2.4)
    section.right_margin = Cm(2.4)
    section.header_distance = Cm(1.1)
    section.footer_distance = Cm(0.9)
    normal = doc.styles["Normal"]
    normal.font.name = theme.body_font
    normal.font.size = Pt(11)
    normal.paragraph_format.line_spacing = 1.5
    normal.paragraph_format.space_after = Pt(2)
    rpr = normal.element.get_or_add_rPr()
    _set_rfonts(rpr, theme.body_font)
    _add_page_number_footer(section)


def _add_title(doc: Document, title: str, theme: _Theme) -> None:
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(2)
    p.paragraph_format.space_after = Pt(12)
    run = p.add_run(title)
    _style_run(run, font=theme.heading_font, size=18, bold=True, color=_NAVY)


def _add_meta(doc: Document, meta: MeetingMetadata, theme: _Theme) -> None:
    rows = [
        (tr(theme.language, "meeting_date_label"), meta.meeting_date_display()),
        (tr(theme.language, "location_label"), meta.location_display()),
        (tr(theme.language, "attendees_label"), meta.attendees_display()),
        (tr(theme.language, "generated_at_label"), meta.generated_at_display()),
    ]
    for label, value in rows:
        p = doc.add_paragraph()
        p.paragraph_format.space_after = Pt(1)
        p.paragraph_format.line_spacing = 1.3
        run = p.add_run(f"{label}：{value}")
        _style_run(run, font=theme.body_font, size=11)


def _add_section_heading(doc: Document, text: str, theme: _Theme) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(14)
    p.paragraph_format.space_after = Pt(6)
    p.paragraph_format.keep_with_next = True
    run = p.add_run(text)
    _style_run(run, font=theme.heading_font, size=14, bold=True, color=_NAVY)
    _add_bottom_border(p)


def _add_paragraph(
    doc: Document,
    text: str,
    theme: _Theme,
    *,
    size: float = 11,
    bold: bool = False,
    color: RGBColor | None = None,
    italic: bool = False,
    indent_cm: float = 0.0,
    hanging_cm: float = 0.0,
    space_after: float = 2,
    line_spacing: float = 1.5,
    style: str | None = None,
):
    p = doc.add_paragraph(style=style) if style else doc.add_paragraph()
    p.paragraph_format.space_after = Pt(space_after)
    p.paragraph_format.line_spacing = line_spacing
    if indent_cm:
        p.paragraph_format.left_indent = Cm(indent_cm)
    if hanging_cm:
        p.paragraph_format.first_line_indent = Cm(-hanging_cm)
    run = p.add_run(text)
    _style_run(run, font=theme.body_font, size=size, bold=bold, color=color, italic=italic)
    return p


def _set_cell(
    cell,
    text: str,
    theme: _Theme,
    *,
    size: float = 10,
    bold: bool = False,
    color: RGBColor | None = None,
    center: bool = False,
    font: str | None = None,
) -> None:
    p = cell.paragraphs[0]
    # Remove any existing runs (but keep pPr) so there is exactly one
    # explicitly styled run per cell.
    for child in list(p._p):
        if child.tag != qn("w:pPr"):
            p._p.remove(child)
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER if center else WD_ALIGN_PARAGRAPH.LEFT
    p.paragraph_format.space_after = Pt(0)
    p.paragraph_format.line_spacing = 1.15
    run = p.add_run(text)
    _style_run(run, font=font or theme.body_font, size=size, bold=bold, color=color)
    cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER


def _add_todo_table(doc: Document, outcome: GenerationOutcome, theme: _Theme) -> None:
    headers = tr(theme.language, "todo_headers")
    widths = [1.2, 6.6, 2.4, 3.8, 2.2]
    table = doc.add_table(rows=1, cols=5)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    for idx, width in enumerate(widths):
        table.columns[idx].width = Cm(width)
    header_cells = table.rows[0].cells
    for idx, text in enumerate(headers):
        cell = header_cells[idx]
        _set_cell_width(cell, widths[idx])
        _shade(cell, _HEADER_FILL)
        _set_cell(
            cell,
            text,
            theme,
            size=10,
            bold=True,
            color=_WHITE,
            center=True,
            font=theme.heading_font,
        )
    _repeat_header(table.rows[0])
    for idx, todo in enumerate(outcome.data.todos, start=1):
        row = table.add_row()
        values = [
            str(idx),
            todo.task,
            todo.owner_display(theme.language),
            todo.due_display(theme.language),
            tr(theme.language, "status_not_started"),
        ]
        for col, value in enumerate(values):
            cell = row.cells[col]
            _set_cell_width(cell, widths[col])
            _set_cell(
                cell,
                value,
                theme,
                size=10,
                center=col in (0, 2, 3, 4),
            )


def _add_notes(doc: Document, outcome: GenerationOutcome, theme: _Theme) -> None:
    data = outcome.data
    lang = theme.language
    review_entries = collect_review_entries(data)
    if review_entries:
        _add_paragraph(
            doc,
            f"{tr(lang, 'review_heading')}：",
            theme,
            bold=True,
            space_after=2,
        )
        for idx, (description, evidence) in enumerate(review_entries, start=1):
            _add_paragraph(
                doc, f"{idx}. {description}", theme, indent_cm=0.55, space_after=1
            )
            if evidence:
                _add_paragraph(
                    doc,
                    format_evidence_inline(evidence, lang),
                    theme,
                    size=9,
                    color=_MUTED,
                    indent_cm=1.05,
                    space_after=3,
                    line_spacing=1.25,
                )
    if data.unparsed_items:
        _add_paragraph(
            doc,
            f"{tr(lang, 'unparsed_heading')}：",
            theme,
            bold=True,
            space_after=2,
        )
        for item in data.unparsed_items:
            original = outcome.lines[item.line - 1] if 1 <= item.line <= len(outcome.lines) else ""
            text = tr(lang, "line_ref", line=item.line, text=original)
            if item.reason:
                text += f"（{item.reason}）"
            _add_paragraph(
                doc,
                text,
                theme,
                size=10,
                indent_cm=0.55,
                space_after=2,
                line_spacing=1.3,
            )
    statement = _add_paragraph(
        doc,
        tr(lang, "ai_statement"),
        theme,
        size=10,
        italic=True,
        color=_MUTED,
        space_after=2,
        line_spacing=1.3,
    )
    statement.paragraph_format.space_before = Pt(10)


def _evidence_rows(outcome: GenerationOutcome, lang: str) -> list[tuple[str, Evidence]]:
    rows: list[tuple[str, Evidence]] = []
    data = outcome.data
    for idx, item in enumerate(data.discussion_items, start=1):
        label = tr(lang, "label_discussion", index=idx)
        rows.extend((f"{label}：{item.text}", e) for e in item.evidence)
    for idx, item in enumerate(data.decisions, start=1):
        label = tr(lang, "label_decision", index=idx)
        rows.extend((f"{label}：{item.text}", e) for e in item.evidence)
    for idx, item in enumerate(data.todos, start=1):
        label = tr(lang, "label_todo", index=idx)
        rows.extend((f"{label}：{item.task}", e) for e in item.evidence)
    for idx, (description, evidence) in enumerate(collect_review_entries(data), start=1):
        label = tr(lang, "label_review", index=idx)
        rows.extend((f"{label}：{description}", e) for e in evidence)
    return rows


def _add_evidence_appendix(doc: Document, outcome: GenerationOutcome, theme: _Theme) -> None:
    lang = theme.language
    doc.add_page_break()
    _add_section_heading(doc, tr(lang, "appendix_title"), theme)
    _add_paragraph(
        doc,
        tr(lang, "appendix_intro"),
        theme,
        size=9,
        color=_MUTED,
        line_spacing=1.25,
        space_after=6,
    )
    rows = _evidence_rows(outcome, lang)
    if not rows:
        _add_paragraph(doc, tr(lang, "missing_value"), theme, size=10, color=_MUTED)
        return
    widths = [6.0, 2.0, 8.2]
    table = doc.add_table(rows=1, cols=3)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    for idx, width in enumerate(widths):
        table.columns[idx].width = Cm(width)
    headers = tr(lang, "appendix_headers")
    for idx, text in enumerate(headers):
        cell = table.rows[0].cells[idx]
        _set_cell_width(cell, widths[idx])
        _shade(cell, _HEADER_FILL)
        _set_cell(
            cell,
            text,
            theme,
            size=9,
            bold=True,
            color=_WHITE,
            center=True,
            font=theme.heading_font,
        )
    _repeat_header(table.rows[0])
    for label, evidence in rows:
        row = table.add_row()
        values = [label, str(evidence.line), evidence.quote]
        for col, value in enumerate(values):
            cell = row.cells[col]
            _set_cell_width(cell, widths[col])
            _set_cell(cell, value, theme, size=9, center=(col == 1))


def render_minutes_docx(
    outcome: GenerationOutcome,
    output_path: str | Path,
    *,
    include_evidence: bool = False,
) -> Path:
    """Render the final Word document and return the output path."""

    path = Path(output_path)
    theme = _Theme(outcome.meta.language)
    lang = theme.language
    doc = Document()
    _setup_page(doc, theme)
    doc.core_properties.title = outcome.meta.title
    doc.core_properties.subject = "会议纪要 / Meeting minutes"
    doc.core_properties.author = "Meeting Minutes Generator"

    if outcome.demo:
        banner = doc.add_paragraph()
        banner.alignment = WD_ALIGN_PARAGRAPH.CENTER
        banner.paragraph_format.space_after = Pt(4)
        run = banner.add_run(tr(lang, "demo_banner"))
        _style_run(run, font=theme.heading_font, size=10, bold=True, color=_RED)
        header = doc.sections[0].header.paragraphs[0]
        header.alignment = WD_ALIGN_PARAGRAPH.CENTER
        hr = header.add_run(tr(lang, "demo_banner"))
        _style_run(hr, font=theme.heading_font, size=8.5, bold=True, color=_RED)

    _add_title(doc, outcome.meta.title, theme)
    _add_meta(doc, outcome.meta, theme)

    _add_section_heading(doc, tr(lang, "section_discussion"), theme)
    if outcome.data.discussion_items:
        for item in outcome.data.discussion_items:
            p = _add_paragraph(doc, item.text, theme, style="List Bullet", space_after=1)
            # Explicit line spacing keeps the list compact across Word versions.
            p.paragraph_format.line_spacing = 1.5
    else:
        _add_paragraph(doc, tr(lang, "no_discussion"), theme)

    _add_section_heading(doc, tr(lang, "section_decisions"), theme)
    if outcome.data.decisions:
        for idx, decision in enumerate(outcome.data.decisions, start=1):
            _add_paragraph(
                doc,
                f"{idx}. {decision.text}",
                theme,
                bold=True,
                indent_cm=0.65,
                hanging_cm=0.65,
                space_after=1,
            )
    else:
        _add_paragraph(doc, tr(lang, "no_decisions"), theme)

    _add_section_heading(doc, tr(lang, "section_todos"), theme)
    if outcome.data.todos:
        _add_todo_table(doc, outcome, theme)
        spacer = doc.add_paragraph()
        spacer.paragraph_format.space_after = Pt(0)
        spacer.paragraph_format.line_spacing = 0.8
    else:
        _add_paragraph(doc, tr(lang, "no_todos"), theme)

    _add_section_heading(doc, tr(lang, "section_notes"), theme)
    _add_notes(doc, outcome, theme)

    if include_evidence:
        _add_evidence_appendix(doc, outcome, theme)

    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    return path


def render_failure_docx(
    output_path: str | Path,
    *,
    metadata: MeetingMetadata,
    original_text: str,
    reason: str,
) -> Path:
    """Write a usable fallback .docx containing the full original transcript."""

    path = Path(output_path)
    theme = _Theme(metadata.language)
    lang = theme.language
    doc = Document()
    _setup_page(doc, theme)
    doc.core_properties.title = metadata.title
    doc.core_properties.subject = "AI cleanup failed — raw transcript preserved"

    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(6)
    run = p.add_run(tr(lang, "failure_heading"))
    _style_run(run, font=theme.heading_font, size=16, bold=True, color=_RED)

    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(8)
    run = p.add_run(f"{tr(lang, 'failure_reason_label')}：{reason}")
    _style_run(run, font=theme.body_font, size=10.5, color=_MUTED)

    _add_title(doc, metadata.title, theme)
    _add_meta(doc, metadata, theme)
    _add_section_heading(doc, tr(lang, "raw_transcript_heading"), theme)
    for raw_line in original_text.split("\n"):
        para = doc.add_paragraph()
        para.paragraph_format.space_after = Pt(0)
        para.paragraph_format.line_spacing = 1.25
        if raw_line:
            run = para.add_run(raw_line)
            _style_run(run, font=theme.body_font, size=10.5)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    return path
