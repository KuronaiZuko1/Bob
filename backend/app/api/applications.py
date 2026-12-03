"""
BOB Applications API
Endpoints for document generation, application record management, submission dispatch, and file downloads.
"""
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from typing import List, Optional
from datetime import datetime, timezone

from backend.app.core.database import get_db
from backend.app.models.application import Application, ApplicationLog
from backend.app.models.profile import Profile
from backend.app.models.vacancy import Vacancy
from backend.app.schemas.application import ApplicationOut
from backend.app.services.document_generator import generate_tailored_cv, generate_tailored_cover_letter
from backend.app.services.application_dispatcher import dispatch_application

router = APIRouter(prefix="/applications", tags=["Applications"])


@router.get("", response_model=List[ApplicationOut])
def list_applications(
    status: Optional[str] = None,
    method: Optional[str] = None,
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    """Retrieve list of job applications submitted or pending."""
    query = db.query(Application)
    if status:
        upper_status = status.upper()
        if upper_status == "SUBMITTED":
            query = query.filter(Application.status.in_(["SUBMITTED", "SENT", "SUBMITTED_TEST_MODE", "SENT_TEST_MODE"]))
        else:
            query = query.filter(Application.status == upper_status)
    if method:
        query = query.filter(Application.application_method == method.lower())
    return query.order_by(Application.created_at.desc()).limit(limit).all()


@router.get("/{application_id}", response_model=ApplicationOut)
def get_application(application_id: int, db: Session = Depends(get_db)):
    """Retrieve detailed record of a single application."""
    app_record = db.query(Application).filter(Application.id == application_id).first()
    if not app_record:
        raise HTTPException(status_code=404, detail="Application record not found")
    return app_record


@router.post("/generate-documents/{vacancy_id}", response_model=ApplicationOut)
def generate_application_documents(vacancy_id: int, db: Session = Depends(get_db)):
    """
    Generate tailored CV and cover letter for an eligible/uncertain vacancy.
    Strictly rejects NOT_ELIGIBLE vacancies.
    """
    vacancy = db.query(Vacancy).filter(Vacancy.id == vacancy_id).first()
    if not vacancy:
        raise HTTPException(status_code=404, detail="Vacancy not found")

    elig_classification = (
        vacancy.eligibility_decision.classification
        if vacancy.eligibility_decision
        else "UNCERTAIN"
    )
    if elig_classification == "NOT_ELIGIBLE":
        reason = (
            vacancy.eligibility_decision.explanation
            if vacancy.eligibility_decision
            else "Mandatory criteria not met"
        )
        raise HTTPException(
            status_code=422,
            detail=f"Cannot generate documents for a NOT_ELIGIBLE vacancy. Reason: {reason}",
        )

    profile = db.query(Profile).first()
    if not profile:
        raise HTTPException(status_code=400, detail="No user profile found. Please complete your profile first.")

    application_method = "email" if vacancy.application_email else "website"

    existing = db.query(Application).filter(Application.vacancy_id == vacancy_id).first()
    if existing and existing.tailored_cv_path and Path(existing.tailored_cv_path).exists():
        return existing

    try:
        docx_path, pdf_path = generate_tailored_cv(profile, vacancy)
        cover_path = generate_tailored_cover_letter(profile, vacancy)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Document generation failed: {str(e)}")

    if existing:
        existing.tailored_cv_path = pdf_path
        existing.cover_letter_path = cover_path
        existing.updated_at = datetime.now(timezone.utc)
        app_record = existing
    else:
        app_record = Application(
            vacancy_id=vacancy.id,
            profile_id=profile.id,
            status="PENDING",
            application_method=application_method,
            tailored_cv_path=pdf_path,
            cover_letter_path=cover_path,
            notes=f"Documents generated. CV (DOCX): {docx_path}",
        )
        db.add(app_record)

    db.flush()
    db.add(
        ApplicationLog(
            application_id=app_record.id,
            level="INFO",
            message=f"Generated tailored CV and cover letter for vacancy: {vacancy.title} at {vacancy.employer}",
        )
    )
    db.commit()
    db.refresh(app_record)
    return app_record


@router.get("/{application_id}/download-cv")
def download_cv(application_id: int, fmt: str = Query("pdf"), db: Session = Depends(get_db)):
    """Download the generated CV for an application (pdf or docx)."""
    app_record = db.query(Application).filter(Application.id == application_id).first()
    if not app_record:
        raise HTTPException(status_code=404, detail="Application not found")

    cv_path = app_record.tailored_cv_path
    if not cv_path:
        raise HTTPException(status_code=404, detail="No CV generated for this application yet")

    if fmt == "docx":
        docx_path = cv_path.replace(".pdf", ".docx")
        if Path(docx_path).exists():
            cv_path = docx_path

    if not Path(cv_path).exists():
        raise HTTPException(status_code=404, detail=f"CV file not found at path: {cv_path}")

    media_type = (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        if cv_path.endswith(".docx")
        else "application/pdf"
    )
    return FileResponse(cv_path, media_type=media_type, filename=Path(cv_path).name)


@router.get("/{application_id}/download-cover-letter")
def download_cover_letter(application_id: int, db: Session = Depends(get_db)):
    """Download the generated cover letter PDF for an application."""
    app_record = db.query(Application).filter(Application.id == application_id).first()
    if not app_record:
        raise HTTPException(status_code=404, detail="Application not found")

    cl_path = app_record.cover_letter_path
    if not cl_path:
        raise HTTPException(status_code=404, detail="No cover letter generated for this application yet")

    if not Path(cl_path).exists():
        raise HTTPException(status_code=404, detail=f"Cover letter file not found at path: {cl_path}")

    return FileResponse(cl_path, media_type="application/pdf", filename=Path(cl_path).name)


@router.post("/{application_id}/submit", response_model=ApplicationOut)
async def submit_application(application_id: int, db: Session = Depends(get_db)):
    """Dispatch an application via Email (Gmail API) or Web Portal (Playwright)."""
    app_record = db.query(Application).filter(Application.id == application_id).first()
    if not app_record:
        raise HTTPException(status_code=404, detail="Application record not found")

    profile = db.query(Profile).filter(Profile.id == app_record.profile_id).first() or db.query(Profile).first()
    if not profile:
        raise HTTPException(status_code=400, detail="Applicant profile not found")

    vacancy = db.query(Vacancy).filter(Vacancy.id == app_record.vacancy_id).first()
    if not vacancy:
        raise HTTPException(status_code=404, detail="Associated vacancy not found")

    return await dispatch_application(db, profile, vacancy, app_record)


@router.delete("/{application_id}")
def delete_application(application_id: int, db: Session = Depends(get_db)):
    """Delete an application record."""
    app_record = db.query(Application).filter(Application.id == application_id).first()
    if not app_record:
        raise HTTPException(status_code=404, detail="Application not found")
    db.delete(app_record)
    db.commit()
    return {"message": "Application record deleted"}
