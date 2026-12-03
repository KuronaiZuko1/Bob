"""
BOB Complete Endpoint Audit Suite
Tests every single registered endpoint across all routers with assertions on status codes,
payloads, error handling, and file downloads.
"""
import io
import pytest
from fastapi.testclient import TestClient

from backend.app.main import app

client = TestClient(app)


def test_01_root_and_health():
    # 1. GET /
    res = client.get("/")
    assert res.status_code == 200
    assert res.json()["agent"] == "BOB"

    # 2. GET /api/health
    res = client.get("/api/health")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "online"
    assert data["database_connected"] is True


def test_02_profile_endpoints():
    # 1. GET /api/profile
    res = client.get("/api/profile")
    assert res.status_code == 200
    profile = res.json()
    assert "email" in profile
    assert "full_legal_name" in profile
    assert "full_name" in profile

    # 2. PUT /api/profile
    update_data = {
        "full_name": "Audit Test Applicant",
        "phone": "+27 82 999 0000",
        "city": "Durban",
        "province": "KwaZulu-Natal",
        "languages": "English, Zulu, Xhosa"
    }
    res = client.put("/api/profile", json=update_data)
    assert res.status_code == 200
    updated = res.json()
    assert updated["full_legal_name"] == "Audit Test Applicant"
    assert updated["town_city"] == "Durban"

    # 3. POST /api/profile/qualifications
    qual_payload = {
        "qualification_name": "Diploma in Public Relations",
        "institution": "Durban University of Technology",
        "end_year": "2025",
        "field_of_study": "Public Relations",
        "is_completed": True
    }
    res = client.post("/api/profile/qualifications", json=qual_payload)
    assert res.status_code == 200
    qual = res.json()
    assert qual["id"] > 0
    assert qual["name"] == "Diploma in Public Relations"
    qual_id = qual["id"]

    # 4. DELETE /api/profile/qualifications/{id}
    del_res = client.delete(f"/api/profile/qualifications/{qual_id}")
    assert del_res.status_code == 200

    # 5. POST /api/profile/skills
    skill_payload = {"name": "CRM Systems", "category": "Technical", "proficiency": "Intermediate"}
    res = client.post("/api/profile/skills", json=skill_payload)
    assert res.status_code == 200
    skill = res.json()
    skill_id = skill["id"]

    # 6. DELETE /api/profile/skills/{id}
    del_skill = client.delete(f"/api/profile/skills/{skill_id}")
    assert del_skill.status_code == 200

    # 7. POST /api/profile/experiences
    exp_payload = {
        "job_title": "Marketing Assistant Trainee",
        "employer": "KZN Media",
        "start_date": "2024-01-01",
        "end_date": "2024-06-30",
        "responsibilities": "Handled community outreach"
    }
    res = client.post("/api/profile/experiences", json=exp_payload)
    assert res.status_code == 200
    exp_id = res.json()["id"]

    # 8. DELETE /api/profile/experiences/{id}
    del_exp = client.delete(f"/api/profile/experiences/{exp_id}")
    assert del_exp.status_code == 200

    # 9. POST /api/profile/references
    ref_payload = {
        "full_name": "Prof. S. Dlamini",
        "relationship_type": "Academic Supervisor",
        "organization": "DUT",
        "email": "dlamini@dut.ac.za",
        "phone": "+27 31 123 4567"
    }
    res = client.post("/api/profile/references", json=ref_payload)
    assert res.status_code == 200
    ref_id = res.json()["id"]

    # 10. DELETE /api/profile/references/{id}
    del_ref = client.delete(f"/api/profile/references/{ref_id}")
    assert del_ref.status_code == 200


