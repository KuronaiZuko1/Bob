"""
BOB Telegram Bot Service — Phase 8
Enables remote monitoring, document upload to vault, and control of Bob via Telegram.
Restricted to TELEGRAM_ALLOWED_USER_ID.
Never leaks South African ID numbers or sensitive document secrets.
"""
import asyncio
import logging
from datetime import datetime, timezone
from typing import Optional
import httpx

from backend.app.core.config import settings
from backend.app.core.database import SessionLocal
from backend.app.models.application import Application, ApplicationLog
from backend.app.models.document import Document
from backend.app.models.profile import Profile
from backend.app.models.settings import SystemSetting
from backend.app.models.vacancy import EligibilityDecision, Vacancy
from backend.app.services.document_processor import classify_document, extract_text, mask_sa_id_numbers
from backend.app.services.vault import encrypt_and_store

logger = logging.getLogger("bob.telegram")
_polling_task: Optional[asyncio.Task] = None


def _get_tg_config(db):
    token_s = db.query(SystemSetting).filter(SystemSetting.key == "telegram_bot_token").first()
    uid_s = db.query(SystemSetting).filter(SystemSetting.key == "telegram_allowed_user_id").first()
    test_s = db.query(SystemSetting).filter(SystemSetting.key == "test_mode").first()

    token = token_s.value if token_s and token_s.value else settings.TELEGRAM_BOT_TOKEN
    uid = int(uid_s.value) if uid_s and uid_s.value else settings.TELEGRAM_ALLOWED_USER_ID
    test_mode = (test_s.value.lower() in ("true", "1", "yes")) if test_s else settings.TEST_MODE
    return token, uid, test_mode


async def send_telegram_notification(text: str) -> bool:
    """
    Send high-priority status notification or alert to the configured user.
    Masks any accidental SA ID numbers before transmitting over Telegram.
    """
    db = SessionLocal()
    try:
        token, allowed_uid, _ = _get_tg_config(db)
    finally:
        db.close()

    if not token or not allowed_uid:
        logger.debug("Telegram notification skipped (Bot token or Allowed User ID not configured).")
        return False

    safe_text = mask_sa_id_numbers(text)
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": allowed_uid,
        "text": safe_text,
        "parse_mode": "HTML",
    }

    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            res = await client.post(url, json=payload)
            return res.status_code == 200
    except Exception as e:
        logger.error(f"Failed to deliver Telegram notification: {e}")
        return False


def get_telegram_status_summary() -> str:
    """Generate real high-level status message for Telegram."""
    db = SessionLocal()
    try:
        _, _, is_test = _get_tg_config(db)
        pause_setting = db.query(SystemSetting).filter(SystemSetting.key == "agent_paused").first()
        is_paused = pause_setting.value == "true" if pause_setting else False
        status_badge = "⏸ PAUSED" if is_paused else "▶ ACTIVE"

        total_vacancies = db.query(Vacancy).count()
        eligible_vacancies = (
            db.query(Vacancy)
            .join(EligibilityDecision)
            .filter(EligibilityDecision.classification == "ELIGIBLE")
            .count()
        )
        total_apps = db.query(Application).count()
        submitted_apps = (
            db.query(Application)
            .filter(Application.status.in_(["SUBMITTED", "SENT", "SUBMITTED_TEST_MODE", "SENT_TEST_MODE"]))
            .count()
        )

        return (
            f"<b>🤖 BOB — Autonomous Job Agent</b>\n"
            f"Status: <b>{status_badge}</b>\n"
            f"Test Mode: {'ON (Simulated)' if is_test else 'OFF (Live)'}\n\n"
            f"📊 <b>Statistics:</b>\n"
            f"• Total Discovered: {total_vacancies}\n"
            f"• Eligible Vacancies: {eligible_vacancies}\n"
            f"• Applications Created: {total_apps}\n"
            f"• Applications Submitted: {submitted_apps}\n"
            f"• Target Market: {settings.JOB_MARKET}\n"
        )
    finally:
        db.close()


