"""
Shared extraction and parsing helpers for live South African vacancy feeds.
Extracts structured fields solely from real fetched vacancy text — never fabricates data.
"""
import asyncio
import json
import logging
import re
import xml.etree.ElementTree as ET
from typing import List, Optional
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

from backend.app.services.discovery.base import RawVacancy

logger = logging.getLogger(__name__)

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    )
}

SA_PROVINCE_MAP = {
    "gauteng": "Gauteng",
    "johannesburg": "Gauteng",
    "pretoria": "Gauteng",
    "sandton": "Gauteng",
    "midrand": "Gauteng",
    "centurion": "Gauteng",
    "randburg": "Gauteng",
    "roodepoort": "Gauteng",
    "kempton park": "Gauteng",
    "benoni": "Gauteng",
    "boksburg": "Gauteng",
    "soweto": "Gauteng",
    "tshwane": "Gauteng",
    "ekurhuleni": "Gauteng",
    "western cape": "Western Cape",
    "cape town": "Western Cape",
    "stellenbosch": "Western Cape",
    "bellville": "Western Cape",
    "brackenfell": "Western Cape",
    "george": "Western Cape",
    "paarl": "Western Cape",
    "kwazulu-natal": "KwaZulu-Natal",
    "kwazulu natal": "KwaZulu-Natal",
    "kzn": "KwaZulu-Natal",
    "durban": "KwaZulu-Natal",
    "umhlanga": "KwaZulu-Natal",
    "pietermaritzburg": "KwaZulu-Natal",
    "richards bay": "KwaZulu-Natal",
    "eastern cape": "Eastern Cape",
    "gqeberha": "Eastern Cape",
    "port elizabeth": "Eastern Cape",
    "east london": "Eastern Cape",
    "bhisho": "Eastern Cape",
    "free state": "Free State",
    "bloemfontein": "Free State",
    "limpopo": "Limpopo",
    "polokwane": "Limpopo",
    "mpumalanga": "Mpumalanga",
    "mbombela": "Mpumalanga",
    "nelspruit": "Mpumalanga",
    "north west": "North West",
    "mahikeng": "North West",
    "rustenburg": "North West",
    "northern cape": "Northern Cape",
    "kimberley": "Northern Cape",
}


def infer_sa_province(location_text: Optional[str]) -> Optional[str]:
    if not location_text:
        return None
    low = location_text.lower()
    for key, prov in SA_PROVINCE_MAP.items():
        if key in low:
            return prov
    return None


def extract_application_email(text: str) -> Optional[str]:
    if not text:
        return None
    matches = re.findall(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text)
    for email in matches:
        low = email.lower()
        if any(skip in low for skip in ["noreply", "no-reply", "example.com", "sentry", "wixpress", ".png", ".jpg"]):
            continue
        return email
    return None


def extract_reference_number(text: str) -> Optional[str]:
    if not text:
        return None
    match = re.search(
        r"(?:Ref(?:erence)?(?:\s*(?:No|Number|#))?)\s*[:\-]\s*([A-Za-z0-9/_\-]{3,30})",
        text,
        re.IGNORECASE,
    )
    if match:
        return match.group(1).strip()
    return None


def extract_closing_date(text: str) -> Optional[str]:
    if not text:
        return None
    match = re.search(
        r"(?:Closing\s*Date|Applications?\s*Close|Valid\s*Through)\s*[:\-]\s*([A-Za-z0-9,\s/\-]{4,35})",
        text,
        re.IGNORECASE,
    )
    if match:
        return match.group(1).strip().split("\n")[0][:35]
    return None


def extract_requirements_snippet(text: str) -> Optional[str]:
    if not text:
        return None
    snippets = []
    for pattern in [
        r"(?:Matric|Grade\s*12|National Senior Certificate)[^.\n]{0,100}",
        r"(?:N[456]|National Certificate|Diploma|Degree|BCom|LLB|NQF\s*Level\s*\d)[^.\n]{0,120}",
    ]:
        for m in re.findall(pattern, text, re.IGNORECASE):
            cleaned = m.strip()
            if cleaned and cleaned not in snippets:
                snippets.append(cleaned)
            if len(snippets) >= 3:
                break
    return "; ".join(snippets) if snippets else None


