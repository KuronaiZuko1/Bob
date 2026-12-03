"""
Shared Application Dispatcher for BOB.
Used by both manual API submission (`POST /api/applications/{id}/submit`)
and the autonomous background scheduler.
"""
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from sqlalchemy.orm import Session

from backend.app.core.config import settings
from backend.app.models.application import (
    Application,
    ApplicationLog,
    EmailSubmission,
    WebsiteSubmission,
)
from backend.app.models.profile import Profile
from backend.app.models.settings import SystemSetting
from backend.app.models.vacancy import Vacancy
from backend.app.services.document_generator import (
    generate_tailored_cover_letter,
    generate_tailored_cv,
)
from backend.app.services.gmail_service import send_application_email
from backend.app.services.telegram_bot import send_telegram_notification
from backend.app.services.website_applicator import apply_via_website


def get_persisted_setting(db: Session, key: str, default):
    """Read persisted SystemSetting from database with typed fallback."""
    s = db.query(SystemSetting).filter(SystemSetting.key == key).first()
    if not s:
        return default
    val = s.value
    if isinstance(default, bool):
        return val.lower() in ("true", "1", "yes")
    if isinstance(default, int):
        try:
            return int(val)
        except ValueError:
            return default
    return val


async def dispatch_application(
    db: Session,
    profile: Profile,
    vacancy: Vacancy,
    app_record: Application,
) -> Application:
    """
    Ensure tailored documents exist and dispatch application via Email or Web Portal.
    Normalizes Application.status cleanly:
      - Email/Web live success: 'SUBMITTED'
      - Email/Web test-mode simulation: 'SUBMITTED_TEST_MODE'
      - Needs user intervention (CAPTCHA/login/missing URL): 'REQUIRES_ATTENTION'
      - Transport/auth failure: 'FAILED'
    """
    is_test = get_persisted_setting(db, "test_mode", settings.TEST_MODE)
    cc_email = get_persisted_setting(db, "email_default_cc", "") or get_persisted_setting(db, "default_cc", "")

    if not app_record.tailored_cv_path or not Path(app_record.tailored_cv_path).exists():
        docx_path, pdf_path = generate_tailored_cv(profile, vacancy)
        cl_path = generate_tailored_cover_letter(profile, vacancy)
        app_record.tailored_cv_path = pdf_path
        app_record.cover_letter_path = cl_path
        if not app_record.notes:
            app_record.notes = f"Tailored CV (DOCX): {docx_path}"

    method = (app_record.application_method or vacancy.application_method or "email").lower()
    if method == "email" and not vacancy.application_email and vacancy.application_url:
        method = "website"
    app_record.application_method = method

    submission_success = False

    if method == "email" and vacancy.application_email:
        res = send_application_email(
            profile,
            vacancy,
            app_record,
            test_mode=is_test,
            cc_email=cc_email or None,
        )
        raw_status = res.get("status", "FAILED")
        if raw_status == "SENT":
            app_record.status = "SUBMITTED"
            app_record.submitted_at = datetime.now(timezone.utc)
            submission_success = True
        elif raw_status == "SENT_TEST_MODE":
            app_record.status = "SUBMITTED_TEST_MODE"
            app_record.submitted_at = datetime.now(timezone.utc)
            submission_success = True
        else:
            app_record.status = "FAILED"
            app_record.notes = res.get("error") or app_record.notes

        sub_record = db.query(EmailSubmission).filter(EmailSubmission.application_id == app_record.id).first()
        if not sub_record:
            sub_record = EmailSubmission(
                application_id=app_record.id,
                recipient_email=vacancy.application_email,
                subject=res.get("subject", f"Application: {vacancy.title}"),
                gmail_message_id=res.get("message_id"),
                status=raw_status,
            )
            db.add(sub_record)
        else:
            sub_record.gmail_message_id = res.get("message_id")
            sub_record.status = raw_status

        log_msg = (
            f"Email application to {vacancy.application_email} -> {raw_status}"
            + (f" ({res.get('error')})" if res.get("error") else "")
        )

    elif vacancy.application_url or vacancy.source_url:
        res = await apply_via_website(profile, vacancy, app_record, test_mode=is_test)
        raw_status = res.get("status", "REQUIRES_ATTENTION")
        app_record.status = raw_status
        if raw_status in ["SUBMITTED", "SUBMITTED_TEST_MODE"]:
            app_record.submitted_at = datetime.now(timezone.utc)
            submission_success = True
        elif res.get("error"):
            app_record.notes = res.get("error")

        web_record = db.query(WebsiteSubmission).filter(WebsiteSubmission.application_id == app_record.id).first()
        if not web_record:
            web_record = WebsiteSubmission(
                application_id=app_record.id,
                portal_url=res.get("portal_url", vacancy.application_url or vacancy.source_url),
                submission_reference=res.get("submission_reference"),
                screenshot_path=res.get("screenshot_path"),
                status=raw_status,
            )
            db.add(web_record)
        else:
            web_record.submission_reference = res.get("submission_reference")
            web_record.screenshot_path = res.get("screenshot_path")
            web_record.status = raw_status

        log_msg = (
            f"Website application ({web_record.portal_url}) -> {raw_status}"
            + (f" Ref: {res.get('submission_reference')}" if res.get("submission_reference") else "")
            + (f" | {res.get('error')}" if res.get("error") else "")
        )
    else:
        app_record.status = "REQUIRES_ATTENTION"
        log_msg = "Application has no valid email address or portal URL."

    db.add(
        ApplicationLog(
            application_id=app_record.id,
            level="INFO" if submission_success else "WARNING",
            message=log_msg,
        )
    )
    db.commit()
    db.refresh(app_record)

    try:
        tg_text = (
            f"📬 <b>Application Update:</b> {vacancy.title} at {vacancy.employer}\n"
            f"Status: <b>{app_record.status}</b> via {method.upper()}\n"
            f"Mode: {'Test Mode (Simulated)' if is_test else 'Live'}"
        )
        await send_telegram_notification(tg_text)
    except Exception:
        pass

    return app_record
