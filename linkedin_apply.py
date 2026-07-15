#!/usr/bin/env python3
"""
LinkedIn Easy Apply Bot
- Finds Easy Apply jobs matching Akshay's profile
- Sends job details to Telegram for approval
- Applies to approved jobs automatically
"""

import asyncio
import json
import sqlite3
import requests
import time
from datetime import datetime
from pathlib import Path
from dotenv import dotenv_values
from playwright.async_api import async_playwright

config = dotenv_values(Path.home() / ".env")

# Applicant details used when filling external ATS forms
APPLICANT_FIRST    = "Akshay"
APPLICANT_LAST     = "Mittapally"
APPLICANT_EMAIL    = config.get("GMAIL_ADDRESS", "akshayreddy2022@gmail.com")
APPLICANT_PHONE    = config.get("APPLICANT_PHONE", "")
APPLICANT_LINKEDIN  = config.get("LINKEDIN_PROFILE_URL", "https://www.linkedin.com/in/akshay-mitttapally-sr-dotnet/")
EXTERNAL_SITE_PASS  = config.get("EXTERNAL_SITE_PASSWORD", "Akshay@external1")

TELEGRAM_TOKEN = config.get("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT  = config.get("TELEGRAM_CHAT_ID")
TELEGRAM_API   = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}"

# Job search keywords matching Akshay's profile
JOB_KEYWORDS = [
    # .NET / C#
    "Software Developer .NET",
    "ASP.NET Core Developer",
    "Full Stack Developer .NET",
    ".NET Developer AWS",
    # Python / Cloud
    "Python Developer AWS",
    "Python Backend Engineer",
    "Cloud Engineer AWS",
    "Platform Engineer AWS",
    # AI / ML
    "Machine Learning Engineer",
    "AI Engineer Python",
    "MLOps Engineer",
    "LLM Engineer",
]

LINKEDIN_EMAIL    = config.get("LINKEDIN_EMAIL")
LINKEDIN_PASSWORD = config.get("LINKEDIN_PASSWORD")

LOCATION     = "United States"
DB_PATH      = Path(__file__).parent / "applied_jobs.db"
SESSION_FILE = Path(__file__).parent / "linkedin_session.json"


# ── Database ──────────────────────────────────────────────────────────────────