def test_03_vacancies_and_discovery_endpoints():
    # 1. GET /api/vacancies/sources
    res = client.get("/api/vacancies/sources")
    assert res.status_code == 200
    sources = res.json()["sources"]
    assert len(sources) > 0

    # 2. POST /api/vacancies/discover
    res = client.post("/api/vacancies/discover")
    assert res.status_code == 200
    assert "stats" in res.json()

    # 3. POST /api/vacancies (Create real vacancy manually)
    vac_payload = {
        "title": "Junior Communications Officer",
        "employer": "Ethekwini Municipality",
        "location": "Durban",
        "province": "KwaZulu-Natal",
        "qualification_requirements": "Matric or Marketing/Communications Certificate",
        "experience_requirements": "No prior experience required",
        "application_method": "email",
        "application_email": "recruitment@ethekwini.gov.za",
        "reference_number": "ETH-COMM-2026",
        "description": "General communications and media support within municipal offices.",
        "source_url": "https://durban.gov.za/jobs/101"
    }
    res = client.post("/api/vacancies", json=vac_payload)
    assert res.status_code == 200
    created_vac = res.json()
    assert created_vac["id"] > 0
    vac_id = created_vac["id"]

    # 4. GET /api/vacancies
    res = client.get("/api/vacancies")
    assert res.status_code == 200
    assert isinstance(res.json(), list)

    # 5. GET /api/vacancies/{id}
    res = client.get(f"/api/vacancies/{vac_id}")
    assert res.status_code == 200
    assert res.json()["title"] == "Junior Communications Officer"

    # 6. POST /api/vacancies/{id}/evaluate
    res = client.post(f"/api/vacancies/{vac_id}/evaluate")
    assert res.status_code == 200
    assert res.json()["eligibility_status"] is not None

    # Keep vac_id for application test, cleanup at end


def test_04_applications_lifecycle():
    # Create a guaranteed eligible vacancy for end-to-end application lifecycle testing
    vac_payload = {
        "title": "Marketing Intern Lifecycle Test",
        "employer": "Pick n Pay & Clothing",
        "location": "Johannesburg",
        "province": "Gauteng",
        "qualification_requirements": "Matric, Marketing Management N5",
        "experience_requirements": "No prior experience required",
        "application_method": "email",
        "application_email": "careers@example.co.za",
        "reference_number": "PNP-INT-2026",
        "description": "Entry-level marketing internship for Matric and N5 certificate holders.",
        "source_url": "https://example.co.za/jobs/pnp-int-2026"
    }
    create_res = client.post("/api/vacancies", json=vac_payload)
    assert create_res.status_code == 200
    vac_id = create_res.json()["id"]

    # 1. POST /api/applications/generate-documents/{vacancy_id}
    res = client.post(f"/api/applications/generate-documents/{vac_id}")
    assert res.status_code == 200
    app_record = res.json()
    app_id = app_record["id"]

    # 2. GET /api/applications
    res_list = client.get("/api/applications")
    assert res_list.status_code == 200
    assert len(res_list.json()) > 0

    # 3. GET /api/applications/{id}
    res_get = client.get(f"/api/applications/{app_id}")
    assert res_get.status_code == 200
    assert res_get.json()["id"] == app_id

    # 4. GET /api/applications/{id}/download-cv (PDF)
    res_cv = client.get(f"/api/applications/{app_id}/download-cv?fmt=pdf")
    assert res_cv.status_code == 200
    assert len(res_cv.content) > 0

    # 5. GET /api/applications/{id}/download-cv (DOCX)
    res_docx = client.get(f"/api/applications/{app_id}/download-cv?fmt=docx")
    assert res_docx.status_code == 200

    # 6. GET /api/applications/{id}/download-cover-letter
    res_cl = client.get(f"/api/applications/{app_id}/download-cover-letter")
    assert res_cl.status_code == 200
    assert len(res_cl.content) > 0

    # 7. POST /api/applications/{id}/submit
    res_submit = client.post(f"/api/applications/{app_id}/submit")
    assert res_submit.status_code == 200
    assert res_submit.json()["status"] in ["SUBMITTED", "SUBMITTED_TEST_MODE"]

    # 8. DELETE /api/applications/{id} & DELETE /api/vacancies/{vac_id}
    res_del = client.delete(f"/api/applications/{app_id}")
    assert res_del.status_code == 200
    res_vdel = client.delete(f"/api/vacancies/{vac_id}")
    assert res_vdel.status_code == 200


