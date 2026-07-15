#!/usr/bin/env python3
"""
Resume Auto-Tailor
- Fetches job description from LinkedIn
- Uses Claude to rewrite resume bullets to match the role
- Generates PDF of tailored resume for upload
- Generates cover letter and answers Easy Apply form questions
"""

import anthropic
import json
import re
import tempfile
import requests
from pathlib import Path
from dotenv import dotenv_values
from playwright.async_api import async_playwright
import asyncio

config        = dotenv_values(Path.home() / ".env")
ANTHROPIC_KEY = config.get("ANTHROPIC_API_KEY")

RESUME = """
Akshay Mittapally | akshayreddy2022@gmail.com | +1 (913) 940 6869 | Irvine, CA

EXPERIENCE

Software Engineer — Luxoft USA Inc., California (Mar 2025 – Present)
• Developed microservices for Capital Group's CRD platform using .NET Core and Apache Kafka
• Built CI/CD pipelines with Harness, Docker, and Kubernetes (EKS) on AWS
• Integrated Datadog and Splunk for monitoring and alerting across distributed services
• Automated infrastructure provisioning using Terraform reducing deployment time by 40%

Software Engineer — Elevance Health (Aug 2024 – Feb 2025, Contract)
• Built HIPAA-compliant patient management system covering records, scheduling, and billing using ASP.NET Core and Angular
• Deployed Web APIs on AWS Elastic Beanstalk integrated with RDS (SQL Server), S3, and Cognito
• Implemented role-based access control and HIPAA-compliant authorization via AWS Cognito and .NET identity management
• Automated deployment pipelines via AWS CodePipeline; containerized services with Docker

Full Stack .NET Developer — Delta Air Lines (Feb 2024 – May 2024, Internship)
• Built passenger reservation system handling booking, seat selection, and payment flows using React, TypeScript
• Integrated Amadeus GDS API for real-time flight data, Stripe and PayPal for payments, AWS Cognito/OAuth2 for auth
• Improved performance using ElastiCache (Redis); automated deployments via AWS CodePipeline and CloudFormation

Software Engineer — Cognizant (Feb 2022 – Dec 2022)
• Developed enterprise web applications using ASP.NET MVC and Web API with SQL Server
• Collaborated in Agile/Scrum teams delivering bi-weekly sprints

EDUCATION
MS Computer Science — University of Central Missouri (2023–2024), GPA 3.5

SKILLS
Backend: ASP.NET Core, .NET, C#, RESTful APIs, Microservices
Frontend: React, Angular, TypeScript
Cloud: AWS (EC2, RDS, S3, EKS, Lambda, Elastic Beanstalk, Cognito, CodePipeline)
DevOps: Docker, Kubernetes, Terraform, Harness, CI/CD
Messaging: Apache Kafka
Monitoring: Datadog, Splunk
Databases: SQL Server, ElastiCache (Redis)
Other: Python, OAuth2, HIPAA compliance, Agile/Scrum
"""


async def fetch_job_description(url, session_file):
    """Scrape job description from LinkedIn job page."""
    try:
        import json
        cookies = json.loads(Path(session_file).read_text()) if Path(session_file).exists() else []

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            context = await browser.new_context(
                user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            )
            if cookies:
                cookie_list = cookies["cookies"] if isinstance(cookies, dict) and "cookies" in cookies else cookies
                await context.add_cookies(cookie_list)
            page = await context.new_page()
            await page.goto(url, wait_until="domcontentloaded")
            await page.wait_for_timeout(3000)

            # Try to expand "Show more" for full description
            try:
                btn = await page.query_selector("button[aria-label*='more']")
                if btn:
                    await btn.click()
                    await page.wait_for_timeout(1000)
            except Exception:
                pass

            desc_el = (
                await page.query_selector(".jobs-description__content") or
                await page.query_selector(".job-details-jobs-unified-top-card__job-insight") or
                await page.query_selector("#job-details") or
                await page.query_selector(".description__text")
            )
            desc = (await desc_el.inner_text()).strip() if desc_el else ""
            await browser.close()
            return desc[:3000]  # cap at 3k chars for Claude
    except Exception as e:
        print(f"Could not fetch job description: {e}")
        return ""


