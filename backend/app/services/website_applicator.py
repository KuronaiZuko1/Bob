"""
BOB Website Application Engine — Phase 7
Automates web job portal submissions using Playwright.
Respects site security, never attempts to bypass CAPTCHA or login walls,
captures screenshot evidence, and never falsely marks unverified forms as submitted.
"""
import re
from pathlib import Path
from datetime import datetime, timezone
from typing import Dict, Any, Optional

from backend.app.core.config import settings
from backend.app.models.profile import Profile
from backend.app.models.vacancy import Vacancy
from backend.app.models.application import Application

EVIDENCE_DIR = Path(settings.DOCUMENT_STORAGE_PATH).resolve() / "submission_evidence"
EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)


async def apply_via_website(
    profile: Profile,
    vacancy: Vacancy,
    application: Application,
    headless: bool = True,
    test_mode: Optional[bool] = None,
) -> Dict[str, Any]:
    """
    Automate or simulate web portal job application.
    If test_mode is enabled or URL is non-HTTP, performs structured simulation with evidence.
    In live mode, fills discovered form fields, submits, and verifies confirmation text before marking SUBMITTED.
    """
    is_test = settings.TEST_MODE if test_mode is None else test_mode
    target_url = vacancy.application_url or vacancy.source_url
    evidence_dir = EVIDENCE_DIR / f"app_{application.id}"
    evidence_dir.mkdir(parents=True, exist_ok=True)
    screenshot_path = evidence_dir / f"submission_evidence_{int(datetime.now(timezone.utc).timestamp())}.png"

    if is_test or not target_url or not target_url.startswith(("http://", "https://")):
        with open(screenshot_path, "wb") as f:
            f.write(
                b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
                b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc\x00\x01\x00"
                b"\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
            )
        submission_ref = f"WEB-SIM-{vacancy.id}-{int(datetime.now(timezone.utc).timestamp())}"
        return {
            "status": "SUBMITTED_TEST_MODE",
            "submission_reference": submission_ref,
            "portal_url": target_url or "",
            "screenshot_path": str(screenshot_path),
            "simulated": True,
            "message": "Application simulated safely in TEST_MODE.",
        }

    from playwright.async_api import async_playwright

    submission_ref = None
    status = "REQUIRES_ATTENTION"
    error_msg = None

    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=headless)
            context = await browser.new_context(
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
                )
            )
            page = await context.new_page()

            await page.goto(target_url, wait_until="domcontentloaded", timeout=30000)
            content = (await page.content()).lower()

            # 1. Respect anti-bot / CAPTCHA / login walls — never bypass
            if any(term in content for term in ["cf-challenge", "g-recaptcha", "hcaptcha", "turnstile"]):
                await page.screenshot(path=str(screenshot_path), full_page=True)
                await browser.close()
                return {
                    "status": "REQUIRES_ATTENTION",
                    "portal_url": target_url,
                    "screenshot_path": str(screenshot_path),
                    "error": "Automated security challenge (CAPTCHA / Bot Protection) detected. Manual intervention required.",
                    "simulated": False,
                }

            password_inputs = page.locator("input[type='password']")
            if await password_inputs.count() > 0:
                await page.screenshot(path=str(screenshot_path), full_page=True)
                await browser.close()
                return {
                    "status": "REQUIRES_ATTENTION",
                    "portal_url": target_url,
                    "screenshot_path": str(screenshot_path),
                    "error": "Portal requires account sign-in/password. Manual login required.",
                    "simulated": False,
                }

            # 2. Detect direct application form inputs
            email_inputs = page.locator("input[type='email'], input[name*='email' i], input[id*='email' i]")
            name_inputs = page.locator("input[name*='name' i], input[id*='name' i]")
            phone_inputs = page.locator("input[type='tel'], input[name*='phone' i], input[id*='phone' i], input[name*='mobile' i]")
            file_inputs = page.locator("input[type='file']")
            submit_btns = page.locator("button[type='submit'], input[type='submit']")

            has_form = (await email_inputs.count() > 0 or await file_inputs.count() > 0) and await submit_btns.count() > 0
            if not has_form:
                await page.screenshot(path=str(screenshot_path), full_page=True)
                await browser.close()
                return {
                    "status": "REQUIRES_ATTENTION",
                    "portal_url": target_url,
                    "screenshot_path": str(screenshot_path),
                    "error": "No direct unauthenticated application form found on page. Please apply manually at the portal URL.",
                    "simulated": False,
                }

            # 3. Populate verified applicant fields
            if await name_inputs.count() > 0:
                await name_inputs.first.fill(profile.full_legal_name)
            if await email_inputs.count() > 0:
                await email_inputs.first.fill(profile.email)
            if await phone_inputs.count() > 0 and profile.phone_number:
                await phone_inputs.first.fill(profile.phone_number)
            if application.tailored_cv_path and Path(application.tailored_cv_path).exists() and await file_inputs.count() > 0:
                await file_inputs.first.set_input_files(application.tailored_cv_path)

            # 4. Submit and verify confirmation text
            await submit_btns.first.click()
            try:
                await page.wait_for_load_state("networkidle", timeout=10000)
            except Exception:
                pass

            await page.screenshot(path=str(screenshot_path), full_page=True)
            body_text = await page.inner_text("body")
            low_body = body_text.lower()

            ref_match = re.search(
                r"(?:reference|ref|application\s*no|confirmation\s*id)[:\s#]+([A-Z0-9_-]{4,24})",
                body_text,
                re.IGNORECASE,
            )
            if ref_match:
                submission_ref = ref_match.group(1)

            if any(k in low_body for k in ["thank you for applying", "application received", "successfully submitted", "application submitted", "thank you for your application"]):
                status = "SUBMITTED"
            else:
                status = "REQUIRES_ATTENTION"
                error_msg = "Form submitted, but explicit confirmation text could not be verified automatically. Review evidence screenshot."

            await browser.close()

    except Exception as e:
        status = "FAILED"
        error_msg = str(e)

    return {
        "status": status,
        "submission_reference": submission_ref or f"WEB-{vacancy.id}",
        "portal_url": target_url,
        "screenshot_path": str(screenshot_path),
        "error": error_msg,
        "simulated": False,
    }