def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS jobs (
            id              TEXT PRIMARY KEY,
            title           TEXT,
            company         TEXT,
            location        TEXT,
            url             TEXT,
            status          TEXT DEFAULT 'pending',
            stage           TEXT DEFAULT 'pending',
            notes           TEXT,
            tailored_resume TEXT,
            recruiter       TEXT,
            found_at        DATETIME DEFAULT CURRENT_TIMESTAMP,
            applied_at      DATETIME
        )
    """)
    # Add columns if upgrading from older schema
    for col, definition in [
        ("stage",            "TEXT DEFAULT 'pending'"),
        ("notes",            "TEXT"),
        ("tailored_resume",  "TEXT"),
        ("recruiter",        "TEXT"),
        ("follow_up_sent",   "INTEGER DEFAULT 0"),
    ]:
        try:
            conn.execute(f"ALTER TABLE jobs ADD COLUMN {col} {definition}")
        except Exception:
            pass
    conn.commit()
    conn.close()


def save_job(job):
    conn = sqlite3.connect(DB_PATH)
    try:
        conn.execute(
            "INSERT OR IGNORE INTO jobs (id, title, company, location, url) VALUES (?,?,?,?,?)",
            (job["id"], job["title"], job["company"], job["location"], job["url"])
        )
        conn.commit()
    except Exception:
        pass
    conn.close()


def update_job_status(job_id, status):
    conn = sqlite3.connect(DB_PATH)
    # Only advance stage to 'applied' on confirmed success
    # For failed/skipped/approved, keep stage as-is so tracker stays clean
    if status == "applied":
        conn.execute(
            "UPDATE jobs SET status=?, stage=?, applied_at=? WHERE id=?",
            (status, "applied", datetime.now().isoformat(), job_id)
        )
    else:
        conn.execute(
            "UPDATE jobs SET status=?, applied_at=? WHERE id=?",
            (status, datetime.now().isoformat(), job_id)
        )
    conn.commit()
    conn.close()


def get_pending_jobs():
    conn = sqlite3.connect(DB_PATH)
    rows = conn.execute(
        "SELECT id, title, company, location, url FROM jobs WHERE status='approved'"
    ).fetchall()
    conn.close()
    return [{"id": r[0], "title": r[1], "company": r[2], "location": r[3], "url": r[4]} for r in rows]


def already_seen(job_id):
    conn = sqlite3.connect(DB_PATH)
    row = conn.execute("SELECT id FROM jobs WHERE id=?", (job_id,)).fetchone()
    conn.close()
    return row is not None


# ── Telegram ──────────────────────────────────────────────────────────────────

def send_telegram(text, reply_markup=None):
    from telegram_topics import TOPICS, GROUP_ID, TOKEN as TG_TOKEN
    payload = {
        "chat_id": GROUP_ID,
        "text": text,
        "parse_mode": "Markdown",
        "message_thread_id": TOPICS["jobs"],
    }
    if reply_markup:
        payload["reply_markup"] = json.dumps(reply_markup)
    requests.post(f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage", json=payload)


def send_job_for_approval(job):
    markup = {
        "inline_keyboard": [[
            {"text": "✅ Apply", "callback_data": f"apply_{job['id']}"},
            {"text": "❌ Skip",  "callback_data": f"skip_{job['id']}"}
        ]]
    }
    text = (
        f"💼 *New Job Found*\n\n"
        f"*{job['title']}*\n"
        f"🏢 {job['company']}\n"
        f"📍 {job['location']}\n\n"
        f"[View Job]({job['url']})"
    )
    send_telegram(text, reply_markup=markup)


def handle_callback(update):
    callback = update.get("callback_query", {})
    data     = callback.get("data", "")
    msg_id   = callback.get("id")

    # Answer callback to remove loading state
    requests.post(f"{TELEGRAM_API}/answerCallbackQuery", json={"callback_query_id": msg_id})

    if data.startswith("apply_"):
        job_id = data[6:]
        update_job_status(job_id, "approved")
        send_telegram(f"✅ Marked for apply: `{job_id}`")

    elif data.startswith("skip_"):
        job_id = data[5:]
        update_job_status(job_id, "skipped")
        send_telegram(f"❌ Skipped: `{job_id}`")


# ── LinkedIn Playwright ───────────────────────────────────────────────────────

async def save_session(page):
    cookies = await page.context.cookies()
    SESSION_FILE.write_text(json.dumps(cookies))


async def load_session(context):
    if SESSION_FILE.exists():
        data = json.loads(SESSION_FILE.read_text())
        cookies = data["cookies"] if isinstance(data, dict) and "cookies" in data else data
        await context.add_cookies(cookies)
        return True
    return False


async def login_linkedin_visible():
    """Open a visible browser, auto-fill credentials, and save session."""
    send_telegram("🔐 LinkedIn session expired — opening browser to re-login automatically...")
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=False)
        context = await browser.new_context()
        page = await context.new_page()
        try:
            await page.goto("https://www.linkedin.com/login", wait_until="domcontentloaded")
            await page.wait_for_timeout(3000)

            # Index 1 is the visible form (index 0 is a hidden duplicate)
            email_field = page.locator("input[type='email']").nth(1)
            pwd_field   = page.locator("input[type='password']").nth(1)
            await email_field.click(timeout=10000)
            await email_field.type(LINKEDIN_EMAIL, delay=50)
            await page.wait_for_timeout(500)

            await pwd_field.click(timeout=10000)
            await pwd_field.type(LINKEDIN_PASSWORD, delay=50)
            await page.wait_for_timeout(1000)

            # Click Sign in by text — button type changes after form fill
            signin_btn = page.get_by_role("button", name="Sign in").last
            await signin_btn.click(timeout=10000)
            await page.wait_for_timeout(3000)

            # Wait for feed — notify user if CAPTCHA appears
            try:
                await page.wait_for_url("**/feed/**", timeout=30000)
            except Exception:
                send_telegram("⚠️ LinkedIn login needs manual help — please complete CAPTCHA in the browser window that just opened.")
                await page.wait_for_url("**/feed/**", timeout=120000)

            await save_session(page)
            send_telegram("✅ LinkedIn re-logged in! Job search is ready.")
            print("✅ Session refreshed.")
        finally:
            await browser.close()


async def search_jobs(page, keyword):
    """Search Easy Apply jobs and return list of job cards."""
    url = (
        f"https://www.linkedin.com/jobs/search/?"
        f"keywords={keyword.replace(' ', '%20')}"
        f"&location={LOCATION.replace(' ', '%20').replace(',', '%2C')}"
        f"&f_AL=true"
        f"&f_WT=2"
        f"&sortBy=DD"
    )
    await page.goto(url, wait_until="domcontentloaded")
    # Wait for job cards to render (up to 10s), then scroll to load more
    try:
        await page.wait_for_selector("a[href*='/jobs/view/']", timeout=10000)
    except Exception:
        pass
    await page.wait_for_timeout(3000)
    await page.evaluate("window.scrollBy(0, 600)")
    await page.wait_for_timeout(2000)

    jobs = []
    seen_ids = set()

    links = await page.query_selector_all("a[href*='/jobs/view/']")

    for link in links[:20]:
        try:
            href  = await link.get_attribute("href") or ""
            title = (await link.inner_text()).strip()

            if not href or not title or len(title) < 3:
                continue

            # Extract numeric job ID from slug URL
            slug  = href.split("/jobs/view/")[1].split("?")[0].split("/")[0]
            # Last segment is the numeric ID: "dotnet-developer-at-tranzeal-4414123"
            parts  = slug.rsplit("-", 1)
            job_id = parts[-1] if parts[-1].isdigit() else slug

            if job_id in seen_ids:
                continue
            seen_ids.add(job_id)

            # Get company + location from parent li
            parent = await link.evaluate_handle("el => el.closest('li')")
            parent_el = parent.as_element() if parent else None

            company  = "Unknown Company"
            location = ""
            if parent_el:
                # Authenticated (logged-in) LinkedIn SPA selectors
                company_el = (
                    await parent_el.query_selector(".artdeco-entity-lockup__subtitle") or
                    await parent_el.query_selector("div[class*='subtitle']") or
                    await parent_el.query_selector(".job-card-container__primary-description") or
                    await parent_el.query_selector(".base-search-card__subtitle")
                )
                if company_el:
                    company = (await company_el.inner_text()).strip()

                location_el = (
                    await parent_el.query_selector(".job-card-container__metadata-wrapper") or
                    await parent_el.query_selector(".job-search-card__location") or
                    await parent_el.query_selector(".base-search-card__metadata")
                )
                if location_el:
                    location = (await location_el.inner_text()).strip().split("\n")[0]

            full_url = f"https://www.linkedin.com{href}" if href.startswith("/") else href

            jobs.append({
                "id":       job_id,
                "title":    title,
                "company":  company,
                "location": location,
                "url":      full_url.split("?")[0],
            })

        except Exception:
            continue

    return jobs


async def _extract_form_fields(page) -> list:
    """Extract visible unfilled form fields from the current Easy Apply step."""
    return await page.evaluate("""() => {
        const modal = document.querySelector('.jobs-easy-apply-modal') || document.body;
        const fields = [];
        const seen = new Set();

        modal.querySelectorAll('input:not([type=hidden]):not([type=file]):not([type=submit]), select, textarea').forEach(el => {
            if (!el.offsetParent) return; // skip hidden elements
            const id = el.id || el.name || '';
            // label via for= or aria-label or placeholder or closest legend/label text
            let label = '';
            if (el.id) {
                const lbl = document.querySelector(`label[for="${el.id}"]`);
                if (lbl) label = lbl.innerText.trim();
            }
            if (!label) label = el.getAttribute('aria-label') || el.getAttribute('placeholder') || '';
            if (!label) {
                const parent = el.closest('div[class*="form"], fieldset, div[class*="question"]');
                if (parent) {
                    const lbl = parent.querySelector('label, legend, span[class*="label"]');
                    if (lbl) label = lbl.innerText.trim();
                }
            }
            if (!label || seen.has(label)) return;
            seen.add(label);

            const opts = el.tagName === 'SELECT'
                ? Array.from(el.options).map(o => o.text.trim()).filter(t => t && t !== 'Select an option')
                : [];

            fields.push({
                id: el.id || '',
                name: el.name || '',
                type: el.type || el.tagName.toLowerCase(),
                label: label.replace(/\\s+/g, ' ').substring(0, 120),
                value: el.value || '',
                options: opts,
            });
        });

        // Also capture radio groups
        const radioGroups = {};
        modal.querySelectorAll('input[type=radio]').forEach(el => {
            if (!el.offsetParent) return;
            const group = el.name || el.getAttribute('data-test-text-entity-list-form-item') || '';
            if (!group) return;
            if (!radioGroups[group]) {
                let label = el.getAttribute('aria-label') || '';
                if (!label) {
                    const fieldset = el.closest('fieldset');
                    if (fieldset) {
                        const legend = fieldset.querySelector('legend, span[class*="label"]');
                        if (legend) label = legend.innerText.trim();
                    }
                }
                if (!label || seen.has(label)) return;
                seen.add(label);
                radioGroups[group] = { label, options: [], name: group };
            }
            const optLabel = el.closest('label')?.innerText?.trim()
                || document.querySelector(`label[for="${el.id}"]`)?.innerText?.trim()
                || el.value;
            if (optLabel) radioGroups[group].options.push(optLabel);
        });

        for (const g of Object.values(radioGroups)) {
            fields.push({ id: '', name: g.name, type: 'radio', label: g.label, value: '', options: g.options });
        }

        return fields;
    }""")


async def _fill_form_step(page, job: dict, cover_letter: str | None, resume_uploaded: list, filled_labels: set | None = None):
    """Fill all visible form fields in the current Easy Apply step."""
    from resume_tailor import answer_form_questions
    if filled_labels is None:
        filled_labels = set()

    # 1. Upload resume PDF (only once, first time a file input appears)
    resume_pdf = job.get("_resume_pdf")
    if resume_pdf and not resume_uploaded[0]:
        file_input = await page.query_selector("input[type='file']")
        if file_input:
            try:
                await file_input.set_input_files(resume_pdf)
                await page.wait_for_timeout(1500)
                resume_uploaded[0] = True
                print("  ✅ Uploaded tailored resume PDF")
            except Exception as e:
                print(f"  ⚠️ Resume upload failed: {e}")

    # 2. Fill cover letter / message textarea
    if cover_letter:
        cover_field = await page.query_selector(
            "textarea[id*='cover'], textarea[aria-label*='cover' i], "
            "textarea[aria-label*='message' i], textarea[aria-label*='letter' i], "
            "textarea[placeholder*='cover' i], textarea[placeholder*='message' i]"
        )
        if cover_field:
            current = await cover_field.input_value()
            if not current.strip():
                await cover_field.fill(cover_letter)
                print(f"  ✅ Filled cover letter ({len(cover_letter)} chars)")

    # 3. Extract and answer remaining questions via Claude
    fields = await _extract_form_fields(page)
    unfilled = [f for f in fields if not f["value"] and f["type"] not in ("file",) and f["label"] not in filled_labels]
    if not unfilled:
        return

    print(f"  Answering {len(unfilled)} form field(s)...")
    answers = answer_form_questions(unfilled, job["title"], job["company"])
    if not answers:
        return

    for field in unfilled:
        answer = answers.get(field["label"], "")
        if not answer:
            continue
        try:
            if field["type"] == "radio":
                answer_lower = answer.lower()
                for opt in field["options"]:
                    if opt.lower() == answer_lower or answer_lower in opt.lower():
                        clicked = await page.evaluate(f"""() => {{
                            const inputs = document.querySelectorAll('input[type=radio][name="{field["name"]}"]');
                            for (const inp of inputs) {{
                                const lbl = inp.closest('label')?.innerText?.trim()
                                    || document.querySelector(`label[for="${{inp.id}}"]`)?.innerText?.trim() || '';
                                if (lbl.toLowerCase().includes("{opt.lower().replace('"', '')}")) {{
                                    inp.click(); return true;
                                }}
                            }}
                            return false;
                        }}""")
                        if clicked:
                            print(f"  ✅ Radio '{field['label']}' → '{opt}'")
                            filled_labels.add(field["label"])
                        break

            elif field["type"] == "select-one" or field["type"] == "select":
                sel = await page.query_selector(f"select[id='{field['id']}']" if field["id"] else f"select[name='{field['name']}']")
                if sel:
                    await sel.select_option(label=answer)
                    print(f"  ✅ Select '{field['label']}' → '{answer}'")
                    filled_labels.add(field["label"])

            elif field["type"] in ("text", "number", "tel", "email", "textarea"):
                sel = (
                    await page.query_selector(f"#{field['id']}") if field["id"]
                    else await page.query_selector(f"[name='{field['name']}']") if field["name"]
                    else None
                )
                if sel:
                    current = await sel.input_value()
                    if not current.strip():
                        await sel.fill(str(answer))
                        print(f"  ✅ Text '{field['label']}' → '{answer}'")
                        filled_labels.add(field["label"])

        except Exception as e:
            print(f"  ⚠️ Could not fill '{field['label']}': {e}")


async def _handle_external_auth(page) -> bool:
    """
    If the external site shows a login/signup wall, attempt to log in.
    Falls back to creating an account if login fails.
    Returns True if we successfully got past the auth wall (or there was none).
    """
    await page.wait_for_timeout(2000)

    # Detect common auth-wall indicators
    login_indicators = await page.evaluate("""() => {
        const text = document.body.innerText.toLowerCase();
        const hasLoginForm = !!document.querySelector(
            'input[type="password"], input[name="password"], input[id*="password" i]'
        );
        const hasSignInText = text.includes('sign in') || text.includes('log in') || text.includes('login');
        const hasSignUpText = text.includes('sign up') || text.includes('create account') || text.includes('register');
        return { hasLoginForm, hasSignInText, hasSignUpText };
    }""")

    if not (login_indicators["hasLoginForm"] or login_indicators["hasSignInText"]):
        return True  # No auth wall detected

    print("  Auth wall detected — attempting login...")

    # ── Step 1: Try to log in ──────────────────────────────────────────────────
    async def _try_login():
        email_el = await page.query_selector(
            "input[type='email'], input[name='email'], input[id*='email' i], input[placeholder*='email' i]"
        )
        pwd_el = await page.query_selector(
            "input[type='password'], input[name='password'], input[id*='password' i]"
        )
        if not email_el or not pwd_el:
            return False

        await email_el.fill(APPLICANT_EMAIL)
        await page.wait_for_timeout(300)
        await pwd_el.fill(EXTERNAL_SITE_PASS)
        await page.wait_for_timeout(300)

        # Click submit / sign-in button
        clicked = await page.evaluate("""() => {
            for (const btn of document.querySelectorAll('button, input[type="submit"]')) {
                const t = (btn.innerText || btn.value || '').trim().toLowerCase();
                if (t.includes('sign in') || t.includes('log in') || t.includes('login') || t === 'submit') {
                    btn.click(); return true;
                }
            }
            // Fallback: any submit button
            const sub = document.querySelector('button[type="submit"], input[type="submit"]');
            if (sub) { sub.click(); return true; }
            return false;
        }""")
        if not clicked:
            return False

        await page.wait_for_timeout(3000)

        # Check if still on auth page (wrong password / unrecognised account)
        still_auth = await page.evaluate("""() => {
            return !!document.querySelector('input[type="password"]');
        }""")
        return not still_auth

    login_ok = await _try_login()
    if login_ok:
        print("  ✅ Logged in to external site")
        return True

    print("  Login failed — attempting account creation...")

    # ── Step 2: Try to sign up ─────────────────────────────────────────────────
    # Look for a "Sign up" / "Create account" link or tab
    clicked_signup = await page.evaluate("""() => {
        for (const el of document.querySelectorAll('a, button')) {
            const t = (el.innerText || '').trim().toLowerCase();
            if (t.includes('sign up') || t.includes('create account') || t.includes('register') || t.includes('new user')) {
                el.click(); return true;
            }
        }
        return false;
    }""")

    if clicked_signup:
        await page.wait_for_timeout(2000)

    # Fill signup form fields (name + email + password + confirm password)
    async def fill_signup_field(selectors, value):
        for sel in selectors:
            el = await page.query_selector(sel)
            if el:
                try:
                    current = await el.input_value()
                    if not current.strip():
                        await el.fill(value)
                except Exception:
                    pass
                return

    await fill_signup_field([
        "input#first_name", "input[name='first_name']", "input[placeholder*='First' i]",
    ], APPLICANT_FIRST)
    await fill_signup_field([
        "input#last_name", "input[name='last_name']", "input[placeholder*='Last' i]",
    ], APPLICANT_LAST)
    await fill_signup_field([
        "input#name", "input[name='name']", "input[placeholder*='Full name' i]",
    ], f"{APPLICANT_FIRST} {APPLICANT_LAST}")
    await fill_signup_field([
        "input[type='email']", "input[name='email']", "input[id*='email' i]",
    ], APPLICANT_EMAIL)

    # Fill all password fields (password + confirm password)
    pwd_fields = await page.query_selector_all("input[type='password']")
    for pwd_el in pwd_fields:
        try:
            current = await pwd_el.input_value()
            if not current.strip():
                await pwd_el.fill(EXTERNAL_SITE_PASS)
        except Exception:
            pass

    await page.wait_for_timeout(300)

    # Submit the signup form
    submitted = await page.evaluate("""() => {
        for (const btn of document.querySelectorAll('button, input[type="submit"]')) {
            const t = (btn.innerText || btn.value || '').trim().toLowerCase();
            if (t.includes('sign up') || t.includes('register') || t.includes('create') || t === 'submit') {
                btn.click(); return true;
            }
        }
        const sub = document.querySelector('button[type="submit"], input[type="submit"]');
        if (sub) { sub.click(); return true; }
        return false;
    }""")

    if submitted:
        await page.wait_for_timeout(4000)
        # Check if auth wall is gone
        still_auth = await page.evaluate("() => !!document.querySelector('input[type=\"password\"]')")
        if not still_auth:
            print("  ✅ Account created and signed in")
            return True

    print("  ⚠️ Could not get past auth wall — will attempt form fill anyway")
    return False


async def _fill_standard_fields(page, resume_pdf=None, cover_letter=None):
    """Fill common applicant fields (name, email, phone, resume) on any ATS form."""
    async def try_fill(selectors, value):
        if not value:
            return
        for sel in selectors:
            el = await page.query_selector(sel)
            if el:
                try:
                    current = await el.input_value()
                    if not current.strip():
                        await el.fill(value)
                except Exception:
                    pass
                return

    await try_fill([
        "input#first_name", "input[name='first_name']",
        "input[autocomplete='given-name']", "input[placeholder*='First' i]",
    ], APPLICANT_FIRST)

    await try_fill([
        "input#last_name", "input[name='last_name']",
        "input[autocomplete='family-name']", "input[placeholder*='Last' i]",
    ], APPLICANT_LAST)

    # Single full-name field (Lever style)
    await try_fill([
        "input#name", "input[name='name']", "input[name='full_name']",
        "input[autocomplete='name']", "input[placeholder*='Full name' i]",
    ], f"{APPLICANT_FIRST} {APPLICANT_LAST}")

    await try_fill([
        "input#email", "input[name='email']", "input[type='email']",
        "input[autocomplete='email']",
    ], APPLICANT_EMAIL)

    await try_fill([
        "input#phone", "input[name='phone']", "input[type='tel']",
        "input[autocomplete='tel']", "input[placeholder*='Phone' i]",
    ], APPLICANT_PHONE)

    await try_fill([
        "input#linkedin_profile", "input[name='linkedin_profile']",
        "input[name='urls[LinkedIn]']", "input[placeholder*='LinkedIn' i]",
        "input[aria-label*='LinkedIn' i]",
    ], APPLICANT_LINKEDIN)

    if resume_pdf:
        file_input = await page.query_selector("input[type='file']")
        if file_input:
            try:
                await file_input.set_input_files(resume_pdf)
                await page.wait_for_timeout(2000)
                print("  ✅ Uploaded resume to external form")
            except Exception as e:
                print(f"  ⚠️ Resume upload failed on external form: {e}")

    if cover_letter:
        cover_el = await page.query_selector(
            "textarea#cover_letter, textarea[name='cover_letter'], "
            "textarea[name='comments'], textarea[id*='cover' i], "
            "textarea[placeholder*='cover' i], textarea[placeholder*='message' i]"
        )
        if cover_el:
            try:
                current = await cover_el.input_value()
                if not current.strip():
                    await cover_el.fill(cover_letter)
            except Exception:
                pass


async def _try_submit_external(page) -> bool:
    """Click the submit button on an external ATS form."""
    await page.wait_for_timeout(500)
    clicked = await page.evaluate("""() => {
        for (const sel of ['button[type="submit"]', 'input[type="submit"]',
                            'button[data-qa="btn-submit"]']) {
            const btn = document.querySelector(sel);
            if (btn && btn.offsetParent) { btn.click(); return btn.innerText || btn.value || 'submit'; }
        }
        for (const btn of document.querySelectorAll('button')) {
            const t = (btn.innerText || '').trim().toLowerCase();
            if ((t.includes('submit') || t === 'apply') && btn.offsetParent) {
                btn.click(); return t;
            }
        }
        return null;
    }""")
    if clicked:
        await page.wait_for_timeout(3000)
        return True
    return False


# ATS domains we can fill automatically
_HANDLED_ATS = (
    "greenhouse.io", "lever.co", "smartrecruiters.com",
    "applytojob.com", "breezy.hr", "bamboohr.com",
)


async def apply_external(page, job, resume_pdf=None, cover_letter=None) -> str:
    """
    Attempt to apply on an external ATS page.
    Returns "applied" if submitted, or "manual" if the user must apply manually
    (a Telegram notification with the URL is sent in that case).
    """
    url = page.url
    print(f"  External redirect: {url}")

    if any(ats in url for ats in _HANDLED_ATS):
        try:
            await page.wait_for_selector(
                "form, input[type='email'], input[name='email'], input[type='password']",
                timeout=15000,
            )

            await _handle_external_auth(page)

            await page.wait_for_selector(
                "form, input[type='email'], input[name='email']", timeout=10000
            )
            await page.wait_for_timeout(2000)

            await _fill_standard_fields(page, resume_pdf, cover_letter)
            await page.wait_for_timeout(1000)

            # Use Claude to answer any extra questions (resume already uploaded above)
            resume_uploaded = [True]
            await _fill_form_step(page, job, None, resume_uploaded)

            if await _try_submit_external(page):
                print(f"  ✅ Submitted on external ATS: {url}")
                return "applied"
        except Exception as e:
            print(f"  External ATS error: {e}")

    send_telegram(
        f"🔗 *External Apply Required*\n"
        f"*{job['title']}* at *{job['company']}*\n\n"
        f"Could not auto-apply — please apply manually:\n{url}"
    )
    return "manual"


async def apply_to_job(page, job, resume_pdf=None, cover_letter=None):
    """Apply to a single Easy Apply job, uploading tailored PDF and filling form fields."""
    # Attach PDF/cover_letter as job metadata so helpers can access them
    job = {**job, "_resume_pdf": resume_pdf, "_cover_letter": cover_letter}
    resume_uploaded = [False]  # mutable flag shared with _fill_form_step

    try:
        await page.goto(job["url"], wait_until="domcontentloaded")
        await page.wait_for_timeout(3000)

        apply_btn = (
            await page.query_selector("button[aria-label='Easy Apply to this job']") or
            await page.query_selector("button[aria-label*='Easy Apply']")
        )

        if not apply_btn:
            all_btns = await page.evaluate("() => Array.from(document.querySelectorAll('button')).map(b => b.getAttribute('aria-label') || b.innerText.trim()).filter(t => t).slice(0, 15)")
            print(f"  No Easy Apply button for {job['title']}. Buttons: {all_btns}")
            return "failed"

        print(f"  Found Easy Apply button for {job['title']}, clicking...")
        pages_before = len(page.context.pages)
        await apply_btn.click()
        await page.wait_for_timeout(2000)

        # Handle new-tab redirect (button opened external site in a new tab)
        if len(page.context.pages) > pages_before:
            new_tab = page.context.pages[-1]
            await new_tab.wait_for_load_state("domcontentloaded")
            await new_tab.wait_for_timeout(1000)
            if 'linkedin.com' not in new_tab.url:
                result = await apply_external(new_tab, job, resume_pdf, cover_letter)
                await new_tab.close()
                return result

        # Handle same-page redirect
        if 'linkedin.com' not in page.url:
            return await apply_external(page, job, resume_pdf, cover_letter)

        review_count = 0
        filled_labels: set = set()
        for step in range(30):
            await page.wait_for_timeout(1500)

            # Fill fields before advancing to next step; filled_labels prevents re-answering sidebar fields
            await _fill_form_step(page, job, cover_letter, resume_uploaded, filled_labels)
            await page.wait_for_timeout(500)

            if review_count >= 2:
                await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                await page.wait_for_timeout(500)

            clicked = await page.evaluate("""() => {
                for (const btn of document.querySelectorAll('button')) {
                    const t = btn.innerText.trim();
                    const a = btn.getAttribute('aria-label') || '';
                    if (t === 'Submit application' || a.includes('Submit application')) {
                        btn.click(); return 'submit';
                    }
                }
                for (const btn of document.querySelectorAll('button')) {
                    const t = btn.innerText.trim();
                    const a = btn.getAttribute('aria-label') || '';
                    if (t === 'Review' || a.includes('Review your application')) {
                        btn.click(); return 'review';
                    }
                    if (t === 'Next' || a.includes('Continue to next step')) {
                        btn.click(); return 'next';
                    }
                    if (t === 'Done') {
                        btn.click(); return 'done';
                    }
                }
                return null;
            }""")

            print(f"  Step {step}: clicked={clicked}")
            if clicked == 'review':
                review_count += 1

            if clicked == 'submit':
                await page.wait_for_timeout(2000)
                print(f"  ✅ Applied to {job['title']} at {job['company']}")
                return "applied"

            if clicked == 'done':
                print(f"  ✅ Applied to {job['title']} at {job['company']}")
                return "applied"

            if clicked is None:
                all_btns = await page.evaluate("() => Array.from(document.querySelectorAll('button')).map(b => b.getAttribute('aria-label') || b.innerText.trim()).filter(t => t).slice(0,10)")
                print(f"  Step {step}: no nav button found — {all_btns}")
                break

        return "failed"

    except Exception as e:
        print(f"  ❌ Error applying to {job['title']}: {e}")
        return "failed"


async def find_and_connect_recruiter(page, job):
    """Search for recruiter/hiring manager at the company and send a connection request."""
    try:
        company_slug = job["company"].lower().replace(" ", "%20")
        search_url = (
            f"https://www.linkedin.com/search/results/people/?"
            f"keywords=recruiter+{company_slug}&origin=GLOBAL_SEARCH_HEADER"
        )
        await page.goto(search_url, wait_until="domcontentloaded")
        await page.wait_for_timeout(3000)

        # Find first person result with Connect button
        cards = await page.query_selector_all(".reusable-search__result-container")
        for card in cards[:5]:
            try:
                connect_btn = await card.query_selector("button[aria-label*='Connect']")
                name_el     = await card.query_selector(".entity-result__title-text")
                if not connect_btn or not name_el:
                    continue

                name = (await name_el.inner_text()).strip().split("\n")[0]
                await connect_btn.click()
                await page.wait_for_timeout(1500)

                # Add a note
                note_btn = await page.query_selector("button[aria-label='Add a note']")
                if note_btn:
                    await note_btn.click()
                    await page.wait_for_timeout(1000)
                    note_field = await page.query_selector("textarea#custom-message")
                    if note_field:
                        note_text = (
                            f"Hi {name.split()[0]}, I recently applied for the "
                            f"{job['title']} role at {job['company']}. "
                            f"I'm a software developer with experience in .NET Core, AWS, and DevOps. "
                            f"Would love to connect!"
                        )
                        await note_field.fill(note_text[:300])

                send_btn = await page.query_selector("button[aria-label='Send now']")
                if send_btn:
                    await send_btn.click()
                    await page.wait_for_timeout(1000)
                    return name

                # Close modal if send failed
                close = await page.query_selector("button[aria-label='Dismiss']")
                if close:
                    await close.click()

            except Exception:
                continue

        return None
    except Exception as e:
        print(f"  Recruiter search error: {e}")
        return None


# ── Follow-up ────────────────────────────────────────────────────────────────

def get_followup_candidates():
    """Jobs applied 3+ days ago with a recruiter found, no follow-up sent yet."""
    conn = sqlite3.connect(DB_PATH)
    rows = conn.execute("""
        SELECT id, title, company, recruiter
        FROM jobs
        WHERE status = 'applied'
          AND follow_up_sent = 0
          AND recruiter IS NOT NULL
          AND applied_at <= datetime('now', '-3 days')
    """).fetchall()
    conn.close()
    return [{"id": r[0], "title": r[1], "company": r[2], "recruiter": r[3]} for r in rows]


def mark_followup_sent(job_id):
    conn = sqlite3.connect(DB_PATH)
    conn.execute("UPDATE jobs SET follow_up_sent=1 WHERE id=?", (job_id,))
    conn.commit()
    conn.close()


async def send_followups():
    """Send LinkedIn follow-up messages to recruiters 3 days after applying."""
    init_db()
    candidates = get_followup_candidates()
    if not candidates:
        send_telegram("📭 No follow-ups due today.")
        return

    send_telegram(f"📨 Sending *{len(candidates)} follow-up message(s)*...")

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-blink-features=AutomationControlled", "--disable-dev-shm-usage"]
        )
        context = await browser.new_context(
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            viewport={"width": 1280, "height": 800},
        )
        await context.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
        page = await context.new_page()
        await load_session(context)
        await page.goto("https://www.linkedin.com/feed")
        await page.wait_for_timeout(2000)

        if "login" in page.url or "authwall" in page.url:
            send_telegram("⚠️ LinkedIn session expired — follow-ups skipped.")
            await browser.close()
            return

        sent = 0
        for job in candidates:
            recruiter_name = job["recruiter"].split()[0]
            message = (
                f"Hi {recruiter_name}, I wanted to follow up on my application for "
                f"the {job['title']} role at {job['company']}. "
                f"I'm very interested and would love to discuss how my .NET/AWS/Python background fits. "
                f"Happy to connect at your convenience!"
            )[:300]

            try:
                # Search for the recruiter by name + company and send an InMail/message
                search_url = (
                    f"https://www.linkedin.com/search/results/people/?"
                    f"keywords={job['recruiter'].replace(' ', '%20')}+{job['company'].replace(' ', '%20')}"
                )
                await page.goto(search_url, wait_until="domcontentloaded")
                await page.wait_for_timeout(3000)

                # Find the recruiter card and click Message if connected, else skip
                cards = await page.query_selector_all(".reusable-search__result-container")
                for card in cards[:3]:
                    name_el = await card.query_selector(".entity-result__title-text")
                    if not name_el:
                        continue
                    name = (await name_el.inner_text()).strip().split("\n")[0]
                    if job["recruiter"].split()[0].lower() not in name.lower():
                        continue

                    msg_btn = await card.query_selector("button[aria-label*='Message']")
                    if not msg_btn:
                        break

                    await msg_btn.click()
                    await page.wait_for_timeout(2000)

                    msg_box = await page.query_selector(".msg-form__contenteditable, div[role='textbox']")
                    if msg_box:
                        await msg_box.click()
                        await msg_box.type(message, delay=30)
                        await page.wait_for_timeout(1000)

                        send_btn = await page.query_selector("button.msg-form__send-button, button[aria-label*='Send']")
                        if send_btn:
                            await send_btn.click()
                            await page.wait_for_timeout(1000)
                            mark_followup_sent(job["id"])
                            sent += 1
                            send_telegram(f"📨 Follow-up sent to *{job['recruiter']}* @ {job['company']}")
                    break

            except Exception as e:
                print(f"  Follow-up error for {job['company']}: {e}")

            await asyncio.sleep(3)

        await browser.close()

    send_telegram(f"✅ Follow-ups done — sent *{sent}/{len(candidates)}*.")


# ── Relevance filter ─────────────────────────────────────────────────────────

SPAM_COMPANIES = {
    "synergisticit", "revature", "infosys bpm", "cognizant bps",
    "tata consultancy", "wipro", "hcl technologies", "kforce",
    "tek systems", "teksystems", "apex systems",
    "james search group", "search group", "staffing group",
    "recruiting group", "talent group", "my friend",
}

SPAM_TITLE_KEYWORDS = {
    "equity only", "equity +", "equity+", "unpaid", "volunteer",
    "founding engineer", "co-founder", "founding team",
}

def is_relevant_job(job: dict) -> bool:
    """Quick Claude check — returns True if the job fits Akshay's profile."""
    company_lower = job["company"].lower()
    title_lower   = job["title"].lower()

    if any(spam in company_lower for spam in SPAM_COMPANIES):
        print(f"  Blocked spam company: {job['company']}")
        return False

    if any(kw in title_lower for kw in SPAM_TITLE_KEYWORDS):
        print(f"  Blocked spam title: {job['title']}")
        return False

    import anthropic as _anthropic
    from dotenv import dotenv_values as _dv
    from pathlib import Path as _Path
    _key = _dv(_Path.home() / ".env").get("ANTHROPIC_API_KEY")
    client = _anthropic.Anthropic(api_key=_key)

    prompt = f"""Is this job a good fit for Akshay Mittapally? Reply YES or NO only.

Job: {job['title']} at {job['company']}

GOOD FIT: mid/senior software engineer, backend engineer, cloud/platform/DevOps engineer, ML/AI engineer, .NET, Python, AWS, Kafka, Kubernetes roles.
BAD FIT: Java-only, Data Analyst, QA/testing, sales, non-tech, staffing agency, restaurant/food/retail company, equity-only startup, junior roles, recruiting firm."""

    try:
        resp = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=5,
            messages=[{"role": "user", "content": prompt}]
        )
        return resp.content[0].text.strip().upper().startswith("Y")
    except Exception as e:
        print(f"  Relevance check error: {e} — allowing job through")
        return True


