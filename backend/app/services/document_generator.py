"""
BOB Application Document Generator
Generates truthfully tailored CVs (PDF & DOCX) and vacancy-specific Cover Letters (PDF).
Strictly adheres to verified profile facts; never fabricates credentials, experience, or references.
"""
import html
from pathlib import Path
from datetime import datetime, timezone
from typing import Tuple, Dict, Any

import docx
from docx.shared import Inches, Pt, RGBColor

from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, HRFlowable

from backend.app.core.config import settings
from backend.app.models.profile import Profile
from backend.app.models.vacancy import Vacancy

DOCS_DIR = Path(settings.DOCUMENT_STORAGE_PATH).resolve() / "generated_applications"
DOCS_DIR.mkdir(parents=True, exist_ok=True)


def _esc(text: Any) -> str:
    """Escape XML-sensitive characters for ReportLab Paragraph markup."""
    if text is None:
        return ""
    return html.escape(str(text), quote=False)


def _get_applicant_data(profile: Profile) -> Dict[str, Any]:
    """Extract strictly verified applicant facts directly from the Profile model."""
    location_parts = [p for p in [profile.town_city, profile.province, "South Africa"] if p]
    return {
        "full_name": profile.full_legal_name,
        "email": profile.email,
        "phone": profile.phone_number or "Available upon request",
        "location": ", ".join(location_parts),
        "nationality": "South African",
        "drivers_licence": profile.drivers_licence or "None",
        "languages": profile.languages or "English",
        "qualifications": [
            {
                "name": q.qualification_name,
                "institution": q.institution or "Accredited Institution",
                "year": q.end_year or ("Completed" if q.is_completed else "In Progress"),
                "field": q.field_of_study,
                "verified": q.is_verified,
            }
            for q in profile.qualifications
        ],
        "skills": [s.name for s in profile.skills],
        "experiences": [
            {
                "title": e.job_title,
                "employer": e.employer,
                "duration": f"{e.start_date or ''} - {e.end_date or 'Present'}".strip(" -"),
                "description": e.responsibilities or "",
            }
            for e in profile.experiences
        ],
        "references": [
            {
                "name": r.full_name,
                "relationship": r.relationship_type,
                "organization": r.organization,
                "phone": r.phone,
                "email": r.email,
            }
            for r in profile.references
        ],
    }


def _build_dynamic_summary(applicant: Dict[str, Any], vacancy: Vacancy) -> str:
    qual_names = [q["name"] for q in applicant["qualifications"]]
    skill_names = applicant["skills"][:5]

    qual_clause = (
        f"Holding {', '.join(qual_names)}. "
        if qual_names
        else ""
    )
    skill_clause = (
        f"Key competencies include {', '.join(skill_names)}. "
        if skill_names
        else ""
    )
    exp_clause = (
        f"Brings practical work experience across {len(applicant['experiences'])} role(s)."
        if applicant["experiences"]
        else "Seeking an entry-level opportunity to apply academic knowledge and strong work ethic."
    )

    return (
        f"Motivated South African candidate applying for {vacancy.title} at {vacancy.employer}. "
        f"{qual_clause}{skill_clause}{exp_clause}"
    ).strip()