def test_05_document_vault_endpoints():
    # 1. POST /api/documents/upload
    fake_file = io.BytesIO(b"%PDF-1.4 test certificate content for audit")
    files = {"file": ("test_matric.pdf", fake_file, "application/pdf")}
    data = {"category": "matric"}
    res = client.post("/api/documents/upload", files=files, data=data)
    assert res.status_code == 200
    doc = res.json()
    assert doc["id"] > 0
    assert doc["category"] == "matric"
    doc_id = doc["id"]

    # 2. GET /api/documents
    res_list = client.get("/api/documents")
    assert res_list.status_code == 200
    assert any(d["id"] == doc_id for d in res_list.json())

    # 3. GET /api/documents/{id}/preview
    res_prev = client.get(f"/api/documents/{doc_id}/preview")
    assert res_prev.status_code == 200
    assert b"test certificate content" in res_prev.content

    # 4. PATCH /api/documents/{id}/verify
    res_ver = client.patch(f"/api/documents/{doc_id}/verify")
    assert res_ver.status_code == 200
    assert res_ver.json()["is_verified"] is True

    # 5. DELETE /api/documents/{id}
    res_del = client.delete(f"/api/documents/{doc_id}")
    assert res_del.status_code == 200


def test_06_stats_and_settings_endpoints():
    # 1. GET /api/stats/overview
    res = client.get("/api/stats/overview")
    assert res.status_code == 200
    assert "total_discovered" in res.json()

    # 2. GET /api/stats/activity
    res = client.get("/api/stats/activity")
    assert res.status_code == 200
    assert isinstance(res.json(), list)

    # 3. GET /api/settings
    res = client.get("/api/settings")
    assert res.status_code == 200
    assert "ai_provider" in res.json()
    assert "test_mode" in res.json()

    # 4. PUT /api/settings (update key-value and dictionary)
    res = client.put("/api/settings", json={"test_mode": True, "job_search_interval_hours": 4})
    assert res.status_code == 200

    # 5. POST /api/settings/toggle-pause
    res = client.post("/api/settings/toggle-pause")
    assert res.status_code == 200
    assert "is_paused" in res.json()
    # Toggle back to unpaused
    res = client.post("/api/settings/toggle-pause")
    assert res.status_code == 200

    # 6. POST /api/settings/test-ai
    res = client.post("/api/settings/test-ai")
    assert res.status_code == 200
    assert res.json()["ok"] is True

    # 7. POST /api/settings/test-telegram
    res = client.post("/api/settings/test-telegram")
    assert res.status_code == 200  # Returns bot username or error description

    # 8. GET /api/settings/gmail/status
    res = client.get("/api/settings/gmail/status")
    assert res.status_code == 200
    assert "connected" in res.json()

    # 9. GET & POST /api/settings/gmail/auth-url
    res_get = client.get("/api/settings/gmail/auth-url")
    assert res_get.status_code in [200, 400]
    res_post = client.post("/api/settings/gmail/auth-url")
    assert res_post.status_code in [200, 400]

    # 10. DELETE /api/settings/gmail/disconnect
    res = client.delete("/api/settings/gmail/disconnect")
    assert res.status_code == 200

    # 11. GET /api/stats (primary route) & /api/documents/categories
    assert client.get("/api/stats").status_code == 200
    assert client.get("/api/documents/categories").status_code == 200

    # 12. GET /auth/gmail/callback error path (no code)
    assert client.get("/auth/gmail/callback").status_code == 400
    assert client.get("/auth/gmail/callback?error=access_denied").status_code == 400