# ── Main ──────────────────────────────────────────────────────────────────────

async def find_jobs():
    """Find new Easy Apply jobs and send to Telegram for approval."""
    init_db()
    new_jobs = 0

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-blink-features=AutomationControlled", "--disable-dev-shm-usage"]
        )
        context = await browser.new_context(
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            viewport={"width": 1280, "height": 800},
        )
        await context.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
        page = await context.new_page()

        session_loaded = await load_session(context)
        if not session_loaded:
            await browser.close()
            await login_linkedin_visible()
            # Re-open headless browser with fresh session
            browser  = await p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-blink-features=AutomationControlled", "--disable-dev-shm-usage"])
            context  = await browser.new_context(user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36", viewport={"width": 1280, "height": 800})
            await context.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
            page = await context.new_page()
            await load_session(context)
        else:
            await page.goto("https://www.linkedin.com/feed")
            await page.wait_for_timeout(2000)
            if "login" in page.url or "authwall" in page.url:
                print("Session expired, re-logging in...")
                await browser.close()
                await login_linkedin_visible()
                browser  = await p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-blink-features=AutomationControlled", "--disable-dev-shm-usage"])
                context  = await browser.new_context(user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36", viewport={"width": 1280, "height": 800})
                await context.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
                page = await context.new_page()
                await load_session(context)

        for keyword in JOB_KEYWORDS:
            print(f"Searching: {keyword}...")
            jobs = await search_jobs(page, keyword)
            for job in jobs:
                if not already_seen(job["id"]):
                    if not is_relevant_job(job):
                        save_job(job)
                        update_job_status(job["id"], "skipped")
                        print(f"  Filtered irrelevant: {job['title']} @ {job['company']}")
                        continue
                    save_job(job)
                    send_job_for_approval(job)
                    new_jobs += 1
                    await asyncio.sleep(1)

        await browser.close()

    if new_jobs == 0:
        send_telegram("💼 *Job Search Complete*\nNo new Easy Apply jobs found matching your profile.")
    else:
        send_telegram(f"💼 Found *{new_jobs} new jobs*! Review above and tap ✅ Apply or ❌ Skip.")


async def apply_approved():
    """Apply to all Telegram-approved jobs."""
    init_db()
    approved = get_pending_jobs()

    if not approved:
        send_telegram("📋 No approved jobs to apply to yet. Use /findjobs first, then tap ✅ on jobs you want.")
        return

    send_telegram(f"🚀 Applying to *{len(approved)} approved jobs*...")

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-blink-features=AutomationControlled", "--disable-dev-shm-usage"]
        )
        context = await browser.new_context(
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            viewport={"width": 1280, "height": 800},
        )
        await context.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
        page = await context.new_page()

        await load_session(context)
        await page.goto("https://www.linkedin.com/feed")
        await page.wait_for_timeout(2000)

        applied = 0
        for job in approved:
            resume_pdf = None
            cover_letter = None

            # 1. Tailor resume + generate PDF + cover letter
            try:
                from resume_tailor import tailor_for_job
                tailored_text, resume_pdf, cover_letter = await tailor_for_job(job, str(SESSION_FILE))
                if tailored_text:
                    conn = sqlite3.connect(DB_PATH)
                    conn.execute("UPDATE jobs SET tailored_resume=? WHERE id=?", (tailored_text, job["id"]))
                    conn.commit()
                    conn.close()
                    send_telegram(
                        f"📄 *Tailored Resume for {job['title']} @ {job['company']}*\n\n"
                        f"```\n{tailored_text[:600]}...\n```\n"
                        f"_{('PDF ready for upload' if resume_pdf else 'PDF unavailable')}_"
                    )
                if cover_letter:
                    send_telegram(f"✉️ *Cover Letter*: _{cover_letter}_")
            except Exception as e:
                print(f"  Resume tailor error: {e}")

            # 2. Apply with tailored PDF + cover letter
            try:
                result = await apply_to_job(page, job, resume_pdf=resume_pdf, cover_letter=cover_letter)
            except Exception as e:
                print(f"  Apply error for {job['title']}: {e}")
                result = "failed"
            finally:
                if resume_pdf:
                    Path(resume_pdf).unlink(missing_ok=True)

            status = result if result in ("applied", "manual") else "failed"
            update_job_status(job["id"], status)

            if result == "applied":
                applied += 1
                send_telegram(f"✅ Applied: *{job['title']}* at {job['company']}")

                # 3. Recruiter outreach
                try:
                    recruiter = await find_and_connect_recruiter(page, job)
                    if recruiter:
                        conn = sqlite3.connect(DB_PATH)
                        conn.execute(
                            "UPDATE jobs SET recruiter=? WHERE id=?",
                            (recruiter, job["id"])
                        )
                        conn.commit()
                        conn.close()
                        send_telegram(f"🤝 Connection request sent to recruiter at *{job['company']}*")
                except Exception as e:
                    print(f"  Recruiter outreach error: {e}")
            elif result == "manual":
                pass  # apply_external already sent the Telegram notification with the URL
            else:
                send_telegram(f"❌ Failed to apply to *{job['title']}* at {job['company']}")

            await asyncio.sleep(5)

        await browser.close()

    send_telegram(f"🎉 Done! Applied to *{applied}/{len(approved)}* jobs.")


def poll_approvals():
    """Poll Telegram for ✅/❌ button taps."""
    offset = None
    print("Polling for approvals (30 seconds)...")
    end = time.time() + 30

    while time.time() < end:
        params = {"timeout": 5, "allowed_updates": ["callback_query"]}
        if offset:
            params["offset"] = offset
        resp = requests.get(f"{TELEGRAM_API}/getUpdates", params=params, timeout=10)
        if resp.ok:
            for update in resp.json().get("result", []):
                offset = update["update_id"] + 1
                handle_callback(update)
        time.sleep(2)


async def auto_apply():
    """Find jobs and apply immediately — no Telegram approval step."""
    init_db()

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-blink-features=AutomationControlled", "--disable-dev-shm-usage"]
        )
        context = await browser.new_context(
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            viewport={"width": 1280, "height": 800},
        )
        await context.add_init_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
        page = await context.new_page()
        await load_session(context)
        await page.goto("https://www.linkedin.com/feed")
        await page.wait_for_timeout(2000)

        if "login" in page.url or "authwall" in page.url:
            send_telegram("⚠️ LinkedIn session expired — re-login needed.")
            await browser.close()
            return

        # Phase 1: find all new relevant jobs
        new_jobs = []
        filtered = 0
        for keyword in JOB_KEYWORDS:
            jobs = await search_jobs(page, keyword)
            for job in jobs:
                if not already_seen(job["id"]):
                    if not is_relevant_job(job):
                        save_job(job)
                        update_job_status(job["id"], "skipped")
                        filtered += 1
                        print(f"  Filtered: {job['title']} @ {job['company']}")
                        continue
                    save_job(job)
                    update_job_status(job["id"], "approved")
                    new_jobs.append(job)
                    await asyncio.sleep(1)

        if filtered:
            send_telegram(f"🚫 Filtered *{filtered} irrelevant jobs* (Java-only, staffing agency, QA, etc.)")

        if not new_jobs:
            send_telegram("💼 *Auto Apply*\nNo new Easy Apply jobs found.")
            await browser.close()
            return

        send_telegram(f"💼 Found *{len(new_jobs)} new jobs* — applying now, no approval needed...")

        # Phase 2: tailor + apply immediately
        applied = 0
        for job in new_jobs:
            resume_pdf = None
            cover_letter = None
            try:
                from resume_tailor import tailor_for_job
                tailored_text, resume_pdf, cover_letter = await tailor_for_job(job, str(SESSION_FILE))
                if tailored_text:
                    conn = sqlite3.connect(DB_PATH)
                    conn.execute("UPDATE jobs SET tailored_resume=? WHERE id=?", (tailored_text, job["id"]))
                    conn.commit()
                    conn.close()
            except Exception as e:
                print(f"  Tailor error for {job['title']}: {e}")

            try:
                result = await apply_to_job(page, job, resume_pdf=resume_pdf, cover_letter=cover_letter)
            except Exception as e:
                print(f"  Apply error for {job['title']}: {e}")
                result = "failed"
            finally:
                if resume_pdf:
                    Path(resume_pdf).unlink(missing_ok=True)

            status = result if result in ("applied", "manual") else "failed"
            update_job_status(job["id"], status)

            if result == "applied":
                applied += 1
                send_telegram(f"✅ Applied: *{job['title']}* at {job['company']}")
                try:
                    recruiter = await find_and_connect_recruiter(page, job)
                    if recruiter:
                        conn = sqlite3.connect(DB_PATH)
                        conn.execute("UPDATE jobs SET recruiter=? WHERE id=?", (recruiter, job["id"]))
                        conn.commit()
                        conn.close()
                        send_telegram(f"🤝 Recruiter outreach sent at *{job['company']}*")
                except Exception as e:
                    print(f"  Recruiter error: {e}")
            elif result == "manual":
                pass  # apply_external already sent the Telegram notification with the URL
            else:
                send_telegram(f"❌ Failed to apply to *{job['title']}* at {job['company']}")

            await asyncio.sleep(5)

        await browser.close()
    send_telegram(f"🎉 Done! *{applied}/{len(new_jobs)}* applications submitted.")


async def do_login():
    """Open visible browser, auto-fill credentials and save session."""
    await login_linkedin_visible()


if __name__ == "__main__":
    import sys
    cmd = sys.argv[1] if len(sys.argv) > 1 else "find"

    if cmd == "find":
        asyncio.run(find_jobs())
    elif cmd == "apply":
        asyncio.run(apply_approved())
    elif cmd == "autoapply":
        asyncio.run(auto_apply())
    elif cmd == "followup":
        asyncio.run(send_followups())
    elif cmd == "poll":
        poll_approvals()
    elif cmd == "login":
        asyncio.run(do_login())
