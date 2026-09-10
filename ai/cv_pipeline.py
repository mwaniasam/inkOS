"""
CV and cover letter generation on your own GPU.

Runs against Ollama on localhost. No API key, no per-token cost, no internet
needed. On an RTX 5060 with 8GB VRAM a 7B model at Q4 generates a full CV in
roughly 10 to 20 seconds.

Setup, once:
    curl -fsSL https://ollama.com/install.sh | sh
    ollama pull qwen2.5:7b-instruct-q4_K_M

Why this is the moat: the shop next door pays a person 40 minutes to write a
CV, or pays an API per request. You pay electricity. That is why you can charge
KSh 400 and still make more per hour than they do at KSh 1,500.

IMPORTANT: this drafts. You edit before delivery, every single time. One bad
CV circulating in a class WhatsApp group undoes a month of marketing, and the
model does not know that Kenyan employers expect a referees section.
"""

from __future__ import annotations

import json
import textwrap
from dataclasses import dataclass, field
from typing import Optional

import urllib.request
import urllib.error

OLLAMA_URL = "http://localhost:11434/api/generate"
MODEL = "qwen2.5:7b-instruct-q4_K_M"


# ----------------------------------------------------------------------
# Intake
# ----------------------------------------------------------------------
@dataclass
class Intake:
    """
    What you collect from the student. Send this list as one WhatsApp message
    and let them reply in one block. Do not make it a form with 15 questions,
    they will abandon it.
    """
    name: str = ""
    phone: str = ""
    email: str = ""
    course: str = ""
    university: str = "Jomo Kenyatta University of Agriculture and Technology"
    year: str = ""
    graduation: str = ""
    target_role: str = ""
    target_company: str = ""
    skills: list[str] = field(default_factory=list)
    experience: list[str] = field(default_factory=list)
    projects: list[str] = field(default_factory=list)
    achievements: list[str] = field(default_factory=list)
    referees: list[str] = field(default_factory=list)
    job_ad: str = ""

    @classmethod
    def prompt_text(cls) -> str:
        """The exact message to send a CV customer."""
        return textwrap.dedent("""
            To write your CV I need these. Reply in one message, numbered.

            1. Full name
            2. Phone and email
            3. Course, year, expected graduation
            4. Role you are applying for
            5. Skills (technical and software)
            6. Any work, attachment or internship (where, when, what you did)
            7. Projects, coursework or clubs worth mentioning
            8. Awards, scholarships, leadership positions
            9. Two referees (name, title, phone) or say SKIP
            10. Paste the job advert if you have one

            Whatever you do not have, write NONE. It is fine.
        """).strip()


# ----------------------------------------------------------------------
# Ollama transport
# ----------------------------------------------------------------------
def _ollama(prompt: str, system: str = "", temperature: float = 0.4,
            model: str = MODEL, timeout: int = 180) -> str:
    payload = {
        "model": model,
        "prompt": prompt,
        "system": system,
        "stream": False,
        "options": {"temperature": temperature, "num_predict": 1600},
    }
    req = urllib.request.Request(
        OLLAMA_URL,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read()).get("response", "").strip()
    except urllib.error.URLError as e:
        raise RuntimeError(
            f"Cannot reach Ollama at {OLLAMA_URL}. Is it running? "
            f"Start it with: ollama serve   ({e})"
        ) from e


def ollama_available() -> bool:
    try:
        with urllib.request.urlopen("http://localhost:11434/api/tags", timeout=3):
            return True
    except Exception:
        return False


# ----------------------------------------------------------------------
# Prompts
# ----------------------------------------------------------------------
CV_SYSTEM = textwrap.dedent("""
    You write CVs for Kenyan university students and recent graduates.

    Hard rules:
    - Never invent experience, grades, employers, dates or skills. If a section
      has no input, omit the section entirely. A short honest CV beats a padded
      one and a student caught with a fabricated CV loses the job.
    - Bullets start with a past-tense action verb and state a concrete outcome.
      "Built a stock tracking sheet that cut weekly stock-take from 3 hours to
      40 minutes" not "Responsible for various duties".
    - Kenyan convention: include a Referees section if referees were supplied.
      Do not include photos, marital status, religion, or national ID number.
    - One page for students with under two years of experience. Two maximum.
    - Plain text output. No markdown, no tables, no emoji. It must survive an
      ATS parser and copy cleanly into Word.
    - Write in clear plain English. No inflated corporate language.

    Structure:
    NAME
    phone | email | location
    PROFESSIONAL SUMMARY (2-3 lines, tailored to the target role)
    EDUCATION
    TECHNICAL SKILLS
    EXPERIENCE (omit if none)
    PROJECTS (omit if none)
    ACHIEVEMENTS (omit if none)
    REFEREES (omit if none supplied)
""").strip()

COVER_SYSTEM = textwrap.dedent("""
    You write cover letters for Kenyan students and graduates.

    Hard rules:
    - Never invent experience or claims not in the candidate's information.
    - Maximum 300 words. Hiring managers do not read past that.
    - Three paragraphs: why this specific role and organisation, the strongest
      relevant evidence from their background, a direct closing.
    - No "I am writing to express my keen interest". Open with something real.
    - Plain text, no markdown.
""").strip()

ATS_SYSTEM = textwrap.dedent("""
    You review a CV against a job advertisement and report honestly.

    Output exactly these sections:
    MATCH SCORE: n/10
    MISSING KEYWORDS: terms in the advert absent from the CV
    WEAK BULLETS: bullets with no measurable outcome, quoted
    FIXES: specific rewrites the candidate could make

    Only suggest changes the candidate can honestly make from their real
    background. Never suggest adding a skill or experience they do not have.
""").strip()