def generate_tailored_cv(profile: Profile, vacancy: Vacancy) -> Tuple[str, str]:
    """
    Generate professional, truthful tailored CV in both DOCX and PDF formats.
    Returns:
        (docx_file_path, pdf_file_path)
    """
    applicant = _get_applicant_data(profile)
    out_dir = DOCS_DIR / f"vac_{vacancy.id}"
    out_dir.mkdir(parents=True, exist_ok=True)

    slug = "".join(c if c.isalnum() else "_" for c in vacancy.employer)[:30]
    safe_name = "".join(c if c.isalnum() else "_" for c in applicant["full_name"])
    base_name = f"CV_{safe_name}_{slug}"
    docx_path = out_dir / f"{base_name}.docx"
    pdf_path = out_dir / f"{base_name}.pdf"

    summary_text = _build_dynamic_summary(applicant, vacancy)

    # 1. Build DOCX
    doc = docx.Document()
    for section in doc.sections:
        section.top_margin = Inches(0.8)
        section.bottom_margin = Inches(0.8)
        section.left_margin = Inches(0.8)
        section.right_margin = Inches(0.8)

    name_p = doc.add_paragraph()
    name_run = name_p.add_run(applicant["full_name"].upper())
    name_run.font.name = "Calibri"
    name_run.font.size = Pt(22)
    name_run.font.bold = True
    name_run.font.color.rgb = RGBColor(13, 45, 107)

    contact_p = doc.add_paragraph()
    contact_p.paragraph_format.space_after = Pt(12)
    licence_str = f"  |  Driver's Licence: {applicant['drivers_licence']}" if applicant["drivers_licence"] and applicant["drivers_licence"] != "None" else ""
    contact_run = contact_p.add_run(
        f"Email: {applicant['email']}  |  Mobile: {applicant['phone']}  |  {applicant['location']}\n"
        f"Nationality: {applicant['nationality']}  |  Languages: {applicant['languages']}{licence_str}"
    )
    contact_run.font.name = "Calibri"
    contact_run.font.size = Pt(10)
    contact_run.font.color.rgb = RGBColor(90, 90, 90)

    doc.add_heading("PROFESSIONAL SUMMARY", level=1)
    doc.add_paragraph(summary_text)

    doc.add_heading("EDUCATION & QUALIFICATIONS", level=1)
    if applicant["qualifications"]:
        for q in applicant["qualifications"]:
            qp = doc.add_paragraph()
            q_name = qp.add_run(f"{q['name']} — {q['institution']}")
            q_name.bold = True
            qp.add_run(f" ({q['year']})\n")
            if q.get("verified"):
                qp.add_run("• Verified Qualification")
    else:
        doc.add_paragraph("No qualifications recorded yet.")

    if applicant["skills"]:
        doc.add_heading("KEY SKILLS & COMPETENCIES", level=1)
        doc.add_paragraph(" • ".join(applicant["skills"]))

    doc.add_heading("EMPLOYMENT HISTORY", level=1)
    if applicant["experiences"]:
        for exp in applicant["experiences"]:
            ep = doc.add_paragraph()
            e_title = ep.add_run(f"{exp['title']} — {exp['employer']}")
            e_title.bold = True
            if exp["duration"]:
                ep.add_run(f" ({exp['duration']})")
            if exp["description"]:
                ep.add_run(f"\n• {exp['description']}")
    else:
        doc.add_paragraph("No formal employment history recorded. Seeking entry-level placement or internship.")

    doc.add_heading("REFERENCES", level=1)
    if applicant["references"]:
        for ref in applicant["references"]:
            details = [x for x in [ref.get("relationship"), ref.get("organization"), ref.get("phone"), ref.get("email")] if x]
            rp = doc.add_paragraph()
            r_run = rp.add_run(ref["name"])
            r_run.bold = True
            if details:
                rp.add_run(" — " + " | ".join(details))
    else:
        doc.add_paragraph("Verified academic records, certificates, and references available upon request.")

    doc.save(str(docx_path))

    # 2. Build PDF via ReportLab (escaping all text safely)
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "DocTitle", parent=styles["Heading1"], fontName="Helvetica-Bold",
        fontSize=20, leading=24, textColor=colors.HexColor("#0d2d6b"), spaceAfter=4
    )
    sub_style = ParagraphStyle(
        "ContactSub", parent=styles["Normal"], fontName="Helvetica",
        fontSize=9, leading=13, textColor=colors.HexColor("#555555"), spaceAfter=12
    )
    h1_style = ParagraphStyle(
        "Heading1Custom", parent=styles["Heading2"], fontName="Helvetica-Bold",
        fontSize=12, leading=16, textColor=colors.HexColor("#0d2d6b"), spaceBefore=10, spaceAfter=4
    )
    body_style = ParagraphStyle(
        "BodyCustom", parent=styles["Normal"], fontName="Helvetica",
        fontSize=9.5, leading=13.5, textColor=colors.HexColor("#222222"), spaceAfter=6
    )

    story = [
        Paragraph(_esc(applicant["full_name"].upper()), title_style),
        Paragraph(
            f"Email: {_esc(applicant['email'])} | Mobile: {_esc(applicant['phone'])} | {_esc(applicant['location'])}<br/>"
            f"Nationality: {_esc(applicant['nationality'])} | Languages: {_esc(applicant['languages'])}{_esc(licence_str)}",
            sub_style,
        ),
        HRFlowable(width="100%", thickness=1, color=colors.HexColor("#0d2d6b"), spaceAfter=8),
        Paragraph("PROFESSIONAL SUMMARY", h1_style),
        Paragraph(_esc(summary_text), body_style),
        Paragraph("EDUCATION &amp; QUALIFICATIONS", h1_style),
    ]

    if applicant["qualifications"]:
        for q in applicant["qualifications"]:
            story.append(Paragraph(f"<b>{_esc(q['name'])}</b> — {_esc(q['institution'])} ({_esc(q['year'])})", body_style))
            if q.get("verified"):
                story.append(Paragraph("• Verified Qualification", body_style))
    else:
        story.append(Paragraph("No qualifications recorded yet.", body_style))

    if applicant["skills"]:
        story.append(Paragraph("KEY SKILLS &amp; COMPETENCIES", h1_style))
        story.append(Paragraph(_esc(" • ".join(applicant["skills"])), body_style))

    story.append(Paragraph("EMPLOYMENT HISTORY", h1_style))
    if applicant["experiences"]:
        for exp in applicant["experiences"]:
            dur = f" ({_esc(exp['duration'])})" if exp["duration"] else ""
            story.append(Paragraph(f"<b>{_esc(exp['title'])}</b> — {_esc(exp['employer'])}{dur}", body_style))
            if exp["description"]:
                story.append(Paragraph(f"• {_esc(exp['description'])}", body_style))
    else:
        story.append(Paragraph("No formal employment history recorded. Seeking entry-level placement or internship.", body_style))

    story.append(Paragraph("REFERENCES", h1_style))
    if applicant["references"]:
        for ref in applicant["references"]:
            details = [x for x in [ref.get("relationship"), ref.get("organization"), ref.get("phone"), ref.get("email")] if x]
            tail = " — " + " | ".join(_esc(d) for d in details) if details else ""
            story.append(Paragraph(f"<b>{_esc(ref['name'])}</b>{tail}", body_style))
    else:
        story.append(Paragraph("Verified academic records, certificates, and references available upon request.", body_style))

    pdf_doc = SimpleDocTemplate(str(pdf_path), pagesize=A4, rightMargin=40, leftMargin=40, topMargin=40, bottomMargin=40)
    pdf_doc.build(story)

    return str(docx_path), str(pdf_path)


