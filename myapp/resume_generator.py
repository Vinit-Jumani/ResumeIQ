"""ATS-readable, job-ready PDF and DOCX resume export with embedded fonts and clickable links."""
from __future__ import annotations

import os
from urllib.parse import urlparse
from xml.sax.saxutils import escape

import reportlab
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    HRFlowable,
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

_FONT_CACHE: tuple[str, str, str, str] | None = None


def _register_pdf_fonts() -> tuple[str, str, str, str]:
    """Register a clean, embedded TrueType font family on Windows or Linux."""
    global _FONT_CACHE
    if _FONT_CACHE is not None:
        return _FONT_CACHE

    candidates = []
    win_fonts = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    if os.path.isdir(win_fonts):
        candidates.append((
            "ResumeSans",
            os.path.join(win_fonts, "calibri.ttf"),
            os.path.join(win_fonts, "calibrib.ttf"),
            os.path.join(win_fonts, "calibrii.ttf"),
            os.path.join(win_fonts, "calibriz.ttf"),
        ))
        candidates.append((
            "ResumeArial",
            os.path.join(win_fonts, "arial.ttf"),
            os.path.join(win_fonts, "arialbd.ttf"),
            os.path.join(win_fonts, "ariali.ttf"),
            os.path.join(win_fonts, "arialbi.ttf"),
        ))

    rl_fonts = os.path.join(os.path.dirname(reportlab.__file__), "fonts")
    candidates.append((
        "ResumeVera",
        os.path.join(rl_fonts, "Vera.ttf"),
        os.path.join(rl_fonts, "VeraBd.ttf"),
        os.path.join(rl_fonts, "VeraIt.ttf"),
        os.path.join(rl_fonts, "VeraBI.ttf"),
    ))

    for prefix, reg_p, bold_p, ital_p, bi_p in candidates:
        if os.path.exists(reg_p) and os.path.exists(bold_p):
            reg_name = f"{prefix}-Regular"
            bold_name = f"{prefix}-Bold"
            ital_name = f"{prefix}-Italic"
            bi_name = f"{prefix}-BoldItalic"
            pdfmetrics.registerFont(TTFont(reg_name, reg_p))
            pdfmetrics.registerFont(TTFont(bold_name, bold_p))
            pdfmetrics.registerFont(TTFont(ital_name, ital_p if os.path.exists(ital_p) else reg_p))
            pdfmetrics.registerFont(TTFont(bi_name, bi_p if os.path.exists(bi_p) else bold_p))
            pdfmetrics.registerFontFamily(
                prefix, normal=reg_name, bold=bold_name, italic=ital_name, boldItalic=bi_name
            )
            _FONT_CACHE = (reg_name, bold_name, ital_name, bi_name)
            return _FONT_CACHE

    _FONT_CACHE = ("Helvetica", "Helvetica-Bold", "Helvetica-Oblique", "Helvetica-BoldOblique")
    return _FONT_CACHE


def _clean(value):
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return ", ".join(_clean(x) for x in value if _clean(x))
    if isinstance(value, dict):
        # Safety fallback: never serialize a Python dict literal into a resume.
        parts = [_clean(v) for v in value.values() if _clean(v)]
        return " — ".join(parts)
    return str(value).strip()


def _safe_url(url):
    url = _clean(url)
    if not url:
        return ""
    if url.startswith("www."):
        url = "https://" + url
    if "github.com/" in url.lower() and not url.lower().startswith(("http://", "https://")):
        url = "https://" + url.lstrip("/")
    if "linkedin.com/" in url.lower() and not url.lower().startswith(("http://", "https://")):
        url = "https://" + url.lstrip("/")
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https", "mailto"}:
        return ""
    return url


def _is_github_repo_url(url: str) -> bool:
    low = (url or "").lower()
    if "github.com/" not in low:
        return False
    parts = [p for p in urlparse(low).path.split("/") if p]
    return len(parts) >= 2


def _profile_links(content):
    """Return ONLY personal profile links for the header bar (no project repo/demo links)."""
    links = []
    for key, label in (("email", "Email"), ("linkedin", "LinkedIn"), ("github", "GitHub"), ("website", "Portfolio")):
        value = _clean(content.get(key))
        if not value:
            continue
        if key == "github" and _is_github_repo_url(value):
            parts = [p for p in urlparse(_safe_url(value)).path.split("/") if p]
            value = f"https://github.com/{parts[0]}" if parts else ""
            if not value:
                continue
        url = "mailto:" + value if key == "email" and "@" in value else _safe_url(value)
        if url and all(existing["url"] != url for existing in links):
            visible_label = value if key == "email" else label
            links.append({"label": visible_label, "url": url})

    ignored_labels = {"live demo", "demo", "live", "github repository", "repository", "repo", "source code"}
    for item in content.get("links", []) or []:
        if isinstance(item, dict):
            url = _safe_url(item.get("url"))
            label = _clean(item.get("label")) or url
            if not url or _is_github_repo_url(url) or label.lower() in ignored_labels:
                continue
            if "linkedin.com" in url.lower() or "github.com" in url.lower():
                continue
            if all(existing["url"] != url for existing in links):
                links.append({"label": label, "url": url})
    return links


