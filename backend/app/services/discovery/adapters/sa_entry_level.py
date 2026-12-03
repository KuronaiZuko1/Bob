"""
South African Entry-Level, Internship and Learnership Adapter
Fetches live internships, learnerships, graduate programmes, and entry-level roles from real SA feeds.
Never falls back to fabricated/mock data.
"""
import logging
from typing import List
from backend.app.services.discovery.base import BaseSourceAdapter, RawVacancy
from backend.app.services.discovery.parsers import (
    fetch_youthvillage_rss,
    fetch_careers24_listings,
)

logger = logging.getLogger(__name__)


class SAEntryLevelAdapter(BaseSourceAdapter):
    """Adapter for live South African internships, learnerships, and entry-level career portals."""

    def __init__(self):
        super().__init__(
            name="SA Youth Learnerships & Internships",
            source_type="internships_learnerships",
            base_url="https://www.youthvillage.co.za/category/internships/feed/",
        )

    async def fetch_vacancies(self) -> List[RawVacancy]:
        """Fetch real live internship, learnership, and entry-level vacancies."""
        yv_interns = await fetch_youthvillage_rss(self.base_url, limit=10)
        c24_interns = await fetch_careers24_listings(
            "https://www.careers24.com/jobs/lc-south-africa/kw-internship/?sort=dateposted",
            limit=6,
        )
        combined = yv_interns + c24_interns
        logger.info("SA Entry-Level adapter retrieved %d real vacancy(ies).", len(combined))
        return combined
