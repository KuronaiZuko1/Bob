"""
South African Government & Public Service Vacancies Adapter
Fetches real live South African government / public sector vacancies from official circulars and live public sector listings.
Never falls back to fabricated/mock data.
"""
import logging
from typing import List
from backend.app.services.discovery.base import BaseSourceAdapter, RawVacancy
from backend.app.services.discovery.parsers import fetch_careers24_listings

logger = logging.getLogger(__name__)


class DPSAGovAdapter(BaseSourceAdapter):
    """Adapter for live South African government and public service vacancies."""

    def __init__(self):
        super().__init__(
            name="DPSA Public Service Circulars",
            source_type="government",
            base_url="https://www.careers24.com/jobs/lc-south-africa/kw-government/?sort=dateposted",
        )

    async def fetch_vacancies(self) -> List[RawVacancy]:
        """Fetch live public sector and government vacancies across South Africa."""
        vacancies = await fetch_careers24_listings(self.base_url, limit=8)
        logger.info("DPSA/Gov live adapter retrieved %d real vacancy(ies).", len(vacancies))
        return vacancies
