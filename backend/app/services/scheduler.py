"""
BOB Background Scheduler — Phase 9
Orchestrates autonomous job discovery, AI eligibility evaluation,
document generation, and application dispatching at configurable intervals.
Respects master pause switch, DB-persisted settings, and never applies to ineligible positions.
"""
import asyncio
import logging
from typing import Optional

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger

from backend.app.core.config import settings
from backend.app.core.database import SessionLocal
from backend.app.models.application import Application
from backend.app.models.profile import Profile
from backend.app.models.settings import SystemSetting
from backend.app.models.vacancy import EligibilityDecision, Vacancy
from backend.app.services.application_dispatcher import dispatch_application, get_persisted_setting
from backend.app.services.discovery.pipeline import JobDiscoveryPipeline
from backend.app.services.telegram_bot import send_telegram_notification

logger = logging.getLogger("bob.scheduler")
_scheduler: Optional[BackgroundScheduler] = None


async def run_autonomous_cycle():
    """
    Core autonomous loop executed on schedule:
    1. Check master pause state.
    2. Discover vacancies across registered live SA job source adapters.
    3. Evaluate eligibility for newly discovered vacancies.
    4. If auto_apply_enabled is True, generate truthful documents and dispatch eligible applications.
    5. Send summary notification via Telegram.
    """
    db = SessionLocal()
    try:
        pause_setting = db.query(SystemSetting).filter(SystemSetting.key == "agent_paused").first()
        is_paused = pause_setting.value == "true" if pause_setting else False
        if is_paused:
            logger.info("[Scheduler] Bob is currently PAUSED. Skipping cycle.")
            return

        logger.info("[Scheduler] Starting scheduled autonomous job discovery cycle...")

        # 1. Run discovery pipeline
        pipeline = JobDiscoveryPipeline()
        discovery_result = await pipeline.run(db)
        discovered_count = discovery_result.get("new_vacancies_added", 0)

        # 2. Evaluate auto-apply for ELIGIBLE vacancies
        profile = db.query(Profile).first()
        if not profile:
            logger.warning("[Scheduler] No profile configured. Skipping application generation.")
            return

        eligible_vacancies = (
            db.query(Vacancy)
            .join(EligibilityDecision)
            .filter(EligibilityDecision.classification == "ELIGIBLE")
            .all()
        )

        auto_apply = get_persisted_setting(db, "auto_apply_enabled", settings.AUTO_APPLY_ENABLED)
        is_test = get_persisted_setting(db, "test_mode", settings.TEST_MODE)
        applied_count = 0

        if auto_apply:
            for vac in eligible_vacancies:
                existing_app = db.query(Application).filter(Application.vacancy_id == vac.id).first()
                if existing_app and existing_app.status in [
                    "SUBMITTED",
                    "SENT",
                    "SUBMITTED_TEST_MODE",
                    "SENT_TEST_MODE",
                    "REQUIRES_ATTENTION",
                ]:
                    continue

                try:
                    app_record = existing_app or Application(
                        vacancy_id=vac.id,
                        profile_id=profile.id,
                        status="PENDING",
                        application_method="email" if vac.application_email else "website",
                        notes="Created autonomously by BOB scheduler.",
                    )
                    if not existing_app:
                        db.add(app_record)
                        db.flush()

                    await dispatch_application(db, profile, vac, app_record)
                    if app_record.status in ["SUBMITTED", "SUBMITTED_TEST_MODE"]:
                        applied_count += 1
                except Exception as ex:
                    logger.error(f"[Scheduler] Failed to process auto-application for vacancy {vac.id}: {ex}")
                    db.rollback()

        summary = (
            f"🔄 <b>BOB Scheduled Cycle Completed</b>\n"
            f"• New vacancies discovered: {discovered_count}\n"
            f"• Total eligible: {len(eligible_vacancies)}\n"
            f"• Applications processed: {applied_count}\n"
            f"• Mode: {'Test Mode (Simulated)' if is_test else 'Live'}"
        )
        logger.info(summary.replace("<b>", "").replace("</b>", ""))
        await send_telegram_notification(summary)

    except Exception as e:
        logger.error(f"[Scheduler] Unhandled error during scheduled cycle: {e}")
    finally:
        db.close()


def _scheduled_job_wrapper():
    """Sync wrapper for APScheduler background thread."""
    asyncio.run(run_autonomous_cycle())


def start_scheduler():
    """Initialize and start the background scheduler."""
    global _scheduler
    if _scheduler and _scheduler.running:
        return _scheduler

    db = SessionLocal()
    try:
        interval_hours = max(1, get_persisted_setting(db, "job_search_interval_hours", settings.JOB_SEARCH_INTERVAL_HOURS))
    finally:
        db.close()

    _scheduler = BackgroundScheduler(timezone="UTC")
    _scheduler.add_job(
        _scheduled_job_wrapper,
        trigger=IntervalTrigger(hours=interval_hours),
        id="bob_job_discovery_cycle",
        replace_existing=True,
        max_instances=1,
    )
    _scheduler.start()
    logger.info(f"[Scheduler] Started APScheduler running every {interval_hours} hour(s).")
    return _scheduler


def shutdown_scheduler():
    """Gracefully shut down the background scheduler."""
    global _scheduler
    if _scheduler and _scheduler.running:
        _scheduler.shutdown(wait=False)
        logger.info("[Scheduler] Background scheduler shut down.")