def tailor_resume_with_claude(job_title, company, job_description):
    """Ask Claude to rewrite resume bullets to match the job."""
    client = anthropic.Anthropic(api_key=ANTHROPIC_KEY)

    try:
        from resume_store import get_resume as _fetch_resume
        resume_text = _fetch_resume()
    except Exception:
        resume_text = RESUME

    prompt = f"""You are a professional resume writer. Tailor Akshay's resume for this specific job.

JOB: {job_title} at {company}

JOB DESCRIPTION:
{job_description if job_description else "No description available — tailor based on job title."}

AKSHAY'S CURRENT RESUME:
{resume_text}

INSTRUCTIONS:
1. Keep the same structure and all real experience — do NOT invent anything
2. Rewrite bullet points to use keywords from the job description
3. Reorder skills to put the most relevant ones first
4. Adjust the summary/profile emphasis to match what this company wants
5. Keep it concise — max 1 page worth of content

Return ONLY the tailored resume text, no commentary."""

    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=1024,
        messages=[{"role": "user", "content": prompt}]
    )
    return response.content[0].text


def _ascii_safe(text: str) -> str:
    """Replace common Unicode punctuation with ASCII equivalents for PDF compatibility."""
    return (
        text
        .replace("—", "-")   # em dash
        .replace("–", "-")   # en dash
        .replace("’", "'")   # right single quote
        .replace("‘", "'")   # left single quote
        .replace("“", '"')   # left double quote
        .replace("”", '"')   # right double quote
        .replace("•", "*")   # bullet
        .replace("é", "e")   # é
        .replace("à", "a")   # à
        .encode("ascii", "replace").decode("ascii")
    )


def generate_resume_pdf(tailored_text: str, output_path: str) -> bool:
    """Convert tailored resume text to a PDF file. Returns True on success."""
    try:
        from fpdf import FPDF

        pdf = FPDF()
        pdf.set_margins(15, 15, 15)
        pdf.add_page()
        first_line = True

        for line in _ascii_safe(tailored_text).splitlines():
            line = line.strip()
            if not line:
                pdf.ln(2)
                continue

            if first_line:
                # Name / contact header
                pdf.set_font("Helvetica", "B", 12)
                pdf.multi_cell(0, 6, line)
                pdf.set_font("Helvetica", "", 9)
                first_line = False
            elif line.isupper() or (line.endswith(":") and len(line) < 50):
                # Section header
                pdf.ln(1)
                pdf.set_x(pdf.l_margin)
                pdf.set_font("Helvetica", "B", 10)
                pdf.multi_cell(0, 5, line)
                pdf.set_font("Helvetica", "", 9)
            elif line.startswith(("*", "-")) and len(line) > 2:
                # Bullet — indent slightly; reset x so width calc is correct
                pdf.set_x(pdf.l_margin + 3)
                pdf.multi_cell(pdf.w - pdf.r_margin - pdf.l_margin - 3, 5, line)
                pdf.set_x(pdf.l_margin)
            else:
                pdf.set_x(pdf.l_margin)
                pdf.multi_cell(0, 5, line)

        pdf.output(output_path)
        return True
    except Exception as e:
        print(f"PDF generation failed: {e}")
        return False


def generate_cover_letter(job_title: str, company: str, job_description: str) -> str:
    """Generate a short tailored cover letter using Claude (≤300 chars for LinkedIn)."""
    client = anthropic.Anthropic(api_key=ANTHROPIC_KEY)
    prompt = f"""Write a concise LinkedIn Easy Apply cover letter (under 300 characters) for:

Job: {job_title} at {company}
Description excerpt: {job_description[:500] if job_description else 'N/A'}

Candidate: Akshay Mittapally — Software Engineer with .NET Core, AWS, Kafka, Kubernetes experience.
Currently at Luxoft USA on Capital Group's CRD platform.

Write ONE punchy paragraph that highlights the most relevant match. No fluff. Return ONLY the letter text."""

    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=200,
        messages=[{"role": "user", "content": prompt}]
    )
    return response.content[0].text.strip()[:300]