# ----------------------------------------------------------------------
# Generation
# ----------------------------------------------------------------------
def _intake_block(i: Intake) -> str:
    def lst(x): return "\n".join(f"  - {v}" for v in x) if x else "  NONE"
    return textwrap.dedent(f"""
        Name: {i.name or 'NOT GIVEN'}
        Contact: {i.phone} | {i.email}
        Course: {i.course}
        University: {i.university}
        Year / graduation: {i.year} / {i.graduation}
        Target role: {i.target_role or 'general application'}
        Target organisation: {i.target_company or 'not specified'}

        Skills:
        {lst(i.skills)}

        Experience:
        {lst(i.experience)}

        Projects:
        {lst(i.projects)}

        Achievements:
        {lst(i.achievements)}

        Referees:
        {lst(i.referees)}
    """).strip()


def generate_cv(intake: Intake, pages: int = 1) -> str:
    job = f"\n\nTarget job advert:\n{intake.job_ad}" if intake.job_ad else ""
    prompt = (
        f"Write a {pages}-page CV from this information.\n\n"
        f"{_intake_block(intake)}{job}\n\n"
        "Output the CV only. No commentary before or after."
    )
    return _ollama(prompt, CV_SYSTEM, temperature=0.3)


def generate_cover_letter(intake: Intake) -> str:
    job = f"\n\nJob advert:\n{intake.job_ad}" if intake.job_ad else ""
    prompt = (
        f"Write a cover letter for this candidate.\n\n"
        f"{_intake_block(intake)}{job}\n\n"
        "Output the letter only."
    )
    return _ollama(prompt, COVER_SYSTEM, temperature=0.5)


def ats_review(cv_text: str, job_ad: str) -> str:
    """
    Sell this as a standalone service. The student brings their own CV, you
    run this, you deliver a report and the fixes. Takes 3 minutes of your time.
    """
    prompt = f"JOB ADVERT:\n{job_ad}\n\n---\n\nCV:\n{cv_text}"
    return _ollama(prompt, ATS_SYSTEM, temperature=0.2)


def generate_attachment_pack(intake: Intake, companies: list[str]) -> dict[str, str]:
    """
    The attachment season product. Every third-year at JKUAT needs industrial
    attachment and they all apply to 3 to 5 companies with the same CV and a
    different letter each time.

    One CV plus N tailored letters. Sells for KSh 1,200 and takes you about
    12 minutes once the intake is collected.
    """
    out = {"cv": generate_cv(intake, pages=1)}
    for company in companies:
        i = Intake(**{**intake.__dict__, "target_company": company})
        out[f"letter_{company.lower().replace(' ', '_')}"] = generate_cover_letter(i)
    return out


# ----------------------------------------------------------------------
# Export to DOCX
# ----------------------------------------------------------------------
def to_docx(text: str, path: str, name: str = "") -> str:
    """
    Plain text into a clean Word document. Students want the .docx so they can
    edit it later, and delivering an editable file is a differentiator on its
    own. Most shops hand over a PDF and the student cannot fix a typo.
    """
    from docx import Document
    from docx.shared import Pt, Inches, RGBColor
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    doc = Document()

    for section in doc.sections:
        section.top_margin = Inches(0.6)
        section.bottom_margin = Inches(0.6)
        section.left_margin = Inches(0.7)
        section.right_margin = Inches(0.7)

    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10.5)
    style.paragraph_format.space_after = Pt(3)

    lines = [l.rstrip() for l in text.split("\n")]
    known_headings = {
        "PROFESSIONAL SUMMARY", "SUMMARY", "EDUCATION", "TECHNICAL SKILLS",
        "SKILLS", "EXPERIENCE", "WORK EXPERIENCE", "PROJECTS",
        "ACHIEVEMENTS", "REFEREES", "REFERENCES", "CERTIFICATIONS",
    }

    for idx, line in enumerate(lines):
        if not line.strip():
            continue

        upper = line.strip().upper()

        # Name line: first non-empty line
        if idx == 0 or (name and line.strip() == name.strip()):
            p = doc.add_paragraph()
            r = p.add_run(line.strip())
            r.bold = True
            r.font.size = Pt(17)
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_after = Pt(2)
            continue

        # Contact line
        if idx == 1 and ("|" in line or "@" in line):
            p = doc.add_paragraph()
            r = p.add_run(line.strip())
            r.font.size = Pt(9.5)
            r.font.color.rgb = RGBColor(0x44, 0x44, 0x44)
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_after = Pt(8)
            continue

        # Section heading
        if upper in known_headings or (
            line.strip() == upper and 3 < len(line.strip()) < 40 and not line.startswith(" ")
        ):
            p = doc.add_paragraph()
            r = p.add_run(upper)
            r.bold = True
            r.font.size = Pt(11)
            p.paragraph_format.space_before = Pt(9)
            p.paragraph_format.space_after = Pt(1)
            # Underline rule via bottom border
            pPr = p._p.get_or_add_pPr()
            from docx.oxml.ns import qn
            from docx.oxml import OxmlElement
            borders = OxmlElement("w:pBdr")
            bottom = OxmlElement("w:bottom")
            bottom.set(qn("w:val"), "single")
            bottom.set(qn("w:sz"), "6")
            bottom.set(qn("w:color"), "999999")
            borders.append(bottom)
            pPr.append(borders)
            continue

        # Bullet
        if line.lstrip().startswith(("-", "•", "*")):
            p = doc.add_paragraph(line.lstrip()[1:].strip(), style="List Bullet")
            p.paragraph_format.space_after = Pt(2)
            continue

        doc.add_paragraph(line.strip())

    doc.save(path)
    return path