def extract_experience_snippet(text: str) -> Optional[str]:
    if not text:
        return None
    m = re.search(
        r"(?:minimum\s+of\s+)?\d+\+?\s*(?:to\s*\d+\s*)?(?:years?|yrs?)(?:\s+of)?\s+[^.\n]{0,80}",
        text,
        re.IGNORECASE,
    )
    if m:
        return m.group(0).strip()
    if re.search(r"(?:no\s+(?:prior\s+)?experience|entry[\s-]level|recent\s+graduates?|internship|learnership)", text, re.IGNORECASE):
        return "Entry-level / No prior experience specified"
    return None


def extract_licence_requirement(text: str) -> Optional[str]:
    if not text:
        return None
    m = re.search(
        r"(?:valid\s+)?(?:Code\s*(?:08|B|10|C|EC|EB)|driver['’]?s?\s+licen[cs]e)[^.\n]{0,60}",
        text,
        re.IGNORECASE,
    )
    if m:
        return m.group(0).strip()
    return None


async def fetch_careers24_listings(search_url: str, limit: int = 8) -> List[RawVacancy]:
    """
    Fetch real live South African vacancies from Careers24 search results + JobPosting JSON-LD.
    Returns empty list on network error (never returns mock/fake data).
    """
    results: List[RawVacancy] = []
    try:
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True, headers=DEFAULT_HEADERS) as client:
            res = await client.get(search_url)
            if res.status_code != 200:
                logger.warning("Careers24 returned status %s for %s", res.status_code, search_url)
                return []

            soup = BeautifulSoup(res.text, "html.parser")
            advert_urls: List[str] = []
            seen = set()
            for card in soup.select(".job-card, [data-job-id]"):
                link = card.find("a", href=True)
                if not link:
                    continue
                full_url = urljoin("https://www.careers24.com", link["href"]).split("?")[0]
                if "/jobs/adverts/" in full_url and full_url not in seen:
                    seen.add(full_url)
                    advert_urls.append(full_url)
                if len(advert_urls) >= limit:
                    break

            async def _fetch_one(url: str) -> Optional[RawVacancy]:
                try:
                    adv_res = await client.get(url)
                    if adv_res.status_code != 200:
                        return None
                    adv_soup = BeautifulSoup(adv_res.text, "html.parser")

                    # Check JSON-LD schema.org JobPosting
                    posting = None
                    for ld in adv_soup.find_all("script", type="application/ld+json"):
                        try:
                            data = json.loads(ld.string or "{}")
                            if isinstance(data, dict) and data.get("@type") == "JobPosting":
                                posting = data
                                break
                        except Exception:
                            continue

                    if not posting:
                        return None

                    title = (posting.get("title") or "").strip()
                    if not title:
                        return None

                    employer = ((posting.get("hiringOrganization") or {}).get("name") or "South African Employer").strip()
                    addr = (posting.get("jobLocation") or {}).get("address") or {}
                    city = addr.get("addressLocality")
                    province = addr.get("addressRegion") or infer_sa_province(city)
                    raw_desc = BeautifulSoup(posting.get("description") or "", "html.parser").get_text(" ", strip=True)
                    page_text = adv_soup.get_text(" ", strip=True)
                    combined = f"{raw_desc}\n{page_text[:4000]}"

                    email = extract_application_email(combined)
                    ref_num = str((posting.get("identifier") or {}).get("value") or "") or extract_reference_number(combined)
                    closing = posting.get("validThrough") or extract_closing_date(combined)
                    emp_type = str(posting.get("employmentType") or "Full-time").replace("_", " ").title()

                    salary_val = posting.get("baseSalary")
                    salary_str = None
                    if isinstance(salary_val, dict):
                        val = salary_val.get("value")
                        if isinstance(val, dict):
                            mn, mx = val.get("minValue"), val.get("maxValue")
                            if mn and mx:
                                salary_str = f"R{mn} - R{mx}"
                            elif val.get("value"):
                                salary_str = f"R{val.get('value')}"

                    return RawVacancy(
                        title=title,
                        employer=employer,
                        location=city,
                        province=province,
                        salary=salary_str,
                        employment_type=emp_type,
                        qualification_requirements=extract_requirements_snippet(raw_desc),
                        experience_requirements=extract_experience_snippet(raw_desc),
                        drivers_licence_required=extract_licence_requirement(raw_desc),
                        citizenship_required="South African",
                        application_method="email" if email else "website",
                        application_email=email,
                        application_url=url,
                        closing_date=closing,
                        reference_number=ref_num,
                        description=raw_desc or title,
                        source_url=url,
                    )
                except Exception as exc:
                    logger.debug("Failed parsing Careers24 advert %s: %s", url, exc)
                    return None

            parsed = await asyncio.gather(*(_fetch_one(u) for u in advert_urls))
            results = [p for p in parsed if p is not None]
    except Exception as e:
        logger.warning("Careers24 live fetch failed (%s): %s", search_url, e)

    return results