def _generate_daily_report() -> str:
    """Generate a real daily breakdown report for /report."""
    db = SessionLocal()
    try:
        today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        new_vacs_today = db.query(Vacancy).filter(Vacancy.discovered_at >= today_start).count()
        apps_today = db.query(Application).filter(Application.submitted_at >= today_start).count()
        pending = db.query(Application).filter(Application.status == "PENDING").count()
        attention = db.query(Application).filter(Application.status.in_(["FAILED", "REQUIRES_ATTENTION"])).count()
        eligible = db.query(EligibilityDecision).filter(EligibilityDecision.classification == "ELIGIBLE").count()
        not_eligible = db.query(EligibilityDecision).filter(EligibilityDecision.classification == "NOT_ELIGIBLE").count()
        uncertain = db.query(EligibilityDecision).filter(EligibilityDecision.classification == "UNCERTAIN").count()

        return (
            f"📈 <b>BOB Daily Report ({datetime.now(timezone.utc).strftime('%Y-%m-%d')})</b>\n\n"
            f"• Discovered Today: {new_vacs_today}\n"
            f"• Applications Submitted Today: {apps_today}\n"
            f"• Pending Submission: {pending}\n"
            f"• Needs Attention / Failed: {attention}\n\n"
            f"🎯 <b>Eligibility Totals:</b>\n"
            f"• Eligible: {eligible} | Uncertain: {uncertain} | Not Eligible: {not_eligible}"
        )
    finally:
        db.close()


def handle_telegram_command(command: str, user_id: Optional[int] = None) -> str:
    """
    Synchronous command handler for bot commands.
    Restricted to TELEGRAM_ALLOWED_USER_ID when configured.
    """
    db = SessionLocal()
    try:
        _, allowed_uid, _ = _get_tg_config(db)
        if allowed_uid and user_id and user_id != allowed_uid:
            return "⛔ Access Denied. You are not authorized to command BOB."

        cmd = command.strip().lower().split()[0]

        if cmd in ["/start", "/help"]:
            return (
                "🤖 <b>BOB Telegram Interface</b>\n\n"
                "Available commands:\n"
                "/status — Check agent operational status\n"
                "/stats — View vacancy &amp; application counts\n"
                "/report — Generate today's detailed report\n"
                "/pause — Pause background automation\n"
                "/resume — Resume background automation\n"
                "/vacancies — View 5 latest eligible vacancies\n"
                "/applied — View 5 latest applications\n"
                "/help — Show this menu\n\n"
                "📎 Send any PDF, DOCX, JPG, or PNG file directly here to store it encrypted in your Document Vault."
            )

        if cmd in ["/status", "/stats"]:
            return get_telegram_status_summary()

        if cmd == "/report":
            return _generate_daily_report()

        if cmd == "/pause":
            setting = db.query(SystemSetting).filter(SystemSetting.key == "agent_paused").first()
            if not setting:
                setting = SystemSetting(key="agent_paused", value="true")
                db.add(setting)
            else:
                setting.value = "true"
            db.commit()
            return "⏸ <b>BOB is now PAUSED.</b> Autonomous applications will not be sent."

        if cmd == "/resume":
            setting = db.query(SystemSetting).filter(SystemSetting.key == "agent_paused").first()
            if not setting:
                setting = SystemSetting(key="agent_paused", value="false")
                db.add(setting)
            else:
                setting.value = "false"
            db.commit()
            return "▶ <b>BOB is now ACTIVE.</b> Scheduled scanning and application processing resumed."

        if cmd == "/vacancies":
            vacancies = (
                db.query(Vacancy)
                .join(EligibilityDecision)
                .filter(EligibilityDecision.classification == "ELIGIBLE")
                .order_by(Vacancy.discovered_at.desc())
                .limit(5)
                .all()
            )
            if not vacancies:
                return "ℹ No eligible vacancies found yet. Run a discovery cycle."
            lines = ["🎯 <b>Latest Eligible Vacancies:</b>\n"]
            for v in vacancies:
                lines.append(f"• <b>{v.title}</b> at {v.employer} ({v.location or 'SA'})\n  Method: {v.application_method}")
            return "\n".join(lines)

        if cmd == "/applied":
            apps = db.query(Application).order_by(Application.created_at.desc()).limit(5).all()
            if not apps:
                return "ℹ No applications submitted yet."
            lines = ["📬 <b>Recent Applications:</b>\n"]
            for a in apps:
                vac_title = a.vacancy.title if a.vacancy else f"Vacancy #{a.vacancy_id}"
                lines.append(f"• #{a.id} — {vac_title} [{a.status}] via {a.application_method}")
            return "\n".join(lines)

        return f"❓ Unknown command: {command}. Type /help for options."
    finally:
        db.close()