def _projects(content):
    result = []
    seen = set()
    for project in content.get("projects", []) or []:
        if isinstance(project, str):
            item = {"name": project, "technologies": [], "description": [], "github": "", "demo": ""}
        elif isinstance(project, dict):
            item = project
        else:
            continue
        name = _clean(item.get("name"))
        marker = name.casefold()
        if not name or marker in seen:
            continue
        seen.add(marker)
        desc = item.get("description", []) or []
        if isinstance(desc, str):
            desc = [desc]
        result.append({
            "name": name,
            "technologies": item.get("technologies", []) or [],
            "description": [str(d).strip() for d in desc if str(d).strip()],
            "github": _clean(item.get("github")),
            "demo": _clean(item.get("demo")),
        })
    return result


def _experience_entries(content):
    entries = []
    seen = set()
    for item in content.get("experience_training", []) or []:
        if isinstance(item, dict):
            role = _clean(item.get("role") or item.get("title"))
            company = _clean(item.get("company") or item.get("organization") or item.get("institute"))
            dates = _clean(item.get("dates") or item.get("duration") or item.get("period"))
            desc = item.get("description") or item.get("bullets") or []
            if isinstance(desc, str):
                desc = [desc]
            bullets = [_clean(d) for d in desc if _clean(d)]
            header = " — ".join(p for p in (role, company) if p)
            if not (header or bullets):
                continue
            marker = f"{header}|{dates}".casefold()
            if marker not in seen:
                seen.add(marker)
                entries.append({"header": header, "dates": dates, "bullets": bullets})
        else:
            text = _clean(item)
            if text and text.casefold() not in seen:
                seen.add(text.casefold())
                entries.append({"header": "", "dates": "", "bullets": [text]})
    return entries


def _education_entries(content):
    entries = []
    seen = set()
    for item in content.get("education", []) or []:
        if isinstance(item, dict):
            degree = _clean(item.get("degree") or item.get("qualification"))
            institution = _clean(item.get("institution") or item.get("university") or item.get("college"))
            dates = _clean(item.get("dates") or item.get("year"))
            grade = _clean(item.get("grade") or item.get("cgpa"))
            title = degree
            if grade and grade.lower() not in title.lower():
                title = f"{title} ({grade})" if title else grade
            if not (title or institution):
                continue
            marker = f"{title}|{institution}|{dates}".casefold()
            if marker not in seen:
                seen.add(marker)
                entries.append({"title": title, "institution": institution, "dates": dates})
        else:
            text = _clean(item)
            if text and text.casefold() not in seen:
                seen.add(text.casefold())
                entries.append({"title": text, "institution": "", "dates": ""})
    return entries


# ---------------------------------------------------------------------------
# DOCX Export
# ---------------------------------------------------------------------------

def _add_docx_hyperlink(paragraph, text, url):
    url = _safe_url(url)
    if not url:
        paragraph.add_run(text)
        return
    relationship_id = paragraph.part.relate_to(
        url,
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink",
        is_external=True,
    )
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), relationship_id)
    run = OxmlElement("w:r")
    properties = OxmlElement("w:rPr")
    color = OxmlElement("w:color")
    color.set(qn("w:val"), "1E4B9E")
    properties.append(color)
    underline = OxmlElement("w:u")
    underline.set(qn("w:val"), "single")
    properties.append(underline)
    run.append(properties)
    text_node = OxmlElement("w:t")
    text_node.text = text
    run.append(text_node)
    hyperlink.append(run)
    paragraph._p.append(hyperlink)


def _add_docx_bottom_border(paragraph, color_hex="CBD5E1"):
    pPr = paragraph._p.get_or_add_pPr()
    pBdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "6")
    bottom.set(qn("w:space"), "3")
    bottom.set(qn("w:color"), color_hex)
    pBdr.append(bottom)
    pPr.append(pBdr)


