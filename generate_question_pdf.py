#!/usr/bin/env python3
import argparse
import copy
import html
import json
import re
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import portrait
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate,
    Frame,
    Flowable,
    Image,
    KeepTogether,
    NextPageTemplate,
    PageBreak,
    PageTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)


PAGE_SIZE = portrait((190 * mm, 270 * mm))
MARGIN_X = 15 * mm
MARGIN_TOP = 28 * mm
MARGIN_BOTTOM = 20 * mm
COLUMN_WIDTH = 75 * mm
GUTTER = 10 * mm
FRAME_HEIGHT = PAGE_SIZE[1] - MARGIN_TOP - MARGIN_BOTTOM
BRAND_COLOR = colors.HexColor("#c77957")


FONT_CANDIDATES = {
    "regular": [
        "/System/Library/Fonts/Supplemental/Times New Roman.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/Library/Fonts/Arial Unicode.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
    ],
    "bold": [
        "/System/Library/Fonts/Supplemental/Times New Roman Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/Library/Fonts/Arial Unicode.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
    ],
    "italic": [
        "/System/Library/Fonts/Supplemental/Times New Roman Italic.ttf",
        "/System/Library/Fonts/Supplemental/Arial Italic.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/usr/share/fonts/truetype/liberation/LiberationSerif-Italic.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf",
    ],
    "bold_italic": [
        "/System/Library/Fonts/Supplemental/Times New Roman Bold Italic.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold Italic.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/usr/share/fonts/truetype/liberation/LiberationSerif-BoldItalic.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-BoldItalic.ttf",
    ],
}


def first_existing(paths):
    for candidate in paths:
        path = Path(candidate)
        if path.exists():
            return str(path)
    return None


def register_fonts():
    fonts = {}
    for key, candidates in FONT_CANDIDATES.items():
        path = first_existing(candidates)
        if path:
            name = "YAPDF-" + key
            pdfmetrics.registerFont(TTFont(name, path))
            fonts[key] = name

    regular = fonts.get("regular", "Times-Roman")
    bold = fonts.get("bold", regular)
    italic = fonts.get("italic", regular)
    bold_italic = fonts.get("bold_italic", bold)
    return regular, bold, italic, bold_italic


FONT_REGULAR, FONT_BOLD, FONT_ITALIC, FONT_BOLD_ITALIC = register_fonts()


def safe_text(value):
    if value is None:
        return ""
    return str(value)


def markdown_to_paragraph_markup(text):
    escaped = html.escape(safe_text(text))
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", escaped)
    escaped = re.sub(r"\*(.+?)\*", r"<i>\1</i>", escaped)
    return escaped.replace("\n", "<br/>")


def segment_markup(segment):
    value = markdown_to_paragraph_markup(segment.get("text", ""))
    if segment.get("bold") and segment.get("italic"):
        value = f"<b><i>{value}</i></b>"
    elif segment.get("bold"):
        value = f"<b>{value}</b>"
    elif segment.get("italic"):
        value = f"<i>{value}</i>"
    if segment.get("underline"):
        value = f"<u>{value}</u>"
    return value


def text_block_markup(block):
    segments = block.get("segments") or [{"text": ""}]
    return "".join(segment_markup(segment) for segment in segments)


def make_styles():
    base = dict(
        fontName=FONT_REGULAR,
        fontSize=10.5,
        leading=14,
        alignment=TA_LEFT,
        allowWidows=0,
        allowOrphans=0,
        splitLongWords=0,
    )
    return {
        "question": ParagraphStyle(
            "Question",
            **base,
            leftIndent=0,
            firstLineIndent=0,
            bulletFontName=FONT_BOLD,
            bulletFontSize=10.5,
        ),
        "choice": ParagraphStyle(
            "Choice",
            **base,
            leftIndent=12,
            firstLineIndent=-12,
            spaceAfter=1.8,
        ),
        "intro": ParagraphStyle("Intro", **base, spaceAfter=4),
        "title": ParagraphStyle(
            "Title",
            fontName=FONT_BOLD,
            fontSize=14,
            leading=18,
            spaceAfter=10,
            alignment=TA_LEFT,
        ),
        "section": ParagraphStyle(
            "Section",
            fontName=FONT_BOLD,
            fontSize=13,
            leading=16,
            spaceBefore=4,
            spaceAfter=6,
            alignment=TA_LEFT,
        ),
        "answer": ParagraphStyle(
            "Answer",
            fontName=FONT_REGULAR,
            fontSize=10.5,
            leading=14,
            alignment=TA_LEFT,
        ),
    }