async def _handle_telegram_file(client: httpx.AsyncClient, token: str, file_id: str, filename: str, mime_type: str) -> str:
    """Download file from Telegram, extract/classify text, encrypt, and store in BOB Document Vault."""
    res = await client.get(f"https://api.telegram.org/bot{token}/getFile", params={"file_id": file_id})
    if res.status_code != 200 or not res.json().get("ok"):
        return "⚠️ Failed to fetch file metadata from Telegram."
    file_path = res.json()["result"]["file_path"]
    dl_res = await client.get(f"https://api.telegram.org/file/bot{token}/{file_path}")
    if dl_res.status_code != 200:
        return "⚠️ Failed to download file content from Telegram."

    file_bytes = dl_res.content
    extracted = extract_text(file_bytes, filename, mime_type)
    category = classify_document(extracted, filename, user_hint="other")
    stored_name, stored_path, size_bytes, checksum = encrypt_and_store(file_bytes, filename)

    db = SessionLocal()
    try:
        profile = db.query(Profile).first()
        doc = Document(
            profile_id=profile.id if profile else None,
            original_filename=filename,
            stored_filename=stored_name,
            file_path=stored_path,
            file_type=mime_type,
            file_size_bytes=size_bytes,
            document_category=category,
            extracted_text=mask_sa_id_numbers(extracted),
            is_verified=False,
            is_encrypted=True,
            checksum=checksum,
        )
        db.add(doc)
        db.add(
            ApplicationLog(
                level="INFO",
                message=f"Telegram document uploaded & encrypted: {filename} ({category})",
            )
        )
        db.commit()
    finally:
        db.close()

    return f"✅ Saved <b>{filename}</b> to your encrypted Document Vault (classified as <code>{category}</code>)."


async def _telegram_polling_loop():
    """Long-poll Telegram getUpdates so the user can send commands and upload documents in real time."""
    offset = 0
    logger.info("[Telegram] Starting real-time Bot API listener...")
    while True:
        try:
            db = SessionLocal()
            try:
                token, allowed_uid, _ = _get_tg_config(db)
            finally:
                db.close()

            if not token:
                await asyncio.sleep(15)
                continue

            async with httpx.AsyncClient(timeout=35.0) as client:
                res = await client.get(
                    f"https://api.telegram.org/bot{token}/getUpdates",
                    params={"offset": offset, "timeout": 25},
                )
                if res.status_code != 200:
                    await asyncio.sleep(5)
                    continue
                data = res.json()
                for update in data.get("result", []):
                    offset = max(offset, update["update_id"] + 1)
                    msg = update.get("message")
                    if not msg:
                        continue
                    from_id = (msg.get("from") or {}).get("id")
                    chat_id = (msg.get("chat") or {}).get("id")
                    if allowed_uid and from_id != allowed_uid:
                        await client.post(
                            f"https://api.telegram.org/bot{token}/sendMessage",
                            json={"chat_id": chat_id, "text": "⛔ Unauthorized user."},
                        )
                        continue

                    reply = None
                    if msg.get("text") and msg["text"].startswith("/"):
                        reply = handle_telegram_command(msg["text"], user_id=from_id)
                    elif msg.get("document"):
                        d = msg["document"]
                        reply = await _handle_telegram_file(
                            client,
                            token,
                            d["file_id"],
                            d.get("file_name", "telegram_upload.pdf"),
                            d.get("mime_type", "application/pdf"),
                        )
                    elif msg.get("photo"):
                        largest = msg["photo"][-1]
                        reply = await _handle_telegram_file(
                            client,
                            token,
                            largest["file_id"],
                            f"telegram_photo_{largest['file_unique_id']}.jpg",
                            "image/jpeg",
                        )

                    if reply:
                        await client.post(
                            f"https://api.telegram.org/bot{token}/sendMessage",
                            json={"chat_id": chat_id, "text": mask_sa_id_numbers(reply), "parse_mode": "HTML"},
                        )
        except asyncio.CancelledError:
            logger.info("[Telegram] Bot listener stopped.")
            break
        except Exception as e:
            logger.debug(f"[Telegram] Polling retry after error: {e}")
            await asyncio.sleep(5)


def start_telegram_polling():
    global _polling_task
    if _polling_task and not _polling_task.done():
        return
    try:
        loop = asyncio.get_running_loop()
        _polling_task = loop.create_task(_telegram_polling_loop())
    except RuntimeError:
        pass


def stop_telegram_polling():
    global _polling_task
    if _polling_task and not _polling_task.done():
        _polling_task.cancel()