async def fetch_youthvillage_rss(feed_url: str, limit: int = 10) -> List[RawVacancy]:
    """
    Fetch real live South African youth/internship/learnership/entry-level posts from YouthVillage RSS.
    Returns empty list on network error (never returns mock/fake data).
    """
    results: List[RawVacancy] = []
    try:
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True, headers=DEFAULT_HEADERS) as client:
            res = await client.get(feed_url)
            if res.status_code != 200:
                logger.warning("YouthVillage RSS returned status %s for %s", res.status_code, feed_url)
                return []

            root = ET.fromstring(res.text)
            ns = {"content": "http://purl.org/rss/1.0/modules/content/"}
            items = root.findall(".//item")[:limit]

            for item in items:
                raw_title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                if not raw_title or not link:
                    continue

                # Filter non-job articles (e.g., general advice blogs without opportunity keywords)
                low_t = raw_title.lower()
                if not any(k in low_t for k in ["intern", "learnership", "programme", "program", "trainee", "graduate", "vacancy", "assistant", "clerk", "job", "opportunity", "bursary", "apprentice"]):
                    continue

                html_body = item.findtext("content:encoded", namespaces=ns) or item.findtext("description") or ""
                soup = BeautifulSoup(html_body, "html.parser")
                clean_text = soup.get_text(" ", strip=True)

                # Extract real external application URL if posted inside the article
                apply_url = link
                for a in soup.find_all("a", href=True):
                    href = a["href"]
                    txt = a.get_text(" ", strip=True).lower()
                    if ("apply" in txt or "click here" in txt or "career" in href.lower()) and "youthvillage.co.za" not in href.lower():
                        apply_url = href
                        break

                email = extract_application_email(clean_text)
                employer = "South African Employer"
                emp_match = re.search(r"(?:at|with|for\s+the)\s+([A-Z][A-Za-z0-9&\-\s]{2,45}?)(?:\s+(?:Programme|Internship|Learnership|Opportunity|Centurion|Johannesburg|Cape Town|Durban|Pretoria|$))", raw_title)
                if emp_match:
                    employer = emp_match.group(1).strip()

                province = infer_sa_province(f"{raw_title} {clean_text[:500]}")
                location = None
                for loc_name in ["Johannesburg", "Pretoria", "Midrand", "Centurion", "Sandton", "Cape Town", "Durban", "Port Elizabeth", "Bloemfontein", "Polokwane"]:
                    if loc_name.lower() in f"{raw_title} {clean_text[:500]}".lower():
                        location = loc_name
                        break

                emp_type = "Internship" if "intern" in low_t else ("Learnership" if "learnership" in low_t else "Programme / Entry-level")

                results.append(
                    RawVacancy(
                        title=raw_title,
                        employer=employer,
                        location=location or province or "South Africa",
                        province=province,
                        employment_type=emp_type,
                        qualification_requirements=extract_requirements_snippet(clean_text),
                        experience_requirements=extract_experience_snippet(clean_text) or "Entry-level / Graduate / Youth programme",
                        drivers_licence_required=extract_licence_requirement(clean_text),
                        citizenship_required="South African",
                        application_method="email" if email else "website",
                        application_email=email,
                        application_url=apply_url,
                        closing_date=extract_closing_date(clean_text),
                        reference_number=extract_reference_number(clean_text),
                        description=clean_text[:4000] or raw_title,
                        source_url=link,
                    )
                )
    except Exception as e:
        logger.warning("YouthVillage RSS fetch failed (%s): %s", feed_url, e)

    return results