STYLES = make_styles()


class SectionMarker(Flowable):
    def __init__(self, section_title):
        super().__init__()
        self.section_title = safe_text(section_title).strip()
        self.width = 0
        self.height = 0

    def draw(self):
        return


class ExamDocTemplate(BaseDocTemplate):
    def __init__(self, *args, **kwargs):
        self.exam_title = kwargs.pop("exam_title", "")
        self.current_section = ""
        self.section_start_page = 1
        super().__init__(*args, **kwargs)

    def afterFlowable(self, flowable):
        if isinstance(flowable, SectionMarker):
            self.current_section = flowable.section_title
            self.section_start_page = self.page


def get_question_blocks(question):
    blocks = question.get("question_content")
    if isinstance(blocks, list) and blocks:
        return blocks
    return [{"type": "text", "segments": [{"text": safe_text(question.get("soru_metni"))}]}]


def get_choice_blocks(question, key):
    blocks = (question.get("choice_contents") or {}).get(key)
    if isinstance(blocks, list) and blocks:
        return blocks
    return [{"type": "text", "segments": [{"text": safe_text((question.get("siklar") or {}).get(key))}]}]


def choice_keys(question):
    count = int(question.get("secenek_sayisi") or 5)
    return ["A", "B", "C", "D", "E"][:count]


def image_path(base_dir, relative):
    value = safe_text(relative).strip()
    if not value or value.lower() == "null":
        return None
    path = Path(value)
    if not path.is_absolute():
        path = base_dir / path
    return path if path.exists() else None


def image_flowable(path, max_width, max_height):
    img = Image(str(path))
    scale = min(max_width / img.imageWidth, max_height / img.imageHeight, 1)
    img.drawWidth = img.imageWidth * scale
    img.drawHeight = img.imageHeight * scale
    img.hAlign = "CENTER"
    return img


def rich_blocks_to_flowables(blocks, style, base_dir, max_width, prefix=""):
    flowables = []
    prefix_used = False
    for block in blocks:
        block_type = block.get("type")
        if block_type == "image":
            path = image_path(base_dir, block.get("path"))
            if path:
                flowables.append(image_flowable(path, max_width, 30 * mm))
                flowables.append(Spacer(1, 2 * mm))
            continue

        current_prefix = prefix if not prefix_used else ""
        markup = current_prefix + text_block_markup(block)
        flowables.append(Paragraph(markup, style))
        prefix_used = True
    if not flowables and prefix:
        flowables.append(Paragraph(prefix, style))
    return flowables


def question_flowable(question, base_dir):
    base_dir = Path(question.get("_base_dir") or base_dir)
    parts = []
    if question.get("template_type") == "image_with_caption" and question.get("show_intro_text"):
        intro = safe_text(question.get("intro_text")).strip()
        if intro:
            parts.append(Paragraph(markdown_to_paragraph_markup(intro), STYLES["intro"]))

    main_image = image_path(base_dir, question.get("gorsel_yolu"))
    if main_image:
        scale = float(question.get("gorsel_olcegi") or 1)
        parts.append(image_flowable(main_image, COLUMN_WIDTH - 4 * mm, max(20 * mm, 50 * mm * scale)))
        parts.append(Spacer(1, 3 * mm))

    number = safe_text(question.get("sira") or "")
    question_prefix = f"<b>{html.escape(number)}.</b> " if number else ""
    parts.extend(rich_blocks_to_flowables(get_question_blocks(question), STYLES["question"], base_dir, COLUMN_WIDTH, question_prefix))
    parts.append(Spacer(1, 2 * mm))

    for key in choice_keys(question):
        prefix = f"<b>{key})</b> "
        parts.extend(rich_blocks_to_flowables(get_choice_blocks(question, key), STYLES["choice"], base_dir, COLUMN_WIDTH, prefix))

    parts.append(Spacer(1, 4 * mm))
    return KeepTogether(parts)


def section_label(section_title):
    title = safe_text(section_title).strip()
    if not title:
        return "TEST"
    upper = title.upper()
    return upper if upper.endswith("TESTİ") or upper.endswith("TESTI") else f"{upper} TESTİ"