def _add_docx_section(doc, title):
    heading = doc.add_paragraph()
    heading.paragraph_format.space_before = Pt(11)
    heading.paragraph_format.space_after = Pt(5)
    heading.paragraph_format.keep_with_next = True
    run = heading.add_run(title.upper())
    run.bold = True
    run.font.name = "Calibri"
    run.font.size = Pt(10.5)
    run.font.color.rgb = RGBColor(15, 31, 61)
    _add_docx_bottom_border(heading, "B8C7DE")
    return heading


def generate_resume_docx(resume_content, output_path):
    content = resume_content or {}
    doc = Document()
    section = doc.sections[0]
    section.top_margin = Inches(0.55)
    section.bottom_margin = Inches(0.55)
    section.left_margin = Inches(0.65)
    section.right_margin = Inches(0.65)
    usable_width = Inches(8.27 - 1.3)  # A4 / Letter safe right tab stop

    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(10)
    normal.font.color.rgb = RGBColor(30, 41, 59)
    normal.paragraph_format.space_after = Pt(3)
    normal.paragraph_format.line_spacing = 1.15

    name = _clean(content.get("name"))
    if name:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_after = Pt(2)
        run = p.add_run(name)
        run.bold = True
        run.font.name = "Calibri"
        run.font.size = Pt(20)
        run.font.color.rgb = RGBColor(15, 31, 61)

    contact_parts = [_clean(content.get(k)) for k in ("phone", "location") if _clean(content.get(k))]
    if contact_parts:
        p = doc.add_paragraph("  ·  ".join(contact_parts))
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_after = Pt(2)
        for run in p.runs:
            run.font.size = Pt(9.5)
            run.font.color.rgb = RGBColor(71, 85, 105)

    links = _profile_links(content)
    if links:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.space_after = Pt(6)
        for index, link in enumerate(links):
            if index:
                sep = p.add_run("  |  ")
                sep.font.size = Pt(9.5)
                sep.font.color.rgb = RGBColor(148, 163, 184)
            _add_docx_hyperlink(p, link["label"], link["url"])

    summary = _clean(content.get("professional_summary"))
    if summary:
        _add_docx_section(doc, "Professional Summary")
        doc.add_paragraph(summary)

    skills = content.get("technical_skills", []) or []
    if skills:
        _add_docx_section(doc, "Technical Skills")
        doc.add_paragraph(_clean(skills))

    exp_entries = _experience_entries(content)
    if exp_entries:
        _add_docx_section(doc, "Experience & Training")
        for entry in exp_entries:
            if entry["header"]:
                p = doc.add_paragraph()
                p.paragraph_format.space_before = Pt(4)
                p.paragraph_format.space_after = Pt(2)
                p.paragraph_format.keep_with_next = True
                p.paragraph_format.tab_stops.add_tab_stop(usable_width, WD_TAB_ALIGNMENT.RIGHT)
                r_head = p.add_run(entry["header"])
                r_head.bold = True
                r_head.font.size = Pt(10.5)
                if entry["dates"]:
                    p.add_run("\t")
                    r_dt = p.add_run(entry["dates"])
                    r_dt.italic = True
                    r_dt.font.size = Pt(9.5)
                    r_dt.font.color.rgb = RGBColor(71, 85, 105)
            for bullet in entry["bullets"]:
                bp = doc.add_paragraph(bullet, style="List Bullet")
                bp.paragraph_format.space_after = Pt(2)

    projects = _projects(content)
    if projects:
        _add_docx_section(doc, "Projects")
        for project in projects:
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(5)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.keep_with_next = True
            p.paragraph_format.tab_stops.add_tab_stop(usable_width, WD_TAB_ALIGNMENT.RIGHT)
            r_name = p.add_run(project["name"])
            r_name.bold = True
            r_name.font.size = Pt(10.5)
            r_name.font.color.rgb = RGBColor(15, 31, 61)
            if project["github"] or project["demo"]:
                p.add_run("\t")
                if project["github"]:
                    _add_docx_hyperlink(p, "GitHub", project["github"])
                if project["github"] and project["demo"]:
                    p.add_run(" | ")
                if project["demo"]:
                    _add_docx_hyperlink(p, "Live Demo", project["demo"])

            if project["technologies"]:
                tp = doc.add_paragraph()
                tp.paragraph_format.space_after = Pt(2)
                tr1 = tp.add_run("Tech Stack: ")
                tr1.bold = True
                tr1.font.size = Pt(9.5)
                tr1.font.color.rgb = RGBColor(71, 85, 105)
                tr2 = tp.add_run(_clean(project["technologies"]))
                tr2.font.size = Pt(9.5)
                tr2.font.color.rgb = RGBColor(71, 85, 105)

            for desc in project["description"]:
                bp = doc.add_paragraph(desc, style="List Bullet")
                bp.paragraph_format.space_after = Pt(2)

    edu_entries = _education_entries(content)
    if edu_entries:
        _add_docx_section(doc, "Education")
        for entry in edu_entries:
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(3)
            p.paragraph_format.space_after = Pt(1)
            p.paragraph_format.tab_stops.add_tab_stop(usable_width, WD_TAB_ALIGNMENT.RIGHT)
            r_deg = p.add_run(entry["title"])
            r_deg.bold = True
            r_deg.font.size = Pt(10)
            if entry["dates"]:
                p.add_run("\t")
                r_dt = p.add_run(entry["dates"])
                r_dt.italic = True
                r_dt.font.size = Pt(9.5)
                r_dt.font.color.rgb = RGBColor(71, 85, 105)
            if entry["institution"]:
                ip = doc.add_paragraph(entry["institution"])
                ip.paragraph_format.space_after = Pt(3)
                for run in ip.runs:
                    run.font.size = Pt(9.5)
                    run.font.color.rgb = RGBColor(71, 85, 105)

    for title, key in (("Certifications", "certifications"), ("Languages", "languages")):
        values = content.get(key, []) or []
        if values:
            _add_docx_section(doc, title)
            if key == "languages":
                doc.add_paragraph(_clean(values))
            else:
                for item in values:
                    val = _clean(item)
                    if val:
                        doc.add_paragraph(val, style="List Bullet")

    doc.save(output_path)


