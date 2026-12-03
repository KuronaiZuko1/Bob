from datetime import datetime, timezone
from typing import List
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.core.database import get_db
from backend.app.models.application import (
    Application,
    ApplicationLog,
    EmailSubmission,
    WebsiteSubmission,
)
from backend.app.models.settings import SystemSetting
from backend.app.models.vacancy import EligibilityDecision, Vacancy
from backend.app.schemas.stats import ActivityItem, DailyStats

router = APIRouter(prefix="/stats", tags=["Stats"])

SUBMITTED_STATUSES = ["SUBMITTED", "SENT", "SUBMITTED_TEST_MODE", "SENT_TEST_MODE"]
EMAIL_SENT_STATUSES = ["SENT", "SENT_TEST_MODE"]
WEB_SUBMITTED_STATUSES = ["SUBMITTED", "SUBMITTED_TEST_MODE"]


@router.get("", response_model=DailyStats)
@router.get("/overview", response_model=DailyStats)
def get_dashboard_stats(db: Session = Depends(get_db)):
    """Calculate real aggregate job application and discovery statistics."""
    total_discovered = db.query(Vacancy).count()

    eligible_count = (
        db.query(EligibilityDecision)
        .filter(EligibilityDecision.classification == "ELIGIBLE")
        .count()
    )
    ineligible_count = (
        db.query(EligibilityDecision)
        .filter(EligibilityDecision.classification == "NOT_ELIGIBLE")
        .count()
    )
    uncertain_count = (
        db.query(EligibilityDecision)
        .filter(EligibilityDecision.classification == "UNCERTAIN")
        .count()
    )

    applications_submitted_total = (
        db.query(Application)
        .filter(Application.status.in_(SUBMITTED_STATUSES))
        .count()
    )

    today_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    applications_submitted_today = (
        db.query(Application)
        .filter(
            Application.status.in_(SUBMITTED_STATUSES),
            Application.submitted_at >= today_start,
        )
        .count()
    )

    email_applications_sent = (
        db.query(EmailSubmission)
        .filter(EmailSubmission.status.in_(EMAIL_SENT_STATUSES))
        .count()
    )
    website_applications_submitted = (
        db.query(WebsiteSubmission)
        .filter(WebsiteSubmission.status.in_(WEB_SUBMITTED_STATUSES))
        .count()
    )
    failed_applications = (
        db.query(Application)
        .filter(Application.status.in_(["FAILED", "REQUIRES_ATTENTION"]))
        .count()
    )
    pending_applications = (
        db.query(Application)
        .filter(Application.status == "PENDING")
        .count()
    )

    pause_setting = db.query(SystemSetting).filter(SystemSetting.key == "agent_paused").first()
    is_paused = pause_setting.value == "true" if pause_setting else False
    agent_status = "Paused" if is_paused else "Active"

    return DailyStats(
        total_discovered=total_discovered,
        eligible_count=eligible_count,
        ineligible_count=ineligible_count,
        uncertain_count=uncertain_count,
        applications_submitted_total=applications_submitted_total,
        applications_submitted_today=applications_submitted_today,
        email_applications_sent=email_applications_sent,
        website_applications_submitted=website_applications_submitted,
        failed_applications=failed_applications,
        pending_applications=pending_applications,
        agent_status=agent_status,
    )


@router.get("/activity", response_model=List[ActivityItem])
def get_recent_activity(db: Session = Depends(get_db)):
    """Retrieve real recent agent actions across discovery, eligibility, documents, and submissions."""
    logs = db.query(ApplicationLog).order_by(ApplicationLog.timestamp.desc()).limit(20).all()

    activity = []
    for log in logs:
        activity.append(
            ActivityItem(
                id=log.id,
                type="error" if log.level == "ERROR" else ("warning" if log.level == "WARNING" else "application"),
                title=f"Agent Log ({log.level})",
                description=log.message,
                timestamp=log.timestamp.strftime("%Y-%m-%d %H:%M") if log.timestamp else "",
                status=log.level.lower(),
            )
        )

    return activity