def draw_page_chrome(canvas, doc, show_column_line=False):
    canvas.saveState()
    page_width, page_height = PAGE_SIZE
    section = section_label(getattr(doc, "current_section", ""))
    exam_title = safe_text(getattr(doc, "exam_title", "")).upper()
    is_section_first_page = getattr(doc, "section_start_page", 0) == doc.page

    if is_section_first_page:
        band_y = page_height - 22 * mm
        canvas.setFillColor(colors.HexColor("#f7eee9"))
        canvas.rect(0, band_y, page_width, 18 * mm, fill=1, stroke=0)
        canvas.setFillColor(BRAND_COLOR)
        canvas.rect(0, band_y, 57 * mm, 18 * mm, fill=1, stroke=0)
        canvas.setFillColor(colors.white)
        canvas.setFont(FONT_BOLD, 9)
        canvas.drawString(12 * mm, band_y + 10.5 * mm, "YKS DENEMELERİ")
        canvas.setFont(FONT_BOLD, 15)
        canvas.drawString(19 * mm, band_y + 4.5 * mm, exam_title or "DENEME")
        canvas.setFillColor(colors.HexColor("#222222"))
        canvas.setFont(FONT_BOLD, 13)
        canvas.drawCentredString(page_width / 2 + 15 * mm, band_y + 10.5 * mm, section)
        canvas.setStrokeColor(BRAND_COLOR)
        canvas.setLineWidth(0.8)
        canvas.line(0, band_y, page_width, band_y)
    else:
        header_y = page_height - 15 * mm
        canvas.setFillColor(colors.HexColor("#111111"))
        canvas.setFont(FONT_BOLD, 8.5)
        canvas.drawString(MARGIN_X, header_y, "YKS DENEMELERİ")
        canvas.drawCentredString(page_width / 2, header_y, "Yes Akademi")
        canvas.drawRightString(page_width - MARGIN_X, header_y, exam_title or "DENEME")
        canvas.setStrokeColor(BRAND_COLOR)
        canvas.setLineWidth(0.5)
        canvas.line(MARGIN_X, header_y - 2 * mm, page_width - MARGIN_X, header_y - 2 * mm)

    footer_y = 9 * mm
    canvas.setStrokeColor(colors.HexColor("#e5e5e5"))
    canvas.setLineWidth(0.45)
    canvas.line(MARGIN_X, footer_y + 5 * mm, page_width - MARGIN_X, footer_y + 5 * mm)
    canvas.setFillColor(colors.HexColor("#111111"))
    canvas.setFont(FONT_BOLD, 8)
    if doc.page % 2 == 0:
        canvas.drawString(MARGIN_X, footer_y, str(doc.page))
        canvas.drawRightString(page_width - MARGIN_X, footer_y, f"TYT - {section}")
    else:
        canvas.drawString(MARGIN_X, footer_y, f"TYT - {section}")
        canvas.drawRightString(page_width - MARGIN_X, footer_y, str(doc.page))

    if show_column_line:
        x = MARGIN_X + COLUMN_WIDTH + (GUTTER / 2)
        canvas.setStrokeColor(colors.Color(0, 0, 0, alpha=0.32))
        canvas.setLineWidth(0.4)
        canvas.line(x, MARGIN_BOTTOM, x, PAGE_SIZE[1] - MARGIN_TOP + 2 * mm)

    canvas.restoreState()


def draw_question_page(canvas, doc):
    draw_page_chrome(canvas, doc, show_column_line=True)


def draw_answer_page(canvas, doc):
    canvas.saveState()
    doc.current_section = "Cevap Anahtarı"
    canvas.restoreState()
    draw_page_chrome(canvas, doc, show_column_line=False)


def build_answer_table(questions):
    rows = []
    for index, question in enumerate(questions, start=1):
        number = question.get("sira") or index
        answer = safe_text(question.get("dogru_cevap") or "-")
        rows.append(Paragraph(f"{number}. {html.escape(answer)}", STYLES["answer"]))
    columns = [rows[i::3] for i in range(3)]
    max_len = max((len(column) for column in columns), default=0)
    table_rows = []
    for row_index in range(max_len):
        table_rows.append([columns[column][row_index] if row_index < len(columns[column]) else "" for column in range(3)])
    table = Table(table_rows, colWidths=[48 * mm, 48 * mm, 48 * mm], hAlign="LEFT")
    table.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    return table


