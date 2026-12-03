import os
from pathlib import Path

# Isolate all automated tests from the user's real production database (bob.db)
os.environ["DATABASE_URL"] = "sqlite:///./test_bob.db"

import pytest
from backend.app.core.database import Base, engine, SessionLocal
from backend.app.api.profile import get_or_create_initial_profile
from backend.app.main import seed_sample_data


@pytest.fixture(scope="session", autouse=True)
def setup_database():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        get_or_create_initial_profile(db)
        seed_sample_data(db)
    finally:
        db.close()
    yield
    engine.dispose()
    test_db = Path("test_bob.db")
    if test_db.exists():
        try:
            test_db.unlink()
        except Exception:
            pass