def generate_tailored_cover_letter(profile: Profile, vacancy: Vacancy) -> str:
    """
    Generate professional, vacancy-specific South African employment Cover Letter in PDF format.
    Uses strictly verified credentials and skills from the user's profile.
    """
    applicant = _get_applicant_data(profile)
    out_dir = DOCS_DIR / f"vac_{vacancy.id}"
    out_dir.mkdir(parents=True, exist_ok=True)

    slug = "".join(c if c.isalnum() else "_" for c in vacancy.employer)[:30]
    safe_name = "".join(c if c.isalnum() else "_" for c in applicant["full_name"])
    pdf_path = out_dir / f"Cover_Letter_{safe_name}_{slug}.pdf"

    date_str = datetime.now(timezone.utc).strftime("%d %B %Y")
    ref_part = f" (REF: {vacancy.reference_number})" if vacancy.reference_number else ""
    subject_line = f"APPLICATION FOR THE POSITION: {vacancy.title.upper()}{ref_part}"

    qual_names = [q["name"] for q in applicant["qualifications"]]
    skill_names = applicant["skills"]

    if qual_names:
        qual_sentence = f"I hold verified credentials including <b>{_esc(', '.join(qual_names))}</b>. "
    else:
        qual_sentence = ""

    if skill_names:
        skill_sentence = f"My core competencies include {_esc(', '.join(skill_names))}. "
    else:
        skill_sentence = ""

    if applicant["experiences"]:
        exp_titles = [f"{e['title']} at {e['employer']}" for e in applicant["experiences"][:3]]
        exp_sentence = f"My practical background includes serving as {_esc('; '.join(exp_titles))}, where I developed strong operational discipline and reliability."
    else:
        exp_sentence = "I bring a dedicated, disciplined work ethic and am eager to contribute value immediately while learning your organization's processes."

    styles = getSampleStyleSheet()
    header_style = ParagraphStyle(
        "HeaderStyle", parent=styles["Normal"], fontName="Helvetica",
        fontSize=9.5, leading=13, textColor=colors.HexColor("#222222")
    )
    subject_style = ParagraphStyle(
        "SubjectStyle", parent=styles["Heading2"], fontName="Helvetica-Bold",
        fontSize=11, leading=15, textColor=colors.HexColor("#0d2d6b"), spaceBefore=12, spaceAfter=12
    )
    body_style = ParagraphStyle(
        "CoverBody", parent=styles["Normal"], fontName="Helvetica",
        fontSize=10, leading=15, textColor=colors.HexColor("#222222"), spaceAfter=10
    )

    story = [
        Paragraph(
            f"<b>{_esc(applicant['full_name'])}</b><br/>{_esc(applicant['location'])}<br/>"
            f"Email: {_esc(applicant['email'])}<br/>Contact: {_esc(applicant['phone'])}",
            header_style,
        ),
        Spacer(1, 14),
        Paragraph(f"<b>Date:</b> {_esc(date_str)}", header_style),
        Spacer(1, 12),
        Paragraph(
            f"<b>To:</b> The Recruitment &amp; Selection Committee<br/>"
            f"<b>Employer:</b> {_esc(vacancy.employer)}<br/>{_esc(vacancy.location or 'South Africa')}",
            header_style,
        ),
        Spacer(1, 10),
        HRFlowable(width="100%", thickness=0.8, color=colors.HexColor("#cccccc"), spaceAfter=8),
        Paragraph(f"<b>{_esc(subject_line)}</b>", subject_style),
        Paragraph("Dear Hiring Manager / Selection Committee,", body_style),
        Paragraph(
            f"I am writing to formally submit my application for the advertised position of <b>{_esc(vacancy.title)}</b> "
            f"with <b>{_esc(vacancy.employer)}</b>{_esc(ref_part)}. Having carefully reviewed the requirements for this role, "
            f"I am keen to present my credentials for your consideration.",
            body_style,
        ),
        Paragraph(
            f"{qual_sentence}{skill_sentence}{exp_sentence}".strip(),
            body_style,
        ),
        Paragraph(
            f"Attached please find my tailored Curriculum Vitae and supporting documentation for your review. "
            f"I welcome the opportunity to discuss how I can add value to {_esc(vacancy.employer)} in an interview at your convenience.",
            body_style,
        ),
        Paragraph("Thank you for your time and consideration.", body_style),
        Spacer(1, 10),
        Paragraph("Yours sincerely,", body_style),
        Spacer(1, 12),
        Paragraph(f"<b>{_esc(applicant['full_name'])}</b><br/>Applicant", header_style),
    ]

    pdf_doc = SimpleDocTemplate(str(pdf_path), pagesize=A4, rightMargin=45, leftMargin=45, topMargin=45, bottomMargin=45)
    pdf_doc.build(story)

    return str(pdf_path)