def answer_form_questions(questions: list, job_title: str, company: str) -> dict:
    """Given Easy Apply form field questions, return {label: answer} using Claude."""
    if not questions:
        return {}

    client = anthropic.Anthropic(api_key=ANTHROPIC_KEY)

    q_text = "\n".join(
        f"- [{q['type']}] {q['label']}"
        + (f" (options: {', '.join(q['options'])})" if q.get("options") else "")
        for q in questions
    )

    prompt = f"""You are filling out a LinkedIn Easy Apply form for Akshay Mittapally applying to {job_title} at {company}.

AKSHAY'S PROFILE:
- US-based (Irvine, CA), on OPT/work authorization, will need H-1B sponsorship in the future
- 3+ years .NET/C# experience, 2+ years AWS, 2+ years Python, familiar with React, Kafka, Kubernetes
- ML projects: FinBERT financial sentiment analyzer, XGBoost hospital readmission predictor
- AI/ML stack: Python, scikit-learn, XGBoost, HuggingFace/FinBERT, pandas, Claude API
- MS Computer Science (2024), GPA 3.5
- Expected salary: $120,000–$140,000/year
- Willing to relocate: No — targeting remote-only positions
- LinkedIn: linkedin.com/in/akshaymittapally

FORM QUESTIONS:
{q_text}

Return a JSON object mapping each exact label to the best answer string.
For yes/no questions use "Yes" or "No". For numeric fields use digits only.
For select/radio use one of the provided options exactly.
Return ONLY valid JSON, no commentary."""

    response = client.messages.create(
        model="claude-haiku-4-5-20251001",
        max_tokens=512,
        messages=[{"role": "user", "content": prompt}]
    )

    raw = response.content[0].text.strip()
    # Extract JSON block if wrapped in markdown
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if match:
        raw = match.group(0)
    try:
        return json.loads(raw)
    except Exception:
        return {}


async def tailor_for_job(job, session_file):
    """Full pipeline: fetch JD → tailor text → return (text, pdf_path, cover_letter)."""
    print(f"Tailoring resume for {job['title']} @ {job['company']}...")
    jd = await fetch_job_description(job["url"], session_file)
    tailored_text = tailor_resume_with_claude(job["title"], job["company"], jd)

    # Generate PDF in a temp file that persists until the caller deletes it
    pdf_path = None
    tmp = tempfile.NamedTemporaryFile(
        suffix=".pdf", prefix=f"resume_{job['id']}_", delete=False
    )
    tmp.close()
    if generate_resume_pdf(tailored_text, tmp.name):
        pdf_path = tmp.name
        print(f"  PDF generated: {pdf_path}")
    else:
        Path(tmp.name).unlink(missing_ok=True)

    cover_letter = generate_cover_letter(job["title"], job["company"], jd)
    print(f"  Cover letter ({len(cover_letter)} chars): {cover_letter[:80]}...")

    return tailored_text, pdf_path, cover_letter


if __name__ == "__main__":
    import sys
    job = {
        "id": "test",
        "title": sys.argv[1] if len(sys.argv) > 1 else "Software Developer .NET",
        "company": sys.argv[2] if len(sys.argv) > 2 else "Test Company",
        "url": sys.argv[3] if len(sys.argv) > 3 else ""
    }
    session = Path(__file__).parent / "linkedin_session.json"
    text, pdf, cl = asyncio.run(tailor_for_job(job, str(session)))
    print("\n--- COVER LETTER ---")
    print(cl)
    print(f"\n--- PDF: {pdf} ---")
    print("\n--- TAILORED RESUME ---")
    print(text)