def build_answer_key(data):
    groups = []
    current_group = None
    for question in data.get("sorular") or []:
        section_title = safe_text(question.get("_section_title")).strip()
        if section_title or current_group is None:
            current_group = {"title": section_title, "questions": []}
            groups.append(current_group)
        current_group["questions"].append(question)

    flowables = []
    for group in groups:
        if group["title"]:
            flowables.append(Paragraph(f"{html.escape(group['title'])} Cevap Anahtarı", STYLES["section"]))
        flowables.append(build_answer_table(group["questions"]))
        flowables.append(Spacer(1, 5 * mm))
    return flowables


def make_pdf_document(output_path, title):
    left = Frame(MARGIN_X, MARGIN_BOTTOM, COLUMN_WIDTH, FRAME_HEIGHT, id="left", leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    right_x = MARGIN_X + COLUMN_WIDTH + GUTTER
    right = Frame(right_x, MARGIN_BOTTOM, COLUMN_WIDTH, FRAME_HEIGHT, id="right", leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
    full = Frame(MARGIN_X, MARGIN_BOTTOM, PAGE_SIZE[0] - (2 * MARGIN_X), FRAME_HEIGHT, id="full", leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)

    doc = ExamDocTemplate(str(output_path), pagesize=PAGE_SIZE, title=title or "Soru PDF", exam_title=title or "Soru PDF")
    doc.addPageTemplates(
        [
            PageTemplate(id="Questions", frames=[left, right], onPageEnd=draw_question_page),
            PageTemplate(id="Answers", frames=[full], onPageEnd=draw_answer_page),
        ]
    )
    return doc


def question_story(data, base_dir):
    story = []
    for question in data.get("sorular") or []:
        section_title = safe_text(question.get("_section_title")).strip()
        if section_title:
            if story:
                story.append(PageBreak())
            story.append(SectionMarker(section_title))
        story.append(question_flowable(question, base_dir))
    return story


def create_pdf_from_data(data, output_path, base_dir=None):
    base_dir = Path(base_dir or ".")
    doc = make_pdf_document(output_path, data.get("test_adi") or "Soru PDF")
    story = question_story(data, base_dir)
    story.extend(
        [
            NextPageTemplate("Answers"),
            PageBreak(),
            Paragraph("Cevap Anahtarı", STYLES["title"]),
        ]
    )
    story.extend(build_answer_key(data))
    doc.build(story)


def combine_sections(sections, test_title):
    combined_questions = []
    for section in sections:
        title = safe_text(section.get("title")).strip()
        manifests = section.get("manifests")
        if not manifests:
            manifests = [{"data": section.get("data") or {}, "base_dir": section.get("base_dir") or "."}]

        next_number = 1
        section_question_index = 0
        for manifest in manifests:
            data = manifest.get("data") or {}
            base_dir = str(manifest.get("base_dir") or ".")
            questions = data.get("sorular") or []

            for original_question in questions:
                question = copy.deepcopy(original_question)
                question["sira"] = next_number
                question["_base_dir"] = base_dir
                if section_question_index == 0 and title:
                    question["_section_title"] = title
                combined_questions.append(question)
                next_number += 1
                section_question_index += 1

    return {
        "test_adi": test_title or "Deneme Sınavı",
        "soru_sayisi": len(combined_questions),
        "sorular": combined_questions,
    }


def create_pdf_from_sections(sections, output_path, test_title="Deneme Sınavı"):
    data = combine_sections(sections, test_title)
    create_pdf_from_data(data, output_path)


def create_pdf(manifest_path, output_path):
    manifest_path = Path(manifest_path)
    with manifest_path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    create_pdf_from_data(data, output_path, manifest_path.parent)


def default_output_path(manifest_path):
    with Path(manifest_path).open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    title = safe_text(data.get("test_adi") or "soru_pdf")
    slug = re.sub(r"[^A-Za-z0-9ÇĞİÖŞÜçğıöşü]+", "_", title, flags=re.UNICODE).strip("_")
    return Path.cwd() / "output" / f"{slug or 'soru_pdf'}.pdf"


def main():
    parser = argparse.ArgumentParser(description="Manifest JSON dosyasından baskıya hazır soru PDF'i üretir.")
    parser.add_argument("manifest", help="manifest.json yolu")
    parser.add_argument("-o", "--output", help="Oluşturulacak PDF yolu")
    args = parser.parse_args()

    output = Path(args.output) if args.output else default_output_path(args.manifest)
    output.parent.mkdir(parents=True, exist_ok=True)
    create_pdf(args.manifest, output)
    print(output)


if __name__ == "__main__":
    main()
