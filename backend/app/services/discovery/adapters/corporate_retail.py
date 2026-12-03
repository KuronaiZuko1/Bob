"""
Corporate and Retail South African Career Portals Adapter
Fetches live marketing, administrative, retail, and corporate vacancies from South African portals.
Never falls back to fabricated/mock data.
"""
import logging
from typing import List
from backend.app.services.discovery.base import BaseSourceAdapter, RawVacancy
from backend.app.services.discovery.parsers import fetch_careers24_listings

logger = logging.getLogger(__name__)


class CorporateRetailAdapter(BaseSourceAdapter):
    """Adapter for live South African corporate, marketing, administrative, and retail career portals."""

    def __init__(self):
        super().__init__(
            name="SA Corporate & Retail Portals",
            source_type="retail_corporate",
            base_url="https://www.careers24.com/jobs/lc-south-africa/kw-marketing/?sort=dateposted",
        )

    async def fetch_vacancies(self) -> List[RawVacancy]:
        """Fetch real live corporate, marketing, and retail vacancies."""
        mkt_jobs = await fetch_careers24_listings(self.base_url, limit=6)
        admin_jobs = await fetch_careers24_listings(
            "https://www.careers24.com/jobs/lc-south-africa/kw-admin/?sort=dateposted",
            limit=5,
        )
        combined = mkt_jobs + admin_jobs
        logger.info("Corporate/Retail adapter retrieved %d real vacancy(ies).", len(combined))
        return combined