# ---------------------------------------------------------------------------
# PDF Export (with embedded TrueType fonts & recruiter-ready layout)
# ---------------------------------------------------------------------------

def _paragraph(text, style):
    return Paragraph(text or "", style)


def _split_row(left_flowable, right_flowable, usable_width):
    tbl = Table([[left_flowable, right_flowable]], colWidths=[usable_width * 0.72, usable_width * 0.28])
    tbl.setStyle(TableStyle([
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
        ("VALIGN", (0, 0), (-1, -1), "BASELINE"),
    ]))
    return tbl


def generate_resume_pdf(resume_content, output_path):
    content = resume_content or {}
    font_reg, font_bold, font_ital, _ = _register_pdf_fonts()

    margin_x = 15 * mm
    usable_width = A4[0] - (2 * margin_x)

    doc = SimpleDocTemplate(
        output_path,
        pagesize=A4,
        rightMargin=margin_x,
        leftMargin=margin_x,
        topMargin=13 * mm,
        bottomMargin=13 * mm,
        title=(_clean(content.get("name")) or "Resume") + " - ResumeIQ",
        author="ResumeIQ",
    )
    base = getSampleStyleSheet()
    navy = colors.HexColor("#0f1f3d")
    blue = colors.HexColor("#1e4b9e")
    slate = colors.HexColor("#475569")
    body_ink = colors.HexColor("#1e293b")
    rule_col = colors.HexColor("#cbd5e1")

    name_style = ParagraphStyle(
        "RName", parent=base["Title"], fontName=font_bold, fontSize=20, leading=24,
        alignment=TA_CENTER, textColor=navy, spaceAfter=3,
    )
    contact_style = ParagraphStyle(
        "RContact", parent=base["BodyText"], fontName=font_reg, fontSize=9.2, leading=12.5,
        alignment=TA_CENTER, textColor=slate, spaceAfter=3,
    )
    heading_style = ParagraphStyle(
        "RHeading", parent=base["Heading2"], fontName=font_bold, fontSize=10.2, leading=13,
        textColor=navy, spaceBefore=9, spaceAfter=2, keepWithNext=True,
    )
    body_style = ParagraphStyle(
        "RBody", parent=base["BodyText"], fontName=font_reg, fontSize=9.5, leading=13.2,
        textColor=body_ink, spaceAfter=3,
    )
    bullet_style = ParagraphStyle(
        "RBullet", parent=body_style, leftIndent=11, firstLineIndent=-8, spaceAfter=2.5,
    )
    item_title_style = ParagraphStyle(
        "RItemTitle", parent=body_style, fontName=font_bold, fontSize=10, leading=13.2,
        textColor=navy, spaceAfter=1,
    )
    date_right_style = ParagraphStyle(
        "RDateRight", parent=body_style, fontName=font_ital, fontSize=9, leading=12,
        alignment=TA_RIGHT, textColor=slate, spaceAfter=1,
    )
    link_right_style = ParagraphStyle(
        "RLinkRight", parent=body_style, fontName=font_reg, fontSize=9, leading=12,
        alignment=TA_RIGHT, textColor=blue, spaceAfter=1,
    )
    sub_muted_style = ParagraphStyle(
        "RSubMuted", parent=body_style, fontName=font_reg, fontSize=9, leading=12,
        textColor=slate, spaceAfter=3,
    )

    story = []

    name = escape(_clean(content.get("name")))
    if name:
        story.append(_paragraph(name, name_style))

    contact = [escape(_clean(content.get(k))) for k in ("phone", "location") if _clean(content.get(k))]
    if contact:
        story.append(_paragraph(" &nbsp;&middot;&nbsp; ".join(contact), contact_style))

    links = _profile_links(content)
    if links:
        link_markup = []
        for item in links:
            url = _safe_url(item["url"])
            if url:
                link_markup.append(
                    f'<link href="{escape(url, {chr(34): "&quot;"})}" color="#1e4b9e">{escape(item["label"])}</link>'
                )
        if link_markup:
            story.append(_paragraph(" &nbsp;|&nbsp; ".join(link_markup), contact_style))

    story.append(HRFlowable(width="100%", thickness=0.9, color=navy, spaceBefore=4, spaceAfter=4))

    def add_section(title):
        story.append(_paragraph(escape(title.upper()), heading_style))
        story.append(HRFlowable(width="100%", thickness=0.5, color=rule_col, spaceAfter=5))

    summary = _clean(content.get("professional_summary"))
    if summary:
        add_section("Professional Summary")
        story.append(_paragraph(escape(summary), body_style))

    skills = content.get("technical_skills", []) or []
    if skills:
        add_section("Technical Skills")
        story.append(_paragraph(escape(_clean(skills)), body_style))

    exp_entries = _experience_entries(content)
    if exp_entries:
        add_section("Experience & Training")
        for entry in exp_entries:
            block = []
            if entry["header"]:
                left = _paragraph(escape(entry["header"]), item_title_style)
                right = _paragraph(escape(entry["dates"]), date_right_style) if entry["dates"] else _paragraph("", date_right_style)
                block.append(_split_row(left, right, usable_width))
            for bullet in entry["bullets"]:
                block.append(_paragraph("&#8226;&nbsp; " + escape(bullet), bullet_style))
            block.append(Spacer(1, 3))
            story.append(KeepTogether(block))

    projects = _projects(content)
    if projects:
        add_section("Projects")
        for project in projects:
            block = []
            right_links = []
            if project["github"]:
                gh_url = _safe_url(project["github"])
                if gh_url:
                    right_links.append(f'<link href="{escape(gh_url, {chr(34): "&quot;"})}" color="#1e4b9e">GitHub</link>')
            if project["demo"]:
                demo_url = _safe_url(project["demo"])
                if demo_url:
                    right_links.append(f'<link href="{escape(demo_url, {chr(34): "&quot;"})}" color="#1e4b9e">Live Demo</link>')

            left = _paragraph(escape(project["name"]), item_title_style)
            right = _paragraph(" &nbsp;|&nbsp; ".join(right_links), link_right_style) if right_links else _paragraph("", link_right_style)
            block.append(_split_row(left, right, usable_width))

            if project["technologies"]:
                block.append(_paragraph("<b>Tech Stack:</b> " + escape(_clean(project["technologies"])), sub_muted_style))
            for desc in project["description"]:
                block.append(_paragraph("&#8226;&nbsp; " + escape(desc), bullet_style))
            block.append(Spacer(1, 3))
            story.append(KeepTogether(block))

    edu_entries = _education_entries(content)
    if edu_entries:
        add_section("Education")
        for entry in edu_entries:
            block = []
            left = _paragraph(escape(entry["title"]), item_title_style)
            right = _paragraph(escape(entry["dates"]), date_right_style) if entry["dates"] else _paragraph("", date_right_style)
            block.append(_split_row(left, right, usable_width))
            if entry["institution"]:
                block.append(_paragraph(escape(entry["institution"]), sub_muted_style))
            story.append(KeepTogether(block))

    for title, key in (("Certifications", "certifications"), ("Languages", "languages")):
        values = content.get(key, []) or []
        if values:
            add_section(title)
            if key == "languages":
                story.append(_paragraph(escape(_clean(values)), body_style))
            else:
                for item in values:
                    val = _clean(item)
                    if val:
                        story.append(_paragraph("&#8226;&nbsp; " + escape(val), bullet_style))

    def footer(canvas, document):
        if document.page > 1:
            canvas.saveState()
            canvas.setFont(font_reg, 7.5)
            canvas.setFillColor(colors.HexColor("#94a3b8"))
            canvas.drawRightString(A4[0] - margin_x, 7 * mm, f"Page {document.page}")
            canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
